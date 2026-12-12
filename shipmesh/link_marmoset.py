"""Blender side of ShipMesh Link for Marmoset Toolbag 5: send a mesh for rendering (with the
textures wired in its materials) or a low/high set into a Baker. Same exchange folder and
messages as the Painter Link; the Toolbag plugin lives in companions/marmoset."""
import os
import re
import shutil
import subprocess
import sys
import time

import bpy

from . import export_core, link

APP = "marmoset"
PLUGIN_FILE = "ShipMesh Link.py"   # the name Toolbag shows in its Plugins menu
MODES = ("RENDER", "BAKE")


# ---------------------------------------------------------------------------
# Textures from Blender materials
# ---------------------------------------------------------------------------

def _image_into(socket, depth=0):
    """Path of the image feeding `socket`, through simple nodes (Normal Map, Separate Color...)."""
    if socket is None or not socket.is_linked or depth > 4:
        return ""
    node = socket.links[0].from_node
    if node.type == "TEX_IMAGE":
        img = node.image
        if img is None or img.packed_file is not None or not img.filepath:
            return ""
        path = bpy.path.abspath(img.filepath, library=img.library)
        return os.path.normpath(path) if os.path.isfile(path) else ""
    for name in ("Color", "Image", "Height", "Input"):
        inp = node.inputs.get(name)
        if inp is not None:
            found = _image_into(inp, depth + 1)
            if found:
                return found
    for inp in node.inputs:
        found = _image_into(inp, depth + 1)
        if found:
            return found
    return ""


# Principled BSDF input -> Toolbag map
_MAPS = (("Base Color", "albedo"), ("Roughness", "roughness"), ("Metallic", "metalness"),
         ("Normal", "normal"), ("Alpha", "alpha"))


def material_maps(objects):
    """{material name: {albedo/roughness/metalness/normal/alpha: image path}} for the objects."""
    out = {}
    for o in objects:
        for slot in getattr(o, "material_slots", []):
            mat = slot.material
            if mat is None or mat.name in out or not mat.use_nodes:
                continue
            bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            maps = {}
            if bsdf is not None:
                for socket, key in _MAPS:
                    path = _image_into(bsdf.inputs.get(socket))
                    if path:
                        maps[key] = path
            out[mat.name] = maps
    return out


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------

def send(context, settings, objects, mode="RENDER"):
    """Export for Toolbag and tell the plugin. Returns (ok, message, key)."""
    from . import link_blender
    objects = [o for o in objects if o.type == "MESH"]
    if not objects:
        return False, "Nothing to send - select meshes", ""
    self_baked = []
    if mode == "BAKE":
        pool, character = link_blender.character_set(context, objects)  # a rig part brings the whole rig
        for o in objects:  # picking only the low (or high) half still brings its pair
            part = export_core.lh_split(o.name)[0].lower()
            pool += [x for x in context.view_layer.objects if x.type == "MESH" and x not in pool
                     and export_core.lh_split(x.name)[0].lower() == part and export_core.lh_split(x.name)[1]]
        lows, highs, others = export_core.lh_groups(pool)
        lows = lows + others  # no suffix = a low poly
        have_high = {export_core.lh_split(h.name)[0].lower() for h in highs}
        self_baked = [o for o in lows if export_core.lh_split(o.name)[0].lower() not in have_high]
        base = settings.file_name.strip() or character or export_core.lh_split(lows[0].name)[0]
        key = link.safe_key(base)
        tag = "bake"
        objects = lows + highs
    else:
        objects, key = link_blender.painter_set(context, settings, objects)
        tag = "marmoset"
    folder = link.asset_dir(key)
    os.makedirs(folder, exist_ok=True)
    final = os.path.join(folder, f"{key}.{tag}.fbx")
    tmp = os.path.join(folder, f"{key}.{tag}.sending.fbx")
    with _low_to_low(context, objects, self_baked) as export_objects:
        ok, msg = link_blender._export_for_painter(context, settings, export_objects, tmp,
                                                   link_blender.PAINTER_FBX, "NONE")
    if not ok:
        return False, msg, key
    try:
        os.replace(tmp, final)
    except OSError as ex:  # Toolbag may hold the previous file
        return False, f"Could not replace {final}: {ex}", key
    payload = {"key": key, "mesh": final, "mode": mode, "blend": bpy.data.filepath,
               "reply_to": link_blender.INSTANCE}
    if mode == "RENDER":
        payload["materials"] = material_maps(objects)
    else:
        payload["bake_dir"] = os.path.join(folder, "bake")
        payload["low_to_low"] = [o.name for o in self_baked]
    link.send(APP, "mesh", payload, "blender")
    what = "Baker" if mode == "BAKE" else "scene"
    text = f"Marmoset: sent '{key}' ({len(objects)} object(s)) to the {what}"
    if self_baked:
        text += f", low to low: {len(self_baked)} part(s) without a *_high bake onto themselves"
    link_blender.log(text)
    return True, text, key


