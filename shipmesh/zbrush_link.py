"""ShipMesh Link for ZBrush, on ZBrush's own GoZ protocol (no ZBrush plugin needed).

Blender -> ZBrush: write <project>/<name>.GoZ (+ .ztn), list it in GoZBrush/GoZ_ObjectList.txt,
set GoZBrush/GoZ_Application.txt to "Blender" and run GoZBrushFromApp - the same steps
ZBrush's Maya bridge takes. ZBrush imports the objects as SubTools.
ZBrush -> Blender: the GoZ button in ZBrush writes the files and the object list; Blender
watches the list and replaces the objects it sent (or adds new ones).
"""
import os
import re
import subprocess
import sys
import time
import zlib

import bpy
import numpy as np
from mathutils import Matrix

from . import goz, link, link_textures

KEY_PROP = "shipmesh_goz"                  # GoZ name the object travels under
GROUPS_PROP = "shipmesh_goz_groups"        # {polygroup id: material name} from the last send
COLLECTION = "ShipMesh from ZBrush"
APP_NAME = "Blender"

# Blender (Z up) -> GoZ, as GoB maps it: GoZ Y = -Blender Z (ZBrush's Y axis points down).
TO_GOZ = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))
FROM_GOZ = TO_GOZ.inverted()

state = {"last": "", "list_mtime": None, "own_mtime": None, "running": False, "checked": 0.0}


def running_cached(max_age=5.0):
    """For the panel header: is ZBrush open (Windows task list, at most every few seconds)."""
    now = time.time()
    if now - state["checked"] > max_age:
        state["checked"] = now
        state["running"] = bool(zbrush_running())
    return state["running"]


def log(text):
    from . import link_blender  # shared log and Copy log button
    link_blender.log("ZBrush: " + text)
    state["last"] = text


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

def pixologic_dir():
    if os.environ.get("SHIPMESH_GOZ_DIR"):
        return os.environ["SHIPMESH_GOZ_DIR"]
    if os.name == "nt":
        return os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Pixologic")
    if sys.platform == "darwin":
        return "/Users/Shared/Pixologic"
    return os.path.join(os.path.expanduser("~"), "Pixologic")


def gozbrush_dir():
    return os.path.join(pixologic_dir(), "GoZBrush")


def object_list_path():
    return os.path.join(gozbrush_dir(), "GoZ_ObjectList.txt")


def project_dir():
    """Where ZBrush reads and writes GoZ files (GoZ_ProjectPath.txt), default project otherwise."""
    try:
        with open(os.path.join(gozbrush_dir(), "GoZ_ProjectPath.txt"), encoding="utf-8") as f:
            path = f.read().strip()
        if path:
            return path
    except OSError:
        pass
    return os.path.join(pixologic_dir(), "GoZProjects", "Default")


def goz_installed():
    return os.path.isdir(gozbrush_dir())


def safe_name(name):
    """ZBrush-friendly SubTool name: letters, digits, _ and - only."""
    out = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_-")
    return re.sub(r"_+", "_", out) or "Object"


