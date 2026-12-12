"""ShipMesh Link for Unreal Engine 5 (Python Editor Script Plugin).

Installed by the ShipMesh Blender add-on into Documents/UnrealEngine/Python, where every
project's editor finds it at start (init_unreal.py imports it). The project needs the
"Python Editor Script Plugin" enabled.

- Blender sends a mesh -> imported into /Game/ShipMesh/<name>, one static mesh with its
  materials and textures. Sending again reimports over the same assets (references, the
  actor in the level and your material edits on instances stay).
- The first import puts an actor at the origin of the open level and shows the asset in
  the Content Browser.

Exchange: files in a shared folder, same protocol as shipmesh/link.py in the add-on.
"""
import json
import os
import re
import struct
import zlib
import sys
import time
import uuid

APP = "unreal"
PLUGIN_VERSION = "0.3.0"  # bumped with every change; Blender updates the installed copy
PROTOCOL = 1
POLL_SECONDS = 0.5
CONTENT_ROOT = "/Game/ShipMesh"


# ---------------------------------------------------------------------------
# Protocol (keep in sync with shipmesh/link.py)
# ---------------------------------------------------------------------------

def root():
    custom = os.environ.get("SHIPMESH_LINK_DIR")
    if custom:
        return custom
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "ShipMesh", "Link")


def inbox(app):
    return os.path.join(root(), app, "inbox")


def _write_json_atomic(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def send(to_app, action, payload, from_app=APP):
    msg_id = f"{time.time_ns()}_{uuid.uuid4().hex[:6]}"
    msg = dict(payload, protocol=PROTOCOL, id=msg_id, action=action, to=to_app, time=time.time())
    msg["from"] = from_app
    _write_json_atomic(os.path.join(inbox(to_app), msg_id + ".json"), msg)
    return msg_id


def receive(app=APP):
    folder = inbox(app)
    if not os.path.isdir(folder):
        return []
    out = []
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(folder, name)
        try:
            with open(path, encoding="utf-8") as f:
                msg = json.load(f)
        except (OSError, ValueError):
            done(path)
            continue
        if msg.get("protocol") != PROTOCOL:
            done(path)
            continue
        out.append((path, msg))
    return out


def done(path):
    try:
        os.remove(path)
    except OSError:
        pass


def write_status(app=APP, info=None):
    _write_json_atomic(os.path.join(root(), "status", app + ".json"),
                       dict(info or {}, app=app, time=time.time(), protocol=PROTOCOL))


def log(text):
    print("[ShipMesh Link]", text)
    try:
        path = os.path.join(root(), "logs", "unreal.log")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
    except OSError:
        pass


def safe_name(name):
    name = re.sub(r"[^A-Za-z0-9_]+", "_", (name or "").strip()).strip("_")
    return name or "Material"


def write_png(path, rgba, size=4):
    """A tiny solid-colour PNG (default textures for the master material)."""
    raw = b"".join(b"\x00" + bytes(rgba) * size for _ in range(size))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)
    return path


# ---------------------------------------------------------------------------
# Logic (the unreal module comes in as a parameter, so tests can use a stand-in)
# ---------------------------------------------------------------------------

MAT_DIR = CONTENT_ROOT + "/Materials"
MASTER = MAT_DIR + "/M_ShipMesh"
# parameter, map key, sampler, default colour, sRGB
PARAMS = (("BaseColor", "albedo", "SAMPLERTYPE_COLOR", (255, 255, 255, 255), True),
          ("Normal", "normal", "SAMPLERTYPE_NORMAL", (128, 128, 255, 255), False),
          ("Roughness", "roughness", "SAMPLERTYPE_LINEAR_COLOR", (128, 128, 128, 255), False),
          ("Metallic", "metalness", "SAMPLERTYPE_LINEAR_COLOR", (0, 0, 0, 255), False))
OUTPUTS = {"BaseColor": ("RGB", "MP_BASE_COLOR"), "Normal": ("RGB", "MP_NORMAL"),
           "Roughness": ("R", "MP_ROUGHNESS"), "Metallic": ("R", "MP_METALLIC")}

