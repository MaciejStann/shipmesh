"""Zen-UV-like checkers: generic material, GN modifier override, node group on top, Color Grid image."""
import os, re, sys, tempfile
import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from fakeui import draw_all
C = bpy.context; S = C.scene.sfe
OUT = tempfile.mkdtemp(); S.export_dir = OUT
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)
strip = lambda n: re.sub(r"\.\d{3}$", "", n)

I = bpy.data.materials.new("I"); II = bpy.data.materials.new("II")
for m in (I, II):
    if m.node_tree is None: m.use_nodes = True
zen = bpy.data.materials.new("ZenUV_Generic_Material.001")
bpy.data.materials.new("ZenUV_Generic_Material")      # so .001 looks like a duplicate by name

def cube(name, x):
    bpy.ops.mesh.primitive_cube_add(location=(x, 0, 0)); o = C.active_object; o.name = name; return o

a = cube("SM_Asset_1", 0); a.data.materials.append(zen)          # Zen UV on object without material
b = cube("SM_Asset_2", 3); b.data.materials.append(I)            # GN checker override on top of I
ng = bpy.data.node_groups.new("ZenUV_CheckerMap_GN", "GeometryNodeTree")
ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
gi = ng.nodes.new("NodeGroupInput"); go = ng.nodes.new("NodeGroupOutput"); sm = ng.nodes.new("GeometryNodeSetMaterial")
sm.inputs["Material"].default_value = zen
ng.links.new(gi.outputs[0], sm.inputs["Geometry"]); ng.links.new(sm.outputs[0], go.inputs[0])
mod = b.modifiers.new("CheckerMapModifier", "NODES"); mod.node_group = ng
c = cube("SM_Asset_3", 6); c.data.materials.append(II)          # checker node group wired on top of II
sg = bpy.data.node_groups.new("ZenUV Checker", "ShaderNodeTree")
sg.interface.new_socket("Shader", in_out="OUTPUT", socket_type="NodeSocketShader")
emit = sg.nodes.new("ShaderNodeEmission"); sgo = sg.nodes.new("NodeGroupOutput")
sg.links.new(emit.outputs[0], sgo.inputs[0])
grp = II.node_tree.nodes.new("ShaderNodeGroup"); grp.node_tree = sg
out = next(n for n in II.node_tree.nodes if n.bl_idname == "ShaderNodeOutputMaterial")
II.node_tree.links.new(grp.outputs[0], out.inputs["Surface"])
d = cube("SM_Asset_4", 9); d.data.materials.append(I)            # Blender Color Grid image in I
img = bpy.data.images.new("Untitled", 64, 64); img.generated_type = "COLOR_GRID"
tex = I.node_tree.nodes.new("ShaderNodeTexImage"); tex.image = img
bsdf = next(n for n in I.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
I.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
links_I, links_II = len(I.node_tree.links), len(II.node_tree.links)

for o in C.view_layer.objects: o.select_set(False)
bpy.ops.shipmesh.scan()
for it in S.issues: print(f"   [{it.severity:7}] {it.obj_name or '-':11} {it.message}")
ents = {e.name: e for e in S.materials}
print("   materials:", [(e.name, e.include, e.face_count, e.is_checker, e.has_checker_nodes) for e in S.materials])
ok(ents["ZenUV_Generic_Material.001"].is_checker and not ents["ZenUV_Generic_Material.001"].include,
   "ZenUV material = checker, unchecked")
ok(not ents["ZenUV_Generic_Material.001"].duplicate_of, "no '.001 duplicate' warning for the checker")
ok(ents["I"].face_count == 12 and ents["I"].has_checker_nodes, "GN override ignored: I counted on 2 objects + color grid seen")
ok(ents["II"].has_checker_nodes, "Zen-like node group seen in II")
ok(sfe.materials.nomat_list(S) == [("SM_Asset_1", 6)], f"without material: {sfe.materials.nomat_list(S)}")
ok([(i.obj_name, i.message) for i in S.issues if i.severity == "ERROR"] == [("SM_Asset_1", "Only checker material")],
   "only error: object with checker only")
ok([m.name for m in sfe.materials.final_materials(S)] == ["I", "II"], "In FBX: I, II")
ok(any(i.obj_name == "SM_Asset_2" and "Checker modifier ignored" in i.message for i in S.issues), "checker modifier reported")
ok(mod.show_viewport, "modifier back on after scan")
draw_all(sfe.ui.classes, C, ok)

print("== assign I to the object that only had the checker")
bpy.ops.shipmesh.assign_material(obj_name="SM_Asset_1", material="I")
ok([s.material for s in a.material_slots] == [I], "Zen generic material replaced by I")
ok(not sfe.materials.nomat_list(S) and not any(i.severity == "ERROR" for i in S.issues),
   "nothing without material, no errors")

print("== export -> exactly 2 materials for Painter")
S.file_name = "assets"
res = bpy.ops.shipmesh.export()
ok(res == {"FINISHED"}, "exported")
ok(mod.show_viewport and len(I.node_tree.links) == links_I and len(II.node_tree.links) == links_II,
   "modifier + checker links restored")
before = set(bpy.data.materials)
bpy.ops.import_scene.fbx(filepath=os.path.join(OUT, "assets.fbx"))
new_mats = sorted(strip(m.name) for m in bpy.data.materials if m not in before)
ok(new_mats == ["I", "II"], f"FBX materials: {new_mats}")
sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
