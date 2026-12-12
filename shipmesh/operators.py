import os

import bmesh
import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ExportHelper

from . import checks, export_core, link, link_blender, link_maya, link_marmoset, link_c4d, link_unreal, link_unity, materials, naming, props, zbrush_link
from .checks import ERROR


def _settings(context):
    return context.scene.sfe


def _ensure_object_mode(context):
    """Switch to Object Mode. Returns the previous mode string."""
    prev = context.mode
    if prev != "OBJECT" and context.view_layer.objects.active is not None:
        bpy.ops.object.mode_set(mode="OBJECT")
    return prev


_own_selection = {"key": None}  # selection ShipMesh made itself (select by material, ...)


def _mark_own_selection(context):
    _own_selection["key"] = export_core.target_key(export_core.get_selection(context))


def _select_objects(context, objs, active=None):
    export_core.deselect_all(context.view_layer)
    for o in objs:
        if o.name in context.view_layer.objects:
            o.select_set(True)
    act = active or (objs[0] if objs else None)
    if act is not None:
        context.view_layer.objects.active = act
    _mark_own_selection(context)


def _auto_scan(context, reuse_set=True):
    """Scan for the Scan/Export buttons.
    Selection -> becomes the export set.
    Nothing selected -> existing export set, else all visible meshes; and select them
    in the viewport so it's visible what will be exported.
    Returns (issues, message or '')."""
    s = _settings(context)
    if export_core.get_selection(context):
        return export_core.scan(context, s), ""
    current = export_core.export_set(s, context) if reuse_set else []
    objs = current or export_core.visible_meshes(context, include_high=s.export_mode == "LOW_HIGH")
    issues = export_core.scan(context, s, objs)
    if not objs:
        return issues, "No visible mesh objects in the scene"
    if context.mode == "OBJECT":  # show what was scanned - but never the high poly: Tab would
        light = [o for o in objs if export_core.lh_split(o.name)[1] != "high"  # put millions of
                 and len(o.data.polygons) <= export_core.LARGE_FACES]           # faces into Edit Mode
        _select_objects(context, light or objs[:1])
    what = "export set" if current else "all visible meshes"
    return issues, f"Nothing selected - using {what} ({len(objs)})"


def _rescan(context):
    s = _settings(context)
    export_core.scan(context, s, export_core.export_set(s, context))


# ---------------------------------------------------------------------------
# Scan / export
# ---------------------------------------------------------------------------

class SHIPMESH_OT_scan(Operator):
    bl_idname = "shipmesh.scan"
    bl_label = "Scan Selection"
    bl_description = ("Make the selected meshes the export set (nothing selected: all visible meshes), "
                      "list their materials and run all checks")
    bl_options = {"REGISTER"}

    def execute(self, context):
        issues, note = _auto_scan(context, reuse_set=False)
        errors = sum(1 for i in issues if i.severity == ERROR)
        msg = f"Scan: {errors} error(s), {len(issues) - errors} other note(s)"
        self.report({"WARNING"} if errors else {"INFO"}, f"{note}. {msg}" if note else msg)
        return {"FINISHED"}


class SHIPMESH_OT_rescan(Operator):
    bl_idname = "shipmesh.rescan"
    bl_label = "Rescan"
    bl_description = "Run the checks again on the current export set"
    bl_options = {"REGISTER"}

    def execute(self, context):
        _rescan(context)
        return {"FINISHED"}


def _draw_export_info(self, context):
    """Shown in the side panel of the export file browser."""
    s = _settings(context)
    objs = export_core.export_set(s, context)
    col = self.layout.column()
    col.label(text=f"Export set from last Scan ({len(objs)}):")
    for o in objs[:8]:
        col.label(text="   " + o.name, icon="OBJECT_DATA")
    if len(objs) > 8:
        col.label(text=f"   ... {len(objs) - 8} more")
    if s.export_mode == "PER_OBJECT":
        col.label(text="One FBX per object - names from the panel list", icon="INFO")
    elif s.export_mode == "LOW_HIGH":
        col.label(text="Two files: <name>_low.fbx and <name>_high.fbx", icon="INFO")
    sel = set(export_core.get_selection(context))
    if sel and sel != set(objs):
        col.label(text="Viewport selection differs from the set.", icon="ERROR")
        col.label(text="To export it: Cancel, then Scan Selection.")


def _export_poll(cls, context):
    return any(o is not None and o.type == "MESH" for o in context.view_layer.objects)


def _ensure_export_set(context):
    s = _settings(context)
    current = export_core.export_set(s, context)
    selected = [o for o in export_core.get_selection(context) if o.type == "MESH"]
    # What is selected now wins over an older Scan, as in File > Export > FBX: a stale set
    # once sent one small part under the whole asset's name and Painter swapped it in.
    picked = export_core.target_key(selected)
    if not current or (selected and picked != export_core.target_key(current) and picked != _own_selection["key"]):
        _auto_scan(context)
    return export_core.export_set(s, context)


def _run_export(self, context):
    """Export the export set with the current settings (folder, names, FBX options)."""
    settings = _settings(context)
    objects = _ensure_export_set(context)
    if not objects:
        self.report({"ERROR"}, "Nothing to export - no visible mesh objects")
        return {"CANCELLED"}
    jobs, err = export_core.export_jobs(context, settings, objects)
    if jobs is None:
        self.report({"ERROR"}, err)
        return {"CANCELLED"}

    prev_mode = _ensure_object_mode(context)
    try:
        issues = export_core.scan(context, settings, objects)
        errors = [i for i in issues if i.severity == ERROR]
        if errors and settings.block_on_errors:
            self.report({"ERROR"},
                        f"Export blocked: {len(errors)} error(s). First: {errors[0].message}")
            return {"CANCELLED"}

        ok, msg, _files = export_core.export_all(context, settings, objects)
    finally:
        if prev_mode == "EDIT_MESH" and context.view_layer.objects.active is not None:
            bpy.ops.object.mode_set(mode="EDIT")

    self.report({"INFO"} if ok else {"ERROR"}, msg)
    return {"FINISHED"} if ok else {"CANCELLED"}


