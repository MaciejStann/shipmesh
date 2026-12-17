"""ShipMesh Link for ZBrush (GoZ): file format, Blender -> ZBrush, ZBrush -> Blender.
ZBrush itself is replaced by writing GoZ files the way ZBrush 2026 writes them."""
import os, sys, struct, tempfile, time
import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
PIXO = tempfile.mkdtemp()
os.environ["SHIPMESH_GOZ_DIR"] = PIXO
os.environ["SHIPMESH_LINK_DIR"] = tempfile.mkdtemp()
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import numpy as np
import shipmesh as sfe
sfe.register()
from shipmesh import goz, zbrush_link, link_blender
from fakeui import draw_all
C = bpy.context
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

GB = os.path.join(PIXO, "GoZBrush"); os.makedirs(GB)
PROJ = os.path.join(PIXO, "GoZProjects", "Default").replace("\\", "/") + "/"
os.makedirs(PROJ)
open(os.path.join(GB, "GoZ_ProjectPath.txt"), "w").write(PROJ)


def zbrush_file(path, name, verts, faces, groups, rgb=None, uvs=None, maps=None):
    """A GoZ file laid out exactly like ZBrush 2026 writes one (padded name, subdiv block,
    polypaint with a uint32 count + float, mask, the 0x9C42 block ZBrush adds, 16-byte end)."""
    def ch(tag, payload): return struct.pack("<II", tag, len(payload) + 8) + payload
    nb = ("GoZMesh_" + name).encode() + b"\0" * 3
    out = [goz.HEADER, ch(1, struct.pack("<Q", 1) + nb), ch(0x1389, struct.pack("<QI", 1, 0)),
           ch(0x138A, struct.pack("<Q4I", 1, 0, 0, 0, 0)),
           ch(0x2711, struct.pack("<Q", len(verts)) + np.asarray(verts, "<f4").tobytes()),
           ch(0x4E21, struct.pack("<Q", len(faces)) + np.asarray(faces, "<u4").tobytes())]
    if uvs is not None:
        out.append(ch(0x61A9, struct.pack("<Q", len(uvs)) + np.asarray(uvs, "<f4").tobytes()))
    if rgb is not None:
        bgra = np.zeros((len(verts), 4), np.uint8); bgra[:, :3] = np.asarray(rgb)[:, ::-1]; bgra[:, 3] = 0x44
        out.append(ch(0x88B9, struct.pack("<If", len(verts), 1.0) + bgra.tobytes()))
    out.append(ch(0x7532, struct.pack("<Q", len(verts)) + b"\xff\xff" * len(verts)))
    out.append(ch(0x9C41, struct.pack("<Q", len(faces)) + np.asarray(groups, "<u2").tobytes()))
    out.append(ch(0x9C42, struct.pack("<Q", len(faces)) + b"\x33" * len(faces)))
    for tag, key in ((0xAFC9, "texture"), (0xC351, "normal"), (0xD6D9, "displacement")):
        if maps and key in maps:
            out.append(ch(tag, struct.pack("<Q", 1) + maps[key].encode()))
    out.append(b"\0" * 16)
    open(path, "wb").write(b"".join(out))


def zbrush_sends(names):
    """What the GoZ button does: files are written, then the object list."""
    time.sleep(0.02)
    open(os.path.join(GB, "GoZ_ObjectList.txt"), "w").write("".join(PROJ + n + "\n" for n in names))
    st = os.stat(os.path.join(GB, "GoZ_ObjectList.txt"))
    os.utime(os.path.join(GB, "GoZ_ObjectList.txt"), (st.st_atime, st.st_mtime + 1))


print("== Without GoB: Blender registers itself as ZBrush's GoZ target on start")
import shutil
shutil.rmtree(os.path.join(PIXO, "GoZApps"), ignore_errors=True)
link_blender.start()
info = os.path.join(PIXO, "GoZApps", "Blender", "GoZ_Info.txt")
ok(os.path.isfile(info) and '"Blender"' in open(info).read(), "GoZApps/Blender written by ShipMesh")
open(info, "a").write("# user edit\n")
link_blender.start()
ok(open(info).read().endswith("# user edit\n"), "an existing entry (e.g. from GoB) is left alone")

