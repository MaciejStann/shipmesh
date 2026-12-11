# Changelog

All notable changes to ShipMesh. Versions follow `MAJOR.MINOR.PATCH`; the download for each is on the [Releases](https://github.com/MaciejStann/shipmesh/releases) page.

## 0.16.0 - 2026-12-11

- **ZBrush: own import script.** Blender -> ZBrush now replaces the SubTool of the same name in the tool you are in, adds new names as new SubTools, and never switches tools. GoB's script could miss the name match on ZBrush 2026 and add *Name1* copies or a new tool instead. GoB's script stays as a fallback (*ZBrush import* option).
- Sending a mesh over 1 M vertices to ZBrush asks first: ZBrush takes long to load it, and pressing Esc there stops the import (then ZBrush's GoZ sends whatever tool was active).

## 0.15.1 - 2026-12-11

- Quick bar moved from the 3D Viewport header to Blender's top bar (right side, next to the scene), as in GoB, so it is there in every workspace and mode.

## 0.15.0 - 2026-12-11

- **Quick bar in Blender's top bar** (right side, next to the scene, where GoB has its buttons): send and receive buttons for Painter, ZBrush and Maya, as in GoB. Choose which apps show up under *Link* or in the add-on preferences (Painter and ZBrush on by default).
- The receive button shows how many sends are waiting and turns red, for when automatic receive is off or did not pick something up.
- *Receive* can take in what one app sent (Painter or Maya) without touching the other.

## 0.14.6 - 2026-12-08

- Substance Painter target and Link > Send to Painter no longer write tangents and binormals, as Blender's own FBX export. Painter computes its own, and stops warning about recomputed tangents.

## 0.14.5 - 2026-12-08

- **Fix: Export and Link > Send to Painter sent the objects of an older Scan, not the selection.** One small part went out under the whole asset's name, so Painter refused it ("units and/or scales do not match") or, without stroke preservation, swapped the whole model for that part. What is selected now is what goes out, as in File > Export > FBX; selections made by ShipMesh itself (select by material) keep the scanned set.
- Link > Send to Painter asks first when the asset name in Painter was made from other objects.

## 0.14.4 - 2026-12-08

- **Fix: Painter refused meshes from ShipMesh but took Blender's own FBX export** ("units and/or scales do not match"). ShipMesh baked object scale into the mesh; Blender keeps it on the object. The *Substance Painter* target and Link > Send to Painter now write the same transforms as Blender's File > Export > FBX.
- Link also sends a scale-baked copy, so projects made from older ShipMesh exports still keep strokes.
- *Bake* default is now *Nothing*; Unreal, Unity, Maya, Godot and Marmoset targets still bake scale.

## 0.14.3 - 2026-12-08

- **Substance Painter** is now the default export target (was Unreal).
- Link > Send to Painter: when the project was made from an FBX with other units, Painter now gets an Unreal-units and a Unity-units copy too and takes the one that matches, with strokes kept.
- If none matches, the mesh is **no longer swapped without stroke preservation on its own**: Painter asks first (default No). In 0.14.2 that silent retry could change the mesh size in the project.

## 0.14.2 - 2026-12-08
### Added
- Export targets **Substance Painter**, **Marmoset Toolbag**, **Maya** and **Godot** next to Unreal, Unity and Generic. *Substance Painter* writes the same FBX units as Link > Send to Painter, so a Painter project made one way swaps in a mesh exported the other way with strokes kept.
### Fixed
- Link > Send to Painter into a project made from an FBX with other units (e.g. an Unreal export): Painter refused the mesh; the plugin now retries once without stroke preservation and says so in its log.

## 0.14.1 - 2026-12-08
### Changed
- ZBrush polygroups become Blender **face sets** (Sculpt Mode) instead of one new material per polygroup. Materials follow polygroups only where they came from Blender materials; an object with one material sends its face sets back as polygroups.
### Fixed
- The `<object>_PG<n>` materials made by earlier versions are removed on the next receive.

## 0.14.0 - 2026-12-08
### Changed
- ZBrush: objects go into the tool you are in and **update SubTools of the same name** instead of adding copies. ShipMesh starts ZBrush with GoB's import ZScript (GPL v3, bundled unchanged, credited in `companions/zbrush/README.txt`); without ZBrush.exe it falls back to GoZ.
### Fixed
- Colours back from ZBrush go into the attribute the material's Color Attribute node reads (e.g. `Col`), also for objects an earlier version left with a `Polypaint` attribute; what goes to ZBrush is the colour the material shows.

## 0.13.4 - 2026-12-08
### Fixed
- ZBrush: meshes came back black - the colour returned as a new `Polypaint` attribute, so Color Attribute nodes looking for the old name (e.g. `Col`) found nothing. Colours now come back under the object's own attribute name, other colour attributes are kept where the vertex count still matches, and the UV map keeps its name.

## 0.13.3 - 2026-12-08
### Fixed
- ZBrush: several objects sent at once land as SubTools of the tool you are in. ShipMesh wrote a path into the `.ztn` files, which made ZBrush switch to another ZTool and search its SubTools without end.
- Maya starts with a clean environment (no Blender Python/Qt variables) and the log says when maya.exe quits at start.
### Added
- The Link log is also written to `%LOCALAPPDATA%/ShipMesh/Link/logs/blender.log`.

## 0.13.2 - 2026-12-06
### Fixed
- Link headers mean the same for every app: a tick when the app is open (ZBrush showed one whenever GoZ was installed). Headers refresh when an app opens or closes.

## 0.13.1 - 2026-12-06
### Fixed
- *Send to Maya* starts Maya the same way as Painter: a Maya that was just closed counts as closed, Maya starts detached from Blender, and when it cannot start, the report says why (no maya.exe, plugin missing, Maya running without the plugin).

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
