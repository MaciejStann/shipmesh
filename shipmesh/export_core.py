"""Scan + export logic (no UI here).

Export never touches the user's objects or meshes: every object of the export
set is evaluated (modifiers applied) into a temporary copy, the material plan
is applied to that copy, transforms are optionally baked, a Triangulate
modifier is added, the copy is exported under the original object name and
then everything temporary is deleted.
"""

import os
import re

import bmesh
import bpy
from mathutils import Matrix

from . import checks, materials
from .checks import CHECKS, ERROR, INFO, SEVERITY_ORDER, WARNING, Issue

TMP_SUFFIX = "__shipmesh_tmp"


# ---------------------------------------------------------------------------
# Export set / paths
# ---------------------------------------------------------------------------

def get_selection(context):
    """Mesh objects selected in the viewport."""
    return [o for o in context.selected_objects if o.type == "MESH"]


COLLISION_PREFIXES = ("UCX_", "UBX_", "USP_", "UCP_")


def visible_meshes(context, include_high=False):
    """All visible mesh objects of the view layer, without collision meshes and,
    unless asked (Low/High mode), without *_high bake sources."""
    return [o for o in context.view_layer.objects
            if o is not None and o.type == "MESH" and o.visible_get()
            and not o.name.upper().startswith(COLLISION_PREFIXES)
            and (include_high or lh_split(o.name)[1] != "high")]


def export_set(settings, context=None):
    """Objects captured by the last 'Scan Selection' that still exist in the scene."""
    out = []
    scene_objs = context.scene.objects if context else None
    for ref in settings.targets:
        o = ref.obj
        if o is None or o.type != "MESH":
            continue
        if scene_objs is not None and o.name not in scene_objs:
            continue
        out.append(o)
    return out


def target_key(objects):
    return "|".join(sorted(o.name for o in objects))


def resolve_folder(settings):
    folder = settings.export_dir or "//"
    if folder.startswith("//") and not bpy.data.filepath:
        return None, "File not saved yet - Export will ask for a folder"
    return bpy.path.abspath(folder), ""


CLASH_PREFIX = "Same file name"


def fbx_basename(name):
    """'SM_Crate.FBX ' -> 'SM_Crate.fbx' (characters unsafe in file names become '_')."""
    name = name.strip()
    if name.lower().endswith(".fbx"):
        name = name[:-4]
    return bpy.path.clean_name(name or "export") + ".fbx"


def file_path(folder, name):
    return os.path.join(folder, fbx_basename(name))


def object_file_name(obj):
    """File name for 'FBX per object': the custom name stored on the object, or its name."""
    return (getattr(obj, "shipmesh_fbx_name", "") or "").strip() or obj.name


def name_conflicts(objects):
    """{file name: [objects]} for every file more than one object would write.
    Case-insensitive, because Windows treats Crate.fbx and crate.fbx as one file."""
    groups = {}
    for o in objects:
        groups.setdefault(fbx_basename(object_file_name(o)).lower(), []).append(o)
    return {name: objs for name, objs in groups.items() if len(objs) > 1}


_LH_RE = re.compile(r"^(.*?)[_.\- ](low|high)$", re.IGNORECASE)
HIGH_KEEP_CHECKS = {"geometry", "naming", "transforms", "modifiers"}  # a bake source needs nothing else
HIGH_SKIP_CHECKS = set(CHECKS) - HIGH_KEEP_CHECKS
HEAVY_CHECKS = {"uv_overlap", "non_manifold", "uv_zero_area", "loose", "uv_bounds"}
LARGE_FACES = 1_000_000  # above this, the heavy checks are skipped (millions of faces froze Blender)


def lh_split(name):
    """'Blade_low' -> ('Blade', 'low'); 'Blade' -> ('Blade', None)."""
    m = _LH_RE.match(name)
    return (m.group(1), m.group(2).lower()) if m else (name, None)


def lh_groups(objects):
    """(lows, highs, others) by name suffix."""
    lows, highs, others = [], [], []
    for o in objects:
        kind = lh_split(o.name)[1]
        (lows if kind == "low" else highs if kind == "high" else others).append(o)
    return lows, highs, others


def lh_unpaired(objects):
    """[(object, missing half)] for parts that have only a low or only a high."""
    parts = {}
    for o in objects:
        part, kind = lh_split(o.name)
        if kind:
            parts.setdefault(part.lower(), {})[kind] = o
    out = []
    for halves in parts.values():
        for have, missing in (("low", "high"), ("high", "low")):
            if have in halves and missing not in halves:
                out.append((halves[have], missing))
    return out


