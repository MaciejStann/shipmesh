"""Blender side of ShipMesh Link: send to Painter, receive textures, install the Painter plugin."""
import os
import re
import shutil
import subprocess
import sys
import time
import uuid

import bpy

from . import export_core, link, link_maya, link_textures, zbrush_link

APP = "blender"
POLL_SECONDS = 1.0
PLUGIN_FILE = "shipmesh_link.py"

# Same transform settings as Blender's own FBX export defaults, used for every send
# to Painter whatever the Target is - otherwise "preserve strokes" refuses the new
# mesh because its units differ from the one the project was made from.
PAINTER_FBX = dict(global_scale=1.0, apply_scale_options="FBX_SCALE_NONE", axis_forward="-Z", axis_up="Y",
                   apply_unit_scale=True, use_space_transform=True, bake_space_transform=False,
                   path_mode="AUTO", embed_textures=False,
                   use_tspace=False)  # as Blender's own export: Painter computes its own tangents

_UNREAL = dict(apply_scale_options="FBX_SCALE_UNITS", bake_space_transform=False)
_UNITY = dict(apply_scale_options="FBX_SCALE_ALL", bake_space_transform=True)
# (file tag, FBX options over PAINTER_FBX, ShipMesh "Bake" setting), tried by Painter in this order
PAINTER_FBX_ALTERNATES = (
    ("baked", {}, "SCALE"),          # ShipMesh exports before 0.14.4 baked object scale
    ("unreal", _UNREAL, "SCALE"),
    ("unreal_raw", _UNREAL, "NONE"),
    ("unity", _UNITY, "SCALE"),
)


def _export_for_painter(context, settings, objects, path, fbx, bake):
    """One FBX for Painter with the Link's own triangulate switch and the given Bake setting;
    the user's settings are put back afterwards."""
    keep = settings.triangulate, settings.bake_transform
    settings.triangulate = settings.link_triangulate  # the Link has its own switch, default on
    settings.bake_transform = bake
    try:
        ok, msg, _files = export_core.export_all(context, settings, objects, jobs=[(path, list(objects))],
                                                 fbx_overrides=fbx)
    finally:
        settings.triangulate, settings.bake_transform = keep
    return ok, msg

state = {"last": "", "waiting": 0, "waiting_by": {}, "log": []}  # shown in the panel, not saved


def log(text):
    """Status line for the panel + a copyable log (Copy log button)."""
    state["last"] = text
    line = time.strftime("%H:%M:%S ") + text
    state["log"].append(line)
    del state["log"][:-100]
    print("[ShipMesh Link]", text)
    try:  # also on disk, so a log survives a crash and can be read without copy/paste
        path = os.path.join(link.root(), "logs", "blender.log")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.isfile(path) and os.path.getsize(path) > 512_000:
            os.replace(path, path + ".old")
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d ") + line + "\n")
    except OSError:
        pass


def report_text():
    """Log plus what is needed to debug the Link, for the clipboard."""
    painter = link.read_status("painter") or {}
    lines = [f"ShipMesh Link report {time.strftime('%Y-%m-%d %H:%M:%S')}",
             f"Blender {bpy.app.version_string}, file: {bpy.data.filepath or 'unsaved'}, session {INSTANCE[:8]}",
             f"Link folder: {link.root()}",
             f"Painter: {'running' if link.alive('painter') else 'not running'}, plugin {painter.get('plugin', '?')}, "
             f"project key {painter.get('key')}; bundled plugin {bundled_plugin_version()}, "
             f"installed {installed_plugin_version() or 'no'}",
             f"Waiting messages for this Blender: {len(my_messages())}, in inbox total: {len(link.receive(APP))}",
             "--- log ---"] + state["log"]
    return "\n".join(lines)
INSTANCE = uuid.uuid4().hex  # this Blender session; Painter answers to the Blender that sent the mesh
STALE_SECONDS = 24 * 3600


def is_mine(msg):
    """True if the message is for this Blender: sent back to this session or to the open .blend.
    Messages without an address (older plugin) are for anyone."""
    to, blend = msg.get("reply_to") or "", msg.get("blend") or ""
    if not to and not blend:
        return True
    if to == INSTANCE:
        return True
    here = bpy.data.filepath
    if blend and here and os.path.normcase(os.path.abspath(blend)) == os.path.normcase(os.path.abspath(here)):
        return True
    # Orphan: the Blender session that sent the mesh is gone (restart, add-on update).
    # Take it unless it belongs to a saved .blend that another session may still open.
    return not blend and not session_alive(to)


