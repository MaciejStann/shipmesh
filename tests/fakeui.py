import bpy

ICONS = set(bpy.types.UILayout.bl_rna.functions["label"].parameters["icon"].enum_items.keys())
PROP_KW = set(bpy.types.UILayout.bl_rna.functions["prop"].parameters.keys())
OP_KW = set(bpy.types.UILayout.bl_rna.functions["operator"].parameters.keys())
ATTRS = {"alert", "active", "enabled", "scale_y", "scale_x", "use_property_split",
         "use_property_decorate"}


class FakeOp:
    def __init__(self, idname):
        mod, name = idname.split(".")
        object.__setattr__(self, "_props",
                           set(getattr(getattr(bpy.ops, mod), name).get_rna_type().properties.keys()))

    def __setattr__(self, k, v):
        if k not in self._props:
            raise AttributeError(f"operator has no prop {k}")
        object.__setattr__(self, k, v)


class FakeLayout:
    def __setattr__(self, k, v):
        if k not in ATTRS:
            raise AttributeError(k)

    def _child(self, *a, **k):
        return FakeLayout()

    row = column = box = split = _child

    def separator(self, **kw):
        assert "separator" in bpy.types.UILayout.bl_rna.functions

    def icon(self, data):
        return 0

    def label(self, text="", icon="NONE", **kw):
        assert icon in ICONS, f"bad icon {icon}"

    def prop(self, data, name, **kw):
        assert name in data.bl_rna.properties, f"no property {name}"
        for k in kw:
            assert k in PROP_KW, f"prop() has no kw '{k}'"
        if "icon" in kw:
            assert kw["icon"] in ICONS, kw["icon"]

    def operator(self, idname, **kw):
        mod, name = idname.split(".")
        assert hasattr(getattr(bpy.ops, mod), name), idname
        for k in kw:
            assert k in OP_KW, f"operator() has no kw '{k}'"
        if "icon" in kw:
            assert kw["icon"] in ICONS, kw["icon"]
        return FakeOp(idname)


class FakeSelf:
    def __init__(self):
        self.layout = FakeLayout()


def draw_all(classes, context, ok):
    for P in classes:
        for meth in ("draw_header", "draw_header_preset", "draw"):
            if hasattr(P, meth):
                try:
                    getattr(P, meth)(FakeSelf(), context)
                    ok(True, f"{P.__name__}.{meth}")
                except Exception as ex:  # noqa
                    ok(False, f"{P.__name__}.{meth}: {ex!r}")
