"""ShipMesh Link, Blender <-> Painter, end to end on one machine.
The Painter side is the real plugin logic (LinkCore) running on a stand-in for the
substance_painter API, so everything except Painter itself is exercised."""
import os, sys, tempfile, filecmp
import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
LINK = tempfile.mkdtemp()
os.environ["SHIPMESH_LINK_DIR"] = LINK
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from shipmesh import link, link_blender, link_textures
from fakeui import draw_all
sys.path.insert(0, os.path.join(os.path.dirname(_T), "shipmesh", "companions", "painter"))
import shipmesh_link as plugin  # the file that gets installed into Painter
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)


from painter_fakes import png, FakeProject, FakeExport, FakeResource, FakeTextureSet, FakeAPI  # noqa: E402

logs = []
api = FakeAPI()
waiting_shown = []
core = plugin.LinkCore(api, log=logs.append, show_waiting=waiting_shown.append, confirm=lambda q: True)

print("== Both sides speak the same protocol")
ok(plugin.root() == link.root() == LINK, "same exchange folder")
link.send("painter", "ping", {"x": 1}, "blender")
got = plugin.receive("painter")
ok(len(got) == 1 and got[0][1]["action"] == "ping" and got[0][1]["from"] == "blender", "Painter reads Blender's message")
plugin.done(got[0][0])
open(os.path.join(link.inbox("painter"), "half.json.tmp"), "w").write("{")
open(os.path.join(link.inbox("painter"), "broken.json"), "w").write("{oops")
ok(plugin.receive("painter") == [] and not os.path.exists(os.path.join(link.inbox("painter"), "broken.json")),
   "half-written file ignored, broken one dropped")
ok(not link.alive("painter"), "Painter not running yet")

print("== Send to Painter")
bpy.ops.mesh.primitive_cube_add(); katana = C.active_object; katana.name = "Katana"
for name in ("M_Blade", "M_Handle"):
    katana.data.materials.append(bpy.data.materials.new(name))
for i, p in enumerate(katana.data.polygons): p.material_index = i % 2
S.target = "UNREAL"     # Link must not take the Unreal units
S.file_name = ""
res = bpy.ops.shipmesh.send_to_painter()
fbx = os.path.join(LINK, "assets", "Katana", "Katana.fbx")
ok(res == {"FINISHED"} and os.path.isfile(fbx), "mesh written to the Link assets folder")
msgs = plugin.receive("painter")
ok(len(msgs) == 1 and msgs[0][1]["action"] == "mesh" and msgs[0][1]["key"] == "Katana", "message for Painter")
sys.path.insert(0, os.path.join(os.path.dirname(bpy.__file__), bpy.app.version_string[:3], "scripts", "addons_core"))
from io_scene_fbx import parse_fbx
root, _ = parse_fbx.parse(fbx)
gs = [e for e in root.elems if e.id == b"GlobalSettings"][0]
props70 = [e for e in gs.elems if e.id == b"Properties70"][0]
unit = [e.props[-1] for e in props70.elems if e.props[0] == b"UnitScaleFactor"][0]
ok(unit == 1.0, f"Blender-default units for Painter whatever the Target (UnitScaleFactor {unit})")
ok(S.target == "UNREAL", "Target setting untouched")

print("== Painter: first mesh -> new project")
core.poll()
ok(api.project.calls and api.project.calls[0][0] == "create", "project created")
kw = api.project.calls[0][2]
ok(kw.get("normal_map_format") == "OpenGL" and kw.get("auto_unwrap_settings", "x") is None, "OpenGL, no auto-unwrap")
core.on_project_ready()
ok(api.project.meta.get("key") == "Katana", "project tagged with the asset")
ok(plugin.receive("painter") == [], "message consumed")
ok(link.alive("painter"), "Painter heartbeat seen by Blender")
draw_all(sfe.ui.classes, C, ok)

