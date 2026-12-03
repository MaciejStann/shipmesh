import bpy
from bpy.types import Panel

from . import export_core, materials, naming
from .checks import CHECKS

VERSION = "0.6.2"  # keep in sync with __init__.bl_info and blender_manifest.toml
SEV_ICON = {"ERROR": "CANCEL", "WARNING": "ERROR", "INFO": "INFO"}
MAX_ISSUE_ROWS = 40
_HAS_PLACEHOLDER = "placeholder" in bpy.types.UILayout.bl_rna.functions["prop"].parameters


def _prop(layout, data, name, placeholder=None, **kw):
    if placeholder and _HAS_PLACEHOLDER:
        kw["placeholder"] = placeholder
    layout.prop(data, name, **kw)


class _Base:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "ShipMesh"


class SHIPMESH_PT_main(_Base, Panel):
    bl_idname = "SHIPMESH_PT_main"
    bl_label = "ShipMesh"

    def draw_header_preset(self, context):
        self.layout.label(text="v" + VERSION)

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        objs = export_core.export_set(s, context)
        sel = export_core.get_selection(context)

        row = layout.row()
        row.scale_y = 1.3
        row.operator("shipmesh.scan", icon="VIEWZOOM")

        if not s.scanned_key or not objs:
            if sel:
                layout.label(text=f"Selected meshes: {len(sel)}", icon="MESH_DATA")
            else:
                n = len(export_core.visible_meshes(context))
                layout.label(text=f"Nothing selected: Scan takes all {n} visible meshes", icon="INFO")
            return

        row = layout.row(align=True)
        row.label(text=f"Export set: {len(objs)} object(s)", icon="MESH_DATA")
        row.operator("shipmesh.restore_selection", text="", icon="RESTRICT_SELECT_OFF")
        row.operator("shipmesh.rescan", text="", icon="FILE_REFRESH")
        if sel and set(sel) != set(objs):
            layout.label(text="Viewport selection differs from export set", icon="INFO")
        elif not sel:
            layout.label(text="Nothing selected: Scan re-checks this set", icon="INFO")

        col = layout.column(align=True)
        errors = sum(1 for i in s.issues if i.severity == "ERROR")
        warns = sum(1 for i in s.issues if i.severity == "WARNING")
        col.label(text=f"Tris after export: {s.scanned_tris:,}", icon="MOD_TRIANGULATE")
        sub = col.row()
        sub.alert = errors > 0
        sub.label(text=f"{errors} errors, {warns} warnings",
                  icon="CANCEL" if errors else ("ERROR" if warns else "CHECKMARK"))


