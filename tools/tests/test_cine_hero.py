"""Tests for the Blender hero-shot path's Blender-free parts (tools/blender/cine_common.py): the rig-map port of
blender-animator's Mixamo-only bone names, the hero sheet, the camera spring and the frame log it hands to
tools/cine_gates.py. The Blender side (cine_shot.py, cine_motion.py, cine_camera.py) runs in `blender -b`.

  python3 -m unittest discover -s tools/tests
"""
import math
import os
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'blender'))
sys.path.insert(0, os.path.join(HERE, '..'))
import cine_common as cc  # noqa: E402
import cine_gates  # noqa: E402
import rigmap  # noqa: E402

SIDES = {'L': 'Left', 'R': 'Right'}


def chain(names):
    """parents for a list of (bone, parent) pairs."""
    return dict(names)


def mixamo():
    p = [('mixamorig:Hips', None), ('mixamorig:Spine', 'mixamorig:Hips'), ('mixamorig:Spine1', 'mixamorig:Spine'),
         ('mixamorig:Spine2', 'mixamorig:Spine1'), ('mixamorig:Neck', 'mixamorig:Spine2'),
         ('mixamorig:Head', 'mixamorig:Neck')]
    for side in ('Left', 'Right'):
        p += [(f'mixamorig:{side}Shoulder', 'mixamorig:Spine2'), (f'mixamorig:{side}Arm', f'mixamorig:{side}Shoulder'),
              (f'mixamorig:{side}ForeArm', f'mixamorig:{side}Arm'), (f'mixamorig:{side}Hand', f'mixamorig:{side}ForeArm'),
              (f'mixamorig:{side}UpLeg', 'mixamorig:Hips'), (f'mixamorig:{side}Leg', f'mixamorig:{side}UpLeg'),
              (f'mixamorig:{side}Foot', f'mixamorig:{side}Leg'), (f'mixamorig:{side}ToeBase', f'mixamorig:{side}Foot')]
    return chain(p)


def ual(toes=True):
    p = [('root', None), ('pelvis', 'root'), ('spine_01', 'pelvis'), ('spine_02', 'spine_01'), ('spine_03', 'spine_02'),
         ('neck_01', 'spine_03'), ('Head', 'neck_01')]
    for s in ('l', 'r'):
        p += [(f'clavicle_{s}', 'spine_03'), (f'upperarm_{s}', f'clavicle_{s}'), (f'lowerarm_{s}', f'upperarm_{s}'),
              (f'hand_{s}', f'lowerarm_{s}'), (f'thigh_{s}', 'pelvis'), (f'calf_{s}', f'thigh_{s}'),
              (f'foot_{s}', f'calf_{s}')]
        if toes:
            p.append((f'ball_{s}', f'foot_{s}'))
    return chain(p)


class RigPorts(unittest.TestCase):
    """compose_clips.py hard-coded mixamorig:Hips and (LeftToeBase, LeftFoot, LeftLeg); the port reads the rig map."""

    def parts(self, parents):
        rig = rigmap.detect(list(parents), parents)
        self.assertTrue(rig.humanoid, rig.note)
        return cc.rig_parts(rig.bones)

    def test_mixamo_matches_the_old_constants(self):
        p = self.parts(mixamo())
        self.assertEqual(p['hips'], 'mixamorig:Hips')
        for s, side in SIDES.items():
            self.assertEqual(p['feet'][s], (f'mixamorig:{side}ToeBase', f'mixamorig:{side}Foot', f'mixamorig:{side}Leg'))
        self.assertEqual(p['joints'], {'Head': 'mixamorig:Head', 'LeftHand': 'mixamorig:LeftHand',
                                       'RightHand': 'mixamorig:RightHand'})

    def test_ual_rig(self):
        # the dressed Quaternius body and its UAL clips (the rig of the test game)
        p = self.parts(ual())
        self.assertEqual(p['hips'], 'pelvis')
        self.assertEqual(p['root'], 'root')
        self.assertEqual(p['feet']['L'], ('ball_l', 'foot_l', 'calf_l'))
        self.assertEqual(p['feet']['R'], ('ball_r', 'foot_r', 'calf_r'))

    def test_no_toes_falls_back_to_the_ankle(self):
        p = self.parts(ual(toes=False))
        self.assertEqual(p['feet']['L'], ('foot_l', 'foot_l', 'calf_l'))

    def test_missing_leg_is_an_error(self):
        bones = rigmap.detect(list(ual()), ual()).bones
        del bones['lower_leg.R']
        with self.assertRaises(ValueError):
            cc.rig_parts(bones)


