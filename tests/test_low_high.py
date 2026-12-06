"""Low/High export for baking: *_low -> <name>_low.fbx (materials = texture sets), *_high -> <name>_high.fbx."""
import os, sys, tempfile
import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
os.environ["SHIPMESH_LINK_DIR"] = tempfile.mkdtemp()
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from shipmesh import export_core, link
from fakeui import draw_all
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

def cube(name, loc, mat=None, uv=True, subdiv=0):
    bpy.ops.mesh.primitive_cube_add(location=loc)
    o = C.active_object; o.name = name
    if subdiv:
        bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.subdivide(number_cuts=subdiv); bpy.ops.object.mode_set(mode="OBJECT")
    if not uv:
        while o.data.uv_layers: o.data.uv_layers.remove(o.data.uv_layers[0])
    if mat:
        o.data.materials.append(bpy.data.materials.get(mat) or bpy.data.materials.new(mat))
    return o

blade_l = cube("Blade_low", (0, 0, 0), "M_Blade")
handle_l = cube("Handle_low", (3, 0, 0), "M_Handle")
tsuba_l = cube("Tsuba_low", (6, 0, 0), "M_Handle")
blade_h = cube("Blade_high", (0, 0, 0), "M_Sculpt", uv=False, subdiv=2)
handle_h = cube("Handle_high", (3, 0, 0), uv=False, subdiv=2)
stray = cube("Stray", (9, 0, 0), "M_Blade")
allo = [blade_l, handle_l, tsuba_l, blade_h, handle_h, stray]

print("== Name helpers")
ok(export_core.lh_split("Blade_low") == ("Blade", "low") and export_core.lh_split("Blade.HIGH") == ("Blade", "high")
   and export_core.lh_split("Lower") == ("Lower", None), "suffix detection")
ok([(o.name, m) for o, m in export_core.lh_unpaired(allo)] == [("Tsuba_low", "high")], "unpaired parts found")

print("== Scan")
S.export_mode = "LOW_HIGH"
S.file_name = "Katana"
for o in C.view_layer.objects: o.select_set(o in allo)
C.view_layer.objects.active = blade_l
bpy.ops.shipmesh.scan()
msgs = {(i.obj_name, i.message) for i in S.issues}
ok(("Tsuba_low", "No high poly for this part") in msgs, "missing high reported")
ok(("Stray", "Not exported: name must end with _low or _high") in msgs, "object without suffix reported")
ok(not any(i.obj_name.endswith("_high") and i.check_id in export_core.HIGH_SKIP_CHECKS for i in S.issues),
   "no UV / material checks on the high poly")
mats = sorted(e.material.name for e in S.materials if e.material)
ok(mats == ["M_Blade", "M_Handle"], f"texture sets from the low poly only: {mats}")
ok(not any(i.severity == "ERROR" for i in S.issues), "no errors: " + str([i.message for i in S.issues if i.severity == "ERROR"]))
draw_all(sfe.ui.classes, C, ok)

print("== Export")
out = tempfile.mkdtemp() + os.sep
S.to_origin = True
blade_l.location.x = blade_h.location.x = 5  # active part off-center, low and high together
res = bpy.ops.shipmesh.export(directory=out)
files = sorted(f for f in os.listdir(out) if f.endswith(".fbx"))
ok(res == {"FINISHED"} and files == ["Katana_high.fbx", "Katana_low.fbx"], f"two files: {files}")

def imported(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=path)
    new = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    info = {o.name.rsplit(".0", 1)[0]: (round(o.matrix_world.translation.x, 3), max(len(p.vertices) for p in o.data.polygons),
                     sorted(m.name for m in o.data.materials if m)) for o in new}
    for o in new: bpy.data.objects.remove(o)
    C.view_layer.update()
    return info

low = imported(os.path.join(out, "Katana_low.fbx"))
high = imported(os.path.join(out, "Katana_high.fbx"))
ok(sorted(low) == ["Blade_low", "Handle_low", "Tsuba_low"], f"low file: {sorted(low)}")
ok(sorted(high) == ["Blade_high", "Handle_high"], f"high file: {sorted(high)}")
ok(all(v[1] == 3 for v in low.values()), "low triangulated")
ok(all(v[1] == 4 for v in high.values()), "high left as quads (faster, bakes the same)")
ok(low["Blade_low"][0] == high["Blade_high"][0] == 0.0, "same origin for low and high (stay aligned)")
ok(low["Handle_low"][0] == high["Handle_high"][0], "other pair aligned too")

print("== Send to Painter takes the low poly")
bpy.ops.shipmesh.send_to_painter()
m = link.receive("painter")
ok(m and m[-1][1]["key"] == "Katana", "Painter asset = name")
sent = imported(m[-1][1]["mesh"])
ok(sorted(sent) == ["Blade_low", "Handle_low", "Tsuba_low"], f"only low parts sent: {sorted(sent)}")

print("== High poly and big meshes stay fast")
S.export_mode = "SINGLE"
for o in C.view_layer.objects: o.select_set(o in allo)
bpy.ops.shipmesh.scan()
ok(any("high poly object(s) in the export set" in i.message for i in S.issues), "high poly outside Low/High: warned")
for o in C.view_layer.objects: o.select_set(False)
bpy.ops.shipmesh.scan()
ok(not any(o.name.endswith("_high") for o in C.selected_objects) and blade_l.select_get(),
   "Scan All Visible does not select the high poly (Tab would load it into Edit Mode)")
ok(not any(i.obj_name.endswith("_high") and i.check_id in export_core.HIGH_SKIP_CHECKS for i in S.issues),
   "high poly gets only the quick checks in any mode")
old_limit = export_core.LARGE_FACES
export_core.LARGE_FACES = 3
bpy.ops.shipmesh.scan()
ok(any(i.check_id == "performance" and i.obj_name == "Blade_low" for i in S.issues), "big mesh: slow checks skipped, said so")
ok(not any(i.check_id in export_core.HEAVY_CHECKS and i.obj_name == "Blade_low" for i in S.issues), "heavy checks not run")
export_core.LARGE_FACES = old_limit

print("== Scan All Visible: *_high only in Low/High mode")
for o in C.view_layer.objects: o.select_set(False)
S.export_mode = "SINGLE"
bpy.ops.shipmesh.scan()
names = {o.name for o in export_core.export_set(S, C)}
ok(not any(n.endswith("_high") for n in names) and "Blade_low" in names, f"Single: high left out ({sorted(names)})")
ok("M_Sculpt" not in {e.material.name for e in S.materials if e.material}, "no high poly materials in the list")
for o in C.view_layer.objects: o.select_set(False)
S.export_mode = "LOW_HIGH"
bpy.ops.shipmesh.scan()
ok({"Blade_high", "Handle_high"} <= {o.name for o in export_core.export_set(S, C)}, "Low/High: high included")

print("== No *_low at all")
S.export_mode = "LOW_HIGH"
jobs, err = export_core.export_jobs(C, S, [stray])
ok(jobs is None and "_low" in err, err)

sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
