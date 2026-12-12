import os

import bpy
from bpy.types import Panel

from . import export_core, link, link_blender, link_maya, link_marmoset, link_c4d, link_unreal, link_unity, materials, naming, props, zbrush_link
from .checks import CHECKS

VERSION = "0.23.0"  # keep in sync with __init__.bl_info and blender_manifest.toml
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


def _tab(context, name):
    return context.scene.sfe.ui_tab == name


def _scanned(context):
    s = context.scene.sfe
    return bool(s.scanned_key) and bool(export_core.export_set(s, context))


def _counts(s):
    errors = sum(1 for i in s.issues if i.severity == "ERROR")
    warns = sum(1 for i in s.issues if i.severity == "WARNING")
    return errors, warns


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

        # Status: what will be exported, and how healthy it is - visible from every tab
        box = layout.box()
        row = box.row()
        row.scale_y = 1.3
        if sel:
            row.operator("shipmesh.scan", text=f"Scan Selection ({len(sel)})", icon="VIEWZOOM")
        else:
            n = len(export_core.visible_meshes(context, include_high=s.export_mode == "LOW_HIGH"))
            row.operator("shipmesh.scan", text=f"Scan All Visible ({n})", icon="VIEWZOOM")
        if s.scanned_key and objs:
            errors, warns = _counts(s)
            row = box.row(align=True)
            row.label(text=f"{len(objs)} object{'s' if len(objs) != 1 else ''}", icon="OBJECT_DATA")
            row.label(text=f"{s.scanned_tris:,} tris", icon="MESH_DATA")
            chips = box.row(align=True)
            err = chips.row(align=True)
            err.alert = errors > 0
            err.operator("shipmesh.show_issues", text=f"{errors} error{'s' if errors != 1 else ''}",
                         icon="CANCEL" if errors else "CHECKMARK", emboss=errors > 0).severity = "ERROR"
            chips.operator("shipmesh.show_issues", text=f"{warns} warning{'s' if warns != 1 else ''}",
                           icon="ERROR" if warns else "CHECKMARK", emboss=warns > 0).severity = "WARNING"
            chips.operator("shipmesh.restore_selection", text="", icon="RESTRICT_SELECT_OFF")
            chips.operator("shipmesh.rescan", text="", icon="FILE_REFRESH")
            if sel and set(sel) != set(objs):
                box.label(text="Selection changed - Scan again to use it", icon="INFO")
        else:
            box.label(text="Scan to see materials, issues and names", icon="INFO")

        layout.row().prop(s, "ui_tab", expand=True)


class SHIPMESH_PT_materials(_Base, Panel):
    bl_idname = "SHIPMESH_PT_materials"
    bl_label = "Materials"
    bl_parent_id = "SHIPMESH_PT_main"

    @classmethod
    def poll(cls, context):
        return _tab(context, "CHECK") and _scanned(context)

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

    @classmethod
    def poll(cls, context):
        return _tab(context, "CHECK") and _scanned(context)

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
    bl_label = "Issues"
    bl_parent_id = "SHIPMESH_PT_main"

    @classmethod
    def poll(cls, context):
        return _tab(context, "CHECK") and _scanned(context)

    def draw_header_preset(self, context):
        row = self.layout.row(align=True)
        row.prop(context.scene.sfe, "show_info", text="", icon="INFO", emboss=False)
        row.popover(panel="SHIPMESH_PT_check_settings", text="", icon="PREFERENCES")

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


CHECK_GROUPS = (
    ("UV", "UV", ("uv_missing", "uv_layers", "uv_overlap", "uv_zero_area", "uv_flipped", "uv_bounds")),
    ("Mesh", "MESH_DATA", ("geometry", "ngons", "zero_area", "non_manifold", "open_edges", "loose", "tri_budget")),
    ("Object", "OBJECT_DATA", ("transforms", "naming", "material_slots", "modifiers")),
)


