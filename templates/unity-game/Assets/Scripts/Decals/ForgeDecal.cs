// One decal placed by ForgeDecals (forge-models, "Decals and gore"): it sits on the URP DecalProjector's GameObject and
// records the surface it was put on, so the next decal on the same surface can merge with it or move off it.
// [ExecuteAlways]: an editor step that places decals sees the ones already in the scene (the registry, All).
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering.Universal;

namespace __PROJECT__.Decals
{
    [ExecuteAlways]
    [DisallowMultipleComponent]
    [RequireComponent(typeof(DecalProjector))]
    public class ForgeDecal : MonoBehaviour
    {
        static readonly List<ForgeDecal> all = new List<ForgeDecal>();

        /// <summary>Every enabled ForgeDecal (edit mode too). Read it; do not keep it.</summary>
        public static IReadOnlyList<ForgeDecal> All => all;

        [Tooltip("What it was put on (null: the world). Decals on one surface never overlap.")]
        public Transform surface;
        [Tooltip("The kind's name in the decal set (splat, spatter, pool, drip, smear, gore).")]
        public string kind = "splat";
        [Tooltip("Width and height of the footprint on the surface, metres.")]
        public float size = 0.5f;
        [Tooltip("Projection depth, metres: the whole box.")]
        public float depth = 0.15f;
        [Tooltip("How far the box reaches in front of the surface, metres (the rest is behind it).")]
        public float front = 0.03f;
        [Tooltip("Degrees about the normal.")]
        public float turn;

        public DecalProjector Projector => GetComponent<DecalProjector>();

        /// <summary>The point on the surface the decal is centred on.</summary>
        public Vector3 Point => transform.position + transform.forward * front;

        /// <summary>The surface normal (the projector looks down it, against it).</summary>
        public Vector3 Normal => -transform.forward;

        /// <summary>The footprint's radius for the overlap rule: half the diagonal, so a turned square is covered.</summary>
        public float Radius => size * 0.7072f;

        void OnEnable() { if (!all.Contains(this)) all.Add(this); }

        void OnDisable() => all.Remove(this);
    }
}
