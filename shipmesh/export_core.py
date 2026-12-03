"""Scan + export logic (no UI here).

Export never touches the user's objects or meshes: every object of the export
set is evaluated (modifiers applied) into a temporary copy, the material plan
is applied to that copy, transforms are optionally baked, a Triangulate
modifier is added, the copy is exported under the original object name and
then everything temporary is deleted.
"""

import os

import bmesh
import bpy
from mathutils import Matrix

from . import checks, materials
from .checks import ERROR, INFO, SEVERITY_ORDER, Issue

TMP_SUFFIX = "__shipmesh_tmp"


# ---------------------------------------------------------------------------
# Export set / paths
# ---------------------------------------------------------------------------

def get_selection(context):
    """Mesh objects selected in the viewport."""
    return [o for o in context.selected_objects if o.type == "MESH"]


COLLISION_PREFIXES = ("UCX_", "UBX_", "USP_", "UCP_")


def visible_meshes(context):
    """All visible mesh objects of the view layer, without collision meshes."""
    return [o for o in context.view_layer.objects
            if o is not None and o.type == "MESH" and o.visible_get()
            and not o.name.upper().startswith(COLLISION_PREFIXES)]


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


def file_path(folder, name):
    name = name.strip()
    if name.lower().endswith(".fbx"):
        name = name[:-4]
    return os.path.join(folder, bpy.path.clean_name(name or "export") + ".fbx")


def export_jobs(context, settings, objects):
    """[(filepath, [objects])] or (None, error)."""
    folder, err = resolve_folder(settings)
    if folder is None:
        return None, err
    if not objects:
        return [], ""
    if settings.export_mode == "PER_OBJECT":
        return [(file_path(folder, o.name), [o]) for o in objects], ""
    name = settings.file_name.strip()
    if not name:
        active = context.view_layer.objects.active
        name = active.name if active in objects else objects[0].name
    return [(file_path(folder, name), list(objects))], ""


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
        if o.mode == "EDIT":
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

    total_tris = 0
    with materials.suspend_checker_modifiers(objects, context.view_layer):
        depsgraph = context.evaluated_depsgraph_get()
        usage, no_material = materials.gather_usage(objects, depsgraph)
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
                total_tris += md.tri_count
                issues.extend(checks.run_checks(obj, md, settings, settings.checks))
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


def export_fbx(context, settings, objects, filepath, origin=None):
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
            if settings.triangulate:
                _add_triangulate(cp, settings)
            copies.append(cp)

        if settings.bypass_checker_nodes:
            link_records = materials.disconnect_checker_links(exported_mats)

        deselect_all(context.view_layer)
        for cp in copies:
            cp.select_set(True)
        context.view_layer.objects.active = copies[0]

        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        result = bpy.ops.export_scene.fbx(filepath=filepath, **fbx_kwargs(settings))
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


def export_all(context, settings, objects):
    """Run all export jobs. Returns (ok, message, files)."""
    jobs, err = export_jobs(context, settings, objects)
    if jobs is None:
        return False, err, []
    files = []
    msgs = []
    for path, objs in jobs:
        origin = None
        if settings.to_origin:
            if settings.export_mode == "PER_OBJECT":
                ref = objs[0]
            else:
                active = context.view_layer.objects.active
                ref = active if active in objs else objs[0]
            origin = ref.matrix_world.to_translation()
        ok, msg = export_fbx(context, settings, objs, path, origin)
        if not ok:
            return False, msg, files
        files.append(path)
        msgs.append(msg)
    if len(files) == 1:
        return True, f"Exported {msgs[0]} -> {files[0]}", files
    return True, f"Exported {len(files)} files to {os.path.dirname(files[0])}", files