print("== Painter: same asset again -> mesh reloaded, strokes kept")
bpy.ops.shipmesh.send_to_painter()
core.poll()
last = api.project.calls[-1]
ok(last[0] == "reload" and last[2]["preserve_strokes"] is True and last[2]["auto_unwrap_settings"] is None,
   "reload_mesh with preserve_strokes")
ok(not core.busy, "reload finished")

print("== Painter: a reload that throws or never answers does not block the Link")
orig = api.project.reload_mesh
def boom(*a): raise RuntimeError("scale mismatch")
api.project.reload_mesh = boom
bpy.ops.shipmesh.send_to_painter(); core.poll()
ok(not core.busy and plugin.receive("painter") == [], "refused reload: not busy, message consumed")
api.project.reload_mesh = lambda *a: None          # no callback ever
bpy.ops.shipmesh.send_to_painter(); core.poll()
ok(core.busy, "waiting for the callback")
core.busy_since -= plugin.BUSY_TIMEOUT + 1
ok(core._ready() and not core.busy, "unblocked after the timeout")
api.project.reload_mesh = orig

print("== Project made from an Unreal export: the Unreal-units copy goes in, strokes kept")
tries = []
def unreal_project(path, settings, cb):
    tries.append((os.path.basename(path), settings.kw.get("preserve_strokes")))
    good = path.endswith(".unreal.fbx") or not settings.kw.get("preserve_strokes")
    cb(api.project.ReloadMeshStatus.SUCCESS if good else api.project.ReloadMeshStatus.ERROR)
api.project.reload_mesh = unreal_project
bpy.ops.shipmesh.send_to_painter(); core.poll()
ok(len(tries) == 3 and tries[1][0].endswith(".baked.fbx") and tries[2][0].endswith(".unreal.fbx") and tries[2][1] is True and not core.busy,
   f"tried the main FBX, the scale-baked one, then the Unreal-units one with strokes kept: {tries}")
ok(api.project.meta.get("variant") == "unreal", "project remembers the copy that fitted")
tries = []
bpy.ops.shipmesh.send_to_painter(); core.poll()
ok([t[0].split(".", 1)[1] for t in tries] == ["unreal.fbx"], f"next time that copy goes first, no failed tries: {tries}")

print("== No units match -> retried without stroke preservation")
tries = []
def picky(path, settings, cb):
    tries.append(settings.kw.get("preserve_strokes"))
    cb(api.project.ReloadMeshStatus.SUCCESS if not settings.kw.get("preserve_strokes") else api.project.ReloadMeshStatus.ERROR)
api.project.reload_mesh = picky
bpy.ops.shipmesh.send_to_painter(); core.poll()
ok(tries == [True] * 5 + [False] and not core.busy, f"main + 4 copies, then (after a yes) without: {tries}")
tries = []
core.confirm = lambda q: False
bpy.ops.shipmesh.send_to_painter(); core.poll()
ok(tries == [True] * 5 and "not updated" in logs[-1], f"answered no: mesh left as it was ({tries})")
asked = []
core.confirm = lambda q: asked.append(q) or True
tries = []
bpy.ops.shipmesh.send_to_painter(); core.poll()
ok(asked and "WITHOUT keeping strokes" in asked[0] and tries[-1] is False, "asks before swapping without strokes")
api.project.reload_mesh = orig

print("== Painter: other asset while a project is open -> asks")
bpy.ops.mesh.primitive_cube_add(location=(4, 0, 0)); saya = C.active_object; saya.name = "Saya"
saya.data.materials.append(bpy.data.materials["M_Handle"])
for o in C.view_layer.objects: o.select_set(o == saya)
C.view_layer.objects.active = saya
bpy.ops.shipmesh.scan()
bpy.ops.shipmesh.send_to_painter()
n_calls = len(api.project.calls)
api.project.dirty = True                            # unsaved work in the open project
core.poll()
ok(core.waiting and waiting_shown[-1] and len(api.project.calls) == n_calls, "held, nothing replaced on its own")
core.poll()
ok(len(api.project.calls) == n_calls, "still waiting for the choice")
asked = []
core.confirm = lambda q: asked.append(q) or False
core.resolve_waiting("replace")
ok(asked and "can only swap in the same model" in asked[0] and core.waiting and len(api.project.calls) == n_calls,
   "Replace into a project made from another model: warned first, nothing tried on a No")
