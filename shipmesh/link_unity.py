"""Blender side of ShipMesh Link for Unity: send the export set as FBX (Unity's axes and scale)
plus its textures; the editor script in the project (companions/unity) copies them into
Assets/ShipMesh/<name> and places the model once. Default project: ShipMesh's own empty one."""
import glob
import os
import re
import shutil
import subprocess
import sys
import time

import bpy

from . import link

APP = "unity"
SCRIPT_FILE = "ShipMeshLink.cs"
LINK_PROJECT = "ShipMesh_Link"


def send(context, settings, objects, project=""):
    """Export for Unity, put the editor script into the project, tell it. Returns (ok, message, key)."""
    from . import link_blender, link_marmoset
    objects = [o for o in objects if o.type == "MESH"]
    if not objects:
        return False, "Nothing to send - select meshes", ""
    objects, key = link_blender.painter_set(context, settings, objects)
    folder = link.asset_dir(key)
    os.makedirs(folder, exist_ok=True)
    final = os.path.join(folder, f"{key}.unity_link.fbx")
    tmp = os.path.join(folder, f"{key}.unity_link.sending.fbx")
    fbx = dict(link_blender.PAINTER_FBX, **link_blender._UNITY)  # Unity: Y up, scale 1, no -90 on X
    ok, msg = link_blender._export_for_painter(context, settings, objects, tmp, fbx, "SCALE")
    if not ok:
        return False, msg, key
    try:
        os.replace(tmp, final)
    except OSError as ex:
        return False, f"Could not replace {final}: {ex}", key
    maps = link_marmoset.material_maps(objects)
    textures = sorted({p for m in maps.values() for p in m.values()})
    materials = [dict(m, name=name) for name, m in maps.items()]
    try:
        ensure_project(project_path(project))
    except OSError as ex:
        return False, f"Could not prepare the Unity project: {ex}", key
    link.send(APP, "mesh", {"key": key, "mesh": final, "textures": textures, "materials": materials,
                            "blend": bpy.data.filepath}, "blender")
    text = f"Unity: sent '{key}' ({len(objects)} object(s), {len(textures)} texture(s))"
    link_blender.log(text)
    return True, text, key


# ---------------------------------------------------------------------------
# Projects, the editor script, starting Unity
# ---------------------------------------------------------------------------

def link_project_path():
    from . import link_blender
    return os.path.join(link_blender.documents_dir(), "Unity Projects", LINK_PROJECT)


def project_path(chosen=""):
    """Project folder: the one picked in the panel, else ShipMesh's own empty project."""
    if chosen:
        return os.path.normpath(bpy.path.abspath(chosen))
    return link_project_path()


def script_source():
    return os.path.join(os.path.dirname(__file__), "companions", "unity", SCRIPT_FILE)


def _version_of(path):
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(r'PLUGIN_VERSION = "([^"]+)"', f.read())
        return m.group(1) if m else ""
    except OSError:
        return ""


def ensure_project(path):
    """The project folder with Assets/Editor/ShipMeshLink.cs (copied again when the add-on has a
    newer one; Unity recompiles by itself). An empty folder becomes a new project on first open."""
    editor = os.path.join(path, "Assets", "Editor")
    os.makedirs(editor, exist_ok=True)
    dst = os.path.join(editor, SCRIPT_FILE)
    if _version_of(dst) != _version_of(script_source()):
        shutil.copyfile(script_source(), dst)
    return dst


def _project_version(path):
    try:
        with open(os.path.join(path, "ProjectSettings", "ProjectVersion.txt"), encoding="utf-8") as f:
            m = re.search(r"m_EditorVersion:\s*(\S+)", f.read())
        return m.group(1) if m else ""
    except OSError:
        return ""


def _version_key(v):
    return [int(x) for x in re.findall(r"\d+", v)]


def editors():
    """{version: Unity.exe} installed through Unity Hub."""
    out = {}
    if os.name == "nt":
        base = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Unity", "Hub", "Editor")
        for d in glob.glob(os.path.join(base, "*")):
            exe = os.path.join(d, "Editor", "Unity.exe")
            if os.path.isfile(exe):
                out[os.path.basename(d)] = exe
    elif sys.platform == "darwin":
        for d in glob.glob("/Applications/Unity/Hub/Editor/*"):
            app = os.path.join(d, "Unity.app")
            if os.path.isdir(app):
                out[os.path.basename(d)] = app
    return out


def editor_for(path):
    """The editor the project was made with, else the newest installed."""
    found = editors()
    want = _project_version(path)
    if want in found:
        return found[want]
    return found[max(found, key=_version_key)] if found else ""


def _running():
    if os.name != "nt":
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Unity.exe", "/FO", "CSV", "/NH"],
                             capture_output=True, timeout=5, stdin=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return b"unity.exe" in (out or b"").lower()


_launched = [0.0]
LAUNCH_GRACE = 240.0


def launch_if_needed(chosen=""):
    """Open the project in Unity unless its Link answers. Returns (started, note for the user)."""
    if link.alive(APP):
        return False, ""
    path = project_path(chosen)
    if _running():
        return False, (f"Unity is open with another project - open {os.path.basename(path)} "
                       "(its script is already in Assets/Editor)")
    if time.time() - _launched[0] < LAUNCH_GRACE:
        return False, "Unity is starting"
    exe = editor_for(path)
    if not exe:
        return False, "no Unity editor found (Unity Hub > Installs)"
    _launched[0] = time.time()
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-a", exe, "--args", "-projectPath", path], env=link.clean_env())
        else:
            subprocess.Popen([exe, "-projectPath", path], cwd=os.path.dirname(exe), env=link.clean_env())
    except OSError as ex:
        return False, f"could not start Unity ({ex})"
    new = not _project_version(path)
    return True, (f"opening {os.path.basename(path)} in Unity"
                  + (" (new project: the first start takes a few minutes)" if new else ""))
