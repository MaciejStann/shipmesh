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

I = bpy.data.materials.new("I"); II = bpy.data.materials.new("II")
objs = []
for i in range(3):
    bpy.ops.mesh.primitive_cube_add(location=(i * 3, 0, 0)); o = C.active_object
    o.data.materials.append(I); o.data.materials.append(II)
    o.data.polygons.foreach_set("material_index", np.array([0, 0, 0, 1, 1, 1] if i < 2 else [1] * 6, np.int32))
    o.data.update(); objs.append(o)
a, b, c = objs   # a, b use I and II; c only II
for o in C.view_layer.objects: o.select_set(False)
bpy.ops.shipmesh.scan()   # nothing selected -> all visible meshes
idx = {e.name: i for i, e in enumerate(S.materials)}

print("== 1. Object Mode, nothing selected")
for o in C.view_layer.objects: o.select_set(False)
bpy.ops.shipmesh.select_material(index=idx["I"])
ok(C.mode == "OBJECT" and set(C.selected_objects) == {a, b}, f"objects with I: {sorted(o.name for o in C.selected_objects)}")

print("== 2. Object Mode, shift = extend")
for o in C.view_layer.objects: o.select_set(o == c)
bpy.ops.shipmesh.select_material(index=idx["I"], extend=True)
ok(set(C.selected_objects) == {a, b, c}, "extend keeps c selected")

print("== 3. Edit Mode on c only -> material I: a,b enter Edit Mode, faces selected")
for o in C.view_layer.objects: o.select_set(o == c)
C.view_layer.objects.active = c
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.shipmesh.select_material(index=idx["I"])
inmode = set(C.objects_in_mode)
ok(C.mode == "EDIT_MESH" and inmode == {a, b}, f"in edit: {sorted(o.name for o in inmode)}")
sel = {o.name: sum(f.select for f in bmesh.from_edit_mesh(o.data).faces) for o in inmode}
ok(sel == {a.name: 3, b.name: 3}, f"3 faces each {sel}")

print("== 4. Edit Mode, material II (c joins), replace selection")
bpy.ops.shipmesh.select_material(index=idx["II"])
inmode = set(C.objects_in_mode)
sel = {o.name: sum(f.select for f in bmesh.from_edit_mesh(o.data).faces) for o in inmode}
ok(inmode == {a, b, c} and sel == {a.name: 3, b.name: 3, c.name: 6}, f"II faces {sel}")

print("== 5. Edit Mode, shift: add I to II selection")
bpy.ops.shipmesh.select_material(index=idx["I"], extend=True)
sel = {o.name: sum(f.select for f in bmesh.from_edit_mesh(o.data).faces) for o in C.objects_in_mode}
ok(sel == {a.name: 6, b.name: 6, c.name: 6}, f"extended {sel}")
bpy.ops.object.mode_set(mode="OBJECT")

print("== 6. Panels")
draw_all(sfe.ui.classes, C, ok)
sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
