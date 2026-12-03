import os, sys, tempfile
import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from fakeui import draw_all
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)
bpy.ops.mesh.primitive_cube_add()
ok(S.export_dir == "//" and not bpy.data.filepath, "unsaved file, relative folder")
draw_all(sfe.ui.classes, C, ok)
out = tempfile.mkdtemp() + os.sep
res = bpy.ops.shipmesh.export(directory=out)   # what the folder browser passes
ok(res == {"FINISHED"} and os.path.isfile(os.path.join(out, "Cube.fbx")), "exported to picked folder")
ok(S.export_dir == out, "picked folder remembered")
sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