print("== GoZ format: ZBrush's layout read, own files read back the same")
p = os.path.join(tempfile.mkdtemp(), "Fuchi_low.GoZ")
zbrush_file(p, "Fuchi_low", [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (2, 0, 0)],
            [(0, 1, 2, 3), (1, 4, 2, goz.TRI)], [10, 20], rgb=[(255, 211, 36)] * 5)
m = goz.read(p)
ok(m.name == "Fuchi_low" and len(m.verts) == 5 and m.face_lists() == [[0, 1, 2, 3], [1, 4, 2]], "mesh + padded name")
ok(m.groups.tolist() == [10, 20] and m.polypaint[0].tolist() == [255, 211, 36] and m.mask[0] == 65535,
   "polygroups, polypaint (BGRA), mask")
q = p + "2.GoZ"; goz.write(q, m); m2 = goz.read(q)
ok(np.array_equal(m.verts, m2.verts) and np.array_equal(m.faces, m2.faces) and np.array_equal(m.groups, m2.groups)
   and np.array_equal(m.polypaint, m2.polypaint), "write -> read round trip")
try:
    open(q, "r+b").write(b"nope"); goz.read(q); ok(False, "bad file rejected")
except ValueError:
    ok(True, "not a GoZ file -> clear error")

print("== Send to ZBrush")
bpy.ops.mesh.primitive_cube_add(location=(2, 3, 4)); cube = C.active_object; cube.name = "Tsuba low.001"
cube.data.materials.append(bpy.data.materials.new("M_Iron"))
cube.data.materials.append(bpy.data.materials.new("M_Gold"))
for i, f in enumerate(cube.data.polygons): f.material_index = i % 2
bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.uv.smart_project(); bpy.ops.object.mode_set(mode="OBJECT")
cube.data.uv_layers.active.name = "UVChannel_1"                  # materials look UVs up by name
col = cube.data.color_attributes.new("Col", "BYTE_COLOR", "POINT")
col.data.foreach_set("color", [1.0, 0.0, 0.0, 1.0] * len(cube.data.vertices))
cube.data.color_attributes.active_color = col
cube.modifiers.new("Bevel", "BEVEL")
launched = []
zbrush_link._launch = lambda exe: launched.append(exe)
open(os.path.join(GB, "GoZBrushFromApp.exe"), "w").close()
for o in C.view_layer.objects: o.select_set(o == cube)
res = bpy.ops.shipmesh.send_to_zbrush()
name = cube.get(zbrush_link.KEY_PROP)
ok(res == {"FINISHED"} and name == "Tsuba_low_001", f"sent under a ZBrush-safe name: {name}")
gfile = PROJ + name + ".GoZ"
ok(os.path.isfile(gfile) and open(PROJ + name + ".ztn").read() == "", "GoZ + EMPTY ztn (ZBrush adds it to the current tool)")
ok(open(os.path.join(GB, "GoZ_ObjectList.txt")).read().strip() == PROJ + name, "object list")
ok(open(os.path.join(GB, "GoZ_Application.txt")).read() == "Blender" and launched, "GoZBrushFromApp started")
ok(os.path.isfile(os.path.join(PIXO, "GoZApps", "Blender", "GoZ_Info.txt")), "Blender registered as a GoZ app")
sent = goz.read(gfile)
world = np.array([tuple(cube.matrix_world @ v.co) for v in cube.data.vertices])
ok(np.allclose(sent.verts, np.stack([world[:, 0], -world[:, 2], world[:, 1]], 1), atol=1e-5),
   "world space, Z-up -> Y-up, modifiers not applied")
ok(len(set(sent.groups.tolist())) == 2 and sent.uvs is not None and sent.polypaint[0].tolist() == [255, 0, 0],
   "materials -> 2 polygroups, UVs, colour -> polypaint")
