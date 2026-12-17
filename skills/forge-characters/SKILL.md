---
name: forge-characters
description: 'Bring an animated, playable character into a unity-forge Unity game with tools/characters.py: list the animation slots a genre needs, take a CC0 pack (or record one the person downloaded), import it as a Humanoid or Generic rig, build the Animator Controller with blend thresholds measured from the clips, restyle it to the game''s art style, check a strip of poses, and check the repo before a push. Use whenever a Unity game needs a player, enemy, NPC or creature that moves: writing the animation list in the design doc, adding or replacing a character or a clip, fixing foot sliding, a T-pose or a broken Animator.'
---

# Characters (Unity)

Every character is rigged, animated and wired by the same steps, whatever the game. You cannot watch a clip play: lean
on what is measured (speeds, footsteps, checks) and on the strip of poses, and ask the person about feel. Commit as
the **forge-game** skill says.

```
C="${CLAUDE_PLUGIN_ROOT}/tools/characters.py"
python3 "$C" sets --genre third-person|platformer|top-down|fps|casual --tier m|s|f   # the animation slots
python3 "$C" packs                                   # CC0 packs by key, and which are on this machine
python3 "$C" seed <key> <zip or folder>              # a pack the person downloaded, into the cache, once per machine
python3 "$C" add <game> --genre <g> --tier m [--name Player] [--color <material>=#RRGGBB] [--restyle <file.json>]
python3 "$C" build <game> [--character <Name>]       # run Unity again after you edit a spec
python3 "$C" check <game>                            # before EVERY push: exit 1 if a private-only pack would go public
python3 "$C" get <game> --used-for "<role>" <key>... # only the pack: files, manifest, credits
python3 "$C" adopt <game> <path> --source mixamo|assetstore|other --licence "<text>"   # a pack that is not CC0 by key
python3 "$C" measure <files or folder>               # Blender: each clip's kind, frames, ground speed, contacts, slide
python3 "$C" gate <files> --class hero|npc|crowd --platform pc|mobile   # gates C1 to C12; exit 1 fail, 2 bad input
python3 "$C" sheet <files> --out <png> [--clips a,b] # turnaround, then a side row and a feet row per clip
```

`<game>` is the game folder or its slug. On Windows write `python` for `python3`. Every step prints its time.
`measure`, `gate` and `sheet` take several files or a folder, and `--rig`, `--character <file>` (the body, when the
files hold clips only), `--height`, `--clips`, `--loop`, `--oneshot`. Only `gate` takes `--fps`, `--slide-cm`
(2 by default; a far or top-down camera may use 4), `--height-range` and `--a-pose`. Exit 2 means the script could
not run (bad input, a crash): it is not a failed gate.

## 1. List the slots first

`sets` prints the slots for the game's genre and tier: copy the list into the design doc's art direction before you
choose a pack. Tier **m** is the minimum that plays (idle, walk, run, jump start / air / land, one attack, one hit,
one death, plus what the genre adds; top-down and casual games leave the jump for tier s). **s** is a standard
game, **f** a full one. A slot marked `later` is for planning and for choosing a pack: the v1 builder does not
connect it (references/animation-sets.md).

Every clip is **in place** and locomotion clips loop: the game's motor moves the body, the Animator only poses it.

## 2. Choose the source

- **CC0 first.** The default is Quaternius' Universal Base Characters (`ubc`, the body) with the Universal Animation
  Library (`ual1`, 43 clips). Both may ship in a sold game and sit in a public repo.
- Their source has no plain download link, and other libraries forbid agents: the **first download on a machine is
  the person's**, on itch.io (pay what you want; 0 is the free option), or yours in the person's own browser with
  their consent. `packs` gives the page and the zip's name; `seed <key> "<zip>"` then fills the cache
  (`~/.cache/unity-forge/characters`, moved by `UNITY_FORGE_CACHE`) for every game on the machine. Never script a
  download page, a login or a mirror.
- **Anything else** (Mixamo, Asset Store, a pack the person bought) goes through `adopt`: it is recorded as
  `redistribution: private-only`, and `adopt`, `add` and `build` refuse while the game's GitHub repo is public.
  `--public` is only for a licence you read that allows a public repo (CC0, CC BY). Each licence keeps its own
  manifest entry and notice.
- **`add` refuses a file under `Assets/` that no manifest entry covers** (`--character` or `--animations
  Assets/...`): its licence is unknown, so `adopt` it first. A model the game made itself (a Blender script in this
  repo) passes with `--own`. Never use `--own` for a download.
- **Run `check <game>` before every push.** It fails while the GitHub remote is public and the manifest records a
  private-only pack, or git tracks one of its files.
- Never non-commercial, no-derivatives, unstated, or ripped from a game. Details: references/sources.md.
- **Gate a pack before it enters the game** (references/gates.md): `gate` prints PASS, FAIL and SKIP rows with notes,
  and `measure` gives the numbers. A hand-keyed pack can fail a foot gate and still look right at game distance:
  when a foot gate fails, look at the feet row of the `sheet` first, then decide. Never loosen a gate to pass.

## 3. One command

`add <game> --genre <g> --tier m` does the rest, from nothing to a prefab:

1. copies the packs from the cache into `Assets/ThirdParty/<Author>/<Pack>/` with their licence file, and writes
   `assets.manifest.json` and `Docs/ThirdPartyNotices.md` (kind, rig, clips, redistribution);
2. writes the spec `Assets/Characters/<Name>/<Name>.character.json`: rig, model, the clip of each slot, restyle;
3. runs Unity once: import settings (Humanoid or Generic, only the clips the slots use, loop and in-place flags),
   each locomotion clip's **ground speed measured on this body**, footstep events, the Animator Controller, the
   prefab with the `CharacterAnimator` bridge, checks, and the strip.

- The default body is one of the UBC bodies, chosen by the game's slug, so two games do not start alike. Another
  body or pack: `--character <key, key:<model> or Assets/...fbx>`, `--animations <key or Assets/...> ...`. A slot's
  clip: `--slot attack=Punch_Jab`. A slot left out on purpose: `--without roll`. A missing tier m slot stops the command.
- The spec is the source of truth. Edit it (a clip, an event, the restyle), then run `build`. Never hand-edit the
  controller, the prefab or a `.meta`: `build` writes them again.
- Several characters may share one model or clip file: a file's import settings come from every spec that uses it.
  A character's own size is `"height"` in its spec (the prefab is scaled), never the file's scale.

## 4. Read the report, then look

- **Thresholds equal measured speeds.** The table shows each locomotion clip's m/s and the blend tree threshold read
  back from the saved controller. Move the body at those speeds (`CharacterAnimator.SpeedOf("run")`) and the feet
  hold the ground. A pack's "jog" can be a 5 m/s run: trust the number, not the clip's name.
- **Every check must say ok**: avatar, clips, in place, fixed-duration transitions, footstep events, materials, no
  console errors. A failed check names its fix. Never loosen a check to pass.
- **Open `Logs/characters/<Name>_strip.png`.** One column per state, three moments each, reached by stepping the
  real Animator through its parameters. Look for: a T-pose or the same pose in every row (not animated), a body
  facing away from the camera (it must face +Z), feet under the ground, an attack that reads as the wrong action.
- You cannot judge timing or weight from stills. Never write that a motion "looks smooth".

## 5. Bring it to the art style

A character left as it came breaks the style. After `Docs/ArtStyle.md` exists (forge-game), set `"restyle"` in the
spec from the guide's palette and Unity recipe, then `build`:

- `"shader"`: the style's shader for every material (default `Universal Render Pipeline/Lit`; a toon or outline
  shader of the game by its name).
- `"materials"`: the override table. Each row matches a material by name (`*` and `?` allowed) and sets `color`,
  `smoothness`, `metallic`, `emission`, `baseMap` (a texture in the project, or `none`), a `shader` of its own, and
  any other property by name (`floats`, `colors`). The report lists the material names.
- Two games never share a look: take each game's colours from its own guide. `add` warns while `"materials"` is
  empty. UBC bodies carry a second skin texture beside the first (`T_Superhero_*_Ligh*.png`): a `baseMap` row swaps
  it in. Check the strip again after.

- `add` and `build` mark the textures a model uses as normal maps as normal maps, and report it.

## 6. Into the game

- Put `Assets/Characters/<Name>/<Name>.prefab` under the object that moves (the one with the motor and collider).
  `build` writes the prefab again: keep the game's own components on the parent or on a prefab variant.
- The motor talks to `CharacterAnimator` only: `Move(speed, dt)`, `SetGrounded(grounded, verticalSpeed)`, `Jump()`,
  `Attack()`, `Hit()`, `Dead = true`, `Trigger("Roll")`, `Hold("Victory", true)`; events `Footstep`, `AnimEvent`.
  The parameter contract is the same in every genre (references/unity-wiring.md, with a sample motor). Triggers
  never fire late: the bridge ignores them while dead, clears them on death, and drops a `Jump` the Animator does not
  take at once (in the air, during an attack). An input buffer, if the game wants one, lives in the motor.
- The PlayMode gate `Assets/Tests/PlayMode/Characters/` drives every character prefab through the bridge: run
  `python3 Scripts/forge.py test --platform PlayMode` after `add` or `build`, and before a commit that touches a
  character.
- Movement code is the game's: write the motor for its genre and feel. Give each attack a `Hit` event in the spec
  (`"events": [{"name": "Hit", "time": 0.45}]`) and deal damage from `AnimEvent`, not from a timer.
- Footsteps go to **forge-sound**: play a step sound on `Footstep`.

## 7. Non-human rigs

`--rig generic` for a creature, a robot, arms, anything Unity cannot map to a human (fewer than 15 human bones).
Clips then play only on the skeleton they were made for. Name the feet when they are not called foot, paw, hoof,
toe or ankle (`--feet`), and the root bone if the rig has one (`--root`). A rig with no feet (wheels, a drone, first
person arms) cannot be measured: give each speed (`--speed walk=2.5`).

## 8. Ask

The person judges how it moves. When you report a character, name the slots you are least sure of, give the strip's
path, and ask about weight, speed and the jump in a play round, with the feel intent in the question.
