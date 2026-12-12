"""A rigged mesh (Armature modifier) goes out in its rest pose as a static mesh, with a warning."""
import os, sys, tempfile, math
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

bpy.ops.mesh.primitive_cube_add(); body = C.active_object; body.name = "body"
bpy.ops.object.armature_add(location=(0, 0, -1)); arm = C.active_object
arm.pose.bones[0].rotation_mode = "XYZ"
vg = body.vertex_groups.new(name=arm.data.bones[0].name); vg.add(list(range(8)), 1.0, "REPLACE")
mod = body.modifiers.new("Armature", "ARMATURE"); mod.object = arm
arm.pose.bones[0].rotation_euler = (math.radians(60), 0, 0)  # posed
C.view_layer.update()
for o in C.view_layer.objects: o.select_set(o == body)
C.view_layer.objects.active = body
bpy.ops.shipmesh.scan()
d = tempfile.mkdtemp()
link_blender.link.asset_dir = lambda key: d
link_blender.link.send = lambda *a, **k: None
okk, msg, key = link_blender.send_mesh(C, S, [body])
ok(okk, f"rigged mesh is sent (not blocked): {msg}")
before = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=os.path.join(d, key + ".fbx"))
imp = [o for o in bpy.data.objects if o not in before and o.type == "MESH"][0]
zs = sorted(round((imp.matrix_world @ v.co).z, 3) for v in imp.data.vertices)
ok(zs[0] == -1.0 and zs[-1] == 1.0, f"rest pose, not the 60 deg pose: z {zs[0]}..{zs[-1]}")
ok(mod.show_viewport, "Armature modifier switched back on")
ok(not [o for o in bpy.data.objects if o not in before and o.type == "ARMATURE"], "no bones in the file")
from shipmesh import checks
issues = checks.check_modifiers(body, None, S)
ok(issues and issues[0].severity == checks.WARNING and "rest pose" in issues[0].message, "warning, not an error")

print("== One part of a rig selected -> the whole character, one stable name")
arm.name = "Armature"
col = bpy.data.collections.new("Marshmallow"); C.scene.collection.children.link(col)
col.objects.link(arm); C.scene.collection.objects.unlink(arm)
bpy.ops.mesh.primitive_uv_sphere_add(location=(2, 0, 0)); leg = C.active_object; leg.name = "leg_l"
leg.modifiers.new("Armature", "ARMATURE").object = arm
bpy.ops.mesh.primitive_uv_sphere_add(location=(0, 0, 2), radius=0.2); eye = C.active_object; eye.name = "eye"
eye.parent = arm; eye.parent_type = "BONE"; eye.parent_bone = arm.data.bones[0].name
bpy.ops.mesh.primitive_cone_add(location=(5, 0, 0)); prop = C.active_object; prop.name = "floor"
C.view_layer.update()
for picked in ([body], [leg], [eye, leg]):
    objs, k = link_blender.painter_set(C, S, picked)
    ok(k == "Marshmallow" and set(objs) == {body, leg, eye},
       f"{[o.name for o in picked]} -> '{k}' {sorted(o.name for o in objs)}")
objs, k = link_blender.painter_set(C, S, [prop])
ok(objs == [prop] and k == "floor", "an object outside the rig goes alone")
objs, k = link_blender.painter_set(C, S, [body, prop])
ok(set(objs) == {body, leg, eye, prop} and k == "Marshmallow", "rig part + extra object: whole rig plus the extra")
bpy.ops.mesh.primitive_uv_sphere_add(location=(0, 1, 2), radius=0.1); pupil = C.active_object; pupil.name = "pupil"
pupil.parent = body; C.view_layer.update()
objs, k = link_blender.painter_set(C, S, [pupil])
ok(k == "Marshmallow" and pupil in objs and body in objs, "mesh parented to the rigged body counts as the rig")
arm.name = "Pianka"
ok(link_blender.painter_set(C, S, [leg])[1] == "Pianka", "a named rig gives its own name")
S.file_name = "Hero"
ok(link_blender.painter_set(C, S, [leg])[1] == "Hero", "a typed File name still wins")
S.file_name = ""
leg.hide_set(True)
ok(leg not in link_blender.painter_set(C, S, [body])[0], "hidden parts stay out")
print("RESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
sys.exit(1 if FAIL else 0)