core.confirm = lambda q: True
api.project.dirty = True
core.resolve_waiting("new")
ok(api.project.calls[-2][0] == "close" and api.project.calls[-1][0] == "create", "confirmed -> closed, new project")
core.on_project_ready()
ok(api.project.meta.get("key") == "Saya" and core.waiting is None and waiting_shown[-1] is None, "new project tagged")

print("== Painter: a held mesh whose project got opened meanwhile is not stuck")
api.project.dirty = True
link.send("painter", "mesh", {"key": "Held", "mesh": fbx}, "blender")
core.poll(); ok(core.waiting, "held")
link.send("painter", "mesh", {"key": "Held", "mesh": fbx}, "blender")
api.project.meta["key"] = "Held"                    # user opened it by hand
core.poll()
ok(not core.waiting and plugin.receive("painter") == [], "hold released, queue drained")
api.project.meta["key"] = "Saya"

print("== Painter: same asset sent twice while its new project is still opening -> no question")
api.project.close(); api.project.dirty = True
link.send("painter", "mesh", {"key": "Twice", "mesh": fbx}, "blender")
core.poll()                                          # creates the project, not tagged yet
link.send("painter", "mesh", {"key": "Twice", "mesh": fbx}, "blender")
n_calls, n_shown = len(api.project.calls), len(waiting_shown)
core.poll()
ok(core.waiting and len(waiting_shown) == n_shown, "held quietly while opening, no question")
ok(len(api.project.calls) == n_calls, "nothing replaced yet")
core.on_project_ready(); core.poll()
ok(not core.waiting and plugin.receive("painter") == [] and len(api.project.calls) == n_calls,
   "released once ready; same file, no pointless reload")
api.project.meta["key"] = "Saya"

print("== Painter: other asset, open project saved -> still asks, nothing closed on its own")
api.project.dirty = False
bpy.ops.mesh.primitive_cube_add(location=(8, 0, 0)); tor = C.active_object; tor.name = "Torus"
tor.data.materials.append(bpy.data.materials["M_Handle"])
for o in C.view_layer.objects: o.select_set(o == tor)
C.view_layer.objects.active = tor
bpy.ops.shipmesh.scan(); bpy.ops.shipmesh.send_to_painter()
n_calls = len(api.project.calls)
core.poll()
ok(core.waiting and len(api.project.calls) == n_calls, "held for the user, saved project left open")
core.resolve_waiting("new", confirmed=True)
ok(api.project.calls[-2][0] == "close" and api.project.calls[-1][0] == "create"
   and "Torus" in api.project.calls[-1][1], "New project chosen -> closed, opened Torus")
core.on_project_ready()
ok(api.project.meta.get("key") == "Torus", "Torus project tagged")
api.project.meta["key"] = "Saya"

print("== New projects start from the PBR Metallic Roughness template")
_mesh = getattr(api.project, "mesh", ""); tdir = tempfile.mkdtemp()
for n in ("PBR - Metallic Roughness Alpha-blend.spt", "PBR - Metallic Roughness.spt", "Unreal UDIM.spt"):
    open(os.path.join(tdir, n), "w").close()
