<p align="center"><img src="docs/images/icon.png" width="96" alt="ShipMesh icon"></p>

# ShipMesh

**Check & export game assets from Blender to FBX.**

ShipMesh catches the problems that only show up after an asset leaves Blender: a UV checker material that lands in Substance Painter as an extra texture set, a `.001` name in Unreal, an empty material slot whose faces the FBX exporter silently gives to another material.

![ShipMesh](docs/images/featured.png)

## Features

**Materials**
- See every material that will end up in the FBX, then uncheck or remap it before export
- Material limit per FBX
- `.001` duplicates detected by content, not by name, and merged in one click
- Assign a material to objects or faces that have none
- UV checker materials (Zen UV, Mio3 UV, generic checker/grid textures) are detected and kept out of the export

**17 checks**
- **UV:** missing UV map, several UV maps, overlaps, zero-area UVs, flipped UVs, UVs outside 0-1
- **Mesh:** empty mesh, n-gons, degenerate faces, non-manifold edges, open edges, loose geometry, triangle budget
- **Object:** unapplied or negative transforms, default and `.001` names, faces without material, modifiers that will be applied

Click an issue to select the object, or the exact faces in Edit Mode.

**Export**
- One FBX for the whole set, or one FBX per object
- Triangulates a copy on export, so your scene stays untouched
- Scale / rotation baking, optional move to origin
- Unreal, Unity and generic presets
- Batch naming with an `SM_` prefix, mesh data renamed too; `UCX_` collision meshes are left alone
- Optional block on errors

## Install

Blender 4.2 or newer (tested on 4.2 LTS and 5.0).

1. Download `shipmesh-0.6.2.zip` from [Releases](https://github.com/MaciejStann/shipmesh/releases).
2. Drag the zip into Blender, or go to *Edit > Preferences > Get Extensions*, open the dropdown in the top right and choose *Install from Disk*.
3. In the 3D Viewport press **N** and open the **ShipMesh** tab.

## Usage

![Workflow](docs/images/workflow.png)

1. **Scan** - select the objects you want to export and press *Scan Selection*. With nothing selected, ShipMesh scans all visible meshes.
2. **Fix** - review materials and names, click any issue to jump to it.
3. **Export** - pick the target and folder, press *Export FBX*.

![ShipMesh in Blender](docs/images/screenshot.png)

## Tests

The tests run headless on the `bpy` module (Blender as a Python module) and cover materials, checker detection, naming, selection and export.

```
pip install bpy==5.0.1      # or bpy==4.2.0; both need Python 3.11
python tests/run_all.py
```

## License

[GPL-3.0-or-later](LICENSE)

Made by Maciej Stankiewicz - [ArtStation](https://www.artstation.com/maciejstan)
