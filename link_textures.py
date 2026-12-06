"""Wire textures that came back from Painter into Blender materials.

Texture set name in Painter = material name in Blender (the FBX carried it there).
Maps are recognized by the end of the file name: Katana_Blade_BaseColor.png -> Base Color.
"""
import os
import re

import bpy

# (channel, file name endings) - checked in this order, longest first where they overlap
CHANNELS = (
    ("orm", ("occlusionroughnessmetallic", "orm")),
    ("base_color", ("basecolor", "albedo", "diffuse", "color")),
    ("roughness", ("roughness",)),
    ("metallic", ("metallic", "metalness")),
    ("normal", ("normalopengl", "normaldirectx", "normalgl", "normaldx", "normal")),
    ("emission", ("emissive", "emission")),
    ("opacity", ("opacity", "alpha")),
    ("height", ("height", "displacement")),
    ("ao", ("ambientocclusion", "mixedao", "ao", "occlusion")),
)
CONNECTED = ("base_color", "roughness", "metallic", "normal", "emission", "opacity", "orm")
COLOR_CHANNELS = ("base_color", "emission")
FRAME = "ShipMesh Painter"


# Painter 12 appends the colour space to file names: Katana_M_Katana_Roughness_Non-Color.png,
# ..._BaseColor_Linear Rec.709.png. Strip it before reading the channel ("Non-Color" ends in "color"!).
_CS_RE = re.compile(r"[_\- ]+(linear[ _]rec\.?\s?709|linear[ _]srgb|non[\-_ ]?color|srgb|acescg|raw|linear)$", re.I)
_CS_NAMES = {"noncolor": "Non-Color", "raw": "Non-Color", "srgb": "sRGB", "acescg": "ACEScg",
             "linearrec709": "Linear Rec.709", "linearsrgb": "Linear Rec.709", "linear": "Linear Rec.709"}


def split_colorspace(path):
    """'.../X_BaseColor_Linear Rec.709.png' -> ('X_BaseColor', 'Linear Rec.709'); no tag -> (stem, None)."""
    stem = os.path.splitext(os.path.basename(path))[0]
    m = _CS_RE.search(stem)
    if not m:
        return stem, None
    return stem[:m.start()], _CS_NAMES.get(re.sub(r"[^a-z0-9]", "", m.group(1).lower()))


def classify(path):
    """'.../Katana_Blade_BaseColor.png' -> 'base_color' (None if unknown)."""
    stem = re.sub(r"[^a-z0-9]", "", split_colorspace(path)[0].lower())
    for channel, endings in CHANNELS:
        if any(stem.endswith(e) for e in endings):
            return channel
    return None


def is_directx_normal(path):
    stem = re.sub(r"[^a-z0-9]", "", split_colorspace(path)[0].lower())
    return "directx" in stem or stem.endswith("normaldx")


def _principled(nt):
    out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None) \
        or next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out is None:
        out = nt.nodes.new("ShaderNodeOutputMaterial")
    link = next((lk for lk in out.inputs["Surface"].links), None)
    if link and link.from_node.type == "BSDF_PRINCIPLED":
        return link.from_node
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.location = (out.location.x - 300, out.location.y)
    if not out.inputs["Surface"].links:
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return bsdf


def _node(nt, name, bl_type, frame, location):
    node = nt.nodes.get(name)
    if node is None or node.bl_idname != bl_type:
        if node is not None:
            nt.nodes.remove(node)
        node = nt.nodes.new(bl_type)
        node.name = name
        node.label = name.replace("ShipMesh ", "")
        node.location = location
        node.parent = frame
    return node


def _load_image(path, colorspace):
    path = os.path.abspath(path)
    img = next((i for i in bpy.data.images if i.filepath and os.path.abspath(bpy.path.abspath(i.filepath)) == path),
               None)
    if img is None:
        img = bpy.data.images.load(path)
    else:
        img.reload()  # Painter overwrote the same file
    try:
        img.colorspace_settings.name = colorspace
    except TypeError:  # OCIO config without that name: fall back to the usual two
        img.colorspace_settings.name = "Non-Color" if colorspace in ("Non-Color", "Raw") else "sRGB"
    return img


def _set_input(nt, bsdf, names, socket_out):
    for n in names:
        if n in bsdf.inputs:
            for lk in list(bsdf.inputs[n].links):
                nt.links.remove(lk)
            nt.links.new(socket_out, bsdf.inputs[n])
            return True
    return False