class SHIPMESH_PT_check_settings(Panel):
    """Popover (gear in the Issues header): which checks run, and their limits."""
    bl_idname = "SHIPMESH_PT_check_settings"
    bl_label = "Checks"
    bl_space_type = "VIEW_3D"
    bl_region_type = "HEADER"
    bl_ui_units_x = 18

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        layout.label(text="Checks to run")
        grid = layout.grid_flow(row_major=False, columns=3, even_columns=True, align=False)
        listed = set()
        for title, icon, ids in CHECK_GROUPS:
            col = grid.column(align=True)
            col.label(text=title, icon=icon)
            for cid in ids:
                if cid in CHECKS:
                    col.prop(s.checks, cid)
                    listed.add(cid)
        rest = [c for c in CHECKS if c not in listed]  # checks added later still show up
        if rest:
            col = layout.column(align=True)
            for cid in rest:
                col.prop(s.checks, cid)
        layout.separator()
        col = layout.column(align=True)
        col.use_property_split = True
        col.use_property_decorate = False
        col.prop(s, "max_tris")
        col.prop(s, "max_materials")
        col.prop(s, "uv_overlap_resolution")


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
    bl_options = {"HIDE_HEADER"}

    @classmethod
    def poll(cls, context):
        return _tab(context, "EXPORT")

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        objs = export_core.export_set(s, context)

        layout.prop(s, "export_mode", expand=True)
        col = layout.column()
        if not bpy.data.filepath and s.export_dir in ("", "//"):
            row = col.row(align=True)  # '//' means nothing in an unsaved file: say so, not a red field
            row.label(text="Folder: chosen when you export", icon="FILE_FOLDER")
            row.prop(s, "export_dir", text="", icon_only=True)
        else:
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
    bl_options = {"HIDE_HEADER"}

    @classmethod
    def poll(cls, context):
        return _tab(context, "LINK")

    def draw(self, context):
        layout = self.layout
        prefs = props.preferences(context)
        row = layout.row()
        row.label(text="Send selection to")
        row.operator("shipmesh.copy_link_log", text="", icon="COPYDOWN")
        waiting = link_blender.state.get("waiting_by", {})
        col = layout.column(align=True)
        col.scale_y = 1.25
        shown = 0
        for app in APPS:
            if not app_available(app, prefs):
                continue
            shown += 1
            name, icon, send, receive, kw, up = APP_ROWS[app]
            r = col.row(align=True)
            r.label(text="", icon="CHECKMARK" if up() else "RADIOBUT_OFF")
            r.operator(send, text=name, icon=icon)
            # third column, same width on every row: Receive, Bake (Marmoset) or an empty slot
            if app == "marmoset":
                r.operator("shipmesh.send_to_marmoset", text="", icon="NODE_TEXTURE").mode = "BAKE"
            elif receive:
                n = waiting.get(app, 0)
                sub = r.row(align=True)
                sub.alert = n > 0
                op = sub.operator(receive, text=str(n) if n else "", icon="IMPORT")
                for k, v in kw.items():
                    setattr(op, k, v)
            else:
                sub = r.row(align=True)
                sub.enabled = False
                sub.operator(send, text="", icon="BLANK1")
        if not shown:
            layout.label(text="No supported app found", icon="INFO")
        _last(layout, link_blender.state["last"])
        row = layout.row()
        row.active = False
        row.label(text="Settings per app below")


# app -> (label, icon, send operator, receive operator, receive kwargs, is the app answering)
APPS = ("painter", "zbrush", "maya", "marmoset", "c4d", "unreal", "unity")
APP_ROWS = {
    "painter": ("Substance Painter", "BRUSH_DATA", "shipmesh.send_to_painter", "shipmesh.link_receive",
                {"source": "painter"}, lambda: link.alive("painter")),
    "zbrush": ("ZBrush", "SCULPTMODE_HLT", "shipmesh.send_to_zbrush", "shipmesh.zbrush_receive", {},
               lambda: zbrush_link.state["running"]),
    "maya": ("Maya", "EXPORT", "shipmesh.send_to_maya", "shipmesh.link_receive", {"source": "maya"},
             lambda: link.alive("maya")),
    "marmoset": ("Marmoset Toolbag", "SHADING_RENDERED", "shipmesh.send_to_marmoset", "", {},
                 lambda: link.alive("marmoset")),
    "c4d": ("Cinema 4D", "EXPORT", "shipmesh.send_to_c4d", "", {}, lambda: link.alive("c4d")),
    "unreal": ("Unreal Engine", "EXPORT", "shipmesh.send_to_unreal", "shipmesh.link_receive", {"source": "unreal"},
               lambda: link.alive("unreal")),
    "unity": ("Unity", "EXPORT", "shipmesh.send_to_unity", "shipmesh.link_receive", {"source": "unity"},
              lambda: link.alive("unity")),
}
_found = {}


