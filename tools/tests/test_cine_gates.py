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
            'near_clip': False, 'limb_clip': False, 'limb_clearance_cm': 6.0, 'subject_visible': 1.0,
        })
    return {'fps': FPS, 'resolution': [320, 180], 'codec': 'h264', 'limb_source': 'humanoid',
            'occlusion_source': 'colliders',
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

    def test_blend_in_frames_skip_the_band_not_the_safe_area(self):
        log = make_log()
        s = log['shots'][0]
        s['blend_in'] = 12
        log['frames'][s['frames'][0] + 3]['subject_bounds'] = [0.4, 0.2, 0.6, 0.45]   # 25%: still blending
        _, g = gates(log)
        self.assertTrue(g['framing']['pass'], g['framing'])
        self.assertEqual(g['framing']['band_skipped_blend_frames'], 12)
        log['frames'][s['frames'][0] + 12]['subject_bounds'] = [0.4, 0.2, 0.6, 0.45]  # the blend is over
        log['frames'][s['frames'][0] + 4]['subject_bounds'] = [0.4, 0.01, 0.6, 0.45]  # out of the safe area
        _, g = gates(log)
        self.assertFalse(g['framing']['pass'])
        self.assertEqual(g['framing']['outside_safe'], [s['frames'][0] + 4])
        self.assertEqual([h['frame'] for h in g['framing']['height_out_of_band']], [s['frames'][0] + 12])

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


def write_png(path, w, h):
    """A minimal valid grey PNG (stdlib zlib)."""
    import struct
    import zlib

    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    raw = b''.join(b'\x00' + b'\x80' * (w * 3) for _ in range(h))
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
                + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


HAS_FFMPEG = bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))


def make_mp4(path, w, h, frames):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c=gray:s={w}x{h}:r={FPS}',
                    '-frames:v', str(frames), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', path], check=True)