def _write_text(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def ensure_blender_app():
    """Register Blender as a GoZ target (GoZApps/Blender) if nothing has yet - GoB uses the same entry."""
    app = os.path.join(pixologic_dir(), "GoZApps", APP_NAME)
    os.makedirs(app, exist_ok=True)
    info = os.path.join(app, "GoZ_Info.txt")
    if not os.path.isfile(info):
        _write_text(info, 'NAME\t\t\t=\t"Blender"\nGOZ_VERSION\t\t=\t1\nEXTENSION\t\t=\t".GoZ"\n'
                          'TAMPLATE\t\t=\t"GoZ Complete Binary.GoZ"\n\n'
                          "EXPORT_FLIP_Y\t\t\t=\tFALSE\nEXPORT_FLIP_Z\t\t\t=\tFALSE\n"
                          "IMPORT_FLIP_Y\t\t\t=\tFALSE\nIMPORT_FLIP_Z\t\t\t=\tFALSE\n\n"
                          "NORMAL_MAP_FLIP_VERT\t\t=\tFALSE\nTEXTURE_MAP_FLIP_VERT\t\t=\tFALSE\n"
                          "DISPLACEMENT_MAP_FLIP_VERT\t=\tFALSE\n")
    config = os.path.join(app, "GoZ_Config.txt")
    if not os.path.isfile(config) and bpy.app.binary_path:
        _write_text(config, f'PATH = "{bpy.app.binary_path.replace(os.sep, "/")}"')


# ---------------------------------------------------------------------------
# Blender -> GoZ
# ---------------------------------------------------------------------------

def _group_id(material_name, used):
    gid = zlib.crc32(material_name.encode("utf-8")) & 0xFFFF or 1
    while gid in used:  # unique per object
        gid = (gid * 7 + 1) & 0xFFFF or 1
    used.add(gid)
    return gid


def mesh_to_goz(obj, send=("uv", "groups", "polypaint")):
    """GoZMesh of the object's own mesh (no modifiers), in world space. N-gons are split.
    send: which extras go along ("uv", "groups", "polypaint")."""
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    ngons = [f for f in bm.faces if len(f.verts) > 4]
    if ngons:
        bmesh.ops.triangulate(bm, faces=ngons)
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    mat = TO_GOZ @ obj.matrix_world
    verts = np.array([tuple(mat @ v.co) for v in bm.verts], dtype=np.float32).reshape(-1, 3)
    faces = np.full((len(bm.faces), 4), goz.TRI, dtype=np.uint32)
    for i, f in enumerate(bm.faces):
        idx = [v.index for v in f.verts]
        faces[i, :len(idx)] = idx

    uvs = None
    uv_layer = bm.loops.layers.uv.active if "uv" in send else None
    if uv_layer is not None:
        uvs = np.zeros((len(bm.faces), 4, 2), dtype=np.float32)
        for i, f in enumerate(bm.faces):
            for j, loop in enumerate(f.loops):
                u, v = loop[uv_layer].uv
                uvs[i, j] = (u, 1.0 - v)  # GoZ V points down

    groups, mapping = None, {}
    slots = [s.material.name if s.material else "" for s in obj.material_slots]
    fs = bm.faces.layers.int.get(FACE_SETS)  # face sets ride along through the n-gon split
    if "groups" in send and fs is not None and len({x for x in slots if x}) <= 1:
        groups = np.clip(np.array([f[fs] for f in bm.faces], dtype=np.int64), 1, 65535).astype(np.uint16)
    elif slots and "groups" in send:
        used, ids = set(), []
        for name in slots:
            ids.append(_group_id(name or "none", used))
        groups = np.array([ids[min(f.material_index, len(ids) - 1)] for f in bm.faces], dtype=np.uint16)
        mapping = {str(gid): name for gid, name in zip(ids, slots) if name}

    polypaint = None
    col = None
    if "polypaint" in send:
        wanted = material_color_name(obj)  # what the material shows is what ZBrush should get
        col = obj.data.color_attributes.get(wanted) if wanted else None
        col = col or obj.data.color_attributes.active_color
    if col is not None and len(col.data):
        key = "color_srgb" if hasattr(col.data[0], "color_srgb") else "color"
        data = np.zeros(len(col.data) * 4, dtype=np.float32)
        col.data.foreach_get(key, data)
        data = data.reshape(-1, 4)[:, :3].astype(np.float64)
        nv = len(obj.data.vertices)
        if col.domain == "POINT":
            rgb = data
        else:  # face corners: average per vertex
            vidx = np.zeros(len(obj.data.loops), dtype=np.int64)
            obj.data.loops.foreach_get("vertex_index", vidx)
            cnt = np.maximum(np.bincount(vidx, minlength=nv), 1)
            rgb = np.stack([np.bincount(vidx, data[:, c], minlength=nv) / cnt for c in range(3)], axis=1)
        polypaint = np.clip(np.round(rgb * 255), 0, 255).astype(np.uint8)
    bm.free()
    return goz.GoZMesh(safe_name(obj.get(KEY_PROP) or obj.name), verts, faces, uvs, groups, polypaint), mapping


def zbrush_import_script(kind="SHIPMESH"):
    """The script ZBrush is started with. Only compiled scripts (.zsc): ZBrush 2026.2 neither
    runs nor compiles a .txt ZScript it is handed, so ShipMesh_Import.txt alone does nothing
    there. Until a compiled ShipMesh_Import.zsc sits next to it, GoB's script does the import."""
    folder = os.path.join(os.path.dirname(__file__), "companions", "zbrush")
    own = os.path.join(folder, "ShipMesh_Import.zsc")
    if kind != "GOB" and os.path.isfile(own):
        return own
    return os.path.join(folder, "GoB_Import.zsc")


BIG_MESH = 1_000_000  # vertices: above this ZBrush takes long to load a GoZ file


def big_meshes(objects):
    """(name, vertex count) of meshes ZBrush will be slow to take in."""
    return [(o.name, len(o.data.vertices)) for o in objects
            if o.type == "MESH" and len(o.data.vertices) > BIG_MESH]


def zbrush_exe():
    """ZBrush.exe as GoZ knows it (GoZBrush/GoZ_Config.txt), else the usual install folders."""
    try:
        with open(os.path.join(gozbrush_dir(), "GoZ_Config.txt"), encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r'\s*PATH\s*=\s*"?([^"\r\n]+)"?', line)
                if m and os.path.isfile(m.group(1).strip()):
                    return m.group(1).strip()
    except OSError:
        pass
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),):
            try:
                dirs = sorted((d for d in os.listdir(base) if "zbrush" in d.lower()), reverse=True)
            except OSError:
                continue
            for d in dirs:
                exe = os.path.join(base, d, "ZBrush.exe")
                if os.path.isfile(exe):
                    return exe
    return ""


