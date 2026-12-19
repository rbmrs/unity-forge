"""Tests for tools/cine_beats.py: the BEATS.json checks, the normalised rows CineBuilder reads, STORYBOARD.md.

  python3 -m unittest discover -s tools/tests
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import cine_beats as cb  # noqa: E402

GOOD = {
    'name': 'intro',
    'fps': 30,
    'beats': [
        {'id': 'b01', 'frames': [0, 149], 'shot': 'establishing', 'camera': {'angle': [0, 90], 'dist': 8, 'lens': 24},
         'stills': [60]},
        {'id': 'b02', 'frames': [150, 299], 'shot': 'follow', 'action': {'do': 'run', 'heading': 30},
         'transition': {'blend': 15}},
        {'id': 'b03', 'frames': [300, 419], 'shot': 'action', 'action': {'do': 'attack', 'at': [310, 350]},
         'whip': True},
        {'id': 'b04', 'frames': [420, 599], 'shot': 'reveal', 'note': 'pull out | crane up'},
    ],
}


def errors_of(sheet, folder=None):
    return cb.check(sheet, folder)[0]


class CheckTests(unittest.TestCase):
    def test_good_sheet_passes(self):
        errors, warnings = cb.check(GOOD, 'intro')
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_first_beat_starts_at_zero(self):
        s = copy.deepcopy(GOOD)
        s['beats'][0]['frames'] = [5, 149]
        self.assertTrue(any('must start at 0' in e for e in errors_of(s)))

    def test_gap_and_overlap(self):
        s = copy.deepcopy(GOOD)
        s['beats'][1]['frames'] = [152, 299]
        self.assertTrue(any('a gap: frames 150-151' in e for e in errors_of(s)))
        s = copy.deepcopy(GOOD)
        s['beats'][1]['frames'] = [140, 299]
        self.assertTrue(any('overlap' in e for e in errors_of(s)))

    def test_frames_shape(self):
        for bad in ([10, 5], [0], [0.0, 10], 'all', [-1, 4]):
            s = copy.deepcopy(GOOD)
            s['beats'][0]['frames'] = bad
            self.assertTrue(any('frames' in e for e in errors_of(s)), bad)

    def test_unknown_keys_and_vague_timing_rejected(self):
        s = copy.deepcopy(GOOD)
        s['beats'][0]['duration'] = 'slowly'
        self.assertTrue(any('unknown key "duration"' in e and 'frames only' in e for e in errors_of(s)))
        s = copy.deepcopy(GOOD)
        s['beats'][0]['camera']['speed'] = 2
        self.assertTrue(any('camera: unknown key "speed"' in e for e in errors_of(s)))
        s = copy.deepcopy(GOOD)
        s['length_seconds'] = 20
        self.assertTrue(any('unknown top-level key' in e for e in errors_of(s)))

    def test_shot_and_action_names(self):
        s = copy.deepcopy(GOOD)
        s['beats'][0]['shot'] = 'dolly'
        self.assertTrue(any("shot 'dolly'" in e for e in errors_of(s)))
        s = copy.deepcopy(GOOD)
        s['beats'][1]['action'] = 'dance'
        self.assertTrue(any("action 'dance'" in e for e in errors_of(s)))

    def test_attack_frames_inside_the_beat(self):
        s = copy.deepcopy(GOOD)
        s['beats'][2]['action']['at'] = [290]
        self.assertTrue(any('attack frame 290 is outside' in e for e in errors_of(s)))
        s = copy.deepcopy(GOOD)
        s['beats'][1]['action']['at'] = [160]
        self.assertTrue(any('"at" belongs to an attack' in e for e in errors_of(s)))

    def test_ids_unique_and_named(self):
        s = copy.deepcopy(GOOD)
        s['beats'][1]['id'] = 'b01'
        self.assertTrue(any('used twice' in e for e in errors_of(s)))
        s = copy.deepcopy(GOOD)
        s['beats'][1]['id'] = 'shot two'
        self.assertTrue(any('letters, digits' in e for e in errors_of(s)))

    def test_camera_numbers(self):
        for key, bad in (('dist', 0), ('dist', [3, -1]), ('lens', 4), ('angle', 'left'), ('height', [1, 2, 3]),
                         ('dist', 'auto')):
            s = copy.deepcopy(GOOD)
            s['beats'][0]['camera'][key] = bad
            self.assertTrue(any(f'camera {key}' in e for e in errors_of(s)), (key, bad))
        s = copy.deepcopy(GOOD)
        s['beats'][1]['camera'] = {'dist': 'auto', 'height': 'auto'}   # a follow may
        self.assertEqual(errors_of(s), [])

    def test_transitions(self):
        s = copy.deepcopy(GOOD)
        s['beats'][0]['transition'] = {'blend': 10}
        self.assertTrue(any('nothing to blend from' in e for e in errors_of(s)))
        s = copy.deepcopy(GOOD)
        s['beats'][1]['transition'] = {'blend': 0}
        self.assertTrue(any('transition' in e for e in errors_of(s)))
        s = copy.deepcopy(GOOD)
        s['beats'][1]['transition'] = 'dissolve'
        self.assertTrue(any('transition' in e for e in errors_of(s)))
        s = copy.deepcopy(GOOD)
        s['beats'][1]['transition'] = {'blend': 200}
        self.assertTrue(any('longer than the beat' in e for e in errors_of(s)))

    def test_stills_inside_the_beat(self):
        s = copy.deepcopy(GOOD)
        s['beats'][0]['stills'] = [150]
        self.assertTrue(any('still frame 150 is outside' in e for e in errors_of(s)))

    def test_name_matches_folder(self):
        self.assertTrue(any('differs from its folder' in e for e in errors_of(GOOD, 'outro')))

    def test_fps(self):
        s = copy.deepcopy(GOOD)
        s['fps'] = 29.97
        self.assertTrue(any('fps' in e for e in errors_of(s)))

    def test_short_beat_and_follow_whip_warn(self):
        s = copy.deepcopy(GOOD)
        s['beats'][0]['frames'] = [0, 5]
        s['beats'][0]['stills'] = [3]
        s['beats'][1]['frames'] = [6, 299]
        s['beats'][1]['transition'] = {'blend': 4}
        s['beats'][1]['whip'] = True
        errors, warnings = cb.check(s)
        self.assertEqual(errors, [])
        self.assertTrue(any('short for a shot' in w for w in warnings))
        self.assertTrue(any('a whip in a follow shot' in w for w in warnings))


class GateMarksTests(unittest.TestCase):
    """feet_visible and occluded (issue #15 gaps 4 and 6): booleans, passed through to CineBuilder."""

    def test_feet_visible_and_occluded(self):
        s = copy.deepcopy(GOOD)
        s['beats'][0]['feet_visible'] = False
        s['beats'][1]['occluded'] = True
        self.assertEqual(errors_of(s), [])
        n = cb.normalise(s)
        self.assertEqual([b['feetVisible'] for b in n['beats']], [False, True, True, True])
        self.assertEqual([b['occluded'] for b in n['beats']], [False, True, False, False])
        s['beats'][0]['feet_visible'] = 'no'
        self.assertIn('feet_visible', ' '.join(errors_of(s)))


class NormaliseTests(unittest.TestCase):
    def test_rows(self):
        n = cb.normalise(GOOD)
        self.assertEqual(n['frames'], 600)
        self.assertEqual(n['fps'], 30)
        b1, b2, b3, b4 = n['beats']
        # given numbers, a held number, a preset default
        self.assertEqual((b1['angle0'], b1['angle1']), (0.0, 90.0))
        self.assertEqual((b1['dist0'], b1['dist1']), (8.0, 8.0))
        self.assertEqual((b1['height0'], b1['height1']), (3.5, 3.5))
        self.assertTrue(b1['worldBinding'])
        self.assertEqual(b1['blendIn'], 0)
        self.assertEqual(b1['stills'], [60])
        # follow: auto distance and height are -1; blend in frames; run heading
        self.assertEqual((b2['dist0'], b2['height0']), (-1.0, -1.0))
        self.assertEqual(b2['blendIn'], 15)
        self.assertEqual((b2['action'], b2['heading']), ('run', 30.0))
        self.assertFalse(b2['worldBinding'])
        # attack frames; an attack with no "at" attacks on its first frame
        self.assertEqual(b3['attackFrames'], [310, 350])
        self.assertTrue(b3['whip'])
        s = copy.deepcopy(GOOD)
        s['beats'][2]['action'] = 'attack'
        self.assertEqual(cb.normalise(s)['beats'][2]['attackFrames'], [300])
        # reveal: the preset pulls out and cranes up
        self.assertLess(b4['dist0'], b4['dist1'])
        self.assertLess(b4['height0'], b4['height1'])
        self.assertEqual((b4['heightLo'], b4['heightHi']), (0.0, 0.0))

    def test_every_preset_complete(self):
        for shot, p in cb.PRESETS.items():
            for k in ('angle', 'dist', 'height', 'lens', 'binding', 'damping', 'aim', 'screen'):
                self.assertIn(k, p, (shot, k))
        self.assertEqual(set(cb.PRESETS), set(cb.SHOTS))

    def test_lens_fov(self):
        self.assertAlmostEqual(cb.fov_of(50), 26.99, places=1)
        self.assertAlmostEqual(cb.fov_of(24), 53.13, places=1)


class StoryboardTests(unittest.TestCase):
    def test_one_row_per_beat(self):
        md = cb.storyboard(GOOD)
        rows = [x for x in md.splitlines() if x.startswith('| ') and x[2].isdigit()]
        self.assertEqual(len(rows), 4)
        self.assertIn('0-149', rows[0])
        self.assertIn('0° → 90°', rows[0])
        s = copy.deepcopy(GOOD)
        s['beats'][0]['camera']['angle'] = [-40, 50]
        self.assertIn('-40° → 50°', cb.storyboard(s))   # a negative angle is a number, not "auto"
        self.assertIn('| auto | auto |', rows[1])
        self.assertIn('blend 15', rows[1])
        self.assertIn('run heading 30°', rows[1])
        self.assertIn('attack at 310, 350', rows[2])
        self.assertIn('pull out / crane up', rows[3])   # a | in a note would break the table
        self.assertIn('600 frames at 30 fps = 20.00 s', md)


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, os.path.join(HERE, '..', 'cine_beats.py'), *args],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def test_check_storyboard_normalise(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / 'Cinematics' / 'intro'
            folder.mkdir(parents=True)
            sheet = folder / 'BEATS.json'
            sheet.write_text(json.dumps(GOOD), encoding='utf-8')
            r = self.run_cli('check', str(sheet))
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn('ok, 4 beats, 600 frames', r.stdout)
            r = self.run_cli('storyboard', str(sheet))
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertTrue((folder / 'STORYBOARD.md').is_file())
            out = Path(d) / 'rows.json'
            r = self.run_cli('normalise', str(sheet), str(out))
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertEqual(json.loads(out.read_text())['name'], 'intro')
            bad = copy.deepcopy(GOOD)
            bad['beats'][1]['frames'] = [151, 299]
            sheet.write_text(json.dumps(bad), encoding='utf-8')
            r = self.run_cli('check', str(sheet))
            self.assertEqual(r.returncode, 1)
            self.assertIn('ERROR', r.stdout)
            # the folder names it: a different name is an error
            other = Path(d) / 'Cinematics' / 'outro'
            other.mkdir()
            (other / 'BEATS.json').write_text(json.dumps(GOOD), encoding='utf-8')
            self.assertEqual(self.run_cli('check', str(other / 'BEATS.json')).returncode, 1)


if __name__ == '__main__':
    unittest.main()