def export_jobs(context, settings, objects):
    """[(filepath, [objects])] or (None, error)."""
    if settings.export_mode == "PER_OBJECT":
        clash = name_conflicts(objects)
        if clash:
            objs = next(iter(clash.values()))
            fname = fbx_basename(object_file_name(objs[0]))
            return None, f"{CLASH_PREFIX} for {', '.join(o.name for o in objs)}: {fname}"
    folder, err = resolve_folder(settings)
    if folder is None:
        return None, err
    if not objects:
        return [], ""
    if settings.export_mode == "PER_OBJECT":
        return [(file_path(folder, object_file_name(o)), [o]) for o in objects], ""
    if settings.export_mode == "LOW_HIGH":
        lows, highs, _others = lh_groups(objects)
        if not lows:
            return None, "Low/High: name the low poly parts *_low (and the high poly *_high)"
        base = default_stem(context, settings, lows)
        jobs = [(file_path(folder, base + "_low"), lows)]
        if highs:
            jobs.append((file_path(folder, base + "_high"), highs))
        return jobs, ""
    return [(file_path(folder, default_stem(context, settings, objects)), list(objects))], ""


def default_stem(context, settings, objects):
    """'One FBX' file name without .fbx: the typed name, else the active object's name."""
    name = settings.file_name.strip()
    if not name:
        active = context.view_layer.objects.active
        name = active.name if active in objects else (objects[0].name if objects else "export")
        if settings.export_mode == "LOW_HIGH":
            name = lh_split(name)[0]
    return fbx_basename(name)[:-4]


def default_export_path(context, settings, objects):
    """What the export file browser opens with: folder + name ('One FBX') or just the folder.
    Without a usable folder (unsaved .blend, relative path) the browser keeps its own."""
    folder, _err = resolve_folder(settings)
    if settings.export_mode in ("PER_OBJECT", "LOW_HIGH"):
        return folder or ""
    name = default_stem(context, settings, objects) + ".fbx"
    return os.path.join(folder, name) if folder else name


# ---------------------------------------------------------------------------
# Scan
# ---------------------------------------------------------------------------

def scan(context, settings, objects=None):
    """Scan the viewport selection (objects=None) and make it the export set,
    or re-scan a given list (the current export set)."""
    if objects is None:
        objects = get_selection(context)
    same_set = bool(objects) and set(objects) == set(export_set(settings))
    settings.targets.clear()
    for o in objects:
        settings.targets.add().obj = o

    for o in objects:
        # syncing Edit Mode data of a multi-million high poly is what stalls Blender;
        # its quick checks (names, transforms) don't need it
        if o.mode == "EDIT" and lh_split(o.name)[1] != "high":
            o.update_from_editmode()

    issues = []
    if not objects:
        issues.append(Issue(ERROR, "selection", "", "No mesh objects in the export set"))
    if settings.fbx_axis_forward[-1] == settings.fbx_axis_up[-1]:
        issues.append(Issue(ERROR, "fbx_options", "", "Forward and Up axis cannot be the same axis"))
    for o in objects:
        ck = materials.checker_modifiers(o)
        if ck:
            issues.append(Issue(INFO, "modifiers", o.name,
                                "Checker modifier ignored: " + ", ".join(m.name for m in ck)))

    highs = {o for o in objects if lh_split(o.name)[1] == "high"}
    if highs and settings.export_mode != "LOW_HIGH":
        issues.append(Issue(WARNING, "low_high", "",
                            f"{len(highs)} high poly object(s) in the export set - use Low/High mode or hide them"))
    if settings.export_mode == "LOW_HIGH":
        lows, _high_list, others = lh_groups(objects)
        if not lows:
            issues.append(Issue(ERROR, "low_high", "", "Low/High: no object named *_low"))
        for o in others:
            issues.append(Issue(WARNING, "low_high", o.name, "Not exported: name must end with _low or _high"))
        for o, missing in lh_unpaired(objects):
            issues.append(Issue(WARNING, "low_high", o.name, f"No {missing} poly for this part"))

    total_tris = 0
    with materials.suspend_checker_modifiers(objects, context.view_layer):
        depsgraph = context.evaluated_depsgraph_get()
        mat_objects = ([o for o in objects if o not in highs]  # texture sets come from the low poly
                       if settings.export_mode == "LOW_HIGH" else objects)
        usage, no_material = materials.gather_usage(mat_objects, depsgraph)
        materials.sync_plan(settings, usage, target_key(objects), carry=same_set)
        materials.add_checker_faces(settings, usage, no_material)
        settings.nomat_faces = sum(no_material.values())
        settings.nomat_objects = "\n".join(f"{k}\t{no_material[k]}" for k in sorted(no_material))

        for obj in objects:
            slot_mats = materials.eval_slot_materials(obj, depsgraph)
            ev = obj.evaluated_get(depsgraph)
            me = ev.to_mesh()
            try:
                md = checks.MeshData(me)
                md.slot_materials = slot_mats
                skip = set()
                if obj in highs:
                    skip = HIGH_SKIP_CHECKS
                elif len(me.polygons) > LARGE_FACES:
                    skip = HEAVY_CHECKS
                    issues.append(Issue(INFO, "performance", obj.name,
                                        f"{len(me.polygons):,} faces - slow checks skipped (UV overlap, manifold...)"))
                found = checks.run_checks(obj, md, settings, settings.checks, skip)
                if obj not in highs or settings.export_mode != "LOW_HIGH":
                    total_tris += md.tri_count
                issues.extend(found)
            finally:
                ev.to_mesh_clear()

    issues.extend(materials.material_issues(settings))
    issues.sort(key=lambda i: (SEVERITY_ORDER[i.severity], i.obj_name.lower()))

    settings.issues.clear()
    for i in issues:
        it = settings.issues.add()
        it.severity = i.severity
        it.check_id = i.check_id
        it.obj_name = i.obj_name
        it.message = i.message
        it.can_select = i.can_select

    settings.scanned_key = target_key(objects)
    settings.scanned_tris = total_tris
    settings.scanned_objects = len(objects)
    return issues


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def deselect_all(view_layer):
    """view_layer.objects can briefly hold None after objects were removed."""
    view_layer.update()
    for o in view_layer.objects:
        if o is not None:
            o.select_set(False)