os.environ["SHIPMESH_PAINTER_TEMPLATES"] = tdir
ok(os.path.basename(plugin.find_template()) == "PBR - Metallic Roughness.spt", "plain PBR template picked")
api.project.close(); core.create_project(__file__, "Tmpl")
ok(os.path.basename(api.project.template or "") == "PBR - Metallic Roughness.spt", "create() gets the template")
os.environ["SHIPMESH_PAINTER_TEMPLATES"] = tempfile.mkdtemp()
_dirs = plugin.template_dirs; plugin.template_dirs = lambda: [os.environ["SHIPMESH_PAINTER_TEMPLATES"]]
api.project.close(); core.create_project(__file__, "Tmpl2")
ok(api.project.template is None, "no template found -> created without one")
plugin.template_dirs = _dirs; del os.environ["SHIPMESH_PAINTER_TEMPLATES"]
core.on_project_ready(); api.project.meta["key"] = "Saya"; api.project.mesh = _mesh

print("== Painter -> Blender textures")
for o in C.view_layer.objects: o.select_set(o == katana)
C.view_layer.objects.active = katana
bpy.ops.shipmesh.scan()
api.project.meta["key"] = "Katana"
sets = core.export_for_blender()
cfg = api.export.configs[-1]
ok(cfg["defaultExportPreset"].endswith("PBR Metallic Roughness") and [i["rootPath"] for i in cfg["exportList"]]
   == ["M_Blade", "M_Handle"], "export with the PBR Metallic Roughness preset, every texture set")
ok(set(sets) == {"M_Blade", "M_Handle"} and len(link.receive("blender")) == 1, "one message for Blender")
S.link_auto_receive = False
link_blender.poll()
ok(link_blender.state["waiting"] == 1, "auto-receive off: waits")
draw_all(sfe.ui.classes, C, ok)
S.link_auto_receive = True
link_blender.poll()
ok(link_blender.state["waiting"] == 0 and link.receive("blender") == [], "auto-receive: applied")
m = bpy.data.materials["M_Blade"]
nt = m.node_tree
bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
def src(sock): return bsdf.inputs[sock].links[0].from_node if bsdf.inputs[sock].links else None
ok(src("Base Color") and src("Base Color").image.colorspace_settings.name == "sRGB", "Base Color wired, sRGB")
ok(src("Roughness") and src("Roughness").image.colorspace_settings.name == "Non-Color", "Roughness wired, Non-Color")
ok(src("Metallic") is not None, "Metallic wired")
ok(src("Normal") and src("Normal").type == "NORMAL_MAP", "Normal through a Normal Map node")
ok("height" in link_blender.state["last"], f"height reported as not connected: {link_blender.state['last']}")
n_nodes = len(nt.nodes)
core.export_for_blender(); link_blender.poll()
ok(len(nt.nodes) == n_nodes, "second round reuses the nodes, no duplicates")

print("== Material names that differ slightly still match; unknown ones are not created")
bpy.data.materials["M_Handle"].name = "M_Handle "      # trailing space, invisible in the UI
n_mats = len(bpy.data.materials)
core.export_for_blender(); link_blender.poll()
ok(len(bpy.data.materials) == n_mats, "no new material created")
ok("matched 'M_Handle '" in link_blender.state["last"], link_blender.state["last"])
link.send("blender", "textures", {"key": "x", "texture_sets": {"M_Nope": cfg and sets["M_Blade"]}}, "painter")
link_blender.poll()
ok(len(bpy.data.materials) == n_mats and "no material 'M_Nope'" in link_blender.state["last"],
   "unknown texture set reported, nothing created")
bpy.data.materials["M_Handle "].name = "M_Handle"

print("== Textures go back to the Blender that sent the mesh")
ok(api.project.meta.get("reply_to") == link_blender.INSTANCE, "project remembers the sending Blender")
core.export_for_blender()
mine = link_blender.INSTANCE
link_blender.INSTANCE = "another-blender"          # pretend this is a second, unrelated Blender
link_blender.poll()
ok(len(link.receive("blender")) == 1 and link_blender.state["waiting"] == 0, "other Blender leaves it alone")
link_blender.INSTANCE = mine
link_blender.poll()
ok(link.receive("blender") == [], "the sending Blender takes it")

