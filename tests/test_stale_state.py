"""Stale state like after updating from 0.1: material list present, export set empty."""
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

I = bpy.data.materials.new("I"); II = bpy.data.materials.new("II"); III = bpy.data.materials.new("III")
cubes = []
for i in range(5):
    bpy.ops.mesh.primitive_cube_add(location=(i * 3, 0, 0)); o = C.active_object
    for m in (I, II, III): o.data.materials.append(m)
    o.data.polygons.foreach_set("material_index", np.array([0, 0, 0, 1, 1, 1] if i == 0 else [1] * 6, np.int32))
    o.data.update(); cubes.append(o)
for o in C.view_layer.objects: o.select_set(False)
bpy.ops.shipmesh.scan()
S.targets.clear()                       # simulate the 0.1 -> 0.4 update state
idx = next(i for i, e in enumerate(S.materials) if e.name == "I")
draw_all(sfe.ui.classes, C, ok)

print("== stale list: arrow on 'I' in Object Mode")
res = bpy.ops.shipmesh.select_material(index=idx)
ok(res == {"FINISHED"} and set(C.selected_objects) == {cubes[0]},
   f"selected {sorted(o.name for o in C.selected_objects)}")
ok(len(sfe.export_core.export_set(S, C)) == 5, "export set rebuilt")

print("== object outside the set still found")
for o in C.view_layer.objects: o.select_set(o == cubes[1])
bpy.ops.shipmesh.scan()                      # set = Cube.001 only (no 'I' faces)
I_idx = next((i for i, e in enumerate(S.materials) if e.name == "I"), None)
ok(I_idx is not None, "I listed (slot only, unused)")
res = bpy.ops.shipmesh.select_material(index=I_idx)
ok(res == {"FINISHED"} and set(C.selected_objects) == {cubes[1]}, "unused: selects set object with the slot")
sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
