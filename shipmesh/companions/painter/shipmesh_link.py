"""ShipMesh Link for Adobe Substance 3D Painter (12.x, Python API 0.3.6+).

Installed by the ShipMesh Blender add-on into Painter's python/startup folder,
so it loads by itself every time Painter starts. Nothing to click to receive:

- Blender sends a mesh  -> new project, or the mesh is reloaded (strokes preserved)
                           in the project that was made from the same asset.
- You export textures   -> they go to Blender and get wired into the materials.
  ("Send textures to Blender" in the ShipMesh Link panel exports and sends in one go.)

Exchange: files in a shared folder, same protocol as shipmesh/link.py in the add-on.
"""
import json
import os
import re
import sys
import time
import uuid

APP = "painter"
PLUGIN_VERSION = "0.14.4"  # bumped with every change; Blender updates the installed copy
BUSY_TIMEOUT = 120  # seconds without a reload callback before the Link unblocks itself
META_CONTEXT = "shipmesh_link"
POLL_MS = 1000
PROTOCOL = 1
ALIVE_SECONDS = 5.0
EXPORT_PRESET = "PBR Metallic Roughness"   # starter asset; normal map in OpenGL, as Blender expects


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


def safe_key(key):
    key = re.sub(r"[^A-Za-z0-9_.-]+", "_", (key or "").strip()).strip("._")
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


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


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
# Logic (no Qt here, so it can be tested with a stand-in for the Painter API)
# ---------------------------------------------------------------------------

class PainterAPI:
    """The parts of substance_painter that ShipMesh Link uses."""

    def __init__(self):
        import substance_painter.event as event
        import substance_painter.export as export
        import substance_painter.project as project
        import substance_painter.resource as resource
        import substance_painter.textureset as textureset
        self.event, self.export, self.project = event, export, project
        self.resource, self.textureset = resource, textureset


