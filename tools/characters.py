#!/usr/bin/env python3
"""Characters and their animation for a game (forge-characters skill): from nothing to an animated character.

  python characters.py sets --genre third-person|platformer|top-down|fps|casual --tier m|s|f [--json]
  python characters.py packs
  python characters.py seed <key> <zip or folder>
  python characters.py get <game> --used-for "<role>" <key> [<key> ...]
  python characters.py adopt <game> <path> --source mixamo|assetstore|other --licence "<text>" [--name <Pack>]
          [--author <who>] [--url <page>] [--kind character|animation] [--rig humanoid|generic] [--used-for "<role>"] [--public]
  python characters.py add <game> --genre <g> --tier m [--name Player] [--character <key or Assets/...>]
          [--animations <key or Assets/...> ...] [--rig auto|humanoid|generic] [--slot <id>=<clip> ...]
          [--without <id>,<id>] [--color <material>=#RRGGBB ...] [--restyle <file.json>] [--height <metres>]
          [--feet a,b] [--hips x] [--root x]
          [--speed <slot>=<m/s> ...] [--used-for "<role>"] [--own] [--no-strip] [--force] [--update-tools]
          [--outfit auto|<theme>|none] [--weapon auto|<kind>|none] [--style <id>]
  python characters.py dress <game> [--name Player] [--genre <g>] [--outfit ...] [--weapon ...] [--style <id>] [--body <file>]
  python characters.py build <game> [--character <Name>] [--no-strip] [--update-tools]
  python characters.py override <game> --name <Override> --slot <id>=<clip> [...] [--character Player] [--prefab]
          [--animations <key or Assets/...> ...]
  python characters.py adapt <files ...> --recipe <recipes.json> --out <folder> [--character <file>] [--prefix <p>]
  python characters.py gate-unity <game> [--character <Name>] [--class hero|npc|crowd] [--platform pc|mobile]
  python characters.py check <game>
  python characters.py measure <files or a folder ...> [--json <out>] [--rig auto|mixamo|ual|unity|mpfb]
          [--character <file>] [--height <m>] [--clips a,b] [--loop a,b] [--oneshot a,b]
  python characters.py gate <files ...> --class hero|npc|crowd --platform pc|mobile [--fps 30] [--slide-cm 2]
          [--height-range lo,hi] [--a-pose] [--json <out>] [measure's options]
  python characters.py sheet <files ...> --out <png> [--clips a,b] [--frames 6] [--tile 240] [measure's options]

<game> is the game folder, or its slug under $UNITY_FORGE_GAMES (else ~/UnityGames).
sets prints the animation slots a genre needs at a tier: copy them into the design doc before choosing a pack.
packs lists the CC0 packs known by key and whether this machine has them. The cache is ~/.cache/unity-forge/characters
($UNITY_FORGE_CACHE moves ~/.cache/unity-forge). No known source serves these packs from a plain link: a person
downloads a pack once in a browser, and seed copies its models, textures and licence text into the cache.
get copies a cached pack into Assets/ThirdParty/<Author>/<Pack>/ with its licence file, and adds it to
assets.manifest.json and Docs/ThirdPartyNotices.md (kind, rig, clips, redistribution: public).
adopt records a pack that is not CC0 by key (Mixamo, Asset Store, anything else a person downloaded) as
redistribution: private-only, and refuses when the game's GitHub remote is public. --public is for a licence that
allows a public repo (CC0, CC BY): you checked it, the tool cannot. One manifest entry per name, author, source and
licence: packs with another licence are never merged into an entry. Each adopt that records files writes a notice.
add is the one command: get, write Assets/Characters/<Name>/<Name>.character.json (the spec: rig, clips per slot,
restyle), then one Unity run that imports the model and clips, measures each locomotion clip's ground speed, builds
the Animator Controller and the prefab, and renders a strip of poses to Logs/characters/<Name>_strip.png. A model or
clip file under Assets/ must have a manifest entry (adopt it first), or be the game's own (--own).
A pack's base body is dressed by default (tools/blender/char_dress.py): an outfit of the theme the art style calls
(Docs/ArtStyle.md, or --style), its colours from the style's palette, a hairstyle of the pack, held props on a hand
socket; the variant comes from a seed of the game's and the character's names, and is drawn again when another game
under the games folder already has the same hero. The attack slot plays what the hands hold (empty hands: a jab).
dress shows that outfit (a Blender picture in Logs/characters/<Name>_dress.png) without touching the game.
build runs that Unity step again after you edit a spec (restyle, events, a slot's clip).
gate-unity runs the Unity gates (C2 to C4, C13 to C25; skills/forge-characters/references/gates.md) on the characters
as they are, building nothing: the avatar and its sides, import warnings, import settings, speeds against the blend
tree, transition pops and foot slide with the Animator stepped, footstep feet, event receivers, budgets. add and build
run the same gates after they build.
check fails (exit 1) when the game's GitHub remote is public and the manifest records a private-only pack, or git
tracks a file of one: run it before every push.
measure, gate and sheet run the kit's Blender scripts (tools/blender/char_*.py) in `blender -b --factory-startup`:
the numbers of a pack before it enters a game, the gates C1 to C12 (skills/forge-characters/references/gates.md; exit 1
on a failed gate, 2 on bad input or a crash; skipped gates and notes are printed), and a contact sheet with a feet
row per clip.
Every step prints its wall time. Python 3.9+, standard library only.
"""
import argparse, fnmatch, hashlib, json, os, re, shutil, struct, subprocess, sys, time, urllib.error, urllib.request, zipfile
from pathlib import Path

HERE = Path(__file__).resolve()
KIT = HERE.parents[1]
CC0 = {'licence': 'CC0 1.0', 'licence_url': 'https://creativecommons.org/publicdomain/zero/1.0/'}
DATA = ('.fbx', '.glb', '.gltf', '.bin', '.png', '.jpg', '.jpeg', '.tga')   # what a pack may bring: data, never programs
MODELS = ('.fbx', '.glb', '.gltf')
TOOLS = ('Assets/Editor/Tools/Characters', 'Assets/Scripts/Characters', 'Assets/Tests/PlayMode/Characters')   # the template's character tools and their PlayMode gate
PIPELINE = 'EditorTools.Characters.CharacterPipeline.Run'
GATES = 'EditorTools.Characters.CharacterGates.Run'

# --- animation sets -------------------------------------------------------------------------------------------------
# slot id: (wire, loops, Animator parameter, usual seconds, note). wire says how the Animator builder connects it:
#   locomotion  a child of the Locomotion tree, forward, at its measured speed (idle at 0)
#   strafe      a child of the Locomotion tree in another direction: the tree becomes 2D (MoveX, MoveZ), each child at
#               its measured velocity; a missing right side is the left one mirrored
#   crouch      a child of the Crouch tree (Speed), played while the Crouch bool is true
#   turn        turn in place from a standing Locomotion, by trigger; the clip's root rotation goes to the motor
#   action      a one-shot on the upper-body layer (masked: the legs keep walking); several actions on one parameter
#               chain into a combo (Attack, Attack, Attack)
#   trigger     a one-shot from Any State on the base layer (reactions, roll, interact ...)
#   hold        plays while a bool is true;  death  holds its end while Dead is true (several: one at random)
#   later       a slot to plan and source now, which the builder does not connect yet (it needs the game's own logic)
SLOTS = {
    'idle': ('locomotion', True, 'Speed', '2-6', 'blend tree child at 0'),
    'walk': ('locomotion', True, 'Speed', '0.8-1.2', 'threshold = its measured m/s'),
    'run': ('locomotion', True, 'Speed', '0.5-0.8', 'threshold = its measured m/s'),
    'sprint': ('locomotion', True, 'Speed', '0.4-0.7', 'threshold = its measured m/s'),
    'jump_start': ('jump_start', False, 'Jump', '0.2-0.5', 'trigger; the motor lifts the body'),
    'jump_air': ('jump_air', True, 'Grounded', '0.5-1', 'loops while Grounded is false'),
    'jump_land': ('jump_land', False, 'Grounded', '0.2-0.6', 'plays when Grounded turns true'),
    'attack': ('trigger', False, 'Attack', '0.4-1.2', 'one-shot; HitStart, Contact, HitEnd events measured'),
    'hit': ('trigger', False, 'Hit', '0.3-0.8', 'one-shot from Any State, restarts on a new hit; the hit from the front'),
    'death': ('death', False, 'Dead', '1-3', 'holds its last pose while Dead is true'),
    'roll': ('trigger', False, 'Roll', '0.5-1', 'dodge; the motor moves the body'),
    'dash': ('trigger', False, 'Dash', '0.2-0.5', 'the motor moves the body'),
    'attack_2': ('trigger', False, 'Attack2', '0.4-1.2', 'second hit of a combo'),
    'attack_3': ('trigger', False, 'Attack3', '0.4-1.2', 'third hit of a combo'),
    'hit_2': ('trigger', False, 'Hit2', '0.3-0.8', 'a second reaction (head, heavy)'),
    'hit_back': ('trigger', False, 'HitBack', '0.3-0.8', 'struck from behind; Hit(direction) picks it'),
    'hit_left': ('trigger', False, 'HitLeft', '0.3-0.8', 'struck on the left side'),
    'hit_right': ('trigger', False, 'HitRight', '0.3-0.8', 'struck on the right side; mirror of hit_left when missing'),
    'stagger': ('trigger', False, 'Stagger', '0.5-1.2', 'a heavy reaction'),
    'death_2': ('death', False, 'Dead', '1-3', 'a second death; Dead = true picks one at random'),
    'interact': ('trigger', False, 'Interact', '0.5-1.5', 'Contact event measured (the hand\'s reach)'),
    'pickup': ('trigger', False, 'PickUp', '0.5-1.5', 'Contact event measured (the hand\'s reach)'),
    'reload': ('trigger', False, 'Reload', '1-3', 'one-shot; on the upper-body layer where the genre puts it (top-down)'),
    'shoot': ('trigger', False, 'Shoot', '0.1-0.5', 'one-shot; on the upper-body layer where the genre puts it (top-down)'),
    'draw': ('trigger', False, 'Draw', '0.3-0.8', 'weapon up (equip)'),
    'holster': ('trigger', False, 'Holster', '0.3-0.8', 'weapon down'),
    'melee': ('trigger', False, 'Melee', '0.4-1', 'one-shot'),
    'inspect': ('trigger', False, 'Inspect', '2-5', 'one-shot'),
    'reload_empty': ('trigger', False, 'ReloadEmpty', '1-3', 'one-shot'),
    'double_jump': ('trigger', False, 'DoubleJump', '0.3-0.6', 'one-shot in the air'),
    'victory': ('hold', True, 'Victory', '1-5', 'plays while Victory is true'),
    'defeat': ('hold', True, 'Defeat', '1-5', 'plays while Defeat is true'),
    'emote': ('trigger', False, 'Emote', '1-5', 'one-shot'),
    'emote_2': ('trigger', False, 'Emote2', '1-5', 'one-shot'),
    'sit': ('hold', True, 'Sit', '2-6', 'plays while Sit is true'),
    'crouch_idle': ('crouch', True, 'Crouch', '2-6', 'Crouch tree child at 0'),
    'crouch_walk': ('crouch', True, 'Crouch', '0.8-1.2', 'Crouch tree child at its measured m/s'),
    'walk_back': ('strafe', True, 'MoveX, MoveZ', '0.8-1.2', '2D tree child at its measured velocity'),
    'walk_left': ('strafe', True, 'MoveX, MoveZ', '0.8-1.2', '2D tree child at its measured velocity'),
    'walk_right': ('strafe', True, 'MoveX, MoveZ', '0.8-1.2', 'mirror of walk_left when missing'),
    'walk_fwd_left': ('strafe', True, 'MoveX, MoveZ', '0.8-1.2', '8-way: diagonal'),
    'walk_fwd_right': ('strafe', True, 'MoveX, MoveZ', '0.8-1.2', '8-way: mirror of walk_fwd_left when missing'),
    'walk_back_left': ('strafe', True, 'MoveX, MoveZ', '0.8-1.2', '8-way: diagonal'),
    'walk_back_right': ('strafe', True, 'MoveX, MoveZ', '0.8-1.2', '8-way: mirror of walk_back_left when missing'),
    'run_back': ('strafe', True, 'MoveX, MoveZ', '0.5-0.8', '2D tree child at its measured velocity'),
    'run_left': ('strafe', True, 'MoveX, MoveZ', '0.5-0.8', '2D tree child at its measured velocity'),
    'run_right': ('strafe', True, 'MoveX, MoveZ', '0.5-0.8', 'mirror of run_left when missing'),
    'run_fwd_left': ('strafe', True, 'MoveX, MoveZ', '0.5-0.8', '8-way: diagonal'),
    'run_fwd_right': ('strafe', True, 'MoveX, MoveZ', '0.5-0.8', '8-way: mirror of run_fwd_left when missing'),
    'run_back_left': ('strafe', True, 'MoveX, MoveZ', '0.5-0.8', '8-way: diagonal'),
    'run_back_right': ('strafe', True, 'MoveX, MoveZ', '0.5-0.8', '8-way: mirror of run_back_left when missing'),
    'turn_left': ('turn', False, 'TurnLeft', '0.5-1', 'turn in place past 45 degrees of yaw error; root rotation'),
    'turn_right': ('turn', False, 'TurnRight', '0.5-1', 'mirror of turn_left when missing'),
    'fall': ('later', True, 'VerticalSpeed', '0.5-1', 'a rise / fall split of the air state'),
    'wall_slide': ('later', True, '-', '0.5-1', 'needs the game\'s own state and motor'),
    'ledge_hang': ('later', True, '-', '1-3', 'needs the game\'s own state and motor'),
    'starts_stops': ('later', False, '-', '0.3-0.8', 'per-foot starts, stops and pivots (char_adapt.py builds none yet)'),
    'aim_idle': ('later', True, '-', '2-6', 'upper-body aim pose; needs the aim offsets'),
    'aim_offsets': ('later', False, '-', 'poses', 'additive up / level / down'),
    'ads_in': ('later', False, '-', '0.2-0.4', 'aim down sights: a second idle and fire'),
    'ads_idle': ('later', True, '-', '2-6', 'aim down sights'),
    'ads_fire': ('later', False, '-', '0.1-0.3', 'aim down sights'),
    'ads_out': ('later', False, '-', '0.2-0.4', 'aim down sights'),
    'lean_additive': ('later', False, '-', 'poses', 'additive layer'),
    'knockdown_getup': ('later', False, '-', '1-3', 'sub-state machine'),
    'block': ('later', True, '-', '1-3', 'hold'),
    'ladder_climb_vault': ('later', False, '-', '-', 'root motion and MatchTarget'),
}
BASE = ['idle', 'walk', 'run', 'jump_start', 'jump_air', 'jump_land', 'attack', 'hit', 'death']
JUMP = ['jump_start', 'jump_air', 'jump_land']
GROUND = [s for s in BASE if s not in JUMP]   # a game whose minimum has no jump (top-down, casual)
STRAFE_4 = ['walk_back', 'walk_left', 'walk_right', 'run_back', 'run_left', 'run_right']
STRAFE_8 = ['walk_fwd_left', 'walk_fwd_right', 'walk_back_left', 'walk_back_right', 'run_fwd_left', 'run_fwd_right',
            'run_back_left', 'run_back_right']
HITS_4 = ['hit_back', 'hit_left', 'hit_right']   # with hit, the hit from the front
# The upper-body layer: Unity AvatarMask body parts it plays on (the legs, the root and the feet IK keep the base layer).
UPPER_MASK = ['Body', 'Head', 'LeftArm', 'RightArm', 'LeftFingers', 'RightFingers', 'LeftHandIK', 'RightHandIK']
# genre: what each tier adds to the one before it; 'upper': the slots that play on the upper-body layer from tier s on
# (a combo is the attack slots on one parameter, Attack); 'optional': slots of tier m that never stop `add` (a default
# pack lacks them); the Animator's timings (seconds, all fixed duration); a note.
GENRES = {
    'third-person': {
        'm': BASE,
        's': ['sprint', 'roll', 'attack_2', 'attack_3', 'hit_2'] + HITS_4 + ['stagger', 'death_2', 'interact', 'pickup',
              'crouch_idle', 'crouch_walk'] + STRAFE_4 + STRAFE_8 + ['turn_left', 'turn_right'],
        'f': ['starts_stops', 'lean_additive', 'block', 'knockdown_getup', 'ladder_climb_vault', 'emote'],
        'upper': ['attack', 'attack_2', 'attack_3'],
        'rig': 'humanoid',
        'profile': {'actionIn': 0.15, 'actionOut': 0.2, 'actionExit': 0.85, 'jumpIn': 0.13, 'jumpStart': 0.25, 'airIn': 0.12, 'landIn': 0.18,
                    'landOut': 0.15, 'landExit': 0.7, 'hitIn': 0.08, 'deathIn': 0.12, 'layerIn': 0.15, 'layerOut': 0.28},
        'note': 'The character faces where it moves and the camera orbits; with a lock-on it strafes: Move(velocity) '
                'feeds the 2D tree (8 ways; without side clips a side move turns the body onto a diagonal). A 3-hit '
                'combo plays on the upper-body layer while the legs move, on the whole body while it stands.'},
    'platformer': {
        'm': BASE,
        's': ['sprint', 'fall', 'double_jump', 'dash', 'wall_slide', 'ledge_hang', 'crouch_idle', 'crouch_walk', 'victory'],
        'f': ['starts_stops', 'hit_back', 'death_2', 'ladder_climb_vault', 'emote'],
        'rig': 'humanoid',
        'profile': {'actionIn': 0.15, 'actionOut': 0.15, 'actionExit': 0.9, 'jumpIn': 0.13, 'jumpStart': 0.12, 'airIn': 0.12, 'landIn': 0.18,
                    'landOut': 0.09, 'landExit': 0.5, 'hitIn': 0.05, 'deathIn': 0.08, 'layerIn': 0.15, 'layerOut': 0.28},
        'note': 'Snappy where the poses allow (hits 0.05 s); a crouch, roll, jump or landing takes its minimum (gate C21), so a press still shows at once. The motor owns the jump arc. Double jump, '
                'wall slide and ledge grab are what a platformer adds first (tier s: few packs have them).'},
    'top-down': {
        'm': GROUND + ['roll'],
        's': JUMP + ['sprint'] + STRAFE_4 + STRAFE_8 + ['shoot', 'reload', 'draw', 'attack_2', 'hit_2', 'interact',
              'pickup', 'death_2'],
        'f': ['aim_idle', 'aim_offsets'] + HITS_4 + ['knockdown_getup', 'emote'],
        'upper': ['shoot', 'reload', 'draw', 'attack', 'attack_2'],
        'rig': 'humanoid',
        'profile': {'actionIn': 0.15, 'actionOut': 0.15, 'actionExit': 0.85, 'jumpIn': 0.13, 'jumpStart': 0.2, 'airIn': 0.12, 'landIn': 0.18,
                    'landOut': 0.12, 'landExit': 0.6, 'hitIn': 0.06, 'deathIn': 0.1, 'layerIn': 0.15, 'layerOut': 0.28},
        'note': 'Twin-stick: the body faces the aim and the legs follow the move direction (Move(velocity), 8 ways); '
                'shoot, reload and draw play on the upper-body layer. Feet are small on screen (the slide gate may take '
                '--slide-cm 4). The dodge roll is part of the minimum; a jump is not (tier s).'},
    'fps': {
        'm': ['idle', 'walk', 'run', 'jump_start', 'jump_air', 'jump_land', 'attack', 'reload', 'draw', 'holster'],
        's': ['ads_in', 'ads_idle', 'ads_fire', 'ads_out', 'reload_empty', 'melee', 'inspect'],
        'f': ['aim_offsets', 'lean_additive', 'emote'],
        # the default packs have no weapon draw or holster: the game plays without them until a pack brings them
        'optional': ['draw', 'holster'],
        'rig': 'generic',
        'profile': {'actionIn': 0.15, 'actionOut': 0.14, 'actionExit': 0.9, 'jumpIn': 0.13, 'jumpStart': 0.15, 'airIn': 0.12, 'landIn': 0.18,
                    'landOut': 0.1, 'landExit': 0.6, 'hitIn': 0.05, 'deathIn': 0.1, 'layerIn': 0.15, 'layerOut': 0.28},
        'note': 'First-person arms: a Generic rig, no feet, so give each locomotion slot its speed (--speed walk=2.5). '
                'attack is the fire clip. Bob, sway and recoil are code. The arms are the whole rig: no layer, no mask. '
                'Enemies and a third-person body use the third-person set.'},
    'casual': {
        'm': GROUND + ['victory', 'defeat'],
        's': JUMP + ['emote', 'emote_2', 'interact', 'sit', 'sprint'],
        'f': ['starts_stops', 'death_2', 'hit_back'],
        'optional': ['defeat'],
        'rig': 'humanoid',
        'profile': {'actionIn': 0.15, 'actionOut': 0.2, 'actionExit': 0.85, 'jumpIn': 0.13, 'jumpStart': 0.25, 'airIn': 0.12, 'landIn': 0.18,
                    'landOut': 0.15, 'landExit': 0.7, 'hitIn': 0.08, 'deathIn': 0.12, 'layerIn': 0.15, 'layerOut': 0.28},
        'note': 'Mobile casual: at most 30 to 40 bones and 2 bone influences per vertex. Victory and defeat end a round '
                '(the default pack has no defeat: name one, or the round ends on victory only); a jump comes at tier s.'},
}
TIERS = ['m', 's', 'f']
TIER_NAMES = {'m': 'minimum playable', 's': 'standard', 'f': 'full'}

# --- packs ----------------------------------------------------------------------------------------------------------
# key: a CC0 pack. `page` is where a person downloads it, `download` the zip a person gets there; `files` are the models
# seed takes from it, with the images they name and `extras` (the first model is the default; key:<stem> picks another;
# `bodies`: the default is one of them, chosen by the game's slug, so two games do not start from the same body),
# `slots` the clip for each slot, first name found wins.
ITCH = ('itch.io, pay what you want: a person (or the agent in the person\'s own browser, with their consent) clicks '
        'Download, enters 0 for the free option, and saves the Standard zip')
