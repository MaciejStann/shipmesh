import sys
import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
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

metal = bpy.data.materials.new("Metal")
bpy.ops.mesh.primitive_cube_add(); a = C.active_object; a.name = "SM_Asset_4"          # no slots
bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0)); b = C.active_object; b.name = "Half"
b.data.materials.append(metal); b.data.materials.append(None); b.data.materials.append(None)
b.data.polygons.foreach_set("material_index", np.array([0, 0, 0, 1, 1, 1], np.int32)); b.data.update()
bpy.ops.mesh.primitive_cube_add(location=(6, 0, 0)); c = C.active_object; c.name = "NoMat2"
for o in C.view_layer.objects: o.select_set(False)
bpy.ops.shipmesh.scan()
for it in S.issues:
    if it.check_id == "material_slots": print("  ", it.obj_name, it.severity, it.message)
draw_all(sfe.ui.classes, C, ok)

print("== 1. Assign existing material to object without slots")
bpy.ops.shipmesh.assign_material(obj_name="SM_Asset_4", material="Metal")
ok([s.material for s in a.material_slots] == [metal], "slot added with Metal")
ok(not any(i.check_id == "material_slots" and i.obj_name == "SM_Asset_4" for i in S.issues), "issue gone")

print("== 2. New material for empty-slot faces (only the used empty slot)")
bpy.ops.shipmesh.assign_material(obj_name="Half", material="__NEW__")
names = [s.material.name if s.material else None for s in b.material_slots]
ok(names == ["Metal", "M_Half", None], f"slots {names}")

print("== 3. Assign to all remaining objects without material")
bpy.ops.shipmesh.assign_material(obj_name="", material="__NEW__")
ok([s.material.name for s in c.material_slots] == ["M_NoMat2"], f"single remaining object -> M_NoMat2 {[s.material.name for s in c.material_slots]}")
ok(S.nomat_faces == 0 and not any(i.severity == "ERROR" for i in S.issues), "no faces without material left")
draw_all(sfe.ui.classes, C, ok)
sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
