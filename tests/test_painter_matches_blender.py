"""Painter target and Link > Send to Painter write the same object transforms as Blender's own
FBX export (File > Export > FBX, defaults). Painter keeps strokes only when units and object
scales match the FBX the project was made from, and most projects start from Blender's export."""
import os, sys, tempfile
_T = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from shipmesh import export_core, link_blender
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

out = tempfile.mkdtemp() + os.sep
bpy.ops.mesh.primitive_cube_add(location=(1, 2, 3), rotation=(0.3, 0, 0.5))
obj = C.active_object; obj.name = "Blade"; obj.scale = (0.01, 0.02, 0.01)  # unapplied scale
obj.select_set(True)

def read(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=path)
    o = [x for x in bpy.data.objects if x not in before and x.type == "MESH"][0]
    res = (tuple(round(v, 4) for v in o.scale), tuple(round(v, 4) for v in o.matrix_world.to_translation()),
           tuple(round(c, 4) for v in o.data.vertices[:4] for c in v.co))
    for x in [x for x in bpy.data.objects if x not in before]:
        bpy.data.objects.remove(x)
    obj.select_set(True); C.view_layer.objects.active = obj
    return res

bpy.ops.export_scene.fbx(filepath=out + "native.fbx", use_selection=True)
native = read(out + "native.fbx")

S.target = "UNREAL"; S.target = "PAINTER"
ok(S.bake_transform == "NONE", "Painter target leaves transforms as Blender does")
S.export_dir = out; S.file_name = "preset"; S.triangulate = False
bpy.ops.shipmesh.export()
mine = read(out + "preset.fbx")
ok(mine[0] == native[0], f"Export > Painter: object scale like Blender's {mine[0]} vs {native[0]}")
ok(mine[2] == native[2], "Export > Painter: mesh data like Blender's")

S.link_triangulate = False
d = tempfile.mkdtemp()
link_blender.link.asset_dir = lambda key: d
link_blender.link.send = lambda *a, **k: None
okk, msg, key = link_blender.send_mesh(C, S, [obj])
ok(okk, f"Link export: {msg}")
lk = read(os.path.join(d, key + ".fbx"))
ok(lk[0] == native[0] and lk[2] == native[2], f"Link main FBX = Blender's export {lk[0]}")
baked = read(os.path.join(d, key + ".baked.fbx"))
ok(baked[0] == (1.0, 1.0, 1.0), f"Link 'baked' copy = older ShipMesh exports {baked[0]}")
ok(S.bake_transform == "NONE" and S.triangulate is False, "user's settings put back")

from io_scene_fbx import parse_fbx
def layers(path):
    root, _ = parse_fbx.parse(path); found = set()
    def walk(e):
        found.add(e.id)
        for c in e.elems: walk(c)
    walk(root); return found
ok(b"LayerElementTangent" not in layers(os.path.join(d, key + ".fbx")), "Link: no tangents, as Blender's export")
ok(export_core.fbx_kwargs(S)["use_tspace"] is False, "Painter target: no tangents")
S.target = "UNREAL"
ok(S.fbx_use_tspace is True, "Unreal target keeps tangents")
ok(S.bake_transform == "SCALE", "Unreal target still bakes scale")
print("RESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
sys.exit(1 if FAIL else 0)
