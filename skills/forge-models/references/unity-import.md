# Unity import

The template carries the import side in `Assets/Editor/Tools/Models/` (its own assembly,
`<Project>.EditorTools.Models`). `models.py` copies it into a game made before this skill existed. It runs through
the game's own runner:

```
python3 Scripts/forge.py step --method <Project>.EditorTools.Models.ModelImport.Run
```

`models.py get`, `build`, `restyle` and `import` call it. It is safe to run again: materials and prefabs are
rebuilt from the sidecars and keep their GUIDs, so scenes keep their references. Never hand-edit a `.mat` or
`.prefab` it wrote: change the sidecar, the profile or the script, then run it again. A variant prefab is the place
for game components.

## What it sets

**Model (`ModelPostprocessor.OnPreprocessModel`)**: scale 1 with file scale (the FBX is in metres), normals imported
(weighted normals survive; "Calculate" would destroy them), tangents MikkTSpace, no animation, cameras, lights or
blend shapes, no auto collider, not readable, materials by description inside the model (then remapped), lightmap UVs
generated when the sidecar says `"lightmap_uv": "generate"` (static assets).

**Textures (`OnPreprocessTexture`)**, by file name and the material sidecar:

| Map | Type | sRGB | Desktop | Android |
|---|---|---|---|---|
| `_BaseMap` | Default | on | BC7 | ASTC 6x6 |
| `_Normal` | Normal map | - | BC5 | ASTC 4x4 |
| `_Mask` | Default, alpha from input | off | BC7 | ASTC 6x6 |
| `_Emission` | Default | on | BC7 | ASTC 6x6 |
| palette set | Default, no mips, clamp | as above | RGBA32 | RGBA32 |
| `HDRI_*` | sky sidecar `Skybox/Cubemap` (default): cubemap from the latitude-longitude image, glossy-reflection mips; `Skybox/Panoramic`: the 2D image | - | automatic, `max_px_pc` | automatic, `max_px_mobile` |

Every texture and model depends on its sidecar: change a filter, size or lightmap setting there and Unity
re-imports the file. Largest size: `max_px_pc` on desktop, `max_px_mobile` (half) on Android. Mipmaps on with mip streaming, trilinear,
anisotropic 8 on tiling surfaces. `material.filter` `point` in the profile gives point filtering for pixel styles.

**Material (`ModelImport`)**: the sidecar's shader, by default `Universal Render Pipeline/Lit`, metallic workflow.
`_BaseMap`, `_BumpMap` + `_NORMALMAP`, `_MetallicGlossMap` + `_METALLICSPECGLOSSMAP` (smoothness from its alpha),
`_OcclusionMap` + `_OCCLUSIONMAP` (the same mask texture: Unity reads G), `_EmissionMap` + `_EmissionColor` (HDR) +
`_EMISSION`, alpha clip (`_ALPHATEST_ON`) and two-sided for cutouts, tiling for tiling surfaces. Setting a texture
does not set its keyword, so the step sets both. Then the profile's `floats` and `colors`, only where the shader has
the property. A sky takes its sidecar's shader, `Skybox/Cubemap` (default) or `Skybox/Panoramic`. The import never
changes a scene: assign the sky to `RenderSettings.skybox` in a scene step, and a cubemap sky's `_Tex` to
`RenderSettings.customReflectionTexture` for reflections without a bake.

**Prefab**: one child per LOD (`LOD0`, `LOD1`, ...) with the FBX's meshes, a LOD Group with the sidecar's screen
heights when there is more than one level, colliders on the root from the `_col` meshes (`box` and `capsule` fitted to
the mesh bounds, `convex` and `mesh` as Mesh Colliders; the collider meshes are never drawn), static flags when the
sidecar says `static` (Contribute GI, occluder, occludee, batching, reflection probe). LOD0 receives lightmaps, the
rest light probes.

**Assets with moving parts** (`ModelAssembly.cs`): the FBX imported with `bakeAxisConversion` and
`preserveHierarchy`, then the prefab built from the hierarchy: compound colliders per part, `HingedPart` with its open
sign measured, kinematic Rigidbodies on hinges (not on a vehicle), `VehicleRig` with WheelColliders and the centre of
mass, a LOD Group on the root, static flags and lightmaps only on non-moving parts of doors and buildings. Glass:
URP Lit Transparent (`surface` in the material sidecar). Cutout textures keep their coverage in every mip
(`mipMapsPreserveCoverage`, `alphaTestReferenceValue` = the cutoff). Trees always get a LOD Group. Details:
`references/moving-parts.md`.

The import also installs, from the template, the runtime it adds (`Assets/Scripts/Parts`: `HingedPart`, `VehicleRig`,
its own assembly), the tree shader (`Assets/Art/Shaders/ForgeTreeWind.shader`), the PlayMode gate
(`Assets/Tests/PlayMode/Parts`), and the built-in Vehicles module in `Packages/manifest.json`.

Two editor steps every game can run (`PartsCheck.cs`): `PartsCheck.Sweep` turns every `HingedPart` placed in the
game's scenes through its range against the scene's other colliders, and `PartsCheck.Lod --render` proves that
interiors and glass draw near and not far, with a forced-LOD0 control.

## What it checks

One `[forge]` row per material and prefab. The run fails (exit 1) when:

- Unity's mesh bounds differ from the size Blender wrote by more than 2 mm, or a node carries a transform. That is
  the "1 m is 1 m, nothing rotated" proof.
- A texture a sidecar names is not imported, or a shader is not found.
- A renderer slot has no kit material (the magenta case).
- An assembly: a node rotated or scaled at rest (M1), a part more than 1 mm from its sidecar pivot (the axis mapping),
  a hinge whose measured opening is more than 10 degrees off the direction Blender measured, more LOD0 materials than
  the budget (M5).

## Placing assets

- Blender (x, y, z) arrives as Unity (-x, z, -y) (measured). A script's front (Blender -Y) is the prefab's forward
  (+Z); its +X side is Unity's -X. Pivots at the centre keep the mirror harmless; with a `corner` pivot the piece
  extends toward Unity -X.
- Walls and props: pivot at the centre of the base. Put a wall module every 2 m; its thickness is centred on the line.
- Floors: pivot on the walked surface. A floor at y = 0 and a wall at y = 0 meet.
- Use `PrefabUtility.InstantiatePrefab` in an editor step, after the scene is open. Keep positions on the grid.

## Scene settings that go with the assets

- Draw calls: SRP Batcher on (the default). Static batching for static kits, or the GPU Resident Drawer with
  Forward+; never both. A phone game keeps the one renderer forge-mobile sets.
- Light: bake Adaptive Probe Volumes or lightmaps for static scenery when the style guide asks; a bake needs a
  `--render` step.
- LOD cross-fade: enable it in the URP asset, then set the LOD Group's fade mode in a step.
- Decals (stains, markings): the URP Decal renderer feature; Screen Space on a phone.
