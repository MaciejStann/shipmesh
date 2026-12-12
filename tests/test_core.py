"""Headless test of ShipMesh on the bpy module (Blender as a Python module)."""
import os
import re
import sys
import tempfile

import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)

import bpy  # noqa: must come first (sets up bmesh path)
import bmesh
import bpy
import numpy as np

bpy.ops.wm.read_factory_settings(use_empty=True)

import shipmesh as sfe
sfe.register()

C = bpy.context
S = C.scene.sfe
S.target = "UNREAL"  # bakes scale (Painter/Generic keep it as Blender does)
OUT = tempfile.mkdtemp()
FAIL = []


def op(fn, **kw):
    try:
        return fn(**kw)
    except RuntimeError as ex:  # background mode raises on reported errors
        print("   (op error)", str(ex).splitlines()[0])
        return {"CANCELLED"}


def ok(cond, msg):
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        FAIL.append(msg)


def new_mat(name, checker_tex=False):
    m = bpy.data.materials.new(name)
    if m.node_tree is None:
        m.use_nodes = True
    if checker_tex:
        nt = m.node_tree
        img = bpy.data.images.new("UVGrid", 64, 64)
        img.generated_type = "UV_GRID"
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        bsdf = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return m


metal, metal_dup = new_mat("Metal"), new_mat("Metal.001")
checker = new_mat("UV_Checker")
unused = new_mat("Unused")
wood = new_mat("Wood", checker_tex=True)

# --- Sword: cube, 4 slots, overlapping UV on 2 faces ---------------------------
bpy.ops.mesh.primitive_cube_add(size=2)
sword = C.active_object
sword.name = "Sword"
for m in (metal, metal_dup, checker, unused):
    sword.data.materials.append(m)
sword.data.polygons.foreach_set("material_index", np.array([0, 0, 1, 1, 2, 2], np.int32))
uvd = sword.data.uv_layers[0].data
f0, f1 = sword.data.polygons[0], sword.data.polygons[1]
for k in range(4):  # copy face 0 UVs onto face 1 -> overlap
    uvd[f1.loop_start + k].uv = uvd[f0.loop_start + k].uv.copy()

# --- Scabbard: cylinder with n-gon caps, loose vertex, scale -------------------
bpy.ops.mesh.primitive_cylinder_add(vertices=8)
scab = C.active_object
scab.name = "Scabbard"
scab.data.materials.append(wood)
scab.data.materials.append(metal)
idx = np.array([1 if p.loop_total > 4 else 0 for p in scab.data.polygons], np.int32)
scab.data.polygons.foreach_set("material_index", idx)
bm = bmesh.new()
bm.from_mesh(scab.data)
bm.verts.new((5, 5, 5))
bm.to_mesh(scab.data)
bm.free()
scab.scale = (2, 1, 1)
scab.location = (4, 0, 0)

# --- Plane without UV (not selected in first run) ------------------------------
bpy.ops.mesh.primitive_plane_add()
plane = C.active_object
plane.data.uv_layers.remove(plane.data.uv_layers[0])
plane.data.update()  # API removal does not tag the depsgraph

for o in C.view_layer.objects:
    o.select_set(o in (sword, scab))
C.view_layer.objects.active = sword

S.export_dir = OUT
S.file_name = "SM_Katana"

n_mesh_before = len(bpy.data.meshes)
n_obj_before = len(bpy.data.objects)
wood_links_before = len(wood.node_tree.links)

print("\n== 1. Scan")
bpy.ops.shipmesh.scan()
for it in S.issues:
    print(f"   [{it.severity:7}] {it.obj_name or '-':10} {it.message}")
print("   materials:", [(e.name, e.include, e.face_count, e.is_checker, e.duplicate_of,
                         e.has_checker_nodes) for e in S.materials])
entries = {e.name: e for e in S.materials}
ok(entries["UV_Checker"].is_checker and not entries["UV_Checker"].include, "checker detected + unchecked")
ok(entries["Unused"].face_count == 0 and not entries["Unused"].include, "unused slot unchecked")
ok(entries["Metal.001"].duplicate_of == "Metal", "Metal.001 flagged as duplicate")
ok(entries["Wood"].has_checker_nodes, "checker node inside Wood detected")
msgs = [(i.check_id, i.obj_name, i.severity) for i in S.issues]
ok(("uv_overlap", "Sword", "WARNING") in msgs, "UV overlap found on Sword")
ok(("loose", "Scabbard", "WARNING") in msgs, "loose vertex found")
ok(("ngons", "Scabbard", "INFO") in msgs, "n-gons reported as info (triangulate on)")
ok(("transforms", "Scabbard", "INFO") in msgs, "scale reported as baked (Bake: Scale default)")
ok(("material_slots", "Sword", "ERROR") in msgs, "faces on unchecked checker (no remap) = error")
ok(not any(i.check_id == "uv_flipped" and i.obj_name == "Sword" for i in S.issues),
   "default cube UVs are not reported as flipped")
ov = [i for i in S.issues if i.check_id == "uv_overlap"][0]
ok(ov.message.startswith("2 faces"), f"overlap counts 2 faces ({ov.message})")

print("\n== 2. Export must be blocked")
res = op(bpy.ops.shipmesh.export)
ok(res == {"CANCELLED"}, f"blocked -> {res}")
ok(not os.listdir(OUT), "no file written")

