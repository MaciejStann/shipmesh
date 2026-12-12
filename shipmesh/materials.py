"""Material plan: which materials go into the FBX, which get remapped.

Rules
-----
* Every material used by the selected meshes gets a row in the panel.
* Checked   -> exported as-is.
* Unchecked -> faces are moved to "Remap to" material. Unchecked AND used by
  faces AND no remap target = error (export blocked), so nothing silently
  ends up with the wrong material.
* Slots not used by any face are always dropped from the export copy.
* Checker materials (by name, e.g. ZenUV_Generic_Material) start unchecked.
  Their faces count as "without material" unless you set a Remap, so they show
  up in the "objects without material" list where you assign the real one.
* Checker *nodes* inside a real material (incl. node groups like Zen UV's) are
  disconnected for the duration of the export ("Disconnect checker nodes").
* Checker *modifiers* (geometry nodes that override the material for display)
  are switched off while scanning and exporting.
"""

import json
import re

import bpy
import numpy as np

from .checks import ERROR, WARNING, INFO, Issue

CHECKER_RE = re.compile(
    r"(checker|uv[ _\-]?grid|uv[ _\-]?test|grid[ _\-]?test|td[ _\-]?check|zen[ _\-]?uv|color[ _\-]?grid)",
    re.I)
DUP_RE = re.compile(r"^(.*)\.(\d{3})$")


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------

def is_checker_image(img):
    if img is None:
        return False
    if img.source == "GENERATED" and img.generated_type in {"UV_GRID", "COLOR_GRID"}:
        return True
    return bool(CHECKER_RE.search(img.name) or CHECKER_RE.search(img.filepath or ""))


def is_checker_node(node):
    if node.bl_idname == "ShaderNodeTexChecker":
        return True
    if node.bl_idname == "ShaderNodeTexImage":
        return is_checker_image(node.image)
    if node.bl_idname == "ShaderNodeGroup" and node.node_tree is not None:
        if CHECKER_RE.search(node.node_tree.name):
            return True
    return bool(CHECKER_RE.search(node.name) or CHECKER_RE.search(node.label or ""))


# node groups of known checker add-ons that don't say "checker" in their name
KNOWN_CHECKER_GROUPS = ("Mio3MaterialOverride",)   # Mio3 UV -> Mio3CheckerMapModifier


def is_checker_modifier(mod):
    """Geometry-nodes modifiers that override materials to show a checker
    (Mio3 UV: Mio3CheckerMapModifier)."""
    if mod.type != "NODES":
        return False
    if CHECKER_RE.search(mod.name):
        return True
    ng = getattr(mod, "node_group", None)
    if ng is None:
        return False
    return bool(CHECKER_RE.search(ng.name)) or ng.name.split(".")[0] in KNOWN_CHECKER_GROUPS


def checker_modifiers(obj):
    return [m for m in obj.modifiers if m.show_viewport and is_checker_modifier(m)]


class suspend_checker_modifiers:
    """with suspend_checker_modifiers(objects, view_layer): ... - checker modifiers off, and
    Armature modifiers too: a rigged mesh goes out in its rest pose as a static mesh."""

    def __init__(self, objects, view_layer):
        self.mods = [m for o in objects for m in checker_modifiers(o)]
        self.mods += [m for o in objects for m in getattr(o, "modifiers", [])
                      if m.type == "ARMATURE" and m.show_viewport]
        self.view_layer = view_layer

    def __enter__(self):
        for m in self.mods:
            m.show_viewport = False
        if self.mods:
            self.view_layer.update()
        return self

    def __exit__(self, *exc):
        for m in self.mods:
            try:
                m.show_viewport = True
            except ReferenceError:
                pass
        if self.mods:
            self.view_layer.update()
        return False


def eval_slot_materials(obj, depsgraph):
    """Materials of the *evaluated* object - geometry nodes may add some."""
    ev = obj.evaluated_get(depsgraph)
    slots = ev.material_slots if len(ev.material_slots) >= len(obj.material_slots) else obj.material_slots
    # evaluated slots hand out evaluated copies of materials - map them back to the originals
    return [getattr(s.material, "original", s.material) if s.material is not None else None for s in slots]


