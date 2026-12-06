"""Bring an FBX back over the objects it was made from (Maya and other DCC round trips).

Every incoming object is matched to an existing one by name (`names` maps the names the
other app used back to Blender names). What is taken is up to the caller:

    mesh        geometry + UVs (the existing object keeps its modifiers and collections)
    materials   the incoming materials replace the same-named ones; otherwise the
                existing materials stay and the incoming ones are dropped
    rig         armatures, vertex groups, armature modifier and parent
    anim        actions on objects and armatures

Objects with no match are added to `collection`.
"""
import os
import re

import bpy

_DUP = re.compile(r"\.\d{3}$")


def _base(name):
    return _DUP.sub("", name)


def _material_target(mat, existing):
    """Existing material an incoming one stands for (Blender appended .001 on import)."""
    return existing.get(mat.name) or existing.get(_base(mat.name))


def _give_action(dst, src_ad):
    """Move an action to another object; Blender 4.4+ also needs the slot picked."""
    ad = dst.animation_data_create()
    act = src_ad.action
    slot = getattr(src_ad, "action_slot", None)
    ad.action = act
    if hasattr(ad, "action_slot") and ad.action_slot is None and act.slots:
        ad.action_slot = slot if slot is not None else act.slots[0]


def merge(path, take, names=None, collection="ShipMesh Link", tag=None, global_scale=1.0, bake=True):
    """Import `path` and merge it. take: set of "mesh", "materials", "rig", "anim".
    Returns a short summary."""
    names = dict(names or {})
    vl = bpy.context.view_layer
    sel_names = [o.name for o in vl.objects if o.select_get()]
    active_name = vl.objects.active.name if vl.objects.active else None
    before_obj = set(bpy.data.objects)
    before_mat = {m.name: m for m in bpy.data.materials}
    before_act = set(bpy.data.actions)
    # bake: axis and unit conversion go into the data, so objects keep scale 1 and no extra
    # rotation (not for rigs: baking that into bones is unreliable)
    bpy.ops.import_scene.fbx(filepath=path, use_anim="anim" in take, ignore_leaf_bones=True,
                             automatic_bone_orientation=False, global_scale=global_scale,
                             bake_space_transform=bake)
    new = [o for o in bpy.data.objects if o not in before_obj]
    by_old = {}
    for o in new:
        wanted = names.get(o.name) or names.get(_base(o.name)) or _base(o.name)
        old = bpy.data.objects.get(wanted)
        if old is not None and old not in new and old.type == o.type:
            by_old[o] = old

    # Materials: replace same-named ones, or keep ours and drop theirs.
    new_mats = {m for m in bpy.data.materials if m.name not in before_mat}
    for m in new_mats:
        target = _material_target(m, before_mat)
        if target is None:
            continue
        if "materials" in take:
            target.user_remap(m)                 # everything now uses the incoming one...
            name = target.name
            bpy.data.materials.remove(target)
            m.name = name                        # ...under the old name
        else:
            m.user_remap(target)
            bpy.data.materials.remove(m)

    replaced, added, notes = [], [], []
    # Armatures first, so meshes can point at the new ones.
    arm_map = {}
    for o in [o for o in new if o.type == "ARMATURE"]:
        old = by_old.get(o)
        if "rig" not in take:
            continue
        if old is not None:
            name = old.name
            old.user_remap(o)
            bpy.data.objects.remove(old)
            o.name = name
            arm_map[name] = o
            replaced.append(name)
        else:
            added.append(o)

    for o in [o for o in new if o.type == "MESH"]:
        old = by_old.get(o)
        if old is None:
            if "mesh" in take:
                added.append(o)
            continue
        if "mesh" in take:
            old_data = old.data
            old.data = o.data
            if old_data.users == 0:
                bpy.data.meshes.remove(old_data)
            old.matrix_world = o.matrix_world.copy()  # vertex group names travel with the mesh data
        if "rig" in take:
            src = next((m for m in o.modifiers if m.type == "ARMATURE"), None)
            if src is not None:
                dst = next((m for m in old.modifiers if m.type == "ARMATURE"), None) or \
                    old.modifiers.new("Armature", "ARMATURE")
                dst.object = src.object
            if o.parent is not None:
                mw = old.matrix_world.copy()
                old.parent = o.parent
                old.matrix_world = mw
        if "anim" in take and o.animation_data and o.animation_data.action:
            _give_action(old, o.animation_data)
        replaced.append(old.name)

    # Drop what was not taken, and the stand-ins of replaced objects.
    keep = set(added)
    for o in new:
        if o in keep or (o.type == "ARMATURE" and "rig" in take and o.name in arm_map):
            continue
        data = o.data
        bpy.data.objects.remove(o)
        if data is not None and getattr(data, "users", 1) == 0:
            if isinstance(data, bpy.types.Mesh):
                bpy.data.meshes.remove(data)
            elif isinstance(data, bpy.types.Armature):
                bpy.data.armatures.remove(data)
    if "anim" not in take:
        for a in set(bpy.data.actions) - before_act:
            if a.users == 0:
                bpy.data.actions.remove(a)

    if added:
        coll = bpy.data.collections.get(collection) or bpy.data.collections.new(collection)
        if coll.name not in bpy.context.scene.collection.children:
            bpy.context.scene.collection.children.link(coll)
        for o in added:
            for c in list(o.users_collection):
                c.objects.unlink(o)
            coll.objects.link(o)
            if tag:
                o[tag[0]] = tag[1]
    for o in vl.objects:  # the user's selection, not the import's
        o.select_set(o.name in sel_names)
    vl.objects.active = vl.objects.get(active_name) if active_name else None
    text = f"{len(replaced)} updated, {len(added)} new from {os.path.basename(path)}"
    if notes:
        text += " (" + "; ".join(notes) + ")"
    return text