print("== Sending Blender restarted (unsaved file): the new session takes the orphan")
link.send("blender", "textures", {"key": "x", "texture_sets": {}, "reply_to": "dead-session", "blend": ""}, "painter")
link_blender.poll()
ok(link.receive("blender") == [], "orphan from a closed session is taken")
link.send("blender", "textures", {"key": "x", "texture_sets": {}, "reply_to": "dead-session",
                                  "blend": "C:/some/other.blend"}, "painter")
link_blender.poll()
ok(len(link.receive("blender")) == 1, "orphan tied to another saved .blend waits for that file")
for path, _ in link.receive("blender"): link.done(path)

print("== Blender without the model: mesh comes along with the textures")
bpy.ops.mesh.primitive_cube_add(); g = C.active_object; g.name = "Gourd_low"
g.data.materials.append(bpy.data.materials.new("M_Gourd"))
gfbx = os.path.join(tempfile.mkdtemp(), "Gourd_low.fbx")
for o in C.view_layer.objects: o.select_set(o == g)
bpy.ops.export_scene.fbx(filepath=gfbx, use_selection=True)
bpy.data.objects.remove(g); bpy.data.materials.remove(bpy.data.materials["M_Gourd"])
gtex = os.path.join(tempfile.mkdtemp(), "Gourd_M_Gourd_BaseColor.png"); png(gtex)
link.send("blender", "textures", {"key": "Gourd", "texture_sets": {"M_Gourd": [gtex]}, "mesh": gfbx}, "painter")
link_blender.poll()
coll = bpy.data.collections.get("ShipMesh from Painter")
ok(coll and any(o.name.startswith("Gourd_low") for o in coll.objects), "mesh imported into 'ShipMesh from Painter'")
gm = bpy.data.materials.get("M_Gourd")
ok(gm and any(n.type == "TEX_IMAGE" and n.image for n in gm.node_tree.nodes), "and textured: " + link_blender.state["last"])
ok(api.project.last_imported_mesh_path(), "Painter side knows its mesh path")
n_obj = len(coll.objects)
link.send("blender", "textures", {"key": "Gourd", "texture_sets": {"M_Gourd": [gtex]}, "mesh": gfbx}, "painter")
link_blender.poll()
ok(len(coll.objects) == n_obj, "second send: no copy")
import time as _t; _t.sleep(1.1); os.utime(gfbx)
link.send("blender", "textures", {"key": "Gourd", "texture_sets": {"M_Gourd": [gtex]}, "mesh": gfbx}, "painter")
link_blender.poll()
ok(len(coll.objects) == n_obj and "replaced" in link_blender.state["last"], "changed mesh: replaced, not copied")
link.send("blender", "textures", {"key": "Gourd", "texture_sets": {"DefaultMaterial": [gtex]}, "mesh": gfbx}, "painter")
link_blender.poll()
ok("DefaultMaterial -> material 'M_Gourd" in link_blender.state["last"], "set name differs: goes onto the imported mesh's material: "
   + link_blender.state["last"])
rep = link_blender.report_text()
ok("ShipMesh Link report" in rep and "Link folder" in rep and "imported" in rep, "copyable report has diagnostics and log")

print("== Normal Painter export also reaches Blender")
event = type("E", (), {"status": "Success", "textures": {("M_Handle", ""): [
    os.path.join(LINK, "assets", "Katana", "textures", "Katana_M_Handle_BaseColor.png")]}})()
core.on_export_ended(event)
ok(len(link.receive("blender")) == 1, "export event forwarded")
api.project.meta.pop("key")
core.on_export_ended(event)
ok(len(link.receive("blender")) == 1, "projects not made by ShipMesh are left alone")