class SHIPMESH_OT_export(Operator):
    """Folder picker: used for 'FBX per object' (file names come from the panel list)."""
    bl_idname = "shipmesh.export"
    bl_label = "Export FBX"
    bl_description = "Pick the export folder and export the export set (last Scan)"
    bl_options = {"REGISTER"}

    directory: StringProperty(subtype="DIR_PATH", options={"HIDDEN", "SKIP_SAVE"})
    filter_folder: BoolProperty(default=True, options={"HIDDEN", "SKIP_SAVE"})

    poll = classmethod(_export_poll)
    draw = _draw_export_info

    def invoke(self, context, event):
        s = _settings(context)
        self.directory = export_core.default_export_path(context, s, _ensure_export_set(context))
        if s.export_mode == "SINGLE":
            self.directory = os.path.dirname(self.directory)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        if self.directory:  # picked in the folder browser
            _settings(context).export_dir = self.directory
        return _run_export(self, context)


class SHIPMESH_OT_export_file(Operator, ExportHelper):
    """Save-as: used for 'One FBX', the browser opens with the typed (or default) name."""
    bl_idname = "shipmesh.export_file"
    bl_label = "Export FBX"
    bl_description = "Pick folder and file name, then export the export set (last Scan) to one FBX"
    bl_options = {"REGISTER"}

    filename_ext = ".fbx"
    filter_glob: StringProperty(default="*.fbx", options={"HIDDEN"})

    poll = classmethod(_export_poll)
    draw = _draw_export_info

    def invoke(self, context, event):
        s = _settings(context)
        self.filepath = export_core.default_export_path(context, s, _ensure_export_set(context))
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        s = _settings(context)
        if self.filepath:
            folder, base = os.path.split(bpy.path.abspath(self.filepath))
            if folder:
                s.export_dir = folder + os.sep
            if base and s.export_mode == "SINGLE":
                stem = base[:-4] if base.lower().endswith(".fbx") else base
                default = export_core.default_stem(context, s, export_core.export_set(s, context))
                if export_core.fbx_basename(stem) != default + ".fbx":
                    s.file_name = stem  # remember a changed name; the default keeps following the object
        return _run_export(self, context)


