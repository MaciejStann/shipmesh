"""ShipMesh Link, Blender <-> Maya. The Maya side is the real plugin logic (LinkCore) on a
stand-in for maya.cmds; Maya's FBX export is played by Blender writing FBX with Maya's names."""
import os, sys, tempfile
import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
LINK = tempfile.mkdtemp()
os.environ["SHIPMESH_LINK_DIR"] = LINK
os.environ["MAYA_APP_DIR"] = tempfile.mkdtemp()
os.environ["SHIPMESH_GOZ_DIR"] = tempfile.mkdtemp()
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from shipmesh import link, link_blender, link_maya
from fakeui import draw_all
sys.path.insert(0, os.path.join(os.path.dirname(_T), "shipmesh", "companions", "maya"))
import shipmesh_maya as plugin  # the file that gets installed into Maya
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)


class FakeMaya:
    """maya.cmds stand-in. Exporting plays Maya: the Blender scene is written as FBX under
    Maya's node names, with the edits a Maya user would make."""
    def __init__(self):
        self.imports, self.info, self.selected, self.edit = [], {}, [], None
    def import_fbx(self, path, skins=True): self.imports.append((path, skins))
    def selection(self): return list(self.selected)
    def with_skeleton(self, nodes): return list(nodes) + (["Rig"] if "Rig" not in nodes else [])
    def scene_get(self, k): return self.info.get(k, "")
    def scene_set(self, k, v): self.info[k] = v
    def export_fbx(self, path, nodes, take):
        names = {plugin_name: bl for plugin_name, bl in json_names(self).items()}
        objs = [bpy.data.objects[names.get(n, n)] for n in nodes if names.get(n, n) in bpy.data.objects]
        undo = {o: o.name for o in objs}
        for o in objs: o.name = link_maya.maya_name(o.name) + "_tmp_"   # free the names first
        for o in objs: o.name = o.name[:-5]
        if self.edit: self.edit()
        for o in bpy.context.view_layer.objects: o.select_set(o in objs)
        units = self.info.get("shipmesh_units", "REAL")  # Maya writes cm, Y up, clean transforms
        bpy.ops.export_scene.fbx(filepath=path, use_selection=True, object_types={"MESH", "ARMATURE"},
                                 bake_anim="anim" in take, add_leaf_bones=False,
                                 global_scale=0.01 if units == "UNIT" else 1.0,
                                 bake_space_transform="rig" not in take)
        if self.edit: self.edit(undo=True)
        for o, n in undo.items(): o.name = n


def json_names(api):
    import json
    return json.loads(api.info.get("shipmesh_names") or "{}")


print("== Install into Maya (every version: maya/scripts + userSetup.py)")
scripts = link_maya.scripts_dir(); os.makedirs(scripts)
open(os.path.join(scripts, "userSetup.py"), "w").write("print('my own setup')\n")
link_maya.install(); link_maya.install()
setup = open(os.path.join(scripts, "userSetup.py")).read()
ok(os.path.isfile(os.path.join(scripts, "shipmesh_maya.py")) and link_maya.installed(), "plugin copied")
ok(setup.count(link_maya.USERSETUP_BEGIN) == 1 and "my own setup" in setup, "userSetup: one block, own lines kept")
ok("shipmesh_maya.start()" in setup, "starts the plugin")

print("== Scene: skinned mesh with two materials")
bpy.ops.object.armature_add(location=(0, 0, 0)); rig = C.active_object; rig.name = "Rig"
bpy.ops.mesh.primitive_cube_add(location=(0, 0, 1)); cube = C.active_object; cube.name = "Tsuba low.001"
iron, gold = bpy.data.materials.new("M_Iron"), bpy.data.materials.new("M_Gold")
iron.use_nodes = True
iron.node_tree.nodes.new("ShaderNodeTexImage").name = "MyPaint"
cube.data.materials.append(iron); cube.data.materials.append(gold)
for i, f in enumerate(cube.data.polygons): f.material_index = i % 2
cube.parent = rig
mod = cube.modifiers.new("Armature", "ARMATURE"); mod.object = rig
vg = cube.vertex_groups.new(name="Bone"); vg.add(list(range(8)), 1.0, "REPLACE")
cube.modifiers.new("Bevel", "BEVEL")

print("== Send to Maya")
for o in C.view_layer.objects: o.select_set(o == cube)
C.view_layer.objects.active = cube
S.maya_send = {"materials", "rig"}
res = bpy.ops.shipmesh.send_to_maya()
msgs = plugin.receive("maya")
ok(res == {"FINISHED"} and len(msgs) == 1 and msgs[0][1]["action"] == "scene", "message for Maya")
m = msgs[0][1]
ok(os.path.isfile(m["fbx"]) and m["names"].get("Tsuba_low_001") == "Tsuba low.001" and "Rig" in m["names"],
   f"FBX + Maya names, rig came along: {m['names']}")
ok(set(m["take"]) == {"mesh", "materials", "rig"}, f"what was sent: {m['take']}")

