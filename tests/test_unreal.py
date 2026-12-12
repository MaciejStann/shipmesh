"""Unreal Link: Blender sends FBX with textures; the editor script (stand-in unreal module)
imports into /Game/ShipMesh/<name>, places it once, reimports next time."""
import os, sys, tempfile, importlib.util, importlib.machinery
_T = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(_T)); sys.path.insert(0, _T)
os.environ["SHIPMESH_LINK_DIR"] = tempfile.mkdtemp()
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from shipmesh import link, link_unreal
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

pydir = tempfile.mkdtemp()
link_unreal.python_dir = lambda: pydir
print("== Install keeps your own init_unreal.py lines")
with open(os.path.join(pydir, "init_unreal.py"), "w") as f: f.write("print('mine')\n")
bpy.ops.mesh.primitive_cube_add(); crate = C.active_object; crate.name = "Crate"
_texdir = tempfile.mkdtemp()
_mat = bpy.data.materials.new("M_Crate"); _mat.use_nodes = True; crate.data.materials.append(_mat)
for _sock, _nm in (("Base Color", "crate_bc"), ("Normal", "crate_n")):
    _img = bpy.data.images.new(_nm, 4, 4); _img.filepath_raw = os.path.join(_texdir, _nm + ".png"); _img.file_format = "PNG"; _img.save()
    _t = _mat.node_tree.nodes.new("ShaderNodeTexImage"); _t.image = _img
    if _sock == "Normal":
        _n = _mat.node_tree.nodes.new("ShaderNodeNormalMap"); _mat.node_tree.links.new(_t.outputs["Color"], _n.inputs["Color"])
        _mat.node_tree.links.new(_n.outputs["Normal"], _mat.node_tree.nodes["Principled BSDF"].inputs["Normal"])
    else:
        _mat.node_tree.links.new(_t.outputs["Color"], _mat.node_tree.nodes["Principled BSDF"].inputs[_sock])
for o in C.view_layer.objects: o.select_set(o == crate)
C.view_layer.objects.active = crate
bpy.ops.shipmesh.scan()
try:
    r = bpy.ops.shipmesh.send_to_unreal()
except RuntimeError:
    r = {"CANCELLED"}
ok(r == {"CANCELLED"}, "not installed: refused with a hint")
bpy.ops.shipmesh.install_unreal_link(); bpy.ops.shipmesh.install_unreal_link()
init = open(os.path.join(pydir, "init_unreal.py")).read()
ok("print('mine')" in init and init.count(link_unreal.INIT_BEGIN) == 1 and "shipmesh_unreal.start()" in init,
   "hook added once, own line kept")
ok(link_unreal.installed(), "module installed")

print("== Send")
r = bpy.ops.shipmesh.send_to_unreal()
msgs = link.receive("unreal")
ok(r == {"FINISHED"} and len(msgs) == 1 and msgs[0][1]["mesh"].endswith("Crate.ue.fbx"), "message + FBX")

print("== Editor script with a stand-in unreal")
class Props:
    def __init__(self): self.p = {}
    def set_editor_property(self, k, v): self.p[k] = v
    def get_editor_property(self, k): return self.p.get(k)
class Task(Props): pass
class SMData(Props): pass
class FbxUI(Props):
    def __init__(self): super().__init__(); self.p["static_mesh_import_data"] = SMData()
class StaticMesh: pass
class Material: pass
DB = {}
class Lib:
    synced = []
    @staticmethod
    def does_asset_exist(p): return p in DB
    @staticmethod
    def load_asset(p): return DB.get(p)
    @staticmethod
    def sync_browser_to_objects(paths): Lib.synced.append(paths)
    @staticmethod
    def save_loaded_asset(a): return True
class Slot(Props):
    def __init__(self, name): super().__init__(); self.p["material_slot_name"] = name
class StaticMesh(Props):
    def __init__(self): super().__init__(); self.p["static_materials"] = [Slot("M_Crate"), Slot("Other")]; self.set_to = {}
    def set_material(self, i, m): self.set_to[i] = m
class Texture(Props):
    def __init__(self, src): super().__init__(); self.src = src
class MI(Props):
    def __init__(self): super().__init__(); self.parent = None; self.tex = {}