class SHIPMESH_OT_send_to_painter(Operator):
    bl_idname = "shipmesh.send_to_painter"
    bl_label = "Send to Painter"
    bl_description = ("Check the export set and send it to Substance 3D Painter as one mesh: "
                      "new project, or the mesh is replaced in the project it came from")
    bl_options = {"REGISTER"}

    poll = classmethod(_export_poll)

    def invoke(self, context, event):
        objects = _ensure_export_set(context)
        if objects:
            self._key, self._before = link_blender.other_parts(context, _settings(context), objects)
            self._now = sorted(o.name for o in link_blender.painter_set(context, _settings(context), objects)[0])
            if self._before:
                return context.window_manager.invoke_props_dialog(self, width=420, title="Replace in Painter?",
                                                                  confirm_text="Replace")
        return self.execute(context)

    def draw(self, context):
        col = self.layout.column(align=True)
        short = lambda names: ", ".join(names[:6]) + (f" +{len(names) - 6}" if len(names) > 6 else "")
        col.label(text=f"'{self._key}' in Painter was made from: {short(self._before)}", icon="ERROR")
        col.label(text=f"You are sending: {short(self._now)}")
        col.label(text="Painter will swap the whole mesh for these. Cancel and select the right")
        col.label(text="objects, or type another File name for a new project.")

    def execute(self, context):
        settings = _settings(context)
        objects = _ensure_export_set(context)
        if not objects:
            self.report({"ERROR"}, "Nothing to send - no visible mesh objects")
            return {"CANCELLED"}
        prev_mode = _ensure_object_mode(context)
        try:
            objects = link_blender.painter_set(context, settings, objects)[0]  # whole character
            issues = export_core.scan(context, settings, objects)
            errors = [i for i in issues if i.severity == ERROR]
            if errors and settings.block_on_errors:
                self.report({"ERROR"}, f"Not sent: {len(errors)} error(s). First: {errors[0].message}")
                return {"CANCELLED"}
            ok, msg, _key = link_blender.send_mesh(context, settings, objects)
        finally:
            if prev_mode == "EDIT_MESH" and context.view_layer.objects.active is not None:
                bpy.ops.object.mode_set(mode="EDIT")
        if not ok:
            self.report({"ERROR"}, msg)
            return {"CANCELLED"}
        prefs = props.preferences(context)
        exe = link_blender.painter_executable(prefs.painter_exe if prefs else "")
        if exe:
            try:
                if link_blender.ensure_painter(exe):
                    msg += " - starting Painter"
            except Exception as ex:  # noqa: BLE001 - the mesh is sent; a failed start must not hide that
                msg += f" - could not start Painter ({ex}), start it by hand"
        elif not link_blender.painter_up():
            msg += " - waiting for Painter (start it, or set its path in the add-on preferences)"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class SHIPMESH_OT_send_to_zbrush(Operator):
    bl_idname = "shipmesh.send_to_zbrush"
    bl_label = "Send to ZBrush"
    bl_description = ("Send the selected meshes to ZBrush as SubTools (GoZ): UVs, materials as polygroups, "
                      "colour as polypaint. ZBrush's GoZ button sends them back and replaces them here")
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return any(o.type == "MESH" for o in context.selected_objects)

    def invoke(self, context, event):
        self._big = zbrush_link.big_meshes(context.selected_objects)
        if self._big:
            return context.window_manager.invoke_props_dialog(self, width=420, title="Large mesh for ZBrush",
                                                              confirm_text="Send")
        return self.execute(context)

    def draw(self, context):
        col = self.layout.column(align=True)
        for name, n in self._big[:5]:
            col.label(text=f"{name}: {n / 1e6:.1f} M vertices", icon="ERROR")
        col.label(text="ZBrush will take a while to load this - wait for it, don't press Esc.")
        col.label(text="Faster: send a decimated copy or a lower subdivision level.")

    def execute(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")  # edit-mode changes are only in the mesh after this
        s = context.scene.sfe
        ok, msg = zbrush_link.send([o for o in context.selected_objects if o.type == "MESH"],
                                   set(s.zb_send), s.zb_script)
        self.report({"INFO"} if ok else {"ERROR"}, msg)
        return {"FINISHED"} if ok else {"CANCELLED"}


class SHIPMESH_OT_zbrush_receive(Operator):
    bl_idname = "shipmesh.zbrush_receive"
    bl_label = "Get from ZBrush"
    bl_description = "Bring in the last GoZ send from ZBrush now"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        zbrush_link.state["list_mtime"] = -1.0  # take the current list even if it was seen
        n = zbrush_link.receive_pending()
        self.report({"INFO"}, zbrush_link.state["last"] if n else "Nothing from ZBrush")
        return {"FINISHED"}


class SHIPMESH_OT_link_receive(Operator):
    bl_idname = "shipmesh.link_receive"
    bl_label = "Receive"
    bl_description = "Apply what Painter or Maya sent"
    bl_options = {"REGISTER", "UNDO"}

    source: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"},
                                     description="Only from this app (painter, maya). Empty = all")

    @classmethod
    def description(cls, context, props):
        return {"painter": "Take in what Painter sent now (textures, mesh)",
                "maya": "Take in what Maya sent now",
                "unreal": "Take in the meshes Unreal sent (ShipMesh > Send selected to Blender in Unreal)",
                "unity": "Take in the meshes Unity sent (ShipMesh > Send selection to Blender in Unity)",
                }.get(props.source, cls.bl_description)

    def execute(self, context):
        only = (lambda m: m.get("from") == self.source) if self.source else None
        n = link_blender.receive_all(only)
        self.report({"INFO"}, link_blender.state["last"] if n else "Nothing waiting")
        return {"FINISHED"}


class SHIPMESH_OT_copy_link_log(Operator):
    bl_idname = "shipmesh.copy_link_log"
    bl_label = "Copy Log"
    bl_description = "Copy the ShipMesh Link log and diagnostics to the clipboard (paste it into a message)"

    def execute(self, context):
        context.window_manager.clipboard = link_blender.report_text()
        self.report({"INFO"}, "ShipMesh Link log copied")
        return {"FINISHED"}


class SHIPMESH_OT_install_painter_link(Operator):
    bl_idname = "shipmesh.install_painter_link"
    bl_label = "Install Painter Plugin"
    bl_description = ("Copy the ShipMesh Link plugin into Painter's startup folder. "
                      "It loads by itself every time Painter starts")

    def execute(self, context):
        try:
            path = link_blender.install_painter_plugin()
        except OSError as ex:
            self.report({"ERROR"}, f"Could not install: {ex}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Installed {path} - restart Painter if it is open (Painter itself is not reinstalled)")
        return {"FINISHED"}


