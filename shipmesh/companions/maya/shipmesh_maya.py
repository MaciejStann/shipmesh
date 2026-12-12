"""ShipMesh Link for Autodesk Maya (2025+).

Installed by the ShipMesh Blender add-on into maya/scripts and started from userSetup.py,
so it runs by itself every time Maya starts:

- Blender sends meshes -> imported in merge mode: objects that came from Blender before
                          are updated in place, new ones are added.
- ShipMesh menu > Send selection to Blender (or the Link window) -> FBX to Blender, with
  the parts you tick: materials + textures, rig + skin, animation.

Exchange: files in a shared folder, same protocol as shipmesh/link.py in the add-on.
"""
import json
import os
import re
import sys
import time
import uuid

APP = "maya"
PLUGIN_VERSION = "0.13.1"  # bumped with every change; Blender updates the installed copy
POLL_MS = 1000
STARTUP_WINDOW = 180  # seconds: a new scene opened this soon after start gets the last import again
PROTOCOL = 1
ALIVE_SECONDS = 5.0
WINDOW = "ShipMeshLinkWorkspace"
MENU = "shipMeshMenu"
OPTIONS = (("materials", "Materials + textures", True), ("rig", "Rig + skin", True), ("anim", "Animation", False))


# ---------------------------------------------------------------------------
# Protocol (keep in sync with shipmesh/link.py)
# ---------------------------------------------------------------------------

def root():
    custom = os.environ.get("SHIPMESH_LINK_DIR")
    if custom:
        return custom
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "ShipMesh", "Link")


_TRANSLIT = str.maketrans({"ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ß": "ss", "æ": "ae", "Æ": "AE"})


def safe_key(key):
    """Asset key usable as a folder name ('Pianka Żółta' -> 'Pianka_Zolta')."""
    import unicodedata
    key = (key or "").strip().translate(_TRANSLIT)
    key = unicodedata.normalize("NFKD", key).encode("ascii", "ignore").decode("ascii")
    key = re.sub(r"[^A-Za-z0-9_.-]+", "_", key).strip("._")
    return key or "asset"


def inbox(app):
    return os.path.join(root(), app, "inbox")


def asset_dir(key):
    return os.path.join(root(), "assets", safe_key(key))