def is_checker_material(mat):
    return mat is not None and bool(CHECKER_RE.search(mat.name))


def checker_links(mat):
    """Links that start at a checker node inside this material."""
    if mat is None or mat.node_tree is None:
        return []
    return [l for l in mat.node_tree.links if is_checker_node(l.from_node)]


def _round(v):
    if isinstance(v, float):
        return round(v, 3)
    try:
        return tuple(round(x, 3) if isinstance(x, float) else x for x in v)
    except TypeError:
        return v if isinstance(v, (int, str, bool)) or v is None else getattr(v, "name", str(v))


def _image_key(img):
    if img is None:
        return None
    if img.filepath:
        return bpy.path.abspath(img.filepath, library=img.library).replace("\\", "/").lower()
    return DUP_RE.sub(r"\1", img.name)


def material_signature(mat):
    """What the material looks like (nodes, values, textures) - names don't matter."""
    sig = [_round(mat.diffuse_color), _round(mat.metallic), _round(mat.roughness)]
    nt = mat.node_tree
    if nt is not None:
        nodes = []
        for n in nt.nodes:
            entry = [n.bl_idname]
            if n.bl_idname == "ShaderNodeTexImage":
                entry.append(_image_key(n.image))
            if n.bl_idname == "ShaderNodeGroup":
                entry.append(DUP_RE.sub(r"\1", n.node_tree.name) if n.node_tree else None)
            for inp in n.inputs:
                if not inp.is_linked and hasattr(inp, "default_value"):
                    entry.append((inp.identifier, _round(inp.default_value)))
            nodes.append(repr(entry))
        sig.append(sorted(nodes))
        sig.append(sorted((l.from_node.bl_idname, l.from_socket.identifier,
                           l.to_node.bl_idname, l.to_socket.identifier) for l in nt.links))
    return repr(sig)


def duplicate_base(name):
    """'Metal.001' -> 'Metal' only if 'Metal' exists AND looks exactly the same.
    Two different materials that just got auto-numbered names are not duplicates."""
    m = DUP_RE.match(name)
    if not m:
        return ""
    base = bpy.data.materials.get(m.group(1))
    mat = bpy.data.materials.get(name)
    if base is None or mat is None:
        return ""
    try:
        same = material_signature(base) == material_signature(mat)
    except Exception:  # noqa: BLE001 - never break a scan on an odd node
        same = False
    return m.group(1) if same else ""


# ---------------------------------------------------------------------------
# Usage + plan sync
# ---------------------------------------------------------------------------

def gather_usage(objects, depsgraph):
    """Counted on evaluated meshes. Returns (usage, no_material) where
    usage = {material_name: {"faces": int, "objects": set, "per_obj": {name: faces}}} and
    no_material = {object_name: faces on empty slots}."""
    usage = {}
    no_material = {}
    for obj in objects:
        mats = eval_slot_materials(obj, depsgraph)
        ev = obj.evaluated_get(depsgraph)
        me = ev.to_mesh()
        try:
            n = len(me.polygons)
            idx = np.empty(n, np.int64)
            if n:
                me.polygons.foreach_get("material_index", idx)
        finally:
            ev.to_mesh_clear()
        if not mats:
            if n:
                no_material[obj.name] = n
            continue
        counts = np.bincount(np.clip(idx, 0, len(mats) - 1), minlength=len(mats))
        for i, mat in enumerate(mats):
            c = int(counts[i])
            if mat is None:
                if c:
                    no_material[obj.name] = no_material.get(obj.name, 0) + c
                continue
            u = usage.setdefault(mat.name, {"faces": 0, "objects": set(), "per_obj": {}})
            u["faces"] += c
            if c:
                u["objects"].add(obj.name)
                u["per_obj"][obj.name] = u["per_obj"].get(obj.name, 0) + c
    return usage, no_material


def add_checker_faces(settings, usage, no_material):
    """Faces on checker materials without a Remap count as 'without material'."""
    plan = plan_dict(settings)
    for e in settings.materials:
        if e.material is not None and e.is_checker and resolve(plan, e.material) is None:
            for obj_name, c in usage.get(e.name, {}).get("per_obj", {}).items():
                no_material[obj_name] = no_material.get(obj_name, 0) + c
    return no_material


