# Moving parts and trees

Doors, lids, hatches, vehicles with interiors, buildings with doors, and trees with wind. Same path as every model
(`models.py build`, gates, sheet, Unity import), with a hierarchy instead of one mesh. Examples, each one command:
`example_parts.py` (chest), `example_door.py`, `example_vehicle.py` (drivable buggy), `example_building.py` (house),
`example_tree.py`. Copy one to `<game>/Art/Scripts/` and change `SPEC`.

## Structure

```
SM_<Asset>                         root at the asset's ground centre, front -Y in Blender (+Z in Unity)
  SM_<Asset>_<Part>                one empty per part, origin on the hinge line or the axle centre, rotation 0
    SM_<Asset>_<Part>_LOD<n>       its meshes, no transform of their own
    <Part>_col, <Part>_col1        its colliders: boxes, or convex hulls of at most 255 triangles
    SM_<Asset>_<Child>             a part that moves with it (a door's glass)
  SOCKET_<Name>                    empties: COM, Seat_Driver, Headlight_L, Exhaust, Loot, Wheel_<n>
```

| Role (`model_parts.Assembly`) | Use | Unity gets |
|---|---|---|
| `A.shell(name, obj, colliders, far, material)` | body, frame, walls, roof | compound colliders; static flags and lightmaps in a door or building |
| `A.interior(name, obj)` | seats, furniture | dropped from LOD1; light probes |
| `A.hinge(name, obj, pivot, axis, open, towards, duration, event_at, colliders, knuckle)` | door, lid, hatch, hood | `HingedPart`; a kinematic Rigidbody, except on a vehicle |
| `A.wheel(name, obj, centre, axis, steer, drive)` | wheel | `SOCKET_<name>`; a WheelCollider on its own object; the visual follows it |
| `A.glass(name, obj, until)` | windows | the asset's one transparent material; dropped after `until` |
| `A.lights(name, obj)` | lamps, lenses | the asset's one emissive material (swap it to switch) |
| `A.part(name, obj, pivot, material)` | steering wheel, trim, anything else | as placed |
| `A.socket(name, loc)` | `COM` (vehicles must have it), seats, lights, loot | an empty |

- Build every part in asset space, where it sits when closed. `pivot` is where its origin goes. The mesh never moves.
- `towards`: where the part's free side goes when it opens (asset space). The turning sign is measured from it, in
  Blender by the sweep and again in Unity by the import. Never work out a sign by hand.
- Put a hinge on the edge of the face the part opens toward. Then the part swings away from its frame. A door that
  opens past 90 degrees about its face swings back into the jamb (the sweep says so): give it `knuckle=` (the axis that
  far out from the face, past the frame) and a wider latch-side gap; `example_door.py` opens 115 degrees that way.
- Leave a gap: 3 mm round a door leaf, 2 mm under a lid, 4 mm round a car door. Parts that touch at rest fail M6.
- `A.export(pal, glass=(hex, opacity), lights=(hex, intensity), ao=0.3, dirt=0.12)` bakes one atlas over every
  opaque part (joined, baked with AO at a 35 cm reach, lighter chamfers and grime near the ground, cut apart again),
  makes LODs per part, the colliders, the sweep (5 mm a step), the FBX and the sidecar. Glass and light colours come
  from the style (`parts.style_colour`; `Docs/ModelStyle.json` `parts.glass` / `parts.lights` override).
- Big surfaces take a shared kit material instead of the atlas, which a whole house would spread thin:
  `parts.tiling_material(K, 'Plaster', 'plaster' | 'shingles' | 'planks' | 'bark', [palette hexes], metres)`, then
  `kit.uv_box(obj, metres)` and `A.shell('Walls', obj, material=that)`. A downloaded set works the same through
  `K.material_ref`, a trim sheet through `kit.uv_trim`. At most two shared materials per asset (M5).
- Detail helpers: `parts.panel_inset`, `trim_strip`, `rivet_row`, `shingle_rows`, `hinge_knuckles`, `handle`. A
  frustum (sides sloped under 50 degrees) catches light without a chamfer; a lug that is not round fails M3.
