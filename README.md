# TM2 Level Editor for Blender 5.2

Edit a Twisted Metal 2 arena in Blender, press **F8**, and play it on your PC through OpenTM2, with the game's own physics, weapons and opponents. **You need the PlayStation (PS1) disc. The 1997 PC version alone won't work.**

You need Windows, Blender 5.2, a disc image of your own **PlayStation** Twisted Metal 2 (USA) as `.cue` and `.bin` files, and [OpenTM2](https://github.com/Tokatta007/OpenTM2) with its first-run setup finished. No game files are included.

![A graffiti wall, a ramp and a Twisted Metal sign added to Los Angeles in Blender](docs/images/editor-build.jpg)

Press **F8** and the same build is in a real match:

![The same barriers and ramp seen from the car in OpenTM2](docs/images/in-game.jpg)

All eight arenas open from your disc. This is Paris:

![The Paris arena open in the level editor](docs/images/editor-paris.jpg)

## Set up OpenTM2

You do this once.

1. Download the Windows `.zip` from [OpenTM2's releases page](https://github.com/Tokatta007/OpenTM2/releases).
2. Unzip it so that the program is at `C:\Games\OpenTM2\OpenTM2.exe`, where the editor looks for it.
3. Start `OpenTM2.exe`. When it asks for the PlayStation disc, choose your USA copy's `.cue` file, with its `.bin` files in the same folder.
4. Once the game starts, close it. You can now press **F8** in the editor.

If OpenTM2 is somewhere else, set its location in the **Game** field in the Drive sidebar.

## Choose a level

The button at the top of the Drive sidebar has two lists.

- **Originals:** all eight arenas on your disc: Los Angeles, Moscow, Paris, Amazonia, New York, Antarctica, Holland and Hong Kong. Picking one always opens it clean. The disc is only read, never written, so there is nothing to restore.
- **My levels:** your edited ones. The first time you change an original it becomes a new level, such as **My Paris 1**. **Name** renames it.

Edits save when you switch level, press F8 or close Blender, and about once a minute in between. **Save level** saves right away. Each level is a file in **Documents/TM2 Level Editor Levels**. The save before it is kept next to it, ending in .blend1. To go back to that one, close Blender and rename it to end in .blend. To delete a level, close Blender and delete its file.

Amazonia and Holland have thousands of pieces and take longer to open. Test matches leave out each level's scripted events, such as falling landmarks, moving trains and earthquakes. Only Paris and Holland keep their warps. The other levels' warp pads do nothing in a test match. Lightning strikes work in Los Angeles and Hong Kong only.

## Paint textures

The **Textures** panel sits under TM2 Level Editor in the sidebar. It works on any level from your disc.

1. Click **Eyedropper**, then click any surface in the level to pick up its texture.
2. Click faces to paint them. **Shift** paints the whole object, **Ctrl** puts the old look back, **Alt** picks up another texture, **Esc** ends.

Or click **Show this level's textures** and choose from the grid. Categories are **Ground**, **Walls**, **Slopes and roofs** and **Small details**, sorted by where the level uses each texture. Star your favorites, or file them under your own names with **Category**. **Turn**, **Mirror** and **Tile size** change how the next paint lies. **Paint selected** paints whole objects, or selected faces in Edit Mode.

Barriers and ramps repeat the texture as you resize them. Their size and turn are at the top of the panel while one is selected.

**Your own pictures:** choose a texture, then **Replace with a picture**. Your picture takes its place everywhere the level uses it, at its size (usually 32 to 128 pixels) and in PS1 colors. Most textures share their colors with others, so pick from **Takes any picture** to keep yours. The picture is saved in your .blend. **Undo all imported pictures** brings the disc's textures back.

Some textures are cut-outs, such as fences and skylines. The panel warns that they leave holes.

Limits: textures come from the level you have open. Distant versions of scenery and animated frames keep their old textures. Scenery the game draws in several places changes in all of them.

## Items and teleporters

These work on any level from your disc, and are saved with it in **My levels**. Tick **Routes, items and warps** to see the markers.

- **Move an item:** drag its marker with G.
- **Add an item:** **Add item** puts one ahead of the car. The list has the kinds that level already uses. **Shift+D** copies a marker, and **X** deletes an item you added. The level's own items cannot be deleted. A level holds 128 items.
- **Add a teleporter:** **Add teleporter** puts an entrance ahead of the car and an exit beyond it. Move both, scale the entrance to resize it, and rotate the exit on Z to set which way you come out. It is one way; add a second one for the trip back. The game draws it in purple, and a level can have 8.
- **Paris and Holland warps:** move an entrance to move the pad that takes you, and move an exit to change where it puts you. **X** on an entrance removes that warp. The picture of the pad on the ground stays where it was.

## Share a level

**Share level** saves your level as a small `.tm2level` file. Send that file, not your .blend, which holds the whole level from your disc.

**Open shared level** (in the sidebar and in the level list) builds it from the recipient's own disc and adds it to **My levels**. It never replaces a level that is already there: a name that is taken gets a number. Both of you need the same release of the game, and the editor says so if the discs differ.

The file holds only what differs from the original: which level it is and a fingerprint of that level's disc files, moved terrain vertices and route points, moved and added items, teleporters, moved and removed warps, Barriers and Ramps, where the car is parked, painted faces (which of the level's textures, how it lies, and the brightness you picked up with it) and your imported pictures. It holds no disc geometry, textures or sounds. Imported pictures travel inside it, so share only pictures you may share.

It does not carry your own meshes, lights and other objects added in Blender, which do not reach the game either. **Share level** names what it left out. Materials or UVs you changed by hand in Blender are not carried: paint with the **Textures** panel. A level the game could not play, such as one with half a teleporter, is refused with the reason.

A shared file is plain JSON. Opening one runs nothing from it, and every value is checked before it is used.

## Play your edits in OpenTM2

1. Double-click **TM2 Level Editor.cmd**, choose a level and edit. Move terrain, routes or items, or add items, teleporters, a **Barrier** or a **Ramp**.
2. Park the car where you want to begin. **Place car at 3D cursor** moves it.
3. Choose a **Driver** and **Opponents** in the Drive sidebar and press **F8**. OpenTM2 opens in its own window, skips the logo and title movies, and starts a Deathmatch.
4. Quit the match to return. The next F8 sends your latest edits.

| In the match | Controller (Standard) | Default key |
|---|---|---|
| Accelerate / brake | Square / Circle | W / C |
| Steer | D-pad | A / D |
| Machine guns | R2 | Space |
| Fire selected weapon | L2 | Left Shift |
| Change weapon | L1 / R1 | Q / E |

Your own bindings from OpenTM2 apply if you changed them.

With no opponents you start at the route point nearest the parked car. With opponents everyone starts around it. The game chooses which way you face.

Each match uses a temporary arena and a temporary copy of your OpenTM2 settings, both deleted when the game closes. The installed game, its settings and your disc are not changed. Settings changed during a test match are not kept.

**What reaches the game:** moved terrain vertices, painted textures and imported pictures, route points, moved and added items, teleporters, moved and removed warps, and Barriers and Ramps, which are solid and drivable.

**What does not:**

- Moved terrain looks different but keeps its original collision. Distant terrain may show its original shape.
- Other added meshes stay in Blender. The add-on names them when you press F8.
- Deleting terrain or changing its topology is refused, not silently dropped.
- Keep Barriers and Ramps upright. Low decks need lower ramps: many are only 2.4 units above the road.
- Quake scripts and original terrain collision cannot be edited.

If the game is not found, set **Game** in the Drive sidebar, or the OPENTM2_EXE and OPENTM2_TRACK01 environment variables. The game path is kept for the session only, so an opened .blend can never choose a program to run.

## Level 1 • Los Angeles

Double-click **TM2 Level Editor.cmd** for a fresh session, then choose a level. Levels load from your PS1 Track 01 BIN. The add-on reads the image in place without writing to it. To choose a different image, use the Track 01 field before picking a level.

Press **Shift+F8** over the viewport to drive the Blender preview, **Tab** to park, then select a terrain piece. Use G to move it or Tab for mesh editing. Return to Object Mode before driving. Use the **Routes, items and warps** checkbox in Drive to show markers. The initial car position uses route point zero and faces west. The preview reads FREEWAY.TMS directly from your disc and uses original face UVs and palettes in Solid > Texture with the disc’s baked corner colors. The 44 untextured faces use solid colors. The preview uses mesh collisions and omits scripted destruction, AI and interactive pickups.  Save edits locally using Save As and reopen your saved work through File > Open in a launched session.

### Disc visuals and sound

Start a fresh Los Angeles session to see the sky dome, lighting, Roadkill model with its own textures and 24 animation sequences. Older saves retain their existing objects. During a drive the preview plays the level's mesh and sprite frames. Parking restores the editable geometry. The preview approximates animation speed, sprite blending and dynamic lighting. The car is scaled to the existing handling model and has a projected contact shadow. The game’s scripted quake and combat effects do not run here.

The **Music** (Los Angeles only) and **Effects** sliders in Drive control playback on the next preview drive. Set either to zero to disable it. Music uses Track 02 in the USA split-bin layout beside Track 01. Parking stops audio and saves the music position for the next drive. The engine, braking and impact sounds use samples 12, 7 and 17 from the local UACORE.VAB bank. These are preview assignments with approximate pitch and gain. No separate soundtrack or sample files are written.

Use **Drive > Refresh disc textures** if an older scene opens gray or your shading changes. It re-reads your disc without resetting the car or replacing the level. Older pieces with edited topology or custom UV layers may be skipped. The viewport image is generated in memory. Keep the original BIN available. Saved textured scenes using the default disc path refresh on opening through the launcher.

## Practice

Double-click **Drive.cmd**. It opens a new Blender window with an original practice course and the Drive sidebar. Your existing Blender windows stay open. The launcher loads the add-on for that session. To reopen your own saved work, start Drive.cmd and use File > Open. If the sidebar is closed, press N over the viewport and select Drive.

## Try a change in under a minute

1. Point at the 3D viewport and press **F8** in Object Mode. Drive with WASD or arrows. Hold Space to brake. R returns to the start of this drive.
2. Press **Tab** or **Esc** to park. The editor centers on the car.
3. Click **Barrier** or **Ramp** to place one 10 units ahead. Move it with G, rotate with R, resize with S, duplicate with Shift+D or edit the mesh. Return to Object Mode.
4. Press **F8** again. Position and heading carry over. Speed resets and collision is rebuilt from visible meshes. Hide meshes to exclude them. Use Shift + right-click on the ground and **Place car at 3D cursor** to relocate.
5. Save your work as a .blend while parked. The preview car is excluded from renders.

The preview uses a lightweight arcade simulation with a ground ray and three forward probes. It can miss thin geometry or clip corners. Park on solid ground before editing. The car is a scale reference, with no combat, AI or game physics in Blender.

## OpenTM2 arena mods

**TM2 Level Editor.cmd** opens a clean scene. Select your own unpacked mod folder containing arena.ini, mod.ini, arena.dmd, arena.tms, arena.grp, arena.rmp, arena.pts, card.bmp and lineup.bmp. Click **Open arena folder**. A disc image or game install directory is not an arena mod. No game maps are included.

The static preview reads the first DXSP geometry root, one branch per switch or LOD, and uses 100 game units per Blender unit. It omits textures, scripts and game collision tables. Use the Outliner to hide collections. Blue lines show route connections. Spawn and route markers share point indices. Move them with G, keeping them on drivable ground in their original sections. Keep the existing point count and links.

**Play in OpenTM2 (F8)** works here too, but sends only existing spawn and route positions. Keep the existing point count and links. The base geometry, collision, pickups and teleporters are the mod's own, and added meshes stay in Blender. The practice course has no game export. The source folder stays unchanged.

Arena mods have been tested with synthetic data only. See the [OpenTM2 mod format](https://github.com/Tokatta007/OpenTM2/blob/main/docs/MODDING.md).

## Development

The launchers find Blender 5 under Program Files or on PATH. Set BLENDER_EXE to choose another. They load tm2_level_editor.py directly. Restart the launcher to reload code. To install for regular Blender sessions use Preferences > Add-ons > Install from Disk and select the add-on zip that `python build.py` writes to dist.

Run the tests from the project directory using Blender 5.2.

    blender --background --factory-startup --python-exit-code 1 --python test_drive.py
    blender --factory-startup --enable-event-simulate --python launch.py --python test_ui.py
    blender --background --factory-startup --python-exit-code 1 --python test_la.py
    blender --background --factory-startup --python-exit-code 1 --python test_levels.py
    blender --background --factory-startup --python-exit-code 1 --python test_mylevels.py
    blender --background --factory-startup --python-exit-code 1 --python test_textures.py
    blender --background --factory-startup --python-exit-code 1 --python test_share.py
    blender --background --factory-startup --python-exit-code 1 --python test_items.py -- --play
    blender --background --factory-startup --python-exit-code 1 --python test_native.py
    blender --background --factory-startup --python-exit-code 1 --python test_native.py -- --play
    blender --factory-startup --enable-event-simulate --python launch.py --python test_ui.py -- --la

The UI tests each open and close their own window. The Los Angeles UI test plays audio briefly. Look for UI PASS in its output.

`--play` opens two short real matches and checks that a Barrier stops the car. `test_levels.py -- --play` drives a short real match on every level. Add level names such as `PARIS MOSCOW` to limit it.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE). Twisted Metal is a trademark of its owner. This is an unofficial fan tool.