def sheet(**kw):
    s = {'fps': 30, 'resolution': [1920, 1080], 'beats': [
        {'id': 'b01', 'frames': [0, 59], 'shot': 'follow', 'action': 'walk',
         'camera': {'angle': [150, 160], 'dist': [6, 5], 'height': 1.4, 'lens': [35, 40]}},
        {'id': 'b02', 'frames': [60, 89], 'shot': 'follow', 'action': 'walk', 'camera': {'dist': 4}},
        {'id': 'b03', 'frames': [90, 119], 'shot': 'follow', 'action': 'idle', 'transition': {'blend': 16},
         'stills': [110], 'height_pct': [30, 85]}]}
    s.update(kw)
    return s


class Sheet(unittest.TestCase):
    def test_good_sheet(self):
        self.assertEqual(cc.check_sheet(sheet()), [])
        self.assertEqual(cc.frame_count(sheet()), 120)

    def test_gaps_and_bad_numbers(self):
        s = sheet()
        s['beats'][1]['frames'] = [61, 89]
        s['beats'][0]['camera']['lens'] = 4
        s['beats'][2]['camera'] = {'zoom': 2}
        errs = ' | '.join(cc.check_sheet(s))
        self.assertIn('starts at 61', errs)
        self.assertIn('lens', errs)
        self.assertIn('camera.zoom unknown', errs)
        self.assertTrue(cc.check_sheet(sheet(keyart={'frame': 500})))

    def test_segments_merge_same_action(self):
        segs = cc.segments(sheet())
        self.assertEqual(segs, [{'action': 'walk', 'frames': [0, 89], 'blend': 0},
                                {'action': 'idle', 'frames': [90, 119], 'blend': 16}])

    def test_clip_for_reads_the_character_slots(self):
        slots = [{'id': 'idle', 'clip': 'Idle_Loop'}, {'id': 'walk', 'clip': 'Walk_Loop'}, {'id': 'run', 'clip': 'Jog_Fwd_Loop'}]
        self.assertEqual(cc.clip_for('walk', slots), 'Walk_Loop')
        self.assertEqual(cc.clip_for('run', slots), 'Jog_Fwd_Loop')
        self.assertEqual(cc.clip_for('walk', slots, {'walk': 'Walk_Formal_Loop'}), 'Walk_Formal_Loop')
        self.assertEqual(cc.clip_for('Punch_Jab', slots), 'Punch_Jab')

    def test_camera_eases_and_holds(self):
        s = sheet()
        a = cc.camera_at(s, 0, 0.9)
        self.assertEqual((a['angle'], a['dist'], a['lens'], a['aim_height']), (150, 6, 35, 0.9))
        b = cc.camera_at(s, 59, 0.9)
        self.assertAlmostEqual(b['dist'], 5)
        mid = cc.camera_at(s, 30, 0.9)
        self.assertTrue(5 < mid['dist'] < 6)
        c = cc.camera_at(s, 75, 0.9)        # beat 2 sets dist only: the rest holds beat 1's end values
        self.assertEqual((c['dist'], c['angle'], c['lens']), (4, 160, 40))
        d = cc.camera_at(s, 119, 0.9)
        self.assertEqual(d['dist'], 4)

    def test_angle_goes_round_to_the_subjects_right(self):
        cam = {'angle': 0, 'dist': 2, 'height': 1.5, 'aim_height': 1.0}
        pos, aim = cc.camera_goal((0, 0, 1), 0, cam)            # facing +Y: behind is -Y
        self.assertAlmostEqual(pos[1], -2)
        pos, _ = cc.camera_goal((0, 0, 1), 0, dict(cam, angle=90))
        self.assertAlmostEqual(pos[0], 2)                       # his right is +X
        pos, _ = cc.camera_goal((0, 0, 1), 0, dict(cam, angle=180))
        self.assertAlmostEqual(pos[1], 2)                       # in front, facing him
        pos, _ = cc.camera_goal((0, 0, 1), 90, cam)             # facing +X: behind is -X
        self.assertAlmostEqual(pos[0], -2)
        self.assertEqual(aim, (0, 0, 1.0))