- `far=[None, obj2, obj3]`: one entry per reduced level, `None` = edge collapse, an object = a level you built
  (palette UVs, `pal.map_uvs`). Build the far levels from boxes when the collapse tears thin parts or loses the
  silhouette (gate G21). Keep a level's triangles at most 0.55 of the one before (G5).
- Booleans: parts must overlap or stay apart. Two faces in one plane (a box on a box, a trim flush with an opening)
  leave open edges (G6). Cut several holes with one cutter: `kit.cut(obj, kit.union(holes, 'Holes'))`.
- Colliders: `colliders=[((x0, y0, z0), (x1, y1, z1)), ..., hull_obj]` mixes boxes and convex hulls. Fit them to the
  slab, not to handles and trim (a handle collider catches the frame when the door turns).

## The export, measured

Blender's FBX exporter with `-Z` forward and `Y` up leaves a real -90 degree X rotation on the root node, which Unity's
`bakeAxisConversion` does not remove; `bake_space_transform` turns the children instead (both measured on Unity 6.5).
So an assembly goes out in Blender's own axes (Z up), turned 180 degrees about Z, and Unity imports it with
`bakeAxisConversion` and `preserveHierarchy`. Every node then has rotation 0 and scale 1, and Blender (x, y, z) arrives
as Unity (-x, z, -y), as for a one-piece asset. The import checks the mapping on every part and fails when a part
sits more than 1 mm from its sidecar pivot.

## Unity

The import (`ModelAssembly.cs`) builds `<Asset>.prefab` from the hierarchy:

- Compound colliders on each part; the collider meshes are removed. One Rigidbody on a vehicle's root; a kinematic
  Rigidbody on each hinge of a door, chest or building (`MoveRotation`, so physics sees it).
- `HingedPart` (runtime, `Assets/Scripts/Parts`): `Open()`, `Close()`, `Toggle()`, `SetOpen(t)` (edit mode too; the
  scene saves the pose and play starts from it), events `Opening`, `Reached` (at `eventAt`: loot, sound), `Opened`,
  `Closed`, `Blocked`. A kinematic part would push through a player: before each step it tests its colliders, in the
  pose they would take, against CharacterControllers and dynamic bodies, and stops there (`onBlocked = Stop`, it goes
  on once the way is clear) or turns back (`Reverse`). Axis, angles, duration and curve come from the sidecar. A game
  adds a trigger or an interaction that calls it.
- Placed in a scene, a door can still open into a wall: run
  `python3 Scripts/forge.py step --method <Project>.EditorTools.Models.PartsCheck.Sweep` after a scene step.
- Vehicles: `VehicleRig` on the root with mass, `automaticCenterOfMass` off and the centre of mass from `SOCKET_COM`,
  WheelColliders under `WheelColliders/` at the wheel sockets, raised by half the suspension travel, and the visual
  wheels following `GetWorldPose`, wheel sub-steps set (`ConfigureVehicleSubsteps`), and a top speed (`maxSpeedKmh`:
  the torque falls to 0 there, `torqueAtHalfSpeed` shapes the curve). `Drive(throttle, steer, brake)` is the whole control surface;
  `VehicleDriveSample.cs` reads the Input System (copy it into the game). Spring, damper, torque and mass are in the
  script's `vehicle` dict. WheelCollider needs the built-in Vehicles module (`models.py` adds it to the manifest).
- LOD Group on the root, even with one level. Glass uses URP Lit Transparent; the lights material is emissive.
  Prove the switch with `python3 Scripts/forge.py step --method <Project>.EditorTools.Models.PartsCheck.Lod --render`
  (a batch test run has no graphics device, so the PlayMode LOD test skips there).
- Lighting: static parts of a door or building get static flags and lightmap UVs (generated on import); moving parts
  and every vehicle part use light probes. With Adaptive Probe Volumes (URP asset, Light Probe System) a moving
  vehicle shades evenly; bake with a `--render` step. A vehicle's interior cannot be baked: the atlas carries its AO.
