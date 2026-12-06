"""Export opens a file browser: 'One FBX' = save-as with the name pre-filled,
'FBX per object' = folder picker. Invoke needs a window, so the tests cover what
the browser is pre-filled with and what happens with the picked path."""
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

bpy.ops.mesh.primitive_cube_add(); crate = C.active_object; crate.name = "Crate"
bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0)); lamp = C.active_object; lamp.name = "Lamp"
for o in (crate, lamp): o.select_set(True)
C.view_layer.objects.active = crate
bpy.ops.shipmesh.scan()
objs = export_core.export_set(S, C)

print("== Pre-filled file name")
S.export_mode = "SINGLE"
ok(export_core.default_export_path(C, S, objs) == "Crate.fbx",
   "unsaved .blend, nothing typed: active object name, browser picks the folder")
S.file_name = "SM_Props"
ok(export_core.default_export_path(C, S, objs) == "SM_Props.fbx", "typed name pre-filled")
out = tempfile.mkdtemp() + os.sep
S.export_dir = out
ok(export_core.default_export_path(C, S, objs) == os.path.join(out, "SM_Props.fbx"),
   "absolute folder: browser opens there")

print("== Save-as picks folder and name")
res = bpy.ops.shipmesh.export_file(filepath=os.path.join(out, "Picked_Name.fbx"))
ok(res == {"FINISHED"} and os.path.isfile(os.path.join(out, "Picked_Name.fbx")), "written where picked")
ok(S.file_name == "Picked_Name", "picked name remembered for next time")
out2 = tempfile.mkdtemp() + os.sep
S.file_name = ""
res = bpy.ops.shipmesh.export_file(filepath=os.path.join(out2, "Crate.FBX"))
ok(res == {"FINISHED"} and os.path.isfile(os.path.join(out2, "Crate.fbx")), "default name, other folder")
ok(os.path.normpath(S.export_dir) == os.path.normpath(out2), "picked folder remembered")
ok(S.file_name == "", "default name kept empty (follows the active object)")

print("== Folder picker for FBX per object")
S.export_mode = "PER_OBJECT"
lamp.shipmesh_fbx_name = "SM_Lamp"
out3 = tempfile.mkdtemp() + os.sep
res = bpy.ops.shipmesh.export(directory=out3)
files = sorted(f for f in os.listdir(out3) if f.endswith(".fbx"))
ok(res == {"FINISHED"} and files == ["Crate.fbx", "SM_Lamp.fbx"], f"names from the list: {files}")
ok(export_core.default_export_path(C, S, objs) == out3, "per object: browser starts in the folder")
res = bpy.ops.shipmesh.export_file(filepath=os.path.join(out, "whatever.fbx"))
ok(res == {"FINISHED"} and os.path.isfile(os.path.join(out, "SM_Lamp.fbx")),
   "save-as in per-object mode uses only the folder")

print("== File browser side panel")
from fakeui import FakeSelf
for mode in ("SINGLE", "PER_OBJECT"):
    S.export_mode = mode
    try:
        sfe.operators._draw_export_info(FakeSelf(), C); ok(True, f"browser info draws ({mode})")
    except Exception as ex:  # noqa
        ok(False, f"browser info ({mode}): {ex!r}")

print("== Panel")
for mode in ("SINGLE", "PER_OBJECT"):
    S.export_mode = mode
    draw_all(sfe.ui.classes, C, ok)

sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
