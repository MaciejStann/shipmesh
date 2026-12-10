"""Blender side of ShipMesh Link for Maya (2025+): send FBX, take back what Maya sends,
install the Maya plugin. Same exchange folder and messages as the Painter Link."""
import os
import re
import subprocess
import sys

import bpy

from . import fbx_merge, link

APP = "maya"
PLUGIN_FILE = "shipmesh_maya.py"
KEY_PROP = "shipmesh_maya_key"
COLLECTION = "ShipMesh from Maya"
USERSETUP_BEGIN = "# ShipMesh Link (begin) - added by the ShipMesh Blender add-on"
USERSETUP_END = "# ShipMesh Link (end)"
USERSETUP_BLOCK = (USERSETUP_BEGIN + "\n"
                   "try:\n"
                   "    import maya.utils as _shipmesh_utils\n"
                   "    _shipmesh_utils.executeDeferred('import shipmesh_maya; shipmesh_maya.start()')\n"
                   "except Exception as _shipmesh_ex:\n"
                   "    print('ShipMesh Link:', _shipmesh_ex)\n"
                   + USERSETUP_END + "\n")

TAKE = ("mesh", "materials", "rig", "anim")


def maya_name(name):
    """What Maya calls a node coming from FBX: only letters, digits and _."""
    out = re.sub(r"[^A-Za-z0-9_]", "_", name)
    return ("_" + out) if out[:1].isdigit() else out


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------

def _with_rig(objects):
    """The armatures the meshes are bound to (or parented to) come along."""
    out = list(objects)
    for o in objects:
        arms = [m.object for m in getattr(o, "modifiers", []) if m.type == "ARMATURE" and m.object]
        if o.parent is not None and o.parent.type == "ARMATURE":
            arms.append(o.parent)
        out += [a for a in arms if a not in out]
    return out


def send(context, objects, take, key=None, units="REAL"):
    """Export `objects` to FBX for Maya. take: what to include (mesh is always in).
    Returns (ok, message)."""
    from . import link_blender
    objects = [o for o in objects if o.type in {"MESH", "ARMATURE"}]
    if "rig" in take:
        objects = _with_rig(objects)
    else:
        objects = [o for o in objects if o.type == "MESH"]
    if not objects:
        return False, "Nothing to send - select meshes (and their rig)"
    key = link.safe_key(key or (context.view_layer.objects.active.name
                                if context.view_layer.objects.active in objects else objects[0].name))
    folder = link.asset_dir(key)
    os.makedirs(folder, exist_ok=True)
    final = os.path.join(folder, key + ".fbx")
    tmp = os.path.join(folder, key + ".sending.fbx")
    sel = [o for o in context.view_layer.objects if o.select_get()]
    active = context.view_layer.objects.active
    try:
        for o in context.view_layer.objects:
            o.select_set(o in objects)
        rig = "rig" in take
        types = {"MESH", "ARMATURE"} if rig else {"MESH"}
        # Clean transforms in Maya (scale 1, no -90 on X): the Y-up and m -> cm conversion goes
        # into the vertices. Rigs keep the usual root conversion - baking it into bones is unreliable.
        bpy.ops.export_scene.fbx(
            filepath=tmp, use_selection=True, object_types=types,
            global_scale=0.01 if units == "UNIT" else 1.0, apply_scale_options="FBX_SCALE_NONE",
            bake_space_transform=not rig, axis_forward="-Z", axis_up="Y",
            apply_unit_scale=True, use_mesh_modifiers=True, mesh_smooth_type="FACE",
            add_leaf_bones=False, use_armature_deform_only=False,
            bake_anim="anim" in take, bake_anim_use_all_actions=False, bake_anim_use_nla_strips=False,
            path_mode="ABSOLUTE" if "materials" in take else "STRIP", embed_textures=False)
    finally:
        for o in context.view_layer.objects:
            o.select_set(o in sel)
        context.view_layer.objects.active = active
    os.replace(tmp, final)
    for o in objects:
        o[KEY_PROP] = key
    names = {maya_name(o.name): o.name for o in objects}
    link.send(APP, "scene", {"key": key, "fbx": final, "take": sorted(take), "names": names, "units": units,
                             "reply_to": link_blender.INSTANCE, "blend": bpy.data.filepath}, "blender")
    msg = f"Sent '{key}' to Maya ({len(objects)} object(s): {', '.join(sorted(take))})"
    link_blender.log("Maya: " + msg)
    return True, msg


# ---------------------------------------------------------------------------
# Receiving (called from link_blender.handle for action "scene")
# ---------------------------------------------------------------------------

def handle(msg, take):
    path = msg.get("fbx", "")
    if not os.path.isfile(path):
        return f"Maya: file not found: {path}"
    sent = set(msg.get("take") or TAKE)
    use = set(take) & (sent | {"mesh"})
    names = {k: v for k, v in (msg.get("names") or {}).items()}
    # Maya keeps the names we sent; map them back to the Blender objects of this asset
    for o in bpy.data.objects:
        if o.get(KEY_PROP) == msg.get("key"):
            names.setdefault(maya_name(o.name), o.name)
    scale = 100.0 if msg.get("units") == "UNIT" else 1.0
    text = fbx_merge.merge(path, use, names, COLLECTION, tag=(KEY_PROP, msg.get("key", "")),
                           global_scale=scale, bake="rig" not in sent)
    return f"Maya: {text} (took: {', '.join(sorted(use)) or 'nothing'})"


