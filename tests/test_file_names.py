"""FBX file names: one name for 'One FBX', a name per object for 'FBX per object'."""
import os, sys, tempfile
import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from shipmesh import export_core
from fakeui import draw_all
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

out = tempfile.mkdtemp() + os.sep
S.export_dir = out
cubes = []
for i, name in enumerate(["Crate", "Barrel", "Lamp"]):
    bpy.ops.mesh.primitive_cube_add(location=(i * 3, 0, 0))
    C.active_object.name = name
    cubes.append(C.active_object)
crate, barrel, lamp = cubes
for o in cubes: o.select_set(True)
bpy.ops.shipmesh.scan()

def names(jobs):
    return sorted(os.path.basename(p) for p, _ in jobs)

print("== One FBX")
S.export_mode = "SINGLE"
S.file_name = "SM_Props.fbx"
jobs, err = export_core.export_jobs(C, S, cubes)
ok(names(jobs) == ["SM_Props.fbx"], f"one file with the typed name, .fbx not doubled: {names(jobs)}")
crate.shipmesh_fbx_name = "ignored"
jobs, _ = export_core.export_jobs(C, S, cubes)
ok(names(jobs) == ["SM_Props.fbx"], "per-object names ignored in One FBX")
crate.shipmesh_fbx_name = ""

print("== FBX per object")
S.export_mode = "PER_OBJECT"
jobs, err = export_core.export_jobs(C, S, cubes)
ok(names(jobs) == ["Barrel.fbx", "Crate.fbx", "Lamp.fbx"], "empty name = object name")
crate.shipmesh_fbx_name = "SM_Crate_A"
barrel.shipmesh_fbx_name = "  SM_Barrel.FBX "
jobs, err = export_core.export_jobs(C, S, cubes)
ok(names(jobs) == ["Lamp.fbx", "SM_Barrel.fbx", "SM_Crate_A.fbx"], f"custom names used: {names(jobs)}")
ok(dict((os.path.basename(p), o[0]) for p, o in jobs)["SM_Crate_A.fbx"] == crate, "name goes with its object")
draw_all(sfe.ui.classes, C, ok)

print("== Name survives rescan and object rename")
bpy.ops.shipmesh.scan()
crate.name = "Crate_Renamed"
jobs, _ = export_core.export_jobs(C, S, cubes)
ok("SM_Crate_A.fbx" in names(jobs), "custom name kept")

print("== Two objects -> same file")
lamp.shipmesh_fbx_name = "sm_crate_a"   # differs only in case: same file on Windows
jobs, err = export_core.export_jobs(C, S, cubes)
ok(jobs is None and err.startswith(export_core.CLASH_PREFIX), f"clash reported: {err}")
ok("Crate_Renamed" in err and "Lamp" in err, "error names both objects")
ok(export_core.name_conflicts(cubes) and lamp in sum(export_core.name_conflicts(cubes).values(), []),
   "conflicting objects listed for the UI")
draw_all(sfe.ui.classes, C, ok)
for o in C.view_layer.objects: o.select_set(False)
try:
    res = bpy.ops.shipmesh.export()
except RuntimeError:
    res = {"CANCELLED"}
ok(res == {"CANCELLED"} and not any(f.endswith(".fbx") for f in os.listdir(out)), "export refused, nothing written")

print("== Export writes the named files")
lamp.shipmesh_fbx_name = ""
res = bpy.ops.shipmesh.export()
files = sorted(f for f in os.listdir(out) if f.endswith(".fbx"))
ok(res == {"FINISHED"} and files == ["Lamp.fbx", "SM_Barrel.fbx", "SM_Crate_A.fbx"], f"files: {files}")

sfe.unregister()
ok(not hasattr(bpy.types.Object, "shipmesh_fbx_name"), "object property unregistered")
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