PACKS = {
    'ual1': {
        'name': 'Universal Animation Library (Standard)', 'author': 'Quaternius', 'source': 'Quaternius',
        'page': 'https://quaternius.com/packs/universalanimationlibrary.html',
        'download': 'https://quaternius.itch.io/universal-animation-library', 'zip': 'Universal Animation Library[Standard].zip',
        'folder': 'Quaternius/UniversalAnimationLibrary',
        'kind': 'animation', 'rig': 'humanoid', 'files': ['UAL1_Standard.fbx'], 'licence_files': ['License*.txt'],
        'clips': 43, 'access': ITCH,
        'about': 'one humanoid rig, 43 takes, all in place (the zip\'s UAL1_Standard_RM.fbx is the root-motion copy, not taken)',
        'slots': {'idle': ['Idle_Loop'], 'walk': ['Walk_Loop'], 'run': ['Jog_Fwd_Loop'], 'sprint': ['Sprint_Loop'],
                  'jump_start': ['Jump_Start'], 'jump_air': ['Jump_Loop'], 'jump_land': ['Jump_Land'],
                  # unarmed by default: a held prop's own attack comes from ARMED (add --weapon)
                  'attack': ['Punch_Jab'], 'attack_2': ['Punch_Cross'], 'attack_3': ['Punch_Jab'],
                  'hit': ['Hit_Chest'], 'hit_2': ['Hit_Head'], 'death': ['Death01'], 'roll': ['Roll'],
                  'interact': ['Interact'], 'pickup': ['PickUp_Table'], 'crouch_idle': ['Crouch_Idle_Loop'],
                  'crouch_walk': ['Crouch_Fwd_Loop'], 'victory': ['Dance_Loop'], 'sit': ['Sitting_Idle_Loop'],
                  'aim_idle': ['Pistol_Idle_Loop'], 'shoot': ['Pistol_Shoot'], 'reload': ['Pistol_Reload'],
                  'stagger': ['Hit_Head'],
                  # a combo on one parameter (attack, attack_2, attack_3 on Attack): one weapon, jab, cross, jab.
                  # The sword is a weapon of its own: `characters.py override ... --slot attack=Sword_Attack`
                  # built by tools/blender/char_adapt.py from the clips above (the 'build' recipes below)
                  'walk_back': ['Walk_Back_Loop'], 'walk_left': ['Walk_Left_Loop'], 'walk_fwd_left': ['Walk_Fwd_Left_Loop'],
                  'walk_back_left': ['Walk_Back_Left_Loop'], 'run_back': ['Jog_Back_Loop'], 'run_left': ['Jog_Left_Loop'],
                  'run_fwd_left': ['Jog_Fwd_Left_Loop'], 'run_back_left': ['Jog_Back_Left_Loop'],
                  'turn_left': ['Turn_Left_90'], 'hit_back': ['Hit_Back'], 'hit_left': ['Hit_Left']},
        # The clips the pack lacks, built in Blender from the ones it has (char_adapt.py, ops in its docstring), cached
        # per machine; a right side is the left one mirrored in Unity. Each output is compared with its source
        # (adapt_and_gate): no worse beyond the stated margins, or it is not used. 'side': the 90-degree hip-twist
        # strafes, built only with `add --build-side-strafes` (they read as a crab step, not a side step). No second
        # death is built: a fall turned another way could not keep its feet (31 cm off) nor the floor (hips lifted
        # 46 cm); death_2 is the first death mirrored.
        'combo': {'attack': 'Punch_Jab', 'attack_2': 'Punch_Cross', 'attack_3': 'Punch_Jab'},
        'build': [
            {'name': 'Walk_Back_Loop', 'op': 'reverse', 'clip': 'Walk_Loop', 'align': 'Walk_Loop'},
            {'name': 'Walk_Left_Loop', 'op': 'strafe', 'clip': 'Walk_Loop', 'yaw': 90, 'align': 'Walk_Loop', 'side': True},
            {'name': 'Walk_Fwd_Left_Loop', 'op': 'strafe', 'clip': 'Walk_Loop', 'yaw': 45, 'align': 'Walk_Loop'},
            {'name': 'Walk_Back_Left_Loop', 'op': 'strafe', 'clip': 'Walk_Back_Loop', 'yaw': -45, 'align': 'Walk_Loop'},
            {'name': 'Jog_Back_Loop', 'op': 'reverse', 'clip': 'Jog_Fwd_Loop', 'align': 'Jog_Fwd_Loop'},
            {'name': 'Jog_Left_Loop', 'op': 'strafe', 'clip': 'Jog_Fwd_Loop', 'yaw': 90, 'align': 'Jog_Fwd_Loop', 'side': True},
            {'name': 'Jog_Fwd_Left_Loop', 'op': 'strafe', 'clip': 'Jog_Fwd_Loop', 'yaw': 45, 'align': 'Jog_Fwd_Loop'},
            {'name': 'Jog_Back_Left_Loop', 'op': 'strafe', 'clip': 'Jog_Back_Loop', 'yaw': -45, 'align': 'Jog_Fwd_Loop'},
            # --rebuild-gaits: the forward run and sprint played backward twice (facing +Z, foot-locked) replace the
            # pack's. Not needed by default: the build turns a forward gait straight with a measured rotation offset
            {'name': 'Jog_Fwd_Rebuilt_Loop', 'op': 'reverse', 'clip': 'Jog_Back_Loop', 'align': 'Jog_Fwd_Loop', 'replaces': 'run'},
            {'name': 'Sprint_Back_Loop', 'op': 'reverse', 'clip': 'Sprint_Loop', 'align': 'Sprint_Loop', 'gaits': True},
            {'name': 'Sprint_Rebuilt_Loop', 'op': 'reverse', 'clip': 'Sprint_Back_Loop', 'align': 'Sprint_Loop', 'replaces': 'sprint'},
            {'name': 'Turn_Left_90', 'op': 'turn', 'clip': 'Idle_Loop', 'yaw': 90, 'seconds': 0.8},
            {'name': 'Hit_Back', 'op': 'redirect', 'clip': 'Hit_Chest', 'yaw': 180},
            {'name': 'Hit_Left', 'op': 'redirect', 'clip': 'Hit_Chest', 'yaw': 90},
        ]},
    'ubc': {
        'name': 'Universal Base Characters (Standard)', 'author': 'Quaternius', 'source': 'Quaternius',
        'page': 'https://quaternius.com/packs/universalbasecharacters.html',
        'download': 'https://quaternius.itch.io/universal-base-characters', 'zip': 'Universal Base Characters[Standard].zip',
        'folder': 'Quaternius/UniversalBaseCharacters',
        'kind': 'character', 'rig': 'humanoid', 'files': ['Superhero_Male_FullBody.fbx', 'Superhero_Female_FullBody.fbx'],
        'bodies': ['Superhero_Male_FullBody.fbx', 'Superhero_Female_FullBody.fbx'],
        # the second skin each body's texture set has; the FBX names only the first: a restyle row can swap it in
        'extras': {'Superhero_Male_FullBody.fbx': ['T_Superhero_Male_Ligh.png'],
                   'Superhero_Female_FullBody.fbx': ['T_Superhero_Female_Light_BaseColor.png']},
        'licence_files': ['License*.txt'], 'clips': 0, 'access': ITCH,
        # the hairstyles, rigged to the head bone, into <cache>/ubc-parts: the dress step (char_dress.py) takes them
        'parts': {'files': ['Hair_*.fbx', 'Eyebrows_*.fbx'], 'prefer': 'rigged to head bone'},
        'about': 'two textured humanoid bodies (base colour, normal, roughness; a second skin texture each), the '
                 'UAL rig; the zip\'s eight hairstyles (rigged to the head bone) go to the ubc-parts cache for dressing'},
    'mcof': {
        'name': 'Modular Character Outfits - Fantasy (Standard)', 'author': 'Quaternius', 'source': 'Quaternius',
        'page': 'https://quaternius.com/packs/modularcharacteroutfitsfantasy.html',
        'download': 'https://quaternius.itch.io/modular-character-outfits-fantasy',
        'zip': 'Modular Character Outfits - Fantasy[Standard].zip', 'folder': 'Quaternius/ModularCharacterOutfitsFantasy',
        'kind': 'outfit', 'rig': 'humanoid',
        'files': ['Male_Ranger_*.fbx', 'Female_Ranger_*.fbx', 'Male_Peasant_*.fbx', 'Female_Peasant_*.fbx'],
        'extras': {'*': ['T_Ranger_BaseColor.png', 'T_Ranger_Normal.png', 'T_Ranger_ORM.png',
                         'T_Peasant_BaseColor.png', 'T_Peasant_Normal.png', 'T_Peasant_ORM.png']},
        'licence_files': ['License*.txt'], 'clips': 0, 'access': ITCH,
        'about': 'modelled outfit parts for the Universal Base Characters rig (Standard: ranger and peasant, male and '
                 'female, 26 parts, one texture set each); the dress step fits them to the body and restyles them'},
}
# --- outfits and held props ------------------------------------------------------------------------------------------
# A default character is dressed (tools/blender/char_dress.py): an outfit fitted to the pack's body, a hairstyle of the
# pack, held props on a hand socket. The theme comes from the game's art style (its name, settings and moods; else its
# family), the colours from the style's palette, the variant (which parts, their cut, which colour goes where, the body,
# skin and hair) from a seed of the game's and the character's names. `add --outfit <theme|none> --weapon <kind|none>`.
DRESSABLE = {'ubc': {'hair': {'Superhero_Male_FullBody.fbx': ['Hair_Buzzed', 'Hair_SimpleParted', 'Hair_Long'],
                              'Superhero_Female_FullBody.fbx': ['Hair_BuzzedFemale', 'Hair_Buns', 'Hair_Long',
                                                                'Hair_SimpleParted']},
                     'beard': {'Superhero_Male_FullBody.fbx': 'Hair_Beard'},
                     'hair_body': 'Superhero_Female_FullBody.fbx', 'hair_texture': 'T_Hair_1_BaseColor.png',
                     'eye_texture': 'T_Eye_Brown.png',
                     'skins': {'Superhero_Male_FullBody.fbx': ['T_Superhero_Male_Dark.png', 'T_Superhero_Male_Ligh.png'],
                               'Superhero_Female_FullBody.fbx': ['T_Superhero_Female_Dark_BaseColor.png',
                                                                 'T_Superhero_Female_Light_BaseColor.png']},
                     'normal': {'Superhero_Male_FullBody.fbx': 'T_Superhero_Male_Normal.png',
                                'Superhero_Female_FullBody.fbx': 'T_Superhero_Female_Normal.png'},
                     'skin_material': {'Superhero_Male_FullBody.fbx': 'MI_Superhero_Male',
                                       'Superhero_Female_FullBody.fbx': 'MI_Superhero_Female'}}}
WEAPONS = ('none', 'sword', 'staff', 'pistol', 'rifle', 'tool', 'lantern')
# what each held prop does to the slots: the clips its attack plays (first found wins), the slots it brings or takes
# away, and the clip whose right-hand fingers close round its grip (the gear component holds that pose)
ARMED = {
    'none': {'attack': ['Punch_Jab'], 'combo': {'attack': 'Punch_Jab', 'attack_2': 'Punch_Cross', 'attack_3': 'Punch_Jab'},
             'drop': ['shoot', 'reload', 'draw', 'holster', 'aim_idle', 'reload_empty']},
    'sword': {'attack': ['Sword_Attack'], 'combo': {'attack': 'Sword_Attack'}, 'grip': 'Sword_Idle',
              'drop': ['attack_2', 'attack_3', 'shoot', 'reload', 'draw', 'holster', 'aim_idle', 'reload_empty']},
    'tool': {'attack': ['Sword_Attack'], 'combo': {'attack': 'Sword_Attack'}, 'grip': 'Sword_Idle',
             'drop': ['attack_2', 'attack_3', 'shoot', 'reload', 'draw', 'holster', 'aim_idle', 'reload_empty']},
    'staff': {'attack': ['Spell_Simple_Shoot'], 'combo': {'attack': 'Spell_Simple_Shoot'}, 'grip': 'Sword_Idle',
              'drop': ['attack_2', 'attack_3', 'shoot', 'reload', 'draw', 'holster', 'aim_idle', 'reload_empty']},
    'pistol': {'attack': ['Pistol_Shoot'], 'combo': {'attack': 'Pistol_Shoot'}, 'grip': 'Sword_Idle',
               'drop': ['attack_2', 'attack_3']},
    'rifle': {'attack': ['Pistol_Shoot'], 'combo': {'attack': 'Pistol_Shoot'}, 'grip': 'Pistol_Idle_Loop',
              'drop': ['attack_2', 'attack_3']},
    'lantern': {'attack': ['Punch_Jab'], 'combo': {'attack': 'Punch_Jab', 'attack_2': 'Punch_Cross', 'attack_3': 'Punch_Jab'},
                'grip': 'Idle_Torch_Loop', 'drop': ['shoot', 'reload', 'draw', 'holster', 'aim_idle', 'reload_empty']},
}
# themes: the words of a style that call them (name, settings, moods), the family they stand in for, the held prop by
# genre (first that fits; a platformer and a casual game default to empty hands)
THEMES = {
    'soldier': {'words': r'\bwar\b|war-torn|military|soldier|trench|battle|army|checkpoint|bunker|frontline|wartime|refugee',
                'weapon': {'third-person': 'pistol', 'top-down': 'pistol', 'fps': 'pistol'}},
    'frontier': {'words': r'frontier|western|wild west|ranch|prairie|cowboy|outlaw|homestead|countryside|gold rush',
                 'weapon': {'third-person': 'pistol', 'top-down': 'pistol', 'fps': 'pistol'}},
    'steampunk': {'words': r'steam|victorian|clockwork|airship|brass|gaslight|foundry',
                  'weapon': {'third-person': 'tool', 'top-down': 'pistol', 'fps': 'pistol', 'platformer': 'tool'}},
    'knight': {'words': r'medieval|castle|knight|kingdom|crusade|siege|keep|dungeon|tomb|gothic|dark fantasy|sword',
               'weapon': {'third-person': 'sword', 'top-down': 'sword', 'fps': 'sword'}},
    'mage': {'words': r'magic|mystic|wizard|arcane|enchanted|spirit|temple|shrine|fae|glowing forest|ritual',
             'weapon': {'third-person': 'staff', 'top-down': 'staff', 'fps': 'staff'}},
    'hero': {'words': r'hero|near-future|future|moon|space|orbital|sci-fi|high-tech|mecha|cyber|android|robot|alien|starship|planet',
             'weapon': {'third-person': 'pistol', 'top-down': 'pistol', 'fps': 'pistol'}},
    'noir': {'words': r'noir|detective|speakeasy|1940|gangster|mob\b|precinct|private eye',
             'weapon': {'third-person': 'pistol', 'top-down': 'pistol', 'fps': 'pistol'}},
    'street': {'words': r'street|urban|graffiti|alley|suburb|skate|subway|block party|downtown|rooftop|housing estate|city park|railway|tokyo|school',
               'weapon': {}},
    'survivor': {'words': r'horror|survival|zombie|outbreak|apocalyp|derelict|abandoned|rotting|fog-bound|fog|haunted|asylum|quarantine',
                 'weapon': {'third-person': 'lantern', 'top-down': 'pistol', 'fps': 'pistol'}},
    'martial': {'words': r'kung fu|martial|dojo|monk|samurai|ninja|wuxia|shaolin|karate|fighting arena|brawl',
                'weapon': {}},
    'explorer': {'words': r'jungle|ruin|expedition|explor|island|cave|mine|desert|wilderness|mountain|canyon|archaeolog',
                 'weapon': {'third-person': 'tool', 'top-down': 'tool', 'fps': 'pistol'}},
    'casual': {'words': r'toy|cute|playful|candy|felt|yarn|paper|clay|cosy|cozy|whimsical|picnic|garden',
               'weapon': {}},
}
FAMILY_THEME = {'toon/cel': 'explorer', 'anime': 'hero', 'painterly': 'explorer', 'realistic': 'explorer',
                'retro-hardware': 'explorer', 'craft/material': 'casual', 'graphic/flat': 'casual',
                'noir/monochrome': 'noir', 'fine-art movement': 'explorer', 'sci-fi/neon': 'hero',
                'design/architecture': 'street'}
HAIR_COLOURS = ['#1c1612', '#2e2218', '#4a3020', '#6b4428', '#8a5a2e', '#b08850', '#d8c088', '#7a7670', '#3a2a22']


def hexrgb(h):
    h = h.lstrip('#')
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def rgbhex(c):
    return '#%02x%02x%02x' % tuple(max(0, min(255, int(round(x * 255)))) for x in c)


def shade(h, k):
    """A colour darker (k < 1) or lighter (k > 1), keeping its hue."""
    c = hexrgb(h)
    if k <= 1:
        return rgbhex(tuple(x * k for x in c))
    return rgbhex(tuple(x + (1 - x) * (k - 1) for x in c))


