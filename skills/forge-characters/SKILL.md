---
name: forge-characters
description: 'Bring an animated, playable character into a unity-forge Unity game with tools/characters.py: list the animation slots a genre needs, take a CC0 pack (or record one the person downloaded), build the clips it lacks in Blender (strafes, turns, directional hits, loops cut from mocap), import it as a Humanoid or Generic rig, build the Animator Controller (8-way 2D tree, crouch, upper-body layer with a combo, reactions) with thresholds measured from the clips, override controllers per weapon, dress the base body for the game''s style (outfit, hair, a held prop on a hand socket), restyle it to the game''s art style, check strips of poses, and check the repo before a push. Use whenever a Unity game needs a player, enemy, NPC or creature that moves: writing the animation list in the design doc, adding or replacing a character or a clip, fixing foot sliding, a T-pose or a broken Animator.'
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
python3 "$C" add <game> --genre <g> --tier m|s [--name Player] [--class hero|npc|crowd] [--color <material>=#RRGGBB] [--restyle <file.json>] [--strict]
        [--outfit auto|<theme>|none] [--weapon auto|<kind>|none] [--style <id>]   # dressed by default, from the art style
python3 "$C" dress <game> [--name Player] [--outfit <theme>] [--weapon <kind>]   # the outfit add would give, pictured in Blender
python3 "$C" build <game> [--character <Name>]       # run Unity again after you edit a spec
python3 "$C" override <game> --name Sword --slot attack=Sword_Attack [--prefab]   # an override controller (a weapon)
python3 "$C" adapt <files> --recipe <recipes.json> --out <folder> [--character <file>] [--prefix p] [--fps 30]   # Blender: build or fix clips
python3 "$C" gate-unity <game> [--character <Name>] [--class hero|npc|crowd] [--platform pc|mobile]   # the Unity gates as the game is; exit 1 on a fail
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
game: sprint, 4- and 8-way strafes, crouch, roll, turns in place, a combo on the upper-body layer (shooters: shoot,
reload, draw there), 4-way hits, stagger, two deaths, interact, pick up, as the genre needs. **f** is a full one. A
slot marked `later` is for planning and for choosing a pack: the builder does not connect it
(references/animation-sets.md).

A missing tier m slot stops `add`; a genre may mark one optional (casual `defeat`: the default pack has none). Any
other slot a pack lacks is built in Blender when the pack has a recipe for it, mirrored from its left side
(`walk_right` from `walk_left`), or left out with a note: the bridge ignores calls for what the set lacks.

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
3. builds what the packs lack and have a recipe for, in Blender, once per machine (cache
   `~/.cache/unity-forge/characters/<key>-built/`, used even without Blender): the default pack gets back steps,
   the four diagonals, a 90° turn, hits from the back and the side. Each built clip is compared with its source
   (below): one that is worse beyond the stated margins is not used. They go to `Assets/ThirdParty/.../Adapted/`, CC0
   like the pack, a few hundred kB each. A side move with no side strafe turns the body 45° onto a diagonal (the
   chest keeps facing ahead); `--build-side-strafes` builds 90° hip-twist strafes instead (they read as a crab step);
4. runs Unity once: import settings (Humanoid or Generic, only the clips the slots use, loop and in-place flags),
   each moving clip's **ground velocity measured on this body**, footsteps, hit windows and contacts, the Animator
   Controller (layers, masks), the prefab with the `CharacterAnimator` bridge, overrides, checks, and the strips.

- **Dressed, never a mannequin.** A pack's base body gets an outfit of the theme the design doc and the art style
  call (soldier, frontier, steampunk, knight, mage, hero, noir, street, survivor, martial, explorer, casual), the
  style's colours (muted for a noir or sombre mood), a hairstyle, and a held prop that comes to the hand to strike (a
  pistol rests in a holster, a sword or staff on the back, a tool on the belt); fantasy themes wear the modelled parts
  of Quaternius' outfit pack when it is seeded (`seed mcof`), varied by a seed of the
  game's and the character's names (two games never get the same hero). The attack plays what the hands hold: empty hands jab, a sword swings, a pistol fires. `--outfit`,
  `--weapon` choose; `--outfit none` leaves the bare body, which gate C27 fails. Details: references/outfits.md.