print("== Maya receives (merge import)")
api = FakeMaya(); logs = []
core = plugin.LinkCore(api, log=logs.append)
core.poll()
ok(api.imports == [(m["fbx"], True)] and plugin.receive("maya") == [], "FBX imported with skins, message done")
ok(api.info["shipmesh_key"] == m["key"] and api.info["shipmesh_reply_to"] == link_blender.INSTANCE, "scene remembers")
ok(plugin.read_status if False else plugin.alive("maya"), "Maya heartbeat")

print("== Maya started by Blender swaps in a new scene right after the import -> imported again")
n = len(api.imports)
ok(core.on_new_scene() and len(api.imports) == n + 1 and api.imports[-1][0] == m["fbx"], "re-imported into the new scene")
ok(api.info["shipmesh_key"] == m["key"], "new scene remembers the asset too")
ok(not core.on_new_scene() and len(api.imports) == n + 1, "only once")
core.started -= plugin.STARTUP_WINDOW + 1
core.last_import = ({"fbx": m["fbx"]}, 0)
ok(not core.on_new_scene(), "long after start: a new scene stays empty")

print("== Maya sends back: geometry moved, materials kept unless asked")
def edit(undo=False):
    for v in cube.data.vertices: v.co.z += (-0.5 if undo else 0.5)
api.edit = edit
api.selected = ["Tsuba_low_001"]
core.take = {"rig"}
n_obj, n_mat = len(bpy.data.objects), len(bpy.data.materials)
z_before = max(v.co.z for v in cube.data.vertices)
S.maya_take = {"mesh", "rig", "anim"}            # materials not taken
fbx = core.send_to_blender()
link_blender.poll()
ok(len(bpy.data.objects) == n_obj, f"no copies ({len(bpy.data.objects)} objects)")
ok(bpy.data.objects.get("Tsuba low.001") is cube and max(v.co.z for v in cube.data.vertices) > z_before + 0.4,
   "same Blender object, Maya's geometry")
ok(len(bpy.data.materials) == n_mat and "MyPaint" in iron.node_tree.nodes and cube.data.materials[0] == iron,
   "materials untouched (not taken)")
ok(cube.modifiers.get("Bevel") and next(mm for mm in cube.modifiers if mm.type == "ARMATURE").object == bpy.data.objects["Rig"],
   "modifiers kept, skin bound to the rig")
ok(cube.vertex_groups.get("Bone") is not None, "vertex groups back")
ok(len([o for o in bpy.data.objects if o.type == "ARMATURE"]) == 1, "one rig")
ok("Maya:" in link_blender.state["last"], link_blender.state["last"])

print("== Materials taken when ticked")
S.maya_take = {"mesh", "materials"}
core.take = {"materials"}
api.edit = None
core.send_to_blender()
link_blender.poll()
mats = [mm.name for mm in cube.data.materials]
ok(mats == ["M_Iron", "M_Gold"] and len(bpy.data.materials) == n_mat, f"same names, no .001: {mats}")
ok(cube.data.materials[0] is not iron or "MyPaint" not in cube.data.materials[0].node_tree.nodes,
   "M_Iron is now Maya's version")

print("== Animation: taken only when ticked on both sides")
cube.animation_data_clear()
cube.location.x = 0; cube.keyframe_insert("location", frame=1)
cube.location.x = 2; cube.keyframe_insert("location", frame=10)
maya_act = cube.animation_data.action; maya_act.use_fake_user = True
cube.animation_data_clear()                           # Blender's own copy has none; Maya's has
core.take = {"anim"}
def anim_edit(undo=False):
    ad = cube.animation_data_create()
    ad.action = None if undo else maya_act
    if not undo and hasattr(ad, "action_slot") and maya_act.slots:
        ad.action_slot = maya_act.slots[0]          # Blender 4.4+: slotted actions
api.edit = anim_edit
n_act = len(bpy.data.actions)
S.maya_take = {"mesh"}
core.send_to_blender(); link_blender.poll()
ok(not (cube.animation_data and cube.animation_data.action) and len(bpy.data.actions) == n_act,
   "animation not ticked in Blender: none taken, nothing left behind")
S.maya_take = {"mesh", "anim"}
core.send_to_blender(); link_blender.poll()
ok(cube.animation_data and cube.animation_data.action is not None
   and getattr(cube.animation_data, "action_slot", True) is not None, "ticked: action (and its slot) on the same object")
api.edit = None; cube.animation_data_clear()

print("== Size in Maya: clean transforms, real size or 1:1")
import math
sys.path.insert(0, os.path.join(os.path.dirname(bpy.__file__), bpy.app.version_string[:3], "scripts", "addons_core"))
from io_scene_fbx import parse_fbx
def fbx_info(p):
    root, _ = parse_fbx.parse(p); out = {}
    for e in root.elems:
        if e.id == b"Objects":
            for o in e.elems:
                for x in (o.elems if o.id in (b"Model", b"Geometry") else []):
                    if x.id == b"Vertices": out["vmax"] = max(x.props[0])
                    if x.id == b"Properties70":
                        for q in x.elems:
                            if q.props[0] in (b"Lcl Scaling", b"Lcl Rotation"): out[q.props[0].decode()] = list(q.props[-3:])
    return out
bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 8, 0)); box = C.active_object; box.name = "Box"
for o in C.view_layer.objects: o.select_set(o == box)
C.view_layer.objects.active = box
for units, vmax in (("REAL", 100.0), ("UNIT", 1.0)):
    S.maya_units = units; S.maya_send = set()
    bpy.ops.shipmesh.send_to_maya()
    path, msg = plugin.receive("maya")[-1]
    info = fbx_info(msg["fbx"])
    ok(math.isclose(info["vmax"], vmax, rel_tol=1e-4) and "Lcl Scaling" not in info and "Lcl Rotation" not in info,
       f"{units}: cube 2 m -> vertices up to {info['vmax']}, scale 1, no rotation")
    core.poll()
    dims = tuple(box.dimensions)
    api.selected = ["Box"]; core.take = set(); S.maya_take = {"mesh"}
    core.send_to_blender(); link_blender.poll()
    ok(all(math.isclose(a, b, rel_tol=1e-4) for a, b in zip(box.dimensions, dims))
       and math.isclose(box.scale[0], 1.0) and math.isclose(box.rotation_euler[0], 0.0, abs_tol=1e-6),
       f"{units}: back at the same size, scale 1, no rotation")
S.maya_units = "REAL"

print("== Something new from Maya -> added")
bpy.ops.mesh.primitive_cylinder_add(location=(5, 0, 0)); cyl = C.active_object; cyl.name = "pCylinder1"
api.selected = ["pCylinder1"]
core.send_to_blender()
bpy.data.objects.remove(cyl)
link_blender.poll()
new = bpy.data.objects.get("pCylinder1")
ok(new is not None and new.users_collection[0].name == link_maya.COLLECTION, "into 'ShipMesh from Maya'")

print("== Auto-receive off: waits")
S.maya_auto_receive = False
api.selected = ["pCylinder1"]
core.send_to_blender()
link_blender.poll()
ok(link_blender.state["waiting"] == 1, "1 waiting")
S.maya_auto_receive = True
link_blender.poll()
ok(link_blender.state["waiting"] == 0, "taken when switched on")

print("== Maya commands the plugin issues (maya.cmds / maya.mel stand-ins)")
import types
calls = []
cmds = types.SimpleNamespace(
    pluginInfo=lambda *a, **k: False, loadPlugin=lambda *a, **k: calls.append(("loadPlugin", a)),
    ls=lambda *a, **k: ["|old_sel"], select=lambda *a, **k: calls.append(("select", a, k)),
    fileInfo=lambda *a, **k: [], listHistory=lambda *a, **k: [], listRelatives=lambda *a, **k: None,
    skinCluster=lambda *a, **k: [])
mel = types.SimpleNamespace(eval=lambda c: calls.append(c))
sys.modules["maya"] = types.SimpleNamespace(cmds=cmds, mel=mel)
sys.modules["maya.cmds"], sys.modules["maya.mel"] = cmds, mel
mapi = plugin.MayaAPI()
mapi.import_fbx("C:\\x\\a.fbx", skins=False)
ok("FBXImportMode -v merge" in calls and "FBXImportSkins -v false" in calls and 'FBXImport -f "C:/x/a.fbx"' in calls,
   "import: merge mode, skins off, forward slashes")
calls.clear()
mapi.export_fbx("C:/x/b.fbx", ["Tsuba_low_001"], {"rig"})
ok("FBXExportSkins -v true" in calls and 'FBXProperty "Export|IncludeGrp|Animation" -v false' in calls
   and 'FBXExport -f "C:/x/b.fbx" -s' in calls, "export: skins on, animation off, selection only")
ok(("select", (["Tsuba_low_001"],), {"replace": True}) in calls and ("select", (["|old_sel"],), {"replace": True}) in calls,
   "selection restored after export")

print("== Starting Maya: started once, otherwise a reason")
import subprocess as _sp
started = []
real_popen = link_maya.subprocess.Popen
link_maya.subprocess.Popen = lambda *a, **k: started.append(a)
link.write_status("maya", {"closed": True})
link_maya.maya_running = lambda: False
link_maya.maya_executable = lambda: "C:/Program Files/Autodesk/Maya2027/bin/maya.exe"
link_maya._launched[0] = 0.0
ok(link_maya.launch_if_needed() == (True, "starting Maya") and len(started) == 1, "closed Maya -> started")
ok(link_maya.launch_if_needed() == (False, "Maya is starting") and len(started) == 1, "second click: no second Maya")
link_maya._launched[0] = 0.0
link_maya.maya_executable = lambda: ""
ok("maya.exe not found" in link_maya.launch_if_needed()[1], "no maya.exe -> says so")
link_maya.maya_running = lambda: True
ok("does not answer" in link_maya.launch_if_needed()[1], "running without the plugin -> says so")
link_maya.subprocess.Popen = real_popen
plugin.write_status("maya", {"plugin": plugin.PLUGIN_VERSION})

print("== Panel")
draw_all([c for c in sfe.ui.classes if c.__name__ in ("SHIPMESH_PT_link", "SHIPMESH_PT_link_maya")], C, ok)

sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
