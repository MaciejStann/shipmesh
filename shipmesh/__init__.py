bl_info = {
    "name": "ShipMesh",
    "author": "Maciej Stankiewicz",
    "version": (0, 23, 0),
    "blender": (3, 6, 0),
    "location": "3D Viewport > Sidebar (N) > ShipMesh",
    "description": "Check & export game assets: material review, mesh/UV checks, naming, FBX export",
    "doc_url": "https://github.com/MaciejStann/shipmesh",
    "tracker_url": "https://github.com/MaciejStann/shipmesh/issues",
    "category": "Import-Export",
}

if "bpy" in locals():
    import importlib
    for _m in (checks, materials, naming, export_core, link, link_textures, goz, zbrush_link, fbx_merge, link_maya,  # noqa: F821
               link_blender, link_marmoset, link_c4d, link_unreal, link_unity,
               props, operators, ui):
        importlib.reload(_m)

import bpy

from . import (checks, materials, naming, export_core, link, link_textures, goz, zbrush_link, fbx_merge, link_maya,
               link_blender, link_marmoset, link_c4d, link_unreal, link_unity,
               props, operators, ui)

_classes = props.classes + operators.classes + ui.classes


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.sfe = bpy.props.PointerProperty(type=props.SHIPMESH_Settings)
    # Stored on the object, so it survives rescans and renames
    bpy.types.Object.shipmesh_fbx_name = bpy.props.StringProperty(
        name="FBX file", description="File name for 'FBX per object'. Empty = object name")
    ui.register_quick_bar()
    link_blender.start()


def unregister():
    link_blender.stop()
    ui.unregister_quick_bar()
    del bpy.types.Object.shipmesh_fbx_name
    del bpy.types.Scene.sfe
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