ok("modifiers not sent" in zbrush_link.state["last"], "modifier note shown")
link_blender.poll()
ok(len(bpy.data.objects) == 1, "own send not imported back")

print("== Send options: no polygroups / polypaint when unticked")
gm2, mp2 = zbrush_link.mesh_to_goz(cube, {"uv"})
ok(gm2.groups is None and gm2.polypaint is None and gm2.uvs is not None and not mp2, "only UVs went along")

print("== ZBrush sends it back (GoZ button)")
sculpt = sent.verts.copy(); sculpt[:, 1] -= 0.5               # moved up in ZBrush (its Y points down)
groups = sent.groups.copy(); groups[0] = 777                   # a new polygroup painted in ZBrush
zbrush_file(gfile, name, sculpt, sent.faces, groups, rgb=[(0, 255, 0)] * len(sculpt), uvs=sent.uvs)
zbrush_sends([name])
n_obj, mats_before = len(bpy.data.objects), set(bpy.data.materials.keys())
link_blender.poll()
ok(len(bpy.data.objects) == n_obj and bpy.data.objects.get("Tsuba low.001") is cube, "same object updated, no copy")
w = np.array([tuple(cube.matrix_world @ v.co) for v in cube.data.vertices])
ok(np.allclose(w[:, 2], world[:, 2] + 0.5, atol=1e-5), "sculpt arrives in place, moved up")
names = [m.name for m in cube.data.materials]
ok("M_Iron" in names and "M_Gold" in names, f"polygroups back to the same materials: {names}")
ok(not any("PG" in n for n in names) and len(names) == 2, f"new polygroup: no new material ({names})")
fsa = cube.data.attributes.get(".sculpt_face_set")
fsv = [d.value for d in fsa.data] if fsa else []
ok(fsa is not None and 777 in fsv and len(set(fsv)) == 3, "polygroups kept as face sets (Sculpt Mode)")
col_back = cube.data.color_attributes.get("Col")
ok(cube.data.uv_layers.active and cube.data.uv_layers.active.name == "UVChannel_1", "UV map keeps its name")
ok(col_back is not None and cube.data.color_attributes.get("Polypaint") is None
   and cube.data.color_attributes.active_color.name == "Col", "polypaint back into 'Col' (Color Attribute nodes keep working)")
ok(col_back is not None and abs(col_back.data[0].color_srgb[1] - 1.0) < 0.01 and col_back.data[0].color_srgb[0] < 0.01,
   "with ZBrush's colour (green)")
ok(cube.modifiers.get("Bevel") is not None, "modifiers kept")
ok("updated 'Tsuba low.001'" in link_blender.state["last"], link_blender.state["last"])

print("== Take options: polypaint not taken when unticked")
C.scene.sfe.zb_take = {"uv", "groups"}
zbrush_file(gfile, name, sculpt, sent.faces, groups, rgb=[(0, 0, 255)] * len(sculpt), uvs=sent.uvs)
zbrush_sends([name]); link_blender.poll()
ok(cube.data.color_attributes.get("Polypaint") is None and cube.data.color_attributes.get("Col") is not None,
   "polypaint not taken: the object's own 'Col' is kept (same vertex count)")
C.scene.sfe.zb_take = {"uv", "groups", "polypaint", "maps"}

print("== Older version's per-polygroup materials are cleaned up; one material + face sets go back as polygroups")
bpy.ops.mesh.primitive_cube_add(location=(0, 9, 0)); koi = C.active_object; koi.name = "Koiguchi_high"
base_mat = bpy.data.materials.new("Koiguchi_high"); koi.data.materials.append(base_mat)
for g in (10, 15):
    m = bpy.data.materials.new(f"Koiguchi_high_PG{g}"); koi.data.materials.append(m)
