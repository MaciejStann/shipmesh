bl_info = {
    "name": "ShipMesh",
    "author": "Maciej Stankiewicz",
    "version": (0, 6, 2),
    "blender": (3, 6, 0),
    "location": "3D Viewport > Sidebar (N) > ShipMesh",
    "description": "Check & export game assets: material review, mesh/UV checks, naming, FBX export",
    "doc_url": "https://github.com/MaciejStann/shipmesh",
    "tracker_url": "https://github.com/MaciejStann/shipmesh/issues",
    "category": "Import-Export",
}

if "bpy" in locals():
    import importlib
    for _m in (checks, materials, naming, export_core, props, operators, ui):  # noqa: F821
        importlib.reload(_m)

import bpy

from . import checks, materials, naming, export_core, props, operators, ui

_classes = props.classes + operators.classes + ui.classes


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.sfe = bpy.props.PointerProperty(type=props.SHIPMESH_Settings)


def unregister():
    del bpy.types.Scene.sfe
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
