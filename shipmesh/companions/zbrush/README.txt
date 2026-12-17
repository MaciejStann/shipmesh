ShipMesh_Import.txt is the source of ShipMesh's own ZBrush import script. ShipMesh starts ZBrush with it
(ZBrush.exe <script>): it imports the objects listed in GoZ_ObjectList.txt into the tool you
are in. A SubTool with the same name is replaced, a new name becomes a new SubTool, and the
active tool is never switched. It is based on GoB_Import.zsc (GPL v3).

GoB_Import.zsc / GoB_Import.txt (its source) and MyPluginData/ (ZFileUtils, used by that
script) come unchanged from GoB, the Blender <-> ZBrush bridge by Daniel Grauer and
contributors - https://github.com/JoseConseco/GoB - licensed under the GNU GPL v3, the same
licence as ShipMesh. They are kept as a fallback: Link > ZBrush > ZBrush import > GoB script.

ZBrush 2026.2 does not run a .txt ZScript it is started with, so ShipMesh hands ZBrush a
compiled script only: ShipMesh_Import.zsc when one sits in this folder, GoB_Import.zsc otherwise.