print("== Map names")
cases = {"A_BaseColor.png": "base_color", "a_albedo.tga": "base_color", "A_Normal_OpenGL.png": "normal",
         "A_OcclusionRoughnessMetallic.png": "orm", "A_Roughness.png": "roughness", "A_Emissive.png": "emission",
         "A_mixed_AO.png": "ao", "A_Height.exr": "height", "notes.txt": None,
         # Painter 12 adds the colour space to the name
         "Katana_low_M_Katana_BaseColor_Linear Rec.709.png": "base_color",
         "Katana_low_M_Katana_Roughness_Non-Color.png": "roughness",
         "Katana_low_M_Katana_Normal_Non-Color.png": "normal", "X_Height_Non-Color.png": "height",
         "X_Metallic_Non-Color.png": "metallic", "X_BaseColor_sRGB.png": "base_color"}
ok(all(link_textures.classify(k) == v for k, v in cases.items()),
   str({k: link_textures.classify(k) for k in cases}))
ok(link_textures.split_colorspace("X_BaseColor_Linear Rec.709.png") == ("X_BaseColor", "Linear Rec.709")
   and link_textures.split_colorspace("X_Normal_Non-Color.png")[1] == "Non-Color", "colour space read from the name")
cs_dir = tempfile.mkdtemp()
cs_files = [os.path.join(cs_dir, f"K_M_Blade_{m}.png") for m in
            ("BaseColor_Linear Rec.709", "Roughness_Non-Color", "Normal_Non-Color", "Height_Non-Color")]
for f in cs_files: png(f)
link_textures.apply("M_Blade", cs_files)
nt = bpy.data.materials["M_Blade"].node_tree
bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
bc = bsdf.inputs["Base Color"].links[0].from_node.image
ok("BaseColor" in bc.filepath and bc.colorspace_settings.name == "sRGB", f"Base Color PNG = sRGB despite the Linear tag, {bc.colorspace_settings.name}")
ok("Roughness" in bsdf.inputs["Roughness"].links[0].from_node.image.filepath, "Roughness = roughness map")
ok(link_textures.is_directx_normal("A_Normal_DirectX.png") and not link_textures.is_directx_normal("A_Normal.png"),
   "DirectX normal detected")

print("== Painter asks Blender: Get mesh / Show in Blender")
k = katana.get(link_blender.SOURCE_PROP)
api.project.meta["key"] = k; link_blender.poll()
core.waiting = None
for pth, _m in plugin.receive("painter"): plugin.done(pth)
for pth, _m in plugin.receive("blender"): plugin.done(pth)
S.link_auto_receive = False
ok(core.request_mesh() == k, f"request sent for '{k}'")
link_blender.poll()
got = [m for _p, m in plugin.receive("painter") if m.get("action") == "mesh"]
ok(got and got[-1].get("key") == k, "Blender answered at once (even with Auto-receive off) with the mesh")
for o in C.view_layer.objects: o.select_set(False)
ok(core.show_in_blender() == k, "show request sent")
link_blender.poll()
ok(katana.select_get() and C.view_layer.objects.active == katana, "katana selected in Blender")
api.project.meta["key"] = "NotHere"
core.request_mesh(); link_blender.poll()
ok("no objects" in link_blender.state["last"], f"unknown model explained: {link_blender.state['last']}")
S.link_auto_receive = True
for pth, _m in plugin.receive("painter"): plugin.done(pth)
api.project.meta["key"] = k

print("== Painter -> Unreal / Unity straight")
k = api.project.meta.get("key")
import shutil as _sh
_main = os.path.join(plugin.asset_dir(k), k + ".fbx")
for tag in ("unreal", "unity"):
    if os.path.isfile(_main): _sh.copyfile(_main, os.path.join(plugin.asset_dir(k), f"{k}.{tag}.fbx"))