class Formats(unittest.TestCase):
    """forge.py cine --format: the helpers and the per-format spec gates."""

    def test_still_frames_middle_plus_named(self):
        log = make_log(shots=[{'name': 'a', 'frames': [0, 44], 'type': 'follow', 'stills': [10, 22, 80]},
                              {'name': 'b', 'frames': [45, N - 1], 'type': 'establishing'}])
        # a: middle 22 (also named: once), named 10; 80 is outside a: ignored. b: middle 67.
        self.assertEqual(cg.still_frames(log), [(10, 'a'), (22, 'a'), (67, 'b')])
        self.assertEqual(cg.still_name(7, 'a'), '00007_a.png')

    def test_gif_window_and_size(self):
        log = make_log()                                   # 3 s
        self.assertEqual(cg.gif_window(log), (0.0, 3.0))
        self.assertEqual(cg.gif_window(log, 1.0), (1.0, 2.0))
        log['frames'] = log['frames'] * 5                  # 15 s
        self.assertEqual(cg.gif_window(log), (0.0, cg.GIF_MAX_S))
        self.assertEqual(cg.gif_size(1920, 1080), (1280, 720))
        self.assertEqual(cg.gif_size(3840, 2160), (1280, 720))
        self.assertEqual(cg.gif_size(1000, 333)[1] % 2, 0)

    def test_png_size(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'a.png')
            write_png(p, 7, 5)
            self.assertEqual(cg.png_size(p), (7, 5))
            with open(p, 'wb') as f:
                f.write(b'not a png at all, no header here')
            self.assertIsNone(cg.png_size(p))

    def test_stills_gate(self):
        log = make_log(shots=[{'name': 's01', 'frames': [0, N - 1], 'type': 'follow', 'stills': [5]}])
        with tempfile.TemporaryDirectory() as d:
            names = [cg.still_name(i, s) for i, s in cg.still_frames(log)]
            for n in names:
                write_png(os.path.join(d, n), 320, 180)
            g = cg.gate_output(log, 'stills', d)
            self.assertTrue(g['pass_'], g)
            self.assertEqual(g['id'], 'spec_stills')
            write_png(os.path.join(d, names[0]), 160, 90)  # wrong size
            os.remove(os.path.join(d, names[1]))            # missing
            g = cg.gate_output(log, 'stills', d)
            self.assertFalse(g['pass_'])
            self.assertEqual(len(g['problems']), 2)

    def test_missing_output_fails(self):
        g = cg.gate_output(make_log(), 'steam', '/nonexistent/x.mp4')
        self.assertFalse(g['pass_'])
        with self.assertRaises(ValueError):
            cg.gate_output(make_log(), 'tiktok', '/x')

    @unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg')
    def test_store_and_steam_length(self):
        with tempfile.TemporaryDirectory() as d:
            mp4 = os.path.join(d, 'out.mp4')
            make_mp4(mp4, 320, 180, N)                      # 3 s
            log = make_log()
            store = cg.gate_output(log, 'store', mp4)
            self.assertEqual(store['id'], 'spec')
            self.assertTrue(store['pass_'], store)
            self.assertGreater(store['size_bytes'], 0)
            steam = cg.gate_output(log, 'steam', mp4)
            self.assertFalse(steam['pass_'])
            self.assertIn('30-60 s', steam['problems'][0])
            long_n = 31 * FPS                               # 31 s: inside the range
            make_mp4(mp4, 320, 180, long_n)
            log['frames'] = [dict(log['frames'][i % N], index=i) for i in range(long_n)]
            log['shots'] = [{'name': 's01', 'frames': [0, long_n - 1], 'type': 'follow'}]
            self.assertTrue(cg.gate_output(log, 'steam', mp4)['pass_'])

    @unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg')
    def test_vertical_needs_portrait_pass(self):
        with tempfile.TemporaryDirectory() as d:
            mp4 = os.path.join(d, 'v.mp4')
            make_mp4(mp4, 1080, 1920, 6)
            log = make_log()
            log['frames'] = log['frames'][:6]
            log['shots'] = [{'name': 's01', 'frames': [0, 5], 'type': 'follow'}]
            log['resolution'] = [1080, 1920]
            g = cg.gate_output(log, 'vertical', mp4)
            self.assertFalse(g['pass_'])                    # no "portrait": true: a crop would look like this
            log['portrait'] = True
            g = cg.gate_output(log, 'vertical', mp4)
            self.assertFalse(g['pass_'])                    # portrait, but the landscape rigs: not reframed
            self.assertIn('portrait_reframed', ' '.join(g['problems']))
            log['portrait_reframed'] = True
            g = cg.gate_output(log, 'vertical', mp4)
            self.assertTrue(g['pass_'], g)
            self.assertEqual(g['id'], 'spec_vertical')

    @unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg')
    def test_gif_gate(self):
        with tempfile.TemporaryDirectory() as d:
            gif = os.path.join(d, 'a.gif')
            log = make_log()                                # 3 s at 320x180 -> 1280x720
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                            f'color=c=gray:s=1280x720:r={cg.GIF_FPS}', '-t', '3', gif], check=True)
            g = cg.gate_output(log, 'gif', gif)
            self.assertTrue(g['pass_'], g)
            self.assertGreater(g['size_bytes'], 0)
            g = cg.gate_output(log, 'gif', gif, gif_start=2.0)   # wants 1 s
            self.assertFalse(g['pass_'])
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                            f'color=c=gray:s=640x360:r={cg.GIF_FPS}', '-t', '3', gif], check=True)
            self.assertFalse(cg.gate_output(log, 'gif', gif)['pass_'])

    def test_cli_output_flag(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'log.json')
            with open(path, 'w') as f:
                json.dump(make_log(), f)
            script = os.path.join(os.path.dirname(cg.__file__), 'cine_gates.py')
            r = subprocess.run([sys.executable, script, path, '--output', 'nope=x'], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2)
            r = subprocess.run([sys.executable, script, path, '--output', f'stills={d}'], capture_output=True,
                               text=True)
            self.assertEqual(r.returncode, 1)               # no stills written
            self.assertIn('missing', r.stdout)

    def test_forge_format_list(self):
        import forge
        self.assertEqual(forge.cine_formats(None), ['store'])
        self.assertEqual(forge.cine_formats([['gif', 'store'], ['stills,gif'], ['vertical']]),
                         ['gif', 'store', 'stills', 'vertical'])
        cmd = forge.gif_command('/f', 30, 1.0, 8.0, (1280, 720), 15, '/o.gif')
        vf = cmd[cmd.index('-filter_complex') + 1]
        self.assertIn('palettegen', vf)
        self.assertIn('paletteuse', vf)
        self.assertIn('scale=1280:720', vf)
        self.assertEqual(cmd[cmd.index('-t') + 1], '8.000')


if __name__ == '__main__':
    unittest.main()


