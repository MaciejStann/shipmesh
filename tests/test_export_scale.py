"""Export scale: in the main Export panel, independent of the Target preset."""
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

print("== Scale vs Target preset")
S.target = "UNREAL"
ok(S.fbx_global_scale == 1.0, "default scale 1.0")
S.fbx_global_scale = 100.0
ok(S.target == "UNREAL", "changing scale keeps Target = Unreal")
S.target = "UNITY"
ok(S.fbx_global_scale == 100.0, "switching Target keeps the chosen scale")
ok(export_core.fbx_kwargs(S)["global_scale"] == 100.0, "scale passed to the FBX exporter")
S.fbx_axis_up = "Z"
ok(S.target == "CUSTOM", "other FBX options still switch Target to Custom")
S.target = "UNREAL"

print("== Substance Painter target = the same FBX units as Link > Send to Painter")
from shipmesh import link_blender
S.target = "PAINTER"
kw = export_core.fbx_kwargs(S)
for k in ("apply_scale_options", "axis_forward", "axis_up", "apply_unit_scale", "bake_space_transform"):
    ok(kw[k] == link_blender.PAINTER_FBX[k], f"{k}: {kw[k]}")
for t in ("MAYA", "GODOT", "MARMOSET", "UNITY", "GENERIC", "UNREAL"):
    S.target = t
    ok(S.target == t and export_core.fbx_kwargs(S)["axis_up"] == "Y", f"preset {t} applies and stays")
S.target = "MAYA"
ok(export_core.fbx_kwargs(S)["bake_space_transform"] is True, "Maya: clean transforms, as the Maya Link")
S.target = "UNREAL"

print("== Panel")
bpy.ops.mesh.primitive_cube_add()
cube = C.active_object
draw_all(sfe.ui.classes, C, ok)

print("== Exported size follows the scale")
out = tempfile.mkdtemp() + os.sep
S.export_dir = out

def export_and_measure(scale, name):
    S.fbx_global_scale = scale
    S.file_name = name
    for o in C.view_layer.objects:
        if o: o.select_set(o == cube)
    C.view_layer.objects.active = cube
    bpy.ops.shipmesh.scan()
    res = bpy.ops.shipmesh.export()
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=os.path.join(out, name + ".fbx"))
    imp = [o for o in bpy.data.objects if o not in before and o.type == "MESH"][0]
    size = max(imp.dimensions)
    bpy.data.objects.remove(imp)
    C.view_layer.update()
    return res, size

r1, s1 = export_and_measure(1.0, "Scale_1")
r2, s2 = export_and_measure(100.0, "Scale_100")
ok(r1 == r2 == {"FINISHED"}, "both exports finished")
ok(abs(s2 / s1 - 100.0) < 0.01, f"x100 file is 100x bigger ({s1:.3f} -> {s2:.3f})")

sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
