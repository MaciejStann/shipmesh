import sys
import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
import bmesh  # noqa
import numpy as np
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from fakeui import draw_all
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

metal = bpy.data.materials.new("Metal"); wood = bpy.data.materials.new("Wood")
bpy.ops.mesh.primitive_cube_add(); a = C.active_object; a.name = "SM_Blade"
bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0)); b = C.active_object; b.name = "SM_Saya"
b.data.materials.append(metal); b.data.materials.append(None)
b.data.polygons.foreach_set("material_index", np.array([0, 0, 0, 0, 1, 1], np.int32)); b.data.update()
bpy.ops.mesh.primitive_cube_add(location=(6, 0, 0)); c = C.active_object; c.name = "SM_Tsuba"
bpy.ops.mesh.primitive_cube_add(location=(9, 0, 0)); d = C.active_object; d.name = "SM_Ok"
d.data.materials.append(wood)
for o in C.view_layer.objects: o.select_set(False)
bpy.ops.shipmesh.scan()
print("   nomat:", sfe.materials.nomat_list(S))
ok(sfe.materials.nomat_list(S) == [("SM_Blade", 6), ("SM_Saya", 2), ("SM_Tsuba", 6)], "list with face counts")
draw_all(sfe.ui.classes, C, ok)

print("== select object / faces")
bpy.ops.shipmesh.select_object(name="SM_Saya", nomat_faces=True)
ok(set(C.selected_objects) == {b} and C.mode == "OBJECT", "object mode: selects object")
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.shipmesh.select_object(name="SM_Saya", nomat_faces=True)
bm = bmesh.from_edit_mesh(b.data)
ok(sum(f.select for f in bm.faces) == 2, "edit mode: 2 faces without material selected")
bpy.ops.object.mode_set(mode="OBJECT")

print("== separate materials, then the same for the rest")
bpy.ops.shipmesh.assign_material(obj_name="SM_Blade", material="Metal")
bpy.ops.shipmesh.assign_material(obj_name="SM_Saya", material="Wood")
ok([s.material.name for s in b.material_slots] == ["Metal", "Wood"], "Saya empty slot -> Wood")
ok(sfe.materials.nomat_list(S) == [("SM_Tsuba", 6)], f"only Tsuba left {sfe.materials.nomat_list(S)}")
bpy.ops.shipmesh.assign_material(obj_name="", material="Metal")
ok(not sfe.materials.nomat_list(S), "all assigned")
draw_all(sfe.ui.classes, C, ok)
sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