- `--no-build` skips the Blender step (the slots stay empty).
- The default body is one of the UBC bodies, chosen by the game's slug, so two games do not start alike. Another
  body or pack: `--character <key, key:<model> or Assets/...fbx>`, `--animations <key or Assets/...> ...`. A slot's
  clip: `--slot attack=Punch_Jab`. A slot left out on purpose: `--without roll`. A missing tier m slot stops the command.
- The spec is the source of truth. Edit it (a clip, an event, the restyle), then run `build`. Never hand-edit the
  controller, the prefab or a `.meta`: `build` writes them again.
- Several characters may share one model or clip file: a file's import settings come from every spec that uses it.
  A character's own size is `"height"` in its spec (the prefab is scaled), never the file's scale.

## 4. Read the report, then look

- **Thresholds equal measured speeds.** The table shows each locomotion clip's m/s and the blend tree threshold read
  back from the saved controller; with strafes, each child's 2D place equals its measured velocity and "strafe
  directions" says each goes the way its name says. Move the body at those speeds
  (`CharacterAnimator.SpeedOf("run")`) and the feet hold the ground. A pack's "jog" can be a 5 m/s run: trust the
  number, not the clip's name.
- **Every check must say ok and every gate PASS**: avatar, clips, fixed-duration transitions, materials, no console
  errors, then the Unity gates C2 to C4 and C13 to C30 (references/gates.md): speeds against thresholds, directions,
  import settings, footstep feet and timing, event receivers, transition pops and foot slide with the Animator
  stepped, the outfit (bare skin, poke-through) and the held prop. A failed row names its fix. A failed gate marked
  [P] (a proposed threshold) is a WARN in `add` and `build`, which go on (`--strict` stops them); a fixed one stops
  them. Never loosen a check or a gate to pass.
- **After any change to a character** (a hand edit of the controller, an import setting, the prefab, a merge),
  run `gate-unity <game>`: the same gates on the game as it is, building nothing (it may bring the kit-owned tool
  files up to the kit's, as `build` does). It exits 1 on any FAIL, [P] or not.
- **The budget class** (`--class hero|npc|crowd`) goes in the spec and sets gates C2 to C4. A mobile game gets a
  lighter copy of a pack's body, built in Blender (fingers merged into the hands, decimated to the class's budget);
  `--full-body` keeps the pack's.