class LinkCore:
    """Decides what to do with messages from Blender and sends textures back.

    ui callbacks: log(text), show_waiting(msg or None), confirm(question) -> bool
    """

    def __init__(self, api, log=print, show_waiting=None, confirm=None):
        self.api = api
        self.log = log
        self.show_waiting = show_waiting or (lambda msg: None)
        self.confirm = confirm or (lambda question: False)
        self.pending_key = None      # stored in the project once it is ready
        self.reply = {}              # which Blender (instance + .blend) sent the mesh
        self.waiting = None          # (path, msg) held: another project is open
        self.busy = False            # mesh reload running
        self.busy_since = 0.0
        self.created = None          # (key, mesh mtime) of the project this plugin last created
        self.paused = False          # True until Painter's UI is up (creating projects earlier fails)
        self.auto_send = True        # send textures to Blender after every export
        self.exporting_for_blender = False

    # --- project state ---------------------------------------------------
    def current_key(self):
        p = self.api.project
        if not p.is_open():
            return None
        try:
            return p.Metadata(META_CONTEXT).get("key")
        except Exception:  # noqa: BLE001 - no key stored = not a ShipMesh project
            return None

    def _meta(self, name):
        try:
            return self.api.project.Metadata(META_CONTEXT).get(name)
        except Exception:  # noqa: BLE001
            return None

    def _set_key(self, key):
        """Tag the project with the asset and the Blender it came from (textures go back there)."""
        try:
            meta = self.api.project.Metadata(META_CONTEXT)
            meta.set("key", key)
            for name, value in self.reply.items():
                meta.set(name, value)
        except Exception as ex:  # noqa: BLE001
            self.log(f"Could not tag the project: {ex}")

    def _mesh_path(self):
        """The mesh the project was made from: Blender imports it when it has none of its materials."""
        try:
            return self.api.project.last_imported_mesh_path() or ""
        except Exception:  # noqa: BLE001
            return ""

    def _remember_sender(self, msg):
        self.reply = {"reply_to": msg.get("reply_to") or "", "blend": msg.get("blend") or ""}

    def _ready(self):
        p = self.api.project
        if p.is_open() and hasattr(p, "is_in_edition_state") and not p.is_in_edition_state():
            return False  # still loading
        if self.busy and time.time() - self.busy_since > BUSY_TIMEOUT:
            self.busy = False  # Painter never called back; don't block the Link forever
            self.log("Mesh update got no answer from Painter - Link unblocked")
        return not self.busy

    # --- polling -----------------------------------------------------------
    def poll(self):
        try:
            write_status(APP, {"project_open": self.api.project.is_open(), "key": self.current_key(),
                               "plugin": PLUGIN_VERSION})
        except OSError:
            pass
        if self.waiting and not self.paused and self._ready() \
                and self.current_key() == (self.waiting[1].get("key") or "asset"):
            path, msg = self.waiting
            if self.created == (msg.get("key") or "asset", _mtime(msg.get("mesh", ""))):
                done(path)  # the project was just made from this very file
                self.waiting = None
                self.show_waiting(None)
            else:
                self.log("The held mesh belongs to the project that is open now - updating it")
                self.resolve_waiting("replace")
        if self.paused or self.waiting or not self._ready():
            return
        for path, msg in receive(APP):
            if msg.get("action") != "mesh":
                self.log(f"Ignored '{msg.get('action')}' from {msg.get('from')}")
                done(path)
                continue
            if self.handle_mesh(path, msg):
                done(path)
            else:
                return  # held until the user decides; keep later messages queued

    def handle_mesh(self, path, msg):
        """True = message handled, False = held for the user."""
        mesh, key = msg.get("mesh", ""), msg.get("key") or "asset"
        if not os.path.isfile(mesh):
            self.log(f"Mesh not found: {mesh}")
            return True
        self._remember_sender(msg)
        if not self.api.project.is_open():
            self.create_project(mesh, key)
            return True
        if self.pending_key == key and self.current_key() is None:
            self.waiting = (path, msg)  # that project is still opening: hold it, no question
            return False
        if self.current_key() == key:
            self.reload(mesh, key, msg.get("preserve_strokes", True), msg.get("alternates") or [])
            return True
        if not self._needs_saving():  # nothing to lose: just open the new asset
            old = self.current_key() or "project"
            self.api.project.close()
            self.create_project(mesh, key)
            self.log(f"Closed '{old}' (no unsaved changes)")
            return True
        self.waiting = (path, msg)
        self.show_waiting(msg)
        self.log(f"'{key}' arrived while '{self.current_key() or 'another project'}' is open - choose in the popup")
        return False

    def _needs_saving(self):
        try:
            return bool(self.api.project.needs_saving())
        except Exception:  # noqa: BLE001 - unknown = assume there is work to keep
            return True

    # --- actions -------------------------------------------------------------
    def create_project(self, mesh, key):
        p = self.api.project
        settings = p.Settings(normal_map_format=p.NormalMapFormat.OpenGL, import_cameras=False,
                              auto_unwrap_settings=None)  # the mesh comes with UVs
        self.pending_key = key
        self.created = (key, _mtime(mesh))
        p.create(mesh_file_path=mesh, settings=settings)
        self.log(f"New project from '{key}'")

    def on_project_ready(self, _event=None):
        if self.pending_key:
            self._set_key(self.pending_key)
            self.pending_key = None

    def reload(self, mesh, key, preserve=True, alternates=(), main=None):
        """Swap the mesh. With strokes kept, Painter wants the units of the FBX the project was
        made from: try the mesh, then each alternate (other presets' units), then give up
        stroke preservation on the main mesh."""
        main = main or mesh
        p = self.api.project
        settings = p.MeshReloadingSettings(import_cameras=False, preserve_strokes=preserve,
                                           auto_unwrap_settings=None)
        self.busy, self.busy_since = True, time.time()
        self.log(f"Updating mesh '{key}'...")

        def done_cb(status):
            self.busy = False
            if status == p.ReloadMeshStatus.SUCCESS:
                self._set_key(key)
                note = "" if mesh == main else f" (units of {os.path.basename(mesh)}, as the project's FBX)"
                self.log(f"Mesh '{key}' updated{note}" + ("" if preserve else
                         " without stroke preservation (no units matched the project's FBX) - "
                         "painting follows the UVs; check projected strokes"))
            elif preserve and alternates:
                self.reload(alternates[0], key, True, alternates[1:], main)
            elif preserve:
                # Without stroke preservation the mesh can come in at another size and projected
                # strokes move: only on an explicit yes, never on its own.
                if self.confirm(f"Painter will not swap in '{key}' with strokes kept: the project was made "
                                "from an FBX with other units or scale.\n\nSwap it WITHOUT keeping strokes?\n"
                                "Layers painted on UVs stay; projected strokes can move and the mesh can "
                                "change size. Save the project first if unsure."):
                    self.reload(main, key, preserve=False, main=main)
                else:
                    self.log(f"Mesh '{key}' was not updated: its units differ from the project's FBX. "
                             "Export with the target the project was made with, or start a new project")
            else:
                self.log(f"Mesh '{key}' was not updated (Painter refused it - see the Log window)")

        try:
            p.reload_mesh(mesh, settings, done_cb)
        except Exception as ex:  # noqa: BLE001 - a refused reload must not leave the Link busy
            self.busy = False
            self.log(f"Mesh '{key}' was not updated: {ex}")

    def resolve_waiting(self, choice, confirmed=False):
        """choice: 'replace' (into the open project), 'new' (close it, new project) or 'skip'."""
        if not self.waiting:
            return
        path, msg = self.waiting
        mesh, key = msg.get("mesh", ""), msg.get("key") or "asset"
        self._remember_sender(msg)
        if choice == "replace":
            self.reload(mesh, key, msg.get("preserve_strokes", True), msg.get("alternates") or [])
        elif choice == "new":
            p = self.api.project
            if not confirmed and p.needs_saving() and not self.confirm("The open project has unsaved changes. Close it anyway?"):
                return  # keep waiting
            p.close()
            self.create_project(mesh, key)
        done(path)
        self.waiting = None
        self.show_waiting(None)

    # --- textures back to Blender -------------------------------------------
    def send_textures(self, textures, with_mesh=False):
        """textures: {(texture_set, stack): [paths]} as Painter reports them."""
        sets = {}
        for (texture_set, _stack), paths in textures.items():
            sets.setdefault(texture_set, []).extend(paths)
        if not sets:
            self.log("No textures to send")
            return None
        send("blender", "textures", {"key": self.current_key() or "", "texture_sets": sets,
                                     "reply_to": self._meta("reply_to") or "", "blend": self._meta("blend") or "",
                                     "mesh": self._mesh_path(), "with_mesh": bool(with_mesh)})
        extra = " + low poly" if with_mesh else ""
        self.log(f"Sent {sum(len(v) for v in sets.values())} texture(s){extra} to Blender")
        return sets

    def _export_ok(self, status):
        st = self.api.export.ExportStatus
        return status in (st.Success, getattr(st, "Warning", st.Success))

    def on_export_ended(self, event):
        if self.exporting_for_blender or not self.auto_send or not self.current_key():
            return  # not a ShipMesh project, or our own export (sent separately)
        if self._export_ok(event.status):
            self.send_textures(event.textures)

    def export_for_blender(self, with_mesh=False):
        if not self.api.project.is_open():
            self.log("Open a project first")
            return None
        key = self.current_key() or "painter"
        names = []
        for ts in self.api.textureset.all_texture_sets():
            names.append(ts.name() if callable(ts.name) else ts.name)
        preset = self.api.resource.ResourceID(context="starter_assets", name=EXPORT_PRESET)
        config = {
            "exportShaderParams": False,
            "exportPath": os.path.join(asset_dir(key), "textures"),
            "defaultExportPreset": preset.url(),
            "exportList": [{"rootPath": n} for n in names],
            "exportParameters": [{"parameters": {"fileFormat": "png", "bitDepth": "8",
                                                  "paddingAlgorithm": "infinite"}}],
        }
        self.exporting_for_blender = True
        try:
            result = self.api.export.export_project_textures(config)
        finally:
            self.exporting_for_blender = False
        if not self._export_ok(result.status):
            self.log(f"Export failed: {result.message}")
            return None
        if with_mesh and not os.path.isfile(self._mesh_path()):
            self.log("Low poly not found on disk - sending textures only")
            with_mesh = False
        return self.send_textures(result.textures, with_mesh)