def session_alive(instance):
    return bool(instance) and link.alive(APP + "_" + instance)


def my_messages():
    out = []
    for path, msg in link.receive(APP):
        if is_mine(msg):
            out.append((path, msg))
        elif time.time() - msg.get("time", 0) > STALE_SECONDS:
            link.done(path)  # nobody claimed it for a day
    return out


def _redraw():
    wm = getattr(bpy.context, "window_manager", None)
    for win in (wm.windows if wm else []):
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------

def _armature_of(o):
    """The rig moving `o`: its own Armature modifier, a bone/armature parent, or the rig of a
    mesh it is parented to (eyes parented to the rigged body)."""
    n = o
    while n is not None:
        if n.type == "ARMATURE":
            return n
        if n.type == "MESH":
            arm = n.find_armature()
            if arm is not None:
                return arm
        n = n.parent
    return None


_DEFAULT_NAMES = ("armature", "collection", "scene collection", "rig", "metarig")


def _character_name(arm):
    """A stable name for a rigged character: the rig's own name, else its collection's,
    else the .blend file's. Blender's defaults ('Armature', 'Collection') do not count."""
    plain = lambda n: n and n.split(".")[0].strip().lower() not in _DEFAULT_NAMES
    if plain(arm.name):
        return arm.name
    for col in arm.users_collection:
        if plain(col.name):
            return col.name
    stem = os.path.splitext(os.path.basename(bpy.data.filepath))[0]
    return stem or arm.name


def character_set(context, objects):
    """(all visible meshes of the character, its name) when every object belongs to one
    armature, else (objects, ""). Picking one part of a rig sends the whole character under
    one name, so Painter keeps a single project instead of one per part."""
    arms = {_armature_of(o) for o in objects} - {None}
    if len(arms) != 1:
        return list(objects), ""
    arm = arms.pop()
    parts = [o for o in context.view_layer.objects
             if o.type == "MESH" and o.visible_get() and _armature_of(o) is arm]
    parts += [o for o in objects if o not in parts]  # unrigged objects picked along with it
    return parts, _character_name(arm)


def painter_set(context, settings, objects):
    """(objects Painter gets, asset key): the low polys in Low/High mode; the whole
    character when the objects belong to one rig."""
    if settings.export_mode == "LOW_HIGH":  # Painter gets the low poly; the high is for the bake
        lows = export_core.lh_groups(objects)[0]
        objects = lows or objects
        return list(objects), link.safe_key(export_core.default_stem(context, settings, objects))
    objects, name = character_set(context, objects)
    if name and not settings.file_name.strip():
        return objects, link.safe_key(name)
    return objects, link.safe_key(export_core.default_stem(context, settings, objects))


def other_parts(context, settings, objects):
    """(key, names last sent under this key) when that differs from what is about to go,
    else (key, []). Sending other objects under the same name swaps them into the project."""
    objects, key = painter_set(context, settings, objects)
    before = sorted(o.name for o in source_objects(key))
    return key, (before if before and before != sorted(o.name for o in objects) else [])


def send_mesh(context, settings, objects):
    """Export `objects` as one FBX into the Link assets folder and tell Painter.
    Returns (ok, message, key)."""
    objects, key = painter_set(context, settings, objects)
    folder = link.asset_dir(key)
    os.makedirs(folder, exist_ok=True)
    final = os.path.join(folder, key + ".fbx")
    tmp = os.path.join(folder, key + ".sending.fbx")
    ok, msg = _export_for_painter(context, settings, objects, tmp, PAINTER_FBX, "NONE")
    if not ok:
        return False, msg, key
    try:
        os.replace(tmp, final)
    except OSError as ex:  # Painter may still hold the previous file
        return False, f"Could not replace {final}: {ex}", key
    # Painter keeps strokes only when units AND object scales match the FBX the project was made
    # from. Main file = Blender's own FBX export (object scale kept on the node). These copies
    # cover projects made from ShipMesh exports (scale baked) and Unreal / Unity presets.
    alternates = []
    for tag, over, bake in PAINTER_FBX_ALTERNATES:
        alt = os.path.join(folder, f"{key}.{tag}.fbx")
        if _export_for_painter(context, settings, objects, alt, dict(PAINTER_FBX, **over), bake)[0]:
            alternates.append(alt)
    tag_sources(objects, key)
    link.send("painter", "mesh", {"key": key, "mesh": final, "alternates": alternates, "preserve_strokes": True,
                                  "reply_to": INSTANCE, "blend": bpy.data.filepath}, APP)
    names = sorted(o.name for o in objects)
    log(f"Sent '{key}' to Painter: {len(names)} part(s) {', '.join(names[:12])}"
        f"{' ...' if len(names) > 12 else ''} ({final})")
    return True, state["last"], key