- **Open every strip** (the report lists them) and `<Name>_turnaround.png` (the idle pose from 8 sides: does the
  outfit read as the game's style, is the prop in the hand?): `<Name>_strip.png` (base layer states), `<Name>_strip_move.png`
  (each direction of the 2D tree), `<Name>_strip_upperbody.png` (each action played while walking). One column per
  state, three moments each, reached by stepping the real Animator through its parameters. Look for: a T-pose or
  the same pose in every row (not animated), a body facing away from the camera (it must face +Z, strafes and
  turns too), feet under the ground, an attack that reads as the wrong action, legs that stop walking under an
  upper-body action.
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
- The motor talks to `CharacterAnimator` only, and **moves the body by what `Move` returns**: animation drives
  movement (0 while an action plays, `IsActing`; held input cancels the action in its recovery, `CanCancel`,
  `CancelAction()`, `ActionRecovered`; `TurnThenMove(wanted, dt, out yaw)` turns before it travels; `moveWhileActing`
  is the opt-out; on the ground `Move` returns the speed the legs show, so a start speeds up and a stop slows down
  with the pose and the motor needs no ramp of its own, `travelWithThePose`; gate C30). `Move(speed, dt)` or `Move(velocity, dt)` (strafes: the body faces
  one way, moves another), `SetGrounded(grounded, verticalSpeed)`, `Jump()`, `Crouch = true`, `TurnInPlace(degrees)` (the
  body turns that far: one clip scaled, or several for a 180) then `body.Rotate(0, TakeTurn(), 0)` every frame, `Attack()` (a combo: again inside `ComboOpen`), `Hit()` or
  `HitFrom(attacker)`, `Dead = true` (a random death), `Trigger("Roll")`, `Hold("Victory", true)`; events
  `Footstep`, `AnimEvent` (`HitStart`, `Contact`, `HitEnd`, `ComboOpen`, `ComboClose`), and `HitActive`. An action
  plays on the whole body while the body stands (a synced layer) and on the upper body while it moves. The
  parameter contract is the same in every genre (references/unity-wiring.md, with a sample motor). Triggers never
  fire late: the bridge drops any trigger the Animator does not take on its next update (in the air, during an
  attack, outside a combo window), ignores them while dead and clears them on death. A reaction or a death sends the
  upper-body layer back to Empty. An input buffer, if the game wants one, lives in the motor.
- **Held props.** `CharacterGear` on the prefab: `Hold(prefab)`, `Drop()`, `Socket(CharacterGear.RightHand)`; swap
  the controller with what is held (`override`). Damage from a held weapon still comes from `AnimEvent`.
- The PlayMode gate `Assets/Tests/PlayMode/Characters/` drives every character prefab through the bridge: run
  `python3 Scripts/forge.py test --platform PlayMode` after `add` or `build`, and before a commit that touches a
  character.
- Movement code is the game's: write the motor for its genre and feel. Deal damage from `AnimEvent` (`Contact`, or
  while `HitActive`), not from a timer: the build measures each attack's window from its fastest hand or foot. A
  spec event of the same name (`"events": [{"name": "Contact", "time": 0.45}]`) wins over the measured one.
- **Override controllers.** One controller per character; a weapon (or another character on the same rig) is an
  `AnimatorOverrideController` of it: `override <game> --name Sword --slot attack=Sword_Attack --prefab`. The game
  swaps with `UseController(...)`. A replaced locomotion clip must measure the speed it replaces (within 5 %).
- Footsteps go to **forge-sound**: play a step sound on `Footstep`.

## 7. Adapting clips in Blender

`adapt` runs `tools/blender/char_adapt.py` on recipes (a JSON list), one FBX per clip (the armature with a one-triangle-
per-bone skin that keeps the bind pose), then compares each output with its source (references/gates.md, "Gating
built clips"): a gate both fail is "inherited"; a gate only the output fails, a number worse than the source's beyond
its margin, feet that miss their IK targets by more than 3 cm, or hips lifted more than 10 cm off the floor is
"worse" (exit 1). Built loops get a foot lock (the planted balls held on the ground's line). Ops: `loop` (cut one exact gait cycle at the same foot's mid-stance from raw
mocap, seam closed; `"inplace": true`), `inplace` (keep the speed, lose the travel), `reverse` (a backpedal),
`strafe` (`yaw` 90 or 45: the legs turn, the body keeps facing forward), `turn` (90° in place, feet planted by IK),
`redirect` (a hit from the side or back, feet by IK; a fall turned another way failed: rejected), `copy`.
`"align": "<clip>"` starts a loop on the same foot. Read the table, then the sheet of the outputs. Mixamo and other
private-only clips may be adapted for a private game only: the output inherits the source's licence.

## 8. Non-human rigs

`--rig generic` for a creature, a robot, arms, anything Unity cannot map to a human (fewer than 15 human bones).
Clips then play only on the skeleton they were made for; no mirror, no mask (layer actions play full body), no
built clips. Name the feet when they are not called foot, paw, hoof,
toe or ankle (`--feet`), and the root bone if the rig has one (`--root`). A rig with no feet (wheels, a drone, first
person arms) cannot be measured: give each speed (`--speed walk=2.5`).

## 9. Ask

The person judges how it moves. When you report a character, name the slots you are least sure of, give the strip's
path, and ask about weight, speed and the jump in a play round, with the feel intent in the question.