def app_available(app, prefs=None):
    """Installed on this machine (or its plugin is): checked every 30 s, not on every redraw."""
    import time as _t
    hit = _found.get(app)
    if hit is not None and _t.time() - hit[1] < 30.0:
        return hit[0]
    try:
        if app == "painter":
            have = bool(link_blender.painter_executable(getattr(prefs, "painter_exe", "")) or
                        link_blender.plugin_installed())
        elif app == "zbrush":
            have = zbrush_link.goz_installed()
        elif app == "maya":
            have = bool(link_maya.maya_executable() or link_maya.installed())
        elif app == "marmoset":
            have = bool(link_marmoset.toolbag_executable(getattr(prefs, "marmoset_exe", "")) or
                        link_marmoset.installed())
        elif app == "unity":
            have = bool(link_unity.editors())
        elif app == "unreal":
            have = bool(link_unreal.editor_executable() or link_unreal.installed())
        else:
            have = bool(link_c4d.c4d_executable(getattr(prefs, "c4d_exe", "")) or link_c4d.installed())
    except Exception:  # noqa: BLE001 - a broken check must not hide the panel
        have = True
    _found[app] = (have, _t.time())
    return have


def _send_button(layout, op, icon):
    row = layout.row(align=True)
    row.scale_y = 1.5
    row.operator(op, icon=icon)


def _flags(layout, s, prop, label):
    col = layout.column(align=True)
    col.label(text=label)
    col.row(align=True).prop(s, prop, expand=True)


def _last(layout, text):
    if text:
        row = layout.row()
        row.active = False  # grey: a status line, not a control
        row.label(text=text, icon="INFO")


def _setup(layout, installed, missing_text, op, reinstall_text):
    if not installed:
        box = layout.box()
        box.alert = True
        box.label(text=missing_text, icon="ERROR")
        box.operator(op, icon="PLUGIN")
    else:
        row = layout.row()
        row.active = False
        row.operator(op, text=reinstall_text, icon="PLUGIN", emboss=False)


def _status(layout, up):
    layout.label(text="", icon="CHECKMARK" if up else "RADIOBUT_OFF")


class _AppPanel(_Base):
    bl_parent_id = "SHIPMESH_PT_link"
    bl_options = {"DEFAULT_CLOSED"}
    app = ""

    @classmethod
    def poll(cls, context):
        return not cls.app or app_available(cls.app, props.preferences(context))



class SHIPMESH_PT_link_painter(_AppPanel, Panel):
    bl_idname = "SHIPMESH_PT_link_painter"
    app = "painter"
    bl_label = "Substance Painter"

    def draw_header_preset(self, context):
        _status(self.layout, link.alive("painter"))

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        col = layout.column(heading="Send")
        col.prop(s, "link_triangulate", text="Triangulate low poly")
        col = layout.column(heading="Take")
        col.prop(s, "link_auto_receive", text="Textures as soon as they arrive")
        st = link_blender.state
        if st["waiting"] and not s.link_auto_receive:
            row = layout.row()
            row.label(text=f"{st['waiting']} waiting from Painter", icon="IMPORT")
            row.operator("shipmesh.link_receive")
        _setup(layout, link_blender.plugin_installed_cached(), "Painter plugin not installed",
               "shipmesh.install_painter_link", "Reinstall Painter plugin")


class SHIPMESH_PT_link_maya(_AppPanel, Panel):
    bl_idname = "SHIPMESH_PT_link_maya"
    app = "maya"
    bl_label = "Maya"

    def draw_header_preset(self, context):
        _status(self.layout, link.alive("maya"))

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        _flags(layout, s, "maya_send", "Send with mesh + UVs")
        layout.prop(s, "maya_units", text="Size")
        _flags(layout, s, "maya_take", "Take back")
        layout.prop(s, "maya_auto_receive", text="As soon as it arrives")
        _setup(layout, link_maya.installed(), "Maya plugin not installed",
               "shipmesh.install_maya_link", "Reinstall Maya plugin")
        row = layout.row()
        row.active = False
        row.label(text="In Maya: ShipMesh menu > Send selection to Blender")


