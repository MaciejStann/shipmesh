"""Top bar quick bar: per-app toggles, send/receive buttons, waiting counts,
receive limited to one app."""
import os, sys
_T = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(_T)); sys.path.insert(0, _T)
import bpy  # noqa
bpy.ops.wm.read_factory_settings(use_empty=True)
import shipmesh as sfe
sfe.register()
from shipmesh import link_blender, props, ui
from fakeui import FakeLayout
C = bpy.context
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

# the add-on is loaded from the repo here, not as an installed add-on: give it preferences to read
class P:  # stands in for AddonPreferences
    quick_painter, quick_zbrush, quick_maya = True, True, False
props.preferences = lambda context: P

ok(ui.draw_quick_bar in bpy.types.TOPBAR_HT_upper_bar._dyn_ui_initialize(), "bar hooked into the top bar")

calls = []
class Rec(FakeLayout):
    def row(self, **kw):
        self._kw("row", kw); return Rec()
    def operator(self, idname, **kw):
        op = FakeLayout.operator(self, idname, **kw)
        calls.append((idname, kw.get("text"), kw.get("icon")))
        return op
class Hdr: layout = Rec()
class Reg: alignment = "RIGHT"
class Ctx:  # the top bar's right-hand region
    region = Reg
    mode = "OBJECT"
C = Ctx
ui.draw_quick_bar(Hdr, C)
sends = [c[0] for c in calls if c[2] == "EXPORT"]
ok(sends == ["shipmesh.send_to_painter", "shipmesh.send_to_zbrush"], f"only ticked apps: {sends}")

calls.clear(); link_blender.state["waiting_by"] = {"painter": 2}
ui.draw_quick_bar(Hdr, C)
ok(("shipmesh.link_receive", "2", "IMPORT") in calls, "waiting count on the Painter receive button")

calls.clear(); P.quick_painter = P.quick_zbrush = False
ui.draw_quick_bar(Hdr, C)
ok(not calls, "nothing ticked: no bar")

calls.clear(); P.quick_painter = True; Reg.alignment = "LEFT"
ui.draw_quick_bar(Hdr, C)
ok(not calls, "left part of the top bar: nothing (drawn once, on the right)")
Reg.alignment = "RIGHT"
C = bpy.context

# receive limited to one app
handled = []
link_blender.my_messages = lambda: [("a", {"from": "painter", "action": "textures"}),
                                    ("b", {"from": "maya", "action": "scene"})]
link_blender.handle = lambda m: handled.append(m["from"]) or "ok"
link_blender.link.done = lambda p: None
bpy.ops.shipmesh.link_receive(source="maya")
ok(handled == ["maya"], f"Receive from Maya only: {handled}")
handled.clear(); bpy.ops.shipmesh.link_receive()
ok(handled == ["painter", "maya"], "Receive without source: all")

sfe.unregister()
ok(ui.draw_quick_bar not in bpy.types.TOPBAR_HT_upper_bar._dyn_ui_initialize(), "bar removed on unregister")
print("RESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
sys.exit(1 if FAIL else 0)