# ---------------------------------------------------------------------------
# Maya plugin install
# ---------------------------------------------------------------------------

def maya_app_dir():
    if os.environ.get("MAYA_APP_DIR"):
        return os.environ["MAYA_APP_DIR"]
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Preferences", "Autodesk", "maya")
    if os.name == "nt":
        from . import link_blender
        return os.path.join(link_blender.documents_dir(), "maya")
    return os.path.join(os.path.expanduser("~"), "maya")


def scripts_dir():
    """Shared by every Maya version: maya/scripts."""
    return os.path.join(maya_app_dir(), "scripts")


def plugin_source():
    return os.path.join(os.path.dirname(__file__), "companions", "maya", PLUGIN_FILE)


def _version_of(path):
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(r'PLUGIN_VERSION\s*=\s*"([^"]+)"', f.read())
        return m.group(1) if m else ""
    except OSError:
        return ""


def installed():
    return os.path.isfile(os.path.join(scripts_dir(), PLUGIN_FILE))


def install(target=None):
    """Copy the plugin into maya/scripts and start it from userSetup.py (kept idempotent)."""
    folder = target or scripts_dir()
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, PLUGIN_FILE)
    with open(plugin_source(), encoding="utf-8") as f:
        code = f.read()
    tmp = dst + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(code)
    os.replace(tmp, dst)
    setup = os.path.join(folder, "userSetup.py")
    text = ""
    if os.path.isfile(setup):
        with open(setup, encoding="utf-8") as f:
            text = f.read()
    if USERSETUP_BEGIN in text:
        start = text.index(USERSETUP_BEGIN)
        end = text.index(USERSETUP_END, start) + len(USERSETUP_END)
        text = text[:start] + USERSETUP_BLOCK.rstrip("\n") + text[end:]
    else:
        text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + USERSETUP_BLOCK
    with open(setup, "w", encoding="utf-8") as f:
        f.write(text)
    return dst


def auto_update():
    """Refresh an installed plugin when the add-on carries a newer one (Maya reloads it by itself)."""
    dst = os.path.join(scripts_dir(), PLUGIN_FILE)
    if os.path.isfile(dst) and _version_of(dst) != _version_of(plugin_source()):
        install()
        return True
    return False


def maya_executable():
    if os.name != "nt":
        return ""
    base = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Autodesk")
    try:
        versions = sorted((d for d in os.listdir(base) if re.fullmatch(r"Maya\d{4}", d)), reverse=True)
    except OSError:
        return ""
    for d in versions:
        exe = os.path.join(base, d, "bin", "maya.exe")
        if os.path.isfile(exe):
            return exe
    return ""


def maya_running():
    if os.name != "nt":
        return None
    try:
        proc = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, timeout=5,
                              stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    out = (proc.stdout or b"").lower()
    return (b'"maya.exe"' in out) if out else None


def _watch(proc, exe):
    """Tell in the log if the Maya we started quits right away (it then never shows a window)."""
    from . import link_blender
    link_blender.log(f"Maya: started {exe} (pid {getattr(proc, 'pid', '?')})")
    checks = [0]

    def check():
        checks[0] += 1
        code = proc.poll() if hasattr(proc, "poll") else None
        if code is not None:
            link_blender.log(f"Maya: maya.exe quit at start (exit code {code}) - start Maya yourself and send again")
            return None
        if link.alive(APP):
            link_blender.log("Maya: up and linked")
            return None
        return 5.0 if checks[0] < 36 else None  # watch for 3 minutes
    try:
        bpy.app.timers.register(check, first_interval=5.0)
    except Exception:  # noqa: BLE001 - no timers headless
        pass


_launched = [0.0]
LAUNCH_GRACE = 120.0  # Maya takes a while to start: no second one meanwhile


def maya_up():
    """Maya runs and its Link answers (a Maya that is closing says so in its status)."""
    status = link.read_status(APP) or {}
    if status.get("closed") or not link.alive(APP):
        return False
    return maya_running() is not False


def launch_if_needed():
    """Start Maya unless it runs. Returns (started, reason) - the reason goes into the report."""
    import time
    if maya_up():
        return False, ""
    if time.time() - _launched[0] < LAUNCH_GRACE:
        return False, "Maya is starting"
    if maya_running():
        return False, "Maya is running but its Link does not answer - install the plugin and restart Maya"
    exe = maya_executable()
    if not exe:
        return False, "maya.exe not found in Program Files\\Autodesk - start Maya yourself"
    if not installed():
        return False, f"Maya plugin not installed ({scripts_dir()}) - Link > Maya > Install"
    _launched[0] = time.time()
    # A clean environment: Blender's own Python/Qt variables must not leak into Maya,
    # which has its own Python and Qt and can quit at start when it picks up Blender's.
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("PYTHON", "QT_", "QML", "BLENDER", "TCL_", "TK_"))}
    try:
        proc = subprocess.Popen([exe], cwd=os.path.dirname(exe), env=env, close_fds=True,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    except OSError as ex:
        return False, f"could not start {exe}: {ex}"
    _watch(proc, exe)
    return True, "starting Maya"
