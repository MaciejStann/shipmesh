import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty,
                       PointerProperty, StringProperty)
from bpy.types import PropertyGroup

from .checks import CHECKS


def _fallback_update(self, context):
    from . import export_core  # local import: avoid import cycle
    objs = export_core.export_set(self, context)
    if objs and self.scanned_key:
        export_core.scan(context, self, objs)


def _touch(self, context):
    self.touched = True


def _remap_poll(self, mat):
    return mat != self.material


class SHIPMESH_MaterialEntry(PropertyGroup):
    material: PointerProperty(type=bpy.types.Material)
    include: BoolProperty(name="Export", default=True, update=_touch,
                          description="Export this material. Unchecked = faces move to 'Remap to'")
    remap: PointerProperty(type=bpy.types.Material, name="Remap to", poll=_remap_poll, update=_touch,
                           description="Faces using the unchecked material get this one instead")
    touched: BoolProperty(default=False)
    face_count: IntProperty()
    users: StringProperty()  # object names with faces on this material, "\n" separated
    is_checker: BoolProperty()
    has_checker_nodes: BoolProperty()
    duplicate_of: StringProperty()


class SHIPMESH_ObjectRef(PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)


class SHIPMESH_Issue(PropertyGroup):
    severity: StringProperty()
    check_id: StringProperty()
    obj_name: StringProperty()
    message: StringProperty()
    can_select: BoolProperty()


def _make_check_toggles():
    ann = {cid: BoolProperty(name=c.label, description=c.description, default=c.default)
           for cid, c in CHECKS.items()}
    return type("SHIPMESH_CheckToggles", (PropertyGroup,), {"__annotations__": ann})


SHIPMESH_CheckToggles = _make_check_toggles()

QUAD_METHODS = [
    ("BEAUTY", "Beauty", "Split quads in a nice way"),
    ("FIXED", "Fixed", "Split along 1st and 3rd vertex"),
    ("FIXED_ALTERNATE", "Fixed Alternate", "Split along 2nd and 4th vertex"),
    ("SHORTEST_DIAGONAL", "Shortest Diagonal", "Split along the shortest diagonal"),
    ("LONGEST_DIAGONAL", "Longest Diagonal", "Split along the longest diagonal"),
]
NGON_METHODS = [
    ("BEAUTY", "Beauty", "Arrange new triangles evenly"),
    ("CLIP", "Clip", "Split n-gons with ear clipping"),
]
AXES = [("X", "X", ""), ("Y", "Y", ""), ("Z", "Z", ""),
        ("-X", "-X", ""), ("-Y", "-Y", ""), ("-Z", "-Z", "")]

# Target presets -> values of the "FBX Options" below
TARGET_PRESETS = {
    "UNREAL": dict(fbx_apply_scale_options="FBX_SCALE_UNITS", fbx_bake_space_transform=False,
                   fbx_axis_forward="-Z", fbx_axis_up="Y",
                   fbx_apply_unit_scale=True, fbx_use_space_transform=True, smoothing="FACE", bake_transform="SCALE", fbx_use_tspace=True),
    "UNITY": dict(fbx_apply_scale_options="FBX_SCALE_ALL", fbx_bake_space_transform=True,
                  fbx_axis_forward="-Z", fbx_axis_up="Y",
                  fbx_apply_unit_scale=True, fbx_use_space_transform=True, smoothing="FACE", bake_transform="SCALE", fbx_use_tspace=True),
    # Same FBX as ShipMesh Link's Send to Painter: a project made one way can reload a mesh
    # exported the other way ("preserve strokes" refuses a change of units/scale).
    "PAINTER": dict(fbx_apply_scale_options="FBX_SCALE_NONE", fbx_bake_space_transform=False,
                    fbx_axis_forward="-Z", fbx_axis_up="Y",
                    fbx_apply_unit_scale=True, fbx_use_space_transform=True, smoothing="FACE",
                    bake_transform="NONE", fbx_use_tspace=False),  # like Blender's own export: Painter compares object scales
    # Baking in Toolbag: same units as Painter, so low/high and the Painter project agree.
    "MARMOSET": dict(fbx_apply_scale_options="FBX_SCALE_NONE", fbx_bake_space_transform=False,
                     fbx_axis_forward="-Z", fbx_axis_up="Y",
                     fbx_apply_unit_scale=True, fbx_use_space_transform=True, smoothing="FACE", bake_transform="SCALE", fbx_use_tspace=True),
    # Same as Link > Send to Maya: true size in cm, scale 1 and no -90 X rotation on the objects.
    "MAYA": dict(fbx_apply_scale_options="FBX_SCALE_NONE", fbx_bake_space_transform=True,
                 fbx_axis_forward="-Z", fbx_axis_up="Y",
                 fbx_apply_unit_scale=True, fbx_use_space_transform=True, smoothing="FACE", bake_transform="SCALE", fbx_use_tspace=True),
    "GODOT": dict(fbx_apply_scale_options="FBX_SCALE_ALL", fbx_bake_space_transform=True,
                  fbx_axis_forward="-Z", fbx_axis_up="Y",
                  fbx_apply_unit_scale=True, fbx_use_space_transform=True, smoothing="FACE", bake_transform="SCALE", fbx_use_tspace=True),
    "GENERIC": dict(fbx_apply_scale_options="FBX_SCALE_NONE", fbx_bake_space_transform=False,
                    fbx_axis_forward="-Z", fbx_axis_up="Y",
                    fbx_apply_unit_scale=True, fbx_use_space_transform=True, smoothing="OFF", bake_transform="NONE", fbx_use_tspace=False),
}
_applying_preset = False