def roles(palette):
    """The palette by job: dark, light, the mids by lightness, the accent (most colourful) and a second accent."""
    import colorsys
    cols = [h for h in palette if re.match(r'^#[0-9a-fA-F]{6}$', h)] or ['#2a2a2a', '#6a6a6a', '#b0b0b0', '#a04030']

    def luma(h):
        c = hexrgb(h)
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    def chroma(h):
        c = hexrgb(h)
        return max(c) - min(c)
    by_l = sorted(cols, key=luma)
    by_c = sorted(cols, key=chroma, reverse=True)
    accent = by_c[0]
    hue = lambda h: colorsys.rgb_to_hsv(*hexrgb(h))[0]
    second = next((c for c in by_c[1:] if min(abs(hue(c) - hue(accent)), 1 - abs(hue(c) - hue(accent))) > 0.08), by_c[min(1, len(by_c) - 1)])
    mids = by_l[1:-1] or by_l
    metal = min(cols, key=lambda h: abs(hue(h) - 0.1) + abs(chroma(h) - 0.4) + abs(luma(h) - 0.5))   # a brass if any
    # an earth colour (khaki, olive, brown) for work and field clothes: the mid nearest khaki
    earth = min(mids, key=lambda h: sum((x - y) ** 2 for x, y in zip(hexrgb(h), (0.47, 0.44, 0.33))))
    # a leather: the colour nearest a saddle brown (boots, belts, straps), darkened when it is light
    leather = min(cols, key=lambda h: sum((x - y) ** 2 for x, y in zip(hexrgb(h), (0.40, 0.27, 0.17))))
    if luma(leather) > 0.35:
        leather = shade(leather, 0.6)
    if chroma(leather) > 0.22:     # an oxblood or an orange is not a strap: halfway to its own grey
        c = hexrgb(leather)
        g = sum(c) / 3
        leather = rgbhex(tuple(x + (g - x) * 0.55 for x in c))
    return {'earth': earth, 'leather': leather, 'dark': by_l[0], 'light': by_l[-1], 'mid': mids[len(mids) // 2], 'mid_dark': mids[0], 'mid_light': mids[-1],
            'accent': accent, 'second': second, 'metal': metal, 'all': cols, 'luma': luma, 'chroma': chroma}


def game_style(game, given=None):
    """The game's art style from styles.json: --style, else the id in Docs/ArtStyle.md's first line. None without one."""
    styles = {x['id']: x for x in json.loads((KIT / 'docs' / 'art-styles' / 'styles.json').read_text(encoding='utf-8'))}
    sid = given
    bible = game / 'Docs' / 'ArtStyle.md'
    if not sid and bible.is_file():
        m = re.match(r'# Art style (\d{3})', bible.read_text(encoding='utf-8').splitlines()[0] if bible.read_text(encoding='utf-8') else '')
        sid = m[1] if m else None
    if sid and sid.zfill(3) not in styles:
        die(f'--style {sid}: no such art style (python3 {KIT / "tools" / "art-style.py"} list)', 2)
    return styles.get(sid.zfill(3)) if sid else None


THEME_WEIGHTS = (('design', 4.0), ('name', 3.0), ('settings', 1.0), ('moods', 0.5))


def theme_of(style, design=''):
    """The theme whose words score most: the game's own design doc (its setting, in its words) weighs most, then the
    style's name, then its settings, then its moods. Under 2 points: the style's family decides."""
    texts = {'design': design.lower(), 'name': (style or {}).get('name', '').lower(),
             'settings': ' '.join((style or {}).get('settings', [])).lower(), 'moods': ' '.join((style or {}).get('moods', [])).lower()}
    best, score = None, 0.0
    for name, t in THEMES.items():
        n = sum(w * len(re.findall(t['words'], texts[k])) for k, w in THEME_WEIGHTS)
        if n > score:
            best, score = name, n
    if score >= 2.0:
        return best
    return FAMILY_THEME.get((style or {}).get('family', ''), 'explorer')


def design_setting(game):
    """The words of the game's design doc that say where and when it is set: its feel intent and art direction."""
    path = game / 'Docs' / 'Design.md'
    if not path.is_file():
        return ''
    text = path.read_text(encoding='utf-8', errors='replace')
    keep = []
    for block in re.split(r'(?m)^#+ ', text):
        head = block.split('\n', 1)[0].lower()
        if not keep or any(w in head for w in ('feel', 'setting', 'story', 'world', 'art', 'premise', 'pitch')):
            keep.append(block)
    return ' '.join(keep)[:4000]


MODERN = r'jungle|archaeolog|desert|safari|expedition|modern|city|urban|suburb|office|sci-fi|future|paris|café|cafe|circus|theatre'
# an explorer wears the pack's ranger only where its setting is a fantasy wild (not a family's default explorer)
WILDS = r'wilderness|highland|ruin|forest|mountain|cave|cavern|dungeon|castle|medieval|fantasy|myth|enchanted|kingdom|quest|elf|druid'


def outfit_recipe(theme, style, genre, seed, weapon, body, pack=None, reference=False):
    """The parts of a theme's outfit for one seed: which parts, their cut and their colours. Deterministic. pack: the
    cached outfit pack (mcof) folder: a fantasy theme (knight, mage, a ranger-like explorer) then wears its modelled
    parts ('garment' rows: the part's file, its colours), with generated ones over them (plates, a hat, a bag)."""
    import random
    rng = random.Random(seed)
    R = roles(style['palette'] if style else [])
    pal = R['all']

    def any_of(*names):
        return rng.choice(names)

    def col(role, k=None):
        c = R[role] if role in R else role
        k = k if k is not None else rng.uniform(0.9, 1.1)
        return shade(c, k)

    def other(*avoid):
        left = [c for c in pal if c not in avoid] or pal
        return rng.choice(left)
    family = style.get('family', '') if style else ''
    flat = family in ('toon/cel', 'anime', 'graphic/flat', 'craft/material', 'retro-hardware')
    sm = 0.18 if flat else 0.3
    P = []

    def part(name, order, **kw):
        kw.setdefault('smooth', sm)
        P.append(dict(part=name, order=order, **kw))
    leather = col('leather', 1.0)
    sex = 'Female' if 'Female' in (body or '') else 'Male'
    words = ' '.join([(style or {}).get('name', '')] + (style or {}).get('settings', [])).lower()
    fantasy = pack is not None and Path(pack).is_dir() and (reference or theme in ('knight', 'mage') or (
        theme == 'explorer' and re.search(WILDS, words) and not re.search(MODERN, words)))

    # themes whose clothes the pack's parts can make outside a fantasy (#18): the generated shells stay for the rest
    kitted = not fantasy and pack is not None and Path(pack).is_dir() and theme in ('frontier', 'explorer', 'survivor', 'steampunk')

    def garment(name, src, order, **kw):
        # a pack's modelled part: the file for this body (male or female), its colours (the main cloth, the trim,
        # details, metal)
        f = {'Ranger_Acc_Pauldron': {'Male': 'Male_Ranger_Acc_Pauldron', 'Female': 'Female_Ranger_Acc_Pauldrons'},
             'Ranger_Feet_KneePads': {'Male': 'Male_Ranger_Feet_KneePads', 'Female': 'Female_Ranger_Feet_Kneepads'}}.get(src, {}).get(sex, f'{sex}_{src}')
        kw.setdefault('trim', leather)
        if name in ('sleeves', 'hood'):     # close over the tunic: 7 mm off, a sleeve came 2.4 cm through it in a landing
            kw.setdefault('gap', 0.002)
        kw.setdefault('detail', shade(R['dark'], 0.9))
        kw.setdefault('metal_colour', shade(R['metal'], 1.0) if theme in ('knight', 'mage') else '#8a8d90')
        P.append(dict(part='garment', name=name, file=str(Path(pack) / f'{f}.fbx'), order=order, **kw))
    if fantasy:
        # the tunic under the sleeves (at the armhole a sleeve over the tunic held in a sword swing; under it, the
        # sleeve's top came 2.2 cm through); its front opened below the belt (open_front: z over the hip, width, widening)
        kit = 'Peasant' if theme == 'knight' and rng.random() < 0.4 else 'Ranger'
        if theme == 'mage':
            robe = col(any_of('second', 'dark', 'accent', 'mid_dark'))
            garment('breeches', f'{kit}_Legs', 1, color=col(any_of('dark', 'mid_dark')))
            garment('boots', f'{kit}_Feet_Boots', 2, color=col('leather', 0.8), trim=col('dark'))
            garment('sleeves', f'{kit}_Arms', 4, color=robe)     # its trim colours the gloves: leather
            # the trim of a pack's part colours large areas (a tunic's skirt): leather, never the palette's accent
            garment('tunic', f'{kit}_Body', 3, open_front=[0.04, 0.11, 0.6], color=robe, detail=col('metal'))
            garment('belts', f'{kit}_Body_Belts', 6, color=leather)
            garment('hood', f'{kit}_Head_Hood', 9, color=shade(robe, 0.8))
        elif theme == 'knight':
            tunic = col(any_of('accent', 'second', 'mid'))
            garment('breeches', f'{kit}_Legs', 1, color=col(any_of('dark', 'mid_dark')))
            garment('boots', f'{kit}_Feet_Boots' if kit == 'Ranger' else 'Peasant_Feet', 2, color=col('leather', 0.85), trim=col('dark'))
            garment('sleeves', f'{kit}_Arms', 4, color=tunic)
            garment('tunic', f'{kit}_Body', 3, open_front=[0.04, 0.11, 0.6], color=tunic, detail=col('metal'))
            if kit == 'Ranger':
                garment('belts', 'Ranger_Body_Belts', 6, color=leather)
            plate = shade(any_of('#9a9ea4', '#b0b4b8', R['mid_light']), 1.0)
            # pauldrons and greaves over the modelled tunic: a generated breastplate hid its lacing and kept the body's
            # anatomy
            part('plates', 8, color=plate, metal=0.85, smooth=0.55, chest=False, pauldrons=True, bracers=False,
                 greaves=rng.random() < 0.5)
            if kit == 'Ranger' and rng.random() < 0.5:
                garment('hood', 'Ranger_Head_Hood', 9, color=col(any_of('dark', 'mid_dark')))
        else:      # a ranger-like explorer
            tunic = col(any_of('mid', 'second', 'mid_dark', 'earth'))
            garment('breeches', 'Ranger_Legs', 1, color=col(any_of('mid_dark', 'dark', 'earth')))
            garment('boots', 'Ranger_Feet_Boots', 2, color=col('leather'), trim=col('dark'))
            garment('sleeves', 'Ranger_Arms', 4, color=col(any_of('mid_light', 'light', 'mid')))
            garment('tunic', 'Ranger_Body', 3, open_front=[0.04, 0.11, 0.6], color=tunic)
            garment('belts', 'Ranger_Body_Belts', 6, color=leather)
            if rng.random() < 0.6:
                garment('bracers', 'Ranger_Arms_Bracer', 5, color=leather)
            if rng.random() < 0.4:
                garment('pauldron', 'Ranger_Acc_Pauldron', 8, color=leather)
            if rng.random() < 0.55:
                garment('hood', 'Ranger_Head_Hood', 9, color=col(any_of('mid_dark', 'dark', 'second')))
            elif rng.random() < 0.5:
                part('hat', 10, style='wide', color=col(any_of('leather', 'earth', 'mid_dark')), band=col('dark'))
        grade(P, theme, style)
        return P
    if kitted:
        # frontier, explorer, survivor, steampunk: the pack's modelled breeches, boots, sleeves, tunic and belts (seams,
        # buckles, layered hems, boot soles: #18), recoloured to the theme and the art style; the generated parts that
        # make the theme (a hat, goggles, a scarf, a bag) over them
        kit = 'Ranger' if theme in ('steampunk', 'survivor') or rng.random() < 0.6 else 'Peasant'
        boots = f'{kit}_Feet_Boots' if kit == 'Ranger' else 'Peasant_Feet'
        if theme == 'frontier':
            garment('breeches', f'{kit}_Legs', 1, color=col(any_of('mid_dark', 'dark', 'earth')))
            garment('boots', boots, 2, color=col('leather'), trim=col('dark'))
            garment('sleeves', f'{kit}_Arms', 4, color=col(any_of('light', 'mid_light', 'second')))
            garment('tunic', f'{kit}_Body', 3, open_front=[0.04, 0.11, 0.6], color=col(any_of('dark', 'mid_dark', 'mid', 'earth')))
            if kit == 'Ranger':
                garment('belts', 'Ranger_Body_Belts', 6, color=leather)
                if rng.random() < 0.5:
                    garment('bracers', 'Ranger_Arms_Bracer', 5, color=leather)
            part('hat', 10, style=any_of('wide', 'wide', 'bowler'), color=col(any_of('dark', 'mid_dark', 'leather'), 1.1),
                 band=col('dark', 0.8))
        elif theme == 'steampunk':
            garment('breeches', 'Ranger_Legs', 1, color=col(any_of('dark', 'mid_dark')))
            garment('boots', 'Ranger_Feet_Boots', 2, color=col('leather', 0.9), trim=col('dark'), metal_colour=shade(R['metal'], 1.0))
            garment('sleeves', 'Ranger_Arms', 4, color=col(any_of('light', 'mid_light')))
            garment('tunic', 'Ranger_Body', 3, open_front=[0.04, 0.11, 0.6], color=col(any_of('accent', 'second', 'mid')),
                    detail=col('metal'), metal_colour=shade(R['metal'], 1.0))
            garment('belts', 'Ranger_Body_Belts', 6, color=leather, metal_colour=shade(R['metal'], 1.0))
            garment('bracers', 'Ranger_Arms_Bracer', 5, color=leather, metal_colour=shade(R['metal'], 1.0))
            if rng.random() < 0.5:
                garment('pauldron', 'Ranger_Acc_Pauldron', 8, color=col('metal', 0.9), metal_colour=shade(R['metal'], 1.0))
            if rng.random() < 0.55:
                part('hat', 10, style=any_of('top', 'bowler'), color=col('dark', 0.9), band=col('metal'))
            part('goggles', 11, frame=col('metal'), lens=shade(R['second'], 0.8), strap=leather)
        elif theme == 'survivor':
            garment('breeches', 'Ranger_Legs', 1, color=col(any_of('mid_dark', 'dark', 'earth')))
            garment('boots', 'Ranger_Feet_Boots', 2, color=col('leather', 0.8), trim=col('dark'))
            if rng.random() < 0.5:
                garment('kneepads', 'Ranger_Feet_KneePads', 3, color=col('dark'))
            garment('sleeves', 'Ranger_Arms', 4, color=col(any_of('mid_light', 'mid', 'second')))
            garment('tunic', 'Ranger_Body', 3, open_front=[0.04, 0.11, 0.6], color=col(any_of('earth', 'mid', 'mid_dark')))
            garment('belts', 'Ranger_Body_Belts', 6, color=leather)
            part('bag', 9, style='backpack', color=col(any_of('mid_dark', 'earth')), strap=col('dark'))
        else:   # explorer
            garment('breeches', f'{kit}_Legs', 1, color=col(any_of('mid', 'mid_dark', 'earth')))
            garment('boots', boots, 2, color=col('leather'), trim=col('dark'))
            garment('sleeves', f'{kit}_Arms', 4, color=col(any_of('light', 'mid_light')))
            garment('tunic', f'{kit}_Body', 3, open_front=[0.04, 0.11, 0.6], color=col(any_of('mid', 'second', 'mid_dark', 'earth')))
            if kit == 'Ranger':
                garment('belts', 'Ranger_Body_Belts', 6, color=leather)
                if rng.random() < 0.5:
                    garment('bracers', 'Ranger_Arms_Bracer', 5, color=leather)
            if rng.random() < 0.6:
                part('hat', 10, style='wide', color=col(any_of('mid_light', 'mid', 'leather')), band=col('dark'))
            part('bag', 9, style=any_of('satchel', 'backpack'), color=col('mid_dark', 1.2), strap=leather, side=any_of(1, -1))
        grade(P, theme, style)
        return P
    if theme == 'soldier':
        base = col('earth')
        camo = rng.random() < 0.6
        cm = [shade(R['mid_dark'], 0.95), shade(R['mid_light'], 0.95)]
        part('shirt', 0, color=base, sleeve=any_of(0.97, 0.97, 0.6), tucked=True, collar='crew',
             pattern='camo' if camo else 'plain', camo=cm)
        part('trousers', 1, color=base, baggy=rng.uniform(0.4, 0.8), pockets=True, pocket=shade(base, 0.85),
             pattern='camo' if camo else 'plain', camo=cm)
        part('boots', 2, color=col('dark', 1.0), height=any_of('mid', 'mid', 'knee'), kind='leather', smooth=0.4)
        if rng.random() < 0.7:
            part('gloves', 3, color=leather, kind='leather', cuff=0.9)
        part('vest', 4, color=col(any_of('mid_dark', 'dark')), open=False, pockets=True, pocket=col('mid_dark'))
        part('helmet', 5, color=shade(R['mid'], 0.85), style=any_of('dome', 'dome', 'brim'), kind='metal', metal=0.25,
             smooth=0.3, band=col('dark') if rng.random() < 0.5 else None)
        part('belt', 6, color=leather, pouches=rng.choice([2, 4]), buckle=col('mid_light'))
        if rng.random() < 0.6:
            part('back', 7, kind='rifle', colors={'wood': shade(R['dark'], 1.6), 'metal': '#3a3a3a', 'dark': '#222222'},
                 strap=leather)
        else:
            part('bag', 7, style='backpack', color=col('mid_dark'), strap=leather)
    elif theme == 'frontier':
        shirt = col(any_of('light', 'mid_light', 'second'))
        part('shirt', 0, color=shirt, sleeve=any_of(0.97, 0.75), tucked=True, collar=any_of('crew', 'v'))
        part('trousers', 1, color=col(any_of('mid_dark', 'dark', 'mid')), baggy=rng.uniform(0.1, 0.35))
        part('boots', 2, color=col('leather'), height=any_of('mid', 'knee'), kind='leather', cuff=True, smooth=0.35)
        if rng.random() < 0.45:
            part('gloves', 3, color=shade(R['mid'], 0.8), kind='leather', cuff=0.85)
        coat = rng.random() < 0.55
        if rng.random() < 0.75 or not coat:
            part('vest', 4, color=col(any_of('dark', 'mid_dark')), open=True, opening=0.035)
        if coat:
            part('coat', 5, color=col(any_of('mid', 'mid_light')), length='hip', open=True, collar=True,
                 sleeve=0.95, flare=0.06)
        part('hat', 6, style=any_of('wide', 'wide', 'bowler'), color=col(any_of('dark', 'mid_dark'), 1.2),
             band=col('dark', 0.8))
        part('belt', 7, color=leather, pouches=rng.choice([0, 1, 2]), buckle=col('metal'))
        if rng.random() < 0.4:
            part('scarf', 8, color=col(any_of('accent', 'second')))
        if rng.random() < 0.35 and not coat:     # a bag on the hip fights a coat's skirt
            part('bag', 9, style='satchel', color=col('mid_dark', 1.3), strap=leather, side=any_of(1, -1))
    elif theme == 'steampunk':
        part('shirt', 0, color=col(any_of('light', 'mid_light')), sleeve=0.97, tucked=True, collar='high')
        part('trousers', 1, color=col(any_of('dark', 'mid_dark')), baggy=rng.uniform(0.1, 0.3))
        part('boots', 2, color=col('leather', 0.9), height='knee', kind='leather', cuff=True, smooth=0.45)
        part('gloves', 3, color=col('mid', 0.9), kind='leather', cuff=any_of(0.9, 0.75))
        part('vest', 4, color=col(any_of('accent', 'second', 'mid')), open=False, trim=col('metal'))
        if rng.random() < 0.7:
            part('coat', 5, color=col(any_of('dark', 'mid_dark', 'second')), length='hip',
                 open=True, collar=True, sleeve=0.93, trim=col('metal'), flare=0.05)
        if rng.random() < 0.55:
            part('hat', 6, style=any_of('top', 'bowler'), color=col('dark', 0.9), band=col('metal'))
        part('goggles', 7, frame=col('metal'), lens=shade(R['second'], 0.8), strap=leather)
        part('belt', 8, color=leather, pouches=rng.choice([2, 3, 4]), buckle=col('metal'))
    elif theme in ('knight', 'mage'):
        mage = theme == 'mage' or weapon == 'staff'
        tunic = col(any_of('accent', 'second', 'mid'))
        part('shirt', 0, color=tunic, sleeve=0.97, tucked=False, collar='crew', loose=0.6)
        part('trousers', 1, color=col(any_of('dark', 'mid_dark')), baggy=0.15)
        part('boots', 2, color=col('leather', 0.85), height='knee', kind='leather', cuff=True)
        if mage:
            part('coat', 5, color=col(any_of('dark', 'mid_dark', 'second')), length='hip', open=True, collar=False,
                 sleeve=0.97, flare=0.09, trim=col('accent'))
            part('hood', 6, color=col(any_of('dark', 'mid_dark', 'second')))
            part('belt', 7, color=leather, pouches=rng.choice([1, 2]), buckle=col('metal'))
        else:
            part('gloves', 3, color=col('mid', 0.8), kind='leather', cuff=0.75)
            plate = shade(any_of('#9a9ea4', '#b0b4b8', R['mid_light']), 1.0)
            part('plates', 8, color=plate, metal=0.85, smooth=0.55, chest=True, pauldrons=True,
                 bracers=rng.random() < 0.6, greaves=rng.random() < 0.5)
            part('belt', 9, color=leather, pouches=rng.choice([0, 1]), buckle=col('metal'))
            if rng.random() < 0.35:
                part('hood', 6, color=col(any_of('dark', 'mid_dark')))
    elif theme == 'hero':
        suit = col(any_of('second', 'mid_dark', 'dark'))
        trim = col('accent')
        part('shirt', 0, color=suit, sleeve=0.97, tucked=True, collar='high')
        part('trousers', 1, color=suit, baggy=0.05)
        part('boots', 2, color=col(any_of('light', 'accent')), height=any_of('mid', 'knee'), kind='plastic', smooth=0.6, cuff=True)
        part('gloves', 3, color=col(any_of('light', 'accent')), kind='plastic', smooth=0.6, cuff=0.85)
        part('plates', 8, color=trim, metal=0.2, smooth=0.75, kind='plastic', chest=rng.random() < 0.7, pauldrons=True,
             bracers=rng.random() < 0.5, greaves=False)
        part('belt', 9, color=col('dark'), pouches=rng.choice([0, 2]), buckle=trim, width=0.035)
    elif theme == 'noir':
        part('shirt', 0, color=col('light'), sleeve=0.97, tucked=True, collar='crew')
        part('trousers', 1, color=col(any_of('dark', 'mid_dark')), baggy=0.2)
        part('boots', 2, color=col('dark', 0.9), height='ankle', kind='leather', smooth=0.5)
        if rng.random() < 0.5:
            part('gloves', 3, color=col('dark', 0.8), kind='leather', cuff=0.9)
        part('coat', 5, color=col(any_of('mid', 'mid_dark', 'mid_light')), length='hip', open=True,
             collar=True, sleeve=0.95, flare=0.05)
        part('hat', 6, style='bowler', color=col('dark', 1.1), band=col('dark', 0.7))
        part('belt', 7, color=col('dark'), pouches=0, buckle=col('mid_light'))
    elif theme == 'street':
        hood = rng.random() < 0.6
        part('shirt', 0, color=col(any_of('light', 'accent', 'second')), sleeve=0.5, tucked=False, collar='crew', loose=0.5)
        part('trousers', 1, color=col(any_of('mid_dark', 'dark', 'mid')), baggy=rng.uniform(0.5, 0.9), tucked=False)
        part('boots', 2, color=col(any_of('light', 'accent')), height='ankle', kind='plastic', smooth=0.4)
        part('jacket', 5, color=col(any_of('accent', 'second', 'mid')), length='hip', open=rng.random() < 0.5,
             collar=not hood, sleeve=0.95)
        if hood:
            part('hood', 6, color=P[-1]['color'])
        elif rng.random() < 0.5:
            part('hat', 6, style='cap', color=col(any_of('accent', 'second', 'dark')))
        part('bag', 7, style=any_of('backpack', 'satchel'), color=col(any_of('dark', 'mid_dark', 'accent')),
             strap=col('dark'), side=any_of(1, -1))
    elif theme == 'survivor':
        part('shirt', 0, color=col(any_of('mid_light', 'light', 'second')), sleeve=0.97, tucked=False, collar='crew', loose=0.3)
        part('trousers', 1, color=col(any_of('mid_dark', 'dark', 'second')), baggy=rng.uniform(0.2, 0.5), tucked=False)
        part('boots', 2, color=col('leather', 0.8), height=any_of('ankle', 'mid'), kind='leather', cuff=True)
        part('jacket', 5, color=col(any_of('earth', 'mid', 'mid_dark')), length='hip', open=True, collar=True, sleeve=0.95)
        if rng.random() < 0.5:
            part('gloves', 3, color=col('dark'), kind='leather', cuff=0.9)
        part('bag', 7, style='backpack', color=col(any_of('mid_dark', 'earth')), strap=col('dark'))
        part('belt', 8, color=col('leather'), pouches=rng.choice([0, 1]), buckle=col('mid_light'))
    elif theme == 'martial':
        gi = col(any_of('light', 'accent', 'second', 'dark'))
        part('shirt', 0, color=gi, sleeve=any_of(0.62, 0.97), tucked=False, collar='v', loose=0.8)
        part('trousers', 1, color=col(any_of('dark', 'mid_dark')) if rng.random() < 0.6 else gi, baggy=rng.uniform(0.7, 1.0),
             tucked=False)
        part('boots', 2, color=col('dark', 0.8), height='ankle', kind='cloth')
        part('belt', 6, color=col(any_of('accent', 'dark', 'second')), pouches=0, buckle=col('dark'), width=0.06)
        if rng.random() < 0.5:
            part('gloves', 3, color=col('light', 0.95), kind='cloth', cuff=0.88)
    elif theme == 'casual':
        part('shirt', 0, color=col(any_of('accent', 'second', 'light')), sleeve=any_of(0.35, 0.5), tucked=False, loose=0.4)
        part('trousers', 1, color=col(any_of('mid', 'mid_dark', 'second')), length=any_of('shorts', 'long'), baggy=0.3,
             tucked=False)
        part('boots', 2, color=col(any_of('light', 'accent', 'dark')), height='ankle', kind='plastic', smooth=0.4)
        if rng.random() < 0.5:
            part('hat', 6, style='cap', color=col(any_of('accent', 'second')))
        if rng.random() < 0.5:
            part('bag', 7, style='backpack', color=col(any_of('second', 'accent', 'mid')), strap=col('dark'))
    else:   # explorer
        part('shirt', 0, color=col(any_of('light', 'mid_light')), sleeve=any_of(0.6, 0.97), tucked=True, collar='v')
        part('trousers', 1, color=col(any_of('mid', 'mid_dark')), baggy=rng.uniform(0.3, 0.6), pockets=rng.random() < 0.6,
             pocket=col('mid_dark'))
        part('boots', 2, color=col('leather'), height='mid', kind='leather', cuff=True)
        if rng.random() < 0.5:
            part('gloves', 3, color=col('mid', 0.75), kind='leather', cuff=0.88)
        if rng.random() < 0.6:
            part('jacket', 5, color=col(any_of('mid', 'second', 'mid_dark')), length='hip', open=True, sleeve=any_of(0.6, 0.93))
        else:
            part('vest', 4, color=col(any_of('mid', 'second', 'mid_dark')), open=True, pockets=True, pocket=col('mid_dark'))
        if rng.random() < 0.6:
            part('hat', 6, style='wide', color=col(any_of('mid_light', 'mid')), band=col('dark'))
        part('belt', 7, color=leather, pouches=rng.choice([1, 2, 3]), buckle=col('metal'))
        if rng.random() < 0.5:
            part('scarf', 8, color=col(any_of('accent', 'second')))
        part('bag', 9, style=any_of('satchel', 'backpack'), color=col('mid_dark', 1.2), strap=leather, side=any_of(1, -1))
    if any(p['part'] == 'coat' for p in P):
        # a belt goes under a coat, out of sight: over it, the coat's front came 3.8 cm through the belt in a jog
        P[:] = [p for p in P if p['part'] != 'belt']
    grade(P, theme, style)
    contrast(P, R['luma'])
    return P


# moods that call for muted clothes: the palette's accents stay for small things (a band, a scarf, a trim)
SOMBRE = r'brood|melanchol|tense|grim|bleak|oppress|desperat|claustro|somber|sombre|gloom|dread|noir|lonely|cold'


def grade(P, theme, style):
    """Large parts (trousers, a tunic, a coat, a robe, sleeves, a hood) wear the palette's colours muted, in every
    style: a saturated accent goes only to trim and small parts (magenta breeches under mustard sleeves made a knight
    garish). A noir hero, or a sombre mood, mutes everything further, coats and trousers darker: a 'tech-noir'
    palette's neon orange made a detective's coat read as a safety vest."""
    import colorsys
    moods = ' '.join((style or {}).get('moods', [])).lower()
    sombre = theme == 'noir' or bool(re.search(SOMBRE, moods))
    keep = 0.22 if theme == 'noir' else 0.45 if sombre else 1.0     # the share of saturation left on a big part
    big = ('shirt', 'trousers', 'coat', 'jacket', 'vest', 'hood', 'robe', 'tunic', 'breeches', 'sleeves', 'helmet', 'hat')
    for p in P:
        name = p.get('name') or p['part']
        for key in ('color', 'trim', 'pocket', 'band', 'strap', 'detail'):
            c = p.get(key)
            if not isinstance(c, str) or not re.match(r'^#[0-9a-fA-F]{6}$', c):
                continue
            h, l, sat = colorsys.rgb_to_hls(*hexrgb(c))
            if key == 'color' and name in big:
                sat = min(sat * keep, 0.2)
                if name not in ('shirt', 'sleeves'):  # a white shirt is fine; a pale hat or coat read as unfinished
                    l = min(max(l, 0.1), 0.62)
            else:
                sat *= min(1.0, keep * 2.2)
            dark = 0.82 if theme == 'noir' and name in ('coat', 'trousers', 'jacket', 'hat') and l > 0.3 else 1.0
            p[key] = rgbhex(colorsys.hls_to_rgb(h, min(l * dark, 0.88), sat))


def contrast(P, luma):
    """Layers that touch must read apart: an outer layer within 0.1 of the lightness of the one under it is moved
    darker (or lighter, when it is dark already). Shirt / vest / jacket / coat, trousers / coat, trousers / boots."""
    by = {p['part']: p for p in P}

    def skinlike(h):
        r, g, b = hexrgb(h)
        return r > g > b and 0.12 < r - b < 0.5 and 0.3 < luma(h) < 0.75
    # a sleeve the colour of skin reads as a bare arm: such a shirt goes nearly white
    for name in ('shirt', 'gloves'):
        if name in by and skinlike(by[name].get('color', '#000000')):
            by[name]['color'] = shade(by[name]['color'], 1.7 if name == 'shirt' else 0.45)
    pairs = [('shirt', 'vest'), ('shirt', 'jacket'), ('shirt', 'coat'), ('vest', 'coat'), ('vest', 'jacket'),
             ('trousers', 'coat'), ('trousers', 'jacket'), ('trousers', 'boots'), ('trousers', 'shirt')]
    for under, over in pairs:
        if under in by and over in by and 'color' in by[under] and 'color' in by[over]:
            a, b = by[under]['color'], by[over]['color']
            if abs(luma(a) - luma(b)) < 0.1:
                # away from the layer under it, the way it already leans (dark boots under dark trousers get darker)
                darker = luma(b) < luma(a) or (luma(b) == luma(a) and luma(a) > 0.3) or over == 'boots'
                by[over]['color'] = shade(b, 0.62) if darker and luma(b) > 0.06 else shade(b, 1.55)


def prop_recipe(kind, theme, R, rng):
    """A held prop's shape and colours."""
    metal = '#9ea3a8' if theme not in ('steampunk',) else R['metal']
    style = {'pistol': 'revolver' if theme in ('frontier', 'steampunk', 'noir') else 'modern',
             'tool': 'wrench' if theme in ('steampunk', 'street', 'hero') else 'pick'}.get(kind, '')
    return {'kind': kind, 'style': style, 'hand': 'right', 'name': kind.title(),
            'colors': {'metal': metal, 'dark': shade(R['dark'], 0.9), 'wood': shade(R['dark'], 1.7) if theme != 'hero' else R['mid_dark'],
                       'accent': R['metal'] if theme in ('steampunk', 'knight', 'frontier', 'mage') else R['accent'],
                       'gem': R['accent'], 'glass': '#ffd66b'}}


# A pack with no slot table: the first clip whose name matches, shortest name first. (slot, has, has not)
GUESS = [
    ('idle', r'(^|_)idle', r'crouch|sit|talk|torch|pistol|sword|swim|aim|spell|combat|rifle|bow|block|jump|air'),
    ('walk', r'(^|_)walk', r'back|left|right|strafe|crouch|formal|sneak|injur|carry'),
    ('run', r'(^|_)(run|jog|gallop|trot|canter)', r'back|left|right|strafe|jump|stop|turn|slide'),
    ('sprint', r'sprint|fast_?run', r'jump|stop'),
    ('jump_start', r'jump_?(start|up|begin|launch)|^jump$', r'land'),
    ('jump_air', r'jump_?(loop|air|idle|mid)|in_?air|(^|_)fall', r'land|death|back|start'),
    ('jump_land', r'land|jump_?(down|end|stop|finish)', r'hard|roll'),
    ('attack', r'attack|slash|punch|melee|swing|kick|bite|strike|shoot|fire', r'idle|combo|heavy|react'),
    ('hit', r'(^|_)(hit|hurt|damage|impact|flinch)|react', r'head|attack'),
    ('death', r'death|(^|_)die|dying|dead', r'idle'),
    ('roll', r'roll|dodge', r'land'),
    ('dash', r'dash', r''),
    ('interact', r'interact|(^|_)use|press|button', r''),
    ('pickup', r'pick_?up', r''),
    ('reload', r'reload', r'empty'),
    ('reload_empty', r'reload_?empty', r''),
    ('shoot', r'shoot|fire', r'idle|aim'),
    ('draw', r'draw|equip', r'un'),
    ('holster', r'holster|unequip', r''),
    ('victory', r'victory|cheer|celebrat|dance|(^|_)win', r''),
    ('defeat', r'defeat|(^|_)lose|sad|cry', r''),
    ('emote', r'emote|wave|taunt', r''),
    ('sit', r'sit(ting)?_?idle|(^|_)sit$', r'enter|exit'),
    ('attack_2', r'attack_?0?2|punch_cross|kick', r''),
    ('attack_3', r'attack_?0?3', r''),
    ('hit_2', r'hit_?(head|0?2|heavy)', r''),
    # fallbacks, tried only when the slot found nothing above: a pack whose only fast gait is a sprint (Kenney), a
    # creature whose attack is a bite or a claw
    ('run', r'sprint|fast_?run|(^|_)dash', r'jump|stop'),
    ('attack', r'bite|claw|peck|swipe|headbutt|ram|sting|stab|cast|throw', r'idle|react'),
    ('hit', r'(^|_)(get_?hit|struck|stagger|knock)', r'attack'),
]


def die(msg, code=1):
    print(f'characters: {msg}', file=sys.stderr)
    sys.exit(code)


class Steps:
    """Wall time of each step: printed as it ends, and again as one table."""

    def __init__(self):
        self.rows = []
        self.t0 = time.time()

    def run(self, name, fn, *args):
        t = time.time()
        out = fn(*args)
        self.add(name, time.time() - t)
        return out

    def add(self, name, seconds, quiet=False):
        self.rows.append((name, seconds))
        if not quiet:
            print(f'  {name}: {seconds:.1f} s')

    def table(self):
        width = max(len(n) for n, _ in self.rows + [('total', 0)])
        print('timing')
        for name, s in self.rows:
            print(f'  {name:<{width}}  {s:6.1f} s')
        print(f'  {"total":<{width}}  {time.time() - self.t0:6.1f} s')


# --- the game -------------------------------------------------------------------------------------------------------

def spec_names(game):
    """Every character spec of a game: Assets/Characters/<Name>/<Name>.character.json and nothing else (CharacterSpec.Names
    in Unity uses the same rule)."""
    folder = game / 'Assets' / 'Characters'
    return sorted(d.name for d in folder.iterdir() if d.is_dir() and (d / f'{d.name}.character.json').is_file()) \
        if folder.is_dir() else []


def games_folder():
    return Path(os.environ.get('UNITY_FORGE_GAMES') or Path.home() / 'UnityGames')


def find_game(given):
    """The game folder: a path, or a slug under the games folder."""
    root = Path(given).expanduser()
    if not (root / 'assets.manifest.json').is_file() and (games_folder() / given / 'assets.manifest.json').is_file():
        root = games_folder() / given
    root = root.resolve()
    if not (root / 'assets.manifest.json').is_file():
        die(f'{root}: not a game repo (no assets.manifest.json)', 2)
    return root


def project_name(game):
    tools = sorted((game / 'Assets' / 'Editor' / 'Tools').glob('*.EditorTools.asmdef'))
    if not tools:
        die(f'no Assets/Editor/Tools/<Project>.EditorTools.asmdef in {game}: not a unity-forge game', 2)
    return tools[0].name[:-len('.EditorTools.asmdef')]


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


LICENCE_KEY = ('name', 'author', 'source', 'licence', 'redistribution')


def licence_clash(game, entry):
    """Stops when a file of the entry is already recorded under another licence or redistribution."""
    manifest = json.loads((game / 'assets.manifest.json').read_text(encoding='utf-8'))
    for x in manifest.get('assets', []):
        clash = [f for f in entry['files'] if f in x.get('files', [])]
        if clash and (x.get('licence') != entry['licence'] or x.get('redistribution') != entry['redistribution']):
            die(f'{clash[0]} is already recorded under "{x.get("name")}" ({x.get("licence")}, redistribution: '
                f'{x.get("redistribution", "not said")}). A file has one licence: remove that entry, its notice and the '
                f'file first, or keep the new copy in another folder.')


def record(game, entry, notice):
    """One pack into assets.manifest.json and Docs/ThirdPartyNotices.md. Entries are kept apart by name, author,
    source, licence and redistribution: a pack under another licence never lands in an existing entry. A file already
    recorded under another licence stops it. notice(files) is the credit for the files this call recorded."""
    path = game / 'assets.manifest.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    manifest.setdefault('assets', [])
    licence_clash(game, entry)
    same = next((x for x in manifest['assets'] if all(x.get(k) == entry.get(k) for k in LICENCE_KEY)), None)
    added = [f for f in entry['files'] if f not in (same or {}).get('files', [])]
    if same:
        same.setdefault('files', []).extend(added)
        if entry['used_for'] not in same.get('used_for', ''):
            same['used_for'] = (same.get('used_for', '') + '; ' + entry['used_for']).strip('; ')
        if 'clips' in entry:
            same['clips'] = max(entry['clips'], same.get('clips', 0))
    else:
        manifest['assets'].append(entry)
    write_text(path, json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
    if added:
        notices = game / 'Docs' / 'ThirdPartyNotices.md'
        notices.parent.mkdir(exist_ok=True)
        with notices.open('a', encoding='utf-8', newline='\n') as f:
            f.write(notice(added))
    return added


def remote_visibility(game):
    """('none' | 'public' | 'private' | 'unknown', detail) for the game's origin on GitHub. Only a read: gh when it is
    signed in, else one anonymous request (GitHub answers 200 for a public repo, 404 for a private or missing one)."""
    try:
        r = subprocess.run([shutil.which('git') or 'git', '-C', str(game), 'remote', 'get-url', 'origin'],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return 'unknown', 'git not found'
    url = r.stdout.decode('utf-8', 'replace').strip()
    if r.returncode != 0 or not url:
        return 'none', 'no origin remote'
    m = re.search(r'github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$', url)
    if not m:
        return 'unknown', f'{url} is not on GitHub, so this tool cannot check it'
    full = f'{m[1]}/{m[2]}'
    gh = shutil.which('gh')
    if gh:
        r = subprocess.run([gh, 'repo', 'view', full, '--json', 'visibility', '--jq', '.visibility'],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        answer = r.stdout.decode('utf-8', 'replace').strip().lower()
        if r.returncode == 0 and answer in ('public', 'private', 'internal'):
            return ('public' if answer == 'public' else 'private'), full
    try:
        req = urllib.request.Request(f'https://api.github.com/repos/{full}', headers={'User-Agent': 'unity-forge characters.py'})
        with urllib.request.urlopen(req, timeout=20) as resp:
            return ('private' if json.load(resp).get('private') else 'public'), full
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return 'private', f'{full} (not visible without signing in)'
        return 'unknown', f'{full}: GitHub answered {e.code}; try again later'
    except (OSError, ValueError) as e:
        return 'unknown', f'{full}: {getattr(e, "reason", e)}; try again when GitHub answers'


def private_only(game):
    manifest = json.loads((game / 'assets.manifest.json').read_text(encoding='utf-8'))
    return [x.get('name', '?') for x in manifest.get('assets', []) if x.get('redistribution') == 'private-only']


def refuse_public(game, what):
    """Stops when the game's repo is public, or when that cannot be told: a private-only pack may never reach one."""
    state, detail = remote_visibility(game)
    if state == 'public':
        die(f'{detail} is a PUBLIC GitHub repo: {what} may only be committed to a private one. Make the repo private '
            f'(gh repo edit {detail} --visibility private), or use a CC0 pack (characters.py packs).')
    if state == 'unknown':
        die(f'cannot tell whether the game\'s remote is private ({detail}): {what} may only be committed to a private repo.')
    return state, detail


# --- reading clip names without Blender or Unity --------------------------------------------------------------------

def short(take):
    """'Armature|Idle_Loop' -> 'Idle_Loop': the name the Unity importer gives the clip."""
    return take.rsplit('|', 1)[-1]


def file_clip(path):
    """The clip a one-take file holds, from its name: 'Human@Run_Forward.fbx' -> 'Run_Forward'."""
    stem = Path(path).stem
    return stem.split('@', 1)[1] if '@' in stem else stem


def take_names(path):
    """The animation takes in an FBX (binary or text) or a glTF / GLB, in file order."""
    data = Path(path).read_bytes()
    suffix = Path(path).suffix.lower()
    names = []
    if suffix in ('.glb', '.gltf'):
        if data[:4] == b'glTF':
            (length,) = struct.unpack_from('<I', data, 12)
            data = data[20:20 + length]
        try:
            names = [a.get('name') or f'animation_{i}' for i, a in enumerate(json.loads(data.decode('utf-8')).get('animations', []))]
        except ValueError:
            names = []
    elif data[:18] == b'Kaydara FBX Binary':
        mark = b'\x00\x01AnimStack'   # a string property: 'S', its length, then 'name\0\1AnimStack'
        at = data.find(mark)
        while at >= 0:
            for n in range(1, 256):
                start = at - n
                if start < 5 or data[start - 5:start - 4] != b'S':
                    continue
                if struct.unpack_from('<I', data, start - 4)[0] == n + len(mark):
                    names.append(data[start:at].decode('utf-8', 'replace'))
                    break
            at = data.find(mark, at + 1)
    else:
        names = [m.decode('utf-8', 'replace') for m in re.findall(rb'AnimationStack:\s*\d+,\s*"AnimStack::([^"]*)"', data)]
    seen = []
    for n in names:
        if n not in seen:
            seen.append(n)
    return seen


def clip_names(path):
    """The clips Unity will make from a file: one per take; a file with one take is named after the file."""
    takes = [short(t) for t in take_names(path)]
    return [file_clip(path)] if len(takes) == 1 else takes


# --- the cache ------------------------------------------------------------------------------------------------------

def cache_root():
    return Path(os.environ.get('UNITY_FORGE_CACHE') or Path.home() / '.cache' / 'unity-forge') / 'characters'


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def cached(key):
    """The cache record of a pack, or None. Every file is checked against the hash taken when it was seeded."""
    folder = cache_root() / key
    try:
        info = json.loads((folder / 'pack.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    for name, digest in info.get('files', {}).items():
        if not (folder / name).is_file() or sha256(folder / name) != digest:
            die(f'the cache copy of {key} is damaged ({folder / name}): delete {folder} and seed it again')
    info['folder'] = folder
    return info


def how_to_seed(key):
    p = PACKS[key]
    return (f'{key} ({p["name"]}) is not on this machine. Its source has no plain download link.\n'
            f'  1. The first download is a person\'s: {p["download"]} ({p["access"]}).\n'
            f'     The file is "{p["zip"]}". Never script that page, a login or a mirror.\n'
            f'  2. python3 "{HERE}" seed {key} "<the zip, or its unpacked folder>"\n'
            f'Then run this again: the cache ({cache_root()}) serves every game on this machine.')


def images_in(data):
    """Texture file names (lower case) a model file points at: the ones to keep beside it."""
    return {m.decode('utf-8', 'replace').lower() for m in re.findall(rb'([\w.\- ]+\.(?:png|jpe?g|tga))', data, re.I)}


def buffers_in(data):
    """The .bin files a .gltf names."""
    return {m.decode('utf-8', 'replace').lower() for m in re.findall(rb'"uri"\s*:\s*"([^"/\\]+\.bin)"', data)}


def cmd_seed(a):
    """Copies a pack's models, the images they name, and its licence text from a zip or folder a person downloaded
    into the cache. Only data files are read, each kept under its own base name: nothing from the download is ever
    run, unpacked as it is, or written under a path it chose."""
    if a.key not in PACKS:
        die(f'unknown pack {a.key}: known keys are {", ".join(PACKS)}', 2)
    pack = PACKS[a.key]
    src = Path(a.path).expanduser()
    t = time.time()
    members = {}   # lower-case base name -> (rank, base name, read)

    def offer(rel, read):
        base = rel.replace('\\', '/').rstrip('/').rsplit('/', 1)[-1]   # brackets, spaces, any script: only the name
        low = base.lower()
        is_licence = any(fnmatch.fnmatchcase(low, pat.lower()) for pat in pack['licence_files'])
        if not (low.endswith(DATA) or is_licence) or base.startswith('.'):
            return
        # the same file ships once per engine: the copy made for Unity (its normal maps are OpenGL style), else one made
        # for no engine in particular, else any
        where = rel.lower()
        rank = 0 if 'unity' in where else 2 if re.search(r'godot|unreal|(^|[^a-z])ue([^a-z]|$)|gltf', where) else 1
        if '/legacy/' in '/' + where:      # an older version kept beside the current one (the outfits zip's Legacy/)
            return
        if pack.get('parts', {}).get('prefer') and pack['parts']['prefer'] in where:
            rank -= 1
        if low not in members or rank < members[low][0]:
            members[low] = (rank, base, read)

    if src.is_dir():
        for f in sorted(src.rglob('*')):
            if f.is_file() and not f.is_symlink():
                offer(f.relative_to(src).as_posix(), f.read_bytes)
    elif src.is_file() and zipfile.is_zipfile(str(src)):
        z = zipfile.ZipFile(str(src))
        for info in z.infolist():
            if not info.is_dir():
                offer(info.filename, lambda info=info: z.read(info))
    else:
        die(f'{src}: not a folder and not a zip')

    def named(base, patterns):
        return any(fnmatch.fnmatchcase(base.lower(), pat.lower()) for pat in patterns)

    models = [m for m in members.values() if m[1].lower().endswith(MODELS) and named(m[1], pack['files'])]
    if not models:
        die(f'{src} holds none of {", ".join(pack["files"])}: is it the {pack["name"]} download ({pack["zip"]})?')
    licences = [m for m in members.values() if named(m[1], pack['licence_files'])]
    if not licences:
        die(f'{src} holds no licence text ({", ".join(pack["licence_files"])}): a pack is only taken with its licence')
    keep = {m[1].lower() for m in models + licences}
    for _, base, read in models:
        data = read()
        keep |= {n for n in images_in(data) if n in members}
        keep |= {n.lower() for n in pack.get('extras', {}).get(base, []) + pack.get('extras', {}).get('*', []) if n.lower() in members}
        if base.lower().endswith('.gltf'):
            keep |= {n for n in buffers_in(data) if n in members}
    missing = sorted({n for _, base, _r in models for n in pack.get('extras', {}).get(base, []) + pack.get('extras', {}).get('*', [])
                      if n.lower() not in members})
    folder = cache_root() / a.key
    files = seed_folder(folder, a.key, pack['name'], src.name, [members[low] for low in sorted(keep)])
    if pack.get('parts'):
        extra = [m for m in members.values() if named(m[1], pack['parts']['files'])]
        textures = set()
        for _, base, read in extra:
            textures |= {n for n in images_in(read()) if n in members}
        extra += [members[n] for n in sorted(textures)] + licences
        got = seed_folder(cache_root() / f'{a.key}-parts', f'{a.key}-parts', pack['name'] + ', parts', src.name, extra)
        print(f'{a.key}-parts: {sum(f.lower().endswith(MODELS) for f in got)} models (hairstyles) for the dress step')
    size = sum((folder / f).stat().st_size for f in files)
    n_models = sum(f.lower().endswith(MODELS) for f in files)
    n_images = sum(f.lower().endswith(('.png', '.jpg', '.jpeg', '.tga')) for f in files)
    takes = ', '.join(f'{m[1]} {len(take_names(folder / m[1]))} takes' for m in models)
    print(f'{a.key}: {len(files)} files ({n_models} models, {n_images} images, the licence), {size / 1e6:.1f} MB in '
          f'{folder} ({time.time() - t:.1f} s); {takes}')
    if missing:
        print(f'note: {src.name} lacks {", ".join(missing)}: the body keeps the skin its file names')


def seed_folder(folder, key, name, seeded_from, members):
    """Writes members (rank, base name, read) into a cache folder with its pack.json; a folder that already holds the
    same files is left as it is (a game may be reading it)."""
    data = {base: read() for _, base, read in members}
    digests = {base: hashlib.sha256(b).hexdigest() for base, b in data.items()}
    try:
        old = json.loads((folder / 'pack.json').read_text(encoding='utf-8'))
        if old.get('files') == digests and all((folder / b).is_file() for b in digests):
            return digests
    except (OSError, ValueError):
        pass
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for base, b in data.items():
        (folder / base).write_bytes(b)
    info = {'key': key, 'name': name, 'seeded_from': seeded_from, 'seeded': time.strftime('%Y-%m-%d'), 'files': digests}
    write_text(folder / 'pack.json', json.dumps(info, indent=2) + '\n')
    return digests


def cmd_packs(a):
    print(f'cache: {cache_root()}')
    for key, p in PACKS.items():
        info = cached(key)
        state = f'cached {info["seeded"]} ({len(info["files"])} files)' if info else 'not cached'
        print(f'{key}\t{p["kind"]}\t{p["rig"]}\t{CC0["licence"]}\t{state}\t{p["name"]}, {p["author"]}\t{p["download"]}'
              f'\t{p["about"]}')
    print('not cached: the first download is a person\'s, in a browser (itch.io, pay what you want, 0 is fine; or the '
          'agent in the person\'s own browser, with their consent); then: characters.py seed <key> "<zip or folder>"')


def split_key(key):
    base, _, pick = key.partition(':')
    return base, pick


def default_body(game, pack):
    """One of a pack's bodies, chosen by the game's slug: stable for a game, different across games."""
    bodies = pack.get('bodies') or pack['files'][:1]
    return bodies[int(hashlib.sha256(game.name.encode('utf-8')).hexdigest(), 16) % len(bodies)]


def fetch_pack(game, key, used_for):
    """A cached pack into the game: (the files copied, repo-relative; the model among them). Manifest and credits written."""
    base, pick = split_key(key)
    if base not in PACKS:
        die(f'unknown pack {base}: known keys are {", ".join(PACKS)} (a pack of your own: characters.py adopt)', 2)
    pack = PACKS[base]
    if pack['kind'] == 'outfit':
        die(f'{base} is an outfit pack: the dress step takes its parts (characters.py add --outfit <theme>), it is not a body', 2)
    info = cached(base)
    if not info:
        die(how_to_seed(base))
    names = sorted(info['files'])
    models = [n for n in names if n.lower().endswith(MODELS)]
    want = (pick + Path(pack['files'][0]).suffix) if pick and not pick.lower().endswith(MODELS) else (pick or default_body(game, pack))
    model = next((n for n in models if n.lower() == want.lower()), None)
    if model is None:
        die(f'{base} has no {want}: it holds {", ".join(models)} ({base}:<name> picks one)')
    images = images_in((info['folder'] / model).read_bytes()) | {n.lower() for n in pack.get('extras', {}).get(model, [])}
    take = [model] + [n for n in names if n.lower() in images and not n.lower().endswith(MODELS)]
    take += [n for n in names if any(fnmatch.fnmatchcase(n.lower(), pat.lower()) for pat in pack['licence_files'])]
    dest = game / 'Assets' / 'ThirdParty' / pack['folder']
    dest.mkdir(parents=True, exist_ok=True)
    rels = []
    for n in take:
        if not (dest / n).exists():
            shutil.copyfile(str(info['folder'] / n), str(dest / n))
        rels.append((dest / n).relative_to(game).as_posix())
    clips = len(take_names(dest / model))
    version = f'Standard (free) download, cached {info["seeded"]} from {info["seeded_from"]}'
    changes = 'only the files listed are copied from the pack, unchanged; imported and restyled by the character spec'
    entry = {'name': pack['name'], 'source': pack['source'], 'url': pack['page'], 'author': pack['author'],
             'licence': CC0['licence'], 'licence_url': CC0['licence_url'], 'store': False, 'version': version,
             'files': rels, 'used_for': used_for, 'changes': changes, 'kind': pack['kind'], 'rig': pack['rig'],
             'clips': clips, 'redistribution': 'public'}

    def notice(files):
        return (f"\n## {pack['name']}\n\n{pack['author']}, {pack['page']}. {CC0['licence']} ({CC0['licence_url']}). "
                f"Files: {', '.join('`' + r + '`' for r in files)}. Used for {used_for}. Changes: {changes}.\n")
    record(game, entry, notice)
    if pack.get('bodies') and not pick:
        print(f'  body: {model}, chosen by the game\'s name among {", ".join(Path(b).stem for b in pack["bodies"])} '
              f'({base}:<name> picks another)')
    return rels, rels[0]


def cmd_get(a):
    game = find_game(a.game)
    for key in a.keys:
        t = time.time()
        rels, model = fetch_pack(game, key, a.used_for)
        print(f'{model}\t{CC0["licence"]}\t{PACKS[split_key(key)[0]]["author"]}\t{len(rels)} files\t({time.time() - t:.1f} s)')


# --- adopt ----------------------------------------------------------------------------------------------------------

SOURCES = {'mixamo': ('Mixamo', 'Adobe', 'https://www.mixamo.com/'),
           'assetstore': ('Unity Asset Store', '', 'https://assetstore.unity.com/'),
           'other': ('', '', '')}


def cmd_adopt(a):
    game = find_game(a.game)
    t = time.time()
    src = Path(a.path).expanduser()
    if not src.exists() and (game / a.path).exists():
        src = game / a.path
    if not src.exists():
        die(f'{src}: no such file or folder')
    src = src.resolve()
    if a.public:
        state, detail = 'not checked', '--public'
    else:
        state, detail = refuse_public(game, f'a {a.source} pack')
    source_name, author, url = SOURCES[a.source]
    name = a.name or (src.stem if src.is_file() else src.name)
    author = a.author or author or 'unknown'

    def keep(f):   # models, textures, clips and the licence text: data only
        low = f.name.lower()
        return low.endswith(DATA + ('.anim',)) or bool(re.search(r'licen[cs]e|readme|eula|terms', low) and low.endswith(('.txt', '.md', '.pdf', '.rtf')))

    files = [f for f in ([src] if src.is_file() else sorted(src.rglob('*'))) if f.is_file() and keep(f)]
    models = [f for f in files if f.suffix.lower() in MODELS]
    anims = [f for f in files if f.suffix.lower() == '.anim']
    if not models and not anims:
        die(f'{src} holds no model or clip (.fbx, .glb, .gltf, .anim)')
    if game == src or game in src.parents:
        if (game / 'Assets') not in src.parents:
            die(f'{src} is in the game but not under Assets/')
        plan = [(f, f) for f in files]   # already in the project (an Asset Store import): recorded where it is
    else:
        def tidy(text, fallback):
            return re.sub(r'[^A-Za-z0-9]+', '', text.title()) or fallback
        dest = game / 'Assets' / 'ThirdParty' / tidy(a.author or source_name, 'Adopted') / tidy(name, 'Pack')
        plan = [(f, dest / (f.name if src.is_file() else f.relative_to(src))) for f in files]
    rels = [out.relative_to(game).as_posix() for _, out in plan]
    clips = sum(len(take_names(f)) for f in models) + len(anims)
    kind = a.kind or ('animation' if clips else 'character')
    redistribution = 'public' if a.public else 'private-only'
    changes = 'copied as downloaded; imported and restyled by the character spec'
    entry = {'name': name, 'source': source_name or a.source, 'url': a.url or url, 'author': author, 'licence': a.licence,
             'licence_url': a.licence_url, 'store': a.source == 'assetstore', 'version': f'adopted {time.strftime("%Y-%m-%d")}',
             'files': rels, 'used_for': a.used_for, 'changes': changes, 'kind': kind, 'rig': a.rig, 'clips': clips,
             'redistribution': redistribution}
    licence_clash(game, entry)   # before a file is copied
    for f, out in plan:
        if out != f and not out.exists():
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(f), str(out))
    rule = ('It may be committed to a public repo.' if a.public else
            'Private-only: it may ship inside the built game; its files may be committed only to a private repo.')

    def notice(files):
        listed = ', '.join('`' + r + '`' for r in files[:12]) + (f' and {len(files) - 12} more' if len(files) > 12 else '')
        return (f"\n## {name}\n\n{author}, {entry['url'] or 'downloaded by the owner'}. Source: {entry['source']}. "
                f"{a.licence}{' (' + a.licence_url + ')' if a.licence_url else ''}. {rule} Files: {listed}. "
                f"Used for {a.used_for}. Changes: {changes}.\n")
    if not record(game, entry, notice):
        print('note: every one of these files was already recorded with this licence: no new notice')
    where = rels[0] if len(rels) == 1 else os.path.commonpath(rels) + '/'
    print(f'{where}\t{a.licence}\t{author}\t{len(rels)} files, {clips} clips\t{kind}, {a.rig}\tredistribution: {redistribution}'
          f'\tremote: {state} ({detail})\t({time.time() - t:.1f} s)')
    if state == 'none':
        print('no GitHub remote yet: when you create one, keep it private (this pack is private-only)')


# --- sets -----------------------------------------------------------------------------------------------------------

def slot_list(genre, tier):
    """[(slot id, the tier that brings it)] for a genre, up to a tier."""
    out = []
    for t in TIERS[:TIERS.index(tier) + 1]:
        out += [(s, t) for s in GENRES[genre][t] if s not in [x for x, _ in out]]
    return out


def wiring(genre, tier, slot):
    """(wire, parameter, layer) of a slot in a genre at a tier: from tier s on, the genre's 'upper' slots are actions
    on the upper-body layer, and the attacks there share the parameter Attack (a combo)."""
    wire, _loop, param, _s, _n = SLOTS[slot]
    if TIERS.index(tier) >= 1 and slot in GENRES[genre].get('upper', []):
        return 'action', ('Attack' if slot.startswith('attack') else param), 'upper'
    return wire, param, ''


def mirror_of(slot):
    """The slot whose clip, mirrored, fills this one: walk_right <- walk_left; a second death is the first one
    mirrored (it falls to the other side). None for a slot with no such source."""
    if slot.endswith('_right'):
        return slot[:-len('_right')] + '_left'
    return {'death_2': 'death'}.get(slot)


def cmd_sets(a):
    g = GENRES[a.genre]
    rows = slot_list(a.genre, a.tier)
    optional = set(g.get('optional', []))
    if a.json:
        print(json.dumps({'genre': a.genre, 'tier': a.tier, 'rig': g['rig'], 'profile': g['profile'], 'note': g['note'],
                          'slots': [{'id': s, 'tier': t, 'wire': wiring(a.genre, a.tier, s)[0], 'loop': SLOTS[s][1],
                                     'parameter': wiring(a.genre, a.tier, s)[1], 'layer': wiring(a.genre, a.tier, s)[2] or 'base',
                                     'seconds': SLOTS[s][3], 'note': SLOTS[s][4],
                                     'blocks_add': t == 'm' and s not in optional} for s, t in rows]}, indent=2))
        return
    wired = [s for s, _ in rows if SLOTS[s][0] != 'later']
    print(f'{a.genre}, tier {a.tier} ({TIER_NAMES[a.tier]}): {len(rows)} slots, {len(wired)} wired by the builder; '
          f'usual rig: {g["rig"]}')
    print('slot\ttier\tloop\twire\tlayer\tparameter\tseconds\tnote')
    for s, t in rows:
        wire, param, layer = wiring(a.genre, a.tier, s)
        _w, loop, _p, seconds, note = SLOTS[s]
        tag = ' (optional: never stops add)' if t == 'm' and s in optional else ''
        print(f'{s}\t{t}\t{"loop" if loop else "once"}\t{wire}\t{layer or "base"}\t{param}\t{seconds}\t{note}{tag}')
    print(f'note: {g["note"]}')
    print('timings (s, fixed duration): ' + ', '.join(f'{k} {v}' for k, v in g['profile'].items()))
    print('All clips are in place: the game\'s motor moves the body (a turn gives its root rotation to the motor). A '
          'tier m slot with no clip stops `add`; any other slot a pack lacks is built in Blender when the pack has a '
          'recipe (the default pack does: strafes, turns, directional hits, a second death), mirrored from its left '
          'side, or left out with a note. "later" slots are for the design doc and the pack choice: the builder '
          'leaves them out.')


# --- the spec -------------------------------------------------------------------------------------------------------

def norm(name):
    return re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')


def guess(slot, names, taken=()):
    """The clip a slot most likely is, by name; never one in taken (a gait another blend tree child already has)."""
    for s, has, has_not in GUESS:
        if s != slot:
            continue
        hits = [n for n in names if n not in taken and re.search(has, norm(n)) and not (has_not and re.search(has_not, norm(n)))]
        if hits:
            return sorted(hits, key=lambda n: (len(n), n))[0]
    return None


def resolve_slots(slots, sources, table, chosen):
    """slot id -> (clip, source file) from --slot, then the pack's table, then a guess from the clip names."""
    by_source = [(src, clip_names_of) for src, clip_names_of in sources]
    out = {}
    for slot in slots:
        found = None
        candidates = [chosen[slot]] if slot in chosen else table.get(slot, [])
        for want in candidates:
            for src, names in by_source:
                hit = next((n for n in names if n.lower() == want.lower()), None)
                if hit:
                    found = (hit, src)
                    break
            if found:
                break
        if not found and slot not in chosen:
            for src, names in by_source:
                # two children of the Speed tree on one clip break it: a guessed gait takes a clip no other gait has
                taken = {f[0] for s, f in out.items() if f and f[1] == src and SLOTS[s][0] == 'locomotion'} \
                    if SLOTS[slot][0] == 'locomotion' else set()
                hit = guess(slot, names, taken)
                if hit:
                    found = (hit, src)
                    break
        out[slot] = found
    return out


def manifest_entry_for(game, rel):
    manifest = json.loads((game / 'assets.manifest.json').read_text(encoding='utf-8'))
    for x in manifest.get('assets', []):
        if any(rel == f or rel.startswith(f.rstrip('/') + '/') for f in x.get('files', [])):
            return x
    return None


def install_tools(game, update=False):
    """The template's character tools into a game made before the kit had them (or again with --update-tools)."""
    project = project_name(game)
    done = []
    # The character tools are the kit's, never edited in a game: when any file differs from the kit's (or is missing
    # from a game that has the others), every file is brought up to the kit's. Half an update does not compile.
    stale = []
    if not update:
        for rel in TOOLS:
            src = KIT / 'templates' / 'unity-game' / rel
            if not (game / rel).is_dir():
                continue
            for f in sorted(src.rglob('*')):
                if not f.is_file() or f.name == '.DS_Store':
                    continue
                out = game / rel / f.relative_to(src).as_posix().replace('__PROJECT__', project)
                text = f.read_text(encoding='utf-8').replace('__PROJECT__', project).replace('\r\n', '\n')
                if not out.exists() or out.read_text(encoding='utf-8', errors='replace').replace('\r\n', '\n') != text:
                    stale.append(out.relative_to(game).as_posix())
        if stale:
            print(f'  the game\'s character tools differ from the kit\'s: updating them all ({len(stale)} changed: '
                  + ', '.join(Path(x).name for x in stale) + ')')
            update = True
    for rel in TOOLS:
        src = KIT / 'templates' / 'unity-game' / rel
        if not src.is_dir():
            die(f'the kit has no {src}: run characters.py from the unity-forge kit')
        for f in sorted(src.rglob('*')):
            if not f.is_file() or f.name == '.DS_Store':
                continue
            out = game / rel / f.relative_to(src).as_posix().replace('__PROJECT__', project)
            text = f.read_text(encoding='utf-8').replace('__PROJECT__', project).replace('\r\n', '\n')
            if out.exists() and (not update or out.read_text(encoding='utf-8', errors='replace').replace('\r\n', '\n') == text):
                continue
            write_text(out, text)
            done.append(out.relative_to(game).as_posix())
    return done


# Exit codes of an editor that died, not of a step that failed: a signal on macOS and Linux (negative; 128 + n through a
# shell), an access violation on Windows (0xC0000005, unsigned or signed).
CRASH_CODES = (134, 139, 245, 0xC0000005, 0xC0000005 - (1 << 32), 0xC0000409, 0xC0000409 - (1 << 32))


def crashed(code):
    return code < 0 or code in CRASH_CODES


def runner(game):
    """The game's own runner, Scripts/forge.py, or a stop that says exactly how to bring an older game up to date."""
    path = game / 'Scripts' / 'forge.py'
    text = path.read_text(encoding='utf-8', errors='replace') if path.is_file() else ''
    if "'step'" in text and "'compile'" in text:
        return path
    old = sorted(p.name for p in (game / 'Scripts').glob('*.ps1')) if (game / 'Scripts').is_dir() else []
    why = (f'its Scripts/forge.py is older than the kit\'s and has no "step" command' if text else
           f'it has no Scripts/forge.py' + (f' (it was made with the PowerShell runner: {", ".join(old)})' if old else ''))
    die(f'{game.name}: {why}. The character step runs through the game\'s own runner. Update the game, then run this again:\n'
        f'  cp "{KIT / "tools" / "forge.py"}" "{path}"\n'
        f'  git -C "{game}" add Scripts/forge.py && git -C "{game}" commit -m "Update the game runner to the kit\'s forge.py"\n'
        + (f'  (Scripts/*.ps1 may stay or go: nothing in the kit calls them any more)\n' if old else '')
        + f'On Windows write copy for cp, and python for python3.', 2)


def run_once(cmd, env, what):
    """A runner command; once more when the editor itself crashed. Its exit code."""
    code = subprocess.run(cmd, env=env).returncode
    if crashed(code):
        print(f'{what}: the editor crashed (exit code {code}); running it once more')
        code = subprocess.run(cmd, env=env).returncode
    return code


def code_hash(game):
    """A hash of what a compile reads: every script and assembly definition under Assets/, and the package manifest."""
    h = hashlib.sha256()
    files = sorted(p for p in (game / 'Assets').rglob('*') if p.suffix in ('.cs', '.asmdef', '.asmref') and p.is_file())
    for p in files + [game / 'Packages' / 'manifest.json']:
        if p.is_file():
            h.update(p.relative_to(game).as_posix().encode('utf-8'))
            h.update(p.read_bytes())
    return h.hexdigest()


def run_unity(game, names, strip, steps, method=PIPELINE, kind='report', env=None, strict=False):
    """The character pipeline through the game's own runner, for one spec or for all of them; (exit code, {name: its
    report or None}). Two editor runs: the compile, in the environment as it is, so Burst compiles what it must (skipped
    when no script, assembly definition or package changed since the last good one); then the step with
    UNITY_BURST_DISABLE_COMPILATION=1. Importing models and building a controller use no Burst code,
    and on Unity 6000.5.1f1 the Burst compiler's thread crashed the editor (a segmentation fault in Mono) in runs that
    had just compiled scripts. An editor crash is run once more."""
    path = runner(game)
    project = project_name(game)
    folder = game / 'Logs' / 'characters'
    for name in names:
        if (folder / f'{name}.{kind}.json').exists():
            (folder / f'{name}.{kind}.json').unlink()
    t = time.time()
    stamp, sources = game / 'Logs' / 'forge' / 'compile.hash', code_hash(game)
    if stamp.is_file() and stamp.read_text(encoding='utf-8').strip() == sources and (game / 'Library' / 'ScriptAssemblies').is_dir():
        steps.add('unity: compile skipped (scripts, assembly definitions and packages as at the last good compile)', 0.0)
    else:
        code = run_once([sys.executable, str(path), 'compile'], dict(os.environ), 'compile')
        steps.add('unity: compile (Burst on)', time.time() - t)
        if code != 0:
            print(f'the compile failed (exit code {code}): read Logs/forge/compile.log, fix it, run this again')
            return code, {name: None for name in names}, 0.0
        write_text(stamp, sources + '\n')
    env = dict(os.environ, FORGE_CHARACTER=names[0] if len(names) == 1 else '', FORGE_CHARACTER_STRIP='1' if strip else '0',
               UNITY_BURST_DISABLE_COMPILATION='1', FORGE_STRICT='1' if strict else '0', **(env or {}))
    cmd = [sys.executable, str(path), 'step', '--method', f'{project}.{method}'] + (['--render'] if strip else [])
    t = time.time()
    code = run_once(cmd, env, 'character step' if method == PIPELINE else 'character gates')
    unity_seconds = time.time() - t
    reports = {}
    for name in names:
        try:
            reports[name] = json.loads((folder / f'{name}.{kind}.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            reports[name] = None
            continue
        row = look_check(game, name)      # gate C31 is measured in Blender at dress time: added to Unity's report
        if row and isinstance(reports[name].get('checks'), list):
            reports[name]['checks'] = [c for c in reports[name]['checks'] if c.get('id') != 'C31'] + [row]
            write_text(folder / f'{name}.{kind}.json', json.dumps(reports[name], indent=1) + '\n')
    return code, reports, unity_seconds


def stops(c, strict):
    """A failed check or fixed gate stops add and build; a failed [P] gate (a proposed threshold) only with --strict."""
    return not c['ok'] and (strict or not c.get('proposal'))


def show_reports(game, steps, code, reports, unity_seconds, strict=False):
    """Prints what Unity made of each spec and the timing table; exits 1 when a check or a fixed gate failed (a [P]
    gate too with strict), or a report is missing."""
    inside = sum(p['seconds'] for r in reports.values() if r for p in r.get('timings', []))
    steps.add('unity: open the project, import assets', max(0.0, unity_seconds - inside), quiet=True)
    bad = 0
    for name, report in reports.items():
        if report is None:
            print(f'{name}: no report from Unity (exit code {code}): '
                  + ('the editor crashed twice; ' if crashed(code) else '')
                  + 'read Logs/forge/compile.log and Logs/forge/step_CharacterPipeline.Run.log')
            bad += 1
            continue
        tag = f' {name}:' if len(reports) > 1 else ':'
        for p in report.get('timings', []):
            steps.add(f'unity{tag} {p["phase"]}', p['seconds'], quiet=True)
        k = report.get('prefabScale', 1.0)
        print(f'{report["name"]}: rig {report["rig"]}, avatar {"valid" if report.get("avatarValid") else "NOT VALID"}, '
              f'height {report.get("height", 0) * k:.2f} m' + (f' (prefab scale {k:.3f})' if abs(k - 1) > 1e-4 else ''))
        if abs(k - 1) > 1e-4:
            print(f'  speeds below are at scale 1, as the blend tree holds them; in the world they are x {k:.3f} '
                  f'(CharacterAnimator.SpeedOf and Move convert)')
        print('slot\tclip\tseconds\tmeasured m/s\tthreshold\tnote')
        for s in report.get('slots', []):
            speed = f'{s["speed"]:.3f}' if s.get('speed', -1) >= 0 else '-'
            threshold = f'{s["threshold"]:.3f}' if s.get('threshold', -1) >= 0 else '-'
            print(f'{s["id"]}\t{s.get("clip") or "-"}\t{s.get("length", 0):.2f}\t{speed}\t{threshold}\t{s.get("note", "")}')
        print_checks(report, strict)
        mats = report.get('materials', [])
        if mats:
            print(f'  restyle: {sum(1 for m in mats if m.get("rule"))} of {len(mats)} materials matched a row of the spec\'s "restyle"')
        for w in report.get('warnings', []):
            print(f'  note: {w}')
        for key in ('controller', 'prefab', 'strip'):
            if report.get(key):
                print(f'{key}: {game / report[key]}')
        failed = [c for c in report.get('checks', []) if stops(c, strict)]
        warned = [c for c in report.get('checks', []) if not c['ok'] and not stops(c, strict)]
        if warned:
            print(f'WARNING {name}: {len(warned)} [P] gate(s) failed: {", ".join(c["id"] for c in warned)}. Their limits are '
                  f'proposals: the build goes on (--strict stops it). Read each row\'s fix; gate-unity fails on them.')
        if failed:
            print(f'{name}: FAILED, {len(failed)} check(s)')
            bad += 1
    steps.table()
    if bad or code != 0:
        sys.exit(code or 1)


def gate_key(c):
    """C2 < C13 < C17a < C17b: gates in their table's order."""
    m = re.match(r'C(\d+)([a-z]?)', c.get('id', ''))
    return (int(m.group(1)), m.group(2)) if m else (999, c.get('id', ''))


def print_checks(report, strict=True):
    """The build's checks (ok / FAIL), then the numbered gates (PASS / FAIL / SKIP, value, threshold; a failed [P]
    gate is WARN where it does not stop the run)."""
    checks = report.get('checks', [])
    plain = [c for c in checks if not c.get('id')]
    gates = sorted((c for c in checks if c.get('id')), key=gate_key)
    if plain:
        print('checks')
        for c in plain:
            print(f'  {"ok  " if c["ok"] else "FAIL"} {c["name"]}: {c["detail"]}')
    if gates:
        print('gates (references/gates.md; [P]: the threshold is a proposal)')
        for c in gates:
            status = 'SKIP' if c.get('skipped') else 'PASS' if c['ok'] else 'FAIL' if stops(c, strict) else 'WARN'
            line = f'  {status} {c["id"]:<5} {c["name"]}' + (' [P]' if c.get('proposal') else '')
            if c.get('value'):
                line += f': {c["value"]}'
            if c.get('threshold'):
                line += f' (limit: {c["threshold"]})'
            if c.get('detail') and (status != 'PASS' or not c.get('value')):
                line += f' - {c["detail"]}'
            print(line)


# Mobile triangle budgets per class (gate C2; references/gates.md): a mobile game's body is built to 80 % of its class's.
MOBILE_TRIS = {'hero': 15000, 'npc': 5000, 'crowd': 1500}


def lite_body(game, key, model, cls, used_for):
    """A mobile game's body: the pack's, less its finger bones (merged into the hands) and decimated to 80 % of the
    class's triangle budget, built once per machine in Blender (tools/blender/char_lite.py, cache
    <cache>/<pack>-lite/) and put beside the pack's textures. The repo-relative path, or None without Blender and
    cache."""
    base = split_key(key)[0]
    pack, info = PACKS[base], cached(base)
    src = info['folder'] / Path(model).name
    tris = int(MOBILE_TRIS.get(cls, MOBILE_TRIS['hero']) * 0.8)
    script = HERE.parent / 'blender' / 'char_lite.py'
    h = hashlib.sha256(f'{tris}'.encode())
    h.update(script.read_bytes())
    h.update(info['files'][Path(model).name].encode('utf-8'))
    folder = cache_root() / f'{base}-lite' / h.hexdigest()[:16]
    name = Path(model).stem + '_Mobile.fbx'
    if not (folder / name).is_file():
        b = blender_path()
        if not b:
            return None
        folder.mkdir(parents=True, exist_ok=True)
        r = subprocess.run([b, '-b', '--factory-startup', '-P', str(script), '--', str(src), '--out', str(folder / name),
                            '--tris', str(tris), '--json', str(folder / 'lite.json')], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True)
        if r.returncode != 0 or not (folder / name).is_file():
            print(f'note: the mobile body could not be built (exit code {r.returncode}): {r.stdout.strip().splitlines()[-1:] or ""}')
            return None
    got = json.loads((folder / 'lite.json').read_text(encoding='utf-8'))
    dest = game / Path(model).parent / name
    if not dest.is_file() or sha256(dest) != sha256(folder / name):
        shutil.copyfile(str(folder / name), str(dest))
    rel = dest.relative_to(game).as_posix()
    changes = (f'built from {Path(model).name} by unity-forge tools/blender/char_lite.py for a phone game: finger bones '
               f'merged into the hands ({got["bones"][0]} -> {got["bones"][1]} weighted bones), decimated '
               f'({got["tris"][0]} -> {got["tris"][1]} triangles), at most 4 weights a vertex')
    entry = {'name': pack['name'] + ', mobile body', 'source': pack['source'], 'url': pack['page'], 'author': pack['author'],
             'licence': CC0['licence'], 'licence_url': CC0['licence_url'], 'store': False,
             'version': f'built from the cached {base}', 'files': [rel], 'used_for': used_for, 'changes': changes,
             'kind': 'character', 'rig': pack['rig'], 'clips': 0, 'redistribution': 'public'}
    record(game, entry, lambda files: (f"\n## {pack['name']}, mobile body\n\n{pack['author']}, {pack['page']}. "
                                       f"{CC0['licence']} ({CC0['licence_url']}). Files: {', '.join('`' + r + '`' for r in files)}. "
                                       f"Used for {used_for}. Changes: {changes}.\n"))
    print(f'  mobile body: {name}, {got["tris"][1]} triangles, {got["bones"][1]} weighted bones (the {cls} budget: '
          f'{MOBILE_TRIS.get(cls, 15000)} triangles); --full-body keeps the pack\'s')
    return rel


# --- dressing -------------------------------------------------------------------------------------------------------

DRESS_SCRIPTS = ('char_dress.py', 'char_measure.py', 'rigmap.py')


# The skin textures' own colour (the median of their skin texels, measured once: the pack's dark and light textures
# hold the same tone) and the tints the body's material takes over them: the skin tone of a character.
SKIN_MEAN = '#aa7451'
SKIN_TINTS = ['#ffe9de', '#f2d3c0', '#d9ad8f', '#b88262', '#8f5e43', '#6b4532']
SIMILAR = 0.8      # two heroes whose features overlap this much are the same hero: draw again


def features(recipe):
    """What makes a hero look like itself, as a set: body, skin, hair, held prop, each part with its cut, and each
    part's colour quantised (4 levels a channel)."""
    out = {f'theme {recipe["theme"]}', f'body {recipe["body"]}', f'tint {recipe.get("tint")}', f'weapon {recipe["weapon"]}',
           f'hair {recipe["hair"]["name"]}', f'beard {recipe["hair"]["beard"]}'}
    for p in recipe['parts']:
        cut = [p.get('name') or p['part']] + [f'{k}={p[k] if not isinstance(p[k], float) else round(p[k] * 3) / 3:.3g}' if isinstance(p[k], float)
                             else f'{k}={p[k]}' for k in sorted(p) if k in ('sleeve', 'length', 'style', 'height', 'open', 'collar',
                                                                        'tucked', 'baggy', 'pockets', 'pouches', 'hood', 'cuff')]
        out.add(' '.join(map(str, cut)))
        if p.get('color'):
            q = tuple(int(x * 3.999) for x in hexrgb(p['color']))
            out.add(f'{p.get("name") or p["part"]} colour {q}')
    return out


def similarity(a, b):
    return len(a & b) / max(1, len(a | b))


def signatures(game, name):
    """The outfit features of every other character under the games folder (and of this game's other ones)."""
    out = []
    root = games_folder()
    seen = set()
    for spec in list(root.glob('*/Assets/Characters/*/*.character.json')) + list(game.glob('Assets/Characters/*/*.character.json')):
        spec = spec.resolve()
        if spec in seen or (spec.parent.name == name and game.resolve() in spec.parents):
            continue      # this character's own spec, written again
        seen.add(spec)
        try:
            f = json.loads(spec.read_text(encoding='utf-8')).get('outfit', {}).get('features')
        except (OSError, ValueError):
            continue
        if f:
            out.append(set(f))
    return out


def dress_plan(game, name, genre, body, style, outfit, weapon, pick_body=True):
    """The dress recipe of a character: theme, parts, hair, body, skin, props and seed. Drawn again (a new seed) while
    another hero under the games folder shares SIMILAR of its features, so two games never get the same hero."""
    import random
    design = design_setting(game)
    theme = outfit if outfit and outfit != 'auto' else theme_of(style, design)
    if theme not in THEMES:
        die(f'--outfit {outfit}: the themes are {", ".join(THEMES)}, or none', 2)
    taken = signatures(game, name)
    if not (cache_root() / 'ubc-parts' / 'pack.json').is_file():
        print(f'note: no hairstyles in the cache: the character gets none. Run seed ubc "<the zip>" once more (it now '
              f'keeps them in {cache_root() / "ubc-parts"})')
    D = DRESSABLE['ubc']
    parts_cache = cache_root() / 'ubc-parts'
    best = None
    for attempt in range(16):
        seed = int(hashlib.sha256(f'{game.name}/{name}/{attempt}'.encode('utf-8')).hexdigest()[:8], 16)
        rng = random.Random(seed ^ 0x5bd1e995)
        # the body from the game's seed: one body for every character of a game (they share clip files, and a
        # clip's footstep events are measured on one body: gate C19d failed a second body's), another across games
        b_ = random.Random(int(hashlib.sha256(game.name.encode('utf-8')).hexdigest()[:8], 16)).choice(sorted(D['hair'])) \
            if pick_body else body
        kind = weapon if weapon and weapon != 'auto' else THEMES[theme]['weapon'].get(genre, 'none')
        mcof = cache_root() / 'mcof'
        parts = outfit_recipe(theme, style, genre, seed, kind, b_, mcof if (mcof / 'pack.json').is_file() else None)
        head = {p.get('name') or p['part'] for p in parts}
        hairs = list(D['hair'][b_])
        if head & {'hood'}:
            hairs = []
        elif head & {'helmet', 'hat'}:      # only a buzz cut goes under a hat or a helmet: nothing comes through
            hairs = [h for h in hairs if 'Buzzed' in h]
        hair = rng.choice(hairs) if hairs else None
        beard = D['beard'].get(b_) if rng.random() < 0.4 and 'hood' not in head else None
        if not (parts_cache / 'pack.json').is_file():     # seeded before the kit kept the hairstyles
            hair = beard = None
        R = roles(style['palette'] if style else [])
        props = [prop_recipe(kind, theme, R, rng)] if kind != 'none' else []
        skirt = any(p['part'] == 'coat' or (p['part'] == 'jacket' and p.get('length') in ('thigh', 'knee')) for p in parts)
        if kind == 'pistol':      # on the hip; under a coat (its skirt would cover a hip holster) inside the coat
            props[0]['holster'] = 'chest' if skirt else 'hip'
            props[0]['colors']['holster'] = R['leather']
        elif kind in ('sword', 'staff'):      # across the back, in the hand only to strike: an unarmed hit or death
            props[0]['holster'] = 'back'      # clip swung a held sword's hilt 4.2 cm into the chest
        elif kind == 'tool':
            props[0]['holster'] = 'belt'
        skin = rng.choice(D['skins'][b_])
        tint = rng.choice(SKIN_TINTS)
        skin_rgb = tuple(a * b for a, b in zip(hexrgb(SKIN_MEAN), hexrgb(tint)))
        for p in parts:      # cloth the colour of this skin reads as bare skin: away from it
            c = p.get('color')
            if c and p['part'] in ('shirt', 'trousers', 'gloves', 'vest', 'jacket', 'coat', 'hood', 'garment') and \
                    sum((x - y) ** 2 for x, y in zip(hexrgb(c), skin_rgb)) ** 0.5 < 0.2:
                p['color'] = shade(c, 1.75) if p['part'] in ('shirt',) else shade(c, 0.5)
        # a beard takes the hair's colour: a pale one (blond, grey) on dark skin read as a muzzle (#18)
        dark_skin = 0.2126 * skin_rgb[0] + 0.7152 * skin_rgb[1] + 0.0722 * skin_rgb[2] < 0.3
        hair_colours = HAIR_COLOURS[:4] + HAIR_COLOURS[-1:] if beard and dark_skin else HAIR_COLOURS
        recipe = {'seed': seed, 'theme': theme, 'weapon': kind, 'style': style['id'] if style else '', 'body': b_,
                  'skin': skin, 'tint': tint, 'parts': parts, 'props': props, 'design_words': bool(design),
                  'family': (style or {}).get('family', ''),
                  'hair': {'name': hair, 'beard': beard, 'color': rng.choice(hair_colours),
                           'file': str(parts_cache / f'{hair}.fbx') if hair else None,
                           'beard_file': str(parts_cache / f'{beard}.fbx') if beard else None,
                           'ref': str(cache_root() / 'ubc' / D['hair_body']),
                           'texture': str(cache_root() / 'ubc' / D['hair_texture'])},
                  'eye_texture': str(cache_root() / 'ubc' / D['eye_texture'])}
        kits = sorted({'Ranger' if '_Ranger_' in p['file'] else 'Peasant' for p in parts if p['part'] == 'garment'})
        if kits:      # one texture set per hero: its parts come from one of the pack's outfits
            recipe['garment_textures'] = {k: str(cache_root() / 'mcof' / f'T_{kits[0]}_{n}.png')
                                          for k, n in (('base', 'BaseColor'), ('normal', 'Normal'), ('orm', 'ORM'))}
        recipe['features'] = sorted(features(recipe))
        recipe['signature'] = hashlib.sha256(json.dumps(recipe['features']).encode('utf-8')).hexdigest()[:16]
        near = max([similarity(set(recipe['features']), t) for t in taken], default=0.0)
        recipe['attempt'], recipe['nearest'] = attempt, round(near, 3)
        if best is None or near < best['nearest']:
            best = recipe
        if near < SIMILAR:
            return recipe
    return best


REFERENCE_SEED = 18     # the pack outfit every generated hero is compared with (#18): a ranger, the same body and style


def reference_recipe(recipe, style):
    """The look gate's reference (gate C31): the same body, skin and hair in the outfit pack's ranger parts, restyled
    to the same art style, no held prop. None without the pack."""
    mcof = cache_root() / 'mcof'
    if not (mcof / 'pack.json').is_file():
        return None
    ref = json.loads(json.dumps(recipe))
    ref['parts'] = outfit_recipe('explorer', style, 'third-person', REFERENCE_SEED, 'none', recipe['body'], mcof, reference=True)
    ref['parts'] = [p for p in ref['parts'] if (p.get('name') or p['part']) not in ('hood', 'hat')]
    ref['props'], ref['weapon'], ref['theme'] = [], 'none', 'reference'
    ref['garment_textures'] = {k: str(mcof / f'T_Ranger_{n}.png') for k, n in (('base', 'BaseColor'), ('normal', 'Normal'), ('orm', 'ORM'))}
    for k in ('features', 'signature', 'attempt', 'nearest'):
        ref.pop(k, None)
    return ref


def dressed_build(recipe, check_files, check_clips, steps, reference=None):
    """The dressed body, built in Blender once per recipe and kept in the cache (<cache>/ubc-dressed/<hash>/): the
    FBX, the atlas, the props, the report (with the poke-through check on the clips given). None without Blender and
    cache."""
    body = cache_root() / 'ubc' / recipe['body']
    blend = dict(recipe)
    blend['hair'] = dict(recipe['hair'])
    blend['hair']['file'] = recipe['hair']['file']
    blend['hair']['beard'] = recipe['hair']['beard_file']
    h = hashlib.sha256(json.dumps(blend, sort_keys=True).encode('utf-8'))
    for name in DRESS_SCRIPTS:
        h.update((HERE.parent / 'blender' / name).read_bytes())
    garments = [Path(p['file']) for p in recipe['parts'] if p['part'] == 'garment'] + \
        [Path(x) for x in recipe.get('garment_textures', {}).values()]
    for f in [body] + [Path(x) for x in (blend['hair']['file'], blend['hair']['beard'], blend['hair'].get('ref'),
                                         blend['hair'].get('texture'), blend.get('eye_texture')) if x and Path(x).is_file()] \
            + [f for f in garments if f.is_file()] + [Path(f) for f in check_files]:
        h.update(f.name.encode('utf-8'))
        h.update(sha256(f).encode('utf-8'))
    h.update(','.join(sorted(check_clips)).encode('utf-8'))
    if reference:
        h.update(Path(reference).name.encode('utf-8'))
    folder = cache_root() / 'ubc-dressed' / h.hexdigest()[:16]
    stem = 'Dressed'
    if (folder / 'dress.json').is_file() and (folder / f'{stem}.fbx').is_file():
        got = json.loads((folder / 'dress.json').read_text(encoding='utf-8'))
        got['folder'] = str(folder)
        print(f'  dressed body: from the cache ({folder})')
        return got
    b = blender_path()
    if not b:
        return None
    work = folder.with_name(folder.name + '.work')
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    write_text(work / 'recipe.json', json.dumps(blend, indent=1) + '\n')
    t = time.time()
    cmd = [b, '-b', '--factory-startup', '--python-exit-code', '2', '-P', str(HERE.parent / 'blender' / 'char_dress.py'), '--',
           str(body), '--recipe', str(work / 'recipe.json'), '--out', str(work), '--stem', stem, '--json',
           str(work / 'dress.json'), '--preview', str(work / 'preview.png')]
    if check_files:
        cmd += ['--clips'] + [str(f) for f in check_files] + ['--check', ','.join(check_clips)]
    if reference:
        cmd += ['--reference', str(reference)]
    with open(work / 'dress.log', 'w', encoding='utf-8') as log:
        code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT).returncode
    if code != 0 or not (work / 'dress.json').is_file():
        lines = (work / 'dress.log').read_text(encoding='utf-8', errors='replace').strip().splitlines()
        said = [x for x in lines if x.startswith('error:')] or lines[-6:]
        die('char_dress.py: %s (exit code %d; log: %s)' % (' | '.join(said), code, work / 'dress.log'), 2)
    if folder.exists():
        shutil.rmtree(folder)
    base = folder.parent
    olds = sorted((d for d in base.iterdir() if d.is_dir() and not d.name.endswith('.work')), key=lambda d: d.stat().st_mtime)
    for old in olds[:-24]:      # keep the last few dozen outfits (and the reference this one was compared with)
        if not reference or old.name != Path(reference).name:
            shutil.rmtree(old)
    work.rename(folder)
    got = json.loads((folder / 'dress.json').read_text(encoding='utf-8'))
    got['folder'] = str(folder)
    steps.add(f'blender: dress the body ({", ".join(got["parts"])}) and check it in {len(check_clips)} clips', time.time() - t)
    return got


def dress_compared(recipe, style, check_files, check_clips, steps):
    """The dressed body (dressed_build), its look compared with the pack outfit's on the same body (gate C31): the
    reference is built first (cached), then this hero with --reference. The hero's report holds "look" and "compare"."""
    ref = reference_recipe(recipe, style)
    got_ref = dressed_build(ref, [], [], steps) if ref else None
    return dressed_build(recipe, check_files, check_clips, steps, reference=got_ref['folder'] if got_ref else None)


def look_row(got):
    """The spec's record of gate C31: the scores, the reference's, the shares and the contact sheet."""
    c = got.get('compare') or {}
    return {'look': got.get('look', {}), 'lookReference': c.get('reference', {}), 'lookShare': c.get('share', {}),
            'lookLimit': c.get('limit', 0.7), 'lookOk': bool(c.get('ok', False))} if c else {}


# the outfit's materials draw both faces (#26, gate C32): an open hem or one smoothing pulled off the body shows the
# cloth's inside, not the background (the style shader turns a back face's normal). Shells are one-sided cloth
TWO_SIDED = [{'name': '_Cull', 'value': 0.0}]


def see_row(got):
    """The spec's record of gate C32: the largest see-through hole in any view (pixels), its view, all holes' pixels.
    -1 when the dress step did not render it (Unity's gate then fails it as not checked)."""
    see = got.get('see') or {}
    return {'seeThroughPx': int(see.get('largest', -1)), 'seeThroughView': see.get('largest_view', ''),
            'seeThroughPixels': int(see.get('pixels', -1)), 'seeThroughOneSidedPx': int(see.get('largest_one_sided', -1)),
            'seeThroughTwoSided': bool(see.get('two_sided', False))}


def look_check(game, name):
    """Gate C31 from the spec's outfit record: each look score (outline, detail, relief) at least 70 % of the pack
    outfit's on the same body and pose. None when the character has no generated outfit compared."""
    try:
        o = json.loads((game / 'Assets' / 'Characters' / name / f'{name}.character.json').read_text(encoding='utf-8')).get('outfit') or {}
    except (OSError, ValueError):
        return None
    if not o.get('lookShare'):
        return None
    sh = o['lookShare']
    names = {'outline_cm': 'outline', 'detail_pct': 'detail', 'relief_deg': 'relief'}
    value = ', '.join(f'{names.get(k, k)} {v * 100:.0f} %' for k, v in sh.items())
    bad = [names.get(k, k) for k, v in sh.items() if v < o.get('lookLimit', 0.7)]
    sheet = game / 'Logs' / 'characters' / f'{name}_compare.png'
    return {'id': 'C31', 'name': 'outfit look against a pack outfit', 'ok': not bad, 'proposal': True,
            'value': value + ' of the reference', 'threshold': f'>= {o.get("lookLimit", 0.7) * 100:.0f} % each',
            'detail': (f'short on {", ".join(bad)}; ' if bad else '') + f'scores {o.get("look")} against {o.get("lookReference")}; '
                      f'sheet {sheet}'}


def lite_dressed(got, cls):
    """A phone game's dressed body: char_lite.py on the dressed FBX (fingers merged, decimated to 80 % of the class's
    budget), cached beside it. The file, or None."""
    tris = int(MOBILE_TRIS.get(cls, MOBILE_TRIS['hero']) * 0.8)
    script = HERE.parent / 'blender' / 'char_lite.py'
    folder = Path(got['folder']) / f'lite-{tris}-{hashlib.sha256(script.read_bytes()).hexdigest()[:10]}'
    out = folder / 'Dressed_Mobile.fbx'
    if out.is_file() and (folder / 'lite.json').is_file():
        return out
    b = blender_path()
    if not b:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([b, '-b', '--factory-startup', '-P', str(HERE.parent / 'blender' / 'char_lite.py'), '--',
                        str(Path(got['folder']) / 'Dressed.fbx'), '--out', str(out), '--tris', str(tris), '--json',
                        str(folder / 'lite.json')], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode != 0 or not out.is_file():
        print(f'note: the mobile dressed body could not be built (exit code {r.returncode})')
        return None
    return out


def install_dressed(game, name, recipe, got, used_for, mobile_fbx=None):
    """The dressed body, its atlas and its props into Assets/Characters/<Name>/Outfit/, with a manifest entry and a
    notice. Returns (model, {prop name: path}, atlas, metallic map)."""
    folder = Path(got['folder'])
    dest = game / 'Assets' / 'Characters' / name / 'Outfit'
    dest.mkdir(parents=True, exist_ok=True)
    pairs = [(mobile_fbx or folder / 'Dressed.fbx', f'{name}.fbx'), (folder / 'Dressed_Outfit.png', 'Dressed_Outfit.png'),
             (folder / 'Dressed_Outfit_MS.png', 'Dressed_Outfit_MS.png'), (folder / 'Dressed_Outfit_N.png', 'Dressed_Outfit_N.png')]
    if got.get('garment'):
        pairs += [(folder / f'Dressed_Garment{x}.png', f'Dressed_Garment{x}.png') for x in ('', '_N', '_MS')]
    props = {}
    for pr in got.get('props', []):
        src = folder / Path(pr['file']).name
        pairs.append((src, f'{name}_{pr["name"]}.fbx'))
        props[pr['name']] = f'{name}_{pr["name"]}.fbx'
    rels = []
    for src, out in pairs:
        if not (dest / out).is_file() or sha256(dest / out) != sha256(src):
            shutil.copyfile(str(src), str(dest / out))
        rels.append((dest / out).relative_to(game).as_posix())
    kept = {k: v for k, v in recipe.items() if k not in ('hair', 'eye_texture')}
    kept['hair'] = {k: recipe['hair'][k] for k in ('name', 'beard', 'color')}
    write_text(dest / f'{name}.dress.json', json.dumps(kept, indent=1) + '\n')
    rels.append((dest / f'{name}.dress.json').relative_to(game).as_posix())
    hair = ', '.join(x for x in (recipe['hair']['name'], recipe['hair']['beard']) if x) or 'none'
    mcof = PACKS['mcof']
    part_rows = [{'part': p['part'], 'source': 'generated by unity-forge tools/blender/char_dress.py', 'licence': 'CC0 1.0'}
                 if p['part'] != 'garment' else
                 {'part': f'{p["name"]}: {Path(p["file"]).name}', 'source': f'{mcof["author"]}, {mcof["name"]} ({mcof["page"]})',
                  'licence': 'CC0 1.0', 'changes': 'fitted to the body in Blender (moved to its rest pose, pushed out of it, '
                  'weights from the body under it), texture restyled to the art style'}
                 for p in recipe['parts']]
    part_rows += [{'part': f'hair: {hair}', 'source': 'Quaternius, Universal Base Characters (Standard)', 'licence': 'CC0 1.0'},
                  {'part': f'body: {recipe["body"]}', 'source': 'Quaternius, Universal Base Characters (Standard)', 'licence': 'CC0 1.0'}]
    part_rows += [{'part': f'prop: {p["kind"]}', 'source': 'generated by unity-forge tools/blender/char_dress.py', 'licence': 'CC0 1.0'}
                  for p in recipe['props']]
    made = [p['part'] for p in recipe['parts'] if p['part'] != 'garment']
    taken = [p['name'] for p in recipe['parts'] if p['part'] == 'garment']
    changes = (f'the Quaternius body ({recipe["body"]}, skin {recipe["skin"]}) and hairstyle ({hair}) dressed by unity-forge '
               f'tools/blender/char_dress.py: {", ".join(made) or "nothing"} generated in Blender and '
               f'fitted to the body (covered body faces removed, weights from the body), one atlas'
               + (f'; {", ".join(taken)} from Quaternius\' {mcof["name"]} (CC0 1.0), fitted to the body and restyled '
                  f'(Dressed_Garment.png)' if taken else '')
               + (f'; held props generated: {", ".join(p["kind"] for p in recipe["props"])}' if recipe['props'] else '')
               + ('; then lightened for a phone (char_lite.py)' if mobile_fbx else ''))
    pack = PACKS['ubc']
    entry = {'name': f'{pack["name"]}, dressed: {name}', 'source': pack['source'], 'url': pack['page'], 'author': pack['author'] +
             ' (body, hair' + (', outfit parts' if taken else '') + '); unity-forge (outfit, props)', 'licence': CC0['licence'], 'licence_url': CC0['licence_url'],
             'store': False, 'version': f'built {time.strftime("%Y-%m-%d")} from the cached ubc and ubc-parts', 'files': rels,
             'used_for': used_for, 'changes': changes, 'kind': 'character', 'rig': 'humanoid', 'clips': 0,
             'redistribution': 'public', 'parts': part_rows}
    record(game, entry, lambda files: (f"\n## {entry['name']}\n\n{entry['author']}, {pack['page']}. {CC0['licence']} "
                                       f"({CC0['licence_url']}). Files: {', '.join('`' + r + '`' for r in files)}. Used for "
                                       f"{used_for}. Changes: {changes}.\n"))
    prop_rels = {k: (dest / v).relative_to(game).as_posix() for k, v in props.items()}
    return rels[0], prop_rels, rels[1], rels[2], part_rows


def cmd_dress(a):
    """The outfit add would give a character, built in Blender (cached) and pictured, without touching the game."""
    steps = Steps()
    game = find_game(a.game)
    pack = PACKS['ubc']
    if not cached('ubc'):
        die(how_to_seed('ubc'))
    if not (cache_root() / 'ubc-parts' / 'pack.json').is_file():
        die(f'no hairstyles in the cache: run seed ubc "<the zip>" again (it now keeps them in {cache_root() / "ubc-parts"})')
    body = a.body or default_body(game, pack)
    style = game_style(game, a.style)
    recipe = dress_plan(game, a.name, a.genre, body, style, a.outfit, a.weapon, pick_body=not a.body)
    got = dress_compared(recipe, style, [], [], steps)
    if got is None:
        die('Blender was not found (forge.py blender)', 2)
    out = _logs(game) / f'{a.name}_dress.png'
    shutil.copyfile(str(Path(got['folder']) / 'preview.png'), str(out))
    if (Path(got['folder']) / 'compare.png').is_file():
        shutil.copyfile(str(Path(got['folder']) / 'compare.png'), str(_logs(game) / f'{a.name}_compare.png'))
        c = got['compare']
        print(f'  look (gate C31): {got["look"]} against the pack outfit {c["reference"]}: shares {c["share"]} '
              f'({"ok" if c["ok"] else "SHORT"}, limit {c["limit"] * 100:.0f} %); sheet {_logs(game) / (a.name + "_compare.png")}')
    print(f'{a.name}: {recipe["theme"]} on {body} (skin {recipe["skin"]}), art style {recipe["style"] or "none"}, seed {recipe["seed"]}')
    for p in recipe['parts']:
        print('  ' + p['part'] + ': ' + ', '.join(f'{k} {v}' for k, v in p.items() if k not in ('part', 'order')))
    print(f'  hair: {recipe["hair"]["name"] or "none"}' + (f' + {recipe["hair"]["beard"]}' if recipe['hair']['beard'] else '')
          + f', {recipe["hair"]["color"]}; held: {recipe["weapon"]}')
    if got.get('see') and (Path(got['folder']) / 'seethrough.png').is_file():
        see = got['see']      # its 'sheet' names the work folder the cache was renamed from
        shutil.copyfile(str(Path(got['folder']) / 'seethrough.png'), str(_logs(game) / f'{a.name}_seethrough.png'))
        print(f'  see-through (gate C32): largest hole {see["largest"]} px ({see["largest_view"]}), limit {see.get("limit", 12)} px: '
              f'{"ok" if see.get("ok", see["largest"] <= 12) else "HOLES"}; sheet {_logs(game) / (a.name + "_seethrough.png")}')
    print(f'  {got["tris_total"]} triangles, bare skin {got["skin_left"] * 100:.0f} %; picture: {out}')
    steps.table()


def _logs(game):
    folder = game / 'Logs' / 'characters'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def cmd_add(a):
    steps = Steps()
    game = find_game(a.game)
    if not re.match(r'^[A-Z][A-Za-z0-9]{0,30}$', a.name):
        die(f"--name '{a.name}' must be PascalCase letters and digits (it names the folder, the controller and the prefab)")
    spec_path = game / 'Assets' / 'Characters' / a.name / f'{a.name}.character.json'
    if spec_path.exists() and not a.force:
        die(f'{spec_path.relative_to(game)} exists: edit it and run `characters.py build`, or pass --force to write it again')
    if not a.no_unity:
        runner(game)   # an older game learns what to update before anything is written
    if private_only(game):
        refuse_public(game, f'this game holds private-only packs ({", ".join(private_only(game))}), which')
    used_for = a.used_for or f'the {a.name} character ({a.genre})'
    rigs, own = [], []

    def bring(ref, what):
        """A pack key or a path inside the game -> a repo-relative model path. A file under Assets/ needs its licence
        in the manifest, or --own: an unrecorded store or Mixamo file must never pass as the game's own."""
        if ref.replace('\\', '/').startswith('Assets/'):
            rel = ref.replace('\\', '/')
            if not (game / rel).is_file():
                die(f'{rel}: no such file in the game')
            entry = manifest_entry_for(game, rel)
            if entry is None and not a.own:
                folder = rel.rsplit('/', 1)[0]
                die(f'{rel} has no entry in assets.manifest.json, so its licence is unknown. Record where it came from '
                    f'first:\n  python3 "{HERE}" adopt "{game}" "{folder}" --source <mixamo, assetstore or '
                    f'other> --licence "<its licence, as its text names it>"\n(private-only unless the licence allows a public repo: then add '
                    f'--public). A model this game made itself (a Blender script in this repo): pass --own.')
            if entry and entry.get('rig'):
                rigs.append(entry['rig'])
            if entry is None:
                own.append(rel)
            return rel, {}
        rels, model = steps.run(f'get {ref}', fetch_pack, game, ref, used_for)
        rigs.append(PACKS[split_key(ref)[0]]['rig'])
        return model, PACKS[split_key(ref)[0]].get('slots', {})

    model, _ = bring(a.character, 'character')
    body_key = split_key(a.character)[0]
    own_model = a.character.replace('\\', '/').startswith('Assets/')
    dressable = not own_model and body_key in DRESSABLE and Path(model).name in DRESSABLE[body_key]['hair']
    if a.outfit not in ('auto', 'none') and not dressable:
        die(f'--outfit {a.outfit}: {a.character} cannot be dressed (only a base body of {", ".join(DRESSABLE)} can). Leave '
            f'--outfit out, or dress the model yourself and add it with --own.', 2)
    if a.weapon not in ('auto', 'none') and not dressable:
        die(f'--weapon {a.weapon}: a held prop comes with a dressed body, and {a.character} is not one. For its clip alone: '
            f'--slot attack={ARMED.get(a.weapon, ARMED["none"])["attack"][0]}', 2)
    dressing = a.outfit != 'none' and dressable
    if dressing and not blender_path():
        print('note: Blender was not found: the character cannot be dressed and stays the bare base body, with empty '
              f'hands (gate C27 fails it). python3 {KIT / "tools" / "forge.py"} blender says how to install Blender.')
        dressing = False
    recipe = None
    if dressing:
        style = game_style(game, a.style)
        recipe = dress_plan(game, a.name, a.genre, Path(model).name, style, a.outfit, a.weapon,
                            pick_body=split_key(a.character)[1] == '')
        print(f'  outfit: {recipe["theme"]} (art style {style["id"] + " " + style["name"] if style else "none: Docs/ArtStyle.md is missing"}), '
              f'{", ".join(p.get("name") or p["part"] for p in recipe["parts"])}; hair {recipe["hair"]["name"] or "none"}'
              + (f' and {recipe["hair"]["beard"]}' if recipe['hair']['beard'] else '') + f'; held: {recipe["weapon"]}'
              + (f' (seed tried {recipe["attempt"] + 1} times: another game had the same hero)' if recipe['attempt'] else ''))
    elif a.outfit != 'none' and body_key in DRESSABLE:
        print(f'note: {Path(model).name} cannot be dressed (no hairstyle set for it): it stays a bare body')
    if not recipe and a.weapon not in ('auto', 'none'):
        die(f'--weapon {a.weapon}: a held prop comes with a dressed body (this one is not: --outfit none, or no Blender). For '
            f'its clip alone: --slot attack={ARMED.get(a.weapon, ARMED["none"])["attack"][0]}', 2)
    kind = recipe['weapon'] if recipe else 'none'
    if kind not in ARMED:
        die(f'--weapon {kind}: the kinds are {", ".join(WEAPONS)}', 2)
    if (game / 'Platform.json').is_file() and not a.character.replace('\\', '/').startswith('Assets/') and not a.full_body \
            and not dressing:
        lite = None if a.no_build else steps.run('a mobile body', lite_body, game, a.character, model, a.cls, used_for)
        if lite:
            model = lite
        else:
            print(f'note: {"--no-build" if a.no_build else "Blender was not found and nothing is cached"}: the mobile game '
                  f'keeps the full body ({Path(model).name}); gates C2 and C3 say whether it fits the {a.cls} budget')
    sources, table = [], {}
    for ref in a.animations:
        rel, slots = bring(ref, 'animation')
        sources.append(rel)
        for k, v in slots.items():
            table.setdefault(k, []).extend(v)
    if not sources:
        sources = [model]
    rig = a.rig if a.rig != 'auto' else ('generic' if 'generic' in rigs else (rigs[0] if rigs else GENRES[a.genre]['rig']))

    t = time.time()
    chosen = {}
    for pair in a.slot:
        if '=' not in pair:
            die(f"--slot wants <slot>=<clip>, not '{pair}'")
        chosen[pair.split('=', 1)[0]] = pair.split('=', 1)[1]
    speeds = {}
    for pair in a.speed:
        try:
            speeds[pair.split('=', 1)[0]] = float(pair.split('=', 1)[1])
        except (IndexError, ValueError):
            die(f"--speed wants <slot>=<m/s>, not '{pair}'")
    without = {s for part in a.without for s in part.split(',') if s}
    unknown = [s for s in list(chosen) + list(speeds) + sorted(without) if s not in SLOTS]
    armed = ARMED[kind]
    held_drop = [s for s, _t in slot_list(a.genre, a.tier) if s in armed['drop'] and s not in chosen and s not in without
                 and SLOTS[s][0] != 'later']
    if held_drop:
        print(f'note: held: {kind}: no {", ".join(held_drop)} (they need {"a gun" if kind != "pistol" else "a second clip"}); '
              f'--slot <slot>=<clip> brings one back')
        without |= set(held_drop)
    if 'attack' not in chosen:
        table['attack'] = list(armed['attack']) + [c for c in table.get('attack', []) if c not in armed['attack']]
    if unknown:
        die(f'unknown slot(s) {", ".join(unknown)}: see `characters.py sets --genre {a.genre} --tier {a.tier}`')
    wanted = [(s, tier) for s, tier in slot_list(a.genre, a.tier) if s not in without]
    wired = [s for s, _ in wanted if SLOTS[s][0] != 'later']
    later = [s for s, _ in wanted if SLOTS[s][0] == 'later']
    optional = set(GENRES[a.genre].get('optional', []))
    names = [(src, clip_names(game / src)) for src in sources]
    combo = [x for x in ('attack', 'attack_2', 'attack_3') if x in wired and wiring(a.genre, a.tier, x)[0] == 'action']
    if len(combo) > 1:
        # a combo plays one weapon's hits: the held prop's combo (empty hands: jab, cross, jab), then a pack's own
        for key in [split_key(r)[0] for r in a.animations if r in PACKS or split_key(r)[0] in PACKS]:
            for slot, clip in list(PACKS[key].get('combo', {}).items()) + list(armed['combo'].items()):
                if slot in combo and slot not in chosen:
                    table[slot] = [clip] + [c for c in table.get(slot, []) if c != clip]
    found = resolve_slots(wired, names, table, chosen)
    missing_m = [s for s, tier in wanted if tier == 'm' and s in found and not found[s] and s not in optional]
    if missing_m:
        have = ', '.join(n for _, ns in names for n in ns) or 'no clips at all'
        die(f'no clip for the tier m slot(s) {", ".join(missing_m)} in {", ".join(sources)}.\n  clips there: {have}\n'
            f'  name one (--slot {missing_m[0]}=<clip>), add a pack that has it (--animations), or leave the slot out '
            f'on purpose (--without {missing_m[0]}).')
    lacking = [s for s, tier in wanted if tier == 'm' and s in found and not found[s] and s in optional]
    if lacking:
        print(f'note: no clip for {", ".join(lacking)}, optional for {a.genre}: the set goes on without '
              f'{"them" if len(lacking) > 1 else "it"} (the bridge ignores the calls). Name one with --slot, or add a pack '
              f'that has {"them" if len(lacking) > 1 else "it"} (--animations).')
    steps.add('choose the clips', time.time() - t)
    t = time.time()
    # what the packs lack: built in Blender from their own clips when a pack has a recipe for it (cached per machine)
    built_notes = []
    if rig == 'humanoid' and not a.no_build:
        for key in [split_key(r)[0] for r in a.animations if not r.replace('\\', '/').startswith('Assets/')]:
            pack = PACKS.get(key, {})
            recipes = {r['name'] for r in pack.get('build', [])}
            makes = {slot: c for slot, clips in pack.get('slots', {}).items() for c in clips if c in recipes}
            # --rebuild-gaits: a recipe that "replaces" a slot builds a clip for it even though the pack has one
            swaps = {r['replaces']: r['name'] for r in pack.get('build', []) if r.get('replaces')} if a.rebuild_gaits else {}
            makes.update(swaps)
            own_file = PACKS[key]['folder'] + '/' + PACKS[key]['files'][0]

            def replaces(s):
                # only the pack's own clip (from its own file) is replaced, never one the person chose or brought
                return (s in swaps and s not in chosen and found.get(s) and found[s][0] != swaps[s]
                        and found[s][1].endswith(own_file))

            def needed(s):
                return (not found.get(s) or replaces(s)) and (s in makes or (mirror_of(s) in makes and not found.get(mirror_of(s))))
            need = [s for s in wired if needed(s)]
            sides = {r['name'] for r in pack.get('build', []) if r.get('side')}
            need = [s for s in need if a.build_side_strafes or makes.get(s, makes.get(mirror_of(s) or '', '')) not in sides]
            if not need:
                continue
            side = [r['name'] for r in pack.get('build', []) if r.get('side')]
            if a.build_side_strafes and side:
                print(f'WARNING: --build-side-strafes: {", ".join(side)} turn the legs 90 degrees under a body that faces '
                      f'forward (a hip twist): they read as a crab step, not a side step. A pack with real side steps is '
                      f'better (references/sources.md).')
            got = built_clips(key, steps, a.build_side_strafes, a.rebuild_gaits)
            if got is None:
                built_notes.append(f'{key}: Blender was not found and nothing is cached, so {", ".join(need)} could not be built '
                                   f'(python3 {KIT / "tools" / "forge.py"} blender says how to install it)')
                continue
            files = sorted({makes[s if s in makes else mirror_of(s)] for s in need})
            usable = [c for c in got['clips'] if c['name'] in files and c['ok']]
            for c in got['clips']:
                if c['name'] in files and not c['ok']:
                    built_notes.append(f'{c["name"]} is not used: {"; ".join(c["worse"])} (its source {c["root"]}; '
                                       f'report: {got["folder"]})')
            if usable:
                rels = steps.run(f'get the clips built from {key}', fetch_built, game, key, got, [c['name'] for c in usable], used_for, spec_path)
                for rel in rels:
                    sources.append(rel)
                    names.append((rel, clip_names(game / rel)))
                for slot, c in makes.items():
                    table.setdefault(slot, []).append(c)
                    if replaces(slot) and c in [u['name'] for u in usable]:
                        print(f'note: {slot}: {found[slot][0]} replaced by {c}, built in Blender (--rebuild-gaits)')
                        table[slot] = [c] + [x for x in table[slot] if x != c]
        found = resolve_slots(wired, names, table, chosen)
        t = time.time()
    slots = []
    upper = []
    for s in wired:
        wire, param, layer = wiring(a.genre, a.tier, s)
        clip, source, mirror = None, None, False
        if found[s]:
            clip, source = found[s]
        elif mirror_of(s) and found.get(mirror_of(s)) and rig == 'humanoid':
            (clip, source), mirror = found[mirror_of(s)], True    # the right side: the left one mirrored
        if not clip:
            continue
        if layer == 'upper' and rig != 'humanoid':
            # a mask needs a Humanoid avatar: a Generic rig plays the action full body, on its own trigger (three
            # Any State transitions on one Attack would fire together)
            wire, layer, param = 'trigger', '', SLOTS[s][2]
        row = {'id': s, 'wire': wire, 'clip': clip, 'source': source, 'parameter': param, 'loop': SLOTS[s][1],
               # a strafe, a turn and a forward gait built in Blender (facing +Z) play as authored; a pack's own clips
               # are turned to the body's average facing
               'speed': speeds.get(s, -1),
               'orientation': 'original' if wire in ('strafe', 'turn') or (wire == 'locomotion' and '/Adapted/' in source) else 'body',
               'mirror': mirror, 'footsteps': wire in ('locomotion', 'strafe', 'crouch') and s not in ('idle', 'crouch_idle'),
               'events': []}
        slots.append(row)
        if layer == 'upper':
            upper.append(s)
    absent = [s for s in wired if s not in [r['id'] for r in slots]]
    outfit, props, dressed_rows = None, [], []
    if recipe:
        t = time.time()
        check = sorted({(r['clip'], r['source']) for r in slots})
        check_files = sorted({str(game / src) for _c, src in check})
        got = dress_compared(recipe, style, check_files, [c for c, _s in check], steps)
        if got is None:
            print('note: Blender was not found and this outfit is not cached: the character stays a bare body '
                  f'(python3 {KIT / "tools" / "forge.py"} blender says how to install it)')
        else:
            mobile = None
            if (game / 'Platform.json').is_file() and not a.full_body:
                mobile = steps.run('a mobile dressed body', lite_dressed, got, a.cls)
                if mobile is None:
                    die('the phone body of the dressed character could not be built (char_lite.py; see its log)', 2)
            model, prop_files, atlas, ms, part_rows = steps.run('get the dressed body', install_dressed, game, a.name,
                                                                 recipe, got, used_for, mobile)
            pack_folder = Path(PACKS[body_key]['folder'])
            tex = lambda f: (Path('Assets/ThirdParty') / pack_folder / f).as_posix()
            D = DRESSABLE[body_key]
            skin_mat = D['skin_material'][recipe['body']]
            dressed_rows = [
                {'match': skin_mat, 'color': recipe.get('tint', '#FFFFFF'), 'baseMap': tex(recipe['skin']),
                 'normalMap': tex(D['normal'][recipe['body']]), 'smoothness': 0.3},
                {'match': 'Outfit', 'color': '#FFFFFF', 'baseMap': atlas, 'metallicMap': ms,
                 'normalMap': atlas.replace('_Outfit.png', '_Outfit_N.png'), 'floats': TWO_SIDED}]
            if got.get('garment'):
                g = atlas.replace('_Outfit.png', '_Garment.png')
                dressed_rows.append({'match': 'Garment', 'color': '#FFFFFF', 'baseMap': g, 'metallicMap': g.replace('.png', '_MS.png'),
                                     'normalMap': g.replace('.png', '_N.png'), 'floats': TWO_SIDED})
            for need in (recipe['skin'], D['normal'][recipe['body']]):
                if not (game / tex(need)).is_file():
                    shutil.copyfile(str(cache_root() / body_key / need), str(game / tex(need)))
            poke = got.get('poke', {})
            grip_clip = ARMED[recipe['weapon']].get('grip')
            grip_src = next((src for src, ns in names if grip_clip in ns), '') if grip_clip else ''
            for pr in got.get('props', []):
                holster = next((x.get('holster') or '' for x in recipe['props'] if x['kind'] == pr['kind']), '')
                props.append({'kind': pr['kind'], 'name': pr['name'], 'model': prop_files[pr['name']], 'hand': pr['hand'],
                              'holster': holster, 'socket': 'HandSocket_' + ('R' if pr['hand'] == 'right' else 'L'),
                              'grip': grip_clip if grip_src else '', 'gripSource': grip_src, 'gripTime': 0.0})
            dfm = poke.get('deform', {})
            outfit = {'preset': recipe['theme'], 'style': recipe['style'], 'seed': recipe['seed'],
                      'signature': recipe['signature'], 'features': recipe['features'], 'weapon': recipe['weapon'],
                      'skinMaterials': [skin_mat], 'parts': part_rows, 'skinLeft': got.get('skin_left', 1.0),
                      'pokeWorstCm': poke.get('body_worst', -1.0), 'pokeLost': dfm.get('lost', -1.0),
                      'followCm': dfm.get('drift', -1.0), 'thickMm': dfm.get('thin_mm', -1.0),
                      'insideShare': dfm.get('pen_share', -1.0), 'pokeLayersCm': poke.get('layers_worst', -1.0),
                      'pokeClips': sorted(poke.get('clips', {})), 'pokeRegions': [f'{k} {v}' for k, v in sorted(poke.get('body_cm', {}).items())],
                      'triangles': got.get('tris_total', 0)}
            outfit.update(look_row(got))
            outfit.update(see_row(got))
            shutil.copyfile(str(Path(got['folder']) / 'preview.png'), str(_logs(game) / f'{a.name}_dress.png'))
            if (Path(got['folder']) / 'seethrough.png').is_file():
                shutil.copyfile(str(Path(got['folder']) / 'seethrough.png'), str(_logs(game) / f'{a.name}_seethrough.png'))
            if (Path(got['folder']) / 'compare.png').is_file():
                shutil.copyfile(str(Path(got['folder']) / 'compare.png'), str(_logs(game) / f'{a.name}_compare.png'))
            print(f'  dressed: {got["tris_total"]} triangles, bare skin {got.get("skin_left", 0) * 100:.0f} % of the body; '
                  f'in {len(poke.get("clips", {}))} clips: body through cloth {poke.get("body_worst", 0):.2f} cm, cloth '
                  f'through cloth {poke.get("layers_worst", 0):.2f} cm, follows its body to {dfm.get("drift", 0):.2f} cm, '
                  f'{dfm.get("pen_share", 0) * 100:.1f} % inside the body, thinnest {dfm.get("thin_mm", 0):.1f} mm (gate C28); '
                  f'Blender picture: Logs/characters/{a.name}_dress.png ({time.time() - t:.1f} s)')
    if outfit is None and body_key in DRESSABLE and not own_model:
        # a pack's base body left bare (--outfit none, or no Blender): recorded, so gate C27 fails it
        outfit = {'preset': 'none', 'skinMaterials': [DRESSABLE[body_key]['skin_material'].get(Path(model).name.replace('_Mobile', ''), '*')]}
        print('WARNING: the bare base body' + (' (--outfit none)' if a.outfit == 'none' else '') + '. Gate C27 fails it: '
              'no shipped game shows a mannequin.')
    layers = [{'name': 'UpperBody', 'blending': 'override', 'weight': 1.0, 'mask': UPPER_MASK, 'slots': upper}] if upper else []
    colours = []
    for pair in a.color:
        if '=' not in pair or not re.match(r'^#[0-9A-Fa-f]{6}$', pair.split('=', 1)[1]):
            die(f"--color wants <material>=#RRGGBB, not '{pair}' (the material's name, or * for every material)")
        colours.append({'match': pair.split('=', 1)[0], 'color': pair.split('=', 1)[1]})
    restyle = {'shader': 'Universal Render Pipeline/Lit', 'materials': []}
    if a.restyle:
        try:
            given = json.loads(Path(a.restyle).expanduser().read_text(encoding='utf-8'))
            restyle['shader'] = given.get('shader', restyle['shader'])
            restyle['materials'] = [dict(m) for m in given.get('materials', [])]
        except (OSError, ValueError, AttributeError) as e:
            die(f'--restyle {a.restyle}: {e} (it holds {{"shader": "...", "materials": [{{"match": "...", "color": "#RRGGBB"}}]}})')
    # --color first, then the dressed body's own rows, then --restyle: the first rule that matches a material applies
    restyle['materials'] = colours + dressed_rows + restyle['materials']
    spec = {
        'schema': 'forge-character/v1', 'name': a.name, 'genre': a.genre, 'tier': a.tier, 'class': a.cls, 'rig': rig, 'model': model,
        'scale': 1.0, 'height': a.height, 'clipSources': sources,
        'generic': {'root': a.root, 'hips': a.hips, 'feet': [f for f in a.feet.split(',') if f]},
        'profile': GENRES[a.genre]['profile'], 'slots': slots, 'restyle': restyle, 'layers': layers,
    }
    if outfit:
        spec['outfit'] = outfit
    if props:
        spec['props'] = props
    write_text(spec_path, json.dumps(spec, indent=2) + '\n')
    steps.add('write the spec', time.time() - t)
    mirrored = [r['id'] for r in slots if r['mirror']]
    print(f'spec: {spec_path.relative_to(game).as_posix()} ({rig}, {len(slots)} slots'
          + (f', {len(mirrored)} mirrored ({", ".join(mirrored)})' if mirrored else '')
          + (f'; upper-body layer: {", ".join(upper)}' if upper else '')
          + (f'; left for later: {", ".join(later)}' if later else '') + ')')
    for n in built_notes:
        print(f'note: {n}')
    if absent:
        many = len(absent) > 1
        print(f'note: no clip for {", ".join(absent)}: the packs lack {"them" if many else "it"} and no recipe builds '
              f'{"them" if many else "it"}. Optional: the game plays without {"them" if many else "it"} (the bridge '
              f'ignores the calls). Name a clip (--slot {absent[0]}=<clip>), add a pack (--animations), or build one in '
              f'Blender (characters.py adapt).')
    if own:
        print(f'note: {", ".join(own)}: the game\'s own (--own), no manifest entry')
    if not restyle['materials']:
        body = split_key(a.character)
        other = [Path(b).stem for b in PACKS.get(body[0], {}).get('bodies', []) if Path(b).stem != Path(model).stem]
        print('WARNING: no restyle: this character keeps the look it came with, the look every game that takes '
              f'{Path(model).name} starts from. Two games must not look the same:\n'
              '  - set "restyle" in the spec from Docs/ArtStyle.md (its palette and Unity recipe): a row per material, '
              'match, color, smoothness, metallic, emission, baseMap, shader (references/unity-wiring.md, "The restyle '
              'hook"); --color <material>=#RRGGBB does the colours from the command line; then run build'
              + (f'\n  - or another body: --character {body[0]}:{other[0]}' if other else '')
              + ('\n  - UBC bodies hold a second skin texture beside the first (T_Superhero_*_Ligh*.png): a row with '
                 '"baseMap" swaps it in' if body[0] == 'ubc' else ''))
    if not (game / 'Docs' / 'ArtStyle.md').is_file():
        print('note: no Docs/ArtStyle.md yet. Choose the art style (forge-game), then set "restyle" in the spec and run build.')
    installed = steps.run('install the character tools', install_tools, game, a.update_tools)
    if installed:
        print(f'  installed {len(installed)} tool files from the kit')
    if a.no_unity:
        steps.table()
        return
    code, reports, seconds = run_unity(game, [a.name], not a.no_strip, steps, strict=a.strict)
    show_reports(game, steps, code, reports, seconds, a.strict)


def cmd_build(a):
    steps = Steps()
    game = find_game(a.game)
    names = spec_names(game)
    if a.character and a.character not in names:
        die(f'no Assets/Characters/{a.character}/{a.character}.character.json (specs: {", ".join(names) or "none"})')
    if not names:
        die('no character spec in Assets/Characters: run `characters.py add` first')
    runner(game)
    if private_only(game):
        refuse_public(game, f'this game holds private-only packs ({", ".join(private_only(game))}), which')
    installed = steps.run('install the character tools', install_tools, game, a.update_tools)
    if installed:
        print(f'  installed {len(installed)} tool files from the kit')
    code, reports, seconds = run_unity(game, [a.character] if a.character else names, not a.no_strip, steps, strict=a.strict)   # one step for all
    show_reports(game, steps, code, reports, seconds, a.strict)


def cmd_override(a):
    """An AnimatorOverrideController of a character: other clips in some of its slots (a weapon, another character on
    the same rig). Writes Overrides/<Name>.override.json beside the spec, then builds the character with it."""
    steps = Steps()
    game = find_game(a.game)
    spec_path = game / 'Assets' / 'Characters' / a.character / f'{a.character}.character.json'
    if not spec_path.is_file():
        die(f'no {spec_path.relative_to(game)}: run `characters.py add` first (or --character <Name>)')
    if not re.match(r'^[A-Z][A-Za-z0-9]{0,30}$', a.name):
        die(f"--name '{a.name}' must be PascalCase letters and digits (it names the controller and the prefab)")
    spec = json.loads(spec_path.read_text(encoding='utf-8'))
    ids = {r['id']: r for r in spec.get('slots', [])}
    t = time.time()
    sources = list(spec.get('clipSources', []))
    used_for = a.used_for or f'the {a.name} override of {a.character}'
    for ref in a.animations:
        if ref.replace('\\', '/').startswith('Assets/'):
            rel = ref.replace('\\', '/')
            if not (game / rel).is_file():
                die(f'{rel}: no such file in the game')
            if manifest_entry_for(game, rel) is None and not a.own:
                die(f'{rel} has no entry in assets.manifest.json: adopt it first (characters.py adopt), or --own for the game\'s own file')
            sources.insert(0, rel)
        else:
            _rels, model = steps.run(f'get {ref}', fetch_pack, game, ref, used_for)
            sources.insert(0, model)
    names = [(src, clip_names(game / src)) for src in sources]
    rows = []
    for pair in a.slot:
        if '=' not in pair:
            die(f"--slot wants <slot>=<clip>, not '{pair}'")
        sid, clip = pair.split('=', 1)
        if sid not in ids:
            die(f'{a.character} has no slot {sid} (its slots: {", ".join(ids)})')
        hit = next(((n, src) for src, ns in names for n in ns if n.lower() == clip.lower()), None)
        if not hit:
            die(f'no clip {clip} in {", ".join(sources)} (clips: {", ".join(n for _, ns in names for n in ns)})')
        rows.append({'id': sid, 'clip': hit[0], 'source': hit[1]})
    if not rows:
        die('give at least one --slot <slot>=<clip>')
    out = spec_path.parent / 'Overrides' / f'{a.name}.override.json'
    write_text(out, json.dumps({'schema': 'forge-character-override/v1', 'name': a.name, 'prefab': a.prefab, 'slots': rows},
                               indent=2) + '\n')
    steps.add('write the override', time.time() - t)
    print(f'override: {out.relative_to(game).as_posix()} ({len(rows)} slots: '
          + ', '.join(f'{r["id"]}={r["clip"]}' for r in rows) + (f'; prefab {a.character}{a.name}.prefab' if a.prefab else '') + ')')
    if a.no_unity:
        steps.table()
        return
    runner(game)
    code, reports, seconds = run_unity(game, [a.character], not a.no_strip, steps)
    show_reports(game, steps, code, reports, seconds)


# --- check ----------------------------------------------------------------------------------------------------------

def tracked_files(game):
    """The files git tracks in the game (repo-relative, posix), or None outside a git repo."""
    try:
        r = subprocess.run([shutil.which('git') or 'git', '-C', str(game), 'ls-files', '-z'], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL)
    except OSError:
        return None
    if r.returncode != 0:
        return None
    return [f for f in r.stdout.decode('utf-8', 'replace').split('\0') if f]


def under(path, recorded):
    return path == recorded or path.startswith(recorded.rstrip('/') + '/') or path == recorded + '.meta'


def cmd_check(a):
    """Before every push: no private-only pack may reach a public GitHub repo. Exit 1 when one would."""
    t = time.time()
    game = find_game(a.game)
    problems = licences(game)
    print(f'check: {"FAILED" if problems else "ok"} ({time.time() - t:.1f} s)')
    if problems:
        print('Fix before you push: make the repo private (gh repo edit <owner>/<repo> --visibility private), or drop '
              'the private-only packs (their entries, notices, files and .meta) and take CC0 packs instead. Files '
              'already pushed to a public repo stay in its history: make it private first, then ask the person.')
        sys.exit(1)


def licences(game, quiet=False):
    """The licence gate (C25): what would put a private-only pack in a public repo. Prints its findings unless quiet;
    returns the problems."""
    out = (lambda *x: None) if quiet else print
    manifest = json.loads((game / 'assets.manifest.json').read_text(encoding='utf-8'))
    assets = manifest.get('assets', [])
    private = [x for x in assets if x.get('redistribution') == 'private-only']
    state, detail = remote_visibility(game)
    tracked = tracked_files(game)
    exposed = sorted({f for x in private for r in x.get('files', []) for f in (tracked or []) if under(f, r)})
    problems, notes = [], []
    out(f'remote: {state} ({detail})')
    out(f'packs: {len(assets)} recorded, {len(private)} private-only'
        + (f' ({", ".join(x.get("name", "?") for x in private)})' if private else ''))
    if tracked is None:
        notes.append('not a git repo: nothing is tracked yet')
    else:
        out(f'git tracks {len(exposed)} file(s) of private-only packs')
    if state == 'public':
        if private:
            problems.append(f'{detail} is PUBLIC and the manifest records private-only packs: '
                            f'{", ".join(x.get("name", "?") + " (" + str(x.get("licence")) + ")" for x in private)}')
        if exposed:
            problems.append(f'git tracks {len(exposed)} file(s) of private-only packs in a PUBLIC repo: '
                            f'{", ".join(exposed[:8])}' + (f' and {len(exposed) - 8} more' if len(exposed) > 8 else ''))
    elif state == 'unknown' and private:
        problems.append(f'cannot tell whether the remote is public ({detail}), and the game holds private-only packs')
    elif state == 'none' and private:
        notes.append('no remote yet: when you create one, make it private (gh repo create --private)')
    unsaid = [x.get('name', '?') for x in assets if x.get('kind') in ('character', 'animation') and 'redistribution' not in x]
    if unsaid:
        notes.append(f'character packs with no "redistribution" in the manifest: {", ".join(unsaid)}')
    for spec in [game / 'Assets' / 'Characters' / n / f'{n}.character.json' for n in spec_names(game)]:
        try:
            data = json.loads(spec.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        for rel in [data.get('model', '')] + list(data.get('clipSources', [])):
            if rel and manifest_entry_for(game, rel) is None:
                notes.append(f'{spec.name}: {rel} has no manifest entry (the game\'s own, or adopt it)')
    for n in notes:
        out(f'note: {n}')
    for p in problems:
        out(f'FAIL {p}')
    return problems


def cmd_gate_unity(a):
    """The Unity gates on a game's characters as they are: one editor run that builds nothing (CharacterGates.cs), the
    same checks and gates add and build run, plus the licence gate. Exit 1 when a check or gate fails, 2 when Unity
    gave no report."""
    steps = Steps()
    game = find_game(a.game)
    names = spec_names(game)
    if a.character and a.character not in names:
        die(f'no Assets/Characters/{a.character}/{a.character}.character.json (specs: {", ".join(names) or "none"})', 2)
    if not names:
        die('no character spec in Assets/Characters: run `characters.py add` first', 2)
    runner(game)
    installed = steps.run('install the character tools', install_tools, game, False)
    if installed:
        print(f'  installed {len(installed)} tool files from the kit (the gates run the kit\'s code)')
    platform = a.platform or ('mobile' if (game / 'Platform.json').is_file() else 'pc')
    names = [a.character] if a.character else names
    # the class is each spec's own ("class"); --class overrides it for this run
    code, reports, seconds = run_unity(game, names, False, steps, method=GATES, kind='gates',
                                       env={'FORGE_GATE_CLASS': a.cls or '', 'FORGE_GATE_PLATFORM': platform})
    t = time.time()
    problems = licences(game, quiet=True)
    steps.add('licences (C25)', time.time() - t, quiet=True)
    inside = sum(p['seconds'] for r in reports.values() if r for p in r.get('timings', []))
    steps.add('unity: open the project, import assets', max(0.0, seconds - inside), quiet=True)
    bad, missing = 0, 0
    for name, report in reports.items():
        if report is None:
            print(f'{name}: no gate report from Unity (exit code {code}): read Logs/forge/compile.log and '
                  f'Logs/forge/step_CharacterGates.Run.log')
            missing += 1
            continue
        for p in report.get('timings', []):
            steps.add(f'unity{" " + name if len(reports) > 1 else ""}: {p["phase"]}', p['seconds'], quiet=True)
        report['checks'].append({'id': 'C25', 'name': 'licences', 'ok': not problems, 'value': f'{len(problems)} problem(s)',
                                 'threshold': 'no private-only pack in a public repo (characters.py check)',
                                 'detail': ' | '.join(problems)})
        report['checks'].append({'id': 'C20', 'name': 'compression error', 'ok': True, 'skipped': True,
                                 'detail': 'not built: it needs a second import without compression'})
        strip = game / 'Logs' / 'characters' / f'{name}_strip.png'
        report['checks'].append({'id': 'C26', 'name': 'visual review', 'ok': True, 'skipped': True,
                                 'detail': f'a person or an agent looks: {strip}' if strip.is_file() else 'build makes the strips to look at'})
        cls = a.cls or json.loads((game / 'Assets' / 'Characters' / name / f'{name}.character.json').read_text(encoding='utf-8')).get('class') or 'hero'
        print(f'{name}: {cls} on {platform}, rig {report.get("rig")}, height {report.get("height", 0):.2f} m')
        print_checks(report)
        for w in report.get('warnings', []):
            print(f'  note: {w}')
        failed = [c for c in report['checks'] if not c['ok']]
        counts = (sum(1 for c in report['checks'] if c.get('id') and c['ok'] and not c.get('skipped')),
                  sum(1 for c in report['checks'] if not c['ok']), sum(1 for c in report['checks'] if c.get('skipped')))
        print(f'{name}: {"FAILED" if failed else "passed"}: {counts[0]} gates passed, {counts[1]} failed, {counts[2]} skipped; '
              f'details in Logs/characters/{name}.gates.json')
        bad += bool(failed)
    steps.table()
    if missing:
        sys.exit(2)
    if bad or code != 0:
        sys.exit(1)


# --- Blender --------------------------------------------------------------------------------------------------------

def blender_path():
    """The Blender binary as `forge.py blender` finds it, or '' (forge.py has printed why)."""
    r = subprocess.run([sys.executable, str(HERE.parent / 'forge.py'), 'blender'], stdout=subprocess.PIPE)
    path = r.stdout.decode('utf-8', 'replace').strip()
    return path if r.returncode == 0 and path else ''


def blender():
    """The Blender binary; exits 2 without one (forge.py said why; 2 = could not run, never a failed gate)."""
    return blender_path() or sys.exit(2)


def run_blender(script, a, own):
    """One of the kit's Blender scripts on the files given: their options go through as they are, the script prints
    its own table (PASS / FAIL / SKIP rows and notes), and its exit code is this command's."""
    path = HERE.parent / 'blender' / script
    if not path.is_file():
        die(f'{path} is missing: this copy of the kit does not have the Blender character scripts (tools/blender/char_*.py). '
            f'Update the unity-forge plugin.', 2)
    files = []
    for name in a.files:
        p = Path(name).expanduser()
        if not p.exists():
            die(f'{p}: no such file or folder', 2)
        files.append(str(p.resolve()))
    args = files + own
    for flag, value in (('--json', a.json), ('--rig', a.rig), ('--character', a.character), ('--height', a.height),
                        ('--clips', a.clips), ('--loop', a.loop), ('--oneshot', a.oneshot)):
        if value not in (None, ''):
            args += [flag, str(Path(value).expanduser().resolve()) if flag == '--character' else str(value)]
    t = time.time()
    # --factory-startup: no add-ons, no user preferences, nothing from the file's folder; a script error is exit 1
    # an uncaught error in the script is exit 2, as the scripts' own bad input or crash: exit 1 stays a failed gate
    code = subprocess.run([blender(), '-b', '--factory-startup', '--python-exit-code', '2', '-P', str(path), '--'] + args + a.more).returncode
    print(f'{script}: exit code {code} ({time.time() - t:.1f} s)')
    sys.exit(code)


CLIP_GATES = ('C8a', 'C8b', 'C8c', 'C9', 'C10a', 'C10b', 'C11', 'C12a', 'C12c')
# A built clip against the clip it came from, number by number (char_measure.py's rows): worse is beyond the source by
# more than max(absolute, share of the source). Loops: foot slide, seam, pops, planted foot height, ground. One-shots
# (the gates C8 to C11 and C12c are for loops): pops of the hips and head, and the ground under a planted foot.
# 'up' means a larger number is worse; 'down' a smaller one (the ground: more negative is deeper in the floor). A pop
# ratio under POP_NOISE (half the gates' 8x) is not compared: a turn is not an idle, and both are calm.
MARGINS = {
    'foot_slide_cm': ('loop', 'up', 0.25, 0.05), 'loop_error_cm': ('loop', 'up', 0.2, 0.0),
    'loop_error_deg': ('loop', 'up', 0.5, 0.0), 'pop_ratio': ('loop', 'up', 1.0, 0.10),
    'contact_gap_cm': ('loop', 'up', 0.25, 0.05), 'grounded_lowest_cm': ('any', 'down', 0.25, 0.0),
    'pop_body': ('one-shot', 'up', 1.0, 0.10),
}
POP_NOISE = 4.0
ADAPT_SCRIPTS = ('char_adapt.py', 'char_measure.py', 'char_gates.py', 'rigmap.py')


def blender_quiet(script, args, log):
    """A kit Blender script with its output in a log file; (exit code, seconds)."""
    t = time.time()
    with open(log, 'w', encoding='utf-8') as out:
        code = subprocess.run([blender(), '-b', '--factory-startup', '--python-exit-code', '2', '-P',
                               str(HERE.parent / 'blender' / script), '--'] + args, stdout=out, stderr=subprocess.STDOUT).returncode
    return code, time.time() - t


def adapt_and_gate(files, recipes, out, character, prefix, fps):
    """char_adapt.py on the recipes, then char_gates.py on what it made and on the clips it came from. Returns the
    adapt report with, per clip: 'failed' (clip gates it fails), 'inherited' (those its source fails too), 'worse'
    (those its source passes) and 'ok' (nothing worse). Dies with the log's tail when Blender fails."""
    out.mkdir(parents=True, exist_ok=True)
    write_text(out / 'recipes.json', json.dumps(recipes, indent=1) + '\n')
    args = [str(f) for f in files] + (['--character', str(character)] if character else []) + [
        '--recipe', str(out / 'recipes.json'), '--out', str(out), '--json', str(out / 'adapt.json')] + (['--prefix', prefix] if prefix else [])
    code, sec_adapt = blender_quiet('char_adapt.py', args, out / 'adapt.log')
    if code != 0:
        lines = (out / 'adapt.log').read_text(encoding='utf-8', errors='replace').strip().splitlines()
        said = [x for x in lines if x.startswith('error:')] or lines[-6:]
        die('char_adapt.py: %s (exit code %d; log: %s)' % (' | '.join(said), code, out / 'adapt.log'), 2)
    report = json.loads((out / 'adapt.json').read_text(encoding='utf-8'))
    by_recipe = {r['name']: r for r in recipes}

    def root(name):
        while name in by_recipe:
            name = by_recipe[name]['clip']
        return name
    built = [c['name'] for c in report['clips']]
    roots = sorted({root(n) for n in built})
    gate_files = [c['file'] for c in report['clips']]
    body = character or files[0]
    gargs = gate_files + (list(map(str, files)) if character else []) + ['--character', str(body), '--class', 'hero',
                                                                          '--platform', 'pc', '--fps', str(fps),
                                                                          '--clips', ','.join(built + roots),
                                                                          '--json', str(out / 'gates.json')]
    loops = [c['name'] for c in report['clips'] if c['kind'] == 'loop']
    once = [c['name'] for c in report['clips'] if c['kind'] != 'loop']
    gargs += (['--loop', ','.join(loops)] if loops else []) + (['--oneshot', ','.join(once)] if once else [])
    code, sec_gate = blender_quiet('char_gates.py', gargs, out / 'gates.log')
    if code == 2 or not (out / 'gates.json').is_file():
        tail = (out / 'gates.log').read_text(encoding='utf-8', errors='replace').strip().splitlines()[-6:]
        die('char_gates.py could not run (exit code %d): %s\n  log: %s' % (code, ' | '.join(tail), out / 'gates.log'), 2)
    gates = json.loads((out / 'gates.json').read_text(encoding='utf-8'))
    fails = {}
    for g in gates.get('gates', []):
        if g['id'] in CLIP_GATES:
            for name in g.get('failed', []):
                fails.setdefault(name, []).append(g['id'])
    rows = {r['name']: r for r in gates.get('clips', [])}
    for c in report['clips']:
        c['root'] = root(c['name'])
        c['failed'] = fails.get(c['name'], [])
        c['inherited'] = [g for g in c['failed'] if g in fails.get(c['root'], [])]
        c['worse'] = [g for g in c['failed'] if g not in c['inherited']]
        mine, src = rows.get(c['name'], {}), rows.get(c['root'], {})
        kind = 'loop' if c['kind'] == 'loop' else 'one-shot'
        c['compared'] = {}
        for key, (applies, way, absolute, share) in MARGINS.items():
            a, b = mine.get(key), src.get(key)
            if applies not in ('any', kind) or a is None or b is None:
                continue
            margin = max(absolute, share * abs(b))
            bad = a > b + margin if way == 'up' else a < b - margin
            if key.startswith('pop') and a < POP_NOISE:
                bad = False
            c['compared'][key] = [a, b, round(margin, 3)]
            if bad:
                c['worse'].append(f'{key} {a:g} against {b:g} (margin {margin:.2f})')
        c['worse'] += c.get('reject', [])
        c['ok'] = not c['worse']
        c['file'] = Path(c['file']).name
    report['gate_seconds'], report['adapt_seconds'] = round(sec_gate, 2), round(sec_adapt, 2)
    return report


def print_adapted(report):
    print('clip\top\tsource\tframes\tclass\tm/s\tdirection\tslide cm\tpops\tgates')
    for c in report['clips']:
        m = c['measure']
        if not c['ok']:
            gate = 'NOT USED: ' + '; '.join(c['worse'])
        elif c['failed']:
            gate = 'ok (inherits ' + ', '.join(c['inherited']) + f' from {c["root"]})'
        else:
            gate = 'ok'
        vs = c.get('compared', {})
        if 'foot_slide_cm' in vs:
            gate += f' [slide {vs["foot_slide_cm"][0]:g} cm, source {vs["foot_slide_cm"][1]:g}]'
        extra = []
        for k in ('yaw', 'planted_drift_cm', 'feet_ik_miss_cm', 'floor_lift_cm', 'foot_lock_cm', 'speed_mps', 'removed_speed_mps'):
            if k in c:
                extra.append(f'{k} {c[k]}')
        if c.get('aligned_to'):
            extra.append(f'aligned {c["aligned_to"]["shifted_frames"]} frames to {c["aligned_to"]["clip"]}')
        print(f'{c["name"]}\t{c["op"]}\t{c["clip"]}\t{c["frames"]}\t{m["class"]}\t{m["root_speed_mps"]:.2f}\t'
              f'{m["travel"] or "-"}\t{m["foot_slide_cm"]}\t{m["pop_ratio"]}\t{gate}' + (f'\t({"; ".join(extra)})' if extra else ''))
        for w in c.get('warnings', []):
            print(f'  warning: {c["name"]}: {w}')


def built_clips(key, steps, side=False, gaits=False):
    """The clips a pack's recipes build, from the cache or built now: {'folder', 'clips': [...]}, or None when nothing
    is cached and Blender is missing. side: the 90-degree side strafes too. The cache key is the recipes built, the
    kit's Blender scripts and the pack's model file: a kit that changes any of them builds again."""
    pack, info = PACKS[key], cached(key)
    if not info:
        die(how_to_seed(key))
    recipes = [r for r in pack['build'] if (side or not r.get('side')) and (gaits or not (r.get('replaces') or r.get('gaits')))]
    names = {r['name'] for r in recipes}
    for r in recipes:       # a recipe that starts from a side strafe needs it built too
        if r['clip'] not in names and any(x['name'] == r['clip'] for x in pack['build']):
            recipes = [x for x in pack['build'] if x['name'] == r['clip']] + recipes
    model = info['folder'] / pack['files'][0]
    h = hashlib.sha256(json.dumps(recipes, sort_keys=True).encode('utf-8'))
    for name in ADAPT_SCRIPTS:
        h.update((HERE.parent / 'blender' / name).read_bytes())
    h.update(info['files'][pack['files'][0]].encode('utf-8'))
    digest = h.hexdigest()[:16]
    base = cache_root() / f'{key}-built'
    folder = base / digest
    if (folder / 'built.json').is_file():
        got = json.loads((folder / 'built.json').read_text(encoding='utf-8'))
        if all((folder / c['file']).is_file() and sha256(folder / c['file']) == c['sha256'] for c in got['clips']):
            got['folder'] = str(folder)
            print(f'  built clips of {key}: from the cache ({len(got["clips"])} clips, {folder})')
            return got
    if not blender_path():
        return None
    t = time.time()
    work = base / (digest + '.work')
    if work.exists():
        shutil.rmtree(work)
    report = adapt_and_gate([model], recipes, work, None, Path(pack['files'][0]).stem.split('_')[0], 30)
    for c in report['clips']:
        c['sha256'] = sha256(work / c['file'])
    report['built'] = time.strftime('%Y-%m-%d')
    write_text(work / 'built.json', json.dumps(report, indent=1) + '\n')
    for old in base.iterdir():
        if old.is_dir() and old != work and old.name.endswith('.work'):
            shutil.rmtree(old)
    if len([d for d in base.iterdir() if d.is_dir()]) > 4:      # keep a few builds (with and without side strafes)
        for old in sorted((d for d in base.iterdir() if d.is_dir() and d != work), key=lambda d: d.stat().st_mtime)[:-3]:
            shutil.rmtree(old)
    work.rename(folder)
    report['folder'] = str(folder)
    steps.add(f'blender: build {len(report["clips"])} clips of {key} (adapt {report["adapt_seconds"]:.1f} s, compare '
              f'{report["gate_seconds"]:.1f} s)', time.time() - t)
    print_adapted(report)
    return report


def fetch_built(game, key, got, wanted, used_for, rewriting=None):
    """Built clips of a pack into the game, beside the pack, with their manifest entry: CC0 like their source."""
    pack = PACKS[key]
    folder = Path(got['folder'])
    dest = game / 'Assets' / 'ThirdParty' / pack['folder'] / 'Adapted'
    dest.mkdir(parents=True, exist_ok=True)
    rels = []
    for c in got['clips']:
        if c['name'] not in wanted:
            continue
        if not (dest / c['file']).exists() or sha256(dest / c['file']) != c['sha256']:
            shutil.copyfile(str(folder / c['file']), str(dest / c['file']))
        rels.append((dest / c['file']).relative_to(game).as_posix())
    # built files this build no longer gives and no character spec uses: out of the game and the manifest
    used = set()
    for sp in [game / 'Assets' / 'Characters' / n / f'{n}.character.json' for n in spec_names(game)]:
        if rewriting is not None and sp.resolve() == Path(rewriting).resolve():
            continue      # the spec `add` is writing again
        try:
            used |= set(json.loads(sp.read_text(encoding='utf-8')).get('clipSources', []))
        except ValueError:
            pass
    keep = set(rels)
    gone = [f for f in sorted(dest.glob('*.fbx')) if f.relative_to(game).as_posix() not in keep | used]
    for f in gone:
        f.unlink()
        meta = f.with_name(f.name + '.meta')
        if meta.exists():
            meta.unlink()
    if gone:
        path = game / 'assets.manifest.json'
        manifest = json.loads(path.read_text(encoding='utf-8'))
        old = {f.relative_to(game).as_posix() for f in gone}
        for x in manifest.get('assets', []):
            x['files'] = [f for f in x.get('files', []) if f not in old]
        manifest['assets'] = [x for x in manifest.get('assets', []) if x.get('files')]
        write_text(path, json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
        print(f'  removed {len(gone)} built clip(s) no character uses: {", ".join(f.name for f in gone)}')
    ops = sorted({f'{c["name"]} ({c["op"]} of {c["clip"]})' for c in got['clips'] if c['name'] in wanted})
    changes = (f'built from the pack\'s own clips by unity-forge tools/blender/char_adapt.py, {got.get("built", "")}: '
               + '; '.join(ops) + '. Each file holds the pack\'s mesh and one take')
    entry = {'name': pack['name'] + ', adapted clips', 'source': pack['source'], 'url': pack['page'], 'author': pack['author'],
             'licence': CC0['licence'], 'licence_url': CC0['licence_url'], 'store': False,
             'version': f'built {got.get("built", "")} from the cached {key}', 'files': rels, 'used_for': used_for,
             'changes': changes, 'kind': 'animation', 'rig': pack['rig'], 'clips': len(rels), 'redistribution': 'public'}

    def notice(files):
        return (f"\n## {pack['name']}, adapted clips\n\n{pack['author']}, {pack['page']}. {CC0['licence']} "
                f"({CC0['licence_url']}). Files: {', '.join('`' + r + '`' for r in files)}. Used for {used_for}. "
                f"Changes: {changes}.\n")
    record(game, entry, notice)
    return rels


def cmd_adapt(a):
    """Builds clips in Blender from recipes, one FBX per clip, gated against their sources."""
    steps = Steps()
    files = [Path(f).expanduser().resolve() for f in a.files]
    for f in files + ([Path(a.character).expanduser()] if a.character else []):
        if not f.exists():
            die(f'{f}: no such file or folder', 2)
    try:
        recipes = json.loads(Path(a.recipe).expanduser().read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        die(f'--recipe {a.recipe}: {e}', 2)
    blender()      # exits 2 with forge.py's words when Blender is missing
    out = Path(a.out).expanduser().resolve()
    t = time.time()
    report = adapt_and_gate(files, recipes, out, Path(a.character).expanduser().resolve() if a.character else None,
                            a.prefix, a.fps)
    steps.add(f'blender: adapt {len(report["clips"])} clips', report['adapt_seconds'])
    steps.add('blender: clip gates (built and source clips)', report['gate_seconds'])
    print_adapted(report)
    write_text(out / 'adapt.json', json.dumps(report, indent=1) + '\n')
    print(f'files: {out} (logs: adapt.log, gates.log; reports: adapt.json, gates.json)')
    steps.add('the rest', max(0.0, time.time() - t - report['adapt_seconds'] - report['gate_seconds']), quiet=True)
    steps.table()
    worse = [c['name'] for c in report['clips'] if not c['ok']]
    if worse:
        print(f'FAIL: {", ".join(worse)}: worse than their source beyond the margins, or rejected (adapt.json, gates.log)')
        sys.exit(1)


def cmd_measure(a):
    run_blender('char_measure.py', a, [])


def cmd_gate(a):
    own = ['--class', a.cls, '--platform', a.platform]
    own += ['--fps', str(a.fps)] if a.fps is not None else []
    own += ['--height-range', a.height_range] if a.height_range else []
    own += ['--slide-cm', str(a.slide_cm)] if a.slide_cm is not None else []
    own += ['--a-pose'] if a.a_pose else []
    run_blender('char_gates.py', a, own)


def cmd_sheet(a):
    own = ['--out', str(Path(a.out).expanduser().resolve())]
    own += ['--frames', str(a.frames)] if a.frames is not None else []
    own += ['--tile', str(a.tile)] if a.tile is not None else []
    run_blender('char_sheet.py', a, own)


# --- command line ---------------------------------------------------------------------------------------------------

def main():
    for stream in (sys.stdout, sys.stderr):   # clip and pack names in any script, on any Windows console code page
        stream.reconfigure(encoding='utf-8', errors='replace', line_buffering=True)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('sets', help='the animation slots of a genre at a tier')
    c.add_argument('--genre', choices=sorted(GENRES), required=True)
    c.add_argument('--tier', choices=TIERS, default='m')
    c.add_argument('--json', action='store_true')
    c.set_defaults(fn=cmd_sets)
    c = sub.add_parser('packs', help='the CC0 packs known by key, and which are cached')
    c.set_defaults(fn=cmd_packs)
    c = sub.add_parser('seed', help='put a pack a person downloaded into the cache')
    c.add_argument('key')
    c.add_argument('path', help='the downloaded zip, or its unpacked folder')
    c.set_defaults(fn=cmd_seed)
    c = sub.add_parser('get', help='copy cached CC0 packs into a game, with manifest and credits')
    c.add_argument('game')
    c.add_argument('--used-for', required=True, help='the role, for the manifest')
    c.add_argument('keys', nargs='+', help=f'{", ".join(PACKS)}; key:<model> picks another model of a pack')
    c.set_defaults(fn=cmd_get)
    c = sub.add_parser('adopt', help='record a pack a person downloaded (private-only unless --public)')
    c.add_argument('game')
    c.add_argument('path', help='a file or folder, inside or outside the game')
    c.add_argument('--source', choices=sorted(SOURCES), required=True)
    c.add_argument('--licence', '--license', dest='licence', required=True, help='the licence, as its text names it')
    c.add_argument('--licence-url', '--license-url', dest='licence_url', default='')
    c.add_argument('--name', help='the pack name (default: the file or folder name)')
    c.add_argument('--author', default='')
    c.add_argument('--url', default='', help='the page it came from')
    c.add_argument('--kind', choices=['character', 'animation'])
    c.add_argument('--rig', choices=['humanoid', 'generic'], default='humanoid')
    c.add_argument('--used-for', default='characters')
    c.add_argument('--public', action='store_true', help='the licence allows a public repo (CC0, CC BY): you checked it')
    c.set_defaults(fn=cmd_adopt)
    c = sub.add_parser('add', help='the one command: packs, spec, Unity import, controller, prefab, strip')
    c.add_argument('game')
    c.add_argument('--genre', choices=sorted(GENRES), required=True)
    c.add_argument('--tier', choices=TIERS, default='m')
    c.add_argument('--name', default='Player', help='PascalCase: Assets/Characters/<Name>/')
    c.add_argument('--character', default='ubc', help='a pack key (ubc, ubc:<model>) or a model path inside the game (Assets/...)')
    c.add_argument('--animations', nargs='*', default=['ual1'], help='pack keys or files inside the game; none = the clips in the model file')
    c.add_argument('--rig', choices=['auto', 'humanoid', 'generic'], default='auto')
    c.add_argument('--slot', action='append', default=[], metavar='ID=CLIP', help='name the clip of a slot')
    c.add_argument('--without', action='append', default=[], metavar='ID,ID', help='leave slots out on purpose')
    c.add_argument('--speed', action='append', default=[], metavar='ID=M/S', help='a locomotion clip whose speed cannot be measured (no feet)')
    c.add_argument('--color', '--colour', dest='color', action='append', default=[], metavar='MATERIAL=#RRGGBB',
                   help="restyle: a material's base colour (* = every material)")
    c.add_argument('--restyle', metavar='FILE', help='restyle: a JSON file with the spec\'s "restyle" object '
                   '(shader, and per material: match, color, smoothness, metallic, emission, baseMap, shader, floats, colors)')
    c.add_argument('--height', type=float, default=0.0, help='this character stands this tall, in metres (the prefab is scaled)')
    c.add_argument('--feet', default='', help='Generic rig: foot bones, comma separated (default: found by name)')
    c.add_argument('--hips', default='', help='Generic rig: the hips or body bone')
    c.add_argument('--root', default='', help='Generic rig: the root motion bone, if the rig has one')
    c.add_argument('--used-for', default='', help='the role, for the manifest')
    c.add_argument('--own', action='store_true', help='the Assets/ files given that have no manifest entry are the '
                   'game\'s own (made in this repo), not a download')
    c.add_argument('--no-strip', action='store_true', help='skip the pose strip (no graphics needed)')
    c.add_argument('--no-unity', action='store_true', help='stop after the spec')
    c.add_argument('--no-build', action='store_true', help='do not build missing clips in Blender (the slots stay empty)')
    c.add_argument('--build-side-strafes', action='store_true', help='also build the 90-degree side strafes (a hip twist: '
                   'they read as a crab step); without them a side move turns the body 45 degrees onto a diagonal')
    c.add_argument('--force', action='store_true', help='write an existing spec again')
    c.add_argument('--update-tools', action='store_true', help="copy the kit's character tools over the game's")
    c.add_argument('--class', dest='cls', choices=['hero', 'npc', 'crowd'], default='hero',
                   help='the budget class of gates C2 to C4, written to the spec (a mobile body is built to it)')
    c.add_argument('--full-body', action='store_true', help='a mobile game keeps the pack\'s full body (no lighter copy)')
    c.add_argument('--rebuild-gaits', action='store_true', help='the pack\'s forward run and sprint rebuilt in Blender '
                   '(played backward twice: facing +Z, foot-locked) instead of turned straight by a rotation offset')
    c.add_argument('--strict', action='store_true', help='a failed [P] gate stops the run too (else it warns)')
    c.add_argument('--outfit', default='auto', help=f'dress the body: auto (from the art style), a theme '
                   f'({", ".join(THEMES)}), or none (the bare base body: gate C27 fails it)')
    c.add_argument('--weapon', default='auto', help=f'the held prop: auto (from the theme and genre), or one of {", ".join(WEAPONS)}; '
                   'the attack slot plays its clip (none: a jab)')
    c.add_argument('--style', help='an art style id for the outfit (default: the one in Docs/ArtStyle.md)')
    c.set_defaults(fn=cmd_add)
    c = sub.add_parser('dress', help='Blender: the outfit add would give a character, pictured (nothing in the game changes)')
    c.add_argument('game')
    c.add_argument('--name', default='Player')
    c.add_argument('--genre', choices=sorted(GENRES), default='third-person')
    c.add_argument('--outfit', default='auto')
    c.add_argument('--weapon', default='auto')
    c.add_argument('--style', help='an art style id (default: the one in Docs/ArtStyle.md)')
    c.add_argument('--body', help='a body of the ubc pack (default: chosen by the game\'s name)')
    c.set_defaults(fn=cmd_dress)
    c = sub.add_parser('build', help='run the Unity step again for the specs in Assets/Characters')
    c.add_argument('game')
    c.add_argument('--character', help='one spec by name (default: all)')
    c.add_argument('--no-strip', action='store_true')
    c.add_argument('--update-tools', action='store_true', help="copy the kit's character tools over the game's")
    c.add_argument('--strict', action='store_true', help='a failed [P] gate stops the run too (else it warns)')
    c.set_defaults(fn=cmd_build)
    c = sub.add_parser('override', help='an AnimatorOverrideController of a character: other clips in some slots')
    c.add_argument('game')
    c.add_argument('--character', default='Player', help='the base character (its spec\'s name)')
    c.add_argument('--name', required=True, help='PascalCase: Overrides/<Name>.overrideController (a weapon, a variant)')
    c.add_argument('--slot', action='append', default=[], metavar='ID=CLIP', help='a slot and the clip it plays instead')
    c.add_argument('--animations', nargs='*', default=[], help='packs or files inside the game with the clips (the base\'s sources by default)')
    c.add_argument('--prefab', action='store_true', help='also a prefab variant of the character on the override')
    c.add_argument('--used-for', default='', help='the role, for the manifest')
    c.add_argument('--own', action='store_true', help='the Assets/ files given are the game\'s own')
    c.add_argument('--no-strip', action='store_true')
    c.add_argument('--no-unity', action='store_true', help='stop after the override file')
    c.set_defaults(fn=cmd_override)
    c = sub.add_parser('gate-unity', help='the Unity gates on the characters as they are (builds nothing); exit 1 on a fail')
    c.add_argument('game')
    c.add_argument('--character', help='one spec by name (default: all)')
    c.add_argument('--class', dest='cls', choices=['hero', 'npc', 'crowd'], help='the budget class (C2 to C4) for this run; '
                   'default: each spec\'s "class" (hero when it has none)')
    c.add_argument('--platform', choices=['pc', 'mobile'], help='the budget platform (default: mobile when the game has Platform.json)')
    c.set_defaults(fn=cmd_gate_unity)
    c = sub.add_parser('check', help='before every push: exit 1 when a private-only pack would reach a public repo')
    c.add_argument('game')
    c.set_defaults(fn=cmd_check)
    def blender_command(name, fn, help):
        c = sub.add_parser(name, help=help)
        c.add_argument('files', nargs='+', help='model or clip files (.fbx .glb .gltf, or one .blend), or a folder of them')
        c.add_argument('--json', help='write the result here')
        c.add_argument('--rig', help='auto (default), mixamo, ual, unity, mpfb')
        c.add_argument('--character', help='the skinned character, when the files hold clips only')
        c.add_argument('--height', type=float, help='measure as if the character were this tall (metres)')
        c.add_argument('--clips', help='only these clips (comma list, * and ? allowed)')
        c.add_argument('--loop', help='clips to treat as loops whatever their name')
        c.add_argument('--oneshot', help='clips to treat as one-shots whatever their name')
        c.set_defaults(fn=fn)
        return c

    blender_command('measure', cmd_measure, 'Blender: per clip fps, frames, kind, loop error, ground speed, contacts, foot slide')
    c = blender_command('gate', cmd_gate, 'Blender: the character gates C1 to C12; exit 1 on a failed gate')
    c.add_argument('--class', dest='cls', choices=['hero', 'npc', 'crowd'], required=True)
    c.add_argument('--platform', choices=['pc', 'mobile'], required=True)
    c.add_argument('--fps', type=float, help='the frame rate every clip must have (default 30)')
    c.add_argument('--height-range', help='allowed height in metres, e.g. 1.5,2.0')
    c.add_argument('--slide-cm', type=float, help='foot slide limit per contact in cm (default 2; a far or top-down camera may use 4)')
    c.add_argument('--a-pose', action='store_true', help='the rest pose is an A-pose on purpose')
    c = blender_command('sheet', cmd_sheet, 'Blender: a contact sheet: turnaround, then a side row and a feet row per clip')
    c.add_argument('--out', required=True, help='the PNG to write')
    c.add_argument('--frames', type=int, help='frames per clip (default 6)')
    c.add_argument('--tile', type=int, help='tile width in pixels (default 240)')
    c = sub.add_parser('adapt', help='Blender: build clips from recipes (loop cut, in place, reverse, strafe, turn, '
                       'redirect), one FBX per clip, gated against their sources')
    c.add_argument('files', nargs='+', help='the source files (a pack, or a clip file with --character)')
    c.add_argument('--recipe', required=True, help='a JSON list of recipes (tools/blender/char_adapt.py lists the ops)')
    c.add_argument('--out', required=True, help='the folder for the FBX files and the reports')
    c.add_argument('--character', help='the skinned character, when the files hold clips only')
    c.add_argument('--prefix', default='', help='files are <prefix>@<clip>.fbx')
    c.add_argument('--fps', type=float, default=30.0, help='the frame rate the clips must have (gate C12a)')
    c.set_defaults(fn=cmd_adapt)
    a, more = ap.parse_known_args()
    if more and a.cmd not in ('measure', 'gate', 'sheet'):
        ap.error(f'unrecognized arguments: {" ".join(more)}')
    a.more = more
    a.fn(a)


if __name__ == '__main__':
    main()
