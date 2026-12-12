"""ShipMesh Link for Cinema 4D (2024+).

Installed by the ShipMesh Blender add-on into <C4D preferences>/plugins/shipmesh_link, so it
loads with Cinema 4D. Nothing to click: a mesh sent from Blender is merged into the open
document under a null "ShipMesh <name>". Sending it again swaps the objects in place;
materials of the same name are kept (with your edits) and the new copies are dropped.

Exchange: files in a shared folder, same protocol as shipmesh/link.py in the add-on.
"""
import json
import os
import sys
import time
import uuid

APP = "c4d"
PLUGIN_VERSION = "0.1.1"  # bumped with every change; Blender updates the installed copy
PLUGIN_ID = 1065913       # Message plugin ID
PROTOCOL = 1
POLL_MS = 500
PREFIX = "ShipMesh "
STARTUP_WINDOW = 180  # seconds: C4D may swap in another document right after start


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


def log(text):
    print("[ShipMesh Link]", text)
    try:
        path = os.path.join(root(), "logs", "c4d.log")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Logic (the c4d module comes in as a parameter, so tests can use a stand-in)
# ---------------------------------------------------------------------------

def _siblings(first):
    out, o = [], first
    while o is not None:
        out.append(o)
        o = o.GetNext()
    return out


def _walk(first):
    for o in _siblings(first):
        yield o
        yield from _walk(o.GetDown())


class LinkCore:
    def __init__(self, c4d, documents, log=log):
        self.c4d = c4d
        self.documents = documents
        self.log = log
        self.started = time.time()
        self.last_import = None  # (message, document) while C4D may still swap the document

    def check_document_swap(self):
        """C4D started by Blender: the mesh lands in the start document, then the Start screen
        (New / a template / a recent file) puts another document in front. Import it there too."""
        if not self.last_import:
            return False
        if time.time() - self.started > STARTUP_WINDOW:
            self.last_import = None
            return False
        msg, doc = self.last_import
        now = self.documents.GetActiveDocument()
        if now is None or now == doc:
            return False
        self.last_import = None
        name = PREFIX + (msg.get("key") or "asset")
        if any(o.GetName() == name for o in _siblings(now.GetFirstObject())):
            return False
        self.log(f"Cinema 4D switched documents - importing '{msg.get('key') or 'asset'}' again")
        self.handle_mesh(msg, remember=False)
        return True

    def poll(self):
        self.check_document_swap()
        n = 0
        for path, msg in receive():
            try:
                if msg.get("action") == "mesh":
                    self.handle_mesh(msg)
                else:
                    self.log(f"Ignored '{msg.get('action')}'")
            except Exception as ex:  # noqa: BLE001 - one bad message must not stop the Link
                self.log(f"Link error: {ex}")
            done(path)
            n += 1
        return n

    def handle_mesh(self, msg, remember=True):
        mesh, key = msg.get("mesh") or "", msg.get("key") or "asset"
        if not os.path.isfile(mesh):
            self.log(f"Mesh not found: {mesh}")
            return None
        c4d = self.c4d
        doc = self.documents.GetActiveDocument()
        name = PREFIX + key
        old = next((o for o in _siblings(doc.GetFirstObject()) if o.GetName() == name), None)
        mats_before = list(doc.GetMaterials())
        objs_before = _siblings(doc.GetFirstObject())  # C4D wrappers compare with ==, not by id()
        flags = c4d.SCENEFILTER_OBJECTS | c4d.SCENEFILTER_MATERIALS
        if not self.documents.MergeDocument(doc, mesh, flags, None):
            self.log(f"Cinema 4D could not read {os.path.basename(mesh)}")
            return None
        new_objs = [o for o in _siblings(doc.GetFirstObject()) if o not in objs_before]
        null = c4d.BaseObject(c4d.Onull)
        null.SetName(name)
        if old is not None:  # same place in the scene, same transform as before
            null.SetMg(old.GetMg())
            null.InsertBefore(old)
        else:
            doc.InsertObject(null)
        for o in new_objs:
            o.Remove()
            o.InsertUnderLast(null)
        kept = self._keep_old_materials(doc, mats_before, null)
        if old is not None:
            old.Remove()
        c4d.EventAdd()
        if remember and time.time() - self.started < STARTUP_WINDOW:
            self.last_import = (msg, doc)
        what = "Updated" if old is not None else "Imported"
        self.log(f"{what} '{key}' ({len(new_objs)} object(s)"
                 + (f", kept {kept} material(s) you had" if kept else "") + ")")
        return null

    def _keep_old_materials(self, doc, before, null):
        """New materials named like existing ones: point the tags at the existing ones (your
        edits stay) and drop the new copies."""
        c4d = self.c4d
        by_name = {m.GetName(): m for m in before}
        swap = [(m, by_name[m.GetName()]) for m in doc.GetMaterials()
                if m not in before and m.GetName() in by_name]
        if not swap:
            return 0
        for o in _walk(null.GetDown()):
            for tag in o.GetTags():
                if tag.GetType() == c4d.Ttexture:
                    mat = tag[c4d.TEXTURETAG_MATERIAL]
                    for new, old in swap:
                        if mat is not None and mat == new:
                            tag[c4d.TEXTURETAG_MATERIAL] = old
        for new, _old in swap:
            new.Remove()
        return len(swap)


# ---------------------------------------------------------------------------
# Cinema 4D plugin (runs only inside C4D)
# ---------------------------------------------------------------------------

try:
    import c4d
    from c4d import documents, plugins
except ImportError:  # tests
    c4d = None

if c4d is not None:
    class ShipMeshLinkTimer(plugins.MessageData):
        def __init__(self):
            self.core = LinkCore(c4d, documents)
            self.beat = 0.0

        def GetTimer(self):
            return POLL_MS

        def CoreMessage(self, id, bc):
            if id == c4d.MSG_TIMER:
                now = time.time()
                if now - self.beat > 1.0:
                    self.beat = now
                    try:
                        write_status(APP, {"plugin": PLUGIN_VERSION})
                    except OSError:
                        pass
                self.core.poll()
            return True

    def PluginMessage(id, data):
        if id == c4d.C4DPL_ENDACTIVITY:
            try:
                write_status(APP, {"closed": True, "plugin": PLUGIN_VERSION})
            except OSError:
                pass
        return False

    if __name__ == "__main__":
        plugins.RegisterMessagePlugin(id=PLUGIN_ID, str="ShipMesh Link", info=0, dat=ShipMeshLinkTimer())
        log(f"ShipMesh Link {PLUGIN_VERSION} loaded")
