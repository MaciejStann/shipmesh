"""Exact Mio3 UV checker setup: Mio3CheckerMapModifier + Mio3MaterialOverride + Mio3CheckerMapMat_2048."""
import os, re, sys, tempfile
import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
C = bpy.context; S = C.scene.sfe
OUT = tempfile.mkdtemp(); S.export_dir = OUT
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)
strip = lambda n: re.sub(r"\.\d{3}$", "", n)

I = bpy.data.materials.new("I"); II = bpy.data.materials.new("II")
mio = bpy.data.materials.new("Mio3CheckerMapMat_2048")
ng = bpy.data.node_groups.new("Mio3MaterialOverride", "GeometryNodeTree")
ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
ng.interface.new_socket("Material", in_out="INPUT", socket_type="NodeSocketMaterial")
ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
gi = ng.nodes.new("NodeGroupInput"); go = ng.nodes.new("NodeGroupOutput"); sm = ng.nodes.new("GeometryNodeSetMaterial")
ng.links.new(gi.outputs[0], sm.inputs["Geometry"]); ng.links.new(gi.outputs[1], sm.inputs["Material"])
ng.links.new(sm.outputs[0], go.inputs[0])
sock = next(it.identifier for it in ng.interface.items_tree if getattr(it, "in_out", "") == "INPUT" and it.socket_type == "NodeSocketMaterial")

objs = []
for i, m in enumerate((I, II)):
    bpy.ops.mesh.primitive_cube_add(location=(i * 3, 0, 0)); o = C.active_object; o.name = f"SM_Asset_{i+1}"
    o.data.materials.append(m)
    mod = o.modifiers.new("Mio3CheckerMapModifier", "NODES"); mod.node_group = ng; mod[sock] = mio
    objs.append(o)
dg = C.evaluated_depsgraph_get()
print("   eval slots with Mio3 on:", [s.material.name for s in objs[0].evaluated_get(dg).material_slots])

for o in C.view_layer.objects: o.select_set(False)
bpy.ops.shipmesh.scan()
names = [e.name for e in S.materials]
ok(names == ["I", "II"], f"Mio3 checker material not listed: {names}")
ok(all(any("Checker modifier ignored: Mio3CheckerMapModifier" in i.message for i in S.issues if i.obj_name == o.name) for o in objs),
   "Mio3 modifier reported as ignored on both objects")
ok(not any(i.severity == "ERROR" for i in S.issues), "no errors")
S.file_name = "mio"
ok(bpy.ops.shipmesh.export() == {"FINISHED"}, "exported")
ok(all(o.modifiers["Mio3CheckerMapModifier"].show_viewport for o in objs), "Mio3 modifiers back on")
before = set(bpy.data.materials)
bpy.ops.import_scene.fbx(filepath=os.path.join(OUT, "mio.fbx"))
new_mats = sorted(strip(m.name) for m in bpy.data.materials if m not in before)
ok(new_mats == ["I", "II"], f"FBX materials: {new_mats}")

print("== renamed modifier still caught by node group")
for o in objs:
    o.modifiers["Mio3CheckerMapModifier"].name = "Override"
for o in C.view_layer.objects: o.select_set(o in objs)
bpy.ops.shipmesh.scan()
ok([e.name for e in S.materials] == ["I", "II"], "caught via Mio3MaterialOverride node group")
sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