# ---------------------------------------------------------------------------
# Painter UI (Qt)
# ---------------------------------------------------------------------------

class LinkPlugin:
    def __init__(self):
        try:
            from PySide6 import QtCore, QtWidgets
        except ImportError:  # Painter 9 and older
            from PySide2 import QtCore, QtWidgets
        import substance_painter.ui as sp_ui
        self.QtCore, self.QtWidgets, self.sp_ui = QtCore, QtWidgets, sp_ui
        self.api = PainterAPI()
        self.core = LinkCore(self.api, log=self.log, show_waiting=self.show_waiting, confirm=self.confirm)
        self.dock = None
        self._build_widget()
        ev = self.api.event
        ev.DISPATCHER.connect_strong(ev.ProjectEditionEntered, self.core.on_project_ready)
        ev.DISPATCHER.connect_strong(ev.ExportTexturesEnded, self.core.on_export_ended)
        try:
            self.dock = sp_ui.add_dock_widget(self.widget)
            self._reveal()
        except Exception:  # noqa: BLE001 - UI not started yet (startup module)
            self.core.paused = True
            ev.DISPATCHER.connect_strong(ev.GraphicalUserInterfaceStarted, self._add_dock_later)
        self._file_mtime = None
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self._tick)
        self.timer.start(POLL_MS)

    def _add_dock_later(self, _event=None):
        if self.dock is None:
            self.dock = self.sp_ui.add_dock_widget(self.widget)
        self.core.paused = False
        self._reveal()

    def _reveal(self):
        """Painter may tab the new dock behind another panel: bring it to the front once."""
        d = self.dock
        if d is None:
            return
        try:
            d.setMinimumWidth(260)
            d.show()
            d.raise_()
        except Exception:  # noqa: BLE001
            pass

    def _build_widget(self):
        W = self.QtWidgets
        self.widget = W.QWidget()
        self.widget.setObjectName("ShipMeshLink")
        self.widget.setWindowTitle("ShipMesh Link")
        self.widget.setMinimumSize(260, 260)  # an empty-sized dock can end up invisible
        lay = W.QVBoxLayout(self.widget)
        self.status = W.QLabel("Blender: -")
        lay.addWidget(self.status)
        send_btn = W.QPushButton("Send textures to Blender")
        send_btn.clicked.connect(lambda _=False: self.core.export_for_blender())
        lay.addWidget(send_btn)
        mesh_btn = W.QPushButton("Send low poly + textures to Blender")
        mesh_btn.clicked.connect(lambda _=False: self.core.export_for_blender(with_mesh=True))
        lay.addWidget(mesh_btn)
        auto = W.QCheckBox("Send to Blender after every texture export")
        auto.setChecked(True)
        auto.toggled.connect(lambda on: setattr(self.core, "auto_send", on))
        lay.addWidget(auto)
        self.wait_box = W.QGroupBox("Mesh from Blender")
        wl = W.QVBoxLayout(self.wait_box)
        self.wait_label = W.QLabel("")
        self.wait_label.setWordWrap(True)
        wl.addWidget(self.wait_label)
        for text, choice in (("Update mesh (keep painting)", "replace"),
                             ("New project", "new"), ("Ignore", "skip")):
            b = W.QPushButton(text)
            b.setMinimumHeight(26)
            b.clicked.connect(lambda _=False, c=choice: self.core.resolve_waiting(c))
            wl.addWidget(b)
        self.wait_box.setVisible(False)
        lay.addWidget(self.wait_box)
        copy_btn = W.QPushButton("Copy log")
        copy_btn.clicked.connect(self.copy_log)
        lay.addWidget(copy_btn)
        self.log_view = W.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(200)
        self.log_view.setMinimumHeight(60)
        self.wait_box.setSizePolicy(W.QSizePolicy.Policy.Preferred, W.QSizePolicy.Policy.Fixed)
        lay.addWidget(self.log_view, 1)  # the log gives way; buttons keep their height

    def _tick(self):
        try:
            if self._plugin_file_changed():
                return
            self.core.poll()
            self.status.setText("Blender: connected" if alive("blender") else "Blender: not running")
        except Exception as ex:  # noqa: BLE001 - never kill the timer
            self.log(f"Link error: {ex}")

    def _plugin_file_changed(self):
        """Blender updates this file; reload it in place instead of asking for a Painter restart."""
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
        try:
            import substance_painter_plugins as spp
        except ImportError:
            return False
        module = sys.modules.get(__name__)
        if module is None:
            return False
        self.log("Plugin updated by Blender - reloading")
        self.timer.stop()
        self.QtCore.QTimer.singleShot(0, lambda: spp.reload_plugin(module))
        return True

    def log(self, text):
        print(f"[ShipMesh Link] {text}")
        self.log_view.appendPlainText(time.strftime("%H:%M:%S ") + text)

    def copy_log(self):
        info = (f"ShipMesh Link (Painter) {PLUGIN_VERSION}, link folder {root()}, "
                f"project key {self.core.current_key()}, Blender {'connected' if alive('blender') else 'not running'}")
        self.QtWidgets.QApplication.clipboard().setText(info + "\n" + self.log_view.toPlainText())
        self.log("Log copied to the clipboard")

    def show_waiting(self, msg):
        if msg:
            self.wait_label.setText(f"'{msg.get('key')}' arrived, but another project is open.")
        self.wait_box.setVisible(bool(msg))
        if msg:
            self._reveal()
            self.QtCore.QTimer.singleShot(0, lambda m=msg: self._ask(m))

    def _ask(self, msg):
        """Pop the choice up: the dock alone is easy to miss."""
        if not self.core.waiting or self.core.waiting[1] is not msg:
            return
        if self.core.current_key() == (msg.get("key") or "asset"):
            self.core.resolve_waiting("replace")  # it is this project after all
            return
        W = self.QtWidgets
        box = W.QMessageBox()
        box.setWindowTitle("ShipMesh Link")
        box.setText(f"'{msg.get('key')}' arrived from Blender.\n"
                    f"The open project '{self.core.current_key() or 'project'}' has unsaved changes.")
        box.setInformativeText("Update mesh: put it into the open project, painting kept.\n"
                               "New project: close the open one without saving.")
        rep = box.addButton("Update mesh", W.QMessageBox.ButtonRole.AcceptRole)
        new = box.addButton("New project", W.QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Later", W.QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(rep)
        box.exec()
        if box.clickedButton() is new:
            self.core.resolve_waiting("new", confirmed=True)
        elif box.clickedButton() is rep:
            self.core.resolve_waiting("replace")

    def confirm(self, question):
        W = self.QtWidgets
        B = W.QMessageBox.StandardButton
        return W.QMessageBox.question(None, "ShipMesh Link", question, B.Yes | B.No, B.No) == B.Yes

    def shutdown(self):
        self.timer.stop()
        try:  # tell Blender right away; the heartbeat alone stays fresh for a few seconds
            write_status(APP, {"closed": True, "plugin": PLUGIN_VERSION})
        except OSError:
            pass
        ev = self.api.event
        for evt, cb in ((ev.ProjectEditionEntered, self.core.on_project_ready),
                        (ev.ExportTexturesEnded, self.core.on_export_ended)):
            try:
                ev.DISPATCHER.disconnect(evt, cb)
            except Exception:  # noqa: BLE001
                pass
        if self.dock is not None:
            self.sp_ui.delete_ui_element(self.widget)


PLUGIN = None


def start_plugin():
    global PLUGIN
    PLUGIN = LinkPlugin()


def close_plugin():
    global PLUGIN
    if PLUGIN is not None:
        PLUGIN.shutdown()
        PLUGIN = None


if __name__ == "__main__":
    start_plugin()