class Camera(unittest.TestCase):
    def test_cycle_average_removes_the_stride_sway(self):
        n = 40
        xs = [(0.04 * math.sin(2 * math.pi * f / n), f * 0.033, 0.9) for f in range(200)]
        sm = cc.cycle_average(xs, n)
        inner = sm[n:-n]
        self.assertLess(max(abs(p[0]) for p in inner), 1e-3)
        for p, q in zip(inner, xs[n:-n]):
            # a straight walk keeps its path; an even cycle centres half a frame early (camera.md's padding)
            self.assertLessEqual(abs(p[1] - q[1]), 0.5 * 0.033 + 1e-9)

    def test_spring_has_no_steady_lag(self):
        dt = 1 / 30
        tgt = [(f * 0.033, 0.0, 1.5) for f in range(120)]
        out = cc.spring(tgt, dt, *cc.SPRING_POS)
        self.assertLess(abs(out[-1][0] - tgt[-1][0]), 1e-3)     # feed-forward: it moves with the target

    def test_spring_settles_on_a_stop(self):
        # 1 m/s eased to a stop over 1 s (about 1 m/s2): velocity feed-forward leaves an error of about a / omega^2
        # (6 cm) while the target slows, the "operator reacts late" of camera.md, then it settles
        dt, x, tgt = 1 / 30, 0.0, []
        for f in range(150):
            x += 0.033 * (1 - cc.smoothstep((f - 50) / 30))
            tgt.append((x, 0.0, 1.5))
        out = cc.spring(tgt, dt, *cc.SPRING_POS)
        self.assertLess(abs(out[-1][0] - tgt[-1][0]), 1e-3)
        self.assertLess(max(p[0] for p in out) - tgt[-1][0], 1.0 / cc.SPRING_POS[0] ** 2 * 1.2)

    def test_ease_travel_stops_without_a_bump(self):
        # #31: a 1 m/s walk crossfades into an idle over frames 54..66 while an anchor offset of 16 cm forward and
        # 17 cm sideways fades in with the weight (root_travel before the fix): the speed rose by a quarter first
        v0, a, B, n = 0.034, 54, 12, 100
        off = (-0.17, 0.16, 0.0)
        path = []
        y = 0.0
        for f in range(n):
            w = cc.smoothstep((f - a) / B)
            if f:
                y += v0 * (1 - 0.5 * (cc.smoothstep((f - 1 - a) / B) + w))
            path.append((off[0] * w, y + off[1] * w, 0.0))
        speed = lambda p: [math.hypot(p[i + 1][0] - p[i][0], p[i + 1][1] - p[i][1]) for i in range(len(p) - 1)]
        self.assertGreater(max(speed(path)[a:a + B]), 1.2 * v0)             # the bug, as it was
        for end in (a + B, a + 2 * B):
            out = cc.ease_travel(path, a, end)
            s = speed(out)
            self.assertEqual(out[a], path[a])
            for i in range(3):
                self.assertAlmostEqual(out[end][i], path[end][i], places=9)  # same start, end and total travel
            if end == a + 2 * B:   # in one blend, 17 cm sideways is more than a falling speed can carry: EASE_SPAN
                self.assertTrue(all(s[i + 1] <= s[i] + 1e-9 for i in range(a - 1, end)), s[a - 1:end + 1])
        # over two blends the acceleration stays under the pops gate's 8x of the hips floor (0.10 cm/frame2)
        out = cc.ease_travel(path, a, a + 2 * B)
        acc = max(math.dist(out[i + 1], [2 * x - y for x, y in zip(out[i], out[i - 1])]) for i in range(1, n - 1))
        self.assertLess(acc * 100, 0.5)
        # nothing to re-time: no change of velocity, or a window at the take's edge
        flat = [(0.0, f * v0, 0.0) for f in range(30)]
        self.assertEqual(cc.ease_travel(flat, 5, 20), flat)
        self.assertEqual(cc.ease_travel(path, 0, 12), path)

    def test_fov_from_lens(self):
        self.assertAlmostEqual(cc.fov_deg(24.0), 53.13, places=2)


