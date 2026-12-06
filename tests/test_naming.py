import os
import sys
import tempfile

import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
from mathutils import Vector

bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from fakeui import draw_all

C = bpy.context
S = C.scene.sfe
OUT = tempfile.mkdtemp()
S.export_dir = OUT
FAIL = []


def ok(cond, msg):
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        FAIL.append(msg)


def op(fn, **kw):
    try:
        return fn(**kw)
    except RuntimeError as ex:
        print("   (op error)", str(ex).splitlines()[0])
        return {"CANCELLED"}


def select(*objs):
    for o in C.view_layer.objects:
        o.select_set(o in objs)
    C.view_layer.objects.active = objs[0]


def reimport(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=path)
    return [o for o in bpy.data.objects if o not in before]


def cleanup(objs):
    for o in objs:
        bpy.data.objects.remove(o)


metal = bpy.data.materials.new("Metal")
wood = bpy.data.materials.new("Wood")
checker = bpy.data.materials.new("UV_Checker")

cubes = []
for i in range(5):
    bpy.ops.mesh.primitive_cube_add(size=1, location=(i * 2, 0, 0))
    c = C.active_object
    c.data.materials.append(metal if i % 2 == 0 else wood)
    cubes.append(c)
print("names:", [c.name for c in cubes])
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 5, 0))
ucx = C.active_object
ucx.name = "UCX_Cube_01"
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, -5, 0))
outsider = C.active_object
outsider.name = "SM_Katana_03"

print("== 1. Names: Keep + clean")
select(*cubes, ucx)
bpy.ops.shipmesh.scan()
# a manual material choice that must survive renaming
e = next(e for e in S.materials if e.name == "Wood")
e.include = False
e.remap = metal
plan = sfe.naming.plan_names(sfe.export_core.export_set(S, C), S)
print("   plan:", [(o.name, n, p) for o, n, p in plan])
bpy.ops.shipmesh.apply_names()
names = sorted(o.name for o in cubes)
ok(names == ["SM_Cube_01", "SM_Cube_02", "SM_Cube_03", "SM_Cube_04", "SM_Cube_05"], f"keep mode: {names}")
ok(ucx.name == "UCX_Cube_01", "UCX collision untouched")
ok(all(c.data.name == c.name for c in cubes), "mesh data renamed")
e = next(e for e in S.materials if e.name == "Wood")
ok(not e.include and e.remap == metal, "material choice survived renaming")

print("== 2. Names: Base + number, conflict, Polish chars")
S.name_mode = "BASE"
S.name_base = "Katana"
plan = sfe.naming.plan_names(sfe.export_core.export_set(S, C), S)
blocked = [(o.name, n, p) for o, n, p in plan if p]
ok(len(blocked) == 1 and blocked[0][1] == "SM_Katana_03", f"conflict detected: {blocked}")
op(bpy.ops.shipmesh.apply_names)
names = sorted(o.name for o in cubes)
ok("SM_Katana_01" in names and "SM_Katana_03" not in names, f"base mode applied, conflict skipped: {names}")
ok(outsider.name == "SM_Katana_03", "object outside the set untouched")
ok(S.file_name == "SM_Katana", f"file name set from base: {S.file_name!r}")
ok(sfe.naming.sanitize("Miecz Żelazny.001") == "Miecz_Zelazny", "Polish chars + suffix cleaned")

print("== 3. Select objects by material (Object Mode), export still uses the set")
S.name_mode = "KEEP"
select(*cubes)
bpy.ops.shipmesh.scan()
mi = next(i for i, e in enumerate(S.materials) if e.name == "Metal")
bpy.ops.shipmesh.select_material(index=mi)
sel = set(C.selected_objects)
ok(C.mode == "OBJECT" and sel and all(any(s.material == metal for s in o.material_slots) for o in sel),
   f"selected {len(sel)} Metal objects in Object Mode")
S.file_name = "set_test"
res = op(bpy.ops.shipmesh.export)
new = reimport(os.path.join(OUT, "set_test.fbx"))
ok(res == {"FINISHED"} and len(new) == 5, f"export used the whole set ({len(new)} objects)")
cleanup(new)
bpy.ops.shipmesh.restore_selection()
ok(set(C.selected_objects) == set(cubes), "Select Export Set restores selection")

print("== 4. Replace material via icon")
wi = next(i for i, e in enumerate(S.materials) if e.name == "Wood")
bpy.ops.shipmesh.replace_material(index=wi, new_material="UV_Checker")
ok(all(s.material != wood for o in cubes for s in o.material_slots), "Wood replaced in scene")
ok([e.name for e in S.materials] == ["Metal", "UV_Checker"], f"list refreshed: {[e.name for e in S.materials]}")
ok(any(i.check_id == "material_slots" and i.message == "Only checker material" for i in S.issues)
   and sfe.materials.nomat_list(S), "checker-only objects listed as without material")
