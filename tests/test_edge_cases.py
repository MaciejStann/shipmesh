import importlib
import os
import sys
import tempfile
import time

import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
import bmesh  # noqa
import numpy as np

bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
C = bpy.context
S = C.scene.sfe
OUT = tempfile.mkdtemp()
S.export_dir = OUT
FAIL = []


def ok(cond, msg):
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        FAIL.append(msg)


def select(*objs):
    for o in C.view_layer.objects:
        o.select_set(o in objs)
    C.view_layer.objects.active = objs[0]


def reimport(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    return new


mat = bpy.data.materials.new("Steel")
mat2 = bpy.data.materials.new("Leather")

print("== A. Mirror modifier + parent + object-linked material + long name")
bpy.ops.mesh.primitive_cube_add(size=1, location=(1, 0, 0))
half = C.active_object
long_name = "SM_" + "VeryLongAssetName_" * 3 + "Handle"   # 60 chars
half.name = long_name
half.modifiers.new("Mirror", "MIRROR")
half.data.materials.append(mat)
half.material_slots[0].link = "OBJECT"
half.material_slots[0].material = mat2           # object-level override
bpy.ops.object.empty_add(location=(0, 0, 3))
parent = C.active_object
half.parent = parent
half.matrix_parent_inverse = parent.matrix_world.inverted()
parent.location = (0, 0, 5)                      # move parent after parenting
C.view_layer.update()
world_before = half.matrix_world.translation.copy()

select(half)
S.file_name = "edge_a"
bpy.ops.shipmesh.scan()
res = bpy.ops.shipmesh.export()
ok(res == {"FINISHED"}, "export with modifier/parent/obj-material")
ok(half.name == long_name, f"long name restored ({len(long_name)} chars)")
new = reimport(os.path.join(OUT, "edge_a.fbx"))
o = new[0]
ok(len(o.data.vertices) == 16 or len(o.data.vertices) == 12, f"mirror applied (verts={len(o.data.vertices)})")
ok(o.material_slots[0].material.name.startswith("Leather"), "object-linked material exported")
C.view_layer.update()
ok((o.matrix_world.translation - world_before).length < 1e-3,
   f"world position kept {tuple(round(v, 3) for v in o.matrix_world.translation)} vs {tuple(round(v,3) for v in world_before)}")
ok(o.name.startswith(long_name[:50]), f"name in FBX: {o.name}")
for x in new:
    bpy.data.objects.remove(x)

print("== B. Export while in Edit Mode, with unsynced edit")
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 5, 0))
cube = C.active_object
cube.name = "EditCube"
cube.data.materials.append(mat)
select(cube)
bpy.ops.object.mode_set(mode="EDIT")
bm = bmesh.from_edit_mesh(cube.data)
bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
bmesh.update_edit_mesh(cube.data)
S.file_name = "edge_b"
bpy.ops.shipmesh.scan()
res = bpy.ops.shipmesh.export()
ok(res == {"FINISHED"}, "export from edit mode")
ok(cube.mode == "EDIT", "back in edit mode")
bpy.ops.object.mode_set(mode="OBJECT")
new = reimport(os.path.join(OUT, "edge_b.fbx"))
ok(len(new[0].data.polygons) == 48, f"unsynced edit included (tris={len(new[0].data.polygons)})")
for x in new:
    bpy.data.objects.remove(x)

print("== C. Performance on a heavy mesh")
bpy.ops.mesh.primitive_uv_sphere_add(segments=256, ring_count=256)
sph = C.active_object
sph.name = "Heavy"
sph.data.materials.append(mat)
sph.modifiers.new("Sub", "SUBSURF").levels = 1
select(sph)
S.bake_transform = "NONE"
_ev = sph.evaluated_get(C.evaluated_depsgraph_get())
_ev.to_mesh()  # warm-up: forces CPU subdivision once (lazy in Blender 4+/5)
_ev.to_mesh_clear()
t = time.time()
bpy.ops.shipmesh.scan()
dt = time.time() - t
print(f"   scan {S.scanned_tris:,} tris: {dt:.2f}s")
ok(dt < 3, "scan under 3 s")
for it in S.issues:
    print(f"   [{it.severity}] {it.message}")
t = time.time()
S.file_name = "edge_c"
bpy.ops.shipmesh.scan()
res = bpy.ops.shipmesh.export()
print(f"   export: {time.time() - t:.2f}s")
ok(res == {"FINISHED"}, "heavy export")

print("== D. Unity target + no triangulate")
select(cube)
S.target = "UNITY"
S.triangulate = False
S.file_name = "edge_d"
bpy.ops.shipmesh.scan()
res = bpy.ops.shipmesh.export()
ok(res == {"FINISHED"}, "unity export")
new = reimport(os.path.join(OUT, "edge_d.fbx"))
ok(any(p.loop_total == 4 for p in new[0].data.polygons), "quads kept when triangulate off")
for x in new:
    bpy.data.objects.remove(x)

print("== E. Reload module")
sfe.unregister()
importlib.reload(sfe)
sfe.register()
ok(hasattr(C.scene, "sfe"), "re-registered after reload")
sfe.unregister()

print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