for i, f in enumerate(koi.data.polygons): f.material_index = i % 3
kgm, _ = zbrush_link.mesh_to_goz(koi)
zbrush_file(PROJ + "Koiguchi_high.GoZ", "Koiguchi_high", kgm.verts, kgm.faces, [10, 10, 15, 15, 20, 25])
zbrush_sends(["Koiguchi_high"]); link_blender.poll()
ok([m.name for m in koi.data.materials] == ["Koiguchi_high"] and not any("Koiguchi_high_PG" in m.name for m in bpy.data.materials),
   f"one material left: {[m.name for m in koi.data.materials]}")
back, _ = zbrush_link.mesh_to_goz(koi)
ok(back.groups is not None and sorted(set(back.groups.tolist())) == [10, 15, 20, 25], "face sets go back to ZBrush as its polygroups")

print("== One polygroup, nothing to map (e.g. sent with GoB before) -> the object's material stays")
bpy.ops.mesh.primitive_plane_add(); pl = C.active_object; pl.name = "Plate"
pl.data.materials.append(bpy.data.materials.new("M_Plate"))
zbrush_file(PROJ + "Plate.GoZ", "Plate", [(0, 0, 0), (1, 0, 0), (1, 0, -1), (0, 0, -1)], [(0, 1, 2, 3)], [31153])
zbrush_sends(["Plate"])
link_blender.poll()
ok([m.name for m in pl.data.materials] == ["M_Plate"], f"kept: {[m.name for m in pl.data.materials]}")

print("== New SubTool from ZBrush -> new object; maps wired")
img = bpy.data.images.new("n", 4, 4); npath = os.path.join(tempfile.gettempdir(), "Ring_norm.png")
img.filepath_raw = npath; img.file_format = "PNG"; img.save()
zbrush_file(PROJ + "Ring.GoZ", "Ring", [(0, 0, 0), (1, 0, 0), (1, 0, -1), (0, 0, -1)], [(0, 1, 2, 3)], [5],
            maps={"normal": npath})
zbrush_sends(["Ring"])
link_blender.poll()
ring = bpy.data.objects.get("Ring")
ok(ring is not None and ring.users_collection[0].name == zbrush_link.COLLECTION, "added to 'ShipMesh from ZBrush'")
nodes = ring.active_material.node_tree.nodes if ring and ring.active_material else []
ok(any(n.type == "NORMAL_MAP" for n in nodes), "normal map wired")
ok(not any(n.type == "TEX_IMAGE" for n in bpy.data.materials["M_Iron"].node_tree.nodes)
   if bpy.data.materials["M_Iron"].node_tree else True, "other materials untouched")

print("== Not on: nothing comes in; manual button does it")
C.scene.sfe.zb_auto_receive = False
zbrush_file(PROJ + "Late.GoZ", "Late", [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2, goz.TRI)], [1])
zbrush_sends(["Late"])
link_blender.poll()
ok(bpy.data.objects.get("Late") is None, "auto-receive off: waits")
bpy.ops.shipmesh.zbrush_receive()
ok(bpy.data.objects.get("Late") is not None, "Get from ZBrush imports it")
C.scene.sfe.zb_auto_receive = True

print("== Old send from a previous session is not replayed on start")
zbrush_link.state["list_mtime"] = None
n_obj = len(bpy.data.objects)
link_blender.poll()
ok(len(bpy.data.objects) == n_obj, "first look only remembers the list")

print("== N-gons are split, big sculpts import fast")
bpy.ops.mesh.primitive_circle_add(vertices=12, fill_type="NGON"); ng = C.active_object
gm, _ = zbrush_link.mesh_to_goz(ng)
ok(len(gm.faces) == 10 and (gm.faces[:, 3] == goz.TRI).all(), "12-gon -> 10 triangles")
side = 400
xs, ys = np.meshgrid(np.arange(side, dtype=np.float32), np.arange(side, dtype=np.float32))
verts = np.stack([xs.ravel(), np.zeros(side * side, np.float32), ys.ravel()], 1)
i = (np.arange(side - 1)[:, None] * side + np.arange(side - 1)[None, :]).ravel()
faces = np.stack([i, i + 1, i + side + 1, i + side], 1).astype(np.uint32)
zbrush_file(PROJ + "Big.GoZ", "Big", verts, faces, np.ones(len(faces)))
t = time.time(); zbrush_sends(["Big"]); link_blender.poll(); dt = time.time() - t
big = bpy.data.objects.get("Big")
ok(big is not None and len(big.data.polygons) == len(faces), f"{len(faces)} faces imported")
ok(dt < 10, f"in {dt:.1f}s")