mats = core.send_to_engine("unreal")
um = [m for _p, m in plugin.receive("unreal")]
ok(um and um[-1]["mesh"].endswith(f"{k}.unreal.fbx"), "Unreal gets the mesh Blender made for Unreal")
ok(mats and all({"albedo", "normal", "roughness", "metalness"} <= set(m) for m in mats)
   and not any("Height" in v for m in mats for v in m.values() if isinstance(v, str) and v.endswith(".png") and "height" in v.lower()),
   f"maps sorted per texture set: {[sorted(m) for m in mats]}")
core.send_to_engine("unity")
ok([m for _p, m in plugin.receive("unity")][-1]["mesh"].endswith(f"{k}.unity.fbx"), "Unity gets its own mesh")
for app in ("unreal", "unity"):
    for pth, _m in plugin.receive(app): plugin.done(pth)

print("== Blocked by errors")
for o in C.view_layer.objects: o.select_set(o == katana)  # the selection is what gets sent
C.view_layer.objects.active = katana
bad = katana.data.copy(); bad.materials.append(None)
for i, p in enumerate(bad.polygons): p.material_index = 0 if i % 2 else 2   # some faces on an empty slot
katana.data = bad
n_before = len(plugin.receive("painter"))
try:
    r = bpy.ops.shipmesh.send_to_painter()
except RuntimeError:
    r = {"CANCELLED"}
ok(r == {"CANCELLED"} and len(plugin.receive("painter")) == n_before, "faces on an empty slot: not sent")

print("== Painter: 'Send low poly + textures' always brings the mesh")
n_before = len(link_blender.linked_objects(api.project.meta.get("key") or ""))
core.export_for_blender(with_mesh=True)
msg = plugin.receive("blender")[-1][1]
ok(msg.get("with_mesh") is True and msg.get("mesh"), "message carries the low poly")
link_blender.poll()
key = msg.get("key") or "painter"
ok(len(link_blender.linked_objects(key)) >= 1
   and ("imported" in link_blender.state["last"] or "replaced" in link_blender.state["last"]), link_blender.state["last"])

print("== Painter's 'DefaultMaterial' lands on the sent object, not on a same-named material elsewhere")
other = bpy.data.materials.new("DefaultMaterial"); other.use_fake_user = True   # left over from another asset
bpy.ops.mesh.primitive_torus_add(location=(0, 8, 0)); tor2 = C.active_object; tor2.name = "Donut"
tor2.data.materials.append(bpy.data.materials.new("M_Donut"))
for o in C.view_layer.objects: o.select_set(o == tor2)
C.view_layer.objects.active = tor2
bpy.ops.shipmesh.scan(); bpy.ops.shipmesh.send_to_painter()
for path, _ in plugin.receive("painter"): plugin.done(path)
ok(tor2.get(link_blender.SOURCE_PROP) == "Donut", "sent object remembers its asset")
dtex = os.path.join(tempfile.mkdtemp(), "Donut_DefaultMaterial_BaseColor_Linear Rec.709.png"); png(dtex)
n_obj = len(bpy.data.objects)
link.send("blender", "textures", {"key": "Donut", "texture_sets": {"DefaultMaterial": [dtex]},
                                  "mesh": os.path.join(LINK, "assets", "Donut", "Donut.fbx")}, "painter")
link_blender.poll()
mat = tor2.data.materials[0]
imgs = [n.image for n in mat.node_tree.nodes if n.type == "TEX_IMAGE" and n.image]
ok(imgs and imgs[0].filepath.endswith(".png"), f"Donut's material got the texture: {link_blender.state['last']}")
ok(not any(n.type == "TEX_IMAGE" for n in (other.node_tree.nodes if other.node_tree else [])),
   "the unrelated DefaultMaterial untouched")
ok(len(bpy.data.objects) == n_obj, "no copy imported")

print("== Low poly for Painter is triangulated by default, own switch")
def sent_tris(name):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=os.path.join(LINK, "assets", name, name + ".fbx"))
    new = [o for o in bpy.data.objects if o not in before]
    sizes = {len(p.vertices) for o in new for p in o.data.polygons}
    for o in new: bpy.data.objects.remove(o)
    return sizes
