"""Cinema 4D Link: Blender sends FBX with textures; the C4D plugin (stand-in c4d module)
merges it under a null, swaps it in place next time and keeps existing materials."""
import os, sys, tempfile, importlib.util
_T = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(_T)); sys.path.insert(0, _T)
LINK = tempfile.mkdtemp()
os.environ["SHIPMESH_LINK_DIR"] = LINK
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from shipmesh import link, link_c4d
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

tex = os.path.join(tempfile.mkdtemp(), "crate_basecolor.png")
img = bpy.data.images.new("crate", 4, 4); img.filepath_raw = tex; img.file_format = "PNG"; img.save()
bpy.ops.mesh.primitive_cube_add(); crate = C.active_object; crate.name = "Crate"
mat = bpy.data.materials.new("M_Crate"); mat.use_nodes = True; crate.data.materials.append(mat)
t = mat.node_tree.nodes.new("ShaderNodeTexImage"); t.image = img
mat.node_tree.links.new(t.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
for o in C.view_layer.objects: o.select_set(o == crate)
C.view_layer.objects.active = crate
bpy.ops.shipmesh.scan()

print("== Send")
r = bpy.ops.shipmesh.send_to_c4d()
msgs = link.receive("c4d")
ok(r == {"FINISHED"} and len(msgs) == 1 and msgs[0][1]["mesh"].endswith("Crate.c4d.fbx"), f"message + FBX ({r})")
with open(msgs[0][1]["mesh"], "rb") as f:
    data = f.read()
ok(os.path.basename(tex).encode() in data and os.path.dirname(tex).encode() in data, "FBX carries the texture's full path")

print("== Install into every C4D version")
appdata = tempfile.mkdtemp()
for v in ("Maxon Cinema 4D 2026_1ABCDC12", "Maxon Cinema 4D 2027_C7F976AA", "Maxon ZBrush 2026_X"):
    os.makedirs(os.path.join(appdata, "Maxon", v, "plugins"))
os.environ["APPDATA"] = appdata
link_c4d.prefs_dirs.__globals__["os"].name  # noqa - just to make sure the module is loaded
if os.name != "nt":
    _orig = link_c4d.prefs_dirs
    import glob as _g
    link_c4d.prefs_dirs = lambda: sorted(d for d in _g.glob(os.path.join(appdata, "Maxon", "Maxon Cinema 4D *")))
ok(not link_c4d.installed(), "not installed yet")
bpy.ops.shipmesh.install_c4d_link()
paths = link_c4d.plugin_paths()
ok(len(paths) == 2 and all(os.path.isfile(p) for p in paths), f"installed for 2026 and 2027, not ZBrush: {paths}")
with open(paths[0], "w") as f: f.write('PLUGIN_VERSION = "0.0.1"\n')
ok(link_c4d.auto_update() and link_c4d._version_of(paths[0]) == link_c4d._version_of(link_c4d.plugin_source()), "stale copy refreshed")

print("== C4D plugin with a stand-in c4d")
class Node:
    def __init__(self, name=""):
        self.name = name; self.parent = None; self.kids = []; self.doc = None; self.tags = []; self.mg = "M"
    def _list(self): return self.parent.kids if self.parent else self.doc.objs
    def GetName(self): return self.name
    def SetName(self, n): self.name = n
    def GetNext(self):
        l = self._list(); i = l.index(self); return l[i + 1] if i + 1 < len(l) else None
    def GetDown(self): return self.kids[0] if self.kids else None
    def Remove(self): self._list().remove(self); self.parent = None
    def InsertUnderLast(self, p): self.parent = p; self.doc = p.doc; p.kids.append(self)
    def InsertBefore(self, o): self.doc = o.doc; self.parent = o.parent; l = o._list(); l.insert(l.index(o), self)
    def GetTags(self): return list(self.tags)
    def GetMg(self): return self.mg
    def SetMg(self, m): self.mg = m
class Mat:
    def __init__(self, doc, name): self.doc = doc; self.name = name
    def GetName(self): return self.name
    def Remove(self): self.doc.mats.remove(self)
class Tag(dict):
    def GetType(self): return 5616
class Doc:
    def __init__(self): self.objs = []; self.mats = []
    def GetFirstObject(self): return self.objs[0] if self.objs else None
    def GetMaterials(self): return list(self.mats)
    def InsertObject(self, o): o.doc = self; o.parent = None; self.objs.insert(0, o)
DOC = Doc()
class Docs:
    merged = []
    def GetActiveDocument(self): return DOC
    def MergeDocument(self, doc, path, flags, _x):
        self.merged.append(path)
        m = Mat(doc, "M_Crate"); doc.mats.append(m)
        o = Node("Crate"); t = Tag(); t[1] = m; o.tags.append(t); doc.InsertObject(o)
        return True
class FakeC4D:
    SCENEFILTER_OBJECTS = 1; SCENEFILTER_MATERIALS = 2; Onull = 5140; Ttexture = 5616; TEXTURETAG_MATERIAL = 1
    events = 0
    def BaseObject(self, kind): return Node()
    def EventAdd(self): FakeC4D.events += 1
spec = importlib.util.spec_from_file_location("shipmesh_c4d_plugin", link_c4d.plugin_source(),
                                              loader=importlib.machinery.SourceFileLoader("shipmesh_c4d_plugin", link_c4d.plugin_source()))
plug = importlib.util.module_from_spec(spec); spec.loader.exec_module(plug)
logs = []
core = plug.LinkCore(FakeC4D(), Docs(), logs.append)
ok(core.poll() == 1, "message handled")
top = [o.GetName() for o in DOC.objs]
ok(top == ["ShipMesh Crate"] and DOC.objs[0].kids[0].GetName() == "Crate", f"under a null: {top}")
DOC.mats[0].name = "M_Crate"; DOC.mats[0].edited = True
DOC.objs[0].mg = "moved"
bpy.ops.shipmesh.send_to_c4d(); core.poll()
nulls = [o for o in DOC.objs if o.GetName() == "ShipMesh Crate"]
ok(len(nulls) == 1 and len(nulls[0].kids) == 1 and nulls[0].mg == "moved", "swapped in place, where you moved it")
ok(len(DOC.mats) == 1 and getattr(DOC.mats[0], "edited", False), "your edited material kept, new copy dropped")
ok(nulls[0].kids[0].tags[0][1] is DOC.mats[0], "texture tag points at the kept material")
ok("Updated 'Crate'" in logs[-1] and "kept 1 material" in logs[-1], f"log: {logs[-1]}")
print("== C4D swaps in another document right after start -> imported there too")
DOC2 = Doc(); _orig_doc = DOC
Docs.GetActiveDocument = lambda self: DOC2
ok(core.check_document_swap() and [o.GetName() for o in DOC2.objs] == ["ShipMesh Crate"], "re-imported into the new document")
ok(not core.check_document_swap(), "only once")
core.started -= plug.STARTUP_WINDOW + 1
core.last_import = ({"key": "Crate", "mesh": "x"}, _orig_doc)
Docs.GetActiveDocument = lambda self: Doc()
ok(not core.check_document_swap(), "long after start: left alone")
plug.write_status("c4d", {"plugin": plug.PLUGIN_VERSION})
ok(link.alive("c4d") and link_c4d.launch_if_needed("")[1] == "", "heartbeat seen by Blender")

print("== Apps start without Blender's OCIO / Python variables")
os.environ["OCIO"] = "C:/Blender/config.ocio"; os.environ["PYTHONPATH"] = "x"; os.environ["SHIPMESH_KEEP"] = "1"
env = link.clean_env()
ok("OCIO" not in env and "PYTHONPATH" not in env and env.get("SHIPMESH_KEEP") == "1", "OCIO and PYTHON* dropped, the rest kept")
import subprocess as _sp
seen = []
_orig = _sp.Popen
_sp.Popen = lambda *a, **k: seen.append(k.get("env")) or type("P", (), {"pid": 1})()
link_c4d._running = lambda: False; link_c4d._launched[0] = 0
_alive = link.alive; link.alive = lambda app, *a: False
link_c4d.c4d_executable = lambda p="": sys.executable
link_c4d.launch_if_needed("")
_sp.Popen = _orig; link.alive = _alive
ok(seen and seen[0] is not None and "OCIO" not in seen[0], "C4D started with the clean environment")
del os.environ["OCIO"]

sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
sys.exit(1 if FAIL else 0)