ci = next(i for i, e in enumerate(S.materials) if e.name == "UV_Checker")
bpy.ops.shipmesh.replace_material(index=ci, new_material="Wood")

print("== 5. Inline material rename keeps choices")
e = next(e for e in S.materials if e.name == "Wood")
e.include = False
e.remap = metal
wood.name = "M_Wood"
bpy.ops.shipmesh.rescan()
e = next(e for e in S.materials if e.material == wood)
ok(not e.include and e.remap == metal, "choice kept after material rename")
e.include = True

print("== 6. FBX per object + move to origin")
S.export_mode = "PER_OBJECT"
S.to_origin = True
res = op(bpy.ops.shipmesh.export)
files = sorted(f for f in os.listdir(OUT) if f.startswith("SM_"))
ok(res == {"FINISHED"} and len(files) == 5, f"5 files: {files}")
new = reimport(os.path.join(OUT, files[-1]))
ok(len(new) == 1 and new[0].matrix_world.translation.length < 1e-4,
   f"object at origin {tuple(round(v, 4) for v in new[0].matrix_world.translation)}")
cleanup(new)
S.export_mode = "SINGLE"
S.to_origin = False

print("== 7. Bake negative scale -> normals still point out, size kept")
bpy.ops.mesh.primitive_cube_add(size=2)
neg = C.active_object
neg.name = "SM_Mirrored"
neg.data.materials.append(metal)
neg.scale = (-1, 2, 1)
select(neg)
S.bake_transform = "SCALE"
S.target = "GENERIC"
S.file_name = "neg"
bpy.ops.shipmesh.scan()
res = op(bpy.ops.shipmesh.export)
new = reimport(os.path.join(OUT, "neg.fbx"))
o = new[0]
C.view_layer.update()
mw = o.matrix_world
pts = [mw @ v.co for v in o.data.vertices]
ctr = sum(pts, Vector()) / len(pts)
n3 = mw.to_3x3().inverted().transposed()
outward = all((n3 @ p.normal).dot(mw @ p.center - ctr) > 0 for p in o.data.polygons)
ok(res == {"FINISHED"} and outward, "normals point outward after baking negative scale")
dims = sorted(round(d, 3) for d in o.dimensions)
ok(dims == [2.0, 2.0, 4.0], f"world size kept {dims}")
ok(all(abs(abs(v) - 1) < 1e-4 for v in o.scale), f"FBX scale is 1 ({tuple(round(v, 3) for v in o.scale)})")
cleanup(new)

print("== 8. Target presets / Custom")
S.target = "UNITY"
ok(S.fbx_apply_scale_options == "FBX_SCALE_ALL" and S.fbx_bake_space_transform, "Unity preset applied")
S.fbx_apply_scale_options = "FBX_SCALE_NONE"
ok(S.target == "CUSTOM", "manual change -> Custom")
S.target = "UNREAL"
ok(S.fbx_apply_scale_options == "FBX_SCALE_UNITS"
   and not S.fbx_bake_space_transform, "Unreal preset restores values")

print("== 9. Custom properties")
neg["lod_group"] = "LargeProp"
S.fbx_use_custom_props = True
S.file_name = "props"
select(neg)
bpy.ops.shipmesh.scan()
op(bpy.ops.shipmesh.export)
new = reimport(os.path.join(OUT, "props.fbx"))
ok(new[0].get("lod_group") == "LargeProp", f"custom prop exported: {new[0].get('lod_group')!r}")
cleanup(new)

print("== 10. Max materials per file")
select(*cubes)
bpy.ops.shipmesh.scan()
S.max_materials = 1
S.export_mode = "PER_OBJECT"
bpy.ops.shipmesh.rescan()
ok(not any(i.severity == "ERROR" for i in S.issues), "per object: 1 material each -> OK")
S.export_mode = "SINGLE"
bpy.ops.shipmesh.rescan()
ok(any("> limit 1" in i.message for i in S.issues), "single file: 2 materials -> error")
S.max_materials = 0

print("== 10b. Scan with nothing selected takes all visible meshes")
for o in C.view_layer.objects:
    o.select_set(False)
bpy.ops.shipmesh.scan()
ok(set(sfe.export_core.export_set(S, C)) == set(sfe.export_core.visible_meshes(C)),
   "empty selection -> all visible meshes")

print("== 11. Draw panels")
bpy.ops.shipmesh.rescan()
draw_all(sfe.ui.classes, C, ok)
S.export_mode = "PER_OBJECT"
draw_all(sfe.ui.classes, C, ok)

sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