def _norm(name):
    """'M_Katana.001 ' / 'm katana' -> 'mkatana': Painter and FBX may tweak spaces, case or .001."""
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\.\d{3}$", "", name.strip()).casefold())


def find_material(name, among=None):
    """Material for a Painter texture set. `among`: the asset's own materials, searched first."""
    if among:
        hit = [m for m in among if m.name == name] or [m for m in among if _norm(m.name) == _norm(name)]
        if hit:
            return hit[0]
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    key = _norm(name)
    found = [m for m in bpy.data.materials if _norm(m.name) == key]
    found.sort(key=lambda m: (m.users == 0, len(m.name)))  # prefer one in use, then the plain name
    return found[0] if found else None


def apply(material_name, paths):
    """Load the maps for one texture set and connect them. Returns (material, used, notes).
    No matching material -> nothing is created (an unassigned material only hides the problem)."""
    mat = find_material(material_name)
    notes = []
    if mat is None:
        names = ", ".join(m.name for m in bpy.data.materials if m.users) or "none"
        return None, [], [f"no material '{material_name}' in this file (materials: {names})"]
    if mat.name != material_name:
        notes.append(f"matched '{mat.name}'")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = _principled(nt)

    frame = nt.nodes.get(FRAME)
    if frame is None:
        frame = nt.nodes.new("NodeFrame")
        frame.name = frame.label = FRAME
    x0, y0 = bsdf.location.x - 700, bsdf.location.y

    found = {}
    for p in paths:
        ch = classify(p)
        if ch and ch not in found and os.path.isfile(p):
            found[ch] = p
    used = []
    for i, ch in enumerate(c for c in CONNECTED if c in found):
        path = found[ch]
        img_node = _node(nt, f"ShipMesh {ch}", "ShaderNodeTexImage", frame, (x0, y0 - i * 290))
        default = "sRGB" if ch in COLOR_CHANNELS else "Non-Color"
        # Painter 12 names files after its working space ("Linear Rec.709"), but 8-bit files
        # (PNG/TGA/JPG) still hold sRGB-encoded colour. Trust the tag only for float formats.
        tagged = split_colorspace(path)[1]
        is_float = os.path.splitext(path)[1].lower() in (".exr", ".hdr")
        use_tag = tagged and is_float and ch in COLOR_CHANNELS
        img_node.image = _load_image(path, tagged if use_tag else default)
        color = img_node.outputs["Color"]
        if ch == "base_color":
            _set_input(nt, bsdf, ("Base Color",), color)
        elif ch == "roughness":
            _set_input(nt, bsdf, ("Roughness",), color)
        elif ch == "metallic":
            _set_input(nt, bsdf, ("Metallic",), color)
        elif ch == "emission":
            if _set_input(nt, bsdf, ("Emission Color", "Emission"), color) and "Emission Strength" in bsdf.inputs:
                if bsdf.inputs["Emission Strength"].default_value == 0.0:
                    bsdf.inputs["Emission Strength"].default_value = 1.0
        elif ch == "opacity":
            _set_input(nt, bsdf, ("Alpha",), color)
        elif ch == "normal":
            nmap = _node(nt, "ShipMesh Normal Map", "ShaderNodeNormalMap", frame, (x0 + 320, y0 - i * 290))
            nt.links.new(color, nmap.inputs["Color"])
            _set_input(nt, bsdf, ("Normal",), nmap.outputs["Normal"])
            if is_directx_normal(path):
                notes.append("DirectX normal map - export with an OpenGL preset for Blender")
        elif ch == "orm":  # Unreal packing: R = occlusion, G = roughness, B = metallic
            sep = _node(nt, "ShipMesh ORM Split", "ShaderNodeSeparateColor", frame, (x0 + 320, y0 - i * 290))
            nt.links.new(color, sep.inputs["Color"])
            if "roughness" not in found:
                _set_input(nt, bsdf, ("Roughness",), sep.outputs["Green"])
            if "metallic" not in found:
                _set_input(nt, bsdf, ("Metallic",), sep.outputs["Blue"])
        used.append(ch)
    skipped = sorted(set(found) - set(used))
    if skipped:
        notes.append("not connected: " + ", ".join(skipped))
    return mat, used, notes