def painter_executable(prefs_path=""):
    """Painter path from the add-on preferences, else the default install location."""
    candidates = [prefs_path] if prefs_path else []
    if os.name == "nt":
        for env in ("ProgramFiles", "ProgramW6432"):
            base = os.environ.get(env)
            if base:
                candidates.append(os.path.join(base, "Adobe", "Adobe Substance 3D Painter",
                                               "Adobe Substance 3D Painter.exe"))
    elif sys.platform == "darwin":
        candidates.append("/Applications/Adobe Substance 3D Painter/Adobe Substance 3D Painter.app")
    for c in candidates:
        if c and os.path.exists(bpy.path.abspath(c)):
            return bpy.path.abspath(c)
    return ""


_launched = [0.0]
_recheck = [None]  # last scheduled check (tests call it directly; timers don't run headless)
LAUNCH_GRACE = 120.0  # Painter takes a while to start; don't open a second one meanwhile


def painter_process_running():
    """True/False on Windows (task list), None where we can't tell."""
    if os.name != "nt":
        return None
    try:
        proc = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, timeout=5,
                              stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    out = proc.stdout or b""  # bytes: tasklist prints in the console code page, not UTF-8
    if not out:
        return None  # can't tell; fall back to the heartbeat
    return b"substance 3d painter" in out.lower()


def painter_up():
    """Painter is running and its Link plugin is answering (not just closing down)."""
    status = link.read_status("painter") or {}
    if status.get("closed") or not link.alive("painter"):
        return False
    return painter_process_running() is not False


def ensure_painter(exe, wait=8.0):
    """Start Painter unless it is running. Checks again a few seconds later: a Painter that was
    closing when we sent stops answering only then. Returns True if it started Painter now."""
    def start():
        if time.time() - _launched[0] < LAUNCH_GRACE or painter_process_running():
            return False
        _launched[0] = time.time()
        launch_painter(exe)
        log("Starting Painter")
        return True

    started = False if painter_up() else start()
    if not started:
        deadline = time.time() + wait

        def recheck():
            if painter_up() or not link.receive("painter"):
                return None  # it answered, or took the mesh
            if time.time() >= deadline:
                start()
                return None
            return 1.0
        _recheck[0] = recheck
        bpy.app.timers.register(recheck, first_interval=1.0)
    return started


def launch_painter(exe):
    if sys.platform == "darwin" and exe.endswith(".app"):
        subprocess.Popen(["open", "-a", exe], env=link.clean_env())
    else:
        subprocess.Popen([exe], cwd=os.path.dirname(exe) or None, env=link.clean_env())


# ---------------------------------------------------------------------------
# Receiving
# ---------------------------------------------------------------------------