class SHIPMESH_PT_materials(_Base, Panel):
    bl_idname = "SHIPMESH_PT_materials"
    bl_label = "Materials"
    bl_parent_id = "SHIPMESH_PT_main"

    def draw_header_preset(self, context):
        s = context.scene.sfe
        if s.scanned_key and s.export_mode == "SINGLE" and export_core.export_set(s, context):
            self.layout.label(text=f"{len(materials.final_materials(s))} in FBX")

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        if not s.scanned_key or not export_core.export_set(s, context):
            layout.label(text="Scan to list materials", icon="INFO")
            return
        if not s.materials:
            layout.label(text="No materials on the export set", icon="ERROR")

        col = layout.column(align=True)
        for idx, e in enumerate(s.materials):
            if e.material is None:
                continue
            box = col.box()
            row = box.row(align=True)
            row.prop(e, "include", text="")
            op = row.operator("shipmesh.replace_material", text="", icon_value=layout.icon(e.material))
            op.index = idx
            name = row.row(align=True)
            name.active = e.include and e.face_count > 0
            name.alert = e.is_checker and e.include
            name.prop(e.material, "name", text="", emboss=False)
            row.label(text=f"{e.face_count} f" if e.face_count else "unused")
            op = row.operator("shipmesh.select_material", text="", icon="RESTRICT_SELECT_OFF")
            op.index = idx

            if e.face_count and not e.include:
                r = box.row(align=True)
                r.alert = e.remap is None
                r.prop(e, "remap", text="Remap to")
            if e.is_checker:
                box.label(text="Checker - not exported" if not e.include else "Checker - will be exported!",
                          icon="INFO" if not e.include else "ERROR")
            elif e.has_checker_nodes:
                box.label(text="Has checker texture plugged in", icon="TEXTURE")
            if e.duplicate_of and e.include:
                box.label(text=f"Copy of '{e.duplicate_of}'?", icon="DUPLICATE")

        info = layout.column(align=True)
        if s.export_mode == "PER_OBJECT":
            per = materials.per_object_materials(s)
            worst = max((len(v) for v in per.values()), default=0)
            over = s.max_materials and worst > s.max_materials
            info.alert = bool(over)
            info.label(text=f"Per file: up to {worst} material(s)",
                       icon="CANCEL" if over else "CHECKMARK")
        else:
            finals = materials.final_materials(s)
            over = s.max_materials and len(finals) > s.max_materials
            info.alert = bool(over)
            info.label(text=f"In FBX: {len(finals)} material(s)",
                       icon="CANCEL" if over else "CHECKMARK")
            for m in finals:
                info.label(text=f"   {m.name}")

        nomat = materials.nomat_list(s)
        if nomat:
            box = layout.box()
            head = box.row()
            head.alert = s.fallback_material is None
            n = len(nomat)
            head.label(text=f"{n} object{'s' if n != 1 else ''} without material", icon="ERROR")
            col = box.column(align=True)
            for obj_name, faces in nomat:
                obj = bpy.data.objects.get(obj_name)
                if obj is None:
                    continue
                row = col.row(align=True)
                op = row.operator("shipmesh.select_object", text="", icon="RESTRICT_SELECT_OFF")
                op.name = obj_name
                op.nomat_faces = True
                whole = not obj.material_slots or all(sl.material is None for sl in obj.material_slots)
                row.label(text=obj_name if whole else f"{obj_name}  ({faces} f)")
                op = row.operator("shipmesh.assign_material", text="", icon="MATERIAL")
                op.obj_name = obj_name
            if n > 1:
                op = box.operator("shipmesh.assign_material", text="Same material for all...", icon="MATERIAL")
                op.obj_name = ""
            box.separator()
            box.label(text="Or only in the FBX (scene unchanged):")
            r = box.row(align=True)
            r.prop(s, "fallback_material", text="")
            r.operator("shipmesh.new_fallback", text="", icon="ADD")
        layout.prop(s, "max_materials")
        if any(e.duplicate_of for e in s.materials):
            layout.operator("shipmesh.fix_duplicates", icon="DUPLICATE")


class SHIPMESH_PT_names(_Base, Panel):
    bl_idname = "SHIPMESH_PT_names"
    bl_label = "Names"
    bl_parent_id = "SHIPMESH_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        objs = export_core.export_set(s, context)
        if not objs:
            layout.label(text="Scan to list objects", icon="INFO")
            return

        plan = naming.plan_names(objs, s)
        col = layout.column(align=True)
        for o, new, problem in plan:
            row = col.row(align=True)
            bad = naming.name_problem(o.name)
            op = row.operator("shipmesh.select_object", text="",
                              icon="ERROR" if bad else "OBJECT_DATA")
            op.name = o.name
            row.prop(o, "name", text="")

        box = layout.box()
        box.prop(s, "name_mode", expand=True)
        box.prop(s, "name_prefix")
        if s.name_mode == "BASE":
            _prop(box, s, "name_base", placeholder="e.g. Katana")
        else:
            box.prop(s, "name_clean")
        r = box.row(align=True)
        r.prop(s, "name_digits")
        r.prop(s, "name_start")
        box.prop(s, "name_mesh_data")

        changes = [(o, new, p) for o, new, p in plan if new != o.name]
        if not changes:
            box.label(text="Names already match", icon="CHECKMARK")
            return
        prev = box.column(align=True)
        for o, new, problem in changes[:12]:
            r = prev.row()
            r.alert = bool(problem)
            r.label(text=f"{o.name}  →  {new}", icon="ERROR" if problem else "FORWARD")
            if problem:
                prev.label(text=f"      {problem}")
        if len(changes) > 12:
            prev.label(text=f"...and {len(changes) - 12} more")
        box.operator("shipmesh.apply_names", icon="SORTALPHA")