class SHIPMESH_OT_send_to_maya(Operator):
    bl_idname = "shipmesh.send_to_maya"
    bl_label = "Send to Maya"
    bl_description = ("Send the selected meshes to Maya as FBX (mesh + UVs, plus what is ticked). "
                      "Maya updates the objects it got before and adds new ones")
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return any(o.type in {"MESH", "ARMATURE"} for o in context.selected_objects)

    def execute(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        s = context.scene.sfe
        ok, msg = link_maya.send(context, list(context.selected_objects), set(s.maya_send) | {"mesh"},
                                 units=s.maya_units)
        if ok:
            started, why = link_maya.launch_if_needed()
            if why:
                msg += " - " + why
                link_blender.log("Maya: " + why)
        self.report({"INFO"} if ok else {"ERROR"}, msg)
        return {"FINISHED"} if ok else {"CANCELLED"}


class SHIPMESH_OT_send_to_marmoset(Operator):
    bl_idname = "shipmesh.send_to_marmoset"
    bl_label = "Send to Marmoset"
    bl_description = ("Send to Marmoset Toolbag 5. Render: the mesh with its textures into the scene "
                      "(sending again swaps it in place). Bake: *_low and *_high into a Baker")
    bl_options = {"REGISTER"}

    mode: EnumProperty(name="Mode", items=(
        ("RENDER", "Render", "Mesh and textures into the scene"),
        ("BAKE", "Bake", "*_low and *_high into a Baker object, paired by name")), default="RENDER")

    poll = classmethod(_export_poll)

    def execute(self, context):
        settings = _settings(context)
        objects = list(context.selected_objects) if self.mode == "BAKE" else _ensure_export_set(context)
        objects = [o for o in objects if o.type == "MESH"]
        if not objects:
            self.report({"ERROR"}, "Nothing to send - select meshes")
            return {"CANCELLED"}
        prev_mode = _ensure_object_mode(context)
        try:
            ok, msg, _key = link_marmoset.send(context, settings, objects, self.mode)
        finally:
            if prev_mode == "EDIT_MESH" and context.view_layer.objects.active is not None:
                bpy.ops.object.mode_set(mode="EDIT")
        if ok:
            prefs = props.preferences(context)
            _started, why = link_marmoset.launch_if_needed(prefs.marmoset_exe if prefs else "")
            if why:
                msg += " - " + why
        self.report({"INFO"} if ok else {"ERROR"}, msg)
        return {"FINISHED"} if ok else {"CANCELLED"}


class SHIPMESH_OT_send_to_c4d(Operator):
    bl_idname = "shipmesh.send_to_c4d"
    bl_label = "Send to Cinema 4D"
    bl_description = ("Send the export set to Cinema 4D as FBX with its textures. "
                      "Sending again swaps it in place; your C4D material edits stay")
    bl_options = {"REGISTER"}

    poll = classmethod(_export_poll)

    def execute(self, context):
        settings = _settings(context)
        objects = [o for o in _ensure_export_set(context) if o.type == "MESH"]
        if not objects:
            self.report({"ERROR"}, "Nothing to send - select meshes")
            return {"CANCELLED"}
        prev_mode = _ensure_object_mode(context)
        try:
            ok, msg, _key = link_c4d.send(context, settings, objects)
        finally:
            if prev_mode == "EDIT_MESH" and context.view_layer.objects.active is not None:
                bpy.ops.object.mode_set(mode="EDIT")
        if ok:
            prefs = props.preferences(context)
            _started, why = link_c4d.launch_if_needed(prefs.c4d_exe if prefs else "")
            if why:
                msg += " - " + why
        self.report({"INFO"} if ok else {"ERROR"}, msg)
        return {"FINISHED"} if ok else {"CANCELLED"}


class SHIPMESH_OT_install_c4d_link(Operator):
    bl_idname = "shipmesh.install_c4d_link"
    bl_label = "Install C4D Plugin"
    bl_description = "Copy the ShipMesh Link plugin into the plugins folder of every Cinema 4D version"

    def execute(self, context):
        try:
            paths = link_c4d.install()
        except OSError as ex:
            self.report({"ERROR"}, f"Could not install: {ex}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Installed for {len(paths)} Cinema 4D version(s) - restart Cinema 4D once")
        return {"FINISHED"}


class SHIPMESH_OT_send_to_unreal(Operator):
    bl_idname = "shipmesh.send_to_unreal"
    bl_label = "Send to Unreal"
    bl_description = ("Send the export set to the open Unreal Engine 5 editor: imported into "
                      "/Game/ShipMesh/<name> with materials and textures, reimported over it next time")
    bl_options = {"REGISTER"}

    poll = classmethod(_export_poll)

    def execute(self, context):
        settings = _settings(context)
        objects = [o for o in _ensure_export_set(context) if o.type == "MESH"]
        if not objects:
            self.report({"ERROR"}, "Nothing to send - select meshes")
            return {"CANCELLED"}
        if not link_unreal.installed():
            self.report({"ERROR"}, "Install the Unreal script first (Link > Unreal Engine)")
            return {"CANCELLED"}
        prev_mode = _ensure_object_mode(context)
        try:
            ok, msg, _key = link_unreal.send(context, settings, objects)
        finally:
            if prev_mode == "EDIT_MESH" and context.view_layer.objects.active is not None:
                bpy.ops.object.mode_set(mode="EDIT")
        if ok:
            _started, why = link_unreal.launch_if_needed(settings.ue_project)
            if why:
                msg += " - " + why
                link_blender.log("Unreal: " + why)
        self.report({"INFO"} if ok else {"ERROR"}, msg)
        return {"FINISHED"} if ok else {"CANCELLED"}


class SHIPMESH_OT_install_unreal_link(Operator):
    bl_idname = "shipmesh.install_unreal_link"
    bl_label = "Install Unreal Script"
    bl_description = ("Copy the ShipMesh Link script into Documents/UnrealEngine/Python, where every "
                      "project's editor runs it. The project needs the Python Editor Script Plugin")

    def execute(self, context):
        try:
            path = link_unreal.install()
        except OSError as ex:
            self.report({"ERROR"}, f"Could not install: {ex}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Installed {path} - restart the Unreal editor once")
        return {"FINISHED"}


class SHIPMESH_OT_unreal_enable_python(Operator):
    bl_idname = "shipmesh.unreal_enable_python"
    bl_label = "Enable Python in Project"
    bl_description = ("Switch on Python Editor Script Plugin and Editor Scripting Utilities in the "
                      "project's .uproject (a backup is saved next to it). Close the project in Unreal first")

    def execute(self, context):
        path = link_unreal.project_path(_settings(context).ue_project)
        if not path:
            self.report({"ERROR"}, "No Unreal project found")
            return {"CANCELLED"}
        if link_unreal._editor_running():
            self.report({"ERROR"}, "Close Unreal first - it rewrites the .uproject when it quits")
            return {"CANCELLED"}
        try:
            changed = link_unreal.enable_plugins(path)
        except (OSError, ValueError) as ex:
            self.report({"ERROR"}, f"Could not edit {path}: {ex}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Enabled {', '.join(changed)} in {os.path.basename(path)}" if changed
                    else "Already enabled")
        return {"FINISHED"}


class SHIPMESH_OT_send_to_unity(Operator):
    bl_idname = "shipmesh.send_to_unity"
    bl_label = "Send to Unity"
    bl_description = ("Send the export set to Unity: copied with its textures into Assets/ShipMesh/<name> "
                      "and placed in the scene once; sending again updates it in place")
    bl_options = {"REGISTER"}

    poll = classmethod(_export_poll)

    def execute(self, context):
        settings = _settings(context)
        objects = [o for o in _ensure_export_set(context) if o.type == "MESH"]
        if not objects:
            self.report({"ERROR"}, "Nothing to send - select meshes")
            return {"CANCELLED"}
        prev_mode = _ensure_object_mode(context)
        try:
            ok, msg, _key = link_unity.send(context, settings, objects, settings.unity_project)
        finally:
            if prev_mode == "EDIT_MESH" and context.view_layer.objects.active is not None:
                bpy.ops.object.mode_set(mode="EDIT")
        if ok:
            _started, why = link_unity.launch_if_needed(settings.unity_project)
            if why:
                msg += " - " + why
                link_blender.log("Unity: " + why)
        self.report({"INFO"} if ok else {"ERROR"}, msg)
        return {"FINISHED"} if ok else {"CANCELLED"}


class SHIPMESH_OT_install_marmoset_link(Operator):
    bl_idname = "shipmesh.install_marmoset_link"
    bl_label = "Install Marmoset Plugin"
    bl_description = ("Copy the ShipMesh Link plugin into Toolbag 5's user plugin folder. "
                      "In Toolbag it shows up as Plugins > ShipMesh Link")

    def execute(self, context):
        try:
            path = link_marmoset.install()
        except OSError as ex:
            self.report({"ERROR"}, f"Could not install: {ex}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Installed {path} - in Toolbag: Plugins > Refresh, then ShipMesh Link")
        return {"FINISHED"}


class SHIPMESH_OT_install_maya_link(Operator):
    bl_idname = "shipmesh.install_maya_link"
    bl_label = "Install Maya Plugin"
    bl_description = ("Copy the ShipMesh Link plugin into maya/scripts and start it from userSetup.py "
                      "(every Maya version). Later updates load in Maya by themselves")

    def execute(self, context):
        try:
            path = link_maya.install()
        except OSError as ex:
            self.report({"ERROR"}, f"Could not install: {ex}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Installed {path} - restart Maya once if it is open")
        return {"FINISHED"}


class SHIPMESH_OT_open_folder(Operator):
    bl_idname = "shipmesh.open_folder"
    bl_label = "Open Export Folder"
    bl_description = "Open the export folder in the file browser of your system"

    def execute(self, context):
        folder, err = export_core.resolve_folder(_settings(context))
        if folder is None:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}
        if not os.path.isdir(folder):
            self.report({"WARNING"}, "Folder does not exist yet - export first")
            return {"CANCELLED"}
        bpy.ops.wm.path_open(filepath=folder)
        return {"FINISHED"}