def _target_update(self, context):
    global _applying_preset
    values = TARGET_PRESETS.get(self.target)
    if not values:
        return
    _applying_preset = True
    try:
        for k, v in values.items():
            setattr(self, k, v)
    finally:
        _applying_preset = False


def _custom(self, context):
    """Any manual change of a preset-controlled option switches Target to Custom."""
    if not _applying_preset and self.target != "CUSTOM":
        self.target = "CUSTOM"


class SHIPMESH_Settings(PropertyGroup):
    # --- export: main -----------------------------------------------------
    export_mode: EnumProperty(name="Mode", default="SINGLE", items=[
        ("SINGLE", "One FBX", "All objects of the export set in one file"),
        ("PER_OBJECT", "Per object", "Every object in its own file - name each file in the list, "
                                     "empty = object name"),
        ("LOW_HIGH", "Low/High", "For baking: *_low parts to <name>_low.fbx (materials = texture sets), "
                                 "*_high parts to <name>_high.fbx. Parts pair up by name"),
    ])
    export_dir: StringProperty(name="Folder", subtype="DIR_PATH", default="//",
                               description="Export folder ('//' = next to the .blend)")
    file_name: StringProperty(name="File", default="",
                              description="FBX file name. Empty = active object name")
    target: EnumProperty(name="Target", default="PAINTER", update=_target_update, items=[
        ("UNREAL", "Unreal", "FBX Units Scale, Y up / -Z forward, face smoothing"),
        ("UNITY", "Unity", "FBX All scale + Apply Transform (no -90 X rotation)"),
        ("GODOT", "Godot", "Metres, Y up, transforms applied (scale 1, no -90 X rotation)"),
        ("MAYA", "Maya", "Same as Link > Send to Maya: true size in cm, scale 1, no -90 X rotation"),
        ("MARMOSET", "Marmoset Toolbag", "For baking: same units as Substance Painter"),
        ("PAINTER", "Substance Painter", "Same as Blender's own FBX export and Link > Send to Painter, so a "
                                         "Painter project can swap in this mesh with strokes kept"),
        ("GENERIC", "Generic", "Blender defaults"),
        ("CUSTOM", "Custom", "FBX Options changed by hand"),
    ])
    bake_transform: EnumProperty(name="Bake", default="NONE", items=[
        ("NONE", "Nothing", "Object transforms go to the FBX as they are"),
        ("SCALE", "Scale", "Bake scale into the mesh of the export copy (FBX gets scale 1)"),
        ("ROT_SCALE", "Rotation + Scale", "Bake rotation and scale into the export copy"),
    ], description="Apply transforms on the export copy only - your scene is not changed")
    to_origin: BoolProperty(
        name="Move to origin", default=False,
        description="One FBX: active object's origin goes to 0,0,0 (layout kept). "
                    "Per object: every object goes to 0,0,0")
    triangulate: BoolProperty(name="Triangulate", default=True,
                              description="Triangulate the export copy (your mesh is not touched)")
    quad_method: EnumProperty(name="Quads", items=QUAD_METHODS, default="SHORTEST_DIAGONAL")
    ngon_method: EnumProperty(name="N-gons", items=NGON_METHODS, default="BEAUTY")
    bypass_checker_nodes: BoolProperty(
        name="Disconnect checker nodes", default=True,
        description="Unplug checker textures inside exported materials during export, then plug them back")
    block_on_errors: BoolProperty(name="Block on errors", default=True,
                                  description="Do not export while there are errors (red)")

    # --- export: native FBX options --------------------------------------
    # Not part of the Target presets: scale depends on how the scene was modeled, not on the engine
    fbx_global_scale: FloatProperty(name="Scale", default=1.0, min=0.001, max=1000.0,
                                    soft_min=0.01, soft_max=100.0, precision=3,
                                    description="Export scale (e.g. 100 for a scene modeled 100x too small, "
                                                "0.01 for the opposite)")
    fbx_apply_scale_options: EnumProperty(name="Apply Scalings", default="FBX_SCALE_NONE", update=_custom,
                                          items=[
        ("FBX_SCALE_NONE", "All Local", "Custom scale and units scale to each object's transform"),
        ("FBX_SCALE_UNITS", "FBX Units Scale", "Units scale in FBX units, custom scale to transforms"),
        ("FBX_SCALE_CUSTOM", "FBX Custom Scale", "Custom scale in FBX units, units scale to transforms"),
        ("FBX_SCALE_ALL", "FBX All", "Both scales in FBX units"),
    ])
    fbx_axis_forward: EnumProperty(name="Forward", items=AXES, default="-Z", update=_custom)
    fbx_axis_up: EnumProperty(name="Up", items=AXES, default="Y", update=_custom)
    fbx_apply_unit_scale: BoolProperty(name="Apply Unit", default=True, update=_custom,
                                       description="Take the scene unit scale into account")
    fbx_use_space_transform: BoolProperty(name="Use Space Transform", default=True, update=_custom,
                                          description="Write the axis conversion into the FBX header")
    fbx_bake_space_transform: BoolProperty(name="Apply Transform", default=False, update=_custom,
                                           description="Bake the axis conversion into the data (Unity)")
    smoothing: EnumProperty(name="Smoothing", default="FACE", update=_custom, items=[
        ("OFF", "Normals Only", "Export only normals"),
        ("FACE", "Face", "Write face smoothing (recommended for Unreal)"),
        ("EDGE", "Edge", "Write edge smoothing"),
        ("SMOOTH_GROUP", "Smoothing Groups", "Write smoothing groups"),
    ])
    fbx_use_mesh_edges: BoolProperty(name="Loose Edges", default=False,
                                     description="Export loose edges as two-vertex polygons")
    fbx_use_tspace: BoolProperty(name="Tangent Space", default=False,
                                 description="Write tangents/binormals (needs Triangulate)")
    fbx_colors_type: EnumProperty(name="Vertex Colors", default="SRGB", items=[
        ("NONE", "None", "No vertex colors"),
        ("SRGB", "sRGB", "Vertex colors in sRGB"),
        ("LINEAR", "Linear", "Vertex colors in linear space"),
    ])
    fbx_prioritize_active_color: BoolProperty(name="Prioritize Active Color", default=False,
                                              description="Export the active color attribute first")
    fbx_use_custom_props: BoolProperty(name="Custom Properties", default=False,
                                       description="Export object custom properties")
    fbx_path_mode: EnumProperty(name="Path Mode", default="AUTO", items=[
        ("AUTO", "Auto", "Relative if inside the export folder, absolute otherwise"),
        ("ABSOLUTE", "Absolute", "Always absolute texture paths"),
        ("RELATIVE", "Relative", "Always relative texture paths"),
        ("MATCH", "Match", "Same paths as in Blender"),
        ("STRIP", "Strip Path", "File names only"),
        ("COPY", "Copy", "Copy textures next to the FBX"),
    ])
    fbx_embed_textures: BoolProperty(name="Embed Textures", default=False,
                                     description="Embed textures in the FBX (Path Mode = Copy)")

    # --- materials --------------------------------------------------------
    materials: CollectionProperty(type=SHIPMESH_MaterialEntry)
    max_materials: IntProperty(name="Max materials", default=0, min=0,
                               description="Error when an FBX file would contain more materials. 0 = no limit")
    fallback_material: PointerProperty(
        type=bpy.types.Material, name="FBX-only material", update=_fallback_update,
        description="Faces without material get this material only in the exported FBX. "
                    "Your scene is not changed")

    # --- names -------------------------------------------------------------
    name_prefix: StringProperty(name="Prefix", default="SM_",
                                description="Added in front of every name (skipped if already there)")
    name_mode: EnumProperty(name="Mode", default="KEEP", items=[
        ("KEEP", "Keep names", "Keep each name, clean it and add the prefix"),
        ("BASE", "Base + number", "Every object becomes Prefix + Base + _01, _02..."),
    ])
    name_base: StringProperty(name="Base", default="", description="Base name, e.g. Katana")
    name_digits: IntProperty(name="Digits", default=2, min=1, max=4)
    name_start: IntProperty(name="Start", default=1, min=0)
    name_clean: BoolProperty(name="Clean names", default=True,
                             description="Drop .001, replace spaces / special / Polish characters")
    name_mesh_data: BoolProperty(name="Rename mesh data too", default=True,
                                 description="Give mesh data the object's name (if not shared)")

    # --- checks -------------------------------------------------------------
    checks: PointerProperty(type=SHIPMESH_CheckToggles)
    issues: CollectionProperty(type=SHIPMESH_Issue)
    max_tris: IntProperty(name="Max tris / object", default=0, min=0,
                          description="Triangle budget per object. 0 = off")
    uv_overlap_resolution: IntProperty(name="UV overlap res", default=512, min=64, max=4096,
                                       description="Grid used to detect UV overlaps")
    ui_tab: EnumProperty(
        name="Section", default="CHECK",
        items=[("CHECK", "Check", "Scan, materials, issues and names", "VIEWZOOM", 0),
               ("EXPORT", "Export", "FBX export", "EXPORT", 1),
               ("LINK", "Link", "Substance Painter, Maya, ZBrush", "LINKED", 2)])
    show_info: BoolProperty(name="Show info", default=True, description="Show blue info lines")

    # --- export set + scan state --------------------------------------------
    targets: CollectionProperty(type=SHIPMESH_ObjectRef)
    choices_json: StringProperty()  # remembered material choices per export set
    scanned_key: StringProperty()
    scanned_tris: IntProperty()
    scanned_objects: IntProperty()
    nomat_faces: IntProperty()       # faces without material in the export set
    nomat_objects: StringProperty()  # "name\tfaces" lines, see materials.nomat_list()

    # --- ShipMesh Link ------------------------------------------------------
    link_auto_receive: BoolProperty(
        name="Auto-receive", default=True,
        description="Apply textures sent from Painter as soon as they arrive")
    zb_send: EnumProperty(
        name="Send to ZBrush", options={"ENUM_FLAG"}, default={"uv", "groups", "polypaint"},
        description="What goes to ZBrush with the mesh",
        items=[("uv", "UVs", "UV map"), ("groups", "Polygroups", "Materials become polygroups"),
               ("polypaint", "Polypaint", "The active colour attribute becomes polypaint")])
    zb_take: EnumProperty(
        name="Take from ZBrush", options={"ENUM_FLAG"}, default={"uv", "groups", "polypaint", "maps"},
        description="What is taken from a GoZ send, besides the mesh",
        items=[("uv", "UVs", "UV map"), ("groups", "Polygroups", "Polygroups become materials"),
               ("polypaint", "Polypaint", "Polypaint becomes a colour attribute"),
               ("maps", "Maps", "Texture / normal / displacement maps made in ZBrush")])
    maya_send: EnumProperty(
        name="Send to Maya", options={"ENUM_FLAG"}, default={"materials", "rig"},
        description="What goes to Maya with the mesh and UVs",
        items=[("materials", "Materials", "Materials with their texture paths"),
               ("rig", "Rig", "Armature, skin weights and shape keys"),
               ("anim", "Animation", "Baked animation")])
    maya_take: EnumProperty(
        name="Take from Maya", options={"ENUM_FLAG"}, default={"mesh", "materials", "rig", "anim"},
        description="What is taken from a Maya send (only what Maya sent can be taken)",
        items=[("mesh", "Mesh", "Geometry and UVs"), ("materials", "Materials", "Replace same-named materials"),
               ("rig", "Rig", "Armatures, skinning, parenting"), ("anim", "Animation", "Actions")])
    maya_units: EnumProperty(
        name="Size in Maya", default="REAL",
        description="How Blender metres become Maya units (the way back is the reverse)",
        items=[("REAL", "Real size", "1 m in Blender = 100 cm in Maya (true size, what game engines expect)"),
               ("UNIT", "1 unit = 1 unit", "1 Blender unit = 1 Maya unit (cm): the model looks 100x smaller "
                                          "in Maya than real size")])
    ue_project: StringProperty(
        name="Unreal project", subtype="FILE_PATH",
        description="The .uproject that opens when Unreal is closed. Empty = ShipMesh's own empty project "
                    "(Documents/Unreal Projects/ShipMesh_Link, made on first use)")
    unity_project: StringProperty(
        name="Unity project", subtype="DIR_PATH",
        description="Unity project folder to send to. Empty = ShipMesh's own empty project "
                    "(Documents/Unity Projects/ShipMesh_Link, made on first use)")
    maya_auto_receive: BoolProperty(
        name="Auto-receive", default=True, description="Bring in what Maya sends as soon as it arrives")
    zb_script: EnumProperty(
        name="ZBrush import", default="SHIPMESH",
        description="Script ZBrush runs to take in what Blender sends",
        items=[("SHIPMESH", "ShipMesh", "Same name replaces that SubTool in the tool you are in, a new name "
                                        "becomes a new SubTool; never switches tools. Needs a compiled "
                                        "ShipMesh_Import.zsc - without it the GoB script is used"),
               ("GOB", "GoB script", "GoB's import script (as in 0.15 and earlier)")])
    zb_auto_receive: BoolProperty(
        name="Auto-receive", default=True,
        description="Bring in what ZBrush sends with its GoZ button as soon as it arrives")
    link_triangulate: BoolProperty(
        name="Triangulate for Painter", default=True,
        description="Triangulate the low poly sent to Painter (the FBX copy only, your mesh stays as it is), "
                    "so Painter bakes and paints on the same triangles the game engine will get")


