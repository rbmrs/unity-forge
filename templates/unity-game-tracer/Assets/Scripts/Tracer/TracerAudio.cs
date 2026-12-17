// Tracer starter (forge-game, "Tracer build"; forge-sound, "Into the engine"): a small cue bank. Each cue has a few
// takes played at random with a slight pitch change, so a repeated cue never sounds like a loop, and a volume that
// sets cues of one kind level (the tracer sets it from each clip's measured loudness). World cues play in 3D at their
// position; UI and result cues play flat.
// The shippable game moves this to ScriptableObject cue banks and routes every source through an AudioMixer group
// (UI, SFX, Ambience) for the settings menu.
using System;
using UnityEngine;

namespace __PROJECT__.Tracer
{
    public class TracerAudio : MonoBehaviour
    {
        [Serializable]
        public class Cue
        {
            public string name;
            public AudioClip[] clips = new AudioClip[0];
            [Range(0f, 1f)] public float volume = 1f;
            public Vector2 pitch = new Vector2(0.95f, 1.05f);
            [Tooltip("Placed in the world (3D); off for UI and result cues.")]
            public bool spatial = true;
        }

        [SerializeField] Cue[] cues = new Cue[0];
        [SerializeField] int voices = 10;
        [SerializeField] float maxDistance = 30f;

        AudioSource[] pool;
        int next;

        public Cue[] Cues => cues;

        void Awake()
        {
            pool = new AudioSource[Mathf.Max(1, voices)];
            for (var i = 0; i < pool.Length; i++)
            {
                var go = new GameObject($"Voice{i}");
                go.transform.SetParent(transform, false);
                var s = go.AddComponent<AudioSource>();
                s.playOnAwake = false;
                s.rolloffMode = AudioRolloffMode.Linear;
                s.minDistance = 2f;
                s.maxDistance = maxDistance;
                pool[i] = s;
            }
        }

        /// <summary>Whether a cue has at least one clip.</summary>
        public bool Has(string cue) => Find(cue) is Cue c && c.clips.Length > 0;

        /// <summary>One take of the cue, at a position (world cues) or flat (UI cues).</summary>
        public void Play(string cue, Vector3 at = default)
        {
            var c = Find(cue);
            if (c == null || c.clips.Length == 0 || pool == null) return;
            var clip = c.clips[UnityEngine.Random.Range(0, c.clips.Length)];
            if (clip == null) return;
            var s = pool[next];
            next = (next + 1) % pool.Length;
            s.transform.position = at;
            s.spatialBlend = c.spatial ? 1f : 0f;
            s.pitch = UnityEngine.Random.Range(c.pitch.x, c.pitch.y);
            s.volume = c.volume;
            s.clip = clip;
            s.Play();
        }

        Cue Find(string cue)
        {
            foreach (var c in cues)
                if (c != null && c.name == cue) return c;
            return null;
        }
    }
}
