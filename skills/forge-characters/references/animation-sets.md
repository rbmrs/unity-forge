# Animation sets: slots by genre and tier

`python3 tools/characters.py sets --genre <genre> --tier m|s|f` prints the list for one game (`--json` for a tool).
A **slot** is a job in the game ("run", "hit"), not a clip: the same slot takes `Jog_Fwd_Loop` from one pack and
`Run` from another. The table in `tools/characters.py` (`SLOTS`, `GENRES`) is the source; this page explains it.

## Tiers

| Tier | Means | Clips |
|---|---|---|
| **m** | minimum playable: the game can be played start to end | 7 to 11 |
| **s** | standard: what a small finished game ships | 16 to 25 |
| **f** | full: a game where animation is the point | the pack's whole range |

Each tier holds the one before it. A tier m slot with no clip stops `add`: name a clip (`--slot hit=Stagger`), add a
pack that has one (`--animations`), or leave the slot out on purpose (`--without hit`).

## The minimum, in every genre but first person arms

Top-down and casual games leave the three jump slots for tier s: their minimum is idle, walk, run, attack, hit and
death, plus what the genre adds.

| Slot | Loop | Parameter | Usual length | Wiring |
|---|---|---|---|---|
| `idle` | loop | `Speed` | 2 to 6 s | blend tree child at 0 |
| `walk`, `run` | loop | `Speed` | one gait cycle, 0.5 to 1.2 s | blend tree children at their measured m/s |
| `jump_start` | once | `Jump` | 0.2 to 0.5 s | trigger; skips its wind-up, takes the profile's `jumpStart` seconds |
| `jump_air` | loop | `Grounded` | 0.5 to 1 s | plays while `Grounded` is false |
| `jump_land` | once | `Grounded` | 0.2 to 0.6 s | when `Grounded` turns true; leaves at once when moving |
| `attack` | once | `Attack` | 0.4 to 1.2 s | trigger from Any State, back by exit time |
| `hit` | once | `Hit` | 0.3 to 0.8 s | trigger from Any State; a new hit starts it again |
| `death` | once | `Dead` | 1 to 3 s | bool; holds its last pose; `Dead = false` stands up |

## What each genre adds

The blend times are each genre's feel, but never shorter than gate C21's minimum for the default clips' poses (the
largest gap a blend crosses / 6 m/s, times 1.2 for Unity's uneven blend): `sets --json` prints each profile.

| Genre | Tier m adds | Tier s adds | Rig | Feel of the timings |
|---|---|---|---|---|
| `third-person` | nothing | sprint, roll, a 3-hit combo on the upper-body layer, a second hit, 4-way hits, stagger, a second death, interact, pick up, crouch, 4- and 8-way strafes, turns | humanoid | weighty: one-shots and crouch 0.15 s in, 0.2 s out; jump 0.13, landing 0.18; upper-body actions 0.15 in, 0.28 out |
| `platformer` | nothing | sprint, fall, double jump, dash, wall slide, ledge hang, crouch, victory | humanoid | snappy where the poses allow: hits 0.05, landing out 0.09, death 0.08; crouch, roll, jump and landing at their minimum (0.12 to 0.18 s: gate C21) |
| `top-down` | `roll` (the dodge); no jump | the jump, sprint, 4- and 8-way strafes (to the aim), shoot, reload and draw on the upper-body layer, a second attack and hit, interact, pick up, a second death | humanoid | quick: hits 0.06; one-shots 0.15; jump 0.13, landing 0.18; shoot, reload, draw 0.15 in, 0.28 out |
| `fps` | its own list: idle, walk, run, jump, `attack` (fire), reload, draw, holster | aim down sights, empty reload, melee, inspect (all full body: the arms are the whole rig, no layer) | generic | quick: hits 0.05, landing out 0.1; actions 0.15 in, 0.14 out; jump 0.13, landing 0.18 |
| `casual` | `victory`, `defeat` (optional); no jump | the jump, two emotes, interact, sit, sprint | humanoid | soft: 0.15 in, 0.2 out; jump 0.13, landing 0.18 |

**Optional at tier m:** casual's `defeat` never stops `add` (the default pack has none: the round ends on victory,
or name a clip). Every slot of tier s and f is optional: missing, it is built (below), mirrored, or left out with a note.

A platformer's own moves (double jump, wall slide, ledge grab) sit at tier s although the genre lives on them: few
packs have them, and a tier m slot without a clip stops `add`. Plan them in the design doc from the start.

