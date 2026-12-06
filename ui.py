import bpy
from bpy.types import Panel

from . import export_core, link, link_blender, link_maya, materials, naming, zbrush_link
from .checks import CHECKS

VERSION = "0.12.2"  # keep in sync with __init__.bl_info and blender_manifest.toml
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
        if sel:
            row.operator("shipmesh.scan", text=f"Scan Selection ({len(sel)})", icon="VIEWZOOM")
        else:
            n = len(export_core.visible_meshes(context, include_high=s.export_mode == "LOW_HIGH"))
            row.operator("shipmesh.scan", text=f"Scan All Visible ({n})", icon="VIEWZOOM")

        if not s.scanned_key or not objs:
            return

        errors = sum(1 for i in s.issues if i.severity == "ERROR")
        warns = sum(1 for i in s.issues if i.severity == "WARNING")
        state = f"{errors} errors" if errors else (f"{warns} warnings" if warns else "OK")
        row = layout.row(align=True)
        row.alert = errors > 0
        row.label(text=f"{len(objs)} obj  ·  {s.scanned_tris:,} tris  ·  {state}",
                  icon="CANCEL" if errors else ("ERROR" if warns else "CHECKMARK"))
        row.operator("shipmesh.restore_selection", text="", icon="RESTRICT_SELECT_OFF")
        row.operator("shipmesh.rescan", text="", icon="FILE_REFRESH")
        if sel and set(sel) != set(objs):
            layout.label(text="Selection differs - Scan to use it", icon="INFO")


class SHIPMESH_PT_materials(_Base, Panel):
    bl_idname = "SHIPMESH_PT_materials"
    bl_label = "Materials"
    bl_parent_id = "SHIPMESH_PT_main"

    def draw_header_preset(self, context):
        s = context.scene.sfe
        if s.scanned_key and s.export_mode != "PER_OBJECT" and export_core.export_set(s, context):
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
            box = col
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
                r.prop(e, "remap", text="    Remap to")
            if e.is_checker and e.include:
                r = box.row()
                r.alert = True
                r.label(text="    Checker - will be exported!", icon="ERROR")
            elif e.has_checker_nodes and e.include:
                box.label(text="    Checker texture plugged in", icon="TEXTURE")
            if e.duplicate_of and e.include:
                box.label(text=f"    Copy of '{e.duplicate_of}'?", icon="DUPLICATE")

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
            if s.max_materials and len(finals) > s.max_materials:
                info.alert = True
                info.label(text=f"{len(finals)} materials, limit {s.max_materials}", icon="CANCEL")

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
        if any(e.duplicate_of for e in s.materials):
            layout.operator("shipmesh.fix_duplicates", icon="DUPLICATE")


class SHIPMESH_PT_names(_Base, Panel):
    bl_idname = "SHIPMESH_PT_names"
    bl_label = "Names"
    bl_parent_id = "SHIPMESH_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header_preset(self, context):
        s = context.scene.sfe
        objs = export_core.export_set(s, context)
        bad = sum(1 for o in objs if naming.name_problem(o.name))
        if bad:
            self.layout.label(text=f"{bad} to fix", icon="ERROR")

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
            if not naming.name_problem(o.name):
                continue
            row = col.row(align=True)
            op = row.operator("shipmesh.select_object", text="", icon="ERROR")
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

    def draw_header_preset(self, context):
        self.layout.prop(context.scene.sfe, "show_info", text="", icon="INFO", emboss=False)

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        if not s.scanned_key or not export_core.export_set(s, context):
            layout.label(text="Not scanned yet", icon="INFO")
            return
        if not len(s.issues):
            layout.label(text="All clear", icon="CHECKMARK")
            return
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
        layout.prop(s, "max_materials")
        layout.prop(s, "uv_overlap_resolution")


def _draw_file_names(layout, objs):
    box = layout.box()
    if not objs:
        box.label(text="Scan to name the files", icon="INFO")
        return
    box.label(text="File names (empty = object name)", icon="FILE")
    clash = {o for group in export_core.name_conflicts(objs).values() for o in group}
    col = box.column(align=True)
    for o in objs:
        row = col.split(factor=0.42, align=True)
        row.alert = o in clash
        row.label(text=o.name, icon="OBJECT_DATA")
        _prop(row, o, "shipmesh_fbx_name", placeholder=o.name, text="")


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
        if s.export_mode == "SINGLE":
            _prop(col, s, "file_name", placeholder="active object name")
        elif s.export_mode == "LOW_HIGH":
            _prop(col, s, "file_name", text="Name", placeholder="active object, without _low")
        else:
            _draw_file_names(layout, objs)
        row = layout.row(align=True)
        row.prop(s, "target", text="")
        row.prop(s, "fbx_global_scale")

        jobs, err = export_core.export_jobs(context, s, objs)
        if jobs is None:
            clash = err.startswith(export_core.CLASH_PREFIX)
            row = layout.row()
            row.alert = clash
            row.label(text=err, icon="ERROR" if clash else "INFO")
        elif len(jobs) == 1:
            layout.label(text=bpy.path.basename(jobs[0][0]), icon="FILE")
        elif jobs:
            layout.label(text=f"{len(jobs)} files: {bpy.path.basename(jobs[0][0])} ...", icon="FILE")

        row = layout.row(align=True)
        row.scale_y = 1.6
        row.operator("shipmesh.export_file" if s.export_mode == "SINGLE" else "shipmesh.export",
                     text="Export FBX", icon="EXPORT")
        row.operator("shipmesh.open_folder", text="", icon="FILE_FOLDER")