def write_script_vars(folder):
    """GoB_variables.zvr: the settings the import script reads (ZBrush's variable file format)."""
    def item(text):
        return b"\x00S" + text.encode("utf-8")
    data = (b"\xe9\x03\x00\x00" + bytes([7]) + b"\x00\x00" + item(".GoZ") + item(".bmp") + item("_diff")
            + item("_norm") + item("_disp") + item("ShipMesh") + item(folder) + b"\x00")
    tmp = os.path.join(folder, "GoB_variables.zvr.tmp")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, os.path.join(folder, "GoB_variables.zvr"))


def gozbrush_exe():
    for exe in ("GoZBrushFromApp.exe", "GoZBrushFromApp.app"):
        path = os.path.join(gozbrush_dir(), exe)
        if os.path.exists(path):
            return path
    return ""


def send(objects, what=("uv", "groups", "polypaint"), script="SHIPMESH"):
    """Write the objects for ZBrush and wake it up. Returns (ok, message)."""
    meshes = [o for o in objects if o.type == "MESH" and len(o.data.polygons)]
    if not meshes:
        return False, "Nothing to send - select mesh objects"
    if not goz_installed():
        return False, f"GoZ not found ({gozbrush_dir()}) - start ZBrush once so it installs GoZ"
    folder = project_dir().replace("\\", "/").rstrip("/") + "/"
    os.makedirs(folder, exist_ok=True)
    ensure_blender_app()
    paths, names, notes = [], set(), []
    for obj in meshes:
        gm, mapping = mesh_to_goz(obj, what)
        base, i = gm.name, 1
        while gm.name in names:
            gm.name = f"{base}_{i}"
            i += 1
        names.add(gm.name)
        stem = folder + gm.name
        goz.write(stem + ".GoZ", gm)
        # An EMPTY .ztn = "new object": ZBrush adds it to the tool you are in (GoZ_Config
        # IMPORT_AS_SUBTOOL). ZBrush itself writes the path of a saved ZTool there; with a path,
        # ZBrush switches to that tool and hunts its SubTools for the name - forever, if absent.
        _write_text(stem + ".ztn", "")
        obj[KEY_PROP] = gm.name
        obj[GROUPS_PROP] = mapping
        paths.append(stem)
        if obj.modifiers:
            notes.append(f"{obj.name}: modifiers not sent (they stay in Blender)")
    _write_text(object_list_path(), "\n".join(paths) + "\n")
    _write_text(os.path.join(gozbrush_dir(), "GoZ_Application.txt"), APP_NAME)
    state["own_mtime"] = state["list_mtime"] = _mtime(object_list_path())
    zb, script = zbrush_exe(), zbrush_import_script(script)
    if zb and os.path.isfile(script):
        # As GoB does: ZBrush.exe + an import ZScript. A running ZBrush gets the script and imports
        # into the tool you are in, replacing SubTools of the same name; a closed one starts.
        write_script_vars(folder)
        _launch_zbrush(zb, script)
    elif gozbrush_exe():
        _launch(gozbrush_exe())
        notes.append("ZBrush.exe not found - GoZ adds the objects as new SubTools")
    else:
        notes.append("ZBrush not found - in ZBrush use GoZ > Import")
    msg = f"Sent {len(paths)} object(s) to ZBrush: {', '.join(os.path.basename(p) for p in paths)}"
    if notes:
        msg += " (" + "; ".join(notes) + ")"
    log(msg)
    return True, msg


