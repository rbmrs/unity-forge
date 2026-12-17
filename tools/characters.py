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
                  'attack': ['Sword_Attack', 'Punch_Jab'], 'attack_2': ['Punch_Cross'], 'attack_3': ['Punch_Jab'],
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
        'about': 'two textured humanoid bodies (base colour, normal, roughness; a second skin texture each), the '
                 'UAL rig; the zip\'s hairstyles are separate models, not taken'},
}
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
        keep |= {n.lower() for n in pack.get('extras', {}).get(base, []) if n.lower() in members}
        if base.lower().endswith('.gltf'):
            keep |= {n for n in buffers_in(data) if n in members}
    missing = sorted(n for _, base, _r in models for n in pack.get('extras', {}).get(base, []) if n.lower() not in members)
    folder = cache_root() / a.key
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    files = {}
    for low in sorted(keep):
        _, base, read = members[low]
        (folder / base).write_bytes(read())
        files[base] = sha256(folder / base)
    info = {'key': a.key, 'name': pack['name'], 'seeded_from': src.name, 'seeded': time.strftime('%Y-%m-%d'), 'files': files}
    write_text(folder / 'pack.json', json.dumps(info, indent=2) + '\n')
    size = sum((folder / f).stat().st_size for f in files)
    n_models = sum(f.lower().endswith(MODELS) for f in files)
    n_images = sum(f.lower().endswith(('.png', '.jpg', '.jpeg', '.tga')) for f in files)
    takes = ', '.join(f'{m[1]} {len(take_names(folder / m[1]))} takes' for m in models)
    print(f'{a.key}: {len(files)} files ({n_models} models, {n_images} images, the licence), {size / 1e6:.1f} MB in '
          f'{folder} ({time.time() - t:.1f} s); {takes}')
    if missing:
        print(f'note: {src.name} lacks {", ".join(missing)}: the body keeps the skin its file names')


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
    if (game / 'Platform.json').is_file() and not a.character.replace('\\', '/').startswith('Assets/') and not a.full_body:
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
    if unknown:
        die(f'unknown slot(s) {", ".join(unknown)}: see `characters.py sets --genre {a.genre} --tier {a.tier}`')
    wanted = [(s, tier) for s, tier in slot_list(a.genre, a.tier) if s not in without]
    wired = [s for s, _ in wanted if SLOTS[s][0] != 'later']
    later = [s for s, _ in wanted if SLOTS[s][0] == 'later']
    optional = set(GENRES[a.genre].get('optional', []))
    names = [(src, clip_names(game / src)) for src in sources]
    combo = [x for x in ('attack', 'attack_2', 'attack_3') if x in wired and wiring(a.genre, a.tier, x)[0] == 'action']
    if len(combo) > 1:
        # a combo plays one weapon's hits: a pack's combo table wins over its single attack
        for key in [split_key(r)[0] for r in a.animations if r in PACKS or split_key(r)[0] in PACKS]:
            for slot, clip in PACKS[key].get('combo', {}).items():
                if slot in combo:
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
    restyle['materials'] = colours + restyle['materials']   # --color first: the first rule that matches a material applies
    spec = {
        'schema': 'forge-character/v1', 'name': a.name, 'genre': a.genre, 'tier': a.tier, 'class': a.cls, 'rig': rig, 'model': model,
        'scale': 1.0, 'height': a.height, 'clipSources': sources,
        'generic': {'root': a.root, 'hips': a.hips, 'feet': [f for f in a.feet.split(',') if f]},
        'profile': GENRES[a.genre]['profile'], 'slots': slots, 'restyle': restyle, 'layers': layers,
    }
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
    c.set_defaults(fn=cmd_add)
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
