---
name: forge-models
description: 'Environment models for a unity-forge Unity 6 URP game: props, architecture, foliage, tiling surfaces and skies, and assets with moving parts (doors, chests, vehicles with interiors, houses with doors, trees with wind), downloaded from CC0 libraries (Poly Haven, ambientCG) or built by script in Blender, brought to the game''s art style, gated by numbers and by a contact sheet, and imported as prefabs with LODs, colliders, hinges and wheels (tools/models.py). Use whenever a game needs an environment model or surface: writing the asset list in the design doc, adding or replacing any prop, wall, floor, rock, plant, door, vehicle, tree, ground material or sky, blood, gore or decal marks, flickering or z-fighting surfaces, restyling assets after an art-style change, and the art pass of the quality bar. Not for characters (forge-characters).'
---

# Environment models (Unity)

Every model in a game goes through one tool and ends as one kind of asset: an FBX and PNG maps under
`Assets/Art/Models/<Kit>/`, a prefab with LODs and colliders, in the game's art style. You can't judge a mesh by its
numbers alone: run the gates, then look at the contact sheet. Commit as the **forge-game** skill says.

```
M="${CLAUDE_PLUGIN_ROOT}/tools/models.py"
python3 "$M" style <game> [--add-tones]                # once: Docs/ModelStyle.json from Docs/ArtStyle.md
python3 "$M" search "<English query>" [--type model|texture|hdri] [--source polyhaven|ambientcg] [--mode stylised] [--platform mobile]
python3 "$M" get <game> --used-for "<role>" [--res 1k|2k] [--kit K] [--class C] ph:<slug> acg:<Id> ...
python3 "$M" build <game> Art/Scripts/<kit>.py         # one rebuildable Blender script
python3 "$M" restyle <game> [--all]                    # after Docs/ModelStyle.json changed: out-of-style assets again (--all: every one), from the cache
python3 "$M" gate <game | kit folder | asset> [--platform mobile]     # exit 1 on a FAIL
python3 "$M" sheet <game | kit folder | asset>         # Logs/models/<Kit>_<Name>_sheet.png
python3 "$M" measure [--px N] <file.fbx|.glb|.gltf>    # tris, size, UVs, texel density of any model file
python3 "$M" parts <game | kit folder | asset>         # moving parts: pivots, angles, colliders, sockets, LODs
python3 "$M" adopt <file.glb> [--rule 'Door=hinge:z:-x:+y']   # a download's parts re-pivoted onto hinges, or why not
```

On Windows write `python` for `python3`. `get`, `build` and `restyle` already run the gates, the sheets and the Unity
import; `--no-import` skips the import while the editor is open (then `python3 "$M" import <game>`). Every step
prints its wall time. Blender runs in the background only (`blender -b`); Unity must not have the game open.

## 1. List the assets first

The design doc lists every model the game needs, per scene: what it is, its class (table in
`references/budgets.md`), how many are on screen, how close the camera gets, and whether it is downloaded or built.
Assets with moving parts (doors, lids, vehicles) and trees are this skill's too (section 8); characters are not.

## 2. Style before assets

Adopt the art style (forge-game), then run `style`. It writes `Docs/ModelStyle.json`: mode (`stylised` or
`realistic`), platform, texel density (512 px/m third person, 1024 first person, 256 top down; a phone gets half),
the guide's palette, a `restyle` recipe and a `material` override table. It prints why it chose the mode (a
`Mode:` line in the art bible wins, then the guide's family, then words in its recipe): check it, and pass `--mode`
when it is wrong. It warns when the palette has no wood, stone or metal tone and proposes ones derived from the
palette; `--add-tones` adds them. Without a tone, a downloaded wooden crate is pulled to an unrelated accent colour.
It prints the guide's Assets and Materials recipe: turn those words into the numbers (`references/pipeline.md`
has the table). Every asset is made under this file and stamped with it. Change the file, run `restyle`, and
every asset is made again from the cache; gate G22 fails any asset left behind, and gate G23 measures each albedo
against the palette and the built kit. An asset left looking photo-sourced beside a stylised kit breaks the style.

## 3. Download or build

- **Download** what must look real or organic: scanned props, rocks, plants, ground and wall surfaces, skies.
- **Build** what sits on a grid or has hard edges: modular walls, floors, door frames, stairs, crates, barrels,
  shelves, machines, and every flat or low-poly style. Scripted Blender does these at store quality.