class SHIPMESH_PT_export_options(_Base, Panel):
    bl_idname = "SHIPMESH_PT_export_options"
    bl_label = "Options"
    bl_parent_id = "SHIPMESH_PT_export"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        layout.prop(s, "bake_transform")
        layout.prop(s, "to_origin")
        layout.prop(s, "triangulate")
        sub = layout.column()
        sub.active = s.triangulate
        sub.prop(s, "quad_method")
        sub.prop(s, "ngon_method")
        layout.prop(s, "bypass_checker_nodes")
        layout.prop(s, "block_on_errors")


class SHIPMESH_PT_link(_Base, Panel):
    """Container: one collapsible sub-panel per app."""
    bl_idname = "SHIPMESH_PT_link"
    bl_label = "Link"
    bl_parent_id = "SHIPMESH_PT_main"

    def draw(self, context):
        row = self.layout.row(align=True)
        row.operator("shipmesh.copy_link_log", text="Copy log", icon="COPYDOWN")


class SHIPMESH_PT_link_painter(_Base, Panel):
    bl_idname = "SHIPMESH_PT_link_painter"
    bl_label = "Substance Painter"
    bl_parent_id = "SHIPMESH_PT_link"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        alive = link.alive("painter")
        self.layout.label(text="", icon="CHECKMARK" if alive else "RADIOBUT_OFF")

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        alive = link.alive("painter")
        row = layout.row(align=True)
        row.scale_y = 1.4
        row.operator("shipmesh.send_to_painter", icon="BRUSH_DATA")
        row = layout.row()
        row.label(text="Painter connected" if alive else "Painter not running",
                  icon="CHECKMARK" if alive else "RADIOBUT_OFF")
        row.prop(s, "link_auto_receive")
        layout.prop(s, "link_triangulate")
        st = link_blender.state
        if st["waiting"] and not s.link_auto_receive:
            row = layout.row()
            row.label(text=f"{st['waiting']} waiting from Painter", icon="IMPORT")
            row.operator("shipmesh.link_receive")
        if st["last"] and not st["last"].startswith("ZBrush:"):
            layout.label(text=st["last"], icon="INFO")
        if not link_blender.plugin_installed_cached():
            box = layout.box()
            box.label(text="Painter plugin not installed", icon="ERROR")
            box.operator("shipmesh.install_painter_link", icon="PLUGIN")
        layout.operator("shipmesh.install_painter_link", text="Reinstall Painter Link", icon="PLUGIN")


def _flags(layout, s, prop, label):
    col = layout.column(align=True)
    col.label(text=label)
    col.row(align=True).prop(s, prop, expand=True)


class SHIPMESH_PT_link_maya(_Base, Panel):
    bl_idname = "SHIPMESH_PT_link_maya"
    bl_label = "Maya"
    bl_parent_id = "SHIPMESH_PT_link"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        self.layout.label(text="", icon="CHECKMARK" if link.alive("maya") else "RADIOBUT_OFF")

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        row = layout.row(align=True)
        row.scale_y = 1.4
        row.operator("shipmesh.send_to_maya", icon="EXPORT")
        _flags(layout, s, "maya_send", "Send with mesh + UVs:")
        layout.prop(s, "maya_units")
        _flags(layout, s, "maya_take", "Take from Maya:")
        row = layout.row()
        alive = link.alive("maya")
        row.label(text="Maya connected" if alive else "Maya not running", icon="CHECKMARK" if alive else "RADIOBUT_OFF")
        row.prop(s, "maya_auto_receive")
        if not link_maya.installed():
            box = layout.box()
            box.label(text="Maya plugin not installed", icon="ERROR")
            box.operator("shipmesh.install_maya_link", icon="PLUGIN")
        else:
            layout.operator("shipmesh.install_maya_link", text="Reinstall Maya Link", icon="PLUGIN")
        layout.label(text="In Maya: ShipMesh menu > Link window", icon="INFO")


class SHIPMESH_PT_zbrush(_Base, Panel):
    bl_idname = "SHIPMESH_PT_zbrush"
    bl_label = "ZBrush"
    bl_parent_id = "SHIPMESH_PT_link"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        self.layout.label(text="", icon="CHECKMARK" if zbrush_link.goz_installed() else "ERROR")

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        row = layout.row(align=True)
        row.scale_y = 1.4
        row.operator("shipmesh.send_to_zbrush", icon="SCULPTMODE_HLT")
        _flags(layout, s, "zb_send", "Send with the mesh:")
        _flags(layout, s, "zb_take", "Take from ZBrush:")
        row = layout.row()
        if zbrush_link.goz_installed():
            row.label(text="Back: GoZ button in ZBrush", icon="CHECKMARK")
        else:
            row.label(text="GoZ not found - start ZBrush once", icon="ERROR")
        row.prop(s, "zb_auto_receive")
        if not s.zb_auto_receive:
            layout.operator("shipmesh.zbrush_receive", icon="IMPORT")
        if zbrush_link.gob_enabled():
            layout.label(text="GoB is on too: turn it off, or objects arrive twice", icon="ERROR")
        if zbrush_link.state["last"]:
            layout.label(text=zbrush_link.state["last"], icon="INFO")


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


classes = (SHIPMESH_PT_main, SHIPMESH_PT_materials, SHIPMESH_PT_checks, SHIPMESH_PT_check_settings, SHIPMESH_PT_names,
           SHIPMESH_PT_export, SHIPMESH_PT_export_options, SHIPMESH_PT_fbx_options, SHIPMESH_PT_link,
           SHIPMESH_PT_link_painter, SHIPMESH_PT_link_maya, SHIPMESH_PT_zbrush)