class LinkCore:
    def __init__(self, unreal, log=log):
        self.ue = unreal
        self.log = log

    def poll(self):
        n = 0
        for path, msg in receive():
            try:
                if msg.get("action") == "mesh":
                    self.handle_mesh(msg)
                else:
                    self.log(f"Ignored '{msg.get('action')}'")
            except Exception as ex:  # noqa: BLE001 - one bad message must not stop the Link
                self.log(f"Link error: {ex}")
            done(path)
            n += 1
        return n

    def _options(self):
        """One static mesh with its materials and textures (legacy FBX options; Interchange
        reads them too)."""
        ue = self.ue
        try:
            ui = ue.FbxImportUI()
            ui.set_editor_property("import_mesh", True)
            ui.set_editor_property("import_materials", True)
            ui.set_editor_property("import_textures", True)
            ui.set_editor_property("import_as_skeletal", False)
            ui.set_editor_property("import_animations", False)
            data = ui.get_editor_property("static_mesh_import_data")
            data.set_editor_property("combine_meshes", True)
            return ui
        except Exception:  # noqa: BLE001 - an engine without these options: defaults
            return None

    def handle_mesh(self, msg):
        ue = self.ue
        mesh, key = msg.get("mesh") or "", msg.get("key") or "asset"
        if not os.path.isfile(mesh):
            self.log(f"Mesh not found: {mesh}")
            return []
        dest = f"{CONTENT_ROOT}/{key}"
        existed = ue.EditorAssetLibrary.does_asset_exist(f"{dest}/{key}")
        task = ue.AssetImportTask()
        task.set_editor_property("filename", mesh)
        task.set_editor_property("destination_path", dest)
        task.set_editor_property("destination_name", key)
        task.set_editor_property("automated", True)
        task.set_editor_property("replace_existing", True)
        task.set_editor_property("save", True)
        options = self._options()
        if options is not None:
            task.set_editor_property("options", options)
        ue.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
        paths = list(task.get_editor_property("imported_object_paths") or [])
        if not paths:
            self.log(f"Unreal imported nothing from {os.path.basename(mesh)} - see the Output Log")
            return []
        assets = [a for a in (ue.EditorAssetLibrary.load_asset(p) for p in paths) if a is not None]
        meshes = [a for a in assets if isinstance(a, ue.StaticMesh)]
        try:
            ue.EditorAssetLibrary.sync_browser_to_objects(paths)
        except Exception:  # noqa: BLE001
            pass
        if not existed and meshes:
            self._place(meshes[0])
        note = ""
        if msg.get("materials") and meshes:
            try:
                done_slots, slots = self.apply_materials(msg["materials"], dest, meshes)
                note = f", {done_slots}/{slots} material slot(s) with ShipMesh textures"
            except Exception as ex:  # noqa: BLE001 - the mesh is in; report the material problem
                note = f", materials not set ({ex})"
        self.log(f"{'Reimported' if existed else 'Imported'} '{key}' into {dest} "
                 f"({len(meshes)} mesh(es), {len(assets) - len(meshes)} other asset(s){note})")
        return paths

    # --- materials ----------------------------------------------------------
    def _set(self, obj, prop, value):
        try:
            obj.set_editor_property(prop, value)
        except Exception:  # noqa: BLE001 - property names differ a little between versions
            pass

    def import_texture(self, path, dest, kind):
        ue = self.ue
        task = ue.AssetImportTask()
        for k, v in (("filename", path), ("destination_path", dest), ("automated", True),
                     ("replace_existing", True), ("save", True)):
            task.set_editor_property(k, v)
        ue.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
        paths = list(task.get_editor_property("imported_object_paths") or [])
        tex = ue.EditorAssetLibrary.load_asset(paths[0]) if paths else None
        if tex is None:
            return None
        if kind == "normal":
            self._set(tex, "srgb", False)
            self._set(tex, "compression_settings", ue.TextureCompressionSettings.TC_NORMALMAP)
            self._set(tex, "flip_green_channel", True)  # Blender / Painter export OpenGL normals
        elif kind in ("roughness", "metalness"):
            self._set(tex, "srgb", False)
        try:
            ue.EditorAssetLibrary.save_loaded_asset(tex)
        except Exception:  # noqa: BLE001
            pass
        return tex

    def master(self):
        """M_ShipMesh: BaseColor / Normal / Roughness / Metallic texture parameters (made once)."""
        ue = self.ue
        lib = ue.EditorAssetLibrary
        if lib.does_asset_exist(MASTER):
            return lib.load_asset(MASTER)
        tools = ue.AssetToolsHelpers.get_asset_tools()
        mel = ue.MaterialEditingLibrary
        mat = tools.create_asset("M_ShipMesh", MAT_DIR, ue.Material, ue.MaterialFactoryNew())
        for i, (param, kind, sampler, colour, _srgb) in enumerate(PARAMS):
            png = write_png(os.path.join(root(), "ue_defaults", f"T_ShipMesh_Default{param}.png"), colour)
            default = self.import_texture(png, MAT_DIR + "/Defaults", kind)
            node = mel.create_material_expression(mat, ue.MaterialExpressionTextureSampleParameter2D, -400, i * 260)
            node.set_editor_property("parameter_name", param)
            node.set_editor_property("sampler_type", getattr(ue.MaterialSamplerType, sampler))
            if default is not None:
                node.set_editor_property("texture", default)
            out, prop = OUTPUTS[param]
            mel.connect_material_property(node, out, getattr(ue.MaterialProperty, prop))
        mel.recompile_material(mat)
        lib.save_loaded_asset(mat)
        return mat

    def apply_materials(self, materials, dest, meshes):
        """A material instance of M_ShipMesh per material, with its textures, on the slot of the
        same name. Returns (slots set, slots seen)."""
        ue = self.ue
        lib = ue.EditorAssetLibrary
        mel = ue.MaterialEditingLibrary
        tools = ue.AssetToolsHelpers.get_asset_tools()
        parent = self.master()
        by_name = {}
        for md in materials:
            name = md.get("name") or ""
            mi_path = f"{dest}/Materials/MI_{safe_name(name)}"
            if lib.does_asset_exist(mi_path):
                mi = lib.load_asset(mi_path)
            else:
                mi = tools.create_asset(f"MI_{safe_name(name)}", f"{dest}/Materials", ue.MaterialInstanceConstant,
                                        ue.MaterialInstanceConstantFactoryNew())
                mel.set_material_instance_parent(mi, parent)
            for param, kind, _s, _c, _srgb in PARAMS:
                path = md.get(kind)
                if path and os.path.isfile(path):
                    tex = self.import_texture(path, f"{dest}/Textures", kind)
                    if tex is not None:
                        mel.set_material_instance_texture_parameter_value(mi, param, tex)
            lib.save_loaded_asset(mi)
            by_name[name] = mi
        done_slots = slots = 0
        for mesh in meshes:
            for i, slot in enumerate(mesh.get_editor_property("static_materials") or []):
                slots += 1
                name = str(slot.get_editor_property("material_slot_name"))
                mi = by_name.get(name) or next((v for k, v in by_name.items() if safe_name(k) == safe_name(name)), None)
                if mi is not None:
                    mesh.set_material(i, mi)
                    done_slots += 1
            lib.save_loaded_asset(mesh)
        return done_slots, slots

    def _place(self, mesh):
        """First import: an actor at the origin of the open level, so it is on screen."""
        ue = self.ue
        try:
            sub = ue.get_editor_subsystem(ue.EditorActorSubsystem)
            sub.spawn_actor_from_object(mesh, ue.Vector(0, 0, 0))
        except Exception:  # noqa: BLE001 - older API
            try:
                ue.EditorLevelLibrary.spawn_actor_from_object(mesh, ue.Vector(0, 0, 0))
            except Exception as ex:  # noqa: BLE001
                self.log(f"Could not place it in the level ({ex})")


    # --- back to Blender -----------------------------------------------------
    def selected_meshes(self):
        """Static meshes picked in the Content Browser, else those of the selected actors."""
        ue = self.ue
        out = []
        try:
            out = [a for a in ue.EditorUtilityLibrary.get_selected_assets() if isinstance(a, ue.StaticMesh)]
        except Exception:  # noqa: BLE001
            pass
        if not out:
            try:
                actors = ue.get_editor_subsystem(ue.EditorActorSubsystem).get_selected_level_actors()
            except Exception:  # noqa: BLE001
                actors = []
            for actor in actors:
                for comp in actor.get_components_by_class(ue.StaticMeshComponent):
                    mesh = comp.get_editor_property("static_mesh")
                    if mesh is not None and mesh not in out:
                        out.append(mesh)
        return out

    def key_of(self, mesh):
        """Models that came from Blender keep their name (/Game/ShipMesh/<name>/...)."""
        path = str(mesh.get_path_name())
        m = re.match(re.escape(CONTENT_ROOT) + r"/([^/]+)/", path)
        return m.group(1) if m else safe_name(str(mesh.get_name()))

    def send_selected(self):
        ue = self.ue
        meshes = self.selected_meshes()
        if not meshes:
            self.log("Select a static mesh (Content Browser) or an actor first")
            return []
        sent = []
        for mesh in meshes:
            key = self.key_of(mesh)
            folder = os.path.join(root(), "assets", key)
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, key + "_from_unreal.fbx")
            task = ue.AssetExportTask()
            for k, v in (("object", mesh), ("filename", path), ("automated", True), ("prompt", False),
                         ("replace_identical", True)):
                task.set_editor_property(k, v)
            try:
                task.set_editor_property("exporter", ue.StaticMeshExporterFBX())
                task.set_editor_property("options", ue.FbxExportOption())
            except Exception:  # noqa: BLE001 - let Unreal pick the exporter
                pass
            if not ue.Exporter.run_asset_export_task(task) or not os.path.isfile(path):
                self.log(f"Could not export '{key}' - see the Output Log")
                continue
            send("blender", "mesh_back", {"key": key, "fbx": path})
            sent.append(key)
        if sent:
            self.log(f"Sent to Blender: {', '.join(sent)}")
        return sent


