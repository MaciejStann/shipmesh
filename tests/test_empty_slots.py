import os, sys, tempfile
import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
import numpy as np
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

def op(fn, **kw):
    try: return fn(**kw)
    except RuntimeError as ex:
        print("   (op error)", str(ex).splitlines()[0]); return {"CANCELLED"}

def reimport(path):
    before = set(bpy.data.objects); bpy.ops.import_scene.fbx(filepath=path)
    return [o for o in bpy.data.objects if o not in before]

def sel(*objs):
    for x in C.view_layer.objects: x.select_set(x in objs)
    C.view_layer.objects.active = objs[0]

metal = bpy.data.materials.new("Metal")
bpy.ops.mesh.primitive_cube_add(); a = C.active_object; a.name = "NoMat"
bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0)); b = C.active_object; b.name = "HalfEmpty"
b.data.materials.append(metal); b.data.materials.append(None)
b.data.polygons.foreach_set("material_index", np.array([0, 0, 0, 1, 1, 1], np.int32)); b.data.update()

print("== 1. No fallback")
sel(a, b); bpy.ops.shipmesh.scan()
iss = {(i.obj_name, i.severity) for i in S.issues if i.check_id == "material_slots"}
print("  ", [(i.obj_name, i.severity, i.message) for i in S.issues if i.check_id == "material_slots"])
ok(("NoMat", "WARNING") in iss, "no material at all -> warning")
ok(("HalfEmpty", "ERROR") in iss, "faces on empty slot -> error")
S.file_name = "x"
ok(op(bpy.ops.shipmesh.export) == {"CANCELLED"}, "export blocked")
ok(S.nomat_faces == 9, f"9 faces without material counted ({S.nomat_faces})")
draw_all(sfe.ui.classes, C, ok)

print("== 2. Select faces without material")
li = next(i for i, it in enumerate(S.issues) if it.check_id == "material_slots" and it.obj_name == "HalfEmpty")
bpy.ops.shipmesh.select_issue(index=li)
import bmesh
bm = bmesh.from_edit_mesh(b.data)
ok(sum(f.select for f in bm.faces) == 3, "3 empty-slot faces selected")
bpy.ops.object.mode_set(mode="OBJECT")

print("== 3. With fallback (New M_Default)")
sel(a, b)
bpy.ops.shipmesh.new_fallback()
ok(S.fallback_material and S.fallback_material.name == "M_Default", "M_Default created + set")
ok(not any(i.severity == "ERROR" for i in S.issues), "errors gone after setting fallback (auto rescan)")
ok([m.name for m in sfe.materials.final_materials(S)] == ["M_Default", "Metal"], "In FBX counts fallback")
res = op(bpy.ops.shipmesh.export)
new = reimport(os.path.join(OUT, "x.fbx"))
strip = lambda n: n.split(".")[0]
got = {strip(o.name): sorted(strip(s.material.name) for s in o.material_slots) for o in new}
print("  ", got)
ok(res == {"FINISHED"} and got == {"NoMat": ["M_Default"], "HalfEmpty": ["M_Default", "Metal"]},
   "fallback applied in FBX, Metal faces kept")
ho = next(o for o in new if strip(o.name) == "HalfEmpty")
mats = [strip(s.material.name) for s in ho.material_slots]
counts = {}
for p in ho.data.polygons:
    counts[mats[p.material_index]] = counts.get(mats[p.material_index], 0) + 1
ok(counts == {"Metal": 6, "M_Default": 6}, f"triangles split 6/6 {counts}")
ok([s.material for s in b.material_slots] == [metal, None], "scene slots untouched")

print("== 4. Per object max with fallback")
S.max_materials = 1; S.export_mode = "PER_OBJECT"; bpy.ops.shipmesh.rescan()
ok(any(i.obj_name == "HalfEmpty" and "> limit 1" in i.message for i in S.issues), "HalfEmpty over per-file limit")
ok(not any(i.obj_name == "NoMat" and "> limit" in i.message for i in S.issues), "NoMat fine (1 material)")
sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
