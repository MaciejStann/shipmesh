"""Blender side of ShipMesh Link for Unreal Engine 5: send the export set as FBX with its
textures; the editor script (companions/unreal) imports it into /Game/ShipMesh/<name> and
reimports over it next time. Same exchange folder and messages as the Painter Link."""
import glob
import os
import re
import shutil

import bpy

from . import link

APP = "unreal"
MODULE_FILE = "shipmesh_unreal.py"
INIT_FILE = "init_unreal.py"
INIT_BEGIN = "# ShipMesh Link (begin) - added by the ShipMesh Blender add-on"
INIT_END = "# ShipMesh Link (end)"
INIT_BLOCK = (INIT_BEGIN + "\n"
              "try:\n"
              "    import shipmesh_unreal\n"
              "    shipmesh_unreal.start()\n"
              "except Exception as _shipmesh_ex:\n"
              "    print('ShipMesh Link:', _shipmesh_ex)\n"
              + INIT_END + "\n")
UE_FBX = {"path_mode": "ABSOLUTE"}  # Unreal finds the textures by their full path


def send(context, settings, objects):
    """Export for Unreal and tell the editor script. Returns (ok, message, key)."""
    from . import link_blender
    objects = [o for o in objects if o.type == "MESH"]
    if not objects:
        return False, "Nothing to send - select meshes", ""
    objects, key = link_blender.painter_set(context, settings, objects)
    folder = link.asset_dir(key)
    os.makedirs(folder, exist_ok=True)
    final = os.path.join(folder, f"{key}.ue.fbx")
    tmp = os.path.join(folder, f"{key}.ue.sending.fbx")
    ok, msg = link_blender._export_for_painter(context, settings, objects, tmp,
                                               dict(link_blender.PAINTER_FBX, **UE_FBX), "NONE")
    if not ok:
        return False, msg, key
    try:
        os.replace(tmp, final)
    except OSError as ex:
        return False, f"Could not replace {final}: {ex}", key
    from . import link_marmoset
    materials = [dict(m, name=name) for name, m in link_marmoset.material_maps(objects).items()]
    link.send(APP, "mesh", {"key": key, "mesh": final, "materials": materials, "blend": bpy.data.filepath,
                            "reply_to": link_blender.INSTANCE}, "blender")
    text = f"Unreal: sent '{key}' ({len(objects)} object(s))"
    link_blender.log(text)
    return True, text, key


# ---------------------------------------------------------------------------
# The editor script
# ---------------------------------------------------------------------------

def python_dir():
    """Documents/UnrealEngine/Python: every project's editor looks here at start."""
    from . import link_blender
    return os.path.join(link_blender.documents_dir(), "UnrealEngine", "Python")


def module_source():
    return os.path.join(os.path.dirname(__file__), "companions", "unreal", MODULE_FILE)


def installed():
    return os.path.isfile(os.path.join(python_dir(), MODULE_FILE))


def _version_of(path):
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(r'^PLUGIN_VERSION = "([^"]+)"', f.read(), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


def install(folder=None):
    """Copy the module and hook it into init_unreal.py (your own lines there are kept)."""
    folder = folder or python_dir()
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, MODULE_FILE)
    shutil.copyfile(module_source(), dst)
    init = os.path.join(folder, INIT_FILE)
    text = ""
    if os.path.isfile(init):
        with open(init, encoding="utf-8") as f:
            text = f.read()
    if INIT_BEGIN in text and INIT_END in text:
        a = text.index(INIT_BEGIN)
        b = text.index(INIT_END) + len(INIT_END)
        text = text[:a] + INIT_BLOCK.rstrip("\n") + text[b:]
    else:
        text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + INIT_BLOCK
    with open(init, "w", encoding="utf-8") as f:
        f.write(text)
    return dst


def auto_update():
    dst = os.path.join(python_dir(), MODULE_FILE)
    if os.path.isfile(dst) and _version_of(dst) != _version_of(module_source()):
        install()
        return True
    return False


def editor_executable():
    """Newest UE_5.x install (only to tell whether Unreal is on this machine)."""
    if os.name != "nt":
        return ""
    base = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Epic Games")
    found = []
    for d in glob.glob(os.path.join(base, "UE_5.*")):
        exe = os.path.join(d, "Engine", "Binaries", "Win64", "UnrealEditor.exe")
        m = re.search(r"UE_5\.(\d+)", d)
        if os.path.isfile(exe) and m:
            found.append((int(m.group(1)), exe))
    return max(found)[1] if found else ""


# ---------------------------------------------------------------------------
# Projects and starting the editor
# ---------------------------------------------------------------------------

