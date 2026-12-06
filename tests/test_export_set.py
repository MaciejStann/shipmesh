import os, sys, tempfile
import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from fakeui import draw_all
C = bpy.context; S = C.scene.sfe
OUT = tempfile.mkdtemp(); S.export_dir = OUT
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

mat = bpy.data.materials.new("Metal")
cubes = []
for i in range(3):
    bpy.ops.mesh.primitive_cube_add(location=(i * 3, 0, 0)); c = C.active_object
    c.data.materials.append(mat); cubes.append(c)
bpy.ops.mesh.primitive_cube_add(location=(0, 4, 0)); hidden = C.active_object; hidden.name = "Hidden"
hidden.hide_set(True)
bpy.ops.mesh.primitive_cube_add(location=(0, -4, 0)); ucx = C.active_object; ucx.name = "UCX_Cube_01"
for o in C.view_layer.objects: o.select_set(False)

print("== 1. Nothing selected, fresh file: draw + Export without Scan")
draw_all(sfe.ui.classes, C, ok)
ok(bpy.ops.shipmesh.export.poll(), "Export button active with nothing selected")
S.file_name = "all"
res = bpy.ops.shipmesh.export()
got = set(sfe.export_core.export_set(S, C))
ok(res == {"FINISHED"} and got == set(cubes), f"exported all visible meshes: {sorted(o.name for o in got)}")
ok(set(C.selected_objects) == set(cubes), "and they are selected in the viewport")

print("== 2. Nothing selected, set exists -> Scan takes all visible meshes (fresh) + selects them")
for o in C.view_layer.objects: o.select_set(False)
cubes[0].select_set(True); C.view_layer.objects.active = cubes[0]
bpy.ops.shipmesh.scan()                      # set = 1 cube
for o in C.view_layer.objects: o.select_set(False)
bpy.ops.shipmesh.scan()
vis = set(sfe.export_core.visible_meshes(C))
ok(set(sfe.export_core.export_set(S, C)) == vis and len(vis) > 1, "all visible meshes, not the old 1-object set")
ok(set(C.selected_objects) == vis, "set selected in viewport")
draw_all(sfe.ui.classes, C, ok)
sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
