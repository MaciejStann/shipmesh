"""Mesh / UV / object checks.

Adding a new check
------------------
Write a function ``fn(obj, md, settings) -> list[Issue]`` and decorate it with
``@check("my_id", "Label", "Tooltip")``. It shows up automatically in the
"Checks" toggles and runs on every Scan / Export.

If the check finds concrete mesh elements, also pass ``select=getter`` where
``getter(md, settings) -> (domain, indices)`` and domain is 'VERT', 'EDGE' or
'FACE'. The panel then shows a "select" button for that issue.

``md`` is a :class:`MeshData` built from the *evaluated* mesh (modifiers
applied), because that is what ends up in the FBX.
"""

import re
from dataclasses import dataclass

import numpy as np

ERROR, WARNING, INFO = "ERROR", "WARNING", "INFO"
SEVERITY_ORDER = {ERROR: 0, WARNING: 1, INFO: 2}


@dataclass
class Issue:
    severity: str
    check_id: str
    obj_name: str
    message: str
    can_select: bool = False


@dataclass
class CheckDef:
    id: str
    label: str
    description: str
    default: bool
    run: object
    select: object = None


CHECKS = {}


def check(check_id, label, description, default=True, select=None):
    def deco(fn):
        CHECKS[check_id] = CheckDef(check_id, label, description, default, fn, select)
        return fn
    return deco


# ---------------------------------------------------------------------------
# Mesh data as numpy arrays (lazy, cached per mesh)
# ---------------------------------------------------------------------------

def _fg(collection, attr, count, dtype, stride=1):
    arr = np.empty(count * stride, dtype=dtype)
    if count:
        collection.foreach_get(attr, arr)
    return arr.reshape(-1, stride) if stride > 1 else arr