print("== Black after an earlier import: the material reads 'Col', the mesh has 'Polypaint'")
cube.data.color_attributes["Col"].name = "Polypaint"
mat = bpy.data.materials["M_Iron"]; mat.use_nodes = True
vc = mat.node_tree.nodes.new("ShaderNodeVertexColor"); vc.layer_name = "Col"
gm3, _ = zbrush_link.mesh_to_goz(cube)
ok(gm3.polypaint is not None, "sent: the colour the mesh has")
zbrush_file(gfile, name, sculpt, sent.faces, groups, rgb=[(255, 128, 0)] * len(sculpt), uvs=sent.uvs)
zbrush_sends([name]); link_blender.poll()
cb = cube.data.color_attributes.get("Col")
ok(cb is not None and cube.data.color_attributes.get("Polypaint") is None and abs(cb.data[0].color_srgb[1] - 0.5) < 0.02,
   "back under 'Col', which the material's Color Attribute node reads; old 'Polypaint' gone")

print("== ZBrush running: started with the import script (into the current tool, same names updated)")
fake_zb = os.path.join(PIXO, "ZBrush.exe"); open(fake_zb, "w").close()
open(os.path.join(GB, "GoZ_Config.txt"), "w").write(f'PATH = "{fake_zb}"\r\nIMPORT_AS_SUBTOOL = TRUE\r\n')
calls = []
zbrush_link._launch_zbrush = lambda exe, script: calls.append((exe, script))
for o in C.view_layer.objects: o.select_set(o == cube)
bpy.ops.shipmesh.send_to_zbrush()
# ZBrush 2026.2 does not run (or compile) a .txt ZScript it is started with: only a compiled
# .zsc is handed over. ShipMesh's own script has no compiled form yet, so GoB's does the import.
ok(calls and calls[-1][0] == fake_zb and calls[-1][1].endswith("GoB_Import.zsc") and os.path.isfile(calls[-1][1]),
   "ZBrush.exe + a compiled script (GoB_Import.zsc) while ShipMesh_Import.zsc does not exist")
own_zsc = os.path.join(os.path.dirname(calls[-1][1]), "ShipMesh_Import.zsc")
open(own_zsc, "wb").close()
try:
    bpy.ops.shipmesh.send_to_zbrush()
    ok(calls[-1][1] == own_zsc, "a compiled ShipMesh_Import.zsc is used once it is there")
    C.scene.sfe.zb_script = "GOB"
    bpy.ops.shipmesh.send_to_zbrush()
    ok(calls[-1][1].endswith("GoB_Import.zsc"), "GoB script on request")
finally:
    os.remove(own_zsc)
C.scene.sfe.zb_script = "SHIPMESH"
ok(not any(c[1].lower().endswith(".txt") for c in calls), "ZBrush is never started with a .txt script")
ok(zbrush_link.big_meshes([cube]) == [], "small mesh: no warning")
zbrush_link.BIG_MESH = 4
ok(zbrush_link.big_meshes([cube]) and zbrush_link.big_meshes([cube])[0][0] == cube.name, "large mesh: warned before sending")
zbrush_link.BIG_MESH = 1_000_000

# the ZScript: brackets balance, and it imports into the active tool without switching tools
src = open(os.path.join(os.path.dirname(zbrush_link.zbrush_import_script()), "ShipMesh_Import.txt")).read()
code = "\n".join(l.split("//")[0] if not l.lstrip().startswith(("/*", "*")) else "" for l in src.splitlines())
ok(code.count("[") == code.count("]"), f"ZScript brackets balance ({code.count('[')} / {code.count(']')})")
ok("SubToolSelect,found" in src and "Tool:SubTool:Insert" in src and "Tool:Plane3D" not in src,
   "ZScript: same name -> that SubTool, new name -> new SubTool, no tool switching")