def _launch_zbrush(exe, script):
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-a", exe, script], env=link.clean_env())
    else:
        subprocess.Popen([exe, script], cwd=os.path.dirname(exe), env=link.clean_env(),
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _launch(exe):
    if sys.platform == "darwin":
        subprocess.Popen(["open", exe], env=link.clean_env())
    else:
        subprocess.Popen([exe], cwd=os.path.dirname(exe), env=link.clean_env(),
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


# ---------------------------------------------------------------------------
# GoZ -> Blender
# ---------------------------------------------------------------------------

def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def pending():
    """GoZ files ZBrush listed since we last looked (empty if the list is our own send)."""
    mt = _mtime(object_list_path())
    if mt is None or mt == state["list_mtime"]:
        return []
    if state["list_mtime"] is None:  # first look after Blender started: don't replay old sends
        state["list_mtime"] = mt
        return []
    try:
        with open(object_list_path(), encoding="utf-8", errors="replace") as f:
            lines = [ln.strip() for ln in f if ln.strip()]
    except OSError:
        return []
    files = [ln + ".GoZ" if not ln.lower().endswith(".goz") else ln for ln in lines]
    if not all(os.path.isfile(p) for p in files):
        return []  # ZBrush still writing; try again next tick
    return files


def mark_done():
    state["list_mtime"] = _mtime(object_list_path())


def find_target(name):
    for o in bpy.data.objects:
        if o.type == "MESH" and o.get(KEY_PROP) == name:
            return o
    o = bpy.data.objects.get(name)
    return o if o is not None and o.type == "MESH" else None


FACE_SETS = ".sculpt_face_set"  # Blender's polygroups: shown in Sculpt Mode, kept for the way back


def _old_pg(obj):
    """Per-polygroup materials made by ShipMesh before 0.14.1 (<object>_PG<n>)."""
    return re.compile(re.escape(obj.name) + r"_PG\d+(\.\d{3})?$")


def apply_polygroups(obj, me, groups, mapping):
    """Polygroups become face sets. Materials follow only groups that came from Blender
    materials (the send's mapping); everything else keeps the object's own material,
    instead of one new material per polygroup. Returns notes."""
    pg = _old_pg(obj)
    mats = [m for m in me.materials if m is not None and not pg.match(m.name)]
    if not mats:
        mats = [bpy.data.materials.get(obj.name) or bpy.data.materials.new(obj.name)]
    idx = None
    if groups is not None and len(groups) == len(me.polygons):
        attr = me.attributes.get(FACE_SETS) or me.attributes.new(FACE_SETS, "INT", "FACE")
        attr.data.foreach_set("value", groups.astype(np.int32))
        slot = {}
        for gid in set(groups.tolist()):
            m = bpy.data.materials.get(mapping.get(str(gid), "")) if mapping else None
            if m is not None:
                if m not in mats:
                    mats.append(m)
                slot[gid] = mats.index(m)
        idx = np.array([slot.get(g, 0) for g in groups.tolist()], dtype=np.int32)
    me.materials.clear()
    for m in mats:
        me.materials.append(m)
    if idx is not None:
        me.polygons.foreach_set("material_index", idx)
    for m in [m for m in bpy.data.materials if pg.match(m.name) and m.users == 0]:
        bpy.data.materials.remove(m)  # leftovers of older versions
    return []


def _material_for_group(obj, gid, mapping, made):
    name = mapping.get(str(gid))
    mat = bpy.data.materials.get(name) if name else None
    if mat is None:
        mat = made.get(gid)
    if mat is None:
        mat = bpy.data.materials.new(f"{obj.name}_PG{gid}")
        r, g, b = ((gid >> 10) & 31) / 31, ((gid >> 5) & 31) / 31, (gid & 31) / 31
        mat.diffuse_color = (0.3 + 0.7 * r, 0.3 + 0.7 * g, 0.3 + 0.7 * b, 1.0)
        made[gid] = mat
    return mat


def material_color_name(obj):
    """The colour attribute the object's materials read (Color Attribute / Attribute nodes)."""
    for slot in obj.material_slots:
        mat = slot.material
        if not mat or not mat.use_nodes or not mat.node_tree:
            continue
        for n in mat.node_tree.nodes:
            if n.type == "VERTEX_COLOR" and n.layer_name:
                return n.layer_name
            if n.type == "ATTRIBUTE" and n.attribute_name and n.attribute_type in {"GEOMETRY", "INSTANCER"} \
                    and n.attribute_name not in {"UVMap"}:
                if n.attribute_name in obj.data.color_attributes:
                    return n.attribute_name
    return None


def _copy_color_attrs(src, dst, skip=()):
    """Colour attributes of the old mesh, where the topology still fits them."""
    for a in src.color_attributes:
        if a.name in skip or a.name in dst.color_attributes:
            continue
        size = {"POINT": len(dst.vertices), "CORNER": len(dst.loops)}.get(a.domain)
        if size is None or size != len(a.data):
            continue
        key = "color_srgb" if a.data_type == "BYTE_COLOR" and len(a.data) and hasattr(a.data[0], "color_srgb") else "color"
        buf = np.zeros(len(a.data) * 4, dtype=np.float32)
        a.data.foreach_get(key, buf)
        b = dst.color_attributes.new(a.name, a.data_type, a.domain)
        b.data.foreach_set(key, buf)


def build_mesh(gm, matrix_world, take=("uv", "polypaint"), like=None, wanted_color=None):
    """`like`: the mesh this one replaces - its UV map and colour attribute names are kept,
    because materials (UV Map, Color Attribute nodes) look them up by name."""
    """bpy mesh from a GoZMesh, in the object's local space (array calls: sculpts have millions of faces)."""
    m = np.array(matrix_world.inverted() @ FROM_GOZ, dtype=np.float64)
    verts = gm.verts.astype(np.float64) @ m[:3, :3].T + m[:3, 3]
    is_quad = gm.faces[:, 3] != goz.TRI
    sizes = np.where(is_quad, 4, 3)
    loops = gm.faces[:, :4][np.arange(4)[None, :] < sizes[:, None]].astype(np.int32)  # row order kept
    me = bpy.data.meshes.new(gm.name)
    me.vertices.add(len(verts))
    me.vertices.foreach_set("co", verts.astype(np.float32).ravel())
    me.loops.add(len(loops))
    me.loops.foreach_set("vertex_index", loops)
    me.polygons.add(len(sizes))
    starts = np.zeros(len(sizes), dtype=np.int32)
    starts[1:] = np.cumsum(sizes)[:-1]
    me.polygons.foreach_set("loop_start", starts)
    if bpy.app.version < (4, 0, 0):
        me.polygons.foreach_set("loop_total", sizes.astype(np.int32))
    me.update(calc_edges=True)
    if "uv" in take and gm.uvs is not None and len(gm.uvs) == len(sizes):
        uv_name = like.uv_layers.active.name if like is not None and like.uv_layers.active else "UVMap"
        uv = me.uv_layers.new(name=uv_name)
        coords = gm.uvs[np.arange(4)[None, :] < sizes[:, None]].astype(np.float32)
        coords[:, 1] = 1.0 - coords[:, 1]  # GoZ V points down
        uv.data.foreach_set("uv", coords.ravel())
    old_col = like.color_attributes.active_color if like is not None else None
    col_name = wanted_color or (old_col.name if old_col is not None else "Polypaint")
    if wanted_color and old_col is None:
        old_col = True  # the material asks for colour: write it even if it was never painted
    if "polypaint" in take and gm.polypaint is not None and len(gm.polypaint) == len(verts):
        # The object had colours (sent as polypaint): they come back under the same name.
        # Without any: only real paint makes a new attribute (all white = never painted).
        if old_col is not None or (gm.polypaint != 255).any():
            attr = me.color_attributes.new(col_name, "BYTE_COLOR", "POINT")
            rgba = np.ones((len(verts), 4), dtype=np.float32)
            rgba[:, :3] = gm.polypaint / 255.0
            key = "color_srgb" if hasattr(attr.data[0], "color_srgb") else "color"
            attr.data.foreach_set(key, rgba.ravel())
            me.color_attributes.active_color = attr
    if like is not None:
        written = {col_name} if me.color_attributes.get(col_name) is not None else set()
        stale = {"Polypaint"} if written and col_name != "Polypaint" else set()  # an older import's name
        _copy_color_attrs(like, me, skip=written | stale)  # the rest, when the vertex / corner count still matches
        if me.color_attributes.get(col_name) is not None:
            me.color_attributes.active_color = me.color_attributes[col_name]
            me.color_attributes.render_color_index = me.color_attributes.active_color_index
    me.validate()
    me.update()
    return me


def receive_file(path, take=("uv", "groups", "polypaint", "maps")):
    """Import one GoZ file: replace the object it came from, or add a new one. Returns a summary.
    take: what to use besides the mesh ("uv", "groups", "polypaint", "maps")."""
    gm = goz.read(path)
    if "groups" not in take:
        gm.groups = None
    obj = find_target(gm.name)
    notes = []
    if obj is None:
        me = build_mesh(gm, Matrix.Identity(4), take)
        obj = bpy.data.objects.new(gm.name, me)
        coll = bpy.data.collections.get(COLLECTION) or bpy.data.collections.new(COLLECTION)
        if coll.name not in bpy.context.scene.collection.children:
            bpy.context.scene.collection.children.link(coll)
        coll.objects.link(obj)
        obj[KEY_PROP] = gm.name
        verb = "added"
    else:
        old = obj.data
        smooth = bool(len(old.polygons)) and old.polygons[0].use_smooth
        me = build_mesh(gm, obj.matrix_world, take, like=old, wanted_color=material_color_name(obj))
        for m in old.materials:  # keep the slots; polygroups are mapped onto them below
            me.materials.append(m)
        obj.data = me
        if smooth:
            me.shade_smooth()
        if old.users == 0:
            bpy.data.meshes.remove(old)
        verb = "updated"
    mapping = dict(obj.get(GROUPS_PROP) or {})
    notes += apply_polygroups(obj, me, gm.groups, mapping)
    if "polypaint" in take:
        note = show_polypaint(obj, me)
        if note:
            notes.append(note)
    maps = {k: v for k, v in gm.maps.items() if v and os.path.isfile(v)} if "maps" in take else {}
    if maps:
        notes.append(wire_maps(obj, maps))
    log_line = f"{verb} '{obj.name}' ({len(me.vertices)} verts)"
    return log_line + (" - " + "; ".join(notes) if notes else "")


POLYPAINT_NODE = "ShipMesh Polypaint"
_PLAIN_GREY = 0.8  # Base Color of a material nobody has touched


def show_polypaint(obj, me):
    """Polypaint has to be seen: a Color Attribute node into Base Color of the object's
    untouched materials (new from ZBrush, or left bare by 0.23.0 and earlier, which imported
    painted objects white). A material with anything on Base Color, or a colour picked by
    hand, is left alone."""
    col = me.color_attributes.active_color
    if col is None:
        return ""
    done = []
    for mat in me.materials:
        if mat is None or mat.name in done:
            continue
        if not mat.node_tree:
            mat.use_nodes = True
        nt = mat.node_tree
        if nt is None:
            continue
        node = nt.nodes.get(POLYPAINT_NODE)
        if node is not None and node.type == "VERTEX_COLOR":
            node.layer_name = col.name  # ours from an earlier import: follow the attribute's name
            continue
        if any(n.type == "VERTEX_COLOR" or (n.type == "ATTRIBUTE" and n.attribute_name in me.color_attributes)
               for n in nt.nodes):
            continue  # already reads a colour attribute
        bsdf = link_textures._principled(nt)
        base = bsdf.inputs.get("Base Color")
        if base is None or base.is_linked:
            continue
        r, g, b = base.default_value[:3]
        if max(abs(r - _PLAIN_GREY), abs(g - _PLAIN_GREY), abs(b - _PLAIN_GREY)) > 0.01:
            continue  # a colour somebody chose
        node = nt.nodes.new("ShaderNodeVertexColor")
        node.name = node.label = POLYPAINT_NODE
        node.layer_name = col.name
        node.location = (bsdf.location.x - 220, bsdf.location.y)
        nt.links.new(node.outputs["Color"], base)
        done.append(mat.name)
    return f"polypaint shown on {', '.join(repr(n) for n in done)}" if done else ""


def wire_maps(obj, maps):
    """Texture / normal / displacement maps from ZBrush into the object's first material."""
    mat = obj.active_material or (obj.data.materials[0] if obj.data.materials else None)
    if mat is None:
        mat = bpy.data.materials.new(obj.name)
        obj.data.materials.append(mat)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = link_textures._principled(nt)
    frame = nt.nodes.get("ShipMesh ZBrush") or nt.nodes.new("NodeFrame")
    frame.name = frame.label = "ShipMesh ZBrush"
    x0, y0 = bsdf.location.x - 700, bsdf.location.y - 900
    done = []
    if "texture" in maps:
        n = link_textures._node(nt, "ShipMesh ZB texture", "ShaderNodeTexImage", frame, (x0, y0))
        n.image = link_textures._load_image(maps["texture"], "sRGB")
        link_textures._set_input(nt, bsdf, ("Base Color",), n.outputs["Color"])
        done.append("texture")
    if "normal" in maps:
        n = link_textures._node(nt, "ShipMesh ZB normal", "ShaderNodeTexImage", frame, (x0, y0 - 290))
        n.image = link_textures._load_image(maps["normal"], "Non-Color")
        nmap = link_textures._node(nt, "ShipMesh ZB Normal Map", "ShaderNodeNormalMap", frame, (x0 + 320, y0 - 290))
        nt.links.new(n.outputs["Color"], nmap.inputs["Color"])
        link_textures._set_input(nt, bsdf, ("Normal",), nmap.outputs["Normal"])
        done.append("normal")
    if "displacement" in maps:
        n = link_textures._node(nt, "ShipMesh ZB displacement", "ShaderNodeTexImage", frame, (x0, y0 - 580))
        n.image = link_textures._load_image(maps["displacement"], "Non-Color")
        disp = link_textures._node(nt, "ShipMesh ZB Displacement", "ShaderNodeDisplacement", frame,
                                   (x0 + 320, y0 - 580))
        disp.inputs["Midlevel"].default_value = 0.5
        disp.inputs["Scale"].default_value = 0.1
        nt.links.new(n.outputs["Color"], disp.inputs["Height"])
        out = next((x for x in nt.nodes if x.type == "OUTPUT_MATERIAL"), None)
        if out is not None:
            nt.links.new(disp.outputs["Displacement"], out.inputs["Displacement"])
        done.append("displacement")
    return f"maps on '{mat.name}': " + ", ".join(done)


def receive_pending(take=None):
    """Import what ZBrush sent. Returns the number of objects."""
    if take is None:
        scene = getattr(bpy.context, "scene", None)
        take = set(scene.sfe.zb_take) if scene is not None else {"uv", "groups", "polypaint", "maps"}
    files = pending()
    if not files:
        return 0
    mark_done()
    for p in files:
        try:
            log(receive_file(p, take))
        except Exception as ex:  # one broken file must not stop the rest
            log(f"could not import {os.path.basename(p)}: {ex}")
    return len(files)


def zbrush_running():
    """True/False on Windows, None where we can't tell."""
    if os.name != "nt":
        return None
    try:
        proc = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, timeout=5,
                              stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    out = (proc.stdout or b"").lower()
    return (b"zbrush.exe" in out) if out else None


def gob_enabled():
    """GoB watches the same GoZ list; with both on, everything arrives twice."""
    try:
        return any("gob" in k.lower().split(".")[-1] for k in bpy.context.preferences.addons.keys())
    except Exception:  # noqa: BLE001
        return False
