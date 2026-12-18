"""Tests for tools/cine_gates.py on synthetic frame logs.

  python3 -m unittest discover -s tools/tests
"""
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import cine_gates as cg  # noqa: E402

N = 90
FPS = 30


def yaw_q(deg):
    h = math.radians(deg) / 2
    return [0.0, math.sin(h), 0.0, math.cos(h)]


def make_log(yaw=None, shots=None):
    """A smooth dolly: camera slides along x at 2 m/s and pans at a steady 0.2 deg/frame.
    Subject at 60% of frame height, centred. Feet alternate 15-frame planted contacts."""
    yaw = yaw or (lambda i: 0.2 * i)
    frames = []
    for i in range(N):
        feet = {}
        for name, phase in (('LeftFoot', 0), ('RightFoot', 1)):
            step = i // 15
            contact = step % 2 == phase
            # planted foot stays where the step started; swinging foot lifts 10 cm and moves
            x = (step - phase) * 0.5 if contact else i * 0.033
            feet[name] = {'position': [x, 0.0 if contact else 0.1, 0.1 * phase], 'contact': contact}
        frames.append({
            'index': i, 'time': i / FPS,
            'camera': {'position': [i * 2.0 / FPS, 1.6, -4.0], 'rotation': yaw_q(yaw(i)), 'fov': 40.0},
            'subject_bounds': [0.4, 0.2, 0.6, 0.8],
            'feet': feet,
            'near_clip': False,
        })
    return {'fps': FPS, 'resolution': [320, 180], 'codec': 'h264',
            'shots': shots or [{'name': 's01', 'frames': [0, N - 1], 'type': 'follow'}],
            'frames': frames}


def gates(log, video=None):
    r = cg.run(log, video)
    return r, {g['id']: g for g in r['gates']}