def handle(msg):
    """Apply one message. Returns a short summary for the panel."""
    if msg.get("action") == "scene":
        scene = getattr(bpy.context, "scene", None) or bpy.data.scenes[0]
        return link_maya.handle(msg, scene.sfe.maya_take)
    if msg.get("action") == "textures":
        sets = msg.get("texture_sets") or {}
        applied, notes = [], []
        mesh, key = msg.get("mesh") or "", msg.get("key") or "painter"
        sources, copies = source_objects(key), linked_objects(key)
        with_mesh = bool(msg.get("with_mesh"))
        if sets and mesh and os.path.isfile(mesh):
            if with_mesh:
                notes.append(("replaced " if copies else "imported ") + import_mesh(mesh, key))
            elif copies and _mtime(mesh) > max(o.get(MTIME_PROP, 0.0) for o in copies):
                notes.append("replaced " + import_mesh(mesh, key))  # mesh changed in the meantime
            elif not sources and not copies and not any(link_textures.find_material(n) for n in sets):
                notes.append("imported " + import_mesh(mesh, key))
            copies = linked_objects(key)
        elif sets and mesh:
            notes.append(f"mesh not found: {mesh}")
        # The asset's objects: the low poly sent from this file, else what came back from Painter.
        holders = copies if with_mesh else (sources or copies)
        own = _materials_of(holders)
        spare = list(own)
        for name, paths in sets.items():
            target = link_textures.find_material(name, among=own)
            if target in spare:
                spare.remove(target)
            if target is not None and holders and target not in own:
                target = None  # same name elsewhere in the file, but not on this asset
            if target is None and holders:
                target = spare.pop(0) if spare else _new_material_on(holders, name)
                notes.append(f"{name} -> material '{target.name}'")
            elif target is not None and target.name != name:
                notes.append(f"{name}: matched '{target.name}'")
            _mat, used, n = link_textures.apply(target.name if target else name, paths)
            if used:
                applied.append(name)
            notes += [f"{name}: {x}" for x in n]
        where = os.path.basename(bpy.data.filepath) or "unsaved file"
        text = f"Textures from Painter -> {len(applied)} material(s) in {where}"
        if notes:
            text += " (" + "; ".join(notes) + ")"
        return text
    if msg.get("action") == "mesh_back":
        return import_back(msg.get("fbx") or "", msg.get("key") or "asset", msg.get("from") or "app")
    if msg.get("action") == "request_mesh":
        return _resend_mesh(msg.get("key") or "")
    if msg.get("action") == "select":
        return _select_asset(msg.get("key") or "")
    return f"Ignored '{msg.get('action')}' from {msg.get('from')}"


REQUESTS = ("request_mesh", "select")  # Painter asks; done right away, whatever Auto-receive says


def _resend_mesh(key):
    objs = [o for o in source_objects(key) if o.visible_get()]
    if not objs:
        return f"Painter asked for '{key}', but no objects in this file were sent under that name"
    scene = getattr(bpy.context, "scene", None) or bpy.data.scenes[0]
    ok, msg, _k = send_mesh(bpy.context, scene.sfe, objs)
    return msg if ok else f"Painter asked for '{key}': {msg}"


def _select_asset(key):
    objs = source_objects(key) or linked_objects(key)
    if not objs:
        return f"Painter asked to show '{key}', but it is not in this file"
    vl = bpy.context.view_layer
    for o in vl.objects:
        o.select_set(False)
    shown = [o for o in objs if o.name in vl.objects and o.visible_get()]
    for o in shown:
        o.select_set(True)
    if shown:
        vl.objects.active = shown[0]
    wm = getattr(bpy.context, "window_manager", None)
    for win in (wm.windows if wm else []):
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                try:
                    with bpy.context.temp_override(window=win, area=area, region=region):
                        bpy.ops.view3d.view_selected()
                except Exception:  # noqa: BLE001 - framing is a nicety
                    pass
    return f"Selected '{key}' ({len(shown)} object(s)) for Painter"


KEY_PROP, MTIME_PROP = "shipmesh_link_key", "shipmesh_link_mtime"
SOURCE_PROP = "shipmesh_link_source"  # objects of this file sent to Painter under that key


def tag_sources(objects, key):
    """Remember which objects an asset is made of, so textures land on them."""
    for o in bpy.data.objects:
        if o.get(SOURCE_PROP) == key and o not in objects:
            del o[SOURCE_PROP]
    for o in objects:
        o[SOURCE_PROP] = key


def source_objects(key):
    return [o for o in bpy.data.objects if o.get(SOURCE_PROP) == key and o.type == "MESH"]


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def linked_objects(key):
    """Objects brought in from Painter for this asset (tagged on import)."""
    return [o for o in bpy.data.objects if o.get(KEY_PROP) == key]


def _materials_of(objects):
    out = []
    for o in objects:
        for slot in getattr(o, "material_slots", []):
            if slot.material and slot.material not in out:
                out.append(slot.material)
    return out


def _new_material_on(objects, name):
    mat = bpy.data.materials.new(name)
    for o in objects:
        if o.type == "MESH" and not any(s.material for s in o.material_slots):
            o.data.materials.append(mat)
    return mat


def import_mesh(path, key="painter"):
    """Bring Painter's mesh in, replacing what an earlier send of the same asset imported.
    Returns a short summary."""
    for o in linked_objects(key):
        data = o.data
        bpy.data.objects.remove(o)
        if data is not None and getattr(data, "users", 1) == 0:
            bpy.data.meshes.remove(data)
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    stamp = _mtime(path)
    for o in new:
        o[KEY_PROP] = key
        o[MTIME_PROP] = stamp
        if SOURCE_PROP in o:  # FBX import brings custom properties back
            del o[SOURCE_PROP]
    coll = bpy.data.collections.get("ShipMesh from Painter") or bpy.data.collections.new("ShipMesh from Painter")
    if coll.name not in bpy.context.scene.collection.children:
        bpy.context.scene.collection.children.link(coll)
    for o in new:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    return f"{len(new)} object(s) from {os.path.basename(path)}"