- Headlights: the emissive lens is in the asset. Add a spot light per `SOCKET_Headlight_*` in a game step (one shared
  spot without shadows on a phone).

## Trees

- One object per LOD (the one-piece path, `K.export(..., cls='tree')`): bark and leaf cards, two materials.
- `parts.leaf_atlas(K, 'Leaves', colours, size, cells)`: a cutout leaf-cluster texture, alpha clip, two-sided,
  `preserve_coverage` (Unity sets `mipMapsPreserveCoverage` and `alphaTestReferenceValue`, or canopies thin out with
  distance).
- `parts.leaf_atlas(K, name, colours, size=1024, cells=2, seed, leaves, cutoff)`; colours from
  `parts.style_colour(K, 'leaves')` (the palette's greens, a little desaturated, three values each; `style
  --add-tones` adds a foliage tone when the palette has only a light green).
- `parts.leaf_cards(name, clusters, cells=2, seed, cards=3, size=1.2, flat=True, lean=0.0)` -> (object, phases):
  crossed cards per cluster turned by the golden angle, a flat one, canopy normals. Keep the same clusters in every
  LOD and drop cards per cluster, so the crown keeps its outline.
- `parts.impostor(K, name, lod0, {slot: (sidecar, folder)}, px=512)` -> (object, sidecar): the cross billboard for the
  far levels, LOD0 rendered from the front, the side and above into one cutout atlas. On a phone use
  `parts.crown_blob` (opaque) instead: alpha-tested cards cost overdraw there.
- `parts.wind_colours(obj, height, stiff=None, flutter=0.0, phase=None, centre=(0, 0))`: R sway (height, reach),
  G flutter, B phase (a number or one per vertex). The `Forge/TreeWind` shader (`Assets/Art/Shaders`) reads them in
  every pass, so shadows sway too. Give every tree material that shader (`props={'shader': 'Forge/TreeWind'}`).
- Bark: `parts.tiling_material(K, 'Bark', 'bark', [wood], metres=1)` and `parts.uv_cylinder(piece, metres)` on each
  trunk and limb before it is moved into place.
- Origin at the trunk base, sunk 10 to 20 cm (`pivot='keep'`). Collider: `collider=('capsule', trunk_obj)`.
- Terrain: the prefab has a LOD Group (Paint Trees refuses a mesh prefab without one: "must use the Nature/Soft
  Occlusion shader"). Place trees in a step: `terrainData.treePrototypes = new[] { new TreePrototype { prefab } }`,
  then `SetTreeInstances`. Tree colliders: the Terrain Collider's "Enable Tree Colliders" and the prefab's capsule.

## Downloaded models with moving parts

```
python3 "$M" adopt <file.glb> [--front auto|-y|+y|+x|-x] [--rule 'Door=hinge:z:-x:+y'] [--rule 'Wheel*=wheel:x'] [--save out.blend]
```

It first turns the model so its front faces -Y (auto: toward the parts named hood, windscreen, headlight, grille;
otherwise it says so and leaves it).

It finds parts by name (door, lid, hatch, hood, trunk, wheel, or the rules), moves each origin onto its hinge or axle
without moving the mesh, and prints one row per part: DONE with the pivot, or CANNOT with the reason (no such object,
a door in a frame touching both jambs, a wheel that is not round). A rule is `kind:axis:edge:opens toward`. In a build
script: `objs = parts.import_model(path)`, `found, rows = parts.repivot(objs, rules)`, then `A.hinge(...)` with the
found pivots. A part fused into one mesh with its frame cannot be adopted: separate it in Blender first, or build it.

## Not covered

Skinned parts and animation clips (forge-characters). Tracks, suspension arms and steering linkage. Joints that react
to pushes (`HingeJoint`; set it up in a game step if a door must swing when bumped). Octahedral impostors (the cross
billboard is the far LOD).