print("\n== 3. Remap checker, fix duplicates, export")
entries["UV_Checker"].remap = metal
bpy.ops.shipmesh.fix_duplicates()
S.max_materials = 2
res = op(bpy.ops.shipmesh.export)
ok(res == {"FINISHED"}, f"export -> {res}")
fbx = os.path.join(OUT, "SM_Katana.fbx")
ok(os.path.isfile(fbx), "file written")

print("\n== 4. Scene untouched")
ok(len(bpy.data.meshes) == n_mesh_before, f"mesh count {len(bpy.data.meshes)} == {n_mesh_before}")
ok(len(bpy.data.objects) == n_obj_before, "object count unchanged")
ok(sword.name == "Sword" and scab.name == "Scabbard", "names restored")
ok([s.material.name for s in sword.material_slots] == ["Metal", "Metal.001", "UV_Checker", "Unused"],
   "Sword slots untouched")
ok("SFE_TMP_EXPORT" not in bpy.data.collections, "temp collection removed")
ok(len(wood.node_tree.links) == wood_links_before, "checker link in Wood restored")
ok(set(C.selected_objects) == {sword, scab} and C.view_layer.objects.active == sword,
   "selection restored")
ok(len(sword.modifiers) == 0, "no modifier left on original")

print("\n== 5. Re-import FBX")
before = set(bpy.data.objects)
before_mats = set(bpy.data.materials)
bpy.ops.import_scene.fbx(filepath=fbx)
new = [o for o in bpy.data.objects if o not in before]
strip = lambda n: re.sub(r"\.\d{3}$", "", n)
print("   imported:", [(o.name, [s.material.name if s.material else None for s in o.material_slots])
                       for o in new])
ok(sorted(strip(o.name) for o in new) == ["Scabbard", "Sword"], "object names kept in FBX")
for o in new:
    ok(all(p.loop_total == 3 for p in o.data.polygons), f"{o.name} fully triangulated")
sw = next(o for o in new if strip(o.name) == "Sword")
ok([strip(s.material.name) for s in sw.material_slots] == ["Metal"], "Sword -> 1 material (Metal)")
sc = next(o for o in new if strip(o.name) == "Scabbard")
ok(sorted(strip(s.material.name) for s in sc.material_slots) == ["Metal", "Wood"],
   "Scabbard -> Wood + Metal")
print(f"   Scabbard verts in FBX: {len(sc.data.vertices)} (loose vertex is only warned about)")
new_mats = [m.name for m in bpy.data.materials if m not in before_mats]
print("   new materials from FBX:", new_mats)
ok(sorted(set(strip(n) for n in new_mats)) == ["Metal", "Wood"], "FBX contains exactly Metal + Wood")
for o in new:
    bpy.data.objects.remove(o)

print("\n== 6. Max materials = 1 blocks export")
for o in C.view_layer.objects:
    o.select_set(o in (sword, scab))
C.view_layer.objects.active = sword
S.max_materials = 1
res = op(bpy.ops.shipmesh.export)
ok(res == {"CANCELLED"} and any("> limit 1" in i.message for i in S.issues), "blocked by material limit")
S.max_materials = 0

print("\n== 7. Select problem (loose vertex)")
bpy.ops.shipmesh.scan()
li = next(i for i, it in enumerate(S.issues) if it.check_id == "loose")
res = bpy.ops.shipmesh.select_issue(index=li)
ok(res == {"FINISHED"} and scab.mode == "EDIT", "entered edit mode")
bm = bmesh.from_edit_mesh(scab.data)
sel = [v.index for v in bm.verts if v.select]
ok(len(sel) == 1, f"1 vertex selected ({sel})")
bpy.ops.object.mode_set(mode="OBJECT")

print("\n== 8. No UV = error")
for o in C.view_layer.objects:
    o.select_set(o == plane)
C.view_layer.objects.active = plane
bpy.ops.shipmesh.scan()
ok(any(i.check_id == "uv_missing" and i.severity == "ERROR" for i in S.issues), "missing UV error")
ok(any(i.check_id == "naming" for i in S.issues), "default name 'Plane' reported")

print("\n== 9. Draw panels with a validating fake layout")
for o in C.view_layer.objects:
    o.select_set(o in (sword, scab))
bpy.ops.shipmesh.scan()
ok(not any(i.severity == "ERROR" for i in S.issues),
   "choices for Sword+Scabbard remembered after scanning another object")
sys.path.insert(0, _T)
from fakeui import draw_all
draw_all(sfe.ui.classes, C, ok)
from fakeui import FakeSelf
for sev in ("ERROR", "WARNING"):
    fs = FakeSelf(); fs.severity = sev
    try:
        sfe.operators.SHIPMESH_OT_show_issues.draw(fs, C); ok(True, f"issue popup draws ({sev})")
    except Exception as ex:  # noqa
        ok(False, f"issue popup ({sev}): {ex!r}")
    tip = sfe.operators.SHIPMESH_OT_show_issues.description(C, fs)
    ok(isinstance(tip, str) and tip, f"hover text ({sev}): {tip.splitlines()[0]}")

print("\n== 10. Unregister")
sfe.unregister()
ok(not hasattr(bpy.types.Scene, "sfe"), "unregistered cleanly")

print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
