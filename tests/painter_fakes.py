"""Stand-ins for the substance_painter API used by ShipMesh Link (no Painter needed)."""
import os
import struct
import zlib


def png(path, rgb=(200, 100, 50)):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    raw = b"".join(b"\x00" + bytes(rgb) * 4 for _ in range(4))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class FakeProject:
    class NormalMapFormat: OpenGL = "OpenGL"; DirectX = "DirectX"
    class ReloadMeshStatus: SUCCESS = 0; ERROR = 2
    class Settings:
        def __init__(self, **kw): self.kw = kw
    class MeshReloadingSettings:
        def __init__(self, **kw): self.kw = kw
    def __init__(self):
        self.open = False; self.meta = {}; self.calls = []; self.dirty = False; self.reload_status = 0
    def is_open(self): return self.open
    def is_in_edition_state(self): return self.open
    def needs_saving(self): return self.dirty
    def close(self): self.calls.append(("close",)); self.open = False; self.meta = {}
    def create(self, mesh_file_path, settings, template_file_path=None):
        self.calls.append(("create", mesh_file_path, settings.kw)); self.open = True; self.mesh = mesh_file_path
        self.template = template_file_path
    def last_imported_mesh_path(self): return getattr(self, "mesh", "")
    def reload_mesh(self, path, settings, cb):
        self.calls.append(("reload", path, settings.kw)); self.mesh = path; cb(self.reload_status)
    def Metadata(self, ctx):
        proj = self
        class M:
            def get(self, k): return proj.meta[k]
            def set(self, k, v): proj.meta[k] = v
        return M()

class FakeExport:
    class ExportStatus: Success = "Success"; Warning = "Warning"; Error = "Error"; Cancelled = "Cancelled"
    def __init__(self, sets): self.sets = sets; self.configs = []
    def export_project_textures(self, config):
        self.configs.append(config)
        tex = {}
        for item in config["exportList"]:
            ts = item["rootPath"]
            files = [os.path.join(config["exportPath"], f"Katana_{ts}_{m}.png") for m in ("BaseColor", "Roughness",
                                                                                         "Metallic", "Normal", "Height")]
            for f in files: png(f)
            tex[(ts, "")] = files
        return type("R", (), {"status": "Success", "message": "", "textures": tex})()

class FakeResource:
    class ResourceID:
        def __init__(self, context, name): self.u = f"resource://{context}/{name}"
        def url(self): return self.u

class FakeTextureSet:
    def __init__(self, names): self.names = names
    def all_texture_sets(self):
        return [type("TS", (), {"name": n})() for n in self.names]

class FakeAPI:
    def __init__(self):
        self.project = FakeProject(); self.export = FakeExport(["M_Blade", "M_Handle"])
        self.resource = FakeResource(); self.textureset = FakeTextureSet(["M_Blade", "M_Handle"])
