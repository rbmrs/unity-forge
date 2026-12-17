// Tracer starter (forge-game, "Tracer build"): an objective the player breaks with attacks. Each hit flashes it and
// gives it a short squash; the last hit shrinks it away. TracerGame wins when every target is broken.
// The game turns this into its own objectives (enemies, switches, pick-ups) with their own feedback.
using System;
using System.Collections.Generic;
using UnityEngine;

namespace __PROJECT__.Tracer
{
    public class TracerTarget : MonoBehaviour
    {
        [SerializeField] int health = 3;
        [Tooltip("The colour a hit flashes the target to (the style's accent).")]
        [SerializeField] Color flash = new Color(1f, 0.85f, 0.4f);
        [SerializeField] TracerAudio sound;

        int left;
        float punch, shrink = -1f;
        Vector3 size;
        Renderer[] renderers;
        MaterialPropertyBlock block;
        static readonly int BaseColorId = Shader.PropertyToID("_BaseColor");
        static readonly int EmissionId = Shader.PropertyToID("_EmissionColor");

        static readonly List<TracerTarget> all = new List<TracerTarget>();
        /// <summary>Every target in the loaded scenes that is enabled (no Find call, on any Unity 6).</summary>
        public static IReadOnlyList<TracerTarget> All => all;

        public bool Broken => left <= 0;
        public int Health => health;
        /// <summary>It took a hit and still stands.</summary>
        public event Action<TracerTarget> Hit;
        /// <summary>The last hit broke it (TracerGame counts these).</summary>
        public event Action<TracerTarget> Broke;

        void Awake()
        {
            left = Mathf.Max(1, health);
            size = transform.localScale;
            renderers = GetComponentsInChildren<Renderer>();
            block = new MaterialPropertyBlock();
        }

        void OnEnable() => all.Add(this);

        void OnDisable() => all.Remove(this);

        public void Damage(int amount, Vector3 from)
        {
            if (Broken) return;
            left -= Mathf.Max(1, amount);
            punch = 1f;
            if (!Broken) Hit?.Invoke(this);
            if (sound != null) sound.Play(Broken ? "break" : "hit", transform.position);
            if (!Broken) return;
            foreach (var c in GetComponentsInChildren<Collider>()) c.enabled = false;
            shrink = 0f;
            Broke?.Invoke(this);
        }

        void Update()
        {
            if (punch > 0f)
            {
                punch = Mathf.Max(0f, punch - Time.deltaTime / 0.18f);
                // a squash (wide and low) that springs back, and a flash that fades with it
                var s = Mathf.Sin(punch * Mathf.PI) * 0.18f;
                if (shrink < 0f) transform.localScale = Vector3.Scale(size, new Vector3(1f + s, 1f - s, 1f + s));
                Tint(punch);
            }
            if (shrink >= 0f)
            {
                shrink += Time.deltaTime / 0.35f;
                transform.localScale = size * Mathf.Max(0f, 1f - shrink * shrink);
                if (shrink >= 1f) gameObject.SetActive(false);
            }
        }

        void Tint(float amount)
        {
            foreach (var r in renderers)
            {
                if (r == null) continue;
                if (amount <= 0f)
                {
                    r.SetPropertyBlock(null);
                    continue;
                }
                r.GetPropertyBlock(block);
                block.SetColor(BaseColorId, Color.Lerp(Color.white, flash * 2.5f, amount));   // over 1: brighter than lit
                block.SetColor(EmissionId, flash * (amount * 2f));
                r.SetPropertyBlock(block);
            }
        }
    }
}