REQUIRED_PLUGINS = ("PythonScriptPlugin", "EditorScriptingUtilities")
LINK_PROJECT = "ShipMesh_Link"


def link_project_path():
    """ShipMesh's own empty project: Documents/Unreal Projects/ShipMesh_Link."""
    from . import link_blender
    return os.path.join(link_blender.documents_dir(), "Unreal Projects", LINK_PROJECT, LINK_PROJECT + ".uproject")


def create_link_project(path=None):
    """A blank project (no content, no code) with the Link's plugins on. Kept if it exists."""
    import json
    path = path or link_project_path()
    if os.path.isfile(path):
        return path
    exe = editor_executable()
    m = re.search(r"UE_(\d+\.\d+)", exe or "")
    os.makedirs(os.path.join(os.path.dirname(path), "Content"), exist_ok=True)
    data = {"FileVersion": 3, "EngineAssociation": m.group(1) if m else "", "Category": "", "Description": "",
            "Plugins": [{"Name": n, "Enabled": True} for n in REQUIRED_PLUGINS]}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent="\t")
    return path


def project_path(chosen=""):
    """The project to open: the one picked in the panel, else ShipMesh's own empty project."""
    if chosen:
        p = bpy.path.abspath(chosen)
        return p if os.path.isfile(p) else ""
    return link_project_path()


def _read_uproject(path):
    import json
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def missing_plugins(path):
    """Plugins the Link needs that the project does not enable ([] if all on or unknown)."""
    try:
        data = _read_uproject(path)
    except (OSError, ValueError):
        return []
    on = {p.get("Name") for p in data.get("Plugins", []) if p.get("Enabled")}
    return [p for p in REQUIRED_PLUGINS if p not in on]


def enable_plugins(path):
    """Switch the Link's plugins on in the .uproject (a backup is kept next to it)."""
    import json
    data = _read_uproject(path)
    plugins = data.setdefault("Plugins", [])
    changed = []
    for name in REQUIRED_PLUGINS:
        entry = next((p for p in plugins if p.get("Name") == name), None)
        if entry is None:
            plugins.append({"Name": name, "Enabled": True})
            changed.append(name)
        elif not entry.get("Enabled"):
            entry["Enabled"] = True
            changed.append(name)
    if changed:
        shutil.copyfile(path, path + ".shipmesh-backup")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent="\t")
    return changed


def _editor_for(project):
    """UnrealEditor.exe of the engine the project uses (EngineAssociation '5.7'), else the newest."""
    try:
        assoc = str(_read_uproject(project).get("EngineAssociation", ""))
    except (OSError, ValueError):
        assoc = ""
    if os.name == "nt" and re.fullmatch(r"\d+\.\d+", assoc):
        exe = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Epic Games", f"UE_{assoc}",
                           "Engine", "Binaries", "Win64", "UnrealEditor.exe")
        if os.path.isfile(exe):
            return exe
    return editor_executable()


def _editor_running():
    if os.name != "nt":
        return False
    import subprocess
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq UnrealEditor.exe", "/FO", "CSV", "/NH"],
                             capture_output=True, timeout=5, stdin=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return b"unrealeditor.exe" in (out or b"").lower()


_launched = [0.0]
LAUNCH_GRACE = 240.0  # the editor takes a while (shaders); don't open a second one meanwhile


def launch_if_needed(chosen_project=""):
    """Open the project in Unreal unless the Link answers. Returns (started, note for the user)."""
    import subprocess
    import time
    if link.alive(APP):
        return False, ""
    project = project_path(chosen_project)
    if _editor_running():
        return False, "Unreal is open but the Link does not answer - enable Python in the project and restart it"
    if time.time() - _launched[0] < LAUNCH_GRACE:
        return False, "Unreal is starting"
    if not project:
        return False, "the picked Unreal project does not exist"
    if project == link_project_path():
        try:
            create_link_project(project)
        except OSError as ex:
            return False, f"could not create the ShipMesh_Link project ({ex})"
    missing = missing_plugins(project)
    if missing:
        return False, f"{os.path.basename(project)} needs {', '.join(missing)} - Link > Unreal Engine > Enable"
    exe = _editor_for(project)
    if not exe:
        return False, "UnrealEditor.exe not found"
    _launched[0] = time.time()
    try:
        subprocess.Popen([exe, project], cwd=os.path.dirname(exe), env=link.clean_env())
    except OSError as ex:
        return False, f"could not start Unreal ({ex})"
    return True, f"opening {os.path.basename(project)} in Unreal (first start takes a while)"
