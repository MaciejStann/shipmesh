"""Batch naming for the export set.

Modes
-----
KEEP: keep each name, optionally clean it (drop .001, spaces, special and
      Polish characters) and add the prefix. Names that end up identical get
      _01, _02...
BASE: every object becomes <prefix><base>_<number> (no number for 1 object).

Objects named UCX_/UBX_/USP_/UCP_ (Unreal collision) are never touched.
"""

import re

import bpy

PROTECTED = ("UCX_", "UBX_", "USP_", "UCP_")
MAX_LEN = 63
_SUFFIX = re.compile(r"\.\d{3}$")
_BAD = re.compile(r"[^A-Za-z0-9_\-]")
_MULTI = re.compile(r"_{2,}")
_PL = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ")
_DEFAULT = re.compile(
    r"^(Cube|Plane|Circle|Cylinder|Cone|Sphere|Icosphere|Torus|Grid|Suzanne|Monkey|Mesh|Object)"
    r"(\.\d{3})?$")


def sanitize(name):
    name = _SUFFIX.sub("", name).translate(_PL)
    name = _BAD.sub("_", name)
    return _MULTI.sub("_", name).strip("_")


def natural_key(name):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def name_problem(name):
    """Short description of what's wrong with a name, or ''."""
    if _DEFAULT.match(name):
        return "default name"
    if _SUFFIX.search(name):
        return ".00X suffix"
    if _BAD.search(_SUFFIX.sub("", name)):
        return "spaces / special chars"
    return ""


def is_protected(obj):
    return obj.name.upper().startswith(PROTECTED)


def plan_names(objects, s):
    """Returns list of (obj, new_name, problem) in display order.
    problem is '' or a reason why this name cannot be applied."""
    objs = sorted(objects, key=lambda o: natural_key(o.name))
    movable = [o for o in objs if not is_protected(o)]
    prefix = sanitize(s.name_prefix) + ("_" if s.name_prefix.endswith("_") else "") if s.name_prefix else ""

    cores = []
    if s.name_mode == "BASE":
        base = sanitize(s.name_base) or "Asset"
        for i, o in enumerate(movable):
            cores.append(base if len(movable) == 1 else f"{base}_{i + s.name_start:0{s.name_digits}d}")
    else:
        for o in movable:
            cores.append(sanitize(o.name) or "Asset" if s.name_clean else o.name)

    finals = []
    for core in cores:
        finals.append(core if (not prefix or core.startswith(prefix)) else prefix + core)

    # identical results -> number them
    groups = {}
    for i, n in enumerate(finals):
        groups.setdefault(n, []).append(i)
    for n, idxs in groups.items():
        if len(idxs) > 1:
            for k, i in enumerate(idxs):
                finals[i] = f"{n}_{k + s.name_start:0{s.name_digits}d}"

    movable_set = set(movable)
    result = []
    new_by_obj = dict(zip(movable, finals))
    for o in objs:
        if o not in movable_set:
            result.append((o, o.name, ""))
            continue
        new = new_by_obj[o]
        problem = ""
        if len(new.encode("utf-8")) > MAX_LEN:
            problem = "longer than 63 characters"
        else:
            other = bpy.data.objects.get(new)
            if other is not None and other not in movable_set:
                problem = f"name taken by '{other.name}' (not in export set)"
        result.append((o, new, problem))
    return result


def apply_names(plan, rename_mesh_data=True):
    """Rename in two passes so names can be swapped inside the set."""
    changes = [(o, new) for o, new, problem in plan if not problem and new != o.name]
    for i, (o, _) in enumerate(changes):
        o.name = f"__shipmesh_rename_{i}"
    for o, new in changes:
        o.name = new
    if rename_mesh_data:
        meshes = [(o.data, o.name) for o, _, problem in plan
                  if not problem and o.type == "MESH" and o.data.users == 1 and o.data.name != o.name]
        for i, (me, _) in enumerate(meshes):
            me.name = f"__shipmesh_rename_mesh_{i}"
        for me, new in meshes:
            me.name = new
    return len(changes)
