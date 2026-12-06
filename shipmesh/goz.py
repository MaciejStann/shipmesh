"""GoZ binary files (ZBrush's exchange format), read and written without Blender.

Layout, as ZBrush 2026 writes it:
    32-byte header  b"GoZb 1.0 ZBrush GoZ Binary" + b"......"
    chunks          tag (4 bytes) | size (uint32, whole chunk incl. these 8 bytes) | payload
    end             tag 0, then zero padding (16 bytes in total)
Most chunks start their payload with a uint64 element count. Faces are 4 uint32 each,
0xFFFFFFFF in the 4th slot = triangle. UVs are 4 (u, v) pairs per face, V pointing down.
Polypaint is B, G, R, A bytes per vertex. Mask and polygroups are uint16 per vertex / face.
Map chunks hold a file path.
"""
import os
import struct

import numpy as np

HEADER = b"GoZb 1.0 ZBrush GoZ Binary" + b"." * 6
TRI = 0xFFFFFFFF

T_OBJECT = 0x00000001
T_NAME = 0x00001389
T_SUBDIV = 0x0000138A
T_VERTS = 0x00002711
T_FACES = 0x00004E21
T_UVS = 0x000061A9
T_POLYPAINT = 0x000088B9
T_MASK = 0x00007532
T_GROUPS = 0x00009C41
T_TEXTURE = 0x0000AFC9
T_DISPLACEMENT = 0x0000D6D9
T_NORMAL = 0x0000C351
MAP_TAGS = {T_TEXTURE: "texture", T_DISPLACEMENT: "displacement", T_NORMAL: "normal"}


class GoZMesh:
    """verts (N,3) float32, faces (F,4) uint32 (TRI in the 4th slot for triangles),
    uvs (F,4,2) float32 or None, groups (F,) uint16 or None, polypaint (N,3) uint8 RGB or None,
    mask (N,) uint16 or None (65535 = unmasked), maps {"normal"|"displacement"|"texture": path}."""

    def __init__(self, name, verts, faces, uvs=None, groups=None, polypaint=None, mask=None, maps=None,
                 subdiv=None):
        self.name = name
        self.verts = np.asarray(verts, dtype=np.float32).reshape(-1, 3)
        self.faces = np.asarray(faces, dtype=np.uint32).reshape(-1, 4)
        self.uvs = None if uvs is None else np.asarray(uvs, dtype=np.float32).reshape(-1, 4, 2)
        self.groups = None if groups is None else np.asarray(groups, dtype=np.uint16).reshape(-1)
        self.polypaint = None if polypaint is None else np.asarray(polypaint, dtype=np.uint8).reshape(-1, 3)
        self.mask = None if mask is None else np.asarray(mask, dtype=np.uint16).reshape(-1)
        self.maps = dict(maps or {})
        self.subdiv = subdiv

    def face_lists(self):
        """Faces as Python lists of 3 or 4 vertex indices."""
        out = []
        for f in self.faces.tolist():
            out.append(f[:3] if f[3] == TRI else f)
        return out


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def read(path):
    with open(path, "rb") as f:
        data = f.read()
    if not data.startswith(b"GoZb"):
        raise ValueError(f"{os.path.basename(path)} is not a GoZ file")
    pos, name = 32, os.path.splitext(os.path.basename(path))[0]
    verts = faces = uvs = groups = polypaint = mask = subdiv = None
    maps = {}
    n = len(data)
    while pos + 8 <= n:
        tag, size = struct.unpack_from("<II", data, pos)
        if tag == 0:
            break
        if size < 8 or pos + size > n:
            raise ValueError(f"Damaged GoZ chunk {tag:#x} at {pos}")
        body = data[pos + 8:pos + size]
        if tag == T_OBJECT:
            raw = body[8:].split(b"\0", 1)[0].decode("utf-8", "replace")
            name = raw[len("GoZMesh_"):] if raw.startswith("GoZMesh_") else raw
        elif tag == T_SUBDIV:
            subdiv = struct.unpack_from("<I", body, 8)[0] if len(body) >= 12 else None
        elif tag == T_VERTS:
            cnt = struct.unpack_from("<Q", body)[0]
            verts = np.frombuffer(body, dtype="<f4", count=cnt * 3, offset=8).reshape(-1, 3)
        elif tag == T_FACES:
            cnt = struct.unpack_from("<Q", body)[0]
            faces = np.frombuffer(body, dtype="<u4", count=cnt * 4, offset=8).reshape(-1, 4)
        elif tag == T_UVS:
            cnt = struct.unpack_from("<Q", body)[0]
            uvs = np.frombuffer(body, dtype="<f4", count=cnt * 8, offset=8).reshape(-1, 4, 2)
        elif tag == T_POLYPAINT:
            cnt = struct.unpack_from("<I", body)[0]  # then a float (1.0), then B,G,R,A per vertex
            bgra = np.frombuffer(body, dtype=np.uint8, count=cnt * 4, offset=8).reshape(-1, 4)
            polypaint = bgra[:, 2::-1].copy()
        elif tag == T_MASK:
            cnt = struct.unpack_from("<Q", body)[0]
            mask = np.frombuffer(body, dtype="<u2", count=cnt, offset=8)
        elif tag == T_GROUPS:
            cnt = struct.unpack_from("<Q", body)[0]
            groups = np.frombuffer(body, dtype="<u2", count=cnt, offset=8)
        elif tag in MAP_TAGS:
            maps[MAP_TAGS[tag]] = body[8:].split(b"\0", 1)[0].decode("utf-8", "replace").strip()
        # anything else (0x1389 name block, 0x9C42 polygroup flags, ...) is skipped by its size
        pos += size
    if verts is None or faces is None:
        raise ValueError(f"{os.path.basename(path)} has no mesh")
    return GoZMesh(name, verts, faces, uvs, groups, polypaint, mask, maps, subdiv)


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