The timings are the spec's `"profile"` (seconds, every transition a fixed duration). They are starting points: change
them in the spec when the person says stiff, floaty or mushy (forge-game, "Feel words"), then `build`.

## How a slot is wired

| `wire` | The builder makes | The game calls |
|---|---|---|
| `locomotion` | a child of the Locomotion tree, forward, at the clip's measured speed | `CharacterAnimator.Move(speed, dt)` |
| `strafe` | a child of the Locomotion tree, now Freeform Directional 2D on `MoveX`, `MoveZ`, at the clip's measured velocity; a `_right` slot with no clip is its `_left` one mirrored | `Move(velocity, dt)` |
| `crouch` | a child of the `Crouch` tree (1D on `Speed`), played while `Crouch` is true | `Crouch = true` |
| `turn` | a one-shot from a standing Locomotion on `TurnLeft` / `TurnRight`; its root rotation goes to the motor | `TurnInPlace(degrees)`, `TakeTurn()` |
| `jump_start`, `jump_air`, `jump_land` | the three jump states | `Jump()`, `SetGrounded(grounded, verticalSpeed)` |
| `trigger` | a one-shot state from Any State, with a trigger named after the slot (`roll` is `Roll`) | `Attack()`, `Hit()`, `HitFrom(p)`, `Trigger("Roll")` |
| `action` | a one-shot on the upper-body layer (the spec's `"layers"`: an AvatarMask without the legs, an Empty state); the attacks on one parameter chain into a combo | `Attack()` (again in the combo window), `Trigger("Shoot")` |
| `hold` | a state that plays while a bool is true (`victory` is `Victory`) | `Hold("Victory", true)` |
| `death` | a state that holds its end while `Dead` is true; several deaths share `Dead`, `DeathIndex` picks | `Dead = true` |
| `later` | nothing yet | — |

**`later` slots** are listed so the design doc and the pack choice are right from the start: a fall a rise / fall
split of the air state; starts, stops, aim offsets, ladders and the platformer's own moves their own logic. Build
that part in the game's own controller layer or sub-state by an editor step, from the clips the spec imported.

**Every child starts on the same foot.** Each child of a tree gets the cycle offset that lands its left foot when the
walk's lands (from the measured footsteps; the report shows `offset`). Built loops are cut to start there already.

## Rules for every clip

- **In place.** The motor moves the body. A locomotion clip that carries the hips away fails the "in place" check;
  a roll, dash or attack that does gets a warning (the body leaves its collider, then snaps back). Mixamo: tick *In
  Place*. A pack with both kinds: take the in-place files (UAL: not the `_RM` file).
- **Loops close.** The report warns when a loop's last and first frame are more than 2 cm apart.
- **One body direction.** Clips are turned to the body's own facing at import (`"orientation": "body"`), so packs
  authored facing different ways agree. Set a slot to `"original"` when a one-shot comes out turned.
- **Measured, not named.** A pack's "jog" may be a 6 m/s run. The threshold is what the feet say.
- **Start on the same foot.** Children of one blend tree must share phase, or the blend limps. The footstep times
  in the report show it: walk and run should land their first foot at about the same share of the cycle.

## The default pack's clips

Universal Animation Library, Standard (`ual1`, 43 clips, all in place) fills these slots:

| Slot | Clip | Slot | Clip |
|---|---|---|---|
| idle | `Idle_Loop` | attack | `Sword_Attack` (else `Punch_Jab`) |
| walk | `Walk_Loop` | attack_2 / attack_3 | `Punch_Cross` / `Punch_Jab` |
| run | `Jog_Fwd_Loop` | hit / hit_2 | `Hit_Chest` / `Hit_Head` |
| sprint | `Sprint_Loop` | death | `Death01` |
| jump_start / air / land | `Jump_Start` / `Jump_Loop` / `Jump_Land` | roll | `Roll` |
| interact / pickup | `Interact` / `PickUp_Table` | victory / sit | `Dance_Loop` / `Sitting_Idle_Loop` |
| shoot / reload | `Pistol_Shoot` / `Pistol_Reload` | crouch | `Crouch_Idle_Loop`, `Crouch_Fwd_Loop` |

It has no strafes, turns, starts or stops, no second death, no hits from the side or back, and no `defeat`. Its
combo at tier s is `Punch_Jab`, `Punch_Cross`, `Punch_Jab` (one weapon); the sword is an override
(`override --name Sword --slot attack=Sword_Attack`). Ground speeds, m/s, measured on 2026-12-17 (Unity: the
character build; Blender: `characters.py measure --character <body>`). The same clip is faster on longer legs:

| Body | Walk_Loop | Jog_Fwd_Loop | Sprint_Loop |
|---|---|---|---|
| the UAL's own mannequin (1.83 m), Blender | 0.98 | 5.90 | 8.90 |
| UBC male (1.82 m), Unity / Blender | 1.014 / 1.021 | 6.015 / 6.097 | - / 9.28 |
| UBC female (1.78 m), Unity / Blender | 0.989 / 0.987 | 5.643 / none (no contact found) | - / 9.06 |
| UBC female, Unity through the Animator, turned straight (the build's numbers since the heading fix) | 0.972 | 5.817 | 8.780 |

Unity and Blender use the same rule but not the same skeleton reading: on one body they differ by up to 1.3 %, and
Blender's contact search can miss a gait that Unity measures. The blend tree takes Unity's number, measured on the
game's own body.

A pack with no table gets its clips by name: `idle`, `walk`, `run`, `jog`, `gallop` or `trot` (else a `sprint`
nothing else took), `jump_start` or `jump_up`, `jump_loop` or `fall`, `land`, `jump_down` or `jump_end`, `attack`
(or a bite, claw, slash ...), `hit` or `hurt`, `death` or `die` and so on, the shortest name first. Read the slot
table `add` prints and correct it with `--slot`.

## Built in Blender: what the default pack lacks

`add` builds these from the pack's own clips with `tools/blender/char_adapt.py` (the recipes are `PACKS['ual1']
['build']` in `tools/characters.py`), once per machine, and takes only the ones the slots need. Each is compared with
its source (references/gates.md, "Gating built clips"); measured on 2026-12-17 (Blender, the UAL mannequin):

| Slot | Built clip | Recipe | Measured | Against its source |
|---|---|---|---|---|
| walk_back | `Walk_Back_Loop` | Walk_Loop played backward, aligned on the left foot, foot lock | 0.98 m/s back, slide 0.09 cm | Walk_Loop slides 4.61 cm; inherits C10a |
| walk_fwd_left, walk_back_left | `Walk_Fwd_Left_Loop`, `Walk_Back_Left_Loop` | legs turned 45° (and -45° of the backward walk) under a body facing forward, foot lock | 0.98 m/s, slide 0.09 cm | the same |
| run_back, run_fwd_left, run_back_left | `Jog_*` | the same from Jog_Fwd_Loop | 5.90 m/s, slide 0.0 cm | Jog_Fwd_Loop slides 0.53 cm |
| run, sprint (only with `--rebuild-gaits`) | `Jog_Fwd_Rebuilt_Loop`, `Sprint_Rebuilt_Loop` | the pack's clip played backward twice (through `Jog_Back_Loop`, `Sprint_Back_Loop`): facing +Z, foot lock; imported as authored | 5.90 and 8.90 m/s forward, slide 0.0 cm | replace the pack's. By default the build turns the pack's run and sprint straight instead (a rotation offset; references/gates.md, "The heading of a forward gait") |
| turn_left | `Turn_Left_90` | Idle_Loop turned 90° in 0.8 s, each foot steps once (IK) | planted drift 0.18 cm | pass |
| hit_back, hit_left | `Hit_Back`, `Hit_Left` | Hit_Chest's body motion turned 180° and 90°, feet by IK | IK miss 1.5 and 1.9 cm | pass |
| walk_left, run_left (only with `--build-side-strafes`) | `Walk_Left_Loop`, `Jog_Left_Loop` | legs turned 90° | as above | a hip twist: reads as a crab step |

The right sides (and turn_right, hit_right) are the left ones mirrored on import (`<clip>_Mirror`). `death_2` is
`death` mirrored: the pack has one death, and a fall turned forward or sideways was rejected (the feet missed their
targets by 31 cm and 3.5 cm, the hips had to be lifted 46 and 64 cm off the floor). **What the strafes are not:** the
diagonals turn the legs under the body, the way a hip twist does; they are not true side steps, and the arms keep their
forward-walk swing. Without side clips, a side move turns the body 45° onto a diagonal (the bridge; the chest keeps
facing ahead). A pack with real strafes is better (`--animations`; references/sources.md).