- **Neither works** for carved ornament, statues, realistic trees or cloth folds: ask the person for a store pack.
- Stylised games: no keyless stylised library is in v1. Build, or download and let the profile restyle it.

## 4. Download

`search` lists CC0 assets only: key, title, triangles against the class budget (or resolution), size in metres,
licence, author, downloads. Read the size: a 0.3 m "crate" is a box for a shelf. `get` re-reads the asset's record
and the library's licence page, downloads once into `~/.cache/unity-forge` (`UNITY_FORGE_CACHE`), then in Blender:
real scale from the library's dimensions, pivot at the centre of the base, LOD0 reduced to the class budget (and
measured against the source: gate G24 fails a cut over 10x or a lost silhouette), LODs, a convex collider, maps repacked (`_BaseMap`, `_Normal`, `_Mask` = R metallic, G occlusion, A smoothness) at the scene's
texel density, restyled by the profile. A material with no colour texture takes a flat colour from its factors;
more material slots than the class allows are merged into one atlas (glass made opaque, dark and glossy); a cutout's
hidden texels take their visible neighbours' colour; a realistic scan at most 5 % outside 30 to 240 sRGB is fitted
by a smooth curve, one further outside is left to fail G15 (the share is in the sidecar and the G15 row). A hull over
255 triangles becomes boxes by height band (a G18 WARN row). Each key's gate verdict per mode is kept in
`<cache>/models/gates/<src>_<slug>.json` with the hash of the normalise, gates and kit scripts and, stylised, the
palette key: a picker trusts it only while both match, and a fail for 30 days (`models.gate_known`). A crash, a kill
or an out-of-memory in Blender is never recorded. A texture set becomes a tiling material (`--size-m` when the library gives
no size); an HDRI becomes a sky material (a cubemap with reflection mips). The import does not touch the scene: set
`RenderSettings.skybox` (and `customReflectionTexture`) in a scene step. It records each asset in
`assets.manifest.json` and `Docs/ThirdPartyNotices.md`: keep both true when you change or drop a file.
Only CC0 and CC BY ever reach a game. Sources, keys and what is not in v1: `references/sources.md`.

## 5. Build

One script per kit in `<game>/Art/Scripts/`, starting from `references/example_kit.py`. Every number sits in the
`SPEC` dict at the top. A fix is a number change and a rerun, never a hand edit of the result.

- Measure first: module 1, 2 or 4 m; door opening 1.0 x 2.1 m; storey 3 m; crate 0.6 to 1 m. Write them in `SPEC`.
- Parts are boxes, cylinders, lathes and prisms with a paint each; `kit.union` makes one closed shell.
- `kit.bevel_wn` chamfers every convex hard edge and sets weighted normals. That replaces a high-poly bake.
- Kit pieces: `pal.map_uvs`, one small palette texture for the whole kit, no bake. Props: `pal.bake`, unique UVs and
  baked colour, AO and chamfer light. Tiling surfaces: `kit.uv_box` with a downloaded material (`K.material_ref`).
- `K.export` makes the LODs and the collider. When the collapse stalls, build the far level from fewer parts.
- A place that must read as its setting at first look: `model_sets.build(K, '<set>')` (steampunk, frontier, scifi,
  medieval, war, urban, nature) writes a boundary wall, a landmark, set pieces, ground patches (irregular, on the
  0.1 m grid) and backdrops (modular, no LODs, no collider: gates G4 and G5 treat a `backdrop` sidecar as far-only) in
  the palette's material tones, and `target_paints` gives a target the set's own body and band metal; `model_sets.piece` builds any asset from parts at every LOD and keeps the chain whose
  outline stays nearest LOD0 (gate G21). Parts thinner than three chamfers stop the bevel (G8).
- Helpers and their arguments: `references/pipeline.md`.

## 6. Gates, then look

- `gate` prints each gate's value, limit and PASS, WARN or FAIL (`references/gates.md`). FAIL is a fact: fix the
  asset. WARN is a heuristic, or something a download cannot change without a rebake: read it and say why you keep it.
  Never loosen a limit to pass.
- Read every contact sheet. Eight tiles: the final material from four cameras, clay, wireframe, UV checker, and all
  LODs with the colliders in green. Write a verdict: Blockers, Majors, Minors. Check the silhouette at eye level,
  the chamfers in clay, stretched or blurry checker squares, holes, a collider that misses the shape.
