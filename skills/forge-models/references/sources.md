# Sources

Only **CC0** and **CC BY** ever reach a game, because the game may be sold. v1 fetches from two libraries, both CC0
for everything they hold, both without a key.

| Source | Key | Holds | How `models.py` reads it |
|---|---|---|---|
| Poly Haven | `ph:<slug>` | scanned and modelled props, plants, rocks; tiling textures; HDRIs | `api.polyhaven.com`: `/search`, `/assets`, `/info/<slug>` (triangles, size in mm, author), `/files/<slug>` (URL, size, md5). glTF + JPG maps at 1k or 2k |
| ambientCG | `acg:<Id>` | tiling materials, HDRIs | `ambientcg.com/api/v3/assets`: one zip per resolution, JPG maps |

- Neither API carries a licence field per asset: each library licenses everything at once. `search` and `get` read
  the library's licence page each run (`polyhaven.com/license`, `docs.ambientcg.com/license/`) and stop if it no
  longer names CC0 1.0 alone. `get` also re-reads the asset's own record, never the search listing.
- Requests carry a generic client name (`unity-forge-models/1.0`), as Poly Haven's API terms ask. No key, no login,
  no contact details.
- A download is data: `.gltf`, `.bin`, `.jpg`, `.png`, `.exr`, `.hdr`, or a zip of images. Every file path from a
  listing is checked (no folders above its own, no other file types). Poly Haven files are checked by size and md5.
  Nothing downloaded is run; Blender starts with factory settings and auto-run scripts off.
- The cache is `~/.cache/unity-forge/models` (or `$UNITY_FORGE_CACHE/models`). It keeps each asset's files and the
  library's record of it. A second `get` reads the files from it; `restyle` reads only the cache, with no network,
  and the options `get` ran with (kit, name, class, size, collider) from the sidecar. Delete the folder to fetch again.
- Poly Haven's size is the truth for scale. ambientCG gives no size for most surfaces: `get` assumes 2 m per tile
  and says so; pass `--size-m`.
- ambientCG's own 3D models are photogrammetry without dimensions: not in v1.

## Not in v1

| Source | Licence | Why it is out | What to do |
|---|---|---|---|
| Kenney | CC0 | no API; one zip per pack | the person downloads the pack; record it by hand like a store pack |
| Quaternius | older packs CC0; newer ones a custom licence | no API; licence differs per pack | ask the person; read the pack's licence file |
| Poly Pizza | CC0 or CC BY per model | needs an API key | not fetched; a key in an environment variable is a later version |
| Sketchfab | per model | download needs the person's OAuth login | not fetched |
| Megascans (Fab) | Fab Standard Licence | no public API; Epic login | the person claims and downloads |
| Unity Asset Store | Standard EULA | bought by the person | import the `.unitypackage`; check every material under URP |
| OpenGameArt | mixed, some GPL and BY-SA | no API | take only CC0 and CC BY items |
| AI text-to-3D | per service | dense triangle soup, light baked into colour, torn UVs | a sketch for one background prop at most; never a kit |

A model from any of these still has to end in the same shape (`references/pipeline.md`) and pass the same gates.
v1 has no command that normalises a local file: that is the first thing to add.

## Records

`get` writes one entry per asset in `assets.manifest.json` (`name`, `source`, `url`, `author`, `licence`,
`licence_url`, `store`, `files`, `used_for`, `changes`, plus `kind`, `key`, `tris_lod0`, `dims_m`, `texel_density`,
`gates`) and one section in `Docs/ThirdPartyNotices.md`. A key fetched again updates its entry; with another
`--name` or `--kit` its files (and the `.mat`, `.prefab` and `.meta` Unity made) are moved, not left behind. One
key is one asset in a game. A failed key in a batch does not stop the others, and what finished is recorded. CC0 needs no credit;
the notice is kept anyway, so the game can show where everything came from. Built assets get no entry: their script
in `Art/Scripts/` is their record.