# ---------------------------------------------------------------------------
# Editor hook (runs only inside Unreal)
# ---------------------------------------------------------------------------

_STATE = {"core": None, "handle": None, "next": 0.0, "beat": 0.0}


def _tick(_delta):
    now = time.time()
    if now < _STATE["next"]:
        return
    _STATE["next"] = now + POLL_SECONDS
    if now - _STATE["beat"] > 1.0:
        _STATE["beat"] = now
        try:
            write_status(APP, {"plugin": PLUGIN_VERSION})
        except OSError:
            pass
    try:
        _STATE["core"].poll()
    except Exception as ex:  # noqa: BLE001 - never stop the tick
        log(f"Link error: {ex}")


def send_selected():
    """Menu: ShipMesh > Send selected to Blender."""
    if _STATE["core"] is not None:
        _STATE["core"].send_selected()


def _menu(unreal):
    try:
        menus = unreal.ToolMenus.get()
        main = menus.find_menu("LevelEditor.MainMenu")
        if main is None:
            return
        sub = menus.find_menu("LevelEditor.MainMenu.ShipMesh") or main.add_sub_menu(
            "ShipMesh", "", "ShipMesh", "ShipMesh", "ShipMesh Link")
        entry = unreal.ToolMenuEntry(name="ShipMeshSendToBlender", type=unreal.MultiBlockType.MENU_ENTRY)
        entry.set_label("Send selected to Blender")
        entry.set_tool_tip("Export the selected static mesh (or the selected actor's) and send it to Blender")
        entry.set_string_command(unreal.ToolMenuStringCommandType.PYTHON, "",
                                 "import shipmesh_unreal; shipmesh_unreal.send_selected()")
        sub.add_menu_entry("Link", entry)
        menus.refresh_all_widgets()
    except Exception as ex:  # noqa: BLE001 - the menu is a convenience
        log(f"Menu not added ({ex})")


def start():
    import unreal
    if _STATE["handle"] is not None:
        return
    _STATE["core"] = LinkCore(unreal)
    _menu(unreal)
    _STATE["handle"] = unreal.register_slate_post_tick_callback(_tick)
    try:
        unreal.register_python_shutdown_callback(stop)
    except Exception:  # noqa: BLE001
        pass
    log(f"ShipMesh Link {PLUGIN_VERSION} ready")


def stop():
    import unreal
    if _STATE["handle"] is not None:
        unreal.unregister_slate_post_tick_callback(_STATE["handle"])
        _STATE["handle"] = None
    try:
        write_status(APP, {"closed": True, "plugin": PLUGIN_VERSION})
    except OSError:
        pass
