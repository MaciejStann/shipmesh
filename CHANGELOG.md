# Changelog

All notable changes to ShipMesh. Versions follow `MAJOR.MINOR.PATCH`; the download for each is on the [Releases](https://github.com/MaciejStann/shipmesh/releases) page.

## 0.23.1 - 2026-12-17

- ZBrush: painted objects no longer arrive white. Polypaint came in as a colour attribute, but the new material did not read it; the import now puts a Color Attribute node into Base Color. Only on untouched materials: a texture or a base colour you picked stays. Objects an older version imported white are repaired when ZBrush sends them again.
- ZBrush: Send to ZBrush works again in ZBrush 2026.2. That version does not run a `.txt` ZScript it is started with, so ShipMesh's own import script did nothing. ZBrush now only gets a compiled script: GoB's `GoB_Import.zsc`, until ShipMesh's own is compiled. The "ShipMesh" import mode (never switches tools) is back when a `ShipMesh_Import.zsc` sits next to the `.txt`.

## 0.23.0 - 2026-12-12

- Unity: real materials. ShipMesh makes one material per Blender / Painter material in Assets/ShipMesh/<name>/Materials (Built-in Standard or URP Lit, picked from the project), with base colour, normal map and a metallic-smoothness map built from metallic + roughness (Unity has no roughness). Made once, so your edits stay; the textures are set again on every send.
- Unreal: material instances of a ShipMesh master material (M_ShipMesh: BaseColor, Normal, Roughness, Metallic) with the textures, on the mesh slots of the same name. Normal maps are flagged OpenGL (green flipped).
- Back to Blender from Unreal (*ShipMesh > Send selected to Blender*: selected static mesh or actor) and from Unity (*ShipMesh > Send selection to Blender*, adds the FBX Exporter package on first use). Lands in "ShipMesh from Unreal / Unity", replaced on the next send; the Link rows get a Receive button with the waiting count.
- Painter sends straight to Unreal or Unity: *Engine* menu in its panel exports the textures (PBR Metallic Roughness) and sends them with the mesh Blender made for that engine.
- README covers all seven Links.

## 0.22.2 - 2026-12-12

- Names with Polish (and other accented) letters keep them as plain letters in the Link: 'Pianka Żółta' -> 'Pianka_Zolta' (was 'Pianka_ta').
- Reloading the add-on without a restart (Reload Scripts, update) now reloads the Marmoset, C4D, Unreal and Unity Links too; before it kept their old code until Blender restarted.
- New test: one rigged character sent to every Link (same name everywhere, no leftovers, selection and modifiers restored).

## 0.22.1 - 2026-12-12

- Unity: sends queued while Unity was starting are imported once, the newest per model (it imported Marshmallow four times in a row). "ready" no longer fills the Link log after every script reload.

## 0.22.0 - 2026-12-12

- New: **Unity Link** (Link > Unity). The export set goes over as FBX in Unity's axes and scale, with the textures from its materials. The editor script copies them into Assets/ShipMesh/<name> (normal maps set as Normal Map, data maps without sRGB), imports, and the first time places the model in the open scene. Sending again updates it in place.
- No install step: the script is put into the project's Assets/Editor when you send (and updated with the add-on). Default project: ShipMesh's own empty one (Documents/Unity Projects/ShipMesh_Link), opened with the newest Unity from Unity Hub; a picked project opens with its own Unity version.

## 0.21.2 - 2026-12-12

- Unreal no longer opens one of your projects by default: Send opens ShipMesh's own empty project (Documents/Unreal Projects/ShipMesh_Link, made on first use with Python already on). Pick a project in Link > Unreal Engine to use that one instead.

## 0.21.1 - 2026-12-12

- Unreal starts by itself: Send opens the project you opened last in Unreal (or the one picked in Link > Unreal Engine > Project) with the engine it belongs to. If Unreal is already open but the Link does not answer, the message says why.
- Projects without Python: the panel says so and *Enable Python in Project* switches on Python Editor Script Plugin and Editor Scripting Utilities in the .uproject (backup saved next to it; close Unreal first).

## 0.21.0 - 2026-12-12

- New: **Unreal Engine 5 Link** (Link > Unreal Engine). The export set goes over as FBX with full texture paths; the open editor imports it into /Game/ShipMesh/<name> as one static mesh with its materials and textures, shows it in the Content Browser and, the first time, puts an actor at the origin of the level. Sending again reimports over the same assets.
- The editor script installs into Documents/UnrealEngine/Python (every project's editor runs it; your own init_unreal.py lines are kept). The project needs the Python Editor Script Plugin. Updates come with the add-on (restart the editor to load them).

## 0.20.4 - 2026-12-12

- Hover over the error or warning count to see what they are (object and message), no click needed. Clicking still opens the list with select buttons.

## 0.20.3 - 2026-12-12

- The error and warning counts under Scan are buttons: click one for a list of what it is (object and message); click a line to select its object, or the arrow to select the problem elements.

## 0.20.2 - 2026-12-12

- Link tab: the app rows line up (Receive / Bake / empty slot have the same width on every row).

## 0.20.1 - 2026-12-12

- Marmoset Bake: low to low, like Painter without a high poly. Parts with no *_high (or no suffix at all) go out as <part>_low and <part>_high of the same mesh, so Toolbag bakes them onto themselves (AO, curvature, thickness; the normal map stays flat). Picking one part of a rig sends the whole character, named after it.

## 0.20.0 - 2026-12-12

- Link tab tidied up: one compact row per app (status, Send, Receive with the waiting count; Marmoset also Bake), one status line for all. Apps not installed on this machine are hidden, with their settings.
- The per-app sections now hold settings only (no second Send button, no own status line). Top bar toggles live in the add-on preferences.

## 0.19.2 - 2026-12-12

- Apps started from Blender (Painter, Maya, Cinema 4D, Toolbag, ZBrush) no longer inherit Blender's OCIO config and Python/Qt variables. Cinema 4D started by the Link picked up Blender's config.ocio, Redshift warned about it and the viewport could stay empty.

## 0.19.1 - 2026-12-12

- Maya and Cinema 4D started by Blender: the mesh landed in the start-up scene, then the Home / Start screen (New scene, a template, a recent file) put an empty one in front. For three minutes after start, a scene or document swapped in like that gets the last import again (once).
- The Maya plugin writes its log to the Link folder too (logs/maya.log).

## 0.19.0 - 2026-12-12

- New: **Cinema 4D Link** (Link > Cinema 4D, and *C4D* in the top bar when Cinema 4D is installed). The export set goes over as FBX with full texture paths and is merged into the open document under a null "ShipMesh <name>". Sending again swaps it in place (where you moved the null); materials you already had keep your edits and the new copies are dropped.
- The C4D plugin installs into the plugins folder of every Cinema 4D version found and loads with C4D, nothing to click. It updates itself with the add-on (restart C4D to load an update).

## 0.18.0 - 2026-12-12

- New: **Marmoset Toolbag 5 Link** (Link > Marmoset Toolbag, and *MT* in the top bar when Toolbag is installed).
  - *Render*: the export set goes into the Toolbag scene; the textures wired into its Principled BSDF (base color, roughness, metallic, normal, alpha) are set on the materials of the same name. Sending again swaps the mesh in place; materials and their edits stay, the view is not reset.
  - *Bake*: *_low and *_high go into a Baker object through Toolbag's quick loader (paired by name). Picking only the low (or the high) brings its pair. Bake output goes to the asset's Link folder.
  - The Toolbag plugin installs into Toolbag's user plugin folder (no admin rights). Run it once per Toolbag session from Plugins > ShipMesh Link; when Toolbag is closed, Blender starts it with the plugin already running.

## 0.17.0 - 2026-12-12

- Painter panel status: green/grey dot for Blender, the open ShipMesh project's name and the time of the last send to Blender.
- New Painter buttons: *Get mesh* (Blender sends this model again, painting kept), *Show in Blender* (selects and frames its objects) and *Textures* (opens the folder with the textures sent to Blender). Blender answers these requests right away, whatever Auto-receive is set to.

## 0.16.7 - 2026-12-12

- Painter: new projects from the Link start from the *PBR - Metallic Roughness* template (Painter's starter templates or your own shelf templates), like File > New. Without a template the first layer came out broken. The log names the template used, or says none was found.

## 0.16.6 - 2026-12-12

- Painter: a different model arriving while a project is open always asks (Update mesh / New project / Later). Before, a saved project was closed on its own and a new one opened, which looked like the layers were deleted.
- Painter panel shrinks back when the log is folded.
- Rigged characters: a mesh parented to a rigged mesh (eyes on the body) counts as part of the rig; unrigged objects picked together with a rig part go along with the whole character.
- The Blender log lists the parts sent to Painter.

## 0.16.5 - 2026-12-12

- Painter panel goes to the right column: tabbed with *Substance 3D Assets* when that panel is on the right, else docked below the right column's panels. 0.16.3 could tab it with an Assets panel on the left. Placed once more after this update; after that Painter keeps wherever you move it.

## 0.16.4 - 2026-12-12

- Send to Painter: selecting any part of a rigged character (deformed by or parented to one armature) sends all its visible parts as one mesh, under one stable name: the rig's name, else its collection's, else the .blend file's (Blender's default names such as 'Armature' or 'Collection' are skipped). Painter keeps one project per character instead of a new one per part. A typed File name still wins.

## 0.16.3 - 2026-12-12

- Painter panel is compact: the two send buttons share one row, the log is folded behind a *Log* toggle.
- On first run the panel is tabbed with Painter's *Substance 3D Assets* panel (right column) instead of taking room of its own. After that Painter keeps wherever you move it. It still comes to the front when a mesh from Blender needs a choice.

## 0.16.2 - 2026-12-12

- Painter: a project remembers which copy of the mesh fitted it (Blender, Unreal or Unity units). Next updates send that one first, so Painter no longer logs "Cannot replace mesh with strokes preservation" for every copy that does not fit.
- Painter: *Replace* into a project made from another model (another FBX, or one part of it) warns first, default No, instead of failing with Painter's units error.
- New Painter projects from the Link compute tangent space per fragment (as Unity and Unreal read normal maps).

## 0.16.1 - 2026-12-12

- Rigged meshes (Armature modifier) no longer block Export and Link: they go out in their rest pose as a static mesh, with a warning. Texturing a rigged character in Painter works again.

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
