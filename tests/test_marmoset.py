"""Marmoset Toolbag Link: Blender sends (render / bake), the Toolbag plugin (with a stand-in
for the mset API) puts the mesh into the scene or a Baker."""
import os, sys, tempfile, importlib
_T = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(_T)); sys.path.insert(0, _T)
LINK = tempfile.mkdtemp()
os.environ["SHIPMESH_LINK_DIR"] = LINK
os.environ["SHIPMESH_NO_AUTOSTART"] = "1"
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from shipmesh import link, link_marmoset
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

# ---- scene: textured crate + low/high pair ----
tex_dir = tempfile.mkdtemp()
def image(name):
    img = bpy.data.images.new(name, 4, 4)
    path = os.path.join(tex_dir, name + ".png")
    img.filepath_raw = path; img.file_format = "PNG"; img.save()
    return img
bpy.ops.mesh.primitive_cube_add(); crate = C.active_object; crate.name = "Crate"
mat = bpy.data.materials.new("M_Crate"); mat.use_nodes = True; crate.data.materials.append(mat)
nt = mat.node_tree; bsdf = nt.nodes["Principled BSDF"]
t = nt.nodes.new("ShaderNodeTexImage"); t.image = image("crate_basecolor"); nt.links.new(t.outputs["Color"], bsdf.inputs["Base Color"])
t = nt.nodes.new("ShaderNodeTexImage"); t.image = image("crate_rough"); nt.links.new(t.outputs["Color"], bsdf.inputs["Roughness"])
t = nt.nodes.new("ShaderNodeTexImage"); t.image = image("crate_normal")
nm = nt.nodes.new("ShaderNodeNormalMap"); nt.links.new(t.outputs["Color"], nm.inputs["Color"]); nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
sep = nt.nodes.new("ShaderNodeSeparateColor"); t = nt.nodes.new("ShaderNodeTexImage"); t.image = image("crate_orm")
nt.links.new(t.outputs["Color"], sep.inputs["Color"]); nt.links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])

print("== Textures read from the material")
maps = link_marmoset.material_maps([crate])["M_Crate"]
ok({k: os.path.basename(v) for k, v in maps.items()} == {"albedo": "crate_basecolor.png", "roughness": "crate_rough.png",
   "normal": "crate_normal.png", "metalness": "crate_orm.png"}, f"maps: {maps}")

print("== Render send")
for o in C.view_layer.objects: o.select_set(o == crate)
C.view_layer.objects.active = crate
bpy.ops.shipmesh.scan()
r = bpy.ops.shipmesh.send_to_marmoset(mode="RENDER")
msgs = link.receive("marmoset")
ok(r == {"FINISHED"} and len(msgs) == 1, f"one message for Toolbag ({r})")
msg = msgs[0][1]
ok(msg["mode"] == "RENDER" and msg["key"] == "Crate" and os.path.isfile(msg["mesh"]), f"mesh on disk: {msg['mesh']}")
ok(msg["materials"]["M_Crate"]["albedo"].endswith("crate_basecolor.png"), "materials travel with it")

print("== Bake send: picking the low brings its high")
bpy.ops.mesh.primitive_cube_add(location=(4, 0, 0)); low = C.active_object; low.name = "Box_low"
bpy.ops.mesh.primitive_uv_sphere_add(location=(4, 0, 0)); high = C.active_object; high.name = "Box_high"
for o in C.view_layer.objects: o.select_set(o == low)
C.view_layer.objects.active = low
r = bpy.ops.shipmesh.send_to_marmoset(mode="BAKE")
bm = [m for _p, m in link.receive("marmoset") if m.get("mode") == "BAKE"]
ok(r == {"FINISHED"} and bm and bm[0]["key"] == "Box" and bm[0]["mesh"].endswith("Box.bake.fbx"), "bake message, key from the part name")
before = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=bm[0]["mesh"])
names = sorted(o.name for o in bpy.data.objects if o not in before)
ok(any(n.startswith("Box_low") for n in names) and any(n.startswith("Box_high") for n in names), f"low and high in the file: {names}")
for o in list(bpy.data.objects):
    if o not in before: bpy.data.objects.remove(o)
for o in C.view_layer.objects: o.select_set(o == crate)
C.view_layer.objects.active = crate
n_obj = len(bpy.data.objects)
r = bpy.ops.shipmesh.send_to_marmoset(mode="BAKE")
lm = [m for _p, m in link.receive("marmoset") if m.get("key") == "Crate" and m.get("mode") == "BAKE"]
ok(r == {"FINISHED"} and lm and lm[-1]["low_to_low"] == ["Crate"], "no high poly: low to low, like Painter")
ok(len(bpy.data.objects) == n_obj and crate.name == "Crate", "temporary copies gone, name restored")
before = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=lm[-1]["mesh"])
names = sorted(o.name for o in bpy.data.objects if o not in before)
ok(names == ["Crate_high", "Crate_low"], f"the low goes as its own high: {names}")
for o in list(bpy.data.objects):
    if o not in before: bpy.data.objects.remove(o)
