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
PLUGIN_VERSION = "0.18.0"  # bumped with every change; Blender updates the installed copy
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

TEMPLATE_NAMES = ("PBR - Metallic Roughness.spt", "PBR - Metallic Roughness Alpha-blend.spt")


def template_dirs():
    """Painter's starter templates (next to the program) and the user's own shelf templates."""
    out = []
    exe_dir = os.path.dirname(sys.executable or "")
    for base in (exe_dir, os.path.dirname(exe_dir)):
        out.append(os.path.join(base, "resources", "starter_assets", "templates"))
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    for app in ("Adobe Substance 3D Painter", "Substance 3D Painter"):
        out.append(os.path.join(docs, "Adobe", app, "assets", "templates"))
    extra = os.environ.get("SHIPMESH_PAINTER_TEMPLATES")
    return ([extra] if extra else []) + out


def find_template():
    """The PBR Metallic Roughness template, as File > New uses by default; '' if not found."""
    found = []
    for d in template_dirs():
        try:
            found += [os.path.join(d, n) for n in os.listdir(d) if n.lower().endswith(".spt")]
        except OSError:
            continue
    for want in TEMPLATE_NAMES:
        hit = next((f for f in found if os.path.basename(f).lower() == want.lower()), None)
        if hit:
            return hit
    return next((f for f in found if "metallic roughness" in os.path.basename(f).lower()
                 and "udim" not in os.path.basename(f).lower()), "")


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
        self.last_sent = 0.0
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

    def _set_meta(self, name, value):
        try:
            self.api.project.Metadata(META_CONTEXT).set(name, value)
        except Exception:  # noqa: BLE001
            pass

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
            self.update(mesh, key, msg.get("preserve_strokes", True), msg.get("alternates") or [])
            return True
        # Another model while a project is open: always ask. Closing it on our own (even a
        # saved one) looks like the painting vanished.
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
        extra = {}
        ts = getattr(p, "TangentSpace", None)
        if ts is not None and hasattr(ts, "PerFragment"):  # matches how Unity / Unreal read normal maps
            extra["tangent_space_mode"] = ts.PerFragment
        base = dict(normal_map_format=p.NormalMapFormat.OpenGL, import_cameras=False,
                    auto_unwrap_settings=None)  # the mesh comes with UVs
        try:
            settings = p.Settings(**base, **extra)
        except TypeError:  # an older Painter without that setting
            settings = p.Settings(**base)
        self.pending_key = key
        self.created = (key, _mtime(mesh))
        template = find_template()
        if template:  # same start as File > New with the PBR template: proper channels and layer
            try:
                p.create(mesh_file_path=mesh, template_file_path=template, settings=settings)
            except (TypeError, ValueError) as ex:
                self.log(f"Template not usable ({ex}), creating without it")
                p.create(mesh_file_path=mesh, settings=settings)
        else:
            p.create(mesh_file_path=mesh, settings=settings)
        self.log(f"New project from '{key}'" + (f" ({os.path.basename(template)})" if template else
                                                 " (no PBR template found)"))

    def on_project_ready(self, _event=None):
        if self.pending_key:
            self._set_key(self.pending_key)
            self._set_meta("variant", "main")  # made from the main FBX
            self.pending_key = None

    @staticmethod
    def _variant(path, main):
        """'main' for the main FBX, else the tag in '<key>.<tag>.fbx'."""
        if path == main:
            return "main"
        parts = os.path.basename(path).rsplit(".", 2)
        return parts[1] if len(parts) == 3 else "main"

    def update(self, mesh, key, preserve=True, alternates=()):
        """Reload, trying first the copy that worked for this project last time: once a project
        has taken one, Painter is not asked (and does not log a failure) for each of the others."""
        cands = [mesh] + list(alternates)
        known = self._meta("variant")
        first = next((c for c in cands if self._variant(c, mesh) == known), mesh)
        rest = [c for c in cands if c != first]
        self.reload(first, key, preserve, rest, main=mesh)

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
                self._set_meta("variant", self._variant(mesh, main))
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
            if self.current_key() != key and not confirmed:
                made = os.path.basename(self._mesh_path()) or "another file"
                if not self.confirm(f"This project was made from {made}, not from '{key}'.\n\nPainter can only "
                                    "swap in the same model (the same parts, in the same units). Sending one "
                                    "part, or another model, fails.\n\nTry anyway?"):
                    self.log(f"'{key}' not put into this project - choose New project, or send the whole model "
                             "the project was made from")
                    return  # keep waiting
            self.update(mesh, key, msg.get("preserve_strokes", True), msg.get("alternates") or [])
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
        self.last_sent = time.time()
        self.log(f"Sent {sum(len(v) for v in sets.values())} texture(s){extra} to Blender")
        return sets

    def _to_blender(self, action, extra=None):
        key = self.current_key()
        if not key:
            self.log("Not a ShipMesh project - send it from Blender first")
            return None
        if not alive("blender"):
            self.log("Blender is not running")
            return None
        send("blender", action, dict({"key": key, "reply_to": self._meta("reply_to") or "",
                                      "blend": self._meta("blend") or ""}, **(extra or {})))
        return key

    def request_mesh(self):
        """Ask Blender to send this project's objects again (mesh update, painting kept)."""
        key = self._to_blender("request_mesh")
        if key:
            self.log(f"Asked Blender for the current '{key}' mesh")
        return key

    def show_in_blender(self):
        """Ask Blender to select and frame this project's objects."""
        key = self._to_blender("select")
        if key:
            self.log(f"Asked Blender to select '{key}'")
        return key

    def textures_dir(self):
        key = self.current_key()
        return os.path.join(asset_dir(key), "textures") if key else ""

    def _export_ok(self, status):
        st = self.api.export.ExportStatus
        return status in (st.Success, getattr(st, "Warning", st.Success))

    def on_export_ended(self, event):
        if self.exporting_for_blender or not self.auto_send or not self.current_key():
            return  # not a ShipMesh project, or our own export (sent separately)
        if self._export_ok(event.status):
            self.send_textures(event.textures)

    def _export_textures(self):
        """Export every texture set with the PBR Metallic Roughness preset. Returns Painter's
        {(texture set, stack): [paths]} or None."""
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
        return result.textures

    # file name part -> map kind the engines' Links understand
    MAP_KINDS = (("basecolor", "albedo"), ("normal", "normal"), ("roughness", "roughness"),
                 ("metallic", "metalness"), ("opacity", "alpha"))

    @classmethod
    def engine_materials(cls, textures):
        """[{name: texture set, albedo/normal/roughness/metalness/alpha: path}] from an export."""
        out = {}
        for (texture_set, _stack), paths in textures.items():
            entry = out.setdefault(texture_set, {"name": texture_set})
            for path in paths:
                low = os.path.basename(path).lower().replace("_", "").replace(" ", "")
                for part, kind in cls.MAP_KINDS:
                    if part in low and kind not in entry:
                        entry[kind] = path
                        break
        return list(out.values())

    def send_to_engine(self, app):
        """Painter -> Unreal / Unity straight: textures exported now, the mesh Blender made for that
        engine (its axes and scale). The engine's Link must be set up once from Blender."""
        key = self.current_key()
        if not key:
            self.log("Not a ShipMesh project - send it from Blender first")
            return None
        tag = {"unreal": "unreal", "unity": "unity"}[app]
        mesh = os.path.join(asset_dir(key), f"{key}.{tag}.fbx")
        if not os.path.isfile(mesh):
            mesh = self._mesh_path()
        if not os.path.isfile(mesh):
            self.log("Mesh not found on disk - send it from Blender again")
            return None
        textures = self._export_textures()
        if textures is None:
            return None
        materials = self.engine_materials(textures)
        files = sorted({p for paths in textures.values() for p in paths})
        send(app, "mesh", {"key": key, "mesh": mesh, "materials": materials, "textures": files})
        name = "Unreal" if app == "unreal" else "Unity"
        self.log(f"Sent '{key}' with {len(files)} texture(s) to {name}"
                 + ("" if alive(app) else f" - it waits until {name} is open with the ShipMesh project"))
        return materials

    def export_for_blender(self, with_mesh=False):
        textures = self._export_textures()
        if textures is None:
            return None
        if with_mesh and not os.path.isfile(self._mesh_path()):
            self.log("Low poly not found on disk - sending textures only")
            with_mesh = False
        return self.send_textures(textures, with_mesh)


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
            self._place_dock()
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
        self._place_dock()

    def _reveal(self):
        """Painter may tab the new dock behind another panel: bring it to the front once."""
        d = self.dock
        if d is None:
            return
        try:
            d.show()
            d.raise_()
        except Exception:  # noqa: BLE001
            pass

    def _place_dock(self):
        """First run only: put the dock in the right column, tabbed with Substance 3D Assets
        when that panel is there, else below the right column's panels. Later Painter keeps
        wherever the user moved it."""
        flag = os.path.join(root(), "status", "painter_dock_right")
        if self.dock is None or os.path.exists(flag):
            return
        try:
            Qt = self.QtCore.Qt
            right = Qt.DockWidgetArea.RightDockWidgetArea
            main = self.sp_ui.get_main_window()
            docks = [w for w in main.findChildren(self.QtWidgets.QDockWidget)
                     if w is not self.dock and main.dockWidgetArea(w) == right]
            assets = next((w for w in docks if "substance 3d assets" in (w.windowTitle() or "").lower()), None)
            self.dock.setFloating(False)
            if assets is not None:
                main.tabifyDockWidget(assets, self.dock)
                assets.raise_()  # Assets stays in front; ShipMesh is one tab away
                where = f"next to '{assets.windowTitle()}'"
            else:
                main.addDockWidget(right, self.dock, Qt.Orientation.Vertical)
                where = "in the right column"
            os.makedirs(os.path.dirname(flag), exist_ok=True)
            open(flag, "w").close()
            self.log(f"Panel placed {where}")
        except Exception:  # noqa: BLE001 - layout is a nicety, never break the Link
            pass

    def _build_widget(self):
        """Compact: Painter has little room for extra panels. The log folds away."""
        W = self.QtWidgets
        self.widget = W.QWidget()
        self.widget.setObjectName("ShipMeshLink")
        self.widget.setWindowTitle("ShipMesh Link")
        self.widget.setMinimumWidth(200)  # an empty-sized dock can end up invisible
        lay = W.QVBoxLayout(self.widget)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(3)
        top = W.QHBoxLayout()
        self.dot = W.QLabel("\u25cf")
        self.dot.setStyleSheet("color: #777;")
        top.addWidget(self.dot)
        self.status = W.QLabel("Blender: -")
        top.addWidget(self.status, 1)
        lay.addLayout(top)
        self.info = W.QLabel("")
        self.info.setStyleSheet("color: #999;")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        row = W.QHBoxLayout()
        send_btn = W.QPushButton("Send textures")
        send_btn.setToolTip("Export the textures and send them to Blender")
        send_btn.clicked.connect(lambda _=False: self.core.export_for_blender())
        row.addWidget(send_btn, 1)
        mesh_btn = W.QPushButton("+ low poly")
        mesh_btn.setToolTip("Send the low poly mesh and the textures to Blender")
        mesh_btn.clicked.connect(lambda _=False: self.core.export_for_blender(with_mesh=True))
        row.addWidget(mesh_btn)
        engines = W.QToolButton()
        engines.setText("Engine")
        engines.setToolTip("Export the textures and send them with the mesh straight to Unreal or Unity")
        engines.setPopupMode(W.QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = W.QMenu(engines)
        for text, app in (("Send to Unreal", "unreal"), ("Send to Unity", "unity")):
            act = menu.addAction(text)
            act.triggered.connect(lambda _=False, a=app: self.core.send_to_engine(a))
        engines.setMenu(menu)
        self.engine_menu = menu
        row.addWidget(engines)
        lay.addLayout(row)
        row = W.QHBoxLayout()
        for text, tip, fn in (("Get mesh", "Ask Blender to send this model again (painting kept)", self.core.request_mesh),
                              ("Show in Blender", "Select and frame this model's objects in Blender", self.core.show_in_blender),
                              ("Textures", "Open the folder with the textures sent to Blender", self.open_textures)):
            b = W.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, f=fn: f())
            row.addWidget(b)
            self.action_buttons = getattr(self, "action_buttons", []) + [b]
        lay.addLayout(row)
        auto = W.QCheckBox("Auto-send after texture export")
        auto.setToolTip("Send to Blender after every texture export")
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
            b.clicked.connect(lambda _=False, c=choice: self.core.resolve_waiting(c))
            wl.addWidget(b)
        self.wait_box.setVisible(False)
        self.wait_box.setSizePolicy(W.QSizePolicy.Policy.Preferred, W.QSizePolicy.Policy.Fixed)
        lay.addWidget(self.wait_box)
        row = W.QHBoxLayout()
        self.log_toggle = W.QToolButton()
        self.log_toggle.setText("Log")
        self.log_toggle.setCheckable(True)
        self.log_toggle.setToolButtonStyle(self.QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.log_toggle.setArrowType(self.QtCore.Qt.ArrowType.RightArrow)
        self.log_toggle.setAutoRaise(True)
        self.log_toggle.toggled.connect(self._show_log)
        row.addWidget(self.log_toggle)
        row.addStretch(1)
        copy_btn = W.QPushButton("Copy log")
        copy_btn.clicked.connect(self.copy_log)
        row.addWidget(copy_btn)
        lay.addLayout(row)
        self.log_view = W.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(200)
        self.log_view.setMinimumHeight(60)
        self.log_view.setVisible(False)
        lay.addWidget(self.log_view, 1)
        self.QtCore.QTimer.singleShot(0, lambda: self._fit_height(False))

    def _show_log(self, on):
        self.log_toggle.setArrowType(self.QtCore.Qt.ArrowType.DownArrow if on
                                     else self.QtCore.Qt.ArrowType.RightArrow)
        self.log_view.setVisible(on)
        self._fit_height(on)

    def _fit_height(self, log_open):
        """Folded: the panel takes only what the buttons need (a dock does not shrink by itself)."""
        if log_open:
            self.widget.setMaximumHeight(16777215)
            return
        self.widget.layout().activate()
        self.widget.setMaximumHeight(self.widget.minimumSizeHint().height())

    def _tick(self):
        try:
            if self._plugin_file_changed():
                return
            self.core.poll()
            self._update_status()
        except Exception as ex:  # noqa: BLE001 - never kill the timer
            self.log(f"Link error: {ex}")

    def _update_status(self):
        up = alive("blender")
        self.status.setText("Blender: connected" if up else "Blender: not running")
        self.dot.setStyleSheet("color: #4caf50;" if up else "color: #777;")
        key = self.core.current_key()
        bits = [f"Project: {key}" if key else "No ShipMesh project open"]
        if key and self.core.last_sent:
            bits.append("last sent " + time.strftime("%H:%M", time.localtime(self.core.last_sent)))
        self.info.setText(" \u00b7 ".join(bits))
        for b in getattr(self, "action_buttons", [])[:2]:
            b.setEnabled(bool(key) and up)
        if getattr(self, "action_buttons", None):
            self.action_buttons[2].setEnabled(bool(key) and os.path.isdir(self.core.textures_dir()))

    def open_textures(self):
        d = self.core.textures_dir()
        if not d or not os.path.isdir(d):
            self.log("No textures sent yet")
            return
        try:
            from PySide6 import QtGui
        except ImportError:
            from PySide2 import QtGui
        QtGui.QDesktopServices.openUrl(self.QtCore.QUrl.fromLocalFile(d))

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
        self._fit_height(self.log_toggle.isChecked())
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
        dirty = self.core._needs_saving()
        box.setText(f"'{msg.get('key')}' arrived from Blender.\n"
                    f"The open project is '{self.core.current_key() or 'project'}'"
                    + (" and has unsaved changes." if dirty else "."))
        box.setInformativeText("Update mesh: put it into the open project, painting kept.\n"
                               + ("New project: close the open one without saving." if dirty
                                  else "New project: close the open one (it is saved) and start a new one."))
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