def missing_material(plan, mat):
    """True when faces on this slot material have no real material in the FBX."""
    return mat is None or (is_checker_material(mat) and resolve(plan, mat) is None)


MAX_REMEMBERED = 50


def _load_choices(settings):
    try:
        data = json.loads(settings.choices_json or "{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def remember_choices(settings):
    """Store manual choices for the currently listed selection (saved in the .blend)."""
    key = settings.scanned_key
    if not key:
        return
    data = _load_choices(settings)
    data.pop(key, None)
    current = {e.material.name: [e.include, e.remap.name if e.remap else ""]
               for e in settings.materials if e.material and e.touched}
    if current:
        data[key] = current
    while len(data) > MAX_REMEMBERED:
        data.pop(next(iter(data)))
    settings.choices_json = json.dumps(data)


def sync_plan(settings, usage, target_key, carry=False):
    """Rebuild settings.materials. Manual choices are remembered per export set
    (same set of objects -> same choices), never carried over to other assets.
    carry=True: same set as before, keep current choices even if things were renamed."""
    remember_choices(settings)
    current = {}
    if carry:
        current = {e.material.as_pointer(): (e.include, e.remap)
                   for e in settings.materials if e.material and e.touched}
    prev = {}
    for name, (include, remap_name) in _load_choices(settings).get(target_key, {}).items():
        prev[name] = (bool(include), bpy.data.materials.get(remap_name) if remap_name else None)

    settings.materials.clear()
    for name in sorted(usage, key=str.lower):
        mat = bpy.data.materials.get(name)
        if mat is None:
            continue
        u = usage[name]
        e = settings.materials.add()
        e.name = name
        e.material = mat
        e.face_count = u["faces"]
        e.users = "\n".join(sorted(u["objects"]))
        e.is_checker = is_checker_material(mat)
        e.has_checker_nodes = (not e.is_checker) and bool(checker_links(mat))
        e.duplicate_of = "" if e.is_checker else duplicate_base(name)
        if mat.as_pointer() in current:
            e.include, e.remap = current[mat.as_pointer()]
            e.touched = True
        elif name in prev:
            e.include, e.remap = prev[name]
            e.touched = True
        else:
            e.include = u["faces"] > 0 and not e.is_checker
            e.remap = None
            e.touched = False


def plan_dict(settings):
    return {e.material.name: e for e in settings.materials if e.material}


def resolve(plan, mat, _depth=0):
    """Final material for a source material, or None (dropped)."""
    if mat is None:
        return None
    e = plan.get(mat.name)
    if e is None or e.include:
        return mat
    if e.remap is not None and _depth < 16:
        return resolve(plan, e.remap, _depth + 1)
    return None


def final_materials(settings):
    plan = plan_dict(settings)
    out = []
    fb = settings.fallback_material
    if fb is not None and settings.nomat_faces > 0:
        out.append(fb)
    for e in settings.materials:
        if e.face_count <= 0 or e.material is None:
            continue
        fm = resolve(plan, e.material)
        if fm is not None and fm not in out:
            out.append(fm)
    return out


def material_issues(settings):
    plan = plan_dict(settings)
    issues = []
    for e in settings.materials:
        mat = e.material
        if mat is None or e.face_count <= 0:
            continue
        fm = resolve(plan, mat)
        if fm is None:
            if e.is_checker:   # its faces are listed as "without material"
                issues.append(Issue(INFO, "materials", "", f"Checker '{mat.name}' not exported"))
            else:
                issues.append(Issue(ERROR, "materials", "",
                                    f"'{mat.name}' unchecked, {e.face_count} faces - set Remap"))
            continue
        if is_checker_material(fm):
            issues.append(Issue(ERROR, "materials", "",
                                f"Checker material '{fm.name}' would be exported - uncheck and remap"))
        if e.include and e.duplicate_of:
            issues.append(Issue(WARNING, "materials", "",
                                f"{mat.name} = copy of {e.duplicate_of}"))
        if e.include and e.has_checker_nodes:
            if settings.bypass_checker_nodes:
                issues.append(Issue(INFO, "materials", "",
                                    f"{mat.name}: checker unplugged on export"))
            else:
                issues.append(Issue(WARNING, "materials", "",
                                    f"{mat.name}: checker texture plugged in"))

    fb = settings.fallback_material
    if fb is not None and settings.nomat_faces > 0 and is_checker_material(fb):
        issues.append(Issue(ERROR, "materials", "", f"Fallback '{fb.name}' is a checker material"))

    limit = settings.max_materials
    if limit and settings.export_mode == "PER_OBJECT":
        for obj_name, finals in per_object_materials(settings).items():
            if len(finals) > limit:
                issues.append(Issue(ERROR, "materials", obj_name,
                                    f"{len(finals)} materials > limit {limit}: "
                                    + ", ".join(m.name for m in finals)))
    elif limit:
        finals = final_materials(settings)
        if len(finals) > limit:
            issues.append(Issue(ERROR, "materials", "",
                                f"{len(finals)} materials > limit {limit}: "
                                + ", ".join(m.name for m in finals)))
    return issues


def nomat_list(settings):
    """[(object_name, faces_without_material)] from the last scan."""
    out = []
    for line in settings.nomat_objects.split("\n"):
        if not line:
            continue
        name, _, faces = line.rpartition("\t")
        if not name:              # old format: name only
            name, faces = faces, "0"
        out.append((name, int(faces) if faces.isdigit() else 0))
    return out


def per_object_materials(settings):
    """{object_name: [final materials]} - for 'FBX per object' mode."""
    plan = plan_dict(settings)
    out = {}
    fb = settings.fallback_material
    if fb is not None:
        for name, _faces in nomat_list(settings):
            out.setdefault(name, []).append(fb)
    for e in settings.materials:
        if e.material is None or e.face_count <= 0:
            continue
        fm = resolve(plan, e.material)
        for name in filter(None, e.users.split("\n")):
            lst = out.setdefault(name, [])
            if fm is not None and fm not in lst:
                lst.append(fm)
    return out


# ---------------------------------------------------------------------------
# Applying the plan to an export copy
# ---------------------------------------------------------------------------

def apply_plan_to_mesh(me, src_materials, plan, fallback=None):
    """Rewrite slots of a *temporary* mesh: remap, drop unused, merge duplicates,
    give faces without material the fallback."""
    n = len(me.polygons)
    if not src_materials:
        me.materials.clear()
        if fallback is not None and n:
            me.materials.append(fallback)
            me.polygons.foreach_set("material_index", np.zeros(n, np.int32))
            me.update()
            return [fallback]
        return []
    idx = np.empty(n, np.int64)
    if n:
        me.polygons.foreach_get("material_index", idx)
    idx = np.clip(idx, 0, len(src_materials) - 1)

    final_per_slot = []
    for m in src_materials:
        fm = resolve(plan, m) if m is not None else None
        final_per_slot.append(fm if fm is not None else fallback)
    uniq = []
    slot_map = np.zeros(len(src_materials), np.int64)
    for s in np.unique(idx):
        fm = final_per_slot[s]
        if fm not in uniq:
            uniq.append(fm)
        slot_map[s] = uniq.index(fm)

    me.materials.clear()
    for m in uniq:
        me.materials.append(m)
    if n:
        me.polygons.foreach_set("material_index", slot_map[idx].astype(np.int32))
    me.update()
    return [m for m in uniq if m is not None]


def disconnect_checker_links(materials):
    """Temporarily unplug checker nodes. Returns records for restore_links()."""
    records = []
    for mat in materials:
        for link in checker_links(mat):
            records.append((mat.node_tree, link.from_node.name, link.from_socket.identifier,
                            link.to_node.name, link.to_socket.identifier))
            mat.node_tree.links.remove(link)
    return records


def restore_links(records):
    for nt, fn, fs, tn, ts in records:
        a = nt.nodes.get(fn)
        b = nt.nodes.get(tn)
        if a is None or b is None:
            continue
        out = next((s for s in a.outputs if s.identifier == fs), None)
        inp = next((s for s in b.inputs if s.identifier == ts), None)
        if out is not None and inp is not None:
            nt.links.new(out, inp)
