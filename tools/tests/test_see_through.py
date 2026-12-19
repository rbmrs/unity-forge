"""Tests for gate C32's record in tools/characters.py (the render itself runs in Blender: char_dress.py).

  python3 -m unittest discover -s tools/tests
"""
import os
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import characters  # noqa: E402


class SeeRow(unittest.TestCase):
    def test_measured(self):
        got = {'see': {'largest': 10, 'largest_view': 'level 315', 'pixels': 10, 'ok': True, 'two_sided': True,
                       'largest_one_sided': 900}}
        self.assertEqual(characters.see_row(got), {'seeThroughPx': 10, 'seeThroughView': 'level 315', 'seeThroughPixels': 10,
                                                   'seeThroughOneSidedPx': 900, 'seeThroughTwoSided': True})

    def test_not_rendered_is_minus_one(self):
        # an outfit dressed before the render existed: Unity's C32 fails it as not checked, never passes it
        self.assertEqual(characters.see_row({}), {'seeThroughPx': -1, 'seeThroughView': '', 'seeThroughPixels': -1,
                                                  'seeThroughOneSidedPx': -1, 'seeThroughTwoSided': False})

    def test_outfit_rows_are_two_sided(self):
        # the outfit's restyle rows draw both faces (#26): Unity's C32 fails a one-sided outfit material
        self.assertEqual(characters.TWO_SIDED, [{'name': '_Cull', 'value': 0.0}])


if __name__ == '__main__':
    unittest.main()