class SHIPMESH_PT_checks(_Base, Panel):
    bl_idname = "SHIPMESH_PT_checks"
    bl_label = "Checks"
    bl_parent_id = "SHIPMESH_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        if not s.scanned_key or not export_core.export_set(s, context):
            layout.label(text="Not scanned yet", icon="INFO")
            return
        if not len(s.issues):
            layout.label(text="All clear", icon="CHECKMARK")
            return

        layout.prop(s, "show_info")
        groups = {}
        for idx, it in enumerate(s.issues):
            if it.severity == "INFO" and not s.show_info:
                continue
            groups.setdefault(it.obj_name, []).append((idx, it))

        shown = 0
        for obj_name in sorted(groups, key=lambda n: (n != "", n.lower())):
            box = layout.box()
            box.label(text=obj_name or "Materials / settings",
                      icon="OBJECT_DATA" if obj_name else "MATERIAL")
            col = box.column(align=True)
            for idx, it in groups[obj_name]:
                if shown >= MAX_ISSUE_ROWS:
                    break
                row = col.row(align=True)
                row.alert = it.severity == "ERROR"
                op = row.operator("shipmesh.issue_info", text=it.message, emboss=False,
                                  icon=SEV_ICON.get(it.severity, "DOT"))
                op.index = idx
                if it.check_id == "material_slots" and it.obj_name:
                    op = row.operator("shipmesh.assign_material", text="", icon="MATERIAL")
                    op.obj_name = it.obj_name
                if it.can_select:
                    op = row.operator("shipmesh.select_issue", text="", icon="RESTRICT_SELECT_OFF")
                    op.index = idx
                shown += 1
        hidden = sum(len(v) for v in groups.values()) - shown
        if hidden > 0:
            layout.label(text=f"...and {hidden} more")


class SHIPMESH_PT_check_settings(_Base, Panel):
    bl_idname = "SHIPMESH_PT_check_settings"
    bl_label = "Check Settings"
    bl_parent_id = "SHIPMESH_PT_checks"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        col = layout.column(align=True)
        for cid in CHECKS:
            col.prop(s.checks, cid)
        layout.prop(s, "max_tris")
        layout.prop(s, "uv_overlap_resolution")


class SHIPMESH_PT_export(_Base, Panel):
    bl_idname = "SHIPMESH_PT_export"
    bl_label = "Export"
    bl_parent_id = "SHIPMESH_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        objs = export_core.export_set(s, context)

        layout.prop(s, "export_mode", expand=True)
        col = layout.column()
        col.prop(s, "export_dir")
        sub = col.row()
        sub.enabled = s.export_mode == "SINGLE"
        _prop(sub, s, "file_name", placeholder="active object name")
        col.prop(s, "target")

        box = layout.box()
        box.prop(s, "bake_transform")
        box.prop(s, "to_origin")

        box = layout.box()
        box.prop(s, "triangulate")
        sub = box.column()
        sub.active = s.triangulate
        sub.prop(s, "quad_method")
        sub.prop(s, "ngon_method")

        layout.prop(s, "bypass_checker_nodes")
        layout.prop(s, "block_on_errors")

        jobs, err = export_core.export_jobs(context, s, objs)
        if jobs is None:
            layout.label(text=err, icon="INFO")
        elif len(jobs) == 1:
            layout.label(text=bpy.path.basename(jobs[0][0]), icon="FILE")
        elif jobs:
            layout.label(text=f"{len(jobs)} files: {bpy.path.basename(jobs[0][0])} ...", icon="FILE")

        row = layout.row(align=True)
        row.scale_y = 1.6
        row.operator("shipmesh.export", icon="EXPORT")
        row.operator("shipmesh.open_folder", text="", icon="FILE_FOLDER")


class SHIPMESH_PT_fbx_options(_Base, Panel):
    bl_idname = "SHIPMESH_PT_fbx_options"
    bl_label = "FBX Options"
    bl_parent_id = "SHIPMESH_PT_export"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        s = context.scene.sfe

        col = layout.column(heading="Transform")
        col.prop(s, "fbx_global_scale")
        col.prop(s, "fbx_apply_scale_options")
        col.prop(s, "fbx_axis_forward")
        col.prop(s, "fbx_axis_up")
        col.prop(s, "fbx_apply_unit_scale")
        col.prop(s, "fbx_use_space_transform")
        col.prop(s, "fbx_bake_space_transform")
        if s.fbx_axis_forward[-1] == s.fbx_axis_up[-1]:
            col.label(text="Forward and Up use the same axis", icon="ERROR")

        col = layout.column(heading="Geometry")
        col.prop(s, "smoothing")
        col.prop(s, "fbx_use_mesh_edges")
        sub = col.column()
        sub.active = s.triangulate
        sub.prop(s, "fbx_use_tspace")
        col.prop(s, "fbx_colors_type")
        col.prop(s, "fbx_prioritize_active_color")

        col = layout.column(heading="Include")
        col.prop(s, "fbx_use_custom_props")

        col = layout.column(heading="Textures")
        col.prop(s, "fbx_path_mode")
        sub = col.column()
        sub.active = s.fbx_path_mode == "COPY"
        sub.prop(s, "fbx_embed_textures")


classes = (SHIPMESH_PT_main, SHIPMESH_PT_materials, SHIPMESH_PT_names, SHIPMESH_PT_checks, SHIPMESH_PT_check_settings,
           SHIPMESH_PT_export, SHIPMESH_PT_fbx_options)