class SHIPMESH_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    painter_exe: StringProperty(
        name="Painter", subtype="FILE_PATH",
        description="Adobe Substance 3D Painter executable. Empty = default install location")
    quick_painter: BoolProperty(name="Painter", default=True,
                                description="Send / receive buttons for Substance Painter in Blender's top bar")
    quick_zbrush: BoolProperty(name="ZBrush", default=True,
                               description="Send / receive buttons for ZBrush in Blender's top bar")
    quick_maya: BoolProperty(name="Maya", default=False,
                             description="Send / receive buttons for Maya in Blender's top bar")
    marmoset_exe: StringProperty(
        name="Marmoset Toolbag", subtype="FILE_PATH",
        description="Marmoset Toolbag 5 executable (toolbag.exe). Empty = default install location")
    c4d_exe: StringProperty(
        name="Cinema 4D", subtype="FILE_PATH",
        description="Cinema 4D executable. Empty = the newest installed version")
    quick_c4d: BoolProperty(name="C4D", default=True,
                            description="Send button for Cinema 4D in Blender's top bar (shown when C4D is installed)")
    quick_marmoset: BoolProperty(name="Marmoset", default=True,
                                 description="Send button for Marmoset Toolbag in Blender's top bar "
                                             "(shown when Toolbag is installed)")

    def draw(self, context):
        self.layout.prop(self, "painter_exe")
        self.layout.prop(self, "marmoset_exe")
        self.layout.prop(self, "c4d_exe")
        draw_quick_toggles(self.layout, self)


QUICK_APPS = ("painter", "zbrush", "maya", "marmoset", "c4d")


def draw_quick_toggles(layout, prefs):
    row = layout.row(heading="Top bar")
    for app in QUICK_APPS:
        row.prop(prefs, "quick_" + app, toggle=True)


def preferences(context):
    addon = context.preferences.addons.get(__package__)
    return addon.preferences if addon else None


classes = (SHIPMESH_MaterialEntry, SHIPMESH_ObjectRef, SHIPMESH_Issue, SHIPMESH_CheckToggles, SHIPMESH_Settings,
           SHIPMESH_Preferences)