class _SelectionState:
    def __init__(self, context):
        self.view_layer = context.view_layer
        self.selected = list(context.selected_objects)
        self.active = context.view_layer.objects.active

    def restore(self):
        deselect_all(self.view_layer)
        for o in self.selected:
            try:
                o.select_set(True)
            except (ReferenceError, RuntimeError):
                pass
        try:
            self.view_layer.objects.active = self.active
        except (ReferenceError, RuntimeError):
            pass


def _add_triangulate(obj, settings):
    mod = obj.modifiers.new("SHIPMESH_Triangulate", "TRIANGULATE")
    mod.quad_method = settings.quad_method
    mod.ngon_method = settings.ngon_method
    mod.min_vertices = 4
    if hasattr(mod, "keep_custom_normals"):
        mod.keep_custom_normals = True
    return mod


def _flip_faces(me):
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    bm.to_mesh(me)
    bm.free()


def place_copy(cp, me, world, mode, offset=None):
    """Put the export copy at `world` (minus offset) and bake parts of the
    transform into its (temporary) mesh. The world-space result is identical."""
    m = world.copy()
    if offset is not None:
        m = Matrix.Translation(-offset) @ m
    if mode == "NONE":
        cp.matrix_world = m
        return
    loc = m.to_translation()
    m3 = m.to_3x3()
    if mode == "SCALE":
        rot = m3.to_quaternion().to_matrix()
        residual = rot.inverted() @ m3          # scale (+ shear / mirror)
        cp.matrix_world = Matrix.Translation(loc) @ rot.to_4x4()
    else:  # ROT_SCALE
        residual = m3
        cp.matrix_world = Matrix.Translation(loc)
    me.transform(residual.to_4x4())
    if residual.determinant() < 0:
        _flip_faces(me)                          # mirrored -> keep normals pointing out
    me.update()


def fbx_kwargs(settings):
    return dict(
        use_selection=True,
        object_types={"MESH"},
        use_mesh_modifiers=True,
        use_triangles=False,                     # done by our modifier (controllable method)
        add_leaf_bones=False,
        bake_anim=False,
        global_scale=settings.fbx_global_scale,
        apply_scale_options=settings.fbx_apply_scale_options,
        axis_forward=settings.fbx_axis_forward,
        axis_up=settings.fbx_axis_up,
        apply_unit_scale=settings.fbx_apply_unit_scale,
        use_space_transform=settings.fbx_use_space_transform,
        bake_space_transform=settings.fbx_bake_space_transform,
        mesh_smooth_type=settings.smoothing,
        use_mesh_edges=settings.fbx_use_mesh_edges,
        use_tspace=settings.fbx_use_tspace and settings.triangulate,
        colors_type=settings.fbx_colors_type,
        prioritize_active_color=settings.fbx_prioritize_active_color,
        use_custom_props=settings.fbx_use_custom_props,
        path_mode=settings.fbx_path_mode,
        embed_textures=settings.fbx_embed_textures and settings.fbx_path_mode == "COPY",
    )