class SHIPMESH_OT_restore_selection(Operator):
    bl_idname = "shipmesh.restore_selection"
    bl_label = "Select Export Set"
    bl_description = "Select the objects of the export set in the viewport (Object Mode)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        objs = export_core.export_set(_settings(context), context)
        if not objs:
            return {"CANCELLED"}
        _ensure_object_mode(context)
        active = context.view_layer.objects.active
        _select_objects(context, objs, active if active in objs else None)
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Issues
# ---------------------------------------------------------------------------

class SHIPMESH_OT_select_issue(Operator):
    bl_idname = "shipmesh.select_issue"
    bl_label = "Select Problem"
    bl_description = ("Enter Edit Mode and select the problem elements "
                      "(on the base mesh - modifiers are ignored here)")
    bl_options = {"REGISTER", "UNDO"}

    index: IntProperty()

    def execute(self, context):
        settings = _settings(context)
        if not (0 <= self.index < len(settings.issues)):
            return {"CANCELLED"}
        issue = settings.issues[self.index]
        obj = bpy.data.objects.get(issue.obj_name)
        chk = checks.CHECKS.get(issue.check_id)
        if obj is None or obj.type != "MESH" or chk is None or chk.select is None:
            self.report({"WARNING"}, "Nothing to select - scan again")
            return {"CANCELLED"}

        _ensure_object_mode(context)
        _select_objects(context, [obj])

        md = checks.MeshData(obj.data)
        domain, idx = chk.select(md, settings, obj)

        bpy.ops.object.mode_set(mode="EDIT")
        bm = bmesh.from_edit_mesh(obj.data)
        seq = {"VERT": bm.verts, "EDGE": bm.edges, "FACE": bm.faces}[domain]
        seq.ensure_lookup_table()
        for elems in (bm.faces, bm.edges, bm.verts):
            for el in elems:
                el.select_set(False)
        for i in idx:
            if i < len(seq):
                seq[int(i)].select_set(True)
        context.tool_settings.mesh_select_mode = (domain == "VERT", domain == "EDGE", domain == "FACE")
        bm.select_mode = {domain}
        bm.select_flush_mode()
        bmesh.update_edit_mesh(obj.data)
        self.report({"INFO"}, f"Selected {len(idx)} {domain.lower()}(s) on {obj.name}")
        return {"FINISHED"}