bpy.ops.mesh.primitive_cube_add(location=(0, -8, 0)); box = C.active_object; box.name = "Box"
box.data.materials.append(bpy.data.materials.new("M_Box"))
for o in C.view_layer.objects: o.select_set(o == box)
C.view_layer.objects.active = box
S.triangulate = False
ok(S.link_triangulate is True, "Triangulate for Painter on by default")
bpy.ops.shipmesh.scan(); bpy.ops.shipmesh.send_to_painter()
ok(sent_tris("Box") == {3}, "sent FBX is all triangles")
ok(S.triangulate is False and len(box.data.polygons) == 6, "export setting and the mesh itself untouched")
S.link_triangulate = False
bpy.ops.shipmesh.send_to_painter()
ok(sent_tris("Box") == {4}, "switch off -> quads kept")
S.link_triangulate = True; S.triangulate = True
for path, _ in plugin.receive("painter"): plugin.done(path)

print("== Windows process check survives odd tasklist output")
import subprocess as _sp, types as _types
real_run, real_name = _sp.run, link_blender.os.name
try:
    link_blender.os.name = "nt"
    for out, want in ((None, None), (b"", None), (b'"Adobe Substance 3D Painter.exe","1"', True),
                      (b'"\x9c\xa5explorer.exe","2"', False)):
        _sp.run = lambda *a, o=out, **k: _types.SimpleNamespace(stdout=o, returncode=0)
        got = link_blender.painter_process_running()
        ok(got is want, f"tasklist {out!r} -> {got}")
finally:
    _sp.run, link_blender.os.name = real_run, real_name

print("== Starting Painter: once, also when it was still closing")
launched = []
link_blender.launch_painter = lambda exe: launched.append(exe)
link_blender._launched[0] = 0.0
link.write_status("painter", {"closed": True})
running = [False]
link_blender.painter_process_running = lambda: running[0]
ok(not link_blender.painter_up(), "closed flag = not up")
ok(link_blender.ensure_painter("painter.exe") and len(launched) == 1, "started")
ok(not link_blender.ensure_painter("painter.exe") and len(launched) == 1, "second click: no second Painter")
link_blender._launched[0] = 0.0
link.write_status("painter", {})                     # heartbeat fresh, Painter about to exit
running[0] = True
ok(not link_blender.ensure_painter("painter.exe", wait=0.0), "looks up: not started yet")
link.send("painter", "mesh", {"key": "Late", "mesh": fbx}, "blender")
link.write_status("painter", {"closed": True}); running[0] = False
link_blender._recheck[0]()                           # deadline (wait=0) passed, Painter gone
ok(len(launched) == 2, "started on the re-check once the closing Painter stopped answering")
plugin.write_status("painter", {"plugin": plugin.PLUGIN_VERSION})
for path, _ in plugin.receive("painter"): plugin.done(path)

print("== Plugin install and auto-update")
dst_dir = tempfile.mkdtemp()
dst = link_blender.install_painter_plugin(dst_dir)
ok(filecmp.cmp(dst, link_blender.plugin_source(), shallow=False), "plugin copied into the startup folder")
link_blender.painter_startup_dir = lambda: dst_dir
open(dst, "w").write('PLUGIN_VERSION = "0.0.1"\n')
ok(link_blender.auto_update_plugin() and link_blender.installed_plugin_version() == link_blender.bundled_plugin_version(),
   "old copy replaced on Blender start")
ok(not link_blender.auto_update_plugin(), "up to date: left alone")
ok(link.read_status("painter").get("plugin") == plugin.PLUGIN_VERSION, "Painter reports its plugin version")

sfe.unregister()
ok(not bpy.app.timers.is_registered(link_blender.poll), "timer stopped on unregister")
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