class FrameLog(unittest.TestCase):
    def test_blender_to_unity_axes(self):
        self.assertEqual(cc.to_unity((1.0, 2.0, 3.0)), (1.0, 3.0, 2.0))
        # a Blender camera looking down +Y (forward), up +Z: Unity's identity (looks down +Z, up +Y)
        q = cc.unity_camera_rotation((1, 0, 0), (0, 0, 1), (0, -1, 0))
        for a, b in zip(q, (0, 0, 0, 1)):
            self.assertAlmostEqual(abs(a), abs(b), places=6)
        # turned to look down Blender +X (to the right): Unity yaw +90 about Y
        q = cc.unity_camera_rotation((0, -1, 0), (0, 0, 1), (-1, 0, 0))
        fwd = cine_gates.q_rotate(q, (0.0, 0.0, 1.0))
        for a, b in zip(fwd, (1, 0, 0)):
            self.assertAlmostEqual(a, b, places=6)
        up = cine_gates.q_rotate(q, (0.0, 1.0, 0.0))
        for a, b in zip(up, (0, 1, 0)):
            self.assertAlmostEqual(a, b, places=6)

    def test_contact_flags(self):
        h = [0.03] * 10 + [0.03 + 0.01 * k for k in range(1, 10)] + [0.03] * 10
        flags = cc.contact_flags(h, 30)
        self.assertTrue(all(flags[:10]))
        self.assertFalse(any(flags[12:18]))
        self.assertTrue(all(flags[-10:]))
        self.assertFalse(any(cc.contact_flags([0.2] * 5, 30)))  # never planted above 10 cm

    # #32: hero1's left ball (cm) over its first step: the take starts in a toe-off (4.92 cm and rising), the cycle's
    # stance low (4.49 cm) comes at frame 36, after the +-21-frame window of frame 0 ends
    TOE_OFF_START = ([4.92, 5.15, 5.38, 5.59, 5.78, 5.93, 6.03, 6.08, 6.03, 6.05, 6.68, 8.42, 11.28, 14.69, 18.08,
                      20.94, 22.86, 23.5, 22.44, 20.13, 17.84, 16.39, 15.68, 14.96, 13.92, 12.68, 11.58, 11.14, 10.62,
                      8.98, 6.98, 5.34, 4.66, 4.64, 4.6, 4.54, 4.49, 4.49, 4.57, 4.71, 4.92, 5.15, 5.38, 5.59, 5.78,
                      5.93, 6.03, 6.08, 6.03, 6.05, 6.68, 8.42, 11.28, 14.69])

    def test_contact_window_slides_in_at_the_edges(self):
        self.assertEqual(cc.contact_window(0, 100, 21), (0, 43))
        self.assertEqual(cc.contact_window(50, 100, 21), (29, 72))
        self.assertEqual(cc.contact_window(99, 100, 21), (57, 100))
        self.assertEqual(cc.contact_window(3, 10, 21), (0, 10))         # shorter than the window: the whole take

    def test_take_start_toe_off_is_not_a_contact(self):
        h = [v / 100 for v in self.TOE_OFF_START]
        flags = cc.contact_flags(h, 30)
        # the band is measured from the cycle's 4.49 cm, not the 4.92 cm the take starts on: the toe-off frames 6-9
        # (6.03-6.08 cm) are out, as the same heights are a cycle later (frames 46-49)
        self.assertEqual(flags[:10], flags[40:50])
        self.assertTrue(all(flags[:6]))
        self.assertFalse(any(flags[6:12]))

    def feet_log(self, heights, xs):
        frames = []
        for f, (h, x) in enumerate(zip(heights, xs)):
            frames.append({'index': f, 'feet': {'LeftFoot': {'position': [-0.1, h, x], 'height': h},
                                                'RightFoot': {'position': [0.1, 0.045, 0.3], 'height': 0.045}}})
        for key in ('LeftFoot', 'RightFoot'):
            hs = [fr['feet'][key]['height'] for fr in frames]
            for fr, on in zip(frames, cc.contact_flags(hs, 30)):
                fr['feet'][key]['contact'] = on
        shots = [{'name': 'b01', 'frames': [0, len(frames) - 1], 'type': 'follow'}]
        return cine_gates.gate_feet({'fps': 30, 'shots': shots, 'frames': frames})

    def test_take_start_slide_still_fails(self):
        h = [v / 100 for v in self.TOE_OFF_START]
        still, x = [], 0.0
        for f, z in enumerate(h):                       # the ball holds still under 6.1 cm, else swings forward
            x += 0.05 if f and z > 0.061 else 0.0
            still.append(x)
        self.assertTrue(self.feet_log(h, still)['pass_'])
        # a real slide at the take's start: the ball sits on its stance low and slides 3 cm over 8 frames
        h2 = [0.0449] * 8 + h[8:]
        slide = [0.004 * k for k in range(8)] + [0.028 + v for v in still[8:]]
        g = self.feet_log(h2, slide)
        self.assertFalse(g['pass_'])
        self.assertGreaterEqual(g['value'], 2.0)
        self.assertEqual(g['worst'][0]['frames'][0], 0)

    def test_group_lows(self):
        # an idle plants 0.9 cm under its walk: a take-wide low (3.6 cm) puts the walk's 4.5-6.0 cm contact edge out
        z = [0.045, 0.05, 0.06, 0.2, 0.045, 0.036, 0.037, 0.036]
        self.assertEqual(cc.group_lows(z), [0.036] * 8)
        self.assertEqual(cc.group_lows(z, [0, 0, 0, 0, 0, 1, 1, 1]), [0.045] * 5 + [0.036] * 3)
        self.assertEqual(cc.group_lows(z, [0] * 4 + [1] * 4, 0.5), [0.06] * 4 + [0.037] * 4)

    def test_log_shots_feed_the_gates(self):
        s = sheet()
        shots = cc.log_shots(s)
        self.assertEqual([x['name'] for x in shots], ['b01', 'b02', 'b03'])
        self.assertEqual(shots[2]['stills'], [110])
        self.assertEqual(shots[2]['height_pct'], [30, 85])
        frames = []
        for f in range(cc.frame_count(s)):
            frames.append({'index': f, 'time': f / 30,
                           'camera': {'position': [0, 1.4, -5 + f * 0.01],
                                      'rotation': list(cc.unity_camera_rotation((1, 0, 0), (0, 0, 1), (0, -1, 0))),
                                      'fov': 30},
                           'subject_bounds': [0.45, 0.2, 0.55, 0.8],
                           'feet': {'LeftFoot': {'position': [-0.1, 0.03, 0], 'contact': True, 'height': 0.03},
                                    'RightFoot': {'position': [0.1, 0.03, 0], 'contact': True, 'height': 0.03}},
                           'near_clip': False, 'limb_clip': False, 'limb_clearance_cm': 5.0, 'subject_visible': 1.0})
        log = {'fps': 30, 'resolution': [1920, 1080], 'shots': shots, 'frames': frames}
        rep = cine_gates.run(log)
        self.assertTrue(rep['pass'], rep)
        self.assertEqual([x.get('continuous') for x in shots], [None, True, True])   # one take: no camera cut
        self.assertEqual(shots[2]['clip_blend'], 16)
        self.assertNotIn('blend_in', shots[2])
        self.assertEqual(cine_gates.still_frames(log), [(29, 'b01'), (74, 'b02'), (104, 'b03'), (110, 'b03')])



