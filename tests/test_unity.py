"""Unity Link (Blender side): FBX with Unity axes, textures listed, the editor script put into the
project (ShipMesh's own by default), Unity started with -projectPath."""
import os, sys, tempfile
_T = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(_T)); sys.path.insert(0, _T)
os.environ["SHIPMESH_LINK_DIR"] = tempfile.mkdtemp()
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from shipmesh import link, link_unity, link_blender
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

docs = tempfile.mkdtemp()
link_blender.documents_dir = lambda: docs
tex = os.path.join(tempfile.mkdtemp(), "crate_normal.png")
img = bpy.data.images.new("n", 4, 4); img.filepath_raw = tex; img.file_format = "PNG"; img.save()
bpy.ops.mesh.primitive_cube_add(); crate = C.active_object; crate.name = "Crate"
crate.scale = (2, 2, 2)
mat = bpy.data.materials.new("M"); mat.use_nodes = True; crate.data.materials.append(mat)
t = mat.node_tree.nodes.new("ShaderNodeTexImage"); t.image = img
nm = mat.node_tree.nodes.new("ShaderNodeNormalMap")
mat.node_tree.links.new(t.outputs["Color"], nm.inputs["Color"])
mat.node_tree.links.new(nm.outputs["Normal"], mat.node_tree.nodes["Principled BSDF"].inputs["Normal"])
for o in C.view_layer.objects: o.select_set(o == crate)
C.view_layer.objects.active = crate
bpy.ops.shipmesh.scan()

import subprocess as _sp
seen = []; _orig = _sp.Popen
_sp.Popen = lambda args, **k: seen.append((args, k.get("env"))) or None
link_unity.editors = lambda: {"2022.3.4f1": "U2022.exe", "6000.4.3f1": "U6000.exe"}
link_unity._running = lambda: False
r = bpy.ops.shipmesh.send_to_unity()
_sp.Popen = _orig
proj = link_unity.link_project_path()
msgs = link.receive("unity")
ok(r == {"FINISHED"} and len(msgs) == 1, f"message for Unity ({r})")
m = msgs[0][1]
ok(m["mesh"].endswith("Crate.unity_link.fbx") and m["textures"] == [tex], f"FBX + its textures: {m['textures']}")
ok(m["materials"] == [{"name": "M", "normal": tex}], f"maps per material for Unity's own materials: {m['materials']}")
script = os.path.join(proj, "Assets", "Editor", "ShipMeshLink.cs")
ok(os.path.isfile(script) and "ShipMesh_Link" in proj, "own project gets the editor script")
ok(seen and seen[0][0] == ["U6000.exe", "-projectPath", proj] and "OCIO" not in (seen[0][1] or {}),
   f"newest Unity opens it: {seen[0][0] if seen else None}")
os.makedirs(os.path.join(proj, "ProjectSettings"), exist_ok=True)
open(os.path.join(proj, "ProjectSettings", "ProjectVersion.txt"), "w").write("m_EditorVersion: 2022.3.4f1\n")
ok(link_unity.editor_for(proj) == "U2022.exe", "an existing project opens in its own Unity version")
with open(script, "w") as f: f.write('public const string PLUGIN_VERSION = "0.0.1";\n')
link_unity.ensure_project(proj)
ok(link_unity._version_of(script) == link_unity._version_of(link_unity.script_source()) != "", "old script replaced")

print("== Unity axes: the FBX comes back upright, scale applied")
before = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=m["mesh"])
imp = [o for o in bpy.data.objects if o not in before and o.type == "MESH"][0]
ok(abs(imp.dimensions.x - 4.0) < 0.01, f"size kept: {tuple(round(d, 3) for d in imp.dimensions)}")

print("== Unity sends back (message as the C# script writes it)")
import json as _j, time as _tm
inbox = os.path.join(link.root(), "blender", "inbox"); os.makedirs(inbox, exist_ok=True)
msg = {"protocol": 1, "id": "638700000000000000_abcdef", "action": "mesh_back", "to": "blender", "from": "unity",
       "time": _tm.time(), "key": "Crate", "fbx": m["mesh"]}
open(os.path.join(inbox, msg["id"] + ".json"), "w").write(_j.dumps(msg))
link_blender.poll()
back = [o for o in bpy.data.objects if o.get("shipmesh_back") == "unity:Crate"]
ok(back and bpy.data.collections.get("ShipMesh from Unity"), f"in 'ShipMesh from Unity': {link_blender.state['last']}")

src = open(link_unity.script_source()).read()
ok(src.count("{") == src.count("}") and "[InitializeOnLoad]" in src and "#if UNITY_EDITOR" in src, "C# script balanced")
sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
sys.exit(1 if FAIL else 0)
