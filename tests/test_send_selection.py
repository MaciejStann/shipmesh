"""Export / Link take what is selected now, not an older Scan; Link warns before sending
other objects under a name Painter already has."""
import os, sys, tempfile
_T = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from shipmesh import export_core, link_blender, operators
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

def select(*objs):
    for o in C.view_layer.objects: o.select_set(o in objs)
    C.view_layer.objects.active = objs[0] if objs else None

bpy.ops.mesh.primitive_cube_add(); katana = C.active_object; katana.name = "katana_merged"
bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0)); knot = C.active_object; knot.name = "KnotA_low"
S.file_name = "katana_merged"
d = tempfile.mkdtemp()
link_blender.link.asset_dir = lambda key: d
link_blender.link.send = lambda *a, **k: None

select(katana); bpy.ops.shipmesh.scan()
okk, _m, key = link_blender.send_mesh(C, S, operators._ensure_export_set(C))
ok(okk and [o.name for o in link_blender.source_objects(key)] == ["katana_merged"], "katana sent")

select(knot)  # older Scan still holds the katana
objs = operators._ensure_export_set(C)
ok([o.name for o in objs] == ["KnotA_low"], f"selection wins over the old Scan: {[o.name for o in objs]}")
k, before = link_blender.other_parts(C, S, objs)
ok(k == "katana_merged" and before == ["katana_merged"], f"Link sees other parts under that name: {before}")
select(katana)
objs = operators._ensure_export_set(C)
ok(link_blender.other_parts(C, S, objs)[1] == [], "same objects again: no question")
select()
ok([o.name for o in operators._ensure_export_set(C)] == ["katana_merged"], "nothing selected: last set kept")
print("RESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
sys.exit(1 if FAIL else 0)
