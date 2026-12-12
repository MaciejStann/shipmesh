<p align="center"><img src="docs/images/icon.png" width="96" alt="ShipMesh icon"></p>

# ShipMesh

**Check, export & link game assets from Blender.**

ShipMesh catches the problems that only show up after an asset leaves Blender - a UV checker material that turns into an extra texture set in Substance Painter, a `.001` name in Unreal, an empty material slot whose faces the FBX exporter quietly hands to another material - and then gets the asset where it needs to go: an FBX for the engine, or a round trip through Substance Painter, Maya or ZBrush.

![ShipMesh](docs/images/featured.png)

## The panel

*3D Viewport > N > ShipMesh.* A status box stays on top - scan button, objects, triangles, errors and warnings - and three tabs below it show one part at a time.

![Panel layout](docs/images/panel.png)

## Features

### Check & fix
- **17 checks**: UVs (missing, several maps, overlaps, zero-area, flipped, outside 0-1), mesh (empty, n-gons, degenerate faces, non-manifold and open edges, loose geometry, triangle budget), object (unapplied or negative transforms, default and `.001` names, faces without material, modifiers that will be applied)
- Click an issue to select the object, or the exact faces in Edit Mode
- Choose which checks run and set the limits in one popover (gear in the *Issues* header), grouped into UV / Mesh / Object
- **Materials**: see every material that ends up in the FBX, uncheck or remap it, set a limit per FBX, merge `.001` copies (found by content, not by name), assign a material to faces that have none
- UV checker materials (Zen UV, Mio3 UV, generic checker/grid textures) are recognised and kept out of the export
- Batch naming with an `SM_` prefix, mesh data renamed too; `UCX_` collision meshes are left alone

### Export
- One FBX for the set, one FBX per object (each with its own file name), or **Low/High** for baking: `*_low` parts to `<name>_low.fbx`, `*_high` parts to `<name>_high.fbx` (not triangulated), paired by name, missing halves reported
- *Export FBX* opens a save dialog with your file name already filled in
- Presets for Unreal, Unity, Godot, Maya, Substance Painter, Marmoset Toolbag and generic, export scale (e.g. 100 or 0.01), scale and rotation baking, optional move to origin
- Triangulates a copy, so your scene stays as it is
- Warns when two objects would write the same file (case-insensitive, safe on Windows); optional block on errors

### Link
Bridges to seven apps, in the spirit of GoB: no commands to type, nothing to click on the receiving side. The **Link** tab has one row per installed app (status, Send, Receive) and a collapsible settings panel for each. Blender is the hub: a rigged character goes everywhere under one name, as one model.

![ShipMesh Link](docs/images/link.png)

| | Blender sends | Blender takes back |
|---|---|---|
| **Substance Painter** | low poly (triangulated if you like) - new project, or the mesh replaced with strokes kept | textures wired into your materials, optionally the low poly too |
| **Maya 2025+** | FBX in true size or 1:1, clean transforms: mesh + UVs, materials, rig, animation | the same objects updated (modifiers kept): mesh, materials, rig, animation |
| **ZBrush** (GoZ) | SubTools: UVs, materials or face sets as polygroups, colour as polypaint | the sculpt, polygroups as face sets (and back onto the materials they came from), polypaint, texture / normal / displacement maps |
| **Marmoset Toolbag 5** | *Render*: mesh + textures into the scene, swapped in place next time. *Bake*: `*_low` / `*_high` into a Baker (low to low when there is no high) | - |
| **Cinema 4D 2024+** | mesh + textures under a null, swapped in place; your material edits stay | - |
| **Unreal Engine 5** | static mesh in `/Game/ShipMesh/<name>`, material instances of `M_ShipMesh` with the textures, an actor in the level the first time; reimported next time | the selected static mesh (*ShipMesh > Send selected to Blender*) |
| **Unity 2021.3+** | model + textures in `Assets/ShipMesh/<name>`, real Built-in / URP materials (metallic + smoothness made from roughness), placed in the scene the first time | the selection (*ShipMesh > Send selection to Blender*, adds the FBX Exporter package the first time) |

Painter also sends straight to **Unreal** or **Unity** (*Engine* menu in its ShipMesh panel): textures exported now, with the mesh Blender made for that engine.

Apps started from Blender get a clean environment (no Blender OCIO or Python variables). Unreal and Unity open ShipMesh's own empty project (`ShipMesh_Link`) unless you pick one.

Every receive is one undo step, and every side has a *Copy log* button for bug reports.

**Quick bar:** small send / receive buttons in Blender's top bar (right side, next to the scene), one pair per app, as in GoB. The receive button shows how many sends wait and lights up, so you can take them in by hand when automatic receive is off or missed one. Pick the apps under *Link* or in the add-on preferences.

## Install