class NothingMeasuredFails(unittest.TestCase):
    """A gate with nothing to measure must not pass (issue #15 gaps 2, 4, 6)."""

    def test_feet_logged_but_never_planted_fails(self):
        log = make_log()
        for fr in log['frames']:
            for f in fr['feet'].values():
                f['contact'] = False
        _, g = gates(log)
        self.assertFalse(g['feet']['pass'])
        self.assertIn('no contact frames', ' '.join(g['feet']['problems']))

    def test_no_feet_in_log_fails_unless_feet_out_of_frame(self):
        log = make_log()
        for fr in log['frames']:
            del fr['feet']
        r, g = gates(log)
        self.assertFalse(g['feet']['pass'])
        self.assertFalse(r['pass'])
        log['shots'][0]['feet_visible'] = False      # a waist-up shot: no feet to judge
        r, g = gates(log)
        self.assertNotIn('feet', g)
        self.assertIn('feet', [s['id'] for s in r['skipped']])
        self.assertTrue(r['pass'], r)

    def test_feet_out_of_frame_on_some_shots_still_needs_contacts_on_the_rest(self):
        log = make_log(shots=[{'name': 's01', 'frames': [0, 44], 'type': 'follow', 'feet_visible': False},
                              {'name': 's02', 'frames': [45, N - 1], 'type': 'follow', 'continuous': True}])
        for fr in log['frames']:
            for f in fr['feet'].values():
                f['contact'] = False
        _, g = gates(log)
        self.assertFalse(g['feet']['pass'])
        self.assertEqual(g['feet']['frames_feet_shown'], N - 45)

    def test_limb_test_missing_fails(self):
        log = make_log()
        for fr in log['frames']:
            del fr['limb_clip']
        _, g = gates(log)
        self.assertFalse(g['clipping']['pass'])
        self.assertEqual(g['clipping']['limb_untested_frames'], N)

    def test_limb_clip_fails_and_names_the_limb(self):
        log = make_log()
        log['frames'][40].update(limb_clip=True, limb_clearance_cm=-2.5, limb_hit='LeftHand in torso')
        _, g = gates(log)
        self.assertFalse(g['clipping']['pass'])
        self.assertEqual(g['clipping']['limb_clip_frames'], [40])
        self.assertEqual(g['clipping']['limb_min_clearance_cm'], -2.5)
        self.assertIn('LeftHand in torso', g['clipping']['problems'][0])

    def test_occlusion(self):
        log = make_log()
        _, g = gates(log)
        self.assertTrue(g['occlusion']['pass'], g['occlusion'])
        for fr in log['frames'][30:40]:
            fr['subject_visible'] = 0.55                  # the follow ran behind a landmark's base
        r, g = gates(log)
        self.assertFalse(g['occlusion']['pass'])
        self.assertEqual(g['occlusion']['low_count'], 10)
        self.assertEqual(g['occlusion']['min_visible'], 0.55)
        log['shots'][0]['occluded'] = True                 # marked: the shot means to hide the subject
        r, g = gates(log)
        self.assertNotIn('occlusion', g)
        log['shots'][0]['occluded'] = False
        log['shots'][0]['type'] = 'reveal'                 # a reveal starts hidden
        r, g = gates(log)
        self.assertNotIn('occlusion', g)

    def test_occlusion_untested_fails(self):
        log = make_log()
        for fr in log['frames']:
            del fr['subject_visible']
        _, g = gates(log)
        self.assertFalse(g['occlusion']['pass'])
        self.assertEqual(g['occlusion']['untested_frames'], N)


class Takes(unittest.TestCase):
    def test_continuous_beats_are_one_take_for_jitter(self):
        # a camera jump inside one take is jitter, even at a beat boundary; a real cut is excluded
        yaw = lambda i: 0.2 * i + (5 if i >= 45 else 0)  # noqa: E731
        beats = [{'name': 'b01', 'frames': [0, 44], 'type': 'follow'},
                 {'name': 'b02', 'frames': [45, N - 1], 'type': 'follow', 'continuous': True}]
        _, g = gates(make_log(yaw=yaw, shots=beats))
        self.assertFalse(g['jitter']['pass'])
        self.assertEqual(g['jitter']['excluded_samples'], 0)
        beats[1]['continuous'] = False
        _, g = gates(make_log(yaw=yaw, shots=beats))
        self.assertTrue(g['jitter']['pass'])
        self.assertEqual(g['jitter']['excluded_samples'], 2)


