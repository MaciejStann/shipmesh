# Changelog

All notable changes to ShipMesh. Versions follow `MAJOR.MINOR.PATCH`; the download for each is on the [Releases](https://github.com/MaciejStann/shipmesh/releases) page.

## 0.13.0 - 2026-12-06
### Changed
- New panel layout: a status box on top (scan, objects, tris, errors, warnings) and three tabs - **Check**, **Export**, **Link** - so only one part shows at a time.
- Materials, Issues and Names appear after a scan instead of three "scan first" placeholders.
- The 17 check switches moved into a popover (gear in the *Issues* header), grouped into UV / Mesh / Object.
- An unsaved file no longer shows a red `//` folder: "Folder: chosen when you export".
- Link apps share one layout: big send button, *Send* and *Take back* choices, auto-receive, last message, plugin setup at the bottom.
- *FBX Options* renamed *Advanced FBX*.
### Docs
- New README, panel / Link / workflow images and a GitHub social preview (`docs/images/preview.png`).

## 0.12.2 - 2026-12-06
### Changed
- Maya gets clean transforms: scale 1 and no extra -90° rotation; unit and axis conversion go into the vertices.
- New **Size in Maya** option: real size (1 m = 100 cm) or 1 unit = 1 unit. Objects come back at the same size.
- Your selection in Blender stays as it was after something arrives from Maya.

## 0.12.1 - 2026-12-06
### Fixed
- Maya: objects sent for the first time never appeared (the import only updated existing nodes).

## 0.12.0 - 2026-12-06
### Added
- **ShipMesh Link for Maya 2025+**: FBX both ways. Maya merges what Blender sends; Blender updates the same objects it sent, keeping their modifiers. Plugin installed from Blender, started from `userSetup.py`, updates itself. Maya starts by itself if it is closed.
- Pick what is sent and what is taken back - Maya: materials, rig, animation; ZBrush: UVs, polygroups, polypaint, maps.

## 0.11.2 - 2026-12-06
### Changed
- Link split into collapsible panels per app, with a connection icon in each header.

## 0.11.1 - 2026-12-06
### Changed
- ZBrush Link works without GoB: ShipMesh registers Blender as a GoZ target itself.

## 0.11.0 - 2026-12-06
### Added
- **ShipMesh Link for ZBrush** over GoZ, nothing to install in ZBrush: mesh, UVs, materials ↔ polygroups, colour ↔ polypaint, texture / normal / displacement maps. Sent objects are replaced in place; new SubTools go to their own collection. Fast import of large sculpts.

## 0.10.20 - 2026-12-06
### Added
- *Triangulate for Painter* (on by default) - only the copy sent to Painter is triangulated.

## 0.10.13 - 0.10.19 - 2026-12-06
### Added
- Painter: *Send low poly + textures to Blender*.
- The Painter plugin reloads itself when Blender updates it - no Painter restart.
- A different asset in Painter opens on its own when nothing is unsaved; otherwise a popup asks.
### Fixed
- Textures land on the objects that were sent, not on a same-named material elsewhere.
- *Send to Painter* starts Painter on the first click, also right after Painter was closed.
- Ctrl+Z after receiving textures could crash Blender - every receive is now one undo step.
- Crash on *Send to Painter* when the Windows task list could not be read.
- A failed mesh reload in Painter no longer blocks the Link.

## 0.10.9 - 0.10.12 - 2026-12-06
### Added
- Copyable logs in Blender and Painter.
### Fixed
- Painter 12 texture names with a colour-space suffix (`_Linear Rec.709`, `_Non-Color`) are recognised; base colour no longer black-and-white or washed out.
- The mesh is replaced instead of copied when it comes back from Painter.
- Textures sent while Blender restarted are no longer lost.

## 0.10.0 - 0.10.8 - 2026-12-05 / 06
### Added
- **Low/High** export mode for baking.
- Painter Link plugin updates itself.
### Changed
- Cleaner panel.
### Fixed
- Scan with nothing selected takes all visible meshes; `*_high` is left out outside Low/High mode.
- Fast scan with high-poly meshes in the scene (no Edit Mode sync for `*_high`).
- Painter: dock visible, textures go back to the Blender that sent the mesh, materials matched by normalised name.

## 0.9.0 - 2026-12-05
### Added
- **ShipMesh Link for Substance 3D Painter**: send to Painter, textures back into the materials.

## 0.8.0 - 2026-12-04
### Added
- Export dialog with the file name filled in; export scale.

## 0.7.0 - 2026-12-04
### Added
- File names for *FBX per object*.

## 0.6.2 and earlier
- First releases: material review and remap, 17 checks, UV checker detection (Zen UV, Mio3 UV), batch naming, one FBX or one per object, Unreal / Unity presets.
