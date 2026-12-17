"""Rig map: a rig's own bone names -> canonical names, so the character tools are not tied to one skeleton.

  import rigmap
  rig = rigmap.detect(bone_names, parents, rig='auto')    # parents: {bone: parent name or None}
  rig.name        'mixamo' | 'ual' | 'unity' | 'mpfb' | 'humanoid' (names matched across presets) | 'unknown'
  rig.bones       {canonical: the rig's own bone name}; rig.get('foot.L') -> name or None
  rig.missing     required canonical bones that were not found (the 15 a Unity Humanoid avatar needs)
  rig.broken      limb chains whose bones are not parent and child in the right order
  rig.humanoid    True when nothing is missing and no chain is broken
  rig.note        one line for a report

Canonical names: root, hips, spine, chest, upper_chest, neck, head, and per side (.L / .R) shoulder, upper_arm,
lower_arm, hand, upper_leg, lower_leg, foot, toes. Presets: Mixamo (`mixamorig:`), Quaternius Universal Animation
Library (`ual`, Unreal-style names), Unity Humanoid-style names (`unity`, HumanBodyBones with common spellings) and
MPFB `game_engine` (`mpfb`, the same Unreal-style names as UAL with `Root` and `head`).
Plain Python 3.9, standard library only: Blender's Python and tools/*.py can both import it.
"""
import re

SIDES = ('L', 'R')
CENTER = ('root', 'hips', 'spine', 'chest', 'upper_chest', 'neck', 'head')
LIMB = ('shoulder', 'upper_arm', 'lower_arm', 'hand', 'upper_leg', 'lower_leg', 'foot', 'toes')
CANON = CENTER + tuple(f'{b}.{s}' for s in SIDES for b in LIMB)
# What a Unity Humanoid avatar cannot do without (HumanTrait.RequiredBone): 15 bones.
REQUIRED = ('hips', 'spine', 'head') + tuple(
    f'{b}.{s}' for s in SIDES for b in ('upper_arm', 'lower_arm', 'hand', 'upper_leg', 'lower_leg', 'foot'))
CHAINS = {'spine': ('hips', 'spine', 'chest', 'upper_chest', 'neck', 'head')}
for _s in SIDES:
    CHAINS[f'arm.{_s}'] = ('spine', f'shoulder.{_s}', f'upper_arm.{_s}', f'lower_arm.{_s}', f'hand.{_s}')
    CHAINS[f'leg.{_s}'] = ('hips', f'upper_leg.{_s}', f'lower_leg.{_s}', f'foot.{_s}', f'toes.{_s}')

# {side} = left/right, {s} = l/r. Names are compared lower-case with the namespace and all separators removed, so
# `mixamorig:LeftUpLeg`, `Left_Up_Leg` and `left.up.leg` are one name.
_UNREAL = {'hips': ['pelvis'], 'spine': ['spine_01'], 'chest': ['spine_02'], 'upper_chest': ['spine_03'],
           'neck': ['neck_01'], 'shoulder': ['clavicle_{s}'], 'upper_arm': ['upperarm_{s}'],
           'lower_arm': ['lowerarm_{s}'], 'hand': ['hand_{s}'], 'upper_leg': ['thigh_{s}'], 'lower_leg': ['calf_{s}'],
           'foot': ['foot_{s}'], 'toes': ['ball_{s}']}
PRESETS = {
    'mixamo': {'hips': ['Hips'], 'spine': ['Spine'], 'chest': ['Spine1'], 'upper_chest': ['Spine2'], 'neck': ['Neck'],
               'head': ['Head'], 'shoulder': ['{side}Shoulder'], 'upper_arm': ['{side}Arm'],
               'lower_arm': ['{side}ForeArm'], 'hand': ['{side}Hand'], 'upper_leg': ['{side}UpLeg'],
               'lower_leg': ['{side}Leg'], 'foot': ['{side}Foot'], 'toes': ['{side}ToeBase']},
    'ual': dict(_UNREAL, root=['root'], head=['Head']),
    'mpfb': dict(_UNREAL, root=['Root'], head=['head']),
    'unity': {'root': ['Root'], 'hips': ['Hips'], 'spine': ['Spine'], 'chest': ['Chest'],
              'upper_chest': ['UpperChest'], 'neck': ['Neck'], 'head': ['Head'],
              **{canon: [p.replace('X', word) for p in ('{side}X', 'X{side}', 'X{s}', '{s}X')] for canon, word in (
                  ('shoulder', 'Shoulder'), ('upper_arm', 'UpperArm'), ('lower_arm', 'LowerArm'), ('hand', 'Hand'),
                  ('upper_leg', 'UpperLeg'), ('lower_leg', 'LowerLeg'), ('foot', 'Foot'), ('toes', 'Toes'))}},
}
# Exact names that tell apart two presets with the same spelling (UAL and MPFB differ only in case and leaf bones).
# A leading * means "part of any bone name".
SIGNATURE = {'mixamo': ('*mixamorig',), 'ual': ('root', 'Head', '*_leaf'), 'mpfb': ('Root', 'head'), 'unity': ()}
# More spellings, tried only when no preset fits ('humanoid'): the union of the presets plus these.
EXTRA = {'hips': ['hip', 'pelvis', 'hips'], 'spine': ['spine', 'spine1', 'torso', 'abdomen'],
         'chest': ['chest', 'spine2'], 'neck': ['neck'], 'head': ['head'],
         'shoulder': ['clavicle{s}', '{side}clavicle', '{side}collar', 'shoulder{s}', '{s}shoulder', 'clavicle{side}'],
         'upper_arm': ['{side}upperarm', 'upperarm{s}', '{s}upperarm', '{side}arm', 'arm{s}', '{s}arm', 'upperarm{side}',
                       'armupper{s}', 'arm{side}'],
         'lower_arm': ['{side}forearm', 'forearm{s}', '{s}forearm', '{side}elbow', 'lowerarm{side}', 'forearm{side}',
                       'armlower{s}'],
         'hand': ['{side}hand', 'hand{s}', '{s}hand', '{side}wrist', 'wrist{s}', 'hand{side}'],
         'upper_leg': ['{side}thigh', 'thigh{s}', '{s}thigh', '{side}upleg', 'upleg{s}', '{side}hip', 'upperleg{side}',
                       'thigh{side}', 'legupper{s}'],
         'lower_leg': ['{side}shin', 'shin{s}', '{s}shin', '{side}calf', 'calf{s}', '{s}calf', '{side}knee', '{side}leg',
                       'leg{s}', '{s}leg', 'lowerleg{side}', 'shin{side}', 'leglower{s}'],
         'foot': ['{side}foot', 'foot{s}', '{s}foot', '{side}ankle', 'ankle{s}', 'foot{side}'],
         'toes': ['{side}toe', 'toe{s}', '{s}toe', '{side}toes', 'toes{s}', '{side}toebase', '{side}ball', 'ball{s}',
                  'toe{side}', 'toes{side}']}