BACK_PROP = "shipmesh_back"  # "<app>:<key>" on objects brought back from an engine
APP_NAMES = {"unreal": "Unreal", "unity": "Unity"}


def import_back(path, key, app):
    """A mesh sent back from Unreal or Unity: into 'ShipMesh from <App>', replacing what the
    same app sent for this model before. The originals in the scene are not touched."""
    name = APP_NAMES.get(app, app.title())
    if not os.path.isfile(path):
        return f"{name}: file not found: {path}"
    tag = f"{app}:{key}"
    for o in [o for o in bpy.data.objects if o.get(BACK_PROP) == tag]:
        data = o.data
        bpy.data.objects.remove(o)
        if data is not None and getattr(data, "users", 1) == 0 and isinstance(data, bpy.types.Mesh):
            bpy.data.meshes.remove(data)
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    coll_name = f"ShipMesh from {name}"
    coll = bpy.data.collections.get(coll_name) or bpy.data.collections.new(coll_name)
    if coll.name not in bpy.context.scene.collection.children:
        bpy.context.scene.collection.children.link(coll)
    for o in new:
        o[BACK_PROP] = tag
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    return f"{name}: '{key}' back in Blender ({len(new)} object(s) in '{coll_name}')"


def receive_all(only=None):
    """Process the waiting messages (`only`: a test on the message). Returns the number handled."""
    count = 0
    for path, msg in my_messages():
        if only is not None and not only(msg):
            continue
        try:
            log(handle(msg))
        except Exception as ex:  # a bad message must not stop the timer
            log(f"Link error: {ex}")
        link.done(path)
        count += 1
    return count


def run_undoable(fn, message):
    """Run a data change from the timer as a proper undo step. Changing data from a timer
    without one leaves Ctrl+Z restoring a state Blender never recorded, which can crash it."""
    wm = getattr(bpy.context, "window_manager", None)
    win = wm.windows[0] if wm and wm.windows else None
    if win is None:  # background / tests: no undo stack anyway
        return fn()

    def push(text):
        try:
            bpy.ops.ed.undo_push(message=text)
        except Exception as ex:  # noqa: BLE001 - never lose the data over the undo step
            log(f"Undo step not recorded: {ex}")

    with bpy.context.temp_override(window=win, screen=win.screen):
        push(f"Before {message}")
        n = fn()
        push(message)
    return n


def receive_undoable():
    return run_undoable(receive_all, "ShipMesh: textures from Painter")


_last_status = [0.0]
_shown = [None]


def poll():
    """bpy.app.timers callback: heartbeat + inbox."""
    try:
        now = time.time()
        if now - _last_status[0] > 2.0:
            link.write_status(APP, {"version": bpy.app.version_string, "instance": INSTANCE})
            link.write_status(APP + "_" + INSTANCE)  # per-session heartbeat for reply addressing
            _last_status[0] = now
        scene = getattr(bpy.context, "scene", None) or (bpy.data.scenes[0] if bpy.data.scenes else None)
        msgs = [m for _p, m in my_messages()]
        s = scene.sfe if scene is not None else None

        def auto(m):
            if m.get("action") in REQUESTS:
                return True
            return s is not None and (s.maya_auto_receive if m.get("action") == "scene" else s.link_auto_receive)
        if any(auto(m) for m in msgs):
            run_undoable(lambda: receive_all(auto), "ShipMesh: from Painter / Maya")
        waiting = sum(1 for m in msgs if not auto(m))
        state["waiting"] = waiting
        by = {}
        for m in msgs:
            if not auto(m):
                by[m.get("from")] = by.get(m.get("from"), 0) + 1
        if scene is not None and not scene.sfe.zb_auto_receive and zbrush_link.pending():
            by["zbrush"] = 1
        state["waiting_by"] = by
        zbrush_link.running_cached()  # refresh for the panel header, off the draw call
        if scene is not None and scene.sfe.zb_auto_receive and zbrush_link.pending():
            run_undoable(zbrush_link.receive_pending, "ShipMesh: from ZBrush")
        shown = (waiting, tuple(sorted(by.items(), key=str)), state["last"], link.alive("painter"), link.alive("maya"), zbrush_link.state["running"])
        if shown != _shown[0]:
            _shown[0] = shown
            _redraw()
    except Exception as ex:  # keep the timer alive
        log(f"Link error: {ex}")
    return POLL_SECONDS


