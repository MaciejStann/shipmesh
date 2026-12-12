"""ShipMesh Link for Marmoset Toolbag 5.

Installed by the ShipMesh Blender add-on into Toolbag's user plugin folder. Run it from
Plugins > ShipMesh Link (Blender also starts Toolbag with it when Toolbag is closed);
it then waits for Blender in the background:

- Render: the mesh goes into the scene, its materials get the textures from Blender.
          Sending it again swaps the mesh in place; materials and their edits stay.
- Bake:   *_low / *_high go into a Baker object, paired by name, ready to bake.

Exchange: files in a shared folder, same protocol as shipmesh/link.py in the add-on.
"""
import json
import os
import sys
import time
import uuid

APP = "marmoset"
PLUGIN_VERSION = "0.1.1"  # bumped with every change; Blender updates the installed copy
PROTOCOL = 1
ALIVE_SECONDS = 5.0
POLL_SECONDS = 0.5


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


def inbox(app):
    return os.path.join(root(), app, "inbox")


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


# ---------------------------------------------------------------------------
# Logic (the Toolbag API comes in as `mset`, so tests can use a stand-in)
# ---------------------------------------------------------------------------

# map -> (material category, subroutine, field, extra fields)
MAPS = {
    "albedo": ("albedo", "Albedo", "Albedo Map", {}),
    "normal": ("surface", "Normals", "Normal Map", {"Flip Y": False}),  # Blender/Painter: OpenGL
    "roughness": ("microsurface", "Roughness", "Roughness Map", {}),
    "metalness": ("reflectivity", "Metalness", "Metalness Map", {}),
    "alpha": ("transparency", "Dither", "Alpha Map", {}),
}
PREFIX = "ShipMesh "


class LinkCore:
    def __init__(self, mset, log=print):
        self.mset = mset
        self.log = log
        self.framed = set()

    # --- helpers ----------------------------------------------------------
    def _objects(self):
        try:
            return list(self.mset.getAllObjects())
        except Exception:  # noqa: BLE001
            return []

    def _find(self, name, kind=None):
        for o in self._objects():
            if o.name == name and (kind is None or isinstance(o, kind)):
                return o
        return None

    def _material(self, name):
        for m in self.mset.getAllMaterials():
            if m.name == name:
                return m
        return None

    # --- messages -----------------------------------------------------------
    def poll(self):
        handled = 0
        for path, msg in receive():
            try:
                if msg.get("action") == "mesh":
                    self.handle_mesh(msg)
                else:
                    self.log(f"Ignored '{msg.get('action')}'")
            except Exception as ex:  # noqa: BLE001 - one bad message must not stop the Link
                self.log(f"Link error: {ex}")
            done(path)
            handled += 1
        return handled

    def handle_mesh(self, msg):
        mesh, key = msg.get("mesh") or "", msg.get("key") or "asset"
        if not os.path.isfile(mesh):
            self.log(f"Mesh not found: {mesh}")
            return
        if msg.get("mode") == "BAKE":
            self.to_baker(mesh, key, msg.get("bake_dir") or "", msg.get("low_to_low") or [])
        else:
            self.to_scene(mesh, key, msg.get("materials") or {})

    def to_scene(self, mesh, key, materials):
        name = PREFIX + key
        old = self._find(name)
        if old is not None:
            old.destroy()  # its materials stay in the scene and are reused by the new import
        obj = self.mset.importModel(mesh)
        obj.name = name
        notes = self.apply_materials(materials)
        if key not in self.framed:
            self.framed.add(key)
            try:
                self.mset.frameScene()
            except Exception:  # noqa: BLE001
                pass
        self.log(f"{'Updated' if old is not None else 'Imported'} '{key}'"
                 + (f" ({'; '.join(notes)})" if notes else ""))
        return obj

    def apply_materials(self, materials):
        notes = []
        for mat_name, maps in materials.items():
            mat = self._material(mat_name)
            if mat is None:
                notes.append(f"material '{mat_name}' not in the scene")
                continue
            for kind, path in maps.items():
                spec = MAPS.get(kind)
                if spec is None or not path:
                    continue
                if not os.path.isfile(path):
                    notes.append(f"{mat_name}: missing {os.path.basename(path)}")
                    continue
                category, sub_name, field, extra = spec
                try:
                    mat.setSubroutine(category, sub_name)
                    sub = mat.getSubroutine(category)
                    sub.setField(field, self.mset.Texture(path))
                    for k, v in extra.items():
                        try:
                            sub.setField(k, v)
                        except Exception:  # noqa: BLE001 - field names differ between versions
                            pass
                except Exception as ex:  # noqa: BLE001
                    notes.append(f"{mat_name}: {kind} not set ({ex})")
        return notes

    def to_baker(self, mesh, key, bake_dir, low_to_low=()):
        name = PREFIX + key + " Baker"
        old = self._find(name, self.mset.BakerObject)
        if old is not None:
            old.destroy()
        baker = self.mset.BakerObject()
        baker.name = name
        try:
            baker.importModel(mesh)  # Toolbag's quick loader: pairs *_low with *_high
        except Exception as ex:  # noqa: BLE001
            self.log(f"Baker could not load '{key}' ({ex}) - drag {os.path.basename(mesh)} "
                     "onto the Baker by hand")
            return baker
        if bake_dir:
            os.makedirs(bake_dir, exist_ok=True)
            try:
                baker.outputPath = os.path.join(bake_dir, key + ".png")
            except Exception:  # noqa: BLE001
                pass
        note = (f" - low to low for {len(low_to_low)} part(s): use AO, curvature, thickness"
                "; their normal map stays flat") if low_to_low else ""
        self.log(f"{'Updated' if old is not None else 'New'} Baker for '{key}' - set the maps and press Bake{note}")
        return baker


# ---------------------------------------------------------------------------
# Toolbag UI (runs only inside Toolbag)
# ---------------------------------------------------------------------------

def start():
    import mset

    lines = []
    window = mset.UIWindow("ShipMesh Link")
    status = mset.UILabel("Waiting for Blender...")
    window.addElement(status)
    window.addReturn()
    last = mset.UILabel("")
    window.addElement(last)
    window.addReturn()

    def log(text):
        line = time.strftime("%H:%M:%S ") + text
        lines.append(line)
        del lines[:-50]
        last.text = text
        print("[ShipMesh Link]", text)

    core = LinkCore(mset, log)
    stamp = [0.0, 0.0]

    def tick():
        now = time.time()
        if now - stamp[0] < POLL_SECONDS:
            return
        stamp[0] = now
        if now - stamp[1] > 1.0:
            stamp[1] = now
            try:
                write_status(APP, {"plugin": PLUGIN_VERSION})
            except OSError:
                pass
        core.poll()

    def stop():
        try:
            write_status(APP, {"closed": True, "plugin": PLUGIN_VERSION})
        except OSError:
            pass
        mset.shutdownPlugin()

    close = mset.UIButton("Stop Link")
    close.onClick = stop
    window.addElement(close)
    mset.callbacks.onPeriodicUpdate = tick
    mset.callbacks.onShutdownPlugin = lambda: write_status(APP, {"closed": True, "plugin": PLUGIN_VERSION})
    status.text = f"Waiting for Blender (plugin {PLUGIN_VERSION})"
    tick()


try:  # Toolbag runs a plugin file as a script; tests import it with a stand-in instead
    import mset as _mset  # noqa: F401
except ImportError:
    _mset = None
if _mset is not None and not os.environ.get("SHIPMESH_NO_AUTOSTART"):
    start()
