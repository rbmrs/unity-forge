# Sources and licences

A character and its clips may ship in a sold game, so only three kinds of licence ever reach one: **CC0**, **CC BY**,
or a **store licence that covers a shipped commercial game**. Never non-commercial, no-derivatives, personal-use,
unstated, or ripped from another game. Every pack is recorded in `assets.manifest.json` and credited in
`Docs/ThirdPartyNotices.md`; `get` and `adopt` write both.

## The table

| Source | Licence | In a sold game | In a public repo | How it reaches the game |
|---|---|---|---|---|
| **Quaternius Universal Animation Library, Standard** (`ual1`) | CC0 1.0 (`License.txt` in the pack) | yes | yes | the first download is a person's (below): `Universal Animation Library[Standard].zip`; `seed ual1 "<zip>"`; then `get` or `add` |
| **Quaternius Universal Base Characters, Standard** (`ubc`) | CC0 1.0 (`License_Standard.txt` in the pack) | yes | yes | the same: `Universal Base Characters[Standard].zip`; `seed ubc "<zip>"` |
| Other Quaternius packs (animals, monsters, robots) | CC0 1.0 | yes | yes | a person downloads; `adopt --source other --licence "CC0 1.0" --public` |
| Kenney, KayKit and other CC0 packs | CC0 1.0 | yes | yes | a person downloads; `adopt ... --public`; most are small rigs: `--rig generic` |
| A model the game builds itself (Blender script, forge-models) | the game's own | yes | yes | no entry needed; `add --character Assets/... --own` |
| **Mixamo** (Adobe) | Adobe's terms: use inside a game, no stand-alone distribution of the files | yes | **no** | a person downloads with their Adobe login (tick *In Place* for locomotion); `adopt --source mixamo` |
| **Unity Asset Store** packs | Asset Store EULA: embed in a game, no other distribution | yes | **no** | a person buys and imports; `adopt Assets/<Pack> --source assetstore` |
| Anything bought or downloaded elsewhere | read it | read it | **no**, unless it says so | `adopt --source other --licence "<its name>"` |
| Non-commercial sets (research mocap, CC BY-NC) | — | **no** | no | never |

**Strafes.** The default pack has no side steps. `add` builds back steps and diagonals from its forward clips (the
legs turned under the body, a hip twist); a side move then turns the body onto a diagonal. A pack with real side
steps (and real diagonals) is better: it plays a true sidestep, the feet do not cross, the arms swing for that gait.
Take one when the game strafes a lot (a lock-on shooter, a twin-stick); `add` uses its clips and builds nothing.

## What the keys hold

