// Measures a character's clips on the model itself, so the Animator's numbers come from the clips, not from a table:
//   speed      a locomotion clip's ground speed in m/s. The clip is in place, so a foot that is on the ground slides
//              back under the body at the speed the body would travel: the median of that slide over every contact.
//   footsteps  where each foot comes down, 0..1 along the clip
//   travel     how fast the hips leave their place: an in-place clip stays near 0
//   seam       how far apart the first and last frame of a looping clip are
// Humanoid rigs give their feet (the toes bone when there is one, else the foot) and hips through the avatar; a
// Generic rig names them in the spec, or they are found by name (foot, paw, hoof, toe, ankle).
using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace __PROJECT__.EditorTools.Characters
{
    public static class CharacterMeasure
    {
        static readonly string[] FootWords = { "foot", "paw", "hoof", "toe", "ankle" };

        /// <summary>The model at the origin with its avatar: clips are sampled on it and read in its own space.</summary>
        public sealed class Rig : IDisposable
        {
            public readonly GameObject go;
            public readonly Transform[] feet;
            public readonly Transform hips;
            public readonly float height;

            public Rig(CharacterSpec spec, GameObject model, Avatar avatar)
            {
                go = UnityEngine.Object.Instantiate(model);
                go.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
                var animator = go.GetComponent<Animator>();
                if (animator == null) animator = go.AddComponent<Animator>();
                if (animator.avatar == null) animator.avatar = avatar;
                animator.applyRootMotion = false;
                var found = new List<Transform>();
                if (spec.Humanoid && animator.avatar != null && animator.isHuman)
                {
                    // the ball of the foot (the toes bone) when the rig has one: it stays down while the heel lifts,
                    // where the ankle already moves on, so a run or sprint measured at the ankle reads too slow
                    var toes = new[] { animator.GetBoneTransform(HumanBodyBones.LeftToes), animator.GetBoneTransform(HumanBodyBones.RightToes) };
                    if (toes[0] != null && toes[1] != null) found.AddRange(toes);
                    else
                    {
                        found.Add(animator.GetBoneTransform(HumanBodyBones.LeftFoot));
                        found.Add(animator.GetBoneTransform(HumanBodyBones.RightFoot));
                    }
                    hips = animator.GetBoneTransform(HumanBodyBones.Hips);
                }
                else
                {
                    var all = go.GetComponentsInChildren<Transform>(true);
                    foreach (var name in spec.generic.feet)
                        found.Add(all.FirstOrDefault(t => string.Equals(t.name, name, StringComparison.OrdinalIgnoreCase)));
                    if (spec.generic.feet.Length == 0)
                    {
                        // the lowest bone of each chain whose name says foot: a "foot" with a "toe" child counts once
                        var named = all.Where(t => FootWords.Any(w => t.name.ToLowerInvariant().Contains(w))).ToList();
                        found.AddRange(named.Where(t => !named.Any(o => o != t && t.IsChildOf(o))));
                    }
                    if (!string.IsNullOrEmpty(spec.generic.hips))
                        hips = all.FirstOrDefault(t => string.Equals(t.name, spec.generic.hips, StringComparison.OrdinalIgnoreCase));
                    foreach (var word in new[] { "hips", "pelvis", "body", "spine", "root" })   // the first word that names a bone
                        if (hips == null) hips = all.FirstOrDefault(t => t != go.transform && t.name.ToLowerInvariant().Contains(word) && t.GetComponent<Renderer>() == null);
                }
                feet = found.Where(t => t != null).Distinct().ToArray();
                height = CharacterImport.HeightOf(model);
            }

            public void Sample(AnimationClip clip, float t) => clip.SampleAnimation(go, t);
            public Vector3 Foot(int i) => go.transform.InverseTransformPoint(feet[i].position);
            public Vector3 Hips => hips != null ? go.transform.InverseTransformPoint(hips.position) : Vector3.zero;
            public void Dispose() => UnityEngine.Object.DestroyImmediate(go);
        }

        /// <summary>Fills each slot's report row from its clip.</summary>
        public static void Run(CharacterSpec spec, CharacterImport.Result imported, CharacterReport report)
        {
            using (var rig = new Rig(spec, imported.model, imported.avatar))
            {
                report.height = rig.height;
                report.feet = rig.feet.Select(f => f.name).ToArray();
                foreach (var s in spec.slots)
                {
                    var row = new SlotReport { id = s.id, wire = s.wire, clip = s.clip, source = s.source, state = s.wire == "locomotion" ? "Locomotion" : CharacterSpec.StateName(s.id) };
                    report.slots.Add(row);
                    if (!imported.clips.TryGetValue(s.id, out var clip)) { row.note = "clip not found"; continue; }
                    row.length = clip.length;
                    row.frameRate = clip.frameRate;
                    if (clip.length < 0.02f) { row.note = "a pose (one frame)"; }
                    var feet = Feet(rig, clip);
                    row.travel = Travel(rig, clip);
                    if (s.loop) row.seam = Seam(rig, clip);
                    if (s.wire != "locomotion") continue;
                    if (s.id == "idle") { row.speed = 0f; row.speedSource = "idle"; continue; }
                    var measured = feet != null ? GroundSpeed(rig, feet, clip.length) : 0f;
                    if (s.speed >= 0f) { row.speed = s.speed; row.speedSource = "declared"; row.note = measured > 0f ? $"declared; the feet measure {measured:0.00}" : "declared"; }
                    else if (measured > 0f) { row.speed = measured; row.speedSource = "measured"; }
                    else { row.speed = -1f; row.speedSource = "none"; }
                    if (s.footsteps && feet != null) Footsteps(rig, feet, row);
                }
                Jump(spec, imported, rig, report);
            }
        }

        static float[] HipsHeight(Rig rig, AnimationClip clip, int n)
        {
            var h = new float[n];
            for (var i = 0; i < n; i++)
            {
                rig.Sample(clip, clip.length * i / (n - 1));
                h[i] = rig.Hips.y;
            }
            return h;
        }

        /// <summary>The jump's timing, from the hips. A start clip winds up (crouches) before it pushes off, and a game's
        /// motor lifts the body the moment the button is pressed: the state starts halfway up from the crouch and plays
        /// the rest in the profile's jumpStart seconds. A landing clip may fall before it lands: the state starts just
        /// before the deepest squash, and leaves when the hips are nearly back at standing height.</summary>
        static void Jump(CharacterSpec spec, CharacterImport.Result imported, Rig rig, CharacterReport report)
        {
            const int n = 64;
            var startSlot = spec.Wired("jump_start").FirstOrDefault(s => imported.clips.ContainsKey(s.id));
            var landSlot = spec.Wired("jump_land").FirstOrDefault(s => imported.clips.ContainsKey(s.id));
            var idle = spec.Slot("idle");
            var standing = float.NaN;
            if (rig.hips != null && idle != null && imported.clips.TryGetValue("idle", out var idleClip))
            {
                rig.Sample(idleClip, 0f);
                standing = rig.Hips.y;
            }
            var small = 0.03f * Mathf.Max(0.05f, rig.height);
            if (startSlot != null)
            {
                var clip = imported.clips[startSlot.id];
                var row = report.Slot(startSlot.id);
                if (rig.hips != null && clip.length > 0.05f)
                {
                    var h = HipsHeight(rig, clip, n);
                    var top = float.IsNaN(standing) ? h[0] : standing;
                    var lo = 0;
                    for (var i = 1; i < (int)(n * 0.9f); i++) if (h[i] < h[lo]) lo = i;
                    var depth = top - h[lo];
                    if (depth > small)
                    {
                        row.offset = (float)lo / (n - 1);
                        for (var i = lo + 1; i < n; i++)
                            if (h[i] >= h[lo] + 0.5f * depth) { row.offset = (float)i / (n - 1); break; }
                        row.offset = Mathf.Clamp(row.offset, 0f, 0.7f);
                    }
                }
                row.stateSpeed = Mathf.Clamp(clip.length * (1f - row.offset) / Mathf.Max(0.05f, spec.profile.jumpStart), 1f, 4f);
                row.note = $"starts at {row.offset * 100f:0} % of the clip, plays x{row.stateSpeed:0.0}: {clip.length * (1f - row.offset) / row.stateSpeed:0.00} s to the air loop";
            }
            if (landSlot != null)
            {
                var clip = imported.clips[landSlot.id];
                var row = report.Slot(landSlot.id);
                row.exit = spec.profile.landExit;
                if (rig.hips != null && clip.length > 0.05f)
                {
                    var h = HipsHeight(rig, clip, n);
                    var top = float.IsNaN(standing) ? h[n - 1] : standing;
                    var lo = 0;
                    for (var i = 1; i < n; i++) if (h[i] < h[lo]) lo = i;
                    var depth = top - h[lo];
                    if (depth > small)
                    {
                        var impact = clip.length * lo / (n - 1);
                        row.offset = Mathf.Clamp(Mathf.Max(0f, impact - 0.08f) / clip.length, 0f, 0.6f);
                        var recover = 1f;
                        for (var i = lo + 1; i < n; i++)
                            if (h[i] >= top - Mathf.Max(small, 0.15f * depth)) { recover = (float)i / (n - 1); break; }
                        row.exit = Mathf.Clamp(recover, row.offset + 0.05f, 0.95f);
                    }
                }
                row.note = $"starts at {row.offset * 100f:0} % of the clip, leaves at {row.exit * 100f:0} %: {clip.length * (row.exit - row.offset):0.00} s standing still, at once when moving";
            }
        }

        /// <summary>Every foot's place at each frame of the clip (model space), or null without feet. The clip is read
        /// at its own frames, as it was keyed: a loop of P frames gives samples 0 .. P-1, and sample P is sample 0.</summary>
        static Vector3[][] Feet(Rig rig, AnimationClip clip)
        {
            if (rig.feet.Length == 0 || clip.length < 0.05f) return null;
            var n = Mathf.Clamp(Mathf.RoundToInt(clip.length * clip.frameRate), 8, 2400);
            var p = new Vector3[rig.feet.Length][];
            for (var f = 0; f < p.Length; f++) p[f] = new Vector3[n];
            for (var i = 0; i < n; i++)
            {
                rig.Sample(clip, clip.length * i / n);
                for (var f = 0; f < p.Length; f++) p[f][i] = rig.Foot(f);
            }
            return p;
        }

        /// <summary>A foot is down while it is within 1.5 cm of its own lowest height, on a 1.80 m body (the same rule
        /// as the kit's Blender measurement, tools/blender/char_measure.py; the two read the skeleton differently and differ
        /// by about 1 % on one body, so the blend tree takes this one).</summary>
        static float Tolerance(Rig rig) => Mathf.Max(0.002f, 0.015f * rig.height / 1.8f);

        /// <summary>Per foot and frame: is it down? One frame alone is a foot passing by, not a contact.</summary>
        static bool[][] Down(Vector3[][] feet, float tol)
        {
            var down = new bool[feet.Length][];
            for (var f = 0; f < feet.Length; f++)
            {
                var n = feet[f].Length;
                var low = feet[f].Min(p => p.y);
                var d = feet[f].Select(p => p.y < low + tol).ToArray();
                for (var i = 0; i < n; i++)
                    if (d[i] && !d[(i + 1) % n] && !d[(i + n - 1) % n]) d[i] = false;
                down[f] = d;
            }
            return down;
        }

        /// <summary>The speed of the ground under an in-place gait: the median step of a foot between two frames at
        /// which it is down, along the way the feet travel and across it. 0 when no foot is down long enough.</summary>
        static float GroundSpeed(Rig rig, Vector3[][] feet, float length)
        {
            var n = feet[0].Length;
            var dt = length / n;
            for (var widen = 1f; widen <= 4f; widen *= 2f)   // a rig measured at the ankle, or a sloppy plant: look higher
            {
                var down = Down(feet, Tolerance(rig) * widen);
                var steps = new List<Vector2>();
                for (var f = 0; f < feet.Length; f++)
                    for (var i = 0; i < n; i++)
                    {
                        var j = (i + 1) % n;
                        if (!down[f][i] || !down[f][j]) continue;
                        var d = feet[f][j] - feet[f][i];
                        steps.Add(new Vector2(d.x, d.z));
                    }
                if (steps.Count < 2) continue;
                var mean = Vector2.zero;
                foreach (var v in steps) mean += v;
                if (mean.sqrMagnitude < 1e-12f) return 0f;
                var along = mean.normalized;
                var across = new Vector2(-along.y, along.x);
                return new Vector2(Median(steps.Select(v => Vector2.Dot(v, along))), Median(steps.Select(v => Vector2.Dot(v, across)))).magnitude / dt;
            }
            return 0f;
        }

        static float Median(IEnumerable<float> values)
        {
            var v = values.OrderBy(x => x).ToList();
            return v.Count % 2 == 1 ? v[v.Count / 2] : 0.5f * (v[v.Count / 2 - 1] + v[v.Count / 2]);
        }

        /// <summary>Where each foot comes down: it was clearly off the ground (3 tolerances above its lowest point) and
        /// is now down (within one). The gap between the two heights keeps a foot that hovers at the threshold from
        /// counting twice.</summary>
        static void Footsteps(Rig rig, Vector3[][] feet, SlotReport row)
        {
            var tol = Tolerance(rig);
            var times = new List<KeyValuePair<float, int>>();
            for (var f = 0; f < feet.Length; f++)
            {
                var n = feet[f].Length;
                var low = feet[f].Min(p => p.y);
                var start = Array.FindIndex(feet[f], p => p.y > low + 3f * tol);
                if (start < 0) continue;   // this foot never leaves the ground
                var up = true;
                for (var k = 1; k <= n; k++)
                {
                    var i = (start + k) % n;
                    var y = feet[f][i].y;
                    if (up && y <= low + tol) { up = false; times.Add(new KeyValuePair<float, int>((float)i / n, f)); }
                    else if (!up && y > low + 3f * tol) up = true;
                }
            }
            times.Sort((a, b) => a.Key.CompareTo(b.Key));
            row.footsteps = times.Select(t => t.Key).ToArray();
            row.footstepFeet = times.Select(t => t.Value).ToArray();
        }

        static float Travel(Rig rig, AnimationClip clip)
        {
            if (rig.hips == null || clip.length < 0.05f) return 0f;
            rig.Sample(clip, 0f);
            var a = rig.Hips;
            rig.Sample(clip, clip.length);
            var b = rig.Hips;
            return new Vector2(b.x - a.x, b.z - a.z).magnitude / clip.length;
        }

        static float Seam(Rig rig, AnimationClip clip)
        {
            if (clip.length < 0.05f) return 0f;
            rig.Sample(clip, 0f);
            var a = rig.feet.Select((_, i) => rig.Foot(i)).Append(rig.Hips).ToArray();
            rig.Sample(clip, clip.length);
            var b = rig.feet.Select((_, i) => rig.Foot(i)).Append(rig.Hips).ToArray();
            return a.Select((p, i) => Vector3.Distance(p, b[i])).Max();
        }
    }
}