def make_trailer(path, seconds, black=None, freeze=None, audio_gain=None, size='1920x1080'):
    """An H.264 test clip: a moving pattern, optionally a black span (s, e) and a frozen span (s, e) in it, and a
    440 Hz tone at audio_gain (0..1)."""
    vf = f'testsrc2=s={size}:r=30:d={seconds},format=yuv420p'
    if black:
        vf += f",drawbox=enable='between(t,{black[0]},{black[1]})':c=black:t=fill"
    if freeze:
        vf += f',split[x][y];[x][y]freezeframes=first={int(freeze[0] * 30)}:last={int(freeze[1] * 30)}:replace={int(freeze[0] * 30)}'
    cmd = ['ffmpeg', '-y', '-loglevel', 'error', '-filter_complex', vf + '[v]']
    maps = ['-map', '[v]']
    if audio_gain is not None:
        cmd += ['-f', 'lavfi', '-i', f'sine=f=440:d={seconds}:sample_rate=48000']
        maps += ['-map', '0:a', '-af', f'volume={audio_gain}', '-c:a', 'aac']
    cmd += maps + ['-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '30', '-pix_fmt', 'yuv420p', path]
    subprocess.run(cmd, check=True)


@unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg')
class Trailer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.bad = os.path.join(cls.d, 'bad.mp4')
        make_trailer(cls.bad, 32, black=(10, 12), freeze=(20, 22))
        cls.short = os.path.join(cls.d, 'short.mp4')
        make_trailer(cls.short, 6, size='1280x720')
        cls.loud = os.path.join(cls.d, 'loud.mp4')
        make_trailer(cls.loud, 31, audio_gain=1.0)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_black_and_frozen_fail_unless_declared(self):
        g = cg.gate_trailer(self.bad)
        self.assertFalse(g['pass_'], g)
        text = ' '.join(g['problems'])
        self.assertIn('black 10.', text)
        self.assertIn('frozen 20.', text)
        self.assertEqual(g['loudness'], 'no audio stream: not measured')
        g = cg.gate_trailer(self.bad, holds=cg.parse_holds(['9.9-12.1', '19.9-22.1']))
        self.assertTrue(g['pass_'], g['problems'])      # a black title card and a held logo, declared

    def test_short_and_small_fail(self):
        g = cg.gate_trailer(self.short)
        self.assertFalse(g['pass_'])
        text = ' '.join(g['problems'])
        self.assertIn('length 6.00 s', text)
        self.assertIn('resolution 1280x720', text)

    def test_audio_is_measured_when_present(self):
        g = cg.gate_trailer(self.loud)
        self.assertTrue(g['audio'])
        self.assertIsNotNone(g['loudness_lufs'])
        self.assertLess(g['loudness_lufs'], -18)          # lavfi's sine is 1/8 full scale: about -22 LUFS
        self.assertFalse(g['pass_'])
        self.assertIn('loudness', ' '.join(g['problems']))

    def test_cli(self):
        script = os.path.join(os.path.dirname(cg.__file__), 'cine_gates.py')
        r = subprocess.run([sys.executable, script, '--trailer', self.bad, '--hold', '9.9-12.1', '--hold', '19.9-22.1'],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = subprocess.run([sys.executable, script, '--trailer', self.bad], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        r = subprocess.run([sys.executable, script, '--trailer', self.bad, '--hold', '5'], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)

    def test_parsers(self):
        err = ('[blackdetect @ 0x1] black_start:10 black_end:12 black_duration:2\n'
               'lavfi.freezedetect.freeze_start: 20.0\nlavfi.freezedetect.freeze_duration: 2\n'
               'lavfi.freezedetect.freeze_end: 22.0\nlavfi.freezedetect.freeze_start: 30.5\n')
        self.assertEqual(cg.parse_detect(err, 'black'), [(10.0, 12.0)])
        self.assertEqual(cg.parse_detect(err, 'freeze'), [(20.0, 22.0), (30.5, None)])
        self.assertEqual(cg._outside((0.0, 0.8), [], 32.0, 1.0), 0.0)     # a fade in
        self.assertAlmostEqual(cg._outside((10, 12), [(10.5, 11.0)], 32.0), 1.0)
        summary = 'Summary:\n  Integrated loudness:\n    I:         -14.2 LUFS\n  True peak:\n    Peak:       -1.6 dBFS'
        self.assertEqual(cg.parse_loudness(summary), (-14.2, -1.6))


class ReviewFixes(unittest.TestCase):
    """Review of the #15 gap fixes: bad measures fail, holds are capped, a mixed concat fails, no traceback on 0/0."""

    def test_bad_visibility_values_fail(self):
        for bad in (float('nan'), 'high', 1.5, -0.1, None, True):
            log = make_log()
            log['frames'][10]['subject_visible'] = bad
            _, g = gates(log)
            self.assertFalse(g['occlusion']['pass'], bad)
            self.assertEqual(g['occlusion']['untested_frames'], 1, bad)

    def test_limb_clip_null_is_untested(self):
        for bad in (None, 'no', 0):
            log = make_log()
            log['frames'][10]['limb_clip'] = bad
            _, g = gates(log)
            self.assertFalse(g['clipping']['pass'], bad)
            self.assertEqual(g['clipping']['limb_untested_frames'], 1, bad)

    def test_feet_missing_on_some_shown_frames_fails(self):
        log = make_log()
        del log['frames'][20]['feet']
        _, g = gates(log)
        self.assertFalse(g['feet']['pass'])
        self.assertEqual(g['feet']['frames_without_feet'], 1)

    def test_holds_are_capped(self):
        self.assertEqual(cg.hold_problems([(0, 5), (20, 23)], 40.0), [])
        self.assertIn('at most 5 s', ' '.join(cg.hold_problems([(0, 60)], 40.0)))
        self.assertIn('25%', ' '.join(cg.hold_problems([(0, 5), (10, 15), (20, 25)], 40.0)))
        self.assertAlmostEqual(cg.held_seconds([(0, 5), (3, 6), (39, 45)], 40.0), 7.0)

    def test_rate_and_pts(self):
        self.assertIsNone(cg.parse_rate('0/0'))
        self.assertIsNone(cg.parse_rate(None))
        self.assertEqual(cg.parse_rate('30/1'), 30.0)
        self.assertEqual(cg.pts_problems([i / 30 for i in range(90)], 30), [])
        mixed = [i / 30 for i in range(60)] + [2.0 + i / 25 for i in range(50)]
        self.assertTrue(cg.pts_problems(mixed, 30))

    def test_zero_rate_is_a_failure_not_a_traceback(self):
        from unittest import mock

        class R:
            def __init__(self, out='', err=''):
                self.stdout, self.stderr, self.returncode = out, err, 0

        def fake(cmd, **kw):
            if cmd[0] == 'ffprobe' and 'stream=codec_type,codec_name,width,height,r_frame_rate,pix_fmt:format=duration' in cmd:
                return R(json.dumps({'streams': [{'codec_type': 'video', 'codec_name': 'h264', 'width': 1920,
                                                  'height': 1080, 'r_frame_rate': '0/0', 'pix_fmt': 'yuv420p'}],
                                     'format': {'duration': '32.0'}}))
            if cmd[0] == 'ffprobe' and 'packet=pts_time' in cmd:
                return R('\n'.join(f'{i / 30:.6f}' for i in range(960)))
            if cmd[0] == 'ffprobe':
                return R(json.dumps({'frames': [{'pix_fmt': 'yuv420p', 'width': 1920, 'height': 1080,
                                                 'pts_time': '0.0'}]}))
            return R()
        with tempfile.NamedTemporaryFile(suffix='.mp4') as f, mock.patch.object(cg.subprocess, 'run', fake):
            g = cg.gate_trailer(f.name)
        self.assertFalse(g['pass_'])
        self.assertIn('frame rate', ' '.join(g['problems']))


def make_piece(path, seconds, pix='yuv420p', fps=30):
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'lavfi', '-i',
                    f'testsrc2=s=1920x1080:r={fps}:d={seconds}', '-c:v', 'libx264', '-preset', 'ultrafast',
                    '-crf', '30', '-pix_fmt', pix, '-r', str(fps), path], check=True)


@unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg')
class MixedConcat(unittest.TestCase):
    def concat(self, d, pieces):
        lst = os.path.join(d, 'list.txt')
        with open(lst, 'w') as f:
            f.write(''.join(f"file '{p}'\n" for p in pieces))
        out = os.path.join(d, 'cut.mp4')
        subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', lst, '-c', 'copy',
                        out], check=True)
        return out

    def test_mixed_pieces_fail(self):
        with tempfile.TemporaryDirectory() as d:
            a, b, c = (os.path.join(d, n) for n in ('a.mp4', 'b.mp4', 'c.mp4'))
            make_piece(a, 16)
            make_piece(b, 16, pix='yuv444p')
            make_piece(c, 16, fps=25)
            g = cg.gate_trailer(self.concat(d, [a, a]))
            self.assertTrue(g['pass_'], g['problems'])
            self.assertEqual(g['held_s'], 0.0)
            g = cg.gate_trailer(self.concat(d, [a, b]))
            self.assertFalse(g['pass_'])
            self.assertIn('yuv444p', ' '.join(g['problems']))
            g = cg.gate_trailer(self.concat(d, [a, c]))
            self.assertFalse(g['pass_'])
            self.assertIn('frame steps', ' '.join(g['problems']))