def normalize(name):
    """Lower case, without a namespace (`mixamorig:`, `Armature|`) and without separators."""
    return re.sub(r'[^a-z0-9]', '', re.split(r'[:|]', name)[-1].lower())


def _spellings(patterns, side):
    full, short = ('left', 'l') if side == 'L' else ('right', 'r')
    return [normalize(p.replace('{side}', full).replace('{s}', short)) for p in patterns]


def _table(preset):
    """{canonical: [normalised spellings]} for one preset dict."""
    out = {}
    for canon, patterns in preset.items():
        if canon in CENTER:
            out[canon] = [normalize(p) for p in patterns]
        else:
            for s in SIDES:
                out[f'{canon}.{s}'] = _spellings(patterns, s)
    return out


def match(bone_names, preset):
    """{canonical: bone name} for the names a preset finds. A bone is used once; the first spelling that exists wins."""
    by_norm = {}
    for b in bone_names:
        by_norm.setdefault(normalize(b), b)
    found, used = {}, set()
    for canon, spellings in _table(preset).items():
        for sp in spellings:
            b = by_norm.get(sp)
            if b is not None and b not in used:
                found[canon] = b
                used.add(b)
                break
    return found


def _ancestors(bone, parents):
    out = []
    while parents.get(bone):
        bone = parents[bone]
        out.append(bone)
    return out


def broken_chains(bones, parents):
    """Names of the chains (spine, arm.L, leg.R ...) where a mapped bone does not descend from the one before it."""
    bad = []
    for chain, canon in CHAINS.items():
        have = [bones[c] for c in canon if c in bones]
        if any(a not in _ancestors(b, parents) for a, b in zip(have, have[1:])):
            bad.append(chain)
    return bad


class RigMap:
    def __init__(self, name, bones, parents=None, forced=False):
        self.name, self.bones = name, dict(bones)
        self.missing = [c for c in REQUIRED if c not in self.bones]
        self.broken = broken_chains(self.bones, parents) if parents else []
        self.humanoid = not self.missing and not self.broken
        self.forced = forced

    def get(self, canon):
        return self.bones.get(canon)

    @property
    def note(self):
        if self.name == 'unknown':
            return 'unknown rig: no humanoid bone names found; only the generic measurements apply'
        bits = [f'{len(self.bones)} of {len(CANON)} canonical bones']
        if self.missing:
            bits.append('missing ' + ', '.join(self.missing))
        if self.broken:
            bits.append('broken chains ' + ', '.join(self.broken))
        return f'{self.name}: ' + '; '.join(bits)


def _signature(name, bone_names):
    exact = set(bone_names)
    return sum(any(sig[1:] in b for b in bone_names) if sig.startswith('*') else sig in exact for sig in SIGNATURE[name])


def detect(bone_names, parents=None, rig='auto'):
    """The rig map for a list of bone names. rig: 'auto' or a preset name (then only that preset is tried, and its
    missing bones are reported instead of falling back)."""
    bone_names = list(bone_names)
    if rig != 'auto':
        if rig not in PRESETS:
            raise ValueError(f'unknown rig {rig!r}: use auto, ' + ', '.join(PRESETS))
        return RigMap(rig, match(bone_names, PRESETS[rig]), parents, forced=True)

    def required(found):
        return sum(c in found for c in REQUIRED)

    best = None
    for name, preset in PRESETS.items():
        found = match(bone_names, preset)
        key = (required(found), _signature(name, bone_names), len(found))
        if best is None or key > best[0]:
            best = (key, name, found)
    _key, name, found = best
    if required(found) == len(REQUIRED):
        return RigMap(name, found, parents)
    # No preset has all 15: try every spelling at once. A humanoid with bones missing is still named, so that the
    # report can say which bones; under 8 of 15 it is not a humanoid.
    union = {canon: [p for preset in PRESETS.values() for p in preset.get(canon, [])] + EXTRA.get(canon, [])
             for canon in CENTER + LIMB}
    loose = match(bone_names, union)
    if required(loose) > required(found):
        name, found = 'humanoid', loose
    if required(found) >= 8:
        return RigMap(name, found, parents)
    return RigMap('unknown', {}, parents)