- Do at least one fix pass, then render the same sheet again. Stop when there are no Blockers or Majors.
- Judge it against a store asset of the same style. Say what is weaker. Never write that it matches when it does not.

## 7. Into the engine

The import builds `M_<Kit>_<Name>.mat` (URP Lit with its keywords), sets each texture's type, size and per-platform
format, remaps the FBX's material slots, and writes `<Name>.prefab`: a LOD Group, colliders from the `_col` meshes,
static flags. It fails when Unity reads a different size than Blender wrote. Details: `references/unity-import.md`.

- Place prefabs from an editor step, on the grid. Blender (x, y, z) is Unity (-x, z, -y): a script's front (-Y)
  is the prefab's forward (+Z), and its +X side is Unity's -X.
- Check the scene with `python3 Scripts/forge.py shot` and open the PNG: no magenta, right scale beside a door, every
  object on the ground with a shadow under it.
- Commit the FBX, PNG, sidecar `.json`, `.mat`, `.prefab` and every `.meta` together, with the build script.
- Before a playtest build, count what a view draws against the scene caps in `references/budgets.md`.

## 8. Moving parts and trees

Doors, chests, vehicles, buildings with doors and trees are assemblies: one object per moving part, its origin on the
hinge or axle, named sockets, colliders per part, one atlas plus at most a glass and an emissive material. A script
builds them with `model_parts` (`references/moving-parts.md`; start from `example_parts.py`, `example_door.py`,
`example_vehicle.py`, `example_building.py` or `example_tree.py`). Gates M1 to M6 check the rest pose, pivots, wheel
run-out, colliders, materials, and sweep every hinge through its range against the rest of the asset. Read the
sheet's "every hinge open" tile.

- Unity gets `HingedPart` (open, close, events) on each hinge, `VehicleRig` (`Drive(throttle, steer, brake)`) and
  WheelColliders on a vehicle, a LOD Group that drops interiors and glass, and a tree prefab a terrain accepts. A
  controller that reads input is a sample (`VehicleDriveSample.cs`): copy it into the game.
- Prove it in play: `python3 Scripts/forge.py test --platform PlayMode` opens every hinge without its colliders
  entering the frame, stops a door at a character, drives and turns every vehicle, puts every tree on a terrain. Then
  `step --method <Project>.EditorTools.Models.PartsCheck.Sweep` (placed doors against the scene),
  `step --method <Project>.EditorTools.Models.PartsCheck.Lod --render` (the LOD switch, rendered), and `shot` the
  scene closed and open.
- Big shells (walls, roofs) take a shared tiling material, not the atlas (`parts.tiling_material`): the atlas spread
  over a house falls far under the texel density.
- Placing: open a door or lid in a scene step with `SetOpen(1)`; paint trees with `TreePrototype` and
  `SetTreeInstances` on the terrain.

## 9. Decals and gore

Blood, gore and marks are URP decals, never hand-placed projectors (`references/decals.md`).

- Once, and after every art-style change: `step --render --method <Project>.EditorTools.Decals.DecalSetup.Apply`. It
  adds the Decal Renderer Feature (DBuffer on URP Lit, Screen Space on the Forge style surface and on phones),
  measures the blood colour on screen through the pack (it must stay red: OKLab hue 5 to 50 degrees) and bakes
  generated textures (mipmapped, clamped, sRGB) into one material per kind, each with its own draw order.
- Place with `ForgeDecals.Place(point, normal, "splat")` or `ForgeDecals.PlaceOnHit(hit, "spatter")`: the box is sized
  to the surface, decals on one plane merge or move apart, angle fade keeps them off perpendicular walls.
- Before a build: `step --render --method <Project>.EditorTools.Decals.DecalCheck.Run`. It fails on thin or deep
  boxes, a box face on a surface, overlapping projectors with one draw order, coplanar meshes that fight, pixels that
  change with depth precision, and blood that does not read red. Open `Logs/decal-check/*-unstable.png`.

## 10. Ask

- You can't walk the level; the person can. Show the `shot` PNGs and name the assets you are least sure of.
- A timeout: check that `api.polyhaven.com` or `ambientcg.com` answers and that the terminal's proxy settings work.
