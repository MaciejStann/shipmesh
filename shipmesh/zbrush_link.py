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

from . import goz, link_textures

KEY_PROP = "shipmesh_goz"                  # GoZ name the object travels under
GROUPS_PROP = "shipmesh_goz_groups"        # {polygroup id: material name} from the last send
COLLECTION = "ShipMesh from ZBrush"
APP_NAME = "Blender"

# Blender (Z up) -> GoZ, as GoB maps it: GoZ Y = -Blender Z (ZBrush's Y axis points down).
TO_GOZ = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))
FROM_GOZ = TO_GOZ.inverted()

state = {"last": "", "list_mtime": None, "own_mtime": None}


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
    if slots and "groups" in send:
        used, ids = set(), []
        for name in slots:
            ids.append(_group_id(name or "none", used))
        groups = np.array([ids[min(f.material_index, len(ids) - 1)] for f in bm.faces], dtype=np.uint16)
        mapping = {str(gid): name for gid, name in zip(ids, slots) if name}

    polypaint = None
    col = obj.data.color_attributes.active_color if "polypaint" in send else None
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


def gozbrush_exe():
    for exe in ("GoZBrushFromApp.exe", "GoZBrushFromApp.app"):
        path = os.path.join(gozbrush_dir(), exe)
        if os.path.exists(path):
            return path
    return ""


def send(objects, what=("uv", "groups", "polypaint")):
    """Write the objects for ZBrush and wake it up. Returns (ok, message)."""
    meshes = [o for o in objects if o.type == "MESH" and len(o.data.polygons)]
    if not meshes:
        return False, "Nothing to send - select mesh objects"
    if not goz_installed():
        return False, f"GoZ not found ({gozbrush_dir()}) - start ZBrush once so it installs GoZ"
    folder = project_dir()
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
        stem = os.path.join(folder, gm.name).replace("\\", "/")
        goz.write(stem + ".GoZ", gm)
        _write_text(stem + ".ztn", stem)
        obj[KEY_PROP] = gm.name
        obj[GROUPS_PROP] = mapping
        paths.append(stem)
        if obj.modifiers:
            notes.append(f"{obj.name}: modifiers not sent (they stay in Blender)")
    _write_text(object_list_path(), "\n".join(paths) + "\n")
    _write_text(os.path.join(gozbrush_dir(), "GoZ_Application.txt"), APP_NAME)
    state["own_mtime"] = state["list_mtime"] = _mtime(object_list_path())
    exe = gozbrush_exe()
    if exe:
        _launch(exe)
    else:
        notes.append("GoZBrushFromApp not found - in ZBrush use GoZ > Import")
    msg = f"Sent {len(paths)} object(s) to ZBrush: {', '.join(os.path.basename(p) for p in paths)}"
    if notes:
        msg += " (" + "; ".join(notes) + ")"
    log(msg)
    return True, msg


def _launch(exe):
    if sys.platform == "darwin":
        subprocess.Popen(["open", exe])
    else:
        subprocess.Popen([exe], cwd=os.path.dirname(exe),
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


def build_mesh(gm, matrix_world, take=("uv", "polypaint")):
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
        uv = me.uv_layers.new(name="UVMap")
        coords = gm.uvs[np.arange(4)[None, :] < sizes[:, None]].astype(np.float32)
        coords[:, 1] = 1.0 - coords[:, 1]  # GoZ V points down
        uv.data.foreach_set("uv", coords.ravel())
    if "polypaint" in take and gm.polypaint is not None and len(gm.polypaint) == len(verts):
        if (gm.polypaint != 255).any():  # all white = never painted
            attr = me.color_attributes.new("Polypaint", "BYTE_COLOR", "POINT")
            rgba = np.ones((len(verts), 4), dtype=np.float32)
            rgba[:, :3] = gm.polypaint / 255.0
            key = "color_srgb" if hasattr(attr.data[0], "color_srgb") else "color"
            attr.data.foreach_set(key, rgba.ravel())
            me.color_attributes.active_color = attr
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
        me = build_mesh(gm, obj.matrix_world, take)
        for m in old.materials:  # keep the slots; polygroups are mapped onto them below
            me.materials.append(m)
        obj.data = me
        if smooth:
            me.shade_smooth()
        if old.users == 0:
            bpy.data.meshes.remove(old)
        verb = "updated"
    mapping = dict(obj.get(GROUPS_PROP) or {})
    single = gm.groups is not None and len(set(gm.groups.tolist())) == 1 and not mapping
    if single and verb == "updated" and me.materials:
        pass  # one polygroup and nothing to map: keep the object's own material
    elif single:
        mat = bpy.data.materials.get(obj.name) or bpy.data.materials.new(obj.name)
        me.materials.append(mat)
    elif gm.groups is not None and len(gm.groups) == len(me.polygons):
        made, slot_of = {}, {}
        for gid in sorted(set(gm.groups.tolist())):
            mat = _material_for_group(obj, gid, mapping, made)
            if mat.name not in [m.name for m in me.materials if m]:
                me.materials.append(mat)
            slot_of[gid] = [m.name if m else "" for m in me.materials].index(mat.name)
        idx = np.array([slot_of[g] for g in gm.groups.tolist()], dtype=np.int32)
        me.polygons.foreach_set("material_index", idx)
        if made:
            notes.append(f"{len(made)} new polygroup material(s)")
    maps = {k: v for k, v in gm.maps.items() if v and os.path.isfile(v)} if "maps" in take else {}
    if maps:
        notes.append(wire_maps(obj, maps))
    log_line = f"{verb} '{obj.name}' ({len(me.vertices)} verts)"
    return log_line + (" - " + "; ".join(notes) if notes else "")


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