class SHIPMESH_PT_link_marmoset(_AppPanel, Panel):
    bl_idname = "SHIPMESH_PT_link_marmoset"
    app = "marmoset"
    bl_label = "Marmoset Toolbag"

    def draw_header_preset(self, context):
        _status(self.layout, link.alive("marmoset"))

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.active = False
        col.label(text="Send: mesh + textures from its materials", icon="SHADING_RENDERED")
        col.label(text="Bake: *_low and *_high into a Baker", icon="NODE_TEXTURE")
        _setup(layout, link_marmoset.installed(), "Marmoset plugin not installed",
               "shipmesh.install_marmoset_link", "Reinstall Marmoset plugin")
        if not link.alive("marmoset"):
            row = layout.row()
            row.active = False
            row.label(text="In Toolbag: Plugins > ShipMesh Link")


class SHIPMESH_PT_link_c4d(_AppPanel, Panel):
    bl_idname = "SHIPMESH_PT_link_c4d"
    app = "c4d"
    bl_label = "Cinema 4D"

    def draw_header_preset(self, context):
        _status(self.layout, link.alive("c4d"))

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.active = False
        col.label(text="Mesh + textures, swapped in place next time")
        _setup(layout, link_c4d.installed(), "C4D plugin not installed",
               "shipmesh.install_c4d_link", "Reinstall C4D plugin")


_ue_cache = {"key": None, "t": 0.0, "val": ("", [])}


def _ue_project_info(chosen):
    """(project, missing plugins), read from disk at most every 5 s."""
    import time as _t
    if _ue_cache["key"] != chosen or _t.time() - _ue_cache["t"] > 5.0:
        proj = link_unreal.project_path(chosen)
        missing = link_unreal.missing_plugins(proj) if proj and os.path.isfile(proj) else []
        _ue_cache.update(key=chosen, t=_t.time(), val=(proj, missing))
    return _ue_cache["val"]


class SHIPMESH_PT_link_unreal(_AppPanel, Panel):
    bl_idname = "SHIPMESH_PT_link_unreal"
    app = "unreal"
    bl_label = "Unreal Engine"

    def draw_header_preset(self, context):
        _status(self.layout, link.alive("unreal"))

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.active = False
        col.label(text="Into /Game/ShipMesh/<name>, reimported next time")
        s = context.scene.sfe
        layout.prop(s, "ue_project", text="Project")
        proj, missing = _ue_project_info(s.ue_project)
        row = layout.row()
        row.active = False
        own = proj == link_unreal.link_project_path()
        row.label(text="Opens its own empty project" if own else
                  (f"Opens: {os.path.basename(proj)}" if proj else "Picked project not found"), icon="FILE_BLEND")
        if missing:
            box = layout.box()
            box.alert = True
            box.label(text="Python is off in this project", icon="ERROR")
            box.operator("shipmesh.unreal_enable_python", icon="PLUGIN")
        _setup(layout, link_unreal.installed(), "Unreal script not installed",
               "shipmesh.install_unreal_link", "Reinstall Unreal script")


class SHIPMESH_PT_link_unity(_AppPanel, Panel):
    bl_idname = "SHIPMESH_PT_link_unity"
    app = "unity"
    bl_label = "Unity"

    def draw_header_preset(self, context):
        _status(self.layout, link.alive("unity"))

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        col = layout.column(align=True)
        col.active = False
        col.label(text="Into Assets/ShipMesh/<name>, updated in place next time")
        layout.prop(s, "unity_project", text="Project")
        row = layout.row()
        row.active = False
        row.label(text="Opens its own empty project" if not s.unity_project else
                  f"Opens: {os.path.basename(os.path.normpath(bpy.path.abspath(s.unity_project)))}",
                  icon="FILE_FOLDER")


class SHIPMESH_PT_zbrush(_AppPanel, Panel):
    bl_idname = "SHIPMESH_PT_zbrush"
    app = "zbrush"
    bl_label = "ZBrush"

    def draw_header_preset(self, context):
        _status(self.layout, zbrush_link.state["running"])  # same meaning as Painter / Maya: app is open

    def draw(self, context):
        layout = self.layout
        s = context.scene.sfe
        if not zbrush_link.goz_installed():
            box = layout.box()
            box.alert = True
            box.label(text="GoZ not found - start ZBrush once", icon="ERROR")
        _flags(layout, s, "zb_send", "Send with the mesh")
        _flags(layout, s, "zb_take", "Take back")
        layout.prop(s, "zb_auto_receive", text="As soon as it arrives")
        layout.prop(s, "zb_script")
        if not s.zb_auto_receive:
            layout.operator("shipmesh.zbrush_receive", icon="IMPORT")
        if zbrush_link.gob_enabled():
            box = layout.box()
            box.alert = True
            box.label(text="GoB is on too - objects arrive twice", icon="ERROR")
        _last(layout, zbrush_link.state["last"])
        row = layout.row()
        row.active = False
        row.label(text="In ZBrush: Tool > GoZ / All / Visible")