class SHIPMESH_OT_show_issues(Operator):
    bl_idname = "shipmesh.show_issues"
    bl_label = "Problems"
    bl_description = "List them. Click one to select its object"

    severity: StringProperty(options={"HIDDEN"})

    @classmethod
    def description(cls, context, props):
        """Hover: what the problems are, without clicking."""
        s = _settings(context)
        items = [it for it in s.issues if it.severity == props.severity]
        if not items:
            return "No problems found"
        lines = [f"- {it.obj_name}: {it.message}" if it.obj_name else f"- {it.message}" for it in items[:12]]
        if len(items) > 12:
            lines.append(f"...and {len(items) - 12} more")
        lines.append("Click: list with buttons to select them")
        return "\n".join(lines)

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=460)

    def draw(self, context):
        s = _settings(context)
        items = [(i, it) for i, it in enumerate(s.issues) if it.severity == self.severity]
        layout = self.layout
        word = "Errors" if self.severity == "ERROR" else "Warnings"
        layout.label(text=f"{word} ({len(items)})", icon="CANCEL" if self.severity == "ERROR" else "ERROR")
        if not items:
            layout.label(text="None - all good", icon="CHECKMARK")
            return
        col = layout.column(align=True)
        for idx, it in items[:30]:
            row = col.row(align=True)
            row.alert = self.severity == "ERROR"
            text = f"{it.obj_name}: {it.message}" if it.obj_name else it.message
            op = row.operator("shipmesh.issue_info", text=text, emboss=False)
            op.index = idx
            if it.can_select:
                op = row.operator("shipmesh.select_issue", text="", icon="RESTRICT_SELECT_OFF")
                op.index = idx
        if len(items) > 30:
            layout.label(text=f"...and {len(items) - 30} more (Check tab)")

    def execute(self, context):
        return {"FINISHED"}


class SHIPMESH_OT_issue_info(Operator):
    bl_idname = "shipmesh.issue_info"
    bl_label = "Problem"
    bl_options = {"REGISTER", "UNDO"}

    index: IntProperty(options={"HIDDEN"})

    @classmethod
    def description(cls, context, props):
        s = _settings(context)
        if 0 <= props.index < len(s.issues):
            it = s.issues[props.index]
            tail = "\nClick: select the object" if it.obj_name else ""
            return f"{it.message}{tail}"
        return ""

    def execute(self, context):
        s = _settings(context)
        if not (0 <= self.index < len(s.issues)):
            return {"CANCELLED"}
        obj = bpy.data.objects.get(s.issues[self.index].obj_name)
        if obj is None:
            return {"CANCELLED"}
        _ensure_object_mode(context)
        _select_objects(context, [obj])
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Materials
# ---------------------------------------------------------------------------

def _entry_and_users(context, index):
    """Material of a list row + objects that have it in a slot.
    Robust against an outdated list (e.g. after an add-on update): if the export set
    is empty it is rebuilt first, and if no object of the set uses the material,
    all visible meshes of the scene are searched."""
    s = _settings(context)
    if not (0 <= index < len(s.materials)):
        return None, []
    mat = s.materials[index].material          # read before any rescan reorders the list
    if mat is None:
        return None, []

    def users_in(objs):
        return [o for o in objs if any(sl.material == mat for sl in o.material_slots)]

    if not export_core.export_set(s, context):
        _auto_scan(context)
    users = users_in(export_core.export_set(s, context))
    if not users:
        users = users_in(o for o in context.view_layer.objects
                         if o is not None and o.type == "MESH" and o.visible_get())
    return mat, users


def _in_edit_mode(context):
    """Meshes in Edit Mode. (context.objects_in_mode can be stale inside an
    operator right after mode_set, the per-object mode is not.)"""
    return [o for o in context.view_layer.objects
            if o is not None and o.type == "MESH" and o.mode == "EDIT"]


def _has_faces_with(obj, mat):
    slots = [i for i, sl in enumerate(obj.material_slots) if sl.material == mat]
    if not slots:
        return False
    if obj.mode == "EDIT":
        obj.update_from_editmode()
    me = obj.data
    n = len(me.polygons)
    if not n:
        return False
    idx = np.empty(n, np.int64)
    me.polygons.foreach_get("material_index", idx)
    idx = np.clip(idx, 0, len(obj.material_slots) - 1)
    return bool(np.isin(idx, slots).any())


