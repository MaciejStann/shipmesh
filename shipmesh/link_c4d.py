"""Blender side of ShipMesh Link for Cinema 4D (2024+): send the export set as FBX with its
textures; the C4D plugin merges it into the open document and swaps it in place next time.
Same exchange folder and messages as the Painter Link; the plugin lives in companions/c4d."""
import glob
import os
import re
import shutil
import subprocess
import sys
import time

import bpy

from . import link

APP = "c4d"
PLUGIN_DIR = "shipmesh_link"
PLUGIN_FILE = "shipmesh_link.pyp"
C4D_FBX = {"path_mode": "ABSOLUTE"}  # C4D's importer finds the textures by their full path


def send(context, settings, objects):
    """Export for Cinema 4D and tell the plugin. Returns (ok, message, key)."""
    from . import link_blender
    objects = [o for o in objects if o.type == "MESH"]
    if not objects:
        return False, "Nothing to send - select meshes", ""
    objects, key = link_blender.painter_set(context, settings, objects)
    folder = link.asset_dir(key)
    os.makedirs(folder, exist_ok=True)
    final = os.path.join(folder, f"{key}.c4d.fbx")
    tmp = os.path.join(folder, f"{key}.c4d.sending.fbx")
    ok, msg = link_blender._export_for_painter(context, settings, objects, tmp,
                                               dict(link_blender.PAINTER_FBX, **C4D_FBX), "NONE")
    if not ok:
        return False, msg, key
    try:
        os.replace(tmp, final)
    except OSError as ex:
        return False, f"Could not replace {final}: {ex}", key
    link.send(APP, "mesh", {"key": key, "mesh": final, "blend": bpy.data.filepath,
                            "reply_to": link_blender.INSTANCE}, "blender")
    text = f"C4D: sent '{key}' ({len(objects)} object(s))"
    link_blender.log(text)
    return True, text, key


# ---------------------------------------------------------------------------
# Cinema 4D and its plugin
# ---------------------------------------------------------------------------

def prefs_dirs():
    """Every Cinema 4D preferences folder (one per version): %APPDATA%/Maxon/Maxon Cinema 4D <ver>_<id>."""
    if os.name == "nt":
        base = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Maxon")
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Preferences", "Maxon")
    else:
        return []
    return sorted(d for d in glob.glob(os.path.join(base, "Maxon Cinema 4D *")) if os.path.isdir(d))


def plugin_source():
    return os.path.join(os.path.dirname(__file__), "companions", "c4d", PLUGIN_FILE)


def plugin_paths():
    return [os.path.join(d, "plugins", PLUGIN_DIR, PLUGIN_FILE) for d in prefs_dirs()]


def installed():
    return any(os.path.isfile(p) for p in plugin_paths())


def _version_of(path):
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(r'^PLUGIN_VERSION = "([^"]+)"', f.read(), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


def install(targets=None):
    """Copy the plugin into every C4D version's plugins folder. Returns the paths written."""
    targets = targets if targets is not None else plugin_paths()
    if not targets:
        raise OSError("no Cinema 4D preferences folder found - start Cinema 4D once first")
    for dst in targets:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(plugin_source(), dst)
    return targets


def auto_update():
    want = _version_of(plugin_source())
    stale = [p for p in plugin_paths() if os.path.isfile(p) and _version_of(p) != want]
    if stale:
        install(stale)
    return bool(stale)


def c4d_executable(prefs_path=""):
    """Path from the preferences, else the newest 'Maxon Cinema 4D <year>' install."""
    if prefs_path and os.path.exists(bpy.path.abspath(prefs_path)):
        return bpy.path.abspath(prefs_path)
    if os.name == "nt":
        base = os.environ.get("ProgramFiles", r"C:\Program Files")
        found = []
        for d in glob.glob(os.path.join(base, "Maxon Cinema 4D *")):
            exe = os.path.join(d, "Cinema 4D.exe")
            m = re.search(r"(\d{4})", os.path.basename(d))
            if os.path.isfile(exe) and m:
                found.append((int(m.group(1)), exe))
        return max(found)[1] if found else ""
    if sys.platform == "darwin":
        apps = sorted(glob.glob("/Applications/Maxon Cinema 4D */Cinema 4D.app"))
        return apps[-1] if apps else ""
    return ""


_launched = [0.0]
LAUNCH_GRACE = 120.0


def launch_if_needed(prefs_path=""):
    """Start Cinema 4D unless its plugin answers. Returns (started, note for the user)."""
    if link.alive(APP):
        return False, ""
    if not installed():
        return False, "install the C4D plugin first (ShipMesh > Link > Cinema 4D)"
    if _running():
        return False, "restart Cinema 4D once so it loads the plugin"
    exe = c4d_executable(prefs_path)
    if not exe:
        return False, "start Cinema 4D - the mesh waits for it"
    if time.time() - _launched[0] < LAUNCH_GRACE:
        return False, "Cinema 4D is starting"
    _launched[0] = time.time()
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-a", exe], env=link.clean_env())
        else:
            subprocess.Popen([exe], cwd=os.path.dirname(exe) or None, env=link.clean_env())
    except OSError as ex:
        return False, f"could not start Cinema 4D ({ex})"
    return True, "starting Cinema 4D"


def _running():
    if os.name != "nt":
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Cinema 4D.exe", "/FO", "CSV", "/NH"],
                             capture_output=True, timeout=5, stdin=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return b"cinema 4d.exe" in (out or b"").lower()