class Tools:
    def import_asset_tasks(self, tasks):
        for t in tasks:
            fn = t.p["filename"]
            if fn.endswith(".fbx"):
                base = t.p["destination_path"] + "/" + t.p["destination_name"]
                DB[base] = StaticMesh(); DB[base + "_Mat"] = Material()
                t.p["imported_object_paths"] = [base, base + "_Mat"]
            else:
                base = t.p["destination_path"] + "/" + os.path.splitext(os.path.basename(fn))[0]
                DB[base] = Texture(fn); t.p["imported_object_paths"] = [base]
    def create_asset(self, name, path, cls, factory):
        DB[path + "/" + name] = obj = MI() if cls is MI else cls(); return obj
class Helpers:
    @staticmethod
    def get_asset_tools(): return Tools()
spawned = []
class ActorSub:
    def spawn_actor_from_object(self, obj, loc): spawned.append(obj)
class Node(Props): pass
class MEL:
    nodes = []; links = []
    @staticmethod
    def create_material_expression(mat, cls, x, y): n = Node(); MEL.nodes.append(n); return n
    @staticmethod
    def connect_material_property(node, out, prop): MEL.links.append((node.p["parameter_name"], out, prop))
    @staticmethod
    def recompile_material(m): pass
    @staticmethod
    def set_material_instance_parent(mi, p): mi.parent = p
    @staticmethod
    def set_material_instance_texture_parameter_value(mi, name, tex): mi.tex[name] = tex
class Enum:
    def __getattr__(self, k): return k
class FakeUE:
    AssetImportTask = Task; FbxImportUI = FbxUI; StaticMesh = StaticMesh
    MaterialEditingLibrary = MEL; Material = type("Material", (Props,), {}); MaterialFactoryNew = lambda: None
    MaterialInstanceConstant = MI; MaterialInstanceConstantFactoryNew = lambda: None
    MaterialExpressionTextureSampleParameter2D = object
    MaterialSamplerType = Enum(); MaterialProperty = Enum(); TextureCompressionSettings = Enum()
    EditorAssetLibrary = Lib; AssetToolsHelpers = Helpers; EditorActorSubsystem = ActorSub
    @staticmethod
    def get_editor_subsystem(cls): return cls()
    @staticmethod
    def Vector(*a): return a
src = link_unreal.module_source()
spec = importlib.util.spec_from_file_location("shipmesh_unreal_t", src, loader=importlib.machinery.SourceFileLoader("shipmesh_unreal_t", src))
plug = importlib.util.module_from_spec(spec); spec.loader.exec_module(plug)
logs = []
core = plug.LinkCore(FakeUE, logs.append)
ok(core.poll() == 1 and "/Game/ShipMesh/Crate/Crate" in DB, f"imported: {logs[-1]}")
sm = DB["/Game/ShipMesh/Crate/Crate"]
mi = DB.get("/Game/ShipMesh/Crate/Materials/MI_M_Crate")
ok(mi is not None and mi.parent is DB["/Game/ShipMesh/Materials/M_ShipMesh"], "material instance of M_ShipMesh made")
ok(set(mi.tex) == {"BaseColor", "Normal"} and mi.tex["Normal"].p.get("flip_green_channel") is True
   and mi.tex["Normal"].p.get("srgb") is False, f"textures on it, normal map read as OpenGL: {sorted(mi.tex)}")
ok(sm.set_to == {0: mi} and "1/2 material slot" in logs[-1], f"slot of the same name gets it: {logs[-1]}")
ok({l[0] for l in MEL.links} == {"BaseColor", "Normal", "Roughness", "Metallic"}, "master wired: 4 parameters")
import zlib as _z
png = open(os.path.join(link.root(), "ue_defaults", "T_ShipMesh_DefaultNormal.png"), "rb").read()
ok(png[:8] == b"\x89PNG\r\n\x1a\n" and _z.decompress(png[png.index(b"IDAT") + 4:png.index(b"IEND") - 8])[1:4] == bytes((128, 128, 255)),
   "default flat normal PNG is valid")
ok(len(spawned) == 1 and Lib.synced, "placed in the level once, shown in the Content Browser")
bpy.ops.shipmesh.send_to_unreal(); core.poll()
ok(len(spawned) == 1 and "Reimported 'Crate'" in logs[-1], f"second send reimports, no second actor: {logs[-1]}")
print("== Unreal sends back to Blender")
import shutil as _sh
src_fbx = msgs[0][1]["mesh"]
sm.get_path_name = lambda: "/Game/ShipMesh/Crate/Crate.Crate"
class EUL:
    @staticmethod
    def get_selected_assets(): return [sm]
class Exporter:
    @staticmethod
    def run_asset_export_task(task): _sh.copyfile(src_fbx, task.p["filename"]); return True