class SHIPMESH_OT_select_material(Operator):
    bl_idname = "shipmesh.select_material"
    bl_label = "Select by Material"
    bl_description = ("Object Mode: select the objects that use this material. "
                      "Edit Mode: select its faces (objects are added to Edit Mode). "
                      "Shift: add to the current selection")
    bl_options = {"REGISTER", "UNDO"}

    index: IntProperty(options={"HIDDEN"})
    extend: BoolProperty(name="Extend", default=False)

    def invoke(self, context, event):
        self.extend = event.shift
        return self.execute(context)

    def execute(self, context):
        mat, slot_users = _entry_and_users(context, self.index)
        if mat is None:
            return {"CANCELLED"}
        # objects with faces on it; for an 'unused' material: objects that have it in a slot
        users = [o for o in slot_users if _has_faces_with(o, mat)] or slot_users
        users = [o for o in users if o.visible_get()]
        if not users:
            self.report({"WARNING"}, f"No visible object of the export set uses '{mat.name}'")
            return {"CANCELLED"}

        if context.mode == "EDIT_MESH":
            editing = _in_edit_mode(context)
            wanted = users + ([o for o in editing if o not in users] if self.extend else [])
            if set(wanted) != set(editing):
                bpy.ops.object.mode_set(mode="OBJECT")
                active = context.view_layer.objects.active
                _select_objects(context, wanted, active if active in wanted else users[0])
                bpy.ops.object.mode_set(mode="EDIT")
            context.tool_settings.mesh_select_mode = (False, False, True)
            n = 0
            for o in _in_edit_mode(context):
                bm = bmesh.from_edit_mesh(o.data)
                slots = {i for i, sl in enumerate(o.material_slots) if sl.material == mat}
                if not self.extend:  # clear first: deselecting faces later would eat shared verts
                    for el in (*bm.faces, *bm.edges, *bm.verts):
                        el.select_set(False)
                for f in bm.faces:
                    if f.material_index in slots and not f.hide:
                        f.select_set(True)
                        n += 1
                bm.select_mode = {"FACE"}  # per-mesh mode; tool settings don't reach every mesh
                bm.select_flush_mode()
                bmesh.update_edit_mesh(o.data)
            self.report({"INFO"}, f"'{mat.name}': {n} faces on {len(users)} object(s)")
            return {"FINISHED"}

        _ensure_object_mode(context)
        if self.extend:
            for o in users:
                o.select_set(True)
            context.view_layer.objects.active = users[0]
            _mark_own_selection(context)
        else:
            _select_objects(context, users)
        self.report({"INFO"}, f"'{mat.name}': " + ", ".join(o.name for o in users))
        return {"FINISHED"}


_MAT_ITEMS = []  # keep a reference, Blender requires it for dynamic enums


def _material_items(self, context):
    _MAT_ITEMS.clear()
    for i, m in enumerate(sorted(bpy.data.materials, key=lambda m: m.name.lower())):
        if m.library is None and not m.is_grease_pencil:
            _MAT_ITEMS.append((m.name, m.name, "", "MATERIAL", i))
    if not _MAT_ITEMS:
        _MAT_ITEMS.append(("NONE", "(no materials)", "", "NONE", 0))
    return _MAT_ITEMS


class SHIPMESH_OT_replace_material(Operator):
    bl_idname = "shipmesh.replace_material"
    bl_label = "Replace Material"
    bl_description = ("Pick another material for every slot in the export set that uses this one "
                      "(changes your scene, Ctrl+Z to undo)")
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "new_material"

    index: IntProperty(options={"HIDDEN"})
    new_material: EnumProperty(name="Material", items=_material_items)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        old, users = _entry_and_users(context, self.index)
        new = bpy.data.materials.get(self.new_material)
        if old is None or new is None or new == old:
            return {"CANCELLED"}
        n = 0
        for o in users:
            for slot in o.material_slots:
                if slot.material == old:
                    slot.material = new
                    n += 1
        _rescan(context)
        self.report({"INFO"}, f"'{old.name}' -> '{new.name}' in {n} slot(s)")
        return {"FINISHED"}


_ASSIGN_ITEMS = []


def _assign_items(self, context):
    _ASSIGN_ITEMS.clear()
    _ASSIGN_ITEMS.append(("__NEW__", "+ New material", "Create a new material", "ADD", 0))
    for i, m in enumerate(sorted(bpy.data.materials, key=lambda m: m.name.lower()), start=1):
        if m.library is None and not m.is_grease_pencil:
            _ASSIGN_ITEMS.append((m.name, m.name, "", "MATERIAL", i))
    return _ASSIGN_ITEMS


def assign_missing_material(obj, mat, settings=None):
    """Give `mat` to faces of `obj` that have no real material (empty slot or a
    checker without Remap). Returns faces changed."""
    if obj.mode == "EDIT":
        obj.update_from_editmode()
    me = obj.data
    n = len(me.polygons)
    slots = obj.material_slots
    if not slots:
        me.materials.append(mat)
        return n
    plan = materials.plan_dict(settings) if settings is not None else {}
    idx = np.empty(n, np.int64)
    if n:
        me.polygons.foreach_get("material_index", idx)
    idx = np.clip(idx, 0, len(slots) - 1)
    counts = np.bincount(idx, minlength=len(slots)) if n else np.zeros(len(slots), np.int64)
    changed = 0
    for i, slot in enumerate(slots):
        if counts[i] and materials.missing_material(plan, slot.material):
            slot.material = mat
            changed += int(counts[i])
    return changed


class SHIPMESH_OT_assign_material(Operator):
    bl_idname = "shipmesh.assign_material"
    bl_label = "Assign Material"
    bl_description = ("Assign a material to the faces that have none "
                      "(changes your scene, Ctrl+Z to undo)")
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "material"

    obj_name: StringProperty(options={"HIDDEN"})   # empty = every object without material
    material: EnumProperty(name="Material", items=_assign_items)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        s = _settings(context)
        if self.obj_name:
            obj = bpy.data.objects.get(self.obj_name)
            targets = [obj] if obj is not None else []
        else:
            names = {n for n, _ in materials.nomat_list(s)}
            targets = [o for o in export_core.export_set(s, context) if o.name in names]
        if not targets:
            self.report({"WARNING"}, "No object without material")
            return {"CANCELLED"}

        if self.material == "__NEW__":
            if len(targets) == 1:
                base = naming.sanitize(targets[0].name)
                base = base[3:] if base.upper().startswith("SM_") else base
                mat = bpy.data.materials.new("M_" + (base or "Default"))
            else:
                mat = bpy.data.materials.get("M_Default") or bpy.data.materials.new("M_Default")
        else:
            mat = bpy.data.materials.get(self.material)
        if mat is None:
            return {"CANCELLED"}

        faces = sum(assign_missing_material(o, mat, s) for o in targets)
        _rescan(context)
        self.report({"INFO"}, f"'{mat.name}' -> {faces} faces on {len(targets)} object(s)")
        return {"FINISHED"}


