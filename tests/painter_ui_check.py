"""Runs the Painter plugin's Qt part (LinkPlugin) on a stand-in substance_painter package,
offscreen. Not part of run_all.py: needs PySide6 (pip install PySide6-Essentials).

    QT_QPA_PLATFORM=offscreen python tests/painter_ui_check.py
"""
import os, sys, tempfile, types
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["SHIPMESH_LINK_DIR"] = tempfile.mkdtemp()
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "shipmesh", "companions", "painter"))
from PySide6 import QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
FAIL = []
def ok(c, m):
    print(("  PASS " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

# ---- stand-in substance_painter package (enough for LinkPlugin) ----
from painter_fakes import FakeProject, FakeExport, FakeResource, FakeTextureSet  # noqa: E402

sp = types.ModuleType("substance_painter")
class Dispatcher:
    def __init__(self): self.handlers = {}
    def connect_strong(self, evt, cb): self.handlers.setdefault(evt, []).append(cb)
    def connect(self, evt, cb): self.connect_strong(evt, cb)
    def disconnect(self, evt, cb): self.handlers.get(evt, []).remove(cb)
    def emit(self, evt, e=None):
        for cb in list(self.handlers.get(evt, [])): cb(e)
event = types.ModuleType("substance_painter.event")
for n in ("ProjectEditionEntered", "ExportTexturesEnded", "GraphicalUserInterfaceStarted"):
    setattr(event, n, type(n, (), {}))
event.DISPATCHER = Dispatcher()
ui = types.ModuleType("substance_painter.ui")
ui.started = False
ui.docks = []
def add_dock_widget(w):
    if not ui.started:
        raise RuntimeError("ServiceNotFoundError")
    d = QtWidgets.QDockWidget(); d.setWidget(w); ui.docks.append(w); return d
ui.add_dock_widget = add_dock_widget
ui.delete_ui_element = lambda w: ui.docks.remove(w)
proj = FakeProject()
project = types.ModuleType("substance_painter.project")
for n in ("NormalMapFormat", "ReloadMeshStatus", "Settings", "MeshReloadingSettings"):
    setattr(project, n, getattr(FakeProject, n))
for n in ("is_open", "is_in_edition_state", "needs_saving", "close", "create", "reload_mesh", "Metadata"):
    setattr(project, n, getattr(proj, n))
export = types.ModuleType("substance_painter.export")
fexp = FakeExport([])
export.ExportStatus = FakeExport.ExportStatus
export.export_project_textures = fexp.export_project_textures
resource = types.ModuleType("substance_painter.resource"); resource.ResourceID = FakeResource.ResourceID
textureset = types.ModuleType("substance_painter.textureset")
textureset.all_texture_sets = FakeTextureSet(["M_Blade"]).all_texture_sets
for name, mod in (("event", event), ("ui", ui), ("project", project), ("export", export),
                  ("resource", resource), ("textureset", textureset)):
    setattr(sp, name, mod); sys.modules["substance_painter." + name] = mod
sys.modules["substance_painter"] = sp

import shipmesh_link as plugin  # noqa: E402

print("== Startup before Painter's UI is up")
plugin.start_plugin()
P = plugin.PLUGIN
ok(P is not None and P.dock is None and P.core.paused, "no dock yet, paused")
plugin.send("painter", "mesh", {"key": "Katana", "mesh": __file__}, "blender")
P._tick()
ok(not proj.calls, "message not handled before the UI is up")
ui.started = True
event.DISPATCHER.emit(event.GraphicalUserInterfaceStarted)
ok(P.dock is not None and not P.core.paused and ui.docks == [P.widget], "dock added once the UI started")

print("== Timer tick handles the message")
P._tick()
ok(proj.calls and proj.calls[0][0] == "create", "project created from the tick")
event.DISPATCHER.emit(event.ProjectEditionEntered)
ok(proj.meta.get("key") == "Katana", "tagged via ProjectEditionEntered")
ok(P.status.text() in ("Blender: connected", "Blender: not running"), f"status label: {P.status.text()}")
ok("New project" in P.log_view.toPlainText(), "log shows activity")

print("== Other asset, nothing unsaved -> switches on its own")
plugin.send("painter", "mesh", {"key": "Torus", "mesh": __file__}, "blender")
P._tick()
ok(P.wait_box.isHidden() and proj.calls[-2][0] == "close" and proj.calls[-1][0] == "create", "switched, no question")
event.DISPATCHER.emit(event.ProjectEditionEntered)

print("== Waiting box + popup when there is unsaved work")
proj.dirty = True
asked = []
QtWidgets.QMessageBox.exec = lambda box: asked.append(box.text()) or 0   # user closes it = Later
plugin.send("painter", "mesh", {"key": "Saya", "mesh": __file__}, "blender")
P._tick()
app.processEvents()
ok(not P.wait_box.isHidden(), "choice box shown")
ok(asked and "Saya" in asked[0] and "unsaved" in asked[0], f"popup asked: {asked}")
P.core.resolve_waiting("skip")
ok(P.wait_box.isHidden(), "hidden after Ignore")
proj.dirty = False

print("== Plugin file updated by Blender -> reloads itself, no Painter restart")
reloaded = []
sys.modules["substance_painter_plugins"] = types.SimpleNamespace(reload_plugin=lambda m: reloaded.append(m))
P._tick()                                            # remembers the file time
st = os.stat(plugin.__file__); os.utime(plugin.__file__, (st.st_atime, st.st_mtime + 5))
P._tick(); app.processEvents()
os.utime(plugin.__file__, (st.st_atime, st.st_mtime))
ok(reloaded and reloaded[0] is plugin and not P.timer.isActive(), "reload_plugin called, old timer stopped")
P.timer.start(1000)

print("== Buttons")
buttons = {b.text(): b for b in P.widget.findChildren(QtWidgets.QPushButton)}
ok(set(buttons) >= {"Copy log", "Send textures to Blender", "Send low poly + textures to Blender", "Update mesh (keep painting)",
                    "New project", "Ignore"}, f"buttons: {sorted(buttons)}")
buttons["Send textures to Blender"].click()
ok(len(plugin.receive("blender")) == 1, "Send textures button -> message for Blender")
buttons["Copy log"].click()
ok("ShipMesh Link (Painter)" in QtWidgets.QApplication.clipboard().text(), "Copy log fills the clipboard")
box = P.widget.findChildren(QtWidgets.QCheckBox)[0]
box.setChecked(False)
ok(P.core.auto_send is False, "checkbox switches auto-send")

print("== Shutdown")
plugin.close_plugin()
ok(plugin.PLUGIN is None and ui.docks == [] and not P.timer.isActive(), "timer stopped, dock removed")
import json as _j; ok(_j.load(open(os.path.join(plugin.root(), "status", "painter.json"))).get("closed") is True, "status says closed on shutdown")
ok(not event.DISPATCHER.handlers.get(event.ExportTexturesEnded), "event handlers disconnected")
print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