FakeUE.EditorUtilityLibrary = EUL; FakeUE.Exporter = Exporter; FakeUE.AssetExportTask = Task
FakeUE.StaticMeshExporterFBX = lambda: None; FakeUE.FbxExportOption = lambda: None
ok(core.send_selected() == ["Crate"], "selected mesh exported under its Blender name")
from shipmesh import link_blender
S.link_auto_receive = False
link_blender.poll()
ok(link_blender.state["waiting_by"].get("unreal") == 1, "waits in the Unreal row (Auto-receive off)")
n = len(bpy.data.objects)
bpy.ops.shipmesh.link_receive(source="unreal")
back = [o for o in bpy.data.objects if o.get("shipmesh_back") == "unreal:Crate"]
ok(back and bpy.data.collections.get("ShipMesh from Unreal") and crate.name == "Crate",
   f"imported into 'ShipMesh from Unreal', original kept: {link_blender.state['last']}")
core.send_selected(); bpy.ops.shipmesh.link_receive(source="unreal")
ok(len([o for o in bpy.data.objects if o.get("shipmesh_back") == "unreal:Crate"]) == len(back), "sent again: replaced, not doubled")
S.link_auto_receive = True

plug.write_status("unreal", {"plugin": plug.PLUGIN_VERSION})
ok(link.alive("unreal"), "heartbeat seen by Blender")
with open(os.path.join(pydir, "shipmesh_unreal.py"), "w") as f: f.write('PLUGIN_VERSION = "0.0.1"\n')
ok(link_unreal.auto_update() and link_unreal._version_of(os.path.join(pydir, "shipmesh_unreal.py")) == plug.PLUGIN_VERSION, "stale copy refreshed")

print("== Which project opens, and its plugins")
ue_user = tempfile.mkdtemp(); proj_dir = tempfile.mkdtemp()
a = os.path.join(proj_dir, "Katana_Showcase.uproject"); b = os.path.join(proj_dir, "MojProjekt.uproject")
import json as _j
_j.dump({"EngineAssociation": "5.7", "Plugins": [{"Name": "ModelingToolsEditorMode", "Enabled": True}]}, open(a, "w"))
_j.dump({"EngineAssociation": "5.7"}, open(b, "w"))
ini = os.path.join(ue_user, "5.7", "Saved", "Config", "WindowsEditor"); os.makedirs(ini)
open(os.path.join(ini, "EditorSettings.ini"), "w").write(
    f'RecentlyOpenedProjectFiles=(ProjectName="{a}",LastOpenTime=2026.11.19-10.42.23)\n'
    f'RecentlyOpenedProjectFiles=(ProjectName="{b}",LastOpenTime=2026.10.19-10.42.22)\n'
    'RecentlyOpenedProjectFiles=(ProjectName="C:/gone/Gone.uproject",LastOpenTime=2026.12.01-10.00.00)\n')
docs = tempfile.mkdtemp()
from shipmesh import link_blender as _lb
_lb.documents_dir = lambda: docs
own = link_unreal.link_project_path()
ok(link_unreal.project_path("") == own and "ShipMesh_Link" in own, "empty = ShipMesh's own project, not one of yours")
ok(link_unreal.project_path(b) == b, "picked project wins")
ok(link_unreal.missing_plugins(a) == ["PythonScriptPlugin", "EditorScriptingUtilities"], "plugins off detected")
link_unreal._editor_running = lambda: False
_alive = link.alive; link.alive = lambda app, *x: False
ok("needs" in link_unreal.launch_if_needed(a)[1], "won't open a picked project without Python - says what to do")
ok(link_unreal.enable_plugins(a) == ["PythonScriptPlugin", "EditorScriptingUtilities"] and not link_unreal.missing_plugins(a)
   and os.path.isfile(a + ".shipmesh-backup"), "enabled in the .uproject, backup kept")
ok(any(p["Name"] == "ModelingToolsEditorMode" for p in _j.load(open(a))["Plugins"]), "other plugins untouched")
import subprocess as _sp
seen = []; _orig = _sp.Popen
_sp.Popen = lambda args, **k: seen.append(args) or None
link_unreal._editor_for = lambda p: "UnrealEditor.exe"
started, why = link_unreal.launch_if_needed("")
_sp.Popen = _orig; link.alive = _alive
ok(started and seen and seen[0][1] == own and os.path.isfile(own), f"own empty project made and opened: {why}")
ok(not link_unreal.missing_plugins(own) and os.path.isdir(os.path.join(os.path.dirname(own), "Content")),
   "it has Python on and a Content folder")

sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
sys.exit(1 if FAIL else 0)