def _write_json_atomic(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def send(to_app, action, payload, from_app=APP):
    msg_id = f"{time.time_ns()}_{uuid.uuid4().hex[:6]}"
    msg = dict(payload, protocol=PROTOCOL, id=msg_id, action=action, to=to_app, time=time.time())
    msg["from"] = from_app
    _write_json_atomic(os.path.join(inbox(to_app), msg_id + ".json"), msg)
    return msg_id


def receive(app=APP):
    folder = inbox(app)
    if not os.path.isdir(folder):
        return []
    out = []
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(folder, name)
        try:
            with open(path, encoding="utf-8") as f:
                msg = json.load(f)
        except (OSError, ValueError):
            done(path)
            continue
        if msg.get("protocol") != PROTOCOL:
            done(path)
            continue
        out.append((path, msg))
    return out


def done(path):
    try:
        os.remove(path)
    except OSError:
        pass


def write_status(app=APP, info=None):
    _write_json_atomic(os.path.join(root(), "status", app + ".json"),
                       dict(info or {}, app=app, time=time.time(), protocol=PROTOCOL))


def alive(app, max_age=ALIVE_SECONDS):
    try:
        with open(os.path.join(root(), "status", app + ".json"), encoding="utf-8") as f:
            status = json.load(f)
    except (OSError, ValueError):
        return False
    return time.time() - status.get("time", 0) < max_age


# ---------------------------------------------------------------------------
# Maya API (thin, so the logic below can be tested without Maya)
# ---------------------------------------------------------------------------

class MayaAPI:
    def __init__(self):
        import maya.cmds as cmds
        import maya.mel as mel
        self.cmds, self.mel = cmds, mel

    def _fbx(self):
        if not self.cmds.pluginInfo("fbxmaya", query=True, loaded=True):
            self.cmds.loadPlugin("fbxmaya", quiet=True)

    @staticmethod
    def _q(path):
        return '"' + path.replace("\\", "/") + '"'

    def import_fbx(self, path, skins=True):
        """Merge: nodes with the same names are updated, new ones added."""
        self._fbx()
        m = self.mel.eval
        m("FBXResetImport")
        m("FBXImportMode -v merge")  # merge = update same-named nodes AND add new ones (exmerge only updates)
        m(f"FBXImportSkins -v {'true' if skins else 'false'}")
        m(f"FBXImportShapes -v {'true' if skins else 'false'}")
        m("FBXImportCameras -v false")
        m("FBXImportLights -v false")
        m("FBXImport -f " + self._q(path))

    def export_fbx(self, path, nodes, take):
        self._fbx()
        m = self.mel.eval
        rig, anim = "rig" in take, "anim" in take
        m("FBXResetExport")
        m("FBXExportSmoothingGroups -v true")
        m("FBXExportTangents -v false")
        m("FBXExportSmoothMesh -v false")
        m(f"FBXExportSkins -v {'true' if rig else 'false'}")
        m(f"FBXExportShapes -v {'true' if rig else 'false'}")
        m(f"FBXExportBakeComplexAnimation -v {'true' if anim else 'false'}")
        m(f'FBXProperty "Export|IncludeGrp|Animation" -v {"true" if anim else "false"}')
        m("FBXExportEmbeddedTextures -v false")
        m("FBXExportInputConnections -v false")
        m("FBXExportCameras -v false")
        m("FBXExportLights -v false")
        sel = self.cmds.ls(selection=True, long=True) or []
        self.cmds.select(nodes, replace=True)
        try:
            m("FBXExport -f " + self._q(path) + " -s")
        finally:
            self.cmds.select(sel, replace=True) if sel else self.cmds.select(clear=True)

    def selection(self):
        return self.cmds.ls(selection=True, transforms=True) or []

    def with_skeleton(self, nodes):
        """Joints the selected meshes are skinned to come along with them."""
        out = list(nodes)
        for n in nodes:
            for sc in self.cmds.ls(self.cmds.listHistory(n) or [], type="skinCluster") or []:
                for j in self.cmds.skinCluster(sc, query=True, influence=True) or []:
                    top = j
                    while True:
                        p = self.cmds.listRelatives(top, parent=True, type="joint")
                        if not p:
                            break
                        top = p[0]
                    if top not in out:
                        out.append(top)
        return out

    def scene_get(self, key):
        v = self.cmds.fileInfo(key, query=True)
        return v[0] if v else ""

    def scene_set(self, key, value):
        self.cmds.fileInfo(key, value)


# ---------------------------------------------------------------------------
# Logic
# ---------------------------------------------------------------------------

class LinkCore:
    def __init__(self, api, log=print):
        self.api = api
        self.log = log
        self.take = {k for k, _label, on in OPTIONS if on}
        self.started = time.time()
        self.last_import = None  # (message, time) while Maya may still swap the scene

    def on_new_scene(self):
        """Maya started by Blender imports the mesh, then its start (Home screen > New scene,
        a default scene, a template) swaps in an empty scene. Import it again into that one."""
        if not self.last_import:
            return False
        msg, _when = self.last_import
        self.last_import = None
        if time.time() - self.started > STARTUP_WINDOW:
            return False
        self.log(f"Maya opened a new scene - importing '{msg.get('key') or 'asset'}' again")
        self.handle_scene(msg, remember=False)
        return True

    def poll(self):
        try:
            write_status(APP, {"plugin": PLUGIN_VERSION})
        except OSError:
            pass
        for path, msg in receive(APP):
            try:
                if msg.get("action") == "scene":
                    self.handle_scene(msg)
                else:
                    self.log(f"Ignored '{msg.get('action')}' from {msg.get('from')}")
            except Exception as ex:  # noqa: BLE001 - one bad message must not block the rest
                self.log(f"Could not import: {ex}")
            done(path)

    def handle_scene(self, msg, remember=True):
        fbx = msg.get("fbx", "")
        if not os.path.isfile(fbx):
            self.log(f"File not found: {fbx}")
            return
        self.api.import_fbx(fbx, skins="rig" in (msg.get("take") or []))
        key = msg.get("key") or "asset"
        self.api.scene_set("shipmesh_key", key)
        self.api.scene_set("shipmesh_names", json.dumps(msg.get("names") or {}))
        self.api.scene_set("shipmesh_reply_to", msg.get("reply_to") or "")
        self.api.scene_set("shipmesh_blend", msg.get("blend") or "")
        self.api.scene_set("shipmesh_units", msg.get("units") or "REAL")
        self.log(f"'{key}' from Blender: {', '.join(sorted(msg.get('names') or {})) or 'objects'}")
        if remember and time.time() - self.started < STARTUP_WINDOW:
            self.last_import = (msg, time.time())

    def send_to_blender(self, nodes=None):
        nodes = list(nodes or self.api.selection())
        if not nodes:
            self.log("Select what to send first")
            return None
        if "rig" in self.take:
            nodes = self.api.with_skeleton(nodes)
        try:
            names = json.loads(self.api.scene_get("shipmesh_names") or "{}")
        except ValueError:
            names = {}
        key = self.api.scene_get("shipmesh_key") if any(n in names for n in nodes) else ""
        key = safe_key(key or nodes[0].split("|")[-1])
        folder = asset_dir(key)
        os.makedirs(folder, exist_ok=True)
        final = os.path.join(folder, key + "_from_maya.fbx")
        tmp = os.path.join(folder, key + "_from_maya.sending.fbx")
        self.api.export_fbx(tmp, nodes, self.take)
        os.replace(tmp, final)
        reply = {"reply_to": self.api.scene_get("shipmesh_reply_to"), "blend": self.api.scene_get("shipmesh_blend")}
        send("blender", "scene", dict(reply, key=key, fbx=final, take=sorted(self.take | {"mesh"}), names=names,
                                      units=self.api.scene_get("shipmesh_units") or "REAL"))
        self.log(f"Sent {len(nodes)} node(s) to Blender as '{key}' ({', '.join(sorted(self.take)) or 'mesh only'})")
        return final


# ---------------------------------------------------------------------------
# Maya UI
# ---------------------------------------------------------------------------

class LinkPlugin:
    def __init__(self):
        try:
            from PySide6 import QtCore
        except ImportError:  # Maya 2024 and older
            from PySide2 import QtCore
        import maya.cmds as cmds
        self.cmds, self.QtCore = cmds, QtCore
        self.lines = []
        self.log_field = None
        self.core = LinkCore(MayaAPI(), log=self.log)
        self._file_mtime = None
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self._tick)
        self.timer.start(POLL_MS)
        self._menu()
        self.jobs = []
        for event in ("NewSceneOpened", "SceneOpened"):
            try:
                self.jobs.append(cmds.scriptJob(event=[event, self._scene_swapped]))
            except Exception:  # noqa: BLE001
                pass
        self.log(f"ShipMesh Link {PLUGIN_VERSION} ready")

    def _scene_swapped(self):
        try:  # after Maya has finished opening it
            self.QtCore.QTimer.singleShot(500, self.core.on_new_scene)
        except Exception as ex:  # noqa: BLE001
            self.log(f"Link error: {ex}")

    def _menu(self):
        """Own top menu: Maya builds its stock menus lazily and can drop items added to them."""
        c = self.cmds
        try:
            if c.menu(MENU, exists=True):
                c.deleteUI(MENU)
            c.menu(MENU, label="ShipMesh", parent="MayaWindow", tearOff=False)
            c.menuItem(label="Link window", command=lambda *_: self.show())
            c.menuItem(label="Send selection to Blender", command=lambda *_: self.core.send_to_blender())
        except Exception:  # noqa: BLE001 - the menu is a convenience
            pass

    def show(self):
        c = self.cmds
        if c.workspaceControl(WINDOW, exists=True):
            c.deleteUI(WINDOW)
        c.workspaceControl(WINDOW, label="ShipMesh Link", retain=False, floating=True,
                           uiScript="import shipmesh_maya; shipmesh_maya.PLUGIN and shipmesh_maya.PLUGIN.build_ui()")

    def build_ui(self):
        c = self.cmds
        c.columnLayout(adjustableColumn=True, rowSpacing=6)
        c.text(label="Send with the mesh + UVs:", align="left")
        for key, label, _on in OPTIONS:
            c.checkBox(label=label, value=key in self.core.take,
                       changeCommand=lambda on, k=key: self._toggle(k, on))
        c.button(label="Send selection to Blender", height=34, command=lambda *_: self.core.send_to_blender())
        c.button(label="Copy log", command=lambda *_: self.copy_log())
        self.log_field = c.scrollField(editable=False, wordWrap=True, height=160, text="\n".join(self.lines))

    def _toggle(self, key, on):
        (self.core.take.add if on else self.core.take.discard)(key)

    def _tick(self):
        try:
            if self._plugin_file_changed():
                return
            self.core.poll()
        except Exception as ex:  # noqa: BLE001 - never kill the timer
            self.log(f"Link error: {ex}")

    def _plugin_file_changed(self):
        """Blender updates this file; reload in place instead of asking for a Maya restart."""
        try:
            mtime = os.path.getmtime(__file__)
        except OSError:
            return False
        if self._file_mtime is None:
            self._file_mtime = mtime
            return False
        if mtime == self._file_mtime:
            return False
        self._file_mtime = mtime
        self.log("Plugin updated by Blender - reloading")
        self.timer.stop()
        self.QtCore.QTimer.singleShot(0, _reload)
        return True

    def log(self, text):
        line = time.strftime("%H:%M:%S ") + text
        print("[ShipMesh Link]", text)
        try:  # on disk too, so a problem can be read afterwards
            path = os.path.join(root(), "logs", "maya.log")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d ") + line + "\n")
        except OSError:
            pass
        self.lines = (self.lines + [line])[-200:]
        try:
            if self.log_field and self.cmds.scrollField(self.log_field, exists=True):
                self.cmds.scrollField(self.log_field, edit=True, text="\n".join(self.lines))
        except Exception:  # noqa: BLE001
            pass

    def copy_log(self):
        text = f"ShipMesh Link (Maya) {PLUGIN_VERSION}\n" + "\n".join(self.lines)
        try:
            from PySide6 import QtWidgets
        except ImportError:
            from PySide2 import QtWidgets
        QtWidgets.QApplication.clipboard().setText(text)
        self.log("Log copied")

    def shutdown(self):
        self.timer.stop()
        for job in getattr(self, "jobs", []):
            try:
                self.cmds.scriptJob(kill=job, force=True)
            except Exception:  # noqa: BLE001
                pass
        try:
            write_status(APP, {"closed": True, "plugin": PLUGIN_VERSION})
        except OSError:
            pass
        try:
            if self.cmds.menu(MENU, exists=True):
                self.cmds.deleteUI(MENU)
        except Exception:  # noqa: BLE001
            pass


PLUGIN = None


def _reload():
    import importlib
    stop()
    module = importlib.reload(sys.modules[__name__])
    module.start()


def start():
    global PLUGIN
    if PLUGIN is None:
        PLUGIN = LinkPlugin()
    return PLUGIN


def stop():
    global PLUGIN
    if PLUGIN is not None:
        PLUGIN.shutdown()
        PLUGIN = None
