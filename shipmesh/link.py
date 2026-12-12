"""ShipMesh Link - file-based exchange between Blender and other apps (Painter first).

Same idea as GoB/GoZ: a shared folder that every app watches.
    <root>/<app>/inbox/<id>.json     messages for that app (written atomically)
    <root>/status/<app>.json         heartbeat of a running app
    <root>/assets/<key>/             meshes and textures that messages point to

Pure Python on purpose: the Painter plugin carries a copy of these helpers
(companions/painter/shipmesh_link.py) and the tests check that both sides agree.
No sockets: nothing listens on the network, and a message waits if the other app is closed.
"""
import json
import os
import re
import sys
import time
import uuid

PROTOCOL = 1
ALIVE_SECONDS = 5.0


def root():
    """Exchange folder. SHIPMESH_LINK_DIR overrides it (tests, studio setups)."""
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


_LEAKY = ("PYTHON", "QT_", "QML", "BLENDER", "TCL_", "TK_", "OCIO")


def clean_env():
    """Environment for starting another app from Blender: without Blender's Python/Qt variables
    and its OCIO config (Redshift, Painter or Maya would take Blender's color management)."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith(_LEAKY)}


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
    os.replace(tmp, path)  # readers never see a half-written file


def send(to_app, action, payload, from_app):
    """Drop a message into another app's inbox. Returns the message id."""
    msg_id = f"{time.time_ns()}_{uuid.uuid4().hex[:6]}"  # sorts by time
    msg = dict(payload, protocol=PROTOCOL, id=msg_id, action=action,
               to=to_app, time=time.time())
    msg["from"] = from_app
    _write_json_atomic(os.path.join(inbox(to_app), msg_id + ".json"), msg)
    return msg_id


def receive(app):
    """[(path, message)] waiting for `app`, oldest first. Unreadable files are dropped."""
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


def write_status(app, info=None):
    _write_json_atomic(os.path.join(root(), "status", app + ".json"),
                       dict(info or {}, app=app, time=time.time(), protocol=PROTOCOL))


def read_status(app):
    try:
        with open(os.path.join(root(), "status", app + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def alive(app, max_age=ALIVE_SECONDS):
    status = read_status(app)
    return bool(status) and time.time() - status.get("time", 0) < max_age
