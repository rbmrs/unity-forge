"""The decal helper and the flicker check are wired: template assemblies, the tracer step, the documented limits.

  python3 -m unittest discover -s tools/tests
"""
import json
import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
T = os.path.join(REPO, 'templates', 'unity-game')


def read(*parts):
    with open(os.path.join(*parts), encoding='utf-8') as f:
        return f.read()


class DecalWiring(unittest.TestCase):
    def test_assemblies_need_urp(self):
        for rel, name in (('Assets/Scripts/Decals', '__PROJECT__.Decals'),
                          ('Assets/Editor/Tools/Decals', '__PROJECT__.EditorTools.Decals'),
                          ('Assets/Tests/PlayMode/Decals', '__PROJECT__.Decals.Tests')):
            a = json.loads(read(T, rel, name + '.asmdef'))
            self.assertEqual(a['name'], name)
            self.assertIn('HAS_URP', a['defineConstraints'], name)
            self.assertIn('Unity.RenderPipelines.Universal.Runtime', a['references'], name)

    def test_tracer_runs_the_check(self):
        src = read(REPO, 'tools', 'tracer.py')
        self.assertIn("'check-flicker'", src)
        self.assertIn('EditorTools.Decals.DecalCheck.Run', src)
        self.assertIn("'--render'", src[src.index("'check-flicker'"):src.index("'check-flicker'") + 300])

    def test_render_setup_adds_the_feature(self):
        src = read(T, 'Assets/Editor/Tools/Render/Urp/RenderPackSetup.cs')
        self.assertIn('DecalRendererFeature', src)
        self.assertRegex(src, r'shader == "urp-lit" \? "DBuffer" : "ScreenSpace"')

    def test_documented_limits_match_the_code(self):
        helper = read(T, 'Assets/Scripts/Decals/ForgeDecals.cs')
        check = read(T, 'Assets/Editor/Tools/Decals/DecalCheck.cs')
        setup = read(T, 'Assets/Editor/Tools/Decals/DecalSetup.cs')
        doc = read(REPO, 'skills', 'forge-models', 'references', 'decals.md')
        self.assertIn('MinDepth = 0.02f', helper)
        self.assertIn('MaxDepth = 0.5f', helper)
        self.assertIn('under 2 cm deep', doc)
        self.assertIn('over 0.5 m deep', doc)
        self.assertIn('FaceGap = 0.002f', check)
        self.assertIn('within 2 mm', doc)
        self.assertIn('ZFightGap = 0.001f', check)
        self.assertIn('within 1 mm', doc)
        self.assertIn('UnstableShare = 0.0001f', check)
        self.assertIn('0.01 %', doc)
        m = re.search(r'RedLow = ([\d.]+)f, RedHigh = ([\d.]+)f', setup)
        self.assertIsNotNone(m)
        self.assertIn(f'between {float(m[1]):g} and {float(m[2]):g} degrees', doc)
        # every kind DecalSetup makes has a texture shape and a documented row
        kinds = re.findall(r'\("(\w+)", [\d.]+f, (?:true|false), \d\)', setup)
        self.assertEqual(sorted(kinds), sorted(['pool', 'smear', 'splat', 'spatter', 'drip', 'gore']))
        textures = read(T, 'Assets/Editor/Tools/Decals/DecalTextures.cs')
        for k in kinds:
            self.assertIn(f'"{k}"', textures)
            self.assertIn(f'| `{k}` |', doc)


if __name__ == '__main__':
    unittest.main()