class SHIPMESH_PT_fbx_options(_Base, Panel):
    bl_idname = "SHIPMESH_PT_fbx_options"
    bl_label = "Advanced FBX"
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


# Quick bar in Blender's top bar, right side next to the scene selector (where GoB puts its buttons): send the selection, or take in by hand what
# an app sent when automatic receive is off or did not pick it up.
QUICK = (  # app, label, send operator, receive operator, receive kwargs
    ("painter", "SP", "shipmesh.send_to_painter", "shipmesh.link_receive", {"source": "painter"}),
    ("zbrush", "ZB", "shipmesh.send_to_zbrush", "shipmesh.zbrush_receive", {}),
    ("maya", "Maya", "shipmesh.send_to_maya", "shipmesh.link_receive", {"source": "maya"}),
)


def draw_quick_bar(self, context):
    region = getattr(context, "region", None)
    if region is not None and region.alignment != "RIGHT":  # the top bar draws twice: left and right
        return
    prefs = props.preferences(context)
    if prefs is None:
        return
    shown = [q for q in QUICK if getattr(prefs, "quick_" + q[0], False)]
    mt = getattr(prefs, "quick_marmoset", False) and _toolbag_found(prefs)
    c4 = getattr(prefs, "quick_c4d", False) and _c4d_found(prefs)
    if not shown and not mt and not c4:
        return
    waiting = link_blender.state.get("waiting_by", {})
    layout = self.layout
    for app, label, send, receive, kw in shown:
        row = layout.row(align=True)
        row.operator(send, text=label, icon="EXPORT")
        n = waiting.get(app, 0)
        sub = row.row(align=True)
        sub.alert = n > 0  # something came in and waits for a click
        op = sub.operator(receive, text=str(n) if n else "", icon="IMPORT")
        for k, v in kw.items():
            setattr(op, k, v)
    if mt:
        row = layout.row(align=True)
        row.operator("shipmesh.send_to_marmoset", text="MT", icon="EXPORT").mode = "RENDER"
        row.operator("shipmesh.send_to_marmoset", text="", icon="NODE_TEXTURE").mode = "BAKE"
    if c4:
        layout.row(align=True).operator("shipmesh.send_to_c4d", text="C4D", icon="EXPORT")
    layout.separator()


_c4d = {"path": None, "checked": 0.0}


def _c4d_found(prefs):
    import time as _t
    if _t.time() - _c4d["checked"] > 30.0:
        _c4d["path"] = link_c4d.c4d_executable(getattr(prefs, "c4d_exe", ""))
        _c4d["checked"] = _t.time()
    return bool(_c4d["path"]) or link_c4d.installed()


_toolbag = {"path": None, "checked": 0.0}


def _toolbag_found(prefs):
    """Checked every 30 s, not on every redraw."""
    import time as _t
    if _t.time() - _toolbag["checked"] > 30.0:
        _toolbag["path"] = link_marmoset.toolbag_executable(getattr(prefs, "marmoset_exe", ""))
        _toolbag["checked"] = _t.time()
    return bool(_toolbag["path"]) or link_marmoset.installed()


def register_quick_bar():
    bpy.types.TOPBAR_HT_upper_bar.prepend(draw_quick_bar)


def unregister_quick_bar():
    bpy.types.TOPBAR_HT_upper_bar.remove(draw_quick_bar)


classes = (SHIPMESH_PT_main, SHIPMESH_PT_materials, SHIPMESH_PT_checks, SHIPMESH_PT_check_settings, SHIPMESH_PT_names,
           SHIPMESH_PT_export, SHIPMESH_PT_export_options, SHIPMESH_PT_fbx_options, SHIPMESH_PT_link,
           SHIPMESH_PT_link_painter, SHIPMESH_PT_link_maya, SHIPMESH_PT_link_marmoset, SHIPMESH_PT_link_c4d, SHIPMESH_PT_link_unreal, SHIPMESH_PT_link_unity, SHIPMESH_PT_zbrush)