zvr = open(PROJ + "GoB_variables.zvr", "rb").read()
ok(zvr.startswith(b"\xe9\x03\x00\x00\x07\x00\x00\x00S.GoZ\x00S.bmp") and zvr.endswith(b"\x00S" + PROJ.encode() + b"\x00"),
   "script settings: .GoZ, project path with trailing slash")
lines = open(os.path.join(GB, "GoZ_ObjectList.txt")).read().splitlines()
ok(all(l.startswith(PROJ) and "\\" not in l for l in lines), "object list lines = project path + name")

print("== A ztn left by ZBrush (path of a saved ZTool) is cleared")
open(PROJ + "Other.ztn", "w").write(PROJ + "SomeTool")
bpy.ops.mesh.primitive_cube_add(location=(9, 9, 9)); oth = C.active_object; oth.name = "Other"
for o in C.view_layer.objects: o.select_set(o == oth)
C.view_layer.objects.active = oth
bpy.ops.shipmesh.send_to_zbrush()
ok(open(PROJ + "Other.ztn").read() == "", "empty ztn: ZBrush adds it to the current tool, no tool switch")

print("== Polypaint from ZBrush is visible: Color Attribute node into Base Color")
def base_source(mat):
    bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    links = bsdf.inputs["Base Color"].links
    return (links[0].from_node if links else None), bsdf
quad_v = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
quad_f = [(0, 1, 2, 3)]
red = [(200, 10, 10)] * 4
zbrush_file(PROJ + "Painted.GoZ", "Painted", quad_v, quad_f, [7], rgb=red)
zbrush_link.receive_file(PROJ + "Painted.GoZ")
pt = bpy.data.objects["Painted"]
node, bsdf = base_source(pt.data.materials[0])
ok(node is not None and node.type == "VERTEX_COLOR" and node.layer_name == pt.data.color_attributes.active_color.name,
   "new painted object: its material reads the polypaint (was plain white)")
zbrush_file(PROJ + "Plain.GoZ", "Plain", quad_v, quad_f, [7], rgb=[(255, 255, 255)] * 4)
zbrush_link.receive_file(PROJ + "Plain.GoZ")
ok(base_source(bpy.data.objects["Plain"].data.materials[0])[0] is None, "never painted (all white): no node added")
nt = pt.data.materials[0].node_tree
nt.nodes.remove(node)  # as 0.23.0 left it: colour attribute on the mesh, bare material
zbrush_link.receive_file(PROJ + "Painted.GoZ")
pt = bpy.data.objects["Painted"]
ok(base_source(pt.data.materials[0])[0] is not None
   and len([n for n in pt.data.materials[0].node_tree.nodes if n.type == "VERTEX_COLOR"]) == 1,
   "sending again repairs an object an older version imported white (one node, no duplicates)")
node, bsdf = base_source(pt.data.materials[0])
nt = pt.data.materials[0].node_tree
nt.nodes.remove(node)
bsdf.inputs["Base Color"].default_value = (0.9, 0.2, 0.1, 1.0)
zbrush_link.receive_file(PROJ + "Painted.GoZ")
ok(base_source(bpy.data.objects["Painted"].data.materials[0])[0] is None, "a base colour picked by hand is left alone")
bsdf = base_source(bpy.data.objects["Painted"].data.materials[0])[1]
nt = bpy.data.objects["Painted"].data.materials[0].node_tree
bsdf.inputs["Base Color"].default_value = (0.8, 0.8, 0.8, 1.0)
tex = nt.nodes.new("ShaderNodeTexImage"); nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
zbrush_link.receive_file(PROJ + "Painted.GoZ")
ok(base_source(bpy.data.objects["Painted"].data.materials[0])[0] == tex, "a texture on Base Color is left alone")

print("== Panel")
draw_all([c for c in sfe.ui.classes if c.__name__ == "SHIPMESH_PT_zbrush"], C, ok)

sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