class CineGates(unittest.TestCase):
    def test_smooth_dolly_passes(self):
        r, g = gates(make_log())
        self.assertTrue(r['pass'], json.dumps(r, indent=1))
        self.assertLess(g['jitter']['value'], 1e-6)

    def test_added_jitter_fails(self):
        rnd = random.Random(7)
        noise = [rnd.gauss(0, 0.2) for _ in range(N)]
        r, g = gates(make_log(yaw=lambda i: 0.2 * i + noise[i]))
        self.assertFalse(g['jitter']['pass'])
        self.assertGreater(g['jitter']['value'], cg.JITTER_DEG)
        self.assertFalse(r['pass'])

    def test_cut_is_excluded(self):
        # 35 deg jump at frame 45 = a cut between two shots.
        yaw = lambda i: 0.2 * i + (35 if i >= 45 else 0)  # noqa: E731
        cut = [{'name': 's01', 'frames': [0, 44], 'type': 'follow'},
               {'name': 's02', 'frames': [45, N - 1], 'type': 'follow'}]
        _, g = gates(make_log(yaw=yaw, shots=cut))
        self.assertTrue(g['jitter']['pass'], g['jitter'])
        self.assertEqual(g['jitter']['excluded_samples'], 2)
        # Same motion without the cut in the shot list fails.
        _, g = gates(make_log(yaw=yaw))
        self.assertFalse(g['jitter']['pass'])

    def test_whip_is_excluded(self):
        # 90 deg whip with ease in/out over frames 40-48.
        def yaw(i):
            t = min(1.0, max(0.0, (i - 40) / 8))
            return 0.2 * i + 90 * (3 * t * t - 2 * t * t * t)
        shots = [{'name': 's01', 'frames': [0, N - 1], 'type': 'action', 'whips': [[39, 49]]}]
        _, g = gates(make_log(yaw=yaw, shots=shots))
        self.assertTrue(g['jitter']['pass'], g['jitter'])
        shots[0]['whips'] = []
        _, g = gates(make_log(yaw=yaw, shots=shots))
        self.assertFalse(g['jitter']['pass'])

    def test_foot_slide_fails(self):
        log = make_log()
        # LeftFoot contact frames 0-14: slide 3 cm over the contact.
        for i in range(15):
            log['frames'][i]['feet']['LeftFoot']['position'][2] += 0.002 * i
        r, g = gates(log)
        self.assertFalse(g['feet']['pass'])
        self.assertAlmostEqual(g['feet']['value'], 2.8, places=2)
        self.assertEqual(g['feet']['worst'][0]['frames'], [0, 14])
        self.assertFalse(r['pass'])

    def test_foot_pop_after_contact_fails(self):
        log = make_log()
        # LeftFoot contact frames 0-14 holds still; then it slides 45 cm at ground height in 2 frames, no lift
        for i, x in ((15, 0.2), (16, 0.45), (17, 0.45)):
            log['frames'][i]['feet']['LeftFoot']['position'] = [x, 0.0, 0.0]
        r, g = gates(log)
        self.assertFalse(g['feet']['pass'])
        self.assertAlmostEqual(g['feet']['value'], 45.0, places=2)
        w = g['feet']['worst'][0]
        self.assertEqual(w['frames'], [0, 14])
        self.assertEqual(w['inside_cm'], 0.0)
        self.assertFalse(r['pass'])

    def test_foot_lifted_after_contact_passes(self):
        log = make_log()
        # the same 45 cm after the contact, lifted 4 cm (a step): not a slide
        for i, x in ((15, 0.2), (16, 0.45), (17, 0.45)):
            log['frames'][i]['feet']['LeftFoot']['position'] = [x, 0.04, 0.0]
        _, g = gates(log)
        self.assertTrue(g['feet']['pass'], g['feet'])

    def test_foot_pop_uses_logged_height(self):
        log = make_log()
        # positions at y 0 but FrameLog's height says the foot is 8 cm up: a step, not a slide
        for i, x in ((15, 0.2), (16, 0.45)):
            log['frames'][i]['feet']['LeftFoot'].update(position=[x, 0.0, 0.0], height=0.08)
        _, g = gates(log)
        self.assertTrue(g['feet']['pass'], g['feet'])

    def test_subject_out_of_frame_fails(self):
        log = make_log()
        log['frames'][30]['subject_bounds'] = [0.85, 0.2, 0.99, 0.8]   # past the right safe edge
        log['frames'][31]['subject_bounds'] = None                     # not visible
        _, g = gates(log)
        self.assertFalse(g['framing']['pass'])
        self.assertEqual(g['framing']['outside_safe'], [30, 31])

    def test_follow_height_band(self):
        log = make_log()
        log['frames'][10]['subject_bounds'] = [0.4, 0.2, 0.6, 0.6]    # 40% < 55%
        _, g = gates(log)
        self.assertFalse(g['framing']['pass'])
        self.assertEqual(g['framing']['height_out_of_band'][0]['frame'], 10)

    def test_clipping_fails(self):
        log = make_log()
        log['frames'][5]['near_clip'] = True
        _, g = gates(log)
        self.assertFalse(g['clipping']['pass'])
        self.assertEqual(g['clipping']['value'], 1)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'needs ffmpeg')
    def test_spec_with_video(self):
        with tempfile.TemporaryDirectory() as d:
            mp4 = os.path.join(d, 'out.mp4')
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'color=c=gray:s=320x180:r={FPS}',
                            '-frames:v', str(N), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', mp4], check=True)
            log = make_log()
            _, g = gates(log, mp4)
            self.assertTrue(g['spec']['pass'], g['spec'])
            log['resolution'] = [1920, 1080]
            _, g = gates(log, mp4)
            self.assertFalse(g['spec']['pass'])

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            good, bad, rep = (os.path.join(d, n) for n in ('good.json', 'bad.json', 'rep.json'))
            log = make_log()
            for path in (good, bad):
                with open(path, 'w') as f:
                    json.dump(log, f)
                log['frames'][5]['near_clip'] = True
            script = os.path.join(os.path.dirname(cg.__file__), 'cine_gates.py')
            run = lambda *a: subprocess.run([sys.executable, script, *a], capture_output=True, text=True)  # noqa: E731
            self.assertEqual(run(good, '--json', rep).returncode, 0)
            with open(rep) as f:
                self.assertTrue(json.load(f)['pass'])
            self.assertEqual(run(bad).returncode, 1)
            self.assertEqual(run(os.path.join(d, 'missing.json')).returncode, 2)


if __name__ == '__main__':
    unittest.main()