class SHIPMESH_OT_fix_duplicates(Operator):
    bl_idname = "shipmesh.fix_duplicates"
    bl_label = "Fix .001 Duplicates"
    bl_description = "Uncheck 'Name.001' materials and remap them to 'Name' (export copy only)"
    bl_options = {"REGISTER"}

    def execute(self, context):
        settings = _settings(context)
        n = 0
        for e in settings.materials:
            base = bpy.data.materials.get(e.duplicate_of) if e.duplicate_of else None
            if base is not None and e.face_count > 0:
                e.include = False
                e.remap = base
                n += 1
        _rescan(context)
        self.report({"INFO"}, f"Remapped {n} duplicate material(s)")
        return {"FINISHED"}


class SHIPMESH_OT_new_fallback(Operator):
    bl_idname = "shipmesh.new_fallback"
    bl_label = "New FBX-only Material"
    bl_description = ("Create (or reuse) M_Default and give it to faces without material "
                      "only in the exported FBX")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = _settings(context)
        mat = bpy.data.materials.get("M_Default") or bpy.data.materials.new("M_Default")
        s.fallback_material = mat
        _rescan(context)
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

class SHIPMESH_OT_select_object(Operator):
    bl_idname = "shipmesh.select_object"
    bl_label = "Select Object"
    bl_description = "Select only this object (Object Mode)"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty()
    nomat_faces: BoolProperty(default=False, options={"HIDDEN"})

    @classmethod
    def description(cls, context, props):
        if props.nomat_faces:
            return ("Object Mode: select this object. "
                    "Edit Mode: select its faces that have no material")
        return "Select only this object (Object Mode)"

    def execute(self, context):
        obj = bpy.data.objects.get(self.name)
        if obj is None:
            return {"CANCELLED"}
        if self.nomat_faces and context.mode == "EDIT_MESH":
            if obj.mode == "EDIT":
                obj.update_from_editmode()
            domain, idx = checks.get_no_material_faces(checks.MeshData(obj.data), _settings(context), obj)
            if obj not in _in_edit_mode(context):
                bpy.ops.object.mode_set(mode="OBJECT")
                _select_objects(context, [obj])
                bpy.ops.object.mode_set(mode="EDIT")
            context.view_layer.objects.active = obj
            bm = bmesh.from_edit_mesh(obj.data)
            for el in (*bm.faces, *bm.edges, *bm.verts):
                el.select_set(False)
            bm.faces.ensure_lookup_table()
            for i in idx:
                bm.faces[int(i)].select_set(True)
            context.tool_settings.mesh_select_mode = (False, False, True)
            bm.select_mode = {"FACE"}
            bm.select_flush_mode()
            bmesh.update_edit_mesh(obj.data)
            return {"FINISHED"}
        _ensure_object_mode(context)
        _select_objects(context, [obj])
        return {"FINISHED"}


class SHIPMESH_OT_apply_names(Operator):
    bl_idname = "shipmesh.apply_names"
    bl_label = "Apply Names"
    bl_description = ("Rename the objects of the export set as shown in the preview "
                      "(changes your scene, Ctrl+Z to undo)")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = _settings(context)
        objs = export_core.export_set(s, context)
        plan = naming.plan_names(objs, s)
        blocked = [(o, p) for o, _, p in plan if p]
        n = naming.apply_names(plan, s.name_mesh_data)
        if s.name_mode == "BASE" and not s.file_name.strip() and s.name_base.strip():
            s.file_name = (s.name_prefix if s.name_prefix else "") + naming.sanitize(s.name_base)
        # keep remembered material choices: same set, new names
        s.scanned_key = export_core.target_key(objs)
        _rescan(context)
        if blocked:
            self.report({"WARNING"}, f"Renamed {n}, skipped {len(blocked)}: "
                        + "; ".join(f"{o.name}: {p}" for o, p in blocked))
        else:
            self.report({"INFO"}, f"Renamed {n} object(s)")
        return {"FINISHED"}


classes = (SHIPMESH_OT_scan, SHIPMESH_OT_rescan, SHIPMESH_OT_export, SHIPMESH_OT_export_file, SHIPMESH_OT_send_to_painter, SHIPMESH_OT_send_to_maya, SHIPMESH_OT_install_maya_link, SHIPMESH_OT_send_to_marmoset, SHIPMESH_OT_install_marmoset_link, SHIPMESH_OT_send_to_c4d, SHIPMESH_OT_install_c4d_link, SHIPMESH_OT_send_to_unreal, SHIPMESH_OT_install_unreal_link, SHIPMESH_OT_unreal_enable_python, SHIPMESH_OT_send_to_unity, SHIPMESH_OT_send_to_zbrush, SHIPMESH_OT_zbrush_receive, SHIPMESH_OT_link_receive, SHIPMESH_OT_copy_link_log,
           SHIPMESH_OT_install_painter_link, SHIPMESH_OT_open_folder, SHIPMESH_OT_restore_selection, SHIPMESH_OT_select_issue, SHIPMESH_OT_show_issues, SHIPMESH_OT_issue_info,
           SHIPMESH_OT_select_material, SHIPMESH_OT_replace_material,
           SHIPMESH_OT_fix_duplicates, SHIPMESH_OT_assign_material, SHIPMESH_OT_new_fallback, SHIPMESH_OT_select_object, SHIPMESH_OT_apply_names)