class HeroFixes(unittest.TestCase):
    """Issue #15 gap 5 (HERO.json) and gap 2 (limb test), gap 1 (the kit a game copies)."""

    def test_unknown_keys_are_errors(self):
        s = sheet(charcter='x.fbx', keyart={'frame': 10, 'res': [1, 1]}, look={'sun': 3})
        s['beats'][0]['tranzition'] = 'cut'
        s['beats'][1]['action'] = {'do': 'walk', 'heading': 30}
        errs = ' | '.join(cc.check_sheet(s))
        for word in ('"charcter"', 'keyart: unknown key "res"', 'look: unknown key "sun"', '"tranzition"',
                     'no heading'):
            self.assertIn(word, errs)
        self.assertIn('transition', ' '.join(cc.check_sheet(sheet(beats=[
            {'id': 'a', 'frames': [0, 9], 'transition': {'blend': 0}}]))))

    def test_whip_is_refused(self):
        s = sheet()
        s['beats'][0]['whip'] = True
        self.assertIn('whip', ' '.join(cc.check_sheet(s)))
        s['beats'][0]['whip'] = False
        self.assertIn('whip', ' '.join(cc.check_sheet(s)))     # the key itself: the hero camera has no whip
        self.assertNotIn('whip', cc.log_shots(sheet())[0])

    def test_cut_is_a_real_cut(self):
        s = sheet()
        s['beats'][2]['transition'] = 'cut'
        self.assertEqual(cc.segments(s)[1]['blend'], 0)          # the pose switches on the frame
        self.assertEqual(cc.camera_cuts(s), [90])                # and the camera cuts there
        shots = cc.log_shots(s)
        self.assertNotIn('continuous', shots[2])
        self.assertNotIn('clip_blend', shots[2])
        del s['beats'][2]['transition']                          # left out: a 12-frame crossfade in one take
        self.assertEqual(cc.segments(s)[1]['blend'], cc.DEFAULT_BLEND)
        self.assertEqual(cc.camera_cuts(s), [])
        self.assertEqual(cc.log_shots(s)[2]['clip_blend'], cc.DEFAULT_BLEND)

    def rest_pose(self):
        """A 1.8 m figure standing, arms down at its sides (metres, Z up)."""
        p = {'hips': (0, 0, 1.0), 'neck': (0, 0, 1.5)}
        for s, x in (('L', 1), ('R', -1)):
            p.update({f'upper_leg.{s}': (0.09 * x, 0, 0.95), f'lower_leg.{s}': (0.10 * x, 0, 0.5),
                      f'lower_arm.{s}': (0.22 * x, 0, 1.1), f'hand.{s}': (0.24 * x, 0, 0.85)})
        return p

    def test_limb_test(self):
        r = cc.limb_test(self.rest_pose(), 1.8)
        self.assertFalse(r['clip'], r)
        self.assertGreater(r['clearance_cm'], 2)
        p = self.rest_pose()
        p['hand.R'] = (0.02, 0.03, 1.2)          # the right hand pushed into the belly
        r = cc.limb_test(p, 1.8)
        self.assertTrue(r['clip'])
        self.assertLess(r['clearance_cm'], 0)
        self.assertIn('Right', r['hit'])
        self.assertIn('torso', r['hit'])
        p = self.rest_pose()
        p['hand.L'] = (0.10, 0.0, 0.75)          # the left hand inside the left thigh
        self.assertIn('left thigh', cc.limb_test(p, 1.8)['hit'])
        p = self.rest_pose()                     # a hand resting on the front of the hip stays clear
        p['hand.L'] = (0.12, 0.10, 0.98)
        p['lower_arm.L'] = (0.22, 0.05, 1.15)
        self.assertFalse(cc.limb_test(p, 1.8)['clip'])

    def test_rig_parts_has_the_limb_bones(self):
        rig = rigmap.detect(list(mixamo()), mixamo())
        limbs = cc.rig_parts(rig.bones)['limbs']
        self.assertEqual(limbs['hand.L'], 'mixamorig:LeftHand')
        self.assertEqual(limbs['neck'], 'mixamorig:Neck')

    def test_hero_kit_is_import_closed(self):
        """forge.py new-game copies HERO_KIT into a game's Scripts/blender: every kit module those files import must be
        in it, or cine --blender breaks in the game only."""
        import ast
        import importlib.util
        spec = importlib.util.spec_from_file_location('forge_main', os.path.join(HERE, '..', 'forge.py'))
        forge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(forge)
        kit = set(forge.HERO_KIT)
        local = {f for f in os.listdir(os.path.join(HERE, '..', 'blender')) if f.endswith('.py')}
        for f in kit:
            with open(os.path.join(HERE, '..', 'blender', f)) as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                names = ([a.name for a in node.names] if isinstance(node, ast.Import) else
                         [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
                for n in names:
                    if n + '.py' in local:
                        self.assertIn(n + '.py', kit, f'{f} imports {n}')

    def test_new_game_copies_the_hero_kit(self):
        import importlib.util
        import tempfile
        spec = importlib.util.spec_from_file_location('forge_main2', os.path.join(HERE, '..', 'forge.py'))
        forge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(forge)
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            forge.copy_hero_kit(Path(d) / 'blender')
            self.assertEqual(sorted(os.listdir(os.path.join(d, 'blender'))), sorted(forge.HERO_KIT))


if __name__ == '__main__':
    unittest.main()