| Key | Zip (Standard, free) | Taken by `seed` | Left out |
|---|---|---|---|
| `ual1` | 15 MB: Unity, Unreal-Godot folders, setup pictures | `UAL1_Standard.fbx` (43 takes, in place: idle, walk, jog, sprint, crouch, jump start / loop / land, roll, sword, punches, hits, death, pistol, spells, sit, swim, dance, interact ...) and `License.txt` | the `_RM` root-motion copy, the GLB copies, pictures |
| `ubc` | 122 MB: 2 bodies, 8 hairstyles, per engine | `Superhero_Male_FullBody.fbx`, `Superhero_Female_FullBody.fbx` (the UAL rig, about 1.8 m), the 12 textures they name (Unity's OpenGL normal maps), the second skin texture of each, `License_Standard.txt`; into `ubc-parts/`: the 8 hairstyles and 2 eyebrow sets rigged to the head bone, their textures, the licence (for the dress step) | the hairstyles at the origin, the glTF and Unreal copies |

## Outfits and gear

`add` dresses the default body with an outfit made in Blender (references/outfits.md): no download. With the
Modular Character Outfits pack seeded (`seed mcof "<zip>"`, key `mcof`), fantasy themes wear its modelled parts,
fitted and restyled. CC0 packs, read 2026-12 (none is fetched by the kit; a person downloads):

| Pack | Licence | Fits the UBC rig | Notes |
|---|---|---|---|
| **Quaternius Modular Character Outfits, Fantasy** (quaternius.com/packs/modularcharacteroutfitsfantasy.html, itch.io: quaternius.itch.io/modular-character-outfits-fantasy) | CC0 1.0 | yes: made for the Universal Base Characters, Humanoid rig, UAL compatible | **taken by the kit (key `mcof`)**. The Standard zip (v2.0, about 280 MB) holds 2 of the 12 outfits: ranger and peasant, male and female, 26 parts (FBX for Unity, glTF), one texture set each (base colour, 2 more colourways, normal, ORM), on the slimmer "Regular" body (not in the UBC Standard zip): the dress step moves each part to the Superhero body. `seed` takes the current FBX parts and the textures (its Legacy folder is left out). Fantasy only |
| Quaternius Universal Base Characters, Source | paid | yes | 20 hairstyles (the Standard zip has 8) and the skin and eye shaders |
| KayKit (Kay Lousberg) character packs | CC0 1.0 | no: their own small rigs | chunky stylised bodies with their own clips; `adopt ... --rig generic` or their own Humanoid mapping |
| Kenney character packs | CC0 1.0 | no | blocky low-poly figures; downloads behind a donation page |

## What the tool knows by key

`packs` lists the keys. A key is a pack whose licence the kit has read (CC0), with the files to take and a clip for
each slot. `get <game> --used-for "<role>" <key>` copies the model (or `key:<model>` for another model of the pack),
the textures that model names, and the licence file into `Assets/ThirdParty/<Author>/<Pack>/`, and writes:

- the manifest entry, in the shape every unity-forge tool uses (`name`, `source`, `url`, `author`, `licence`,
  `licence_url`, `store`, `version`, `files`, `used_for`, `changes`) plus `kind` (`character` or `animation`),
  `rig` (`humanoid` or `generic`), `clips` (how many takes the files hold) and `redistribution` (`public`);
- the notice: author, page, licence with its link, files, role, changes.

Keep both true: when you drop a character, remove its entry, its notice and its files with their `.meta` together.

## Why a person downloads

- No source in the table serves its packs from a plain link. Quaternius' pages hand the download to a
  pay-what-you-want page on itch.io; older packs sit in shared drive folders; Kenney's pages ask for a donation and
  then issue a signed link, and the site's `robots.txt` forbids AI agents. So the first copy of a pack on a machine
  is a browser download. **Never script such a page, never use a login, never fetch the same pack from a mirror you
  did not check.**
- **How the first download happens.** `packs` prints each key's itch.io page and the zip's name. Either the person
  opens the page, clicks *Download Now*, enters 0 (the free option) or a price, and saves the Standard zip; or, when
  the person says yes, you do the same clicks in the person's own browser through a browser tool, never in a script. The
  zip lands in the person's downloads folder, or wherever they keep packs (for example `~/.cache/unity-forge/inbox/`).
  Then `seed <key> "<zip>"`, once per machine. The zip stays where it is.
- `seed <key> <zip or folder>` reads the zip in place and copies only data into the cache: the key's models, the
  images those models name, its extra textures and the licence text, each under its own name. When a zip holds one
  copy per engine it takes Unity's, else the one made for no engine. Nothing is unpacked as it is, and nothing from a
  download is ever run. Folder names with brackets and spaces are fine. A pack with no licence text is refused. The
  cache (`~/.cache/unity-forge/characters`, or under `UNITY_FORGE_CACHE`) keeps a hash of every file and `get` checks it.
- After that, every game on the machine gets the pack from the cache in under a second.

## The private-only rule

Mixamo's and the Asset Store's terms let the files ship inside a built game and forbid handing the files out on
their own. A public repo hands them out. So:

- `adopt` records such a pack with `redistribution: private-only`, and the notice says so. A manifest entry is one
  name, author, source, licence and redistribution: a pack under another licence gets its own entry and its own
  notice, even with the same name, and a file already recorded under another licence stops `adopt`.
- `adopt` refuses when the game's `origin` is a **public** GitHub repo. So do `add` and `build` once the manifest
  holds a private-only pack. `add` also refuses a file under `Assets/` that no entry covers (an Asset Store import
  you never adopted): `adopt Assets/<Pack> --source assetstore --licence "..."` first. Only the game's own models
  pass without an entry, with `--own`.
- `check <game>` before every push: exit 1 while the remote is public and a private-only pack is recorded, or git
  tracks a file of one. It asks `gh` when it is signed in, else GitHub itself without signing in (a public repo
  answers, a private one does not). A remote that is not on GitHub cannot be checked and is refused too.
- No remote yet is fine: keep the repo private when you create it (forge-game's `new-game` makes private repos).
- `--public` on `adopt` says the licence allows a public repo. Use it only for CC0 or CC BY, after reading the
  licence text in the pack. The tool cannot read a licence for you; it records what you say.
- Store licences count seats: before a second person works with an Asset Store pack, read what its licence says.

## Choosing

1. Tier and slots first (`sets`). A pack that lacks a tier m slot costs more than it saves.
2. CC0 before anything else: it keeps the repo free to be public later.
3. One animation library for every humanoid in the game: clips retarget to any Humanoid body, and the game's
   characters then move as one family.
4. A creature or a robot comes with its own clips (Generic): take body and clips from one pack.
5. Before a pack enters the game, `measure` and `gate` it (references/gates.md); `sheet` shows it.
