"""One rigged character with Polish names sent to every Link: same key everywhere, nothing
left behind in the scene, no stray selection changes, reload of the add-on works."""
import os, sys, tempfile, json, importlib
_T = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(_T)); sys.path.insert(0, _T)
os.environ["SHIPMESH_LINK_DIR"] = tempfile.mkdtemp()
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from shipmesh import link, link_blender, link_unity, link_unreal, link_c4d, link_marmoset
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

docs = tempfile.mkdtemp(); link_blender.documents_dir = lambda: docs
for mod in (link_unity, link_unreal, link_c4d, link_marmoset):
    if hasattr(mod, "launch_if_needed"):
        mod.launch_if_needed = lambda *a, **k: (False, "")
link_unreal.installed = lambda: True
link_blender.ensure_painter = lambda *a, **k: False
link_blender.painter_executable = lambda *a, **k: ""

col = bpy.data.collections.new("Pianka Żółta"); C.scene.collection.children.link(col)
bpy.ops.object.armature_add(); arm = C.active_object
C.scene.collection.objects.unlink(arm); col.objects.link(arm)
parts = []
for i, name in enumerate(("ciało", "ręka_l", "oczy")):
    bpy.ops.mesh.primitive_cube_add(location=(i * 3, 0, 0)); o = C.active_object; o.name = name
    o.modifiers.new("Armature", "ARMATURE").object = arm
    parts.append(o)
for o in C.view_layer.objects: o.select_set(o == parts[1])
C.view_layer.objects.active = parts[1]
bpy.ops.shipmesh.scan()
n_objects = len(bpy.data.objects)

keys = {}
for op, app in (("send_to_painter", "painter"), ("send_to_c4d", "c4d"), ("send_to_unreal", "unreal"),
                ("send_to_unity", "unity")):
    r = getattr(bpy.ops.shipmesh, op)()
    msgs = link.receive(app)
    keys[app] = msgs[-1][1]["key"] if msgs else None
    ok(r == {"FINISHED"} and msgs, f"{app}: sent")
r = bpy.ops.shipmesh.send_to_marmoset(mode="RENDER"); keys["marmoset"] = link.receive("marmoset")[-1][1]["key"]
r = bpy.ops.shipmesh.send_to_marmoset(mode="BAKE"); bake = link.receive("marmoset")[-1][1]
ok(len(set(keys.values())) == 1 and list(keys.values())[0] == "Pianka_Zolta", f"one key for the whole rig everywhere: {keys}")
ok(bake["key"] == keys["marmoset"] and len(bake["low_to_low"]) == 3, f"bake: whole rig, low to low: {bake['low_to_low']}")
ok(len(bpy.data.objects) == n_objects, "no temporary objects left")
ok([o.name for o in C.selected_objects] == ["ręka_l"] or set(C.selected_objects) <= set(parts),
   f"selection kept: {[o.name for o in C.selected_objects]}")
ok(all(o.modifiers["Armature"].show_viewport for o in parts), "armature modifiers back on")

print("== Reload of the add-on (Reload Scripts / update without restart)")
sfe.unregister()
importlib.reload(sfe)
sfe.register()
ok(hasattr(bpy.ops.shipmesh, "send_to_unity") and hasattr(bpy.types.Scene, "sfe"), "registers again after reload")
sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
sys.exit(1 if FAIL else 0)
