// Measures a character's clips on the model itself, so the Animator's numbers come from the clips, not from a table:
//   speed      a locomotion clip's ground speed in m/s. The clip is in place, so a foot that is on the ground slides
//              back under the body at the speed the body would travel: the median of that slide over every contact.
//              Its direction is the body's velocity (x right, y forward): a strafe's place in the 2D tree. A mirrored
//              slot is its clip's numbers with left and right swapped.
//   events     an attack's hit window and contact from the fastest hand or foot (HitStart and HitEnd where it passes
//              half its top speed, Contact at its farthest reach), its combo window (ComboOpen at HitEnd, ComboClose
//              at the profile's actionExit) when another attack follows it; the Contact of an interact or a pick-up
//              (the hand's farthest reach from the body, over the ground)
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
            /// <summary>Hands and feet (Humanoid), the ends that strike, reach and pick up.</summary>
            public readonly Transform[] ends = Array.Empty<Transform>();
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
                    ends = new[] { HumanBodyBones.LeftHand, HumanBodyBones.RightHand, HumanBodyBones.LeftFoot, HumanBodyBones.RightFoot }
                        .Select(animator.GetBoneTransform).Where(t => t != null).ToArray();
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
                        // each chain's top foot bone, then its ball or toe below it when it has one: the ball stays down
                        // while the heel lifts (the same rule as the Humanoid toes)
                        foreach (var top in named.Where(t => !named.Any(o => o != t && t.IsChildOf(o))))
                            found.Add(top.GetComponentsInChildren<Transform>(true).FirstOrDefault(t => t != top && Ball(t.name)) ?? top);
                    }
                    if (!string.IsNullOrEmpty(spec.generic.hips))
                        hips = all.FirstOrDefault(t => string.Equals(t.name, spec.generic.hips, StringComparison.OrdinalIgnoreCase));
                    foreach (var word in new[] { "hips", "pelvis", "body", "spine", "root" })   // the first word that names a bone
                        if (hips == null) hips = all.FirstOrDefault(t => t != go.transform && t.name.ToLowerInvariant().Contains(word) && t.GetComponent<Renderer>() == null);
                }
                feet = found.Where(t => t != null).Distinct().ToArray();
                height = CharacterImport.HeightOf(model);
            }

            static bool Ball(string name)
            {
                var n = name.ToLowerInvariant();
                return (n.Contains("ball") || n.Contains("toe")) && !n.Contains("leaf") && !n.Contains("end") && !n.Contains("nub");
            }

            public void Sample(AnimationClip clip, float t) => clip.SampleAnimation(go, t);
            public Vector3 Foot(int i) => go.transform.InverseTransformPoint(feet[i].position);
            public Vector3 Hips => hips != null ? go.transform.InverseTransformPoint(hips.position) : Vector3.zero;
            public Vector3 End(int i) => go.transform.InverseTransformPoint(ends[i].position);
            public void Dispose() => UnityEngine.Object.DestroyImmediate(go);
        }

        /// <summary>Fills each slot's report row from its clip.</summary>
        public static void Run(CharacterSpec spec, CharacterImport.Result imported, CharacterReport report)
        {
            using (var rig = new Rig(spec, imported.model, imported.avatar))
            {
                report.height = rig.height;
                report.feet = rig.feet.Select(f => f.name).ToArray();
                foreach (var s in spec.AllSlots())
                {
                    var moving = s.wire == "locomotion" || s.wire == "strafe";
                    var row = new SlotReport
                    {
                        id = s.id, variant = s.variant, wire = s.wire, clip = s.clip, source = s.source, mirror = s.mirror, layer = spec.LayerIndex(s.id),
                        state = moving ? "Locomotion" : s.wire == "crouch" ? "Crouch" : CharacterSpec.StateName(s.id),
                    };
                    (string.IsNullOrEmpty(s.variant) ? report.slots : report.overrides).Add(row);
                    if (!imported.clips.TryGetValue(CharacterSpec.ClipKey(s), out var played)) { row.note = "clip not found"; continue; }
                    row.length = played.length;
                    row.frameRate = played.frameRate;
                    // SampleAnimation does not mirror: a mirrored slot is measured on its clip as authored, then turned over
                    var clip = s.mirror && imported.unmirrored.TryGetValue(CharacterSpec.ClipKey(s), out var authored) ? authored : played;
                    if (clip.length < 0.02f) { row.note = "a pose (one frame)"; }
                    var feet = Feet(rig, clip);
                    row.travel = Travel(rig, clip);
                    if (s.loop) row.seam = Seam(rig, clip);
                    if (s.wire == "turn")
                    {
                        row.turnDegrees = TurnDegrees(clip) * (s.mirror ? -1f : 1f);
                        row.note = $"turns {row.turnDegrees:0} degrees by root rotation: the motor turns the body (CharacterAnimator.TakeTurn)";
                    }
                    if (moving || s.wire == "crouch")
                    {
                        if (s.id == "idle" || s.id == "crouch_idle") { row.speed = 0f; row.speedSource = "idle"; }
                        else
                        {
                            var measured = feet != null ? GroundVelocity(rig, feet, clip.length) : Vector2.zero;
                            // SampleAnimation plays a clip as its file faces; the Animator turns a clip imported with
                            // "body" orientation so that the body faces forward: measure it in the body's own frame
                            if (s.orientation != "original") measured = InBodyFrame(rig, clip, measured);
                            if (s.speed >= 0f)
                            {
                                row.speed = s.speed;
                                row.velocity = measured.sqrMagnitude > 1e-6f ? measured.normalized * s.speed : new Vector2(0f, s.speed);
                                row.speedSource = "declared";
                                row.note = measured.sqrMagnitude > 1e-6f ? $"declared; the feet measure {measured.magnitude:0.00}" : "declared";
                            }
                            else if (measured.sqrMagnitude > 1e-6f) { row.speed = measured.magnitude; row.velocity = measured; row.speedSource = "measured"; }
                            else { row.speed = -1f; row.speedSource = "none"; }
                            if (s.footsteps && feet != null) Footsteps(rig, feet, row);
                        }
                    }
                    if (s.mirror)
                    {
                        // the clip plays mirrored: left and right swap
                        row.velocity.x = -row.velocity.x;
                        row.footstepFeet = row.footstepFeet.Select(f => f < 2 ? 1 - f : f).ToArray();
                        row.note = (row.note + " mirrored").Trim();
                    }
                    Events(spec, s, rig, clip, row);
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

        /// <summary>The body's velocity over the ground of an in-place gait, m/s in the model's axes (x right, y forward):
        /// a planted foot rides the ground backward under the body, so the body goes the other way. Zero when no foot is
        /// down long enough.</summary>
        static Vector2 GroundVelocity(Rig rig, Vector3[][] feet, float length)
        {
            var g = GroundStep(rig, feet, length);
            return -g;
        }

        /// <summary>The velocity of the ground under an in-place gait: the median step of a foot between two frames at
        /// which it is down, along the way the feet travel and across it. Zero when no foot is down long enough.</summary>
        static Vector2 GroundStep(Rig rig, Vector3[][] feet, float length)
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
                if (mean.sqrMagnitude < 1e-12f) return Vector2.zero;
                var along = mean.normalized;
                var across = new Vector2(-along.y, along.x);
                return (along * Median(steps.Select(v => Vector2.Dot(v, along))) + across * Median(steps.Select(v => Vector2.Dot(v, across)))) / dt;
            }
            return Vector2.zero;
        }

        /// <summary>A Humanoid clip's root rotation from its first to its last frame, degrees of Unity yaw (positive =
        /// right): its RootQ curves. 0 when the clip has none.</summary>
        static float TurnDegrees(AnimationClip clip)
        {
            var c = new[] { "x", "y", "z", "w" }.Select(k => UnityEditor.AnimationUtility.GetEditorCurve(clip,
                UnityEditor.EditorCurveBinding.FloatCurve("", typeof(Animator), "RootQ." + k))).ToArray();
            if (c.Any(x => x == null)) return 0f;
            Quaternion At(float t) => new Quaternion(c[0].Evaluate(t), c[1].Evaluate(t), c[2].Evaluate(t), c[3].Evaluate(t));
            // the yaw summed in small steps, so a turn past 180 degrees is not folded back
            var total = 0f;
            var previous = At(0f);
            for (var i = 1; i <= 48; i++)
            {
                var q = At(clip.length * i / 48f);
                var f0 = previous * Vector3.forward;
                var f1 = q * Vector3.forward;
                total += Vector3.SignedAngle(new Vector3(f0.x, 0f, f0.z), new Vector3(f1.x, 0f, f1.z), Vector3.up);
                previous = q;
            }
            return total;
        }

        /// <summary>A model-space velocity turned into the frame of the body's mean facing over the clip (hips and
        /// shoulders, as Unity's body orientation): the frame the Animator plays a "body" clip in. Humanoid only.</summary>
        static Vector2 InBodyFrame(Rig rig, AnimationClip clip, Vector2 v)
        {
            var a = rig.go.GetComponent<Animator>();
            if (a == null || !a.isHuman) return v;
            var pairs = new[] { (HumanBodyBones.LeftUpperLeg, HumanBodyBones.RightUpperLeg), (HumanBodyBones.LeftUpperArm, HumanBodyBones.RightUpperArm) }
                .Select(p => (a.GetBoneTransform(p.Item1), a.GetBoneTransform(p.Item2))).Where(p => p.Item1 != null && p.Item2 != null).ToArray();
            if (pairs.Length == 0) return v;
            var right = Vector3.zero;
            for (var i = 0; i < 12; i++)
            {
                rig.Sample(clip, clip.length * i / 12f);
                foreach (var (l, r) in pairs) right += rig.go.transform.InverseTransformPoint(r.position) - rig.go.transform.InverseTransformPoint(l.position);
            }
            right.y = 0f;
            if (right.sqrMagnitude < 1e-8f) return v;
            var forward = Vector3.Cross(right.normalized, Vector3.up);
            var angle = Mathf.Atan2(forward.x, forward.z);
            float c = Mathf.Cos(angle), sn = Mathf.Sin(angle);
            return new Vector2(v.x * c - v.y * sn, v.y * c + v.x * sn);
        }

        /// <summary>The hit window, contact and combo window of an action, from the motion of the hands and feet
        /// (Humanoid). Nothing for other slots, a Generic rig, or a slot whose spec names its own events.</summary>
        static void Events(CharacterSpec spec, Slot s, Rig rig, AnimationClip clip, SlotReport row)
        {
            var attack = s.id.StartsWith("attack", StringComparison.Ordinal) || s.id == "melee";
            var reach = s.id == "interact" || s.id == "pickup";
            if ((!attack && !reach) || rig.ends.Length == 0 || rig.hips == null || clip.length < 0.1f) return;
            const int n = 60;
            var dt = clip.length / (n - 1);
            var p = new Vector3[rig.ends.Length, n];
            var q = new Vector3[rig.ends.Length, n];   // model space, not relative to the hips
            for (var i = 0; i < n; i++)
            {
                rig.Sample(clip, i * dt);
                var h = rig.Hips;
                for (var e = 0; e < rig.ends.Length; e++) { q[e, i] = rig.End(e); p[e, i] = q[e, i] - h; }
            }
            // the end that moves the most: its top speed
            int best = 0, peak = 1;
            float top = 0f;
            for (var e = 0; e < rig.ends.Length; e++)
                for (var i = 1; i < n; i++)
                {
                    var v = (p[e, i] - p[e, i - 1]).magnitude / dt;
                    if (v > top) { top = v; best = e; peak = i; }
                }
            float Speed(int i) => i <= 0 ? 0f : (p[best, i] - p[best, i - 1]).magnitude / dt;
            float At(int i) => Mathf.Clamp01((float)i / (n - 1));
            var list = new List<ClipEvent>();
            if (attack)
            {
                var start = peak;
                while (start > 1 && Speed(start - 1) >= 0.5f * top) start--;
                var end = peak;
                while (end < n - 1 && Speed(end + 1) >= 0.5f * top) end++;
                var contact = peak;
                for (var i = peak; i <= Mathf.Min(n - 1, end + 3); i++) if (p[best, i].magnitude > p[best, contact].magnitude) contact = i;
                list.Add(new ClipEvent { name = "HitStart", time = At(start - 1) });
                list.Add(new ClipEvent { name = "Contact", time = At(contact) });
                list.Add(new ClipEvent { name = "HitEnd", time = At(Mathf.Max(end, contact)) });
                // another attack on the same parameter follows this one: a combo window from the end of the hit
                var param = CharacterSpec.ParameterOf(s);
                var chain = spec.slots.Where(x => x.wire == s.wire && CharacterSpec.ParameterOf(x) == param && spec.LayerIndex(x.id) == spec.LayerIndex(s.id)).ToList();
                var k = chain.FindIndex(x => x.id == s.id);
                if (s.wire == "action" && k >= 0 && k < chain.Count - 1)
                {
                    list.Add(new ClipEvent { name = "ComboOpen", time = At(Mathf.Max(end, contact)) });
                    list.Add(new ClipEvent { name = "ComboClose", time = Mathf.Max(At(Mathf.Max(end, contact)) + 0.05f, spec.profile.actionExit) });
                }
            }
            else
            {
                // the hand that reaches out the most: the moment it is farthest from the body over the ground (model
                // space, across from the hips) is the contact, a button pressed or a thing taken. (Its farthest point
                // from where it starts comes later in a pick-up: the hand lifting the thing.)
                int at = 0;
                var far = -1f;
                for (var e = 0; e < Mathf.Min(2, rig.ends.Length); e++)
                    for (var i = 0; i < n; i++)
                    {
                        var d = new Vector2(p[e, i].x, p[e, i].z).magnitude - new Vector2(p[e, 0].x, p[e, 0].z).magnitude;
                        if (d > far) { far = d; at = i; }
                    }
                list.Add(new ClipEvent { name = "Contact", time = At(at) });
            }
            // the spec's own events win: a measured event of the same name is not put on the clip
            var own = new HashSet<string>(s.events.Select(e => e.name));
            row.measuredEvents = list.Where(e => !own.Contains(e.name)).ToList();
            row.note = (row.note + " " + string.Join(", ", list.Select(e => $"{e.name} {e.time:0.00}"))).Trim();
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
