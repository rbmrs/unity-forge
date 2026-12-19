"""G21's band rule for the farthest level of foliage (model_gates.g21_rows), on synthetic leaf rods in Blender.

  python3 -m unittest discover -s tools/tests          (skipped when no blender is on PATH)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
BLENDER = shutil.which('blender')


@unittest.skipUnless(BLENDER, 'blender not on PATH')
class G21Band(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        out = os.path.join(tempfile.mkdtemp(), 'g21.json')
        p = subprocess.run([BLENDER, '-b', '--factory-startup', '--python', os.path.join(HERE, 'g21_band_blend.py'),
                            '--', out], capture_output=True, text=True, timeout=300)
        if not os.path.isfile(out):
            raise RuntimeError(p.stdout[-2000:] + p.stderr[-2000:])
        with open(out) as f:
            cls.r = json.load(f)

    def test_sub_pixel_shift_passes_on_the_band(self):
        c = self.r['edge_shift_0.8px']
        self.assertEqual(c['status'], 'PASS', c)
        self.assertIn('band IoU', c['value'])
        plain = float(c['plain'].split()[1])
        self.assertLess(plain, 0.92, c)            # the case the rule is for: plain IoU fails it

    def test_half_the_leaves_deleted_fails(self):
        self.assertEqual(self.r['half_leaves_deleted']['status'], 'FAIL', self.r['half_leaves_deleted'])

    def test_shifted_3px_fails(self):
        self.assertEqual(self.r['shifted_3px']['status'], 'FAIL', self.r['shifted_3px'])

    def test_rule_is_only_for_the_far_foliage_level(self):
        for k in ('edge_shift_not_last_level', 'edge_shift_at_0.15_screen', 'edge_shift_not_foliage'):
            self.assertEqual(self.r[k]['status'], 'FAIL', (k, self.r[k]))
            self.assertNotIn('band', self.r[k]['value'], k)


if __name__ == '__main__':
    unittest.main()
