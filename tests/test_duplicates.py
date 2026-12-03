"""Duplicates by content, not by name; issue tooltip button."""
import sys
import os as _os; _T = _os.path.dirname(_os.path.abspath(__file__)); sys.path.insert(0, _os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from fakeui import draw_all
C = bpy.context; S = C.scene.sfe
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

def mat(name, color=None):
    m = bpy.data.materials.new(name)
    if m.node_tree is None: m.use_nodes = True
    if color:
        bsdf = next(n for n in m.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
        bsdf.inputs["Base Color"].default_value = color
        m.diffuse_color = color
    return m

base = mat("Material")
same = mat("Material.001")                         # identical copy -> duplicate
orange = mat("Material.002", (1.0, 0.4, 0.1, 1))  # different look -> NOT a duplicate
objs = []
for i, m in enumerate((same, orange)):
    bpy.ops.mesh.primitive_cube_add(location=(i * 3, 0, 0)); o = C.active_object; o.data.materials.append(m); objs.append(o)
for o in C.view_layer.objects: o.select_set(False)
bpy.ops.shipmesh.scan()
d = {e.name: e.duplicate_of for e in S.materials}
print("   duplicate_of:", d)
ok(d["Material.001"] == "Material", "identical copy flagged")
ok(d["Material.002"] == "", "different material NOT flagged")
bpy.ops.shipmesh.fix_duplicates()
ok({e.name: (e.include, e.remap.name if e.remap else None) for e in S.materials}
   == {"Material.001": (False, "Material"), "Material.002": (True, None)}, "Fix .001 merges only the real copy")

print("== issue line: tooltip + click selects object")
idx = next(i for i, it in enumerate(S.issues) if it.obj_name)
desc = sfe.operators.SHIPMESH_OT_issue_info.description(C, type("P", (), {"index": idx})())
ok(S.issues[idx].message in desc, f"tooltip: {desc!r}")
for o in C.view_layer.objects: o.select_set(False)
ok(bpy.ops.shipmesh.issue_info(index=idx) == {"FINISHED"} and C.selected_objects[0].name == S.issues[idx].obj_name,
   "click selects the object")
draw_all(sfe.ui.classes, C, ok)
sfe.unregister()
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