class _low_to_low:
    """Parts without a *_high go out twice: as <part>_low and <part>_high (the same mesh), so
    Toolbag's Baker pairs them and bakes the low onto itself (AO, curvature, thickness...),
    like Painter does when there is no high poly. Temporary objects, removed afterwards."""

    def __init__(self, context, objects, self_baked):
        self.context, self.objects, self.self_baked = context, list(objects), list(self_baked)
        self.temp, self.renamed = [], []

    def __enter__(self):
        if not self.self_baked:
            return self.objects
        out = [o for o in self.objects if o not in self.self_baked]
        coll = self.context.scene.collection
        for o in self.self_baked:
            part = export_core.lh_split(o.name)[0]
            self.renamed.append((o, o.name))
            o.name = "__shipmesh_tmp_" + o.name  # free the names for the two copies
            for suffix in ("_low", "_high"):
                c = o.copy()
                c.name = part + suffix
                coll.objects.link(c)
                self.temp.append(c)
                out.append(c)
        return out

    def __exit__(self, *exc):
        for c in self.temp:
            bpy.data.objects.remove(c)
        for o, name in self.renamed:
            o.name = name
        return False


# ---------------------------------------------------------------------------
# Toolbag and its plugin
# ---------------------------------------------------------------------------

def plugins_dir():
    """Toolbag's per-user plugin folder (no admin rights needed, unlike data/plugin)."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "Marmoset Toolbag 5", "plugins")


def plugin_source():
    return os.path.join(os.path.dirname(__file__), "companions", "marmoset", "shipmesh_marmoset.py")


def plugin_path():
    return os.path.join(plugins_dir(), PLUGIN_FILE)


def installed():
    return os.path.isfile(plugin_path())


def _version_of(path):
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(r'^PLUGIN_VERSION = "([^"]+)"', f.read(), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


def install(target=None):
    folder = target or plugins_dir()
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, PLUGIN_FILE)
    shutil.copyfile(plugin_source(), dst)
    return dst


def auto_update():
    if installed() and _version_of(plugin_path()) != _version_of(plugin_source()):
        install()
        return True
    return False


def toolbag_executable(prefs_path=""):
    candidates = [prefs_path] if prefs_path else []
    if os.name == "nt":
        for env in ("ProgramFiles", "ProgramW6432"):
            base = os.environ.get(env)
            if base:
                candidates.append(os.path.join(base, "Marmoset", "Toolbag 5", "toolbag.exe"))
                candidates.append(os.path.join(base, "Marmoset Toolbag 5", "toolbag.exe"))
    elif sys.platform == "darwin":
        candidates.append("/Applications/Marmoset Toolbag 5.app")
    for c in candidates:
        if c and os.path.exists(bpy.path.abspath(c)):
            return bpy.path.abspath(c)
    return ""


_launched = [0.0]
LAUNCH_GRACE = 90.0


def launch_if_needed(prefs_path=""):
    """Start Toolbag with the plugin running unless the plugin already answers.
    Returns (started, note for the user)."""
    if link.alive(APP):
        return False, ""
    if not installed():
        return False, "install the Marmoset plugin first (ShipMesh > Link > Marmoset)"
    exe = toolbag_executable(prefs_path)
    if not exe:
        return False, "start Toolbag and run Plugins > ShipMesh Link"
    if _toolbag_running():
        return False, "in Toolbag run Plugins > ShipMesh Link once (it then waits for Blender)"
    if time.time() - _launched[0] < LAUNCH_GRACE:
        return False, "Toolbag is starting"
    _launched[0] = time.time()
    try:
        if sys.platform == "darwin" and exe.endswith(".app"):
            subprocess.Popen(["open", "-a", exe, "--args", plugin_path()], env=link.clean_env())
        else:
            subprocess.Popen([exe, plugin_path()], cwd=os.path.dirname(exe) or None, env=link.clean_env())
    except OSError as ex:
        return False, f"could not start Toolbag ({ex})"
    return True, "starting Toolbag"


def _toolbag_running():
    if os.name != "nt":
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq toolbag.exe", "/FO", "CSV", "/NH"],
                             capture_output=True, timeout=5, stdin=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return b"toolbag.exe" in (out or b"").lower()
