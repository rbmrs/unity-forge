// The game's decal materials by kind, written by the editor step DecalSetup.Apply into
// Assets/Art/Decals/Resources/ForgeDecals.asset, so ForgeDecals finds them at run time too (Resources.Load).
using System;
using UnityEngine;

namespace __PROJECT__.Decals
{
    public class ForgeDecalSet : ScriptableObject
    {
        public const string ResourceName = "ForgeDecals";

        [Serializable]
        public class Kind
        {
            public string name;
            public Material material;
            [Tooltip("Default footprint, metres.")]
            public float size = 0.5f;
            [Tooltip("Turn it at random about the normal (a drip keeps its downward run: false).")]
            public bool spin = true;
        }

        public Kind[] kinds = new Kind[0];
        [Tooltip("The colour the textures were baked with (sRGB), after the grade compensation.")]
        public Color albedo = new Color(0.45f, 0.05f, 0.04f);
        [Tooltip("The art style the colour was measured under (Docs/RenderPack.json style id).")]
        public string style = "";

        public Kind Find(string name)
        {
            foreach (var k in kinds) if (k != null && k.name == name) return k;
            return null;
        }
    }
}