def export_fbx(context, settings, objects, filepath, origin=None, fbx_overrides=None, triangulate=True):
    """Export `objects` to one file. origin: world point that becomes 0,0,0.
    Returns (ok: bool, message: str). Assumes Object Mode."""
    plan = materials.plan_dict(settings)
    depsgraph = context.evaluated_depsgraph_get()
    sel_state = _SelectionState(context)

    tmp_coll = bpy.data.collections.new("SHIPMESH_TMP_EXPORT")
    context.scene.collection.children.link(tmp_coll)

    temp_meshes, copies, renamed, link_records = [], [], [], []
    exported_mats = []
    try:
        built = []
        with materials.suspend_checker_modifiers(objects, context.view_layer):
            depsgraph = context.evaluated_depsgraph_get()
            for obj in objects:
                me = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph),
                                                     preserve_all_data_layers=True, depsgraph=depsgraph)
                temp_meshes.append(me)
                src = materials.eval_slot_materials(obj, depsgraph)
                for m in materials.apply_plan_to_mesh(me, src, plan, settings.fallback_material):
                    if m not in exported_mats:
                        exported_mats.append(m)
                built.append((obj, me))

        # free the original names so the copies can use them
        for obj, me in built:
            orig = obj.name
            world = obj.matrix_world.copy()
            obj.name = orig + TMP_SUFFIX
            renamed.append((obj, orig))
            cp = bpy.data.objects.new(orig, me)
            tmp_coll.objects.link(cp)
            place_copy(cp, me, world, settings.bake_transform, origin)
            if settings.fbx_use_custom_props:
                for k in obj.keys():
                    try:
                        cp[k] = obj[k]
                    except (TypeError, KeyError):
                        pass
            if settings.triangulate and triangulate:
                _add_triangulate(cp, settings)
            copies.append(cp)

        if settings.bypass_checker_nodes:
            link_records = materials.disconnect_checker_links(exported_mats)

        deselect_all(context.view_layer)
        for cp in copies:
            cp.select_set(True)
        context.view_layer.objects.active = copies[0]

        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        kwargs = fbx_kwargs(settings)
        kwargs.update(fbx_overrides or {})
        result = bpy.ops.export_scene.fbx(filepath=filepath, **kwargs)
        if "FINISHED" not in result:
            return False, "FBX exporter did not finish"
    except Exception as ex:  # noqa: BLE001 - report anything to the user
        return False, f"Export failed: {ex}"
    finally:
        materials.restore_links(link_records)
        for cp in copies:
            bpy.data.objects.remove(cp, do_unlink=True)
        for me in temp_meshes:
            if me.users == 0:
                bpy.data.meshes.remove(me)
        bpy.data.collections.remove(tmp_coll)
        for obj, orig in renamed:
            obj.name = orig
        sel_state.restore()

    names = ", ".join(m.name for m in exported_mats) or "none"
    return True, f"{os.path.basename(filepath)}: {len(objects)} object(s), materials: {names}"


def export_all(context, settings, objects, jobs=None, fbx_overrides=None):
    """Run all export jobs (or the given [(path, objects)]). Returns (ok, message, files)."""
    if jobs is None:
        jobs, err = export_jobs(context, settings, objects)
        if jobs is None:
            return False, err, []
    files = []
    msgs = []
    shared_origin = None
    if settings.to_origin and settings.export_mode == "LOW_HIGH":  # low and high must stay aligned
        active = context.view_layer.objects.active
        ref = active if active in objects else jobs[0][1][0]
        shared_origin = ref.matrix_world.to_translation()
    for path, objs in jobs:
        origin = shared_origin
        if settings.to_origin and shared_origin is None:
            if len(objs) == 1:
                ref = objs[0]
            else:
                active = context.view_layer.objects.active
                ref = active if active in objs else objs[0]
            origin = ref.matrix_world.to_translation()
        is_high = settings.export_mode == "LOW_HIGH" and all(lh_split(o.name)[1] == "high" for o in objs)
        ok, msg = export_fbx(context, settings, objs, path, origin, fbx_overrides, triangulate=not is_high)
        if not ok:
            return False, msg, files
        files.append(path)
        msgs.append(msg)
    if len(files) == 1:
        return True, f"Exported {msgs[0]} -> {files[0]}", files
    return True, f"Exported {len(files)} files to {os.path.dirname(files[0])}", files