for pth, mm in link.receive("marmoset"):
    if mm.get("key") == "Crate" and mm.get("mode") == "BAKE": link.done(pth)

print("== Plugin install and auto-update")
pdir = tempfile.mkdtemp()
link_marmoset.plugins_dir = lambda: pdir
ok(not link_marmoset.installed(), "not installed yet")
bpy.ops.shipmesh.install_marmoset_link()
ok(os.path.isfile(os.path.join(pdir, "ShipMesh Link.py")), "installed as 'ShipMesh Link.py'")
with open(os.path.join(pdir, "ShipMesh Link.py"), "w") as f: f.write('PLUGIN_VERSION = "0.0.1"\n')
ok(link_marmoset.auto_update() and link_marmoset._version_of(link_marmoset.plugin_path())
   == link_marmoset._version_of(link_marmoset.plugin_source()), "old copy refreshed")
ok(link_marmoset.launch_if_needed("")[1] != "", "not running: tells what to do")

print("== Toolbag plugin with a stand-in mset")
sys.path.insert(0, os.path.join(os.path.dirname(_T), "shipmesh", "companions", "marmoset"))
class Obj:
    def __init__(self, name): self.name = name; self.alive = True
    def destroy(self): self.alive = False; FAKE.objects.remove(self)
class Baker(Obj):
    def __init__(self): super().__init__("Baker"); FAKE.objects.append(self); self.loaded = None
    def importModel(self, p): self.loaded = p
class Sub:
    def __init__(self): self.fields = {}
    def setField(self, k, v): self.fields[k] = v
class Mat:
    def __init__(self, name): self.name = name; self.subs = {}
    def setSubroutine(self, cat, name): self.subs[cat] = (name, Sub())
    def getSubroutine(self, cat): return self.subs[cat][1]
class Tex:
    def __init__(self, path): self.path = path
class FakeMset:
    BakerObject = Baker; Texture = Tex
    def __init__(self): self.objects = []; self.materials = [Mat("M_Crate")]; self.framed = 0
    def getAllObjects(self): return list(self.objects)
    def getAllMaterials(self): return list(self.materials)
    def importModel(self, path): o = Obj("imported"); self.objects.append(o); return o
    def frameScene(self): self.framed += 1
FAKE = FakeMset()
import shipmesh_marmoset as tb
logs = []
core = tb.LinkCore(FAKE, logs.append)
ok(core.poll() == 2, "both waiting messages handled")
ok(True, "-")
names = [o.name for o in FAKE.objects]
ok("ShipMesh Crate" in names and "ShipMesh Box Baker" in names, f"scene object and Baker: {names}")
sub = FAKE.materials[0].getSubroutine("albedo")
ok(sub.fields["Albedo Map"].path.endswith("crate_basecolor.png"), "albedo map set on M_Crate")
ok(FAKE.materials[0].getSubroutine("surface").fields.get("Flip Y") is False, "normal map read as OpenGL")
ok(FAKE.materials[0].subs["reflectivity"][0] == "Metalness", "metalness workflow")
baker = [o for o in FAKE.objects if o.name == "ShipMesh Box Baker"][0]
ok(baker.loaded.endswith("Box.bake.fbx") and baker.outputPath.endswith(os.path.join("bake", "Box.png")), "Baker loaded, output next to the asset")
ok(FAKE.framed == 1, "view framed once")
for o in C.view_layer.objects: o.select_set(o == crate)
C.view_layer.objects.active = crate
bpy.ops.shipmesh.send_to_marmoset(mode="RENDER")
core.poll()
crates = [o for o in FAKE.objects if o.name == "ShipMesh Crate"]
ok(len(crates) == 1 and FAKE.framed == 1, "sent again: swapped in place, view not reset")
ok(any("Updated 'Crate'" in l for l in logs), f"log: {logs[-1]}")
FAKE.materials.clear()
bpy.ops.shipmesh.send_to_marmoset(mode="RENDER"); core.poll()
ok("not in the scene" in logs[-1], f"missing material explained: {logs[-1]}")

print("== Status")
tb.write_status("marmoset", {"plugin": tb.PLUGIN_VERSION})
ok(link.alive("marmoset") and link_marmoset.launch_if_needed("")[1] == "", "plugin heartbeat seen by Blender")

sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
sys.exit(1 if FAIL else 0)