Blender 4.2 or newer (tested on 4.2 LTS and 5.0).

1. Download `shipmesh-0.23.0.zip` from [Releases](https://github.com/MaciejStann/shipmesh/releases).
2. Drag the zip into Blender, or *Edit > Preferences > Get Extensions* > dropdown in the top right > *Install from Disk*.
3. In the 3D Viewport press **N** and open the **ShipMesh** tab.

## Usage

![Workflow](docs/images/workflow.png)

1. **Scan** - select what you want to export and press *Scan Selection* (nothing selected = all visible meshes).
2. **Check** tab - review materials and names, click an issue to jump to it.
3. **Export** tab - pick the mode, target and scale, press *Export FBX*.
4. **Link** tab - or send the asset to Painter, ZBrush, Maya, Marmoset, Cinema 4D, Unreal or Unity.

## Link setup

### Substance Painter (12.x)
*Link > Substance Painter > Install Painter Plugin*, then restart Painter once. The plugin lives in Painter's `python/startup` folder and reloads itself whenever Blender updates it.

- **Send to Painter**: the export set is checked and sent as one mesh, always with Blender's default FBX units, so "preserve strokes" never fails on a unit mismatch. A different asset closes a saved project by itself and asks only when there are unsaved changes.
- **Back**: every texture export in Painter goes to Blender. *Send textures to Blender* exports with the PBR Metallic Roughness preset in one click; *Send low poly + textures* brings the mesh along. Base Color, Roughness, Metallic, Normal, Emission, Opacity and packed ORM are wired up; 8-bit colour maps are read as sRGB.

### Maya (2025+)
*Link > Maya > Install Maya Plugin* (copies `shipmesh_maya.py` into `maya/scripts` and starts it from `userSetup.py`, for every Maya version), then restart Maya once. Later updates load by themselves.

- **Send to Maya**: Maya merges the FBX - objects it got before are updated, new ones added - and starts by itself if it is closed. *Size in Maya*: real size (1 m = 100 cm, what engines expect) or 1 unit = 1 unit.
- **Back**: in Maya, *ShipMesh* menu > *Send selection to Blender* (the Link window has ticks for materials, rig + skin, animation). Maya turns `.` into `_` in names; ShipMesh maps them back.

### ZBrush
Nothing to install in ZBrush - ShipMesh speaks ZBrush's own GoZ protocol and registers Blender as a GoZ target itself (GoB is not needed). Sending starts ZBrush with GoB's import ZScript (GPL v3, bundled, credit in `shipmesh/companions/zbrush/README.txt`), so objects land in the tool you are in and update SubTools of the same name.

- **Send to ZBrush**: selected meshes become SubTools. Modifiers stay in Blender; n-gons are split.
- **Back**: *GoZ* (active SubTool), *All* or *Visible* in ZBrush's Tool palette. Unknown SubTools land in *ShipMesh from ZBrush*. Keep SubTool names unique.
- If GoB is on too, objects arrive twice - ShipMesh warns about it.

### Marmoset Toolbag 5
*Link > Marmoset Toolbag > Install Marmoset Plugin* (Toolbag's user plugin folder, no admin rights). In Toolbag run *Plugins > ShipMesh Link* once per session; when Toolbag is closed, Blender starts it with the plugin running.

### Cinema 4D
*Link > Cinema 4D > Install C4D Plugin* (every C4D version found), restart C4D once. It loads by itself from then on.

### Unreal Engine 5
*Link > Unreal Engine > Install Unreal Script* (`Documents/UnrealEngine/Python`, used by every project; your own `init_unreal.py` lines are kept). Send opens `ShipMesh_Link`, an empty project with Python on, unless you pick a project; *Enable Python in Project* switches the needed plugins on in a picked `.uproject`.

### Unity
Nothing to install: Send puts `ShipMeshLink.cs` into the project's `Assets/Editor` and opens the project (default: an empty `ShipMesh_Link`) with the matching Unity from Unity Hub.

Exchange folder for every Link: `%LOCALAPPDATA%/ShipMesh/Link` on Windows (override with `SHIPMESH_LINK_DIR`). Messages are small JSON files written atomically and wait while the other app is closed. Nothing listens on the network.

## Tests

Headless on the `bpy` module (Blender as a Python module). The Painter and Maya plugins run their real logic on stand-ins for the Painter API and `maya.cmds`; GoZ files are checked against files written by ZBrush 2026.

```
pip install bpy==5.0.1      # or bpy==4.2.0; both need Python 3.11
python tests/run_all.py

# Painter plugin UI (needs PySide6):
QT_QPA_PLATFORM=offscreen python tests/painter_ui_check.py
```

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## License

[GPL-3.0-or-later](LICENSE)

Made by Maciej Stankiewicz - [ArtStation](https://www.artstation.com/maciejstan)