def start():
    auto_update_plugin()
    try:
        from . import link_marmoset
        if link_marmoset.auto_update():
            log("Marmoset plugin updated - in Toolbag run Plugins > ShipMesh Link again")
    except OSError as ex:
        log(f"Marmoset: could not update the plugin ({ex})")
    try:
        from . import link_c4d
        if link_c4d.auto_update():
            log("C4D plugin updated - restart Cinema 4D to load it")
    except OSError as ex:
        log(f"C4D: could not update the plugin ({ex})")
    try:
        from . import link_unreal
        if link_unreal.auto_update():
            log("Unreal script updated - restart the Unreal editor to load it")
    except OSError as ex:
        log(f"Unreal: could not update the script ({ex})")
    try:
        link_maya.auto_update()
    except OSError as ex:
        log(f"Maya: could not update the plugin ({ex})")
    try:  # ZBrush's GoZ button needs a "Blender" target; GoB is not required for it
        if zbrush_link.goz_installed():
            zbrush_link.ensure_blender_app()
    except OSError as ex:
        log(f"ZBrush: could not register Blender for GoZ ({ex})")
    if not bpy.app.timers.is_registered(poll):
        bpy.app.timers.register(poll, first_interval=POLL_SECONDS, persistent=True)


def stop():
    if bpy.app.timers.is_registered(poll):
        bpy.app.timers.unregister(poll)
    try:
        os.remove(os.path.join(link.root(), "status", APP + "_" + INSTANCE + ".json"))
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Painter plugin install
# ---------------------------------------------------------------------------

def documents_dir():
    """The real Documents folder (on Windows it can be moved, e.g. into OneDrive)."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                            ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]
            # FOLDERID_Documents {FDD39AD0-238F-46AF-ADB4-6C85480369C7}
            fid = GUID(0xFDD39AD0, 0x238F, 0x46AF,
                       (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
            out = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(out)) == 0:
                path = out.value
                ctypes.windll.ole32.CoTaskMemFree(out)
                return path
        except Exception:  # noqa: BLE001 - fall back to the usual place
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def painter_startup_dir():
    return os.path.join(documents_dir(), "Adobe", "Adobe Substance 3D Painter", "python", "startup")


def plugin_source():
    return os.path.join(os.path.dirname(__file__), "companions", "painter", PLUGIN_FILE)


def plugin_installed():
    return os.path.isfile(os.path.join(painter_startup_dir(), PLUGIN_FILE))


def _plugin_version(path):
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(r'^PLUGIN_VERSION = "([^"]+)"', f.read(), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


def bundled_plugin_version():
    return _plugin_version(plugin_source())


def installed_plugin_version():
    return _plugin_version(os.path.join(painter_startup_dir(), PLUGIN_FILE))


def auto_update_plugin():
    """Keep the copy in Painter's startup folder in step with this add-on. Only an
    existing install is updated; the first install stays a button press."""
    try:
        installed = installed_plugin_version() if plugin_installed() else None
        if installed is not None and installed != bundled_plugin_version():
            install_painter_plugin()
            log(f"Painter Link updated to {bundled_plugin_version()} - restart Painter")
            return True
    except OSError as ex:
        log(f"Could not update the Painter plugin: {ex}")
    return False


def painter_needs_restart():
    """Painter is running an older plugin than the one installed."""
    status = link.read_status("painter") or {}
    return link.alive("painter") and status.get("plugin", "") != bundled_plugin_version()


_installed = {"value": None, "checked": 0.0}


def plugin_installed_cached():
    """For the panel: checking the disk on every redraw is wasteful."""
    if time.time() - _installed["checked"] > 10.0:
        _installed["value"] = plugin_installed()
        _installed["checked"] = time.time()
    return _installed["value"]


def install_painter_plugin(target_dir=None):
    target_dir = target_dir or painter_startup_dir()
    os.makedirs(target_dir, exist_ok=True)
    dst = os.path.join(target_dir, PLUGIN_FILE)
    shutil.copyfile(plugin_source(), dst)
    _installed["checked"] = 0.0
    return dst