class MeshData:
    """Numpy views of a bpy Mesh. Every array is computed once, on demand."""

    def __init__(self, mesh):
        self.mesh = mesh
        self.n_verts = len(mesh.vertices)
        self.n_edges = len(mesh.edges)
        self.n_faces = len(mesh.polygons)
        self.n_loops = len(mesh.loops)
        self._cache = {}

    def _get(self, key, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    @property
    def loop_start(self):
        return self._get("loop_start", lambda: _fg(self.mesh.polygons, "loop_start", self.n_faces, np.int64))

    @property
    def loop_total(self):
        return self._get("loop_total", lambda: _fg(self.mesh.polygons, "loop_total", self.n_faces, np.int64))

    @property
    def face_area(self):
        return self._get("face_area", lambda: _fg(self.mesh.polygons, "area", self.n_faces, np.float64))

    @property
    def material_index(self):
        return self._get("material_index", lambda: _fg(self.mesh.polygons, "material_index", self.n_faces, np.int64))

    @property
    def loop_edge(self):
        return self._get("loop_edge", lambda: _fg(self.mesh.loops, "edge_index", self.n_loops, np.int64))

    @property
    def edge_verts(self):
        return self._get("edge_verts", lambda: _fg(self.mesh.edges, "vertices", self.n_edges, np.int64, 2))

    @property
    def edge_face_count(self):
        return self._get("edge_face_count",
                         lambda: np.bincount(self.loop_edge, minlength=self.n_edges) if self.n_loops
                         else np.zeros(self.n_edges, np.int64))

    @property
    def tri_count(self):
        return int(np.maximum(self.loop_total - 2, 0).sum()) if self.n_faces else 0

    def uv(self, layer_index=0):
        """Loop UVs of a layer as (n_loops, 2) float64, or None."""
        def build():
            layers = self.mesh.uv_layers
            if layer_index >= len(layers):
                return None
            return _fg(layers[layer_index].data, "uv", self.n_loops, np.float64, 2)
        return self._get(("uv", layer_index), build)

    def uv_face_signed_area(self, layer_index=0):
        """Signed UV area per face (shoelace). Positive = normal, negative = flipped."""
        def build():
            uv = self.uv(layer_index)
            if uv is None or not self.n_faces:
                return None
            idx = np.arange(self.n_loops)
            nxt = idx + 1
            last = self.loop_start + self.loop_total - 1
            nxt[last] = self.loop_start
            cross = uv[idx, 0] * uv[nxt, 1] - uv[nxt, 0] * uv[idx, 1]
            return 0.5 * np.add.reduceat(cross, self.loop_start)
        return self._get(("uv_area", layer_index), build)


def _idx(mask):
    return np.flatnonzero(mask)


# ---------------------------------------------------------------------------
# Element getters (shared by checks and the "select" button)
# ---------------------------------------------------------------------------

def get_ngons(md, settings, obj=None):
    return "FACE", _idx(md.loop_total > 4)


def get_zero_area_faces(md, settings, obj=None):
    return "FACE", _idx(md.face_area < 1e-10)


def get_non_manifold_edges(md, settings, obj=None):
    return "EDGE", _idx(md.edge_face_count > 2)


def get_open_edges(md, settings, obj=None):
    return "EDGE", _idx(md.edge_face_count == 1)


def get_loose(md, settings, obj=None):
    used = np.zeros(md.n_verts, bool)
    if md.n_edges:
        used[md.edge_verts.ravel()] = True
    loose_verts = ~used
    loose_edges = _idx(md.edge_face_count == 0)
    if loose_edges.size:
        loose_verts[md.edge_verts[loose_edges].ravel()] = True
    return "VERT", _idx(loose_verts)


def get_uv_out_of_bounds(md, settings, obj=None):
    uv = md.uv(0)
    if uv is None or not md.n_faces:
        return "FACE", np.empty(0, np.int64)
    eps = 1e-4
    bad_loop = ((uv < -eps) | (uv > 1 + eps)).any(axis=1)
    bad_face = np.add.reduceat(bad_loop.astype(np.int64), md.loop_start) > 0
    return "FACE", _idx(bad_face)


def get_uv_zero_area(md, settings, obj=None):
    area = md.uv_face_signed_area(0)
    if area is None:
        return "FACE", np.empty(0, np.int64)
    # only faces that have real 3D area, otherwise it's a geometry problem
    return "FACE", _idx((np.abs(area) < 1e-12) & (md.face_area >= 1e-10))


def get_uv_flipped(md, settings, obj=None):
    area = md.uv_face_signed_area(0)
    if area is None:
        return "FACE", np.empty(0, np.int64)
    return "FACE", _idx(area < -1e-12)


def uv_overlap(md, res=512, layer_index=0):
    """Rasterise UV triangles into a res x res grid (0-1 tile only).

    Returns (overlapping_face_indices, overlapped_pixels, covered_pixels).
    A pixel counts as overlapped when 2+ *different faces* cover its centre.
    Pixel centres exactly on an edge are skipped, so faces that only share an
    edge are not reported.
    """
    uv = md.uv(layer_index)
    empty = (np.empty(0, np.int64), 0, 0)
    if uv is None or not md.n_faces:
        return empty

    n_tri_face = np.maximum(md.loop_total - 2, 0)
    n_tris = int(n_tri_face.sum())
    if not n_tris:
        return empty

    # fan triangulation of every face: (s, s+i, s+i+1)
    tri_face = np.repeat(np.arange(md.n_faces), n_tri_face)
    first = np.repeat(md.loop_start, n_tri_face)
    csum = np.cumsum(n_tri_face)
    k = np.arange(n_tris) - np.repeat(csum - n_tri_face, n_tri_face) + 1
    A = uv[first] * res
    B = uv[first + k] * res
    C = uv[first + k + 1] * res

    lo = np.minimum(np.minimum(A, B), C)
    hi = np.maximum(np.maximum(A, B), C)
    # pixel i has its centre at i + 0.5
    pmin = np.clip(np.ceil(lo - 0.5), 0, res).astype(np.int64)
    pmax = np.clip(np.floor(hi - 0.5), -1, res - 1).astype(np.int64)
    size = pmax - pmin + 1
    ok = (size[:, 0] > 0) & (size[:, 1] > 0)
    span = np.where(ok, size.max(axis=1), 0)

    eps = 1e-7
    keys = []
    # bucket triangles by bounding box size so each batch can be vectorised
    limit = 1
    prev = 0
    budget = 4_000_000  # candidate pixels per batch
    while prev < res:
        sel = np.flatnonzero((span > prev) & (span <= limit))
        if sel.size:
            off = np.arange(limit)
            ox, oy = np.meshgrid(off, off, indexing="ij")
            ox = ox.ravel()
            oy = oy.ravel()
            chunk = max(1, budget // (limit * limit))
            for c0 in range(0, sel.size, chunk):
                t = sel[c0:c0 + chunk]
                px = pmin[t, 0][:, None] + ox[None, :]
                py = pmin[t, 1][:, None] + oy[None, :]
                valid = (px <= pmax[t, 0][:, None]) & (py <= pmax[t, 1][:, None])
                cx = px + 0.5
                cy = py + 0.5
                a, b, c = A[t], B[t], C[t]

                def edge(p, q):
                    return ((q[:, 0] - p[:, 0])[:, None] * (cy - p[:, 1][:, None])
                            - (q[:, 1] - p[:, 1])[:, None] * (cx - p[:, 0][:, None]))

                e0, e1, e2 = edge(a, b), edge(b, c), edge(c, a)
                inside = valid & (((e0 > eps) & (e1 > eps) & (e2 > eps))
                                  | ((e0 < -eps) & (e1 < -eps) & (e2 < -eps)))
                ti, ci = np.nonzero(inside)
                if ti.size:
                    pix = px[ti, ci] * res + py[ti, ci]
                    keys.append(pix * md.n_faces + tri_face[t[ti]])
        prev = limit
        limit *= 2

    if not keys:
        return empty
    keys = np.unique(np.concatenate(keys))       # unique (pixel, face) pairs
    pix = keys // md.n_faces
    face = keys % md.n_faces
    count = np.bincount(pix, minlength=res * res)
    over = count[pix] > 1
    faces = np.unique(face[over])
    return faces, int((count > 1).sum()), int((count > 0).sum())


def get_uv_overlap(md, settings, obj=None):
    res = getattr(settings, "uv_overlap_resolution", 512)
    return "FACE", uv_overlap(md, res)[0]


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

@check("geometry", "Empty mesh", "Mesh has no faces")
def check_geometry(obj, md, settings):
    if md.n_faces == 0:
        return [Issue(ERROR, "geometry", obj.name, "Mesh has no faces")]
    return []


@check("uv_missing", "Missing UV", "Mesh has no UV map")
def check_uv_missing(obj, md, settings):
    if md.n_faces and len(md.mesh.uv_layers) == 0:
        return [Issue(ERROR, "uv_missing", obj.name, "No UV map")]
    return []


@check("uv_layers", "UV channels", "Several UV maps / render UV is not the first one")
def check_uv_layers(obj, md, settings):
    layers = md.mesh.uv_layers
    out = []
    if len(layers) > 1:
        names = ", ".join(l.name for l in layers)
        out.append(Issue(INFO, "uv_layers", obj.name,
                         f"{len(layers)} UV maps exported ({names}); engine uses #1 for textures"))
        render = [i for i, l in enumerate(layers) if l.active_render]
        if render and render[0] != 0:
            out.append(Issue(WARNING, "uv_layers", obj.name,
                             f"Render UV is '{layers[render[0]].name}' but engine will use "
                             f"'{layers[0].name}' as UV0"))
    return out


@check("uv_overlap", "UV overlap", "Faces overlapping in UV 0-1 space (first UV map)",
       select=get_uv_overlap)
def check_uv_overlap(obj, md, settings):
    res = getattr(settings, "uv_overlap_resolution", 512)
    faces, over, covered = uv_overlap(md, res)
    if faces.size:
        pct = 100.0 * over / max(covered, 1)
        return [Issue(WARNING, "uv_overlap", obj.name,
                      f"{faces.size} faces overlap in UV (~{pct:.1f}% of used UV area)", True)]
    return []


@check("uv_zero_area", "Zero-area UV", "Faces collapsed to a point/line in UV",
       select=get_uv_zero_area)
def check_uv_zero_area(obj, md, settings):
    _, idx = get_uv_zero_area(md, settings)
    if idx.size:
        return [Issue(WARNING, "uv_zero_area", obj.name, f"{idx.size} faces with zero UV area", True)]
    return []


@check("uv_flipped", "Flipped UV", "Mirrored UV faces (fine if intentional)",
       select=get_uv_flipped)
def check_uv_flipped(obj, md, settings):
    _, idx = get_uv_flipped(md, settings)
    if idx.size:
        return [Issue(INFO, "uv_flipped", obj.name,
                      f"{idx.size} faces with flipped (mirrored) UVs", True)]
    return []


@check("uv_bounds", "UV outside 0-1", "UVs outside the 0-1 tile (fine for tiling textures)",
       select=get_uv_out_of_bounds)
def check_uv_bounds(obj, md, settings):
    _, idx = get_uv_out_of_bounds(md, settings)
    if idx.size:
        return [Issue(INFO, "uv_bounds", obj.name, f"{idx.size} faces have UVs outside 0-1", True)]
    return []


@check("ngons", "N-gons", "Faces with more than 4 vertices", select=get_ngons)
def check_ngons(obj, md, settings):
    _, idx = get_ngons(md, settings)
    if not idx.size:
        return []
    if getattr(settings, "triangulate", True):
        return [Issue(INFO, "ngons", obj.name,
                      f"{idx.size} n-gons (triangulated on export - check shading)", True)]
    return [Issue(WARNING, "ngons", obj.name,
                  f"{idx.size} n-gons and triangulation is OFF", True)]


@check("zero_area", "Degenerate faces", "Faces with (almost) zero area",
       select=get_zero_area_faces)
def check_zero_area(obj, md, settings):
    _, idx = get_zero_area_faces(md, settings)
    if idx.size:
        return [Issue(WARNING, "zero_area", obj.name, f"{idx.size} zero-area faces", True)]
    return []


@check("non_manifold", "Non-manifold edges", "Edges shared by more than 2 faces",
       select=get_non_manifold_edges)
def check_non_manifold(obj, md, settings):
    _, idx = get_non_manifold_edges(md, settings)
    if idx.size:
        return [Issue(WARNING, "non_manifold", obj.name,
                      f"{idx.size} edges shared by 3+ faces", True)]
    return []


@check("open_edges", "Open edges", "Boundary edges (holes) - fine for open meshes",
       default=True, select=get_open_edges)
def check_open_edges(obj, md, settings):
    _, idx = get_open_edges(md, settings)
    if idx.size:
        return [Issue(INFO, "open_edges", obj.name, f"{idx.size} open (boundary) edges", True)]
    return []


@check("loose", "Loose geometry", "Vertices/edges not part of any face", select=get_loose)
def check_loose(obj, md, settings):
    _, idx = get_loose(md, settings)
    if idx.size:
        return [Issue(WARNING, "loose", obj.name, f"{idx.size} loose vertices", True)]
    return []


@check("tri_budget", "Triangle budget", "Warn when an object exceeds 'Max tris'")
def check_tri_budget(obj, md, settings):
    limit = getattr(settings, "max_tris", 0)
    tris = md.tri_count
    if limit and tris > limit:
        return [Issue(WARNING, "tri_budget", obj.name, f"{tris:,} tris > budget {limit:,}")]
    return []


@check("transforms", "Transforms", "Unapplied / negative scale and rotation")
def check_transforms(obj, md, settings):
    out = []
    bake = getattr(settings, "bake_transform", "NONE")
    s = obj.scale
    scaled = any(abs(v - 1.0) > 1e-4 for v in s)
    if bake in {"SCALE", "ROT_SCALE"}:
        if scaled:
            out.append(Issue(INFO, "transforms", obj.name, "Scale baked (export only)"))
    elif s[0] * s[1] * s[2] < 0:
        out.append(Issue(WARNING, "transforms", obj.name,
                         "Negative scale - set Bake: Scale"))
    elif scaled:
        out.append(Issue(WARNING, "transforms", obj.name,
                         f"Unapplied scale ({s[0]:.3g}, {s[1]:.3g}, {s[2]:.3g})"))
    rotated = obj.rotation_mode != "QUATERNION" and any(abs(v) > 1e-4 for v in obj.rotation_euler)
    if rotated:
        msg = "Rotation baked (export only)" if bake == "ROT_SCALE" else "Unapplied rotation"
        out.append(Issue(INFO, "transforms", obj.name, msg))
    return out


_DEFAULT_NAME = re.compile(
    r"^(Cube|Plane|Circle|Cylinder|Cone|Sphere|Icosphere|Torus|Grid|Suzanne|Monkey|Mesh|Object)"
    r"(\.\d{3})?$")
_SUFFIX = re.compile(r"\.\d{3}$")
_BAD_CHARS = re.compile(r"[^A-Za-z0-9_\-]")


@check("naming", "Object names", "Default names, .001 suffixes, spaces or special characters")
def check_naming(obj, md, settings):
    n = obj.name
    out = []
    if _DEFAULT_NAME.match(n):
        out.append(Issue(INFO, "naming", n, "Default name"))
    elif _SUFFIX.search(n):
        out.append(Issue(INFO, "naming", n, ".00X in name"))
    if _BAD_CHARS.search(_SUFFIX.sub("", n)):
        out.append(Issue(WARNING, "naming", n, "Spaces / special chars in name"))
    return out


def _slot_missing_mask(md, settings, obj):
    """Per slot: True if faces there have no real material (empty or checker)."""
    from . import materials  # local import: materials imports this module
    mats = getattr(md, "slot_materials", None)
    if mats is None:
        mats = [s.material for s in obj.material_slots]
    plan = materials.plan_dict(settings) if hasattr(settings, "materials") else {}
    return mats, np.array([materials.missing_material(plan, m) for m in mats], bool)


def get_no_material_faces(md, settings, obj=None):
    if obj is None or not md.n_faces:
        return "FACE", np.empty(0, np.int64)
    mats, missing = _slot_missing_mask(md, settings, obj)
    if not mats:
        return "FACE", np.arange(md.n_faces)
    idx = np.clip(md.material_index, 0, len(mats) - 1)
    return "FACE", _idx(missing[idx])


@check("material_slots", "Faces without material",
       "No material: engine uses its default one. Faces on an empty slot: the FBX exporter would "
       "silently give them another material. Fix with the material button "
       "or an FBX-only material (Materials section)",
       select=get_no_material_faces)
def check_material_slots(obj, md, settings):
    _, idx = get_no_material_faces(md, settings, obj)
    if not idx.size:
        return []
    mats, missing = _slot_missing_mask(md, settings, obj)
    used = set(np.unique(np.clip(md.material_index[idx], 0, max(len(mats) - 1, 0)))) if mats else set()
    checker = any(mats[i] is not None for i in used)   # missing but not empty -> checker
    fb = getattr(settings, "fallback_material", None)
    whole = idx.size == md.n_faces
    if fb is not None:
        what = "No material" if whole else f"{idx.size} faces w/o material"
        return [Issue(INFO, "material_slots", obj.name, f"{what} -> '{fb.name}'", True)]
    if whole:
        if checker:  # a checker means "UVs in progress" - a real material is still missing
            return [Issue(ERROR, "material_slots", obj.name, "Only checker material", True)]
        return [Issue(WARNING, "material_slots", obj.name, "No material", True)]
    msg = f"{idx.size} faces on checker" if checker else f"{idx.size} faces on empty slot"
    return [Issue(ERROR, "material_slots", obj.name, msg, True)]


@check("modifiers", "Modifiers", "Modifiers get applied; a rigged mesh goes out in its rest pose, without the rig")
def check_modifiers(obj, md, settings):
    mods = [m for m in obj.modifiers if m.show_viewport]
    if not mods:
        return []
    issues = []
    if any(m.type == "ARMATURE" for m in mods):
        issues.append(Issue(WARNING, "modifiers", obj.name,
                            "Rigged: goes out in its rest pose, without bones or skin weights"))
        mods = [m for m in mods if m.type != "ARMATURE"]
        if not mods:
            return issues
    names = ", ".join(m.name for m in mods)
    return issues + [Issue(INFO, "modifiers", obj.name, f"Modifiers applied: {names}")]


def run_checks(obj, md, settings, toggles, skip=()):
    issues = []
    for cid, c in CHECKS.items():
        if cid in skip:
            continue
        if toggles is None or getattr(toggles, cid, c.default):
            issues.extend(c.run(obj, md, settings))
    return issues