def _chunk(tag, payload):
    return struct.pack("<II", tag, len(payload) + 8) + payload


def write(path, mesh):
    """Write a GoZMesh atomically (ZBrush may be reading the folder)."""
    name_b = ("GoZMesh_" + mesh.name).encode("utf-8")
    parts = [HEADER,
             _chunk(T_OBJECT, struct.pack("<Q", 1) + name_b),
             _chunk(T_NAME, struct.pack("<QI", 1, 0)),
             _chunk(T_VERTS, struct.pack("<Q", len(mesh.verts)) + mesh.verts.astype("<f4").tobytes()),
             _chunk(T_FACES, struct.pack("<Q", len(mesh.faces)) + mesh.faces.astype("<u4").tobytes())]
    if mesh.uvs is not None:
        parts.append(_chunk(T_UVS, struct.pack("<Q", len(mesh.uvs)) + mesh.uvs.astype("<f4").tobytes()))
    if mesh.polypaint is not None:
        bgra = np.zeros((len(mesh.polypaint), 4), dtype=np.uint8)
        bgra[:, :3] = mesh.polypaint[:, ::-1]
        parts.append(_chunk(T_POLYPAINT, struct.pack("<If", len(bgra), 1.0) + bgra.tobytes()))
    if mesh.mask is not None:
        parts.append(_chunk(T_MASK, struct.pack("<Q", len(mesh.mask)) + mesh.mask.astype("<u2").tobytes()))
    if mesh.groups is not None:
        parts.append(_chunk(T_GROUPS, struct.pack("<Q", len(mesh.groups)) + mesh.groups.astype("<u2").tobytes()))
    for tag, key in MAP_TAGS.items():
        if mesh.maps.get(key):
            parts.append(_chunk(tag, struct.pack("<Q", 1) + mesh.maps[key].encode("utf-8")))
    parts.append(b"\0" * 16)  # end tag + padding
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(b"".join(parts))
    os.replace(tmp, path)
