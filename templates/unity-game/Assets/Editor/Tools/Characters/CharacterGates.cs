// The Unity gates of a character (skills/forge-characters/references/gates.md, "Unity gates"): numbered PASS / FAIL /
// SKIP rows with the value found and the threshold it is held to. One code path for every caller:
//   python3 <forge>/tools/characters.py add | build <game>     the pipeline builds, then runs these gates
//   python3 <forge>/tools/characters.py gate-unity <game> [--character <Name>] [--class hero|npc|crowd]
//   python3 Scripts/forge.py step --method __PROJECT__.EditorTools.Characters.CharacterGates.Run
// gate-unity changes nothing: it reads the model, the clips, the controller and the prefab as they are (after a hand
// edit, a merge, an upgrade) and writes Logs/characters/<Name>.gates.json. Environment: FORGE_CHARACTER (one spec),
// FORGE_GATE_CLASS (hero, npc, crowd; default hero), FORGE_GATE_PLATFORM (pc, mobile; default from Platform.json).
// The run exits 1 when a gate fails.
//
// What the Animator does is measured by stepping it in edit mode (Animator.Update at 60 frames a second) on an
// instance of the prefab:
//   C22 pops     every transition the controller defines is taken from its source state, the way a game takes it
//                (its conditions set, its exit time reached), and each bone's step during the blend is compared with
//                the bone's median step around it
//   C23 slide    the bridge (CharacterAnimator.Move) drives the 1D or 2D tree at each child's place and between
//                neighbours while the body moves at that velocity: a planted foot must stay where it landed
//   C30 moonwalk the bridge drives an attack (standing and moving), movement asked during it and a walk away, the
//                motor moving the body by what Move returns: no frame translates the body while its legs play anything
//                but locomotion, and no planted foot slides
//   C19a feet    each clip with footstep events is played through the Animator (its mirror applied): the foot an
//                event names must be the one that just came down
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;
using __PROJECT__.Characters;
using Debug = UnityEngine.Debug;

namespace __PROJECT__.EditorTools.Characters
{
    public static class CharacterGates
    {
        // --- thresholds ([P]: proposals, references/gates.md) ---------------------------------------------------------
        /// <summary>C22: a pop is a frame in which a blend moves a bone further than either state moves it alone by more
        /// than PopRatio times the bone's median step AND by more than PopCm (cm per 1/60 s on a 1.80 m body: 6 m/s).</summary>
        public const float PopRatio = 8f, PopCm = 10f;
        /// <summary>C21: the fastest a blend may carry a bone between two poses, m/s on a 1.80 m body (PopCm a frame): a
        /// transition lasts at least the poses' largest gap divided by it, and at least ShortestTransition.</summary>
        public const float BlendSpeed = PopCm * 0.6f;
        public const float ShortestTransition = 0.03f, LongestTransition = 0.3f;
        /// <summary>C22, an action entering its layer: Unity moves about 22 % of a bone's gap in the first frame of a
        /// 0.15 s blend out of Empty (jab, reload, shoot); a snap (0 to 0.03 s) moves 70 % or more.</summary>
        public const float EntryShare = 0.3f;

        /// <summary>C22: the median step's floor, cm per 1/60 s on a 1.80 m body (hips and head; hands and feet).</summary>
        public const float PopFloorBody = 0.2f, PopFloorEnds = 0.5f;
        /// <summary>C23: the planted feet must carry the body at the velocity the motor moves it: within this share of
        /// the speed and this many degrees, at a child's own place and between children (where a blend of two cadences
        /// is slower than either) ...</summary>
        public const float SlipAtChild = 0.15f, SlipBetween = 0.4f, HeadingAtChild = 20f, HeadingBetween = 25f;
        /// <summary>... a planted foot drifts at most this much more per contact than its clip does alone at its own speed
        /// (the clip's C9, cm), and a planted foot's lowest vertex stays within FootLiftCm of its rest-pose height.</summary>
        public const float SlideOverOwnCm = 0.5f, FootLiftCm = 1f;
        /// <summary>C23: a foot counts as planted while it is low and moves over the ground slower than this share of the
        /// body's speed (a swing foot passes the body; a slow crouch swing stays low).</summary>
        public const float PlantedSpeed = 0.2f;
        /// <summary>C16: neighbouring children's left feet land within this share of the cycle of the reference gait's.</summary>
        public const float LeadPhase = 0.1f;
        /// <summary>C16: adjacent children of a tree: the longer cycle is at most this many times the shorter.</summary>
        public const float CycleRatio = 2f;
        /// <summary>C27: the share of the body seen from eight sides that may be bare skin (a dressed body shows its face
        /// and hands; a bare base body is nearly all skin).</summary>
        public const float BareSkinShare = 0.35f;
        /// <summary>C28 ([P], cm and shares on a 1.80 m body, measured by char_dress.py over every clip played): a kept
        /// body edge comes through the cloth by at most PokeCm (a vertex that slipped out from under its cloth face is
        /// scored against the face it is nearest beside), a layer stays within FollowCm of where the body under it would
        /// carry it, at most InsideShare of the layers' vertices go inside the body (creases), no layer is thinner than
        /// ThickMm at rest, and cloth comes through cloth by at most LayersCm.</summary>
        public const float PokeCm = 1.0f, FollowCm = 1.5f, InsideShare = 0.03f, ThickMm = 1.0f, LayersCm = 2.0f;
        /// <summary>C32 ([P], measured by char_dress.py at dress time): the largest see-through hole in any of 13 views
        /// of the dressed body at rest (8 level, 5 from above; about 2.9 mm a pixel on a 1.80 m body), in pixels: about
        /// 1 cm across.</summary>
        public const int SeeThroughPx = 12;
        /// <summary>C29: each finger tip of a hand that holds a prop stays within this of the grip axis (a hand 11 cm from
        /// wrist to middle knuckle; scaled with the hand), and the prop goes into the body by at most PropInsideCm.</summary>
        public const float GripReachCm = 4.5f, PropInsideCm = 2.0f;
        /// <summary>C30: the body may travel faster than MoonwalkSpeed (m/s, 1.80 m body) only while its legs take at
        /// least LegsLocomotion of their pose from locomotion; a planted foot's contact slides at most MoonwalkSlideCm.</summary>
        public const float MoonwalkSpeed = 0.2f, LegsLocomotion = 0.9f, MoonwalkSlideCm = 3.0f;
        /// <summary>C24: skinned renderers and materials on the prefab.</summary>
        public const int MaxSkins = 3, MaxMaterials = 3;
        const float Dt = 1f / 60f;

        // C2, C3, C4: per platform, hero / npc / crowd (the Blender gates' budgets, gates.md)
        static readonly Dictionary<string, int[]> Triangles = new Dictionary<string, int[]> { ["pc"] = new[] { 60000, 25000, 8000 }, ["mobile"] = new[] { 15000, 5000, 1500 } };
        static readonly Dictionary<string, int[]> Bones = new Dictionary<string, int[]> { ["pc"] = new[] { 150, 150, 60 }, ["mobile"] = new[] { 50, 30, 15 } };

        public sealed class Options
        {
            public string cls = "hero", platform = "pc";
            int Index => cls == "crowd" ? 2 : cls == "npc" ? 1 : 0;
            public int Triangles => CharacterGates.Triangles[platform][Index];
            public int Bones => CharacterGates.Bones[platform][Index];
            public int Influences => platform == "mobile" && cls == "crowd" ? 2 : 4;

            /// <summary>The spec's class (FORGE_GATE_CLASS overrides it: gate-unity --class), the game's platform.</summary>
            public static Options For(CharacterSpec spec)
            {
                var o = new Options();
                var c = Environment.GetEnvironmentVariable("FORGE_GATE_CLASS");
                if (string.IsNullOrEmpty(c) && spec != null) c = spec.@class;
                if (c == "npc" || c == "crowd" || c == "hero") o.cls = c;
                var p = Environment.GetEnvironmentVariable("FORGE_GATE_PLATFORM");
                o.platform = p == "mobile" || p == "pc" ? p : File.Exists(Path.Combine(ForgeLog.ProjectRoot, "Platform.json")) ? "mobile" : "pc";
                return o;
            }
        }

        sealed class Stop : Exception { }

        // --- gate-unity: the gates on a character as it is ----------------------------------------------------------

        public static void Run()
        {
            AudioListener.volume = 0f;   // the strips and gates step clips: a hooked-up footstep must stay silent
            var only = Environment.GetEnvironmentVariable("FORGE_CHARACTER");
            var names = string.IsNullOrEmpty(only) ? CharacterSpec.Names() : new List<string> { only };
            if (names.Count == 0)
            {
                ForgeLog.Row("character.gates", "-", new Dictionary<string, object> { ["error"] = $"no spec in {CharacterSpec.Folder}: run characters.py add" }, status: "failed");
                EditorApplication.Exit(1);
                return;
            }
            var ok = true;
            foreach (var name in names) ok &= Check(name);
            if (!ok) EditorApplication.Exit(1);
        }

        /// <summary>Every gate on one character, changing nothing. True when none failed.</summary>
        public static bool Check(string name)
        {
            var options = new Options();
            var report = new CharacterReport { name = name };
            var errors = new List<string>();
            void Console(string message, string stack, LogType type)
            {
                if ((type == LogType.Error || type == LogType.Exception || type == LogType.Assert) && !message.StartsWith("[forge]", StringComparison.Ordinal))
                    errors.Add(message.Split('\n')[0]);
            }
            Application.logMessageReceived += Console;
            var clock = Stopwatch.StartNew();
            void Phase(string phase)
            {
                report.timings.Add(new Timing { phase = phase, seconds = (float)clock.Elapsed.TotalSeconds });
                clock.Restart();
            }
            try
            {
                var spec = CharacterSpec.Load(name);
                report.rig = spec.rig;
                options = Options.For(spec);
                var imported = CharacterImport.Load(spec, report);
                if (imported.model == null) throw new Exception($"{spec.model} is not imported as a model");
                if (!Front(spec, imported, report)) throw new Stop();
                Phase("load, avatar, import log");
                CharacterMeasure.Run(spec, imported, report);
                Phase("measure the clips on this body");
                CharacterAnimatorBuilder.Verify(spec, imported, report);
                Phase("controller and prefab read back");
                All(spec, imported, report, options, Phase);
            }
            catch (Stop) { }
            catch (Exception e)
            {
                report.Check("gates", false, e.Message);
                Debug.LogException(e);
            }
            finally
            {
                Application.logMessageReceived -= Console;
            }
            errors = errors.Where(e => !report.checks.Any(c => !c.ok && (e.Contains(c.detail) || c.detail.Contains(e)))).ToList();
            report.Check("console", errors.Count == 0, errors.Count == 0 ? "no errors logged" : $"{errors.Count} error(s): {string.Join(" | ", errors.Take(4))}");
            report.Save("gates");
            var failed = report.checks.Where(c => !c.ok).ToList();
            ForgeLog.Row("character.gates", name, new Dictionary<string, object>
            {
                ["class"] = options.cls, ["platform"] = options.platform,
                ["passed"] = report.checks.Count(c => c.ok && !c.skipped), ["failed"] = failed.Count, ["skipped"] = report.checks.Count(c => c.skipped),
            }, status: failed.Count == 0 ? "ok" : "failed");
            foreach (var c in failed) ForgeLog.Row("character.gate", $"{name} {c.id} {c.name}".Replace("  ", " "), new Dictionary<string, object> { ["value"] = c.value, ["detail"] = c.detail }, status: "failed");
            return failed.Count == 0;
        }

        /// <summary>What every run checks first, build or gate: the avatar (C17a, C17b), the import log of each file
        /// (C17c), and a clip for every slot. False when the avatar is broken: nothing after it can work.</summary>
        public static bool Front(CharacterSpec spec, CharacterImport.Result imported, CharacterReport report)
        {
            Avatar(spec, imported, report);
            // a Humanoid clip file needs its own valid avatar, or its clips are not Humanoid motion
            foreach (var path in spec.AllSources().Where(f => f != spec.model && spec.Humanoid))
            {
                var avatar = AssetDatabase.LoadAllAssetsAtPath(path).OfType<Avatar>().FirstOrDefault();
                if (avatar == null || !avatar.isValid || !avatar.isHuman)
                    report.Fixed("C17a", $"avatar {Path.GetFileName(path)}", false, "not a valid Humanoid", "every clip file a valid Humanoid avatar",
                        "Unity could not map this clip file's skeleton to a Humanoid: its clips cannot be retargeted");
            }
            var played = spec.AllSlots().Select(CharacterSpec.ImportedName).ToList();
            foreach (var path in new[] { spec.model }.Concat(spec.AllSources()).Distinct()) CharacterImport.ImportLog(path, report, played);
            // nothing after a broken rig can work: stop with that failure, not with ten that follow from it
            if (report.checks.Any(c => !c.ok && c.name.StartsWith("avatar", StringComparison.Ordinal))) return false;
            var missing = spec.slots.Where(s => !imported.clips.ContainsKey(s.id)).Select(s => $"{s.id} ({s.clip})").ToList();
            report.Check("clips", missing.Count == 0, missing.Count == 0 ? $"{spec.slots.Length} of {spec.slots.Length} slots have their clip" + (spec.overrides.Count > 0 ? $" (and {imported.clips.Count - spec.slots.Length} override clips)" : "") : $"no clip for {string.Join(", ", missing)}");
            return true;
        }

        // --- C17a, C17b: the avatar ---------------------------------------------------------------------------------

        static readonly (HumanBodyBones left, HumanBodyBones right)[] Sides =
        {
            (HumanBodyBones.LeftUpperLeg, HumanBodyBones.RightUpperLeg), (HumanBodyBones.LeftLowerLeg, HumanBodyBones.RightLowerLeg),
            (HumanBodyBones.LeftFoot, HumanBodyBones.RightFoot), (HumanBodyBones.LeftUpperArm, HumanBodyBones.RightUpperArm),
            (HumanBodyBones.LeftLowerArm, HumanBodyBones.RightLowerArm), (HumanBodyBones.LeftHand, HumanBodyBones.RightHand),
        };

        static void Avatar(CharacterSpec spec, CharacterImport.Result imported, CharacterReport report)
        {
            var avatar = imported.avatar;
            report.avatarValid = avatar != null && avatar.isValid && (!spec.Humanoid || avatar.isHuman);
            if (!spec.Humanoid)
            {
                report.Fixed("C17a", "avatar", report.avatarValid, report.avatarValid ? "valid Generic" : "no valid avatar", "a valid avatar",
                    report.avatarValid ? "" : "no valid avatar on the model");
                report.Skip("C17b", "avatar sides", "a Generic rig has no left and right for Unity");
                return;
            }
            if (!report.avatarValid)
            {
                report.Fixed("C17a", "avatar", false, "not a valid Humanoid", $"valid, {HumanTrait.RequiredBoneCount} required human bones",
                    "Unity could not map this skeleton to a Humanoid (it needs 15 human bones): set \"rig\": \"generic\", or fix the bone names");
                return;
            }
            var go = UnityEngine.Object.Instantiate(imported.model);
            try
            {
                go.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
                var animator = go.GetComponent<Animator>() ?? go.AddComponent<Animator>();
                if (animator.avatar == null) animator.avatar = avatar;
                var required = Enumerable.Range(0, HumanTrait.BoneCount).Where(HumanTrait.RequiredBone).Select(i => (HumanBodyBones)i).ToList();
                var lost = required.Where(b => animator.GetBoneTransform(b) == null).ToList();
                report.Fixed("C17a", "avatar", lost.Count == 0, $"{required.Count - lost.Count} of {required.Count} required bones",
                    $"valid Humanoid, all {required.Count} required human bones mapped",
                    lost.Count == 0 ? "a valid Humanoid avatar" : $"not mapped: {string.Join(", ", lost)}");
                // left and right: the character's right, from where its feet point (the toes ahead of the ankles), not
                // from the bones' names, which are what is in question
                var fwd = Vector3.zero;
                foreach (var (foot, toes) in new[] { (HumanBodyBones.LeftFoot, HumanBodyBones.LeftToes), (HumanBodyBones.RightFoot, HumanBodyBones.RightToes) })
                {
                    var f = animator.GetBoneTransform(foot);
                    var t = animator.GetBoneTransform(toes);
                    if (f != null && t != null) fwd += Vector3.ProjectOnPlane(t.position - f.position, Vector3.up);
                }
                var basis = "the toes";
                if (fwd.sqrMagnitude < 1e-6f)
                {
                    // no toes: the way the knees bend (a knee sits ahead of the line from hip to ankle)
                    foreach (var (hip, knee, ankle) in new[] { (HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot),
                                 (HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot) })
                    {
                        Transform h = animator.GetBoneTransform(hip), k = animator.GetBoneTransform(knee), a = animator.GetBoneTransform(ankle);
                        if (h == null || k == null || a == null) continue;
                        var line = a.position - h.position;
                        var on = h.position + Vector3.Project(k.position - h.position, line);
                        fwd += Vector3.ProjectOnPlane(k.position - on, Vector3.up);
                    }
                    basis = "the knees' bend (no toe bones)";
                }
                if (fwd.sqrMagnitude < 1e-8f) { fwd = Vector3.forward; basis = "+Z (no toe bones, straight knees)"; }
                var right = Vector3.Cross(Vector3.up, fwd.normalized);
                var swapped = Sides.Where(p =>
                {
                    var l = animator.GetBoneTransform(p.left);
                    var r = animator.GetBoneTransform(p.right);
                    return l != null && r != null && Vector3.Dot(r.position - l.position, right) <= 0f;
                }).Select(p => p.left.ToString().Replace("Left", "")).ToList();
                report.Fixed("C17b", "avatar sides", swapped.Count == 0, swapped.Count == 0 ? "left on the left" : $"{swapped.Count} pair(s) swapped",
                    "every Left bone on the character's left", swapped.Count == 0 ? $"the character's front from {basis}"
                    : $"swapped: {string.Join(", ", swapped)} (front from {basis}): the avatar maps a left bone to a right one; fix the bone names or the mapping");
            }
            finally { UnityEngine.Object.DestroyImmediate(go); }
        }

        // --- the rest of the gates --------------------------------------------------------------------------------

        /// <summary>The gates after the controller and prefab exist: run by the pipeline after its checks, and by
        /// gate-unity. Instances it makes are destroyed; it saves nothing.</summary>
        public static void All(CharacterSpec spec, CharacterImport.Result imported, CharacterReport report, Options options, Action<string> phase)
        {
            ImportSettings(spec, report);
            Sync(spec, report);
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(spec.PrefabPath);
            var ctl = AssetDatabase.LoadAssetAtPath<AnimatorController>(spec.ControllerPath);
            if (prefab == null || ctl == null)
            {
                foreach (var id in new[] { "C2", "C3", "C4", "C19a", "C19b", "C22", "C23", "C24", "C27", "C28", "C29", "C30", "C32", "C32a" }) report.Skip(id, "-", $"no {(prefab == null ? spec.PrefabPath : spec.ControllerPath)}");
                stepped.Clear();
                if (ctl != null) Lint(ctl, 1f, report);
                return;
            }
            Budgets(prefab, report, options);
            Receivers(spec, imported, prefab, ctl, report);
            phase?.Invoke("gates: import settings, budgets, receivers");
            Coverage(spec, prefab, report);
            Deformation(spec, report);
            SeeThrough(spec, prefab, report);
            Held(spec, imported, prefab, report);
            phase?.Invoke("gates: outfit coverage, outfit deformation, held props");
            using (var body = new Body(spec, prefab, report))
            {
                if (body.animator == null || body.animator.runtimeAnimatorController == null)
                {
                    foreach (var id in new[] { "C19a", "C22", "C23", "C30" }) report.Skip(id, "-", "the prefab has no Animator with a controller (see the prefab check)");
                    stepped.Clear();
                    Lint(ctl, 1f, report);
                    return;
                }
                Feet(spec, imported, body, report);
                phase?.Invoke("gates: footsteps through the Animator");
                stepped.Clear();
                Pops(ctl, body, report);
                Lint(ctl, body.size, report);
                phase?.Invoke("gates: transition pops (every transition stepped), controller lint");
                Slide(ctl, body, report);
                phase?.Invoke("gates: foot slide while the bridge drives the trees");
                Moonwalk(spec, body, report);
                phase?.Invoke("gates: no moonwalk (an action, movement asked during it, a walk away)");
            }
        }

        // --- C18: import settings -------------------------------------------------------------------------------------

        /// <summary>Whether a slot of this wire loops (true), plays once (false), or either (null).</summary>
        static bool? Loops(string wire)
        {
            switch (wire)
            {
                case "locomotion": case "strafe": case "crouch": case "jump_air": case "hold": return true;
                case "trigger": case "action": case "death": case "turn": case "jump_start": case "jump_land": return false;
                default: return null;
            }
        }

        static void ImportSettings(CharacterSpec spec, CharacterReport report)
        {
            var wrong = spec.slots.Where(s => Loops(s.wire).HasValue && s.loop != Loops(s.wire).Value)
                .Select(s => $"spec {s.id}: loop {s.loop.ToString().ToLowerInvariant()}, a {s.wire} slot {(Loops(s.wire).Value ? "loops" : "plays once")}").ToList();
            var drift = CharacterImport.Drift(spec, report);
            var all = wrong.Concat(drift).ToList();
            report.Fixed("C18", "import settings", all.Count == 0, all.Count == 0 ? "as built" : $"{all.Count} difference(s)",
                "each clip's loop, mirror, root and range as its slot's class and the spec ask",
                all.Count == 0 ? "" : string.Join("; ", all.Take(6)) + (all.Count > 6 ? $" and {all.Count - 6} more" : "") + (drift.Count > 0 ? ". Run build to set them again (a hand edit of a .meta is lost there too)" : ". Fix the slot in the spec, then build"));
        }

        // --- C16: sync of the tree's children -----------------------------------------------------------------------

        /// <summary>Pairs of moving children that blend with each other: 1D, consecutive speeds; 2D, the same direction
        /// at consecutive speeds, or the same gait (speeds within 25 %) at consecutive angles.</summary>
        static List<(SlotReport a, SlotReport b)> Neighbours(List<SlotReport> rows, bool twoD)
        {
            var pairs = new List<(SlotReport, SlotReport)>();
            var moving = rows.Where(r => r.speed > 0f).ToList();
            if (!twoD)
            {
                var o = moving.OrderBy(r => r.speed).ToList();
                for (var i = 1; i < o.Count; i++) pairs.Add((o[i - 1], o[i]));
                return pairs;
            }
            Vector2 V(SlotReport r) => r.velocity.sqrMagnitude > 1e-6f ? r.velocity : new Vector2(0f, r.speed);
            float Angle(SlotReport r) => Mathf.Atan2(V(r).x, V(r).y) * Mathf.Rad2Deg;
            foreach (var ray in moving.GroupBy(r => Mathf.RoundToInt(Angle(r) / 10f)))
            {
                var o = ray.OrderBy(r => r.speed).ToList();
                for (var i = 1; i < o.Count; i++) pairs.Add((o[i - 1], o[i]));
            }
            var rings = new List<List<SlotReport>>();
            foreach (var r in moving.OrderBy(r => r.speed))
            {
                var ring = rings.FirstOrDefault(g => r.speed <= g[0].speed * 1.25f);
                if (ring == null) rings.Add(ring = new List<SlotReport>());
                ring.Add(r);
            }
            foreach (var ring in rings.Where(g => g.Count > 1))
            {
                var o = ring.OrderBy(Angle).ToList();
                for (var i = 0; i < o.Count; i++)
                {
                    var next = o[(i + 1) % o.Count];
                    if (next != o[i] && !(o.Count == 2 && i == 1)) pairs.Add((o[i], next));
                }
            }
            return pairs;
        }

        static bool TwoD(CharacterReport report) => report.slots.Any(r => r.wire == "strafe" && r.speed > 0f);

        static void Sync(CharacterSpec spec, CharacterReport report)
        {
            var rows = report.slots.Where(r => (r.wire == "locomotion" || r.wire == "strafe") && r.length > 0.05f).ToList();
            var pairs = Neighbours(rows, TwoD(report));
            if (pairs.Count == 0) { report.Skip("C16", "cycle sync", "fewer than two moving clips in the tree"); return; }
            var ratios = pairs.Select(p => (p.a, p.b, ratio: Mathf.Max(p.a.length, p.b.length) / Mathf.Min(p.a.length, p.b.length))).OrderByDescending(x => x.ratio).ToList();
            var bad = ratios.Where(x => x.ratio > CycleRatio).ToList();
            // the same foot leads: at the tree's time 0 every child is at the same moment of its stride, its left foot
            // landing where the reference gait's does (the builder's cycle offsets)
            float Left(SlotReport r)
            {
                for (var i = 0; i < r.footsteps.Length; i++) if (r.footstepFeet[i] == 0) return r.footsteps[i];
                return -1f;
            }
            var reference = CharacterAnimatorBuilder.ReferenceGait(report);
            var lead = new List<(SlotReport row, float off)>();
            if (reference != null && Left(reference) >= 0f)
                foreach (var r in rows.Where(r => r.speed > 0f && r != reference && Left(r) >= 0f))
                {
                    var d = Mathf.Repeat(Left(r) - r.cycleOffset - Left(reference) + 0.5f, 1f) - 0.5f;
                    lead.Add((r, Mathf.Abs(d)));
                }
            var late = lead.Where(x => x.off > LeadPhase).ToList();
            var worstLead = lead.OrderByDescending(x => x.off).FirstOrDefault();
            report.Gate("C16", "cycle sync", bad.Count == 0 && late.Count == 0,
                $"cycles: largest {ratios[0].ratio:0.00}x ({ratios[0].a.id} {ratios[0].a.length:0.00} s, {ratios[0].b.id} {ratios[0].b.length:0.00} s); " +
                (worstLead.row != null ? $"left feet land within {worstLead.off:0.00} of a cycle of {reference.id}'s" : "no footsteps to align"),
                $"neighbouring children: cycle lengths within {CycleRatio:0.#}x; every child's left foot lands within {LeadPhase:0.##} of a cycle of the reference gait's",
                (bad.Count == 0 ? $"{pairs.Count} neighbouring pairs" : $"{string.Join(", ", bad.Select(x => $"{x.a.id}/{x.b.id} {x.ratio:0.00}x"))}: a blend of these stretches one cycle to the other's length; cut a loop of another length, or a clip between them") +
                (late.Count == 0 ? "" : $". Out of step: {string.Join(", ", late.Select(x => $"{x.row.id} {x.off:0.00}"))}: run build (it sets each child's cycle offset)"));
        }

        // --- C2, C3, C4, C24: what the prefab costs ------------------------------------------------------------------

        static void Budgets(GameObject prefab, CharacterReport report, Options o)
        {
            var skins = prefab.GetComponentsInChildren<SkinnedMeshRenderer>(true)
                .Where(r => r.sharedMesh != null && !System.Text.RegularExpressions.Regex.IsMatch(r.name, "_LOD[1-9]")).ToList();
            var tris = 0L;
            var bones = new HashSet<Transform>();
            int most = 0, unweighted = 0;
            foreach (var r in skins)
            {
                var mesh = r.sharedMesh;
                for (var i = 0; i < mesh.subMeshCount; i++)
                    if (mesh.GetTopology(i) == MeshTopology.Triangles) tris += mesh.GetIndexCount(i) / 3;
                var perVertex = mesh.GetBonesPerVertex();
                var weights = mesh.GetAllBoneWeights();
                var at = 0;
                for (var v = 0; v < perVertex.Length; v++)
                {
                    int n = perVertex[v], held = 0;
                    for (var k = 0; k < n; k++)
                    {
                        var w = weights[at + k];
                        if (w.weight <= 0f) continue;
                        held++;
                        if (w.boneIndex >= 0 && w.boneIndex < r.bones.Length && r.bones[w.boneIndex] != null) bones.Add(r.bones[w.boneIndex]);
                    }
                    at += n;
                    most = Mathf.Max(most, held);
                    if (held == 0) unweighted++;
                }
            }
            var props = prefab.GetComponentsInChildren<MeshFilter>(true).Where(f => f.sharedMesh != null).ToList();
            var heldTris = 0L;
            foreach (var f in props)
                for (var i = 0; i < f.sharedMesh.subMeshCount; i++)
                    if (f.sharedMesh.GetTopology(i) == MeshTopology.Triangles) heldTris += f.sharedMesh.GetIndexCount(i) / 3;
            tris += heldTris;
            var tag = $"{o.platform} {o.cls}";
            var lighter = o.platform == "mobile" ? "on a mobile game `characters.py add` builds a lighter copy of a pack's body in Blender (decimated, finger bones merged into the hands; --class sets its budget)"
                : "a lower-poly body (`add --character`), or LODs (meshes named _LOD1 ...)";
            report.Gate("C2", "triangles", tris <= o.Triangles, $"{tris}", $"<= {o.Triangles} ({tag})",
                tris <= o.Triangles ? $"{skins.Count} skinned mesh(es), LOD0" + (heldTris > 0 ? $", held props {heldTris}" : "") : $"{skins.Count} skinned mesh(es), LOD0: too many for a {tag}. Fix: {lighter}; or the spec's \"class\" if this is not a {o.cls}");
            report.Gate("C3", "bones", bones.Count <= o.Bones, $"{bones.Count} bones hold weight", $"<= {o.Bones} ({tag})",
                bones.Count <= o.Bones ? "" : $"Fix: merge the finger bones into the hands ({lighter}), or a rig with fewer bones");
            var quality = QualitySettings.skinWeights;
            report.Gate("C4", "influences", most <= o.Influences && unweighted == 0, $"up to {most} per vertex, {unweighted} unweighted",
                $"<= {o.Influences} per vertex ({tag}), 0 unweighted", $"the quality setting plays {quality}" + (most <= o.Influences && unweighted == 0 ? ""
                : $". Fix: limit each vertex to {o.Influences} weights and weight every vertex (Blender: Limit Total, then Normalize All)"));
            var materials = skins.SelectMany(r => r.sharedMaterials).Where(m => m != null).Distinct().Count();
            var fits = skins.Count >= 1 && skins.Count <= MaxSkins && materials <= MaxMaterials;
            report.Gate("C24", "renderers", fits, $"{skins.Count} skinned renderer(s), {materials} material(s)",
                $"1 to {MaxSkins} skinned renderers, <= {MaxMaterials} materials", string.Join(", ", skins.Select(r => r.name))
                + (fits ? "" : ". Fix: join the meshes and their materials in Blender (one atlas), or a body made as one mesh"));
        }

        // --- C27, C28, C29: the outfit and what the hands hold -----------------------------------------------------

        /// <summary>C27: no bare base body. The prefab in its idle pose is seen from eight sides by a grid of rays; the
        /// share of the hits that land on a skin material (the spec's outfit record names them) must stay under
        /// BareSkinShare, and a pack's body must wear an outfit.</summary>
        static void Coverage(CharacterSpec spec, GameObject prefab, CharacterReport report)
        {
            var o = spec.outfit;
            if (o == null) { report.Skip("C27", "dressed", "no outfit record in the spec: a model the game made itself (or a spec from before outfits)"); return; }
            const int Layer = 31;
            var go = (GameObject)PrefabUtility.InstantiatePrefab(prefab);
            PrefabUtility.UnpackPrefabInstance(go, PrefabUnpackMode.Completely, InteractionMode.AutomatedAction);   // the gear moves props
            var made = new List<UnityEngine.Object> { go };
            try
            {
                go.transform.SetPositionAndRotation(new Vector3(0f, -1000f, 0f), Quaternion.identity);   // away from anything in the scene
                var animator = go.GetComponentInChildren<Animator>();
                if (animator != null && animator.runtimeAnimatorController != null)
                {
                    animator.cullingMode = AnimatorCullingMode.AlwaysAnimate;
                    animator.Rebind();
                    animator.Update(0f);
                    for (var i = 0; i < 30; i++) animator.Update(1f / 30f);
                    go.GetComponentInChildren<CharacterGear>()?.Sync(1f);
                }
                var skin = new Dictionary<Collider, bool>();
                var box = new Bounds();
                var first = true;
                void Add(Mesh mesh, Transform at, Material[] mats)
                {
                    for (var sub = 0; sub < mesh.subMeshCount; sub++)
                    {
                        var part = new Mesh { indexFormat = UnityEngine.Rendering.IndexFormat.UInt32, vertices = mesh.vertices };
                        part.SetTriangles(mesh.GetTriangles(sub), 0);
                        made.Add(part);
                        var holder = new GameObject("C27") { layer = Layer };
                        made.Add(holder);
                        holder.transform.SetPositionAndRotation(at.position, at.rotation);
                        holder.transform.localScale = at == null ? Vector3.one : Vector3.one;
                        var mc = holder.AddComponent<MeshCollider>();
                        mc.sharedMesh = part;
                        var name = sub < mats.Length && mats[sub] != null ? mats[sub].name : "";
                        skin[mc] = o.skinMaterials.Any(x => x == "*" || name.IndexOf(x, StringComparison.OrdinalIgnoreCase) >= 0);
                        if (first) { box = mc.bounds; first = false; } else box.Encapsulate(mc.bounds);
                    }
                }
                foreach (var r in go.GetComponentsInChildren<SkinnedMeshRenderer>())
                {
                    var baked = new Mesh { indexFormat = UnityEngine.Rendering.IndexFormat.UInt32 };
                    r.BakeMesh(baked, true);
                    made.Add(baked);
                    Add(baked, r.transform, r.sharedMaterials);
                }
                foreach (var f in go.GetComponentsInChildren<MeshFilter>())
                    if (f.sharedMesh != null && f.GetComponent<MeshRenderer>() != null)
                    {
                        var copy = UnityEngine.Object.Instantiate(f.sharedMesh);
                        var v = copy.vertices;
                        for (var i = 0; i < v.Length; i++) v[i] = Vector3.Scale(v[i], f.transform.lossyScale);
                        copy.vertices = v;
                        made.Add(copy);
                        Add(copy, f.transform, f.GetComponent<MeshRenderer>().sharedMaterials);
                    }
                Physics.SyncTransforms();
                int hits = 0, bare = 0;
                var radius = box.extents.magnitude;
                const int Grid = 64;
                for (var view = 0; view < 8; view++)
                {
                    var look = Quaternion.Euler(12f, view * 45f, 0f);
                    var dir = look * Vector3.forward;
                    var right = look * Vector3.right;
                    var up = look * Vector3.up;
                    for (var gy = 0; gy < Grid * 2; gy++)
                        for (var gx = 0; gx < Grid; gx++)
                        {
                            var from = box.center - dir * radius * 2f + right * ((gx + 0.5f) / Grid - 0.5f) * 2f * radius * 0.6f
                                       + up * ((gy + 0.5f) / (Grid * 2) - 0.5f) * 2f * radius;
                            var all = Physics.RaycastAll(from, dir, radius * 4f, 1 << Layer);
                            var best = all.Where(h => skin.ContainsKey(h.collider)).OrderBy(h => h.distance).FirstOrDefault();
                            if (best.collider == null) continue;
                            hits++;
                            if (skin[best.collider]) bare++;
                        }
                }
                var share = hits > 0 ? (float)bare / hits : 1f;
                var none = o.preset == "none";
                report.Gate("C27", "dressed", !none && share <= BareSkinShare,
                    $"{share * 100f:0} % of the body seen from 8 sides is bare skin" + (none ? " (outfit: none)" : $" (outfit: {o.preset})"),
                    $"<= {BareSkinShare * 100f:0} %, and a pack's base body wears an outfit",
                    none ? "the bare base body reads as a mannequin. Fix: characters.py add <game> --force (it dresses the body from the art style), or --outfit <theme>"
                    : share <= BareSkinShare ? $"{hits} rays hit; skin materials: {string.Join(", ", o.skinMaterials)}"
                    : "Fix: a fuller outfit (characters.py add --outfit <theme>), or restyle covers nothing: the outfit must cover the body");
            }
            finally
            {
                foreach (var x in made) if (x != null) UnityEngine.Object.DestroyImmediate(x);
            }
        }

        /// <summary>C28: the outfit deforms cleanly. char_dress.py posed the whole body beside the outfit in every clip
        /// the slots play (linear blend skinning, as Unity plays it) and recorded each measure; the limits are here.</summary>
        static void Deformation(CharacterSpec spec, CharacterReport report)
        {
            var o = spec.outfit;
            if (o == null || o.preset == "none") { report.Skip("C28", "outfit deforms", o == null ? "no outfit record" : "no outfit"); return; }
            if (o.pokeWorstCm < 0f || o.followCm < 0f)
            {
                report.Gate("C28", "outfit deforms", false, "not checked", "char_dress.py's check on every clip played",
                    "the dress step did not run its check (or ran an older one). Fix: characters.py add <game> --force with Blender installed");
                return;
            }
            var played = spec.AllSlots().Select(x => x.clip).Distinct(StringComparer.OrdinalIgnoreCase).ToList();
            var missing = played.Where(c => !o.pokeClips.Contains(c, StringComparer.OrdinalIgnoreCase)).ToList();
            var bad = new List<string>();
            if (o.pokeWorstCm > PokeCm) bad.Add($"body through cloth {o.pokeWorstCm:0.00} cm");
            if (o.followCm > FollowCm) bad.Add($"a layer leaves the body under it by {o.followCm:0.00} cm (weights that do not follow the body)");
            if (o.insideShare > InsideShare) bad.Add($"{o.insideShare * 100f:0.00} % of the layers inside the body");
            if (o.thickMm < ThickMm) bad.Add($"a layer {o.thickMm:0.00} mm off the body at rest");
            if (o.pokeLayersCm > LayersCm) bad.Add($"cloth through cloth {o.pokeLayersCm:0.00} cm");
            var ok = bad.Count == 0 && missing.Count == 0;
            report.Gate("C28", "outfit deforms", ok,
                $"body through cloth {o.pokeWorstCm:0.00} cm" + (o.pokeRegions.Length > 0 ? $" ({string.Join(", ", o.pokeRegions)})" : "")
                + $" (edge slipped out {o.pokeLost * 100f:0.0} %, scored), follows its body to {o.followCm:0.00} cm, {o.insideShare * 100f:0.0} % inside the body, "
                + $"thinnest {o.thickMm:0.00} mm, cloth through cloth {o.pokeLayersCm:0.00} cm; {o.pokeClips.Length} clips",
                $"<= {PokeCm} cm, <= {FollowCm} cm, <= {InsideShare * 100f:0} %, >= {ThickMm} mm, <= {LayersCm} cm; every clip played checked",
                missing.Count > 0 ? $"not checked on {string.Join(", ", missing)} (a slot's clip changed after the dress step). Fix: characters.py add <game> --force"
                : ok ? "char_dress.py: the whole body posed beside the outfit in every clip played"
                : $"{string.Join("; ", bad)}. Fix: another cut (characters.py add --outfit <theme>), or the layer's weights and offset in char_dress.py");
        }

        /// <summary>C32: no camera sees straight through the dressed body. char_dress.py rendered it at rest over a key
        /// colour from 8 level views and 5 from above, two-sided as the outfit is drawn here, and recorded the largest
        /// hole where the whole body stands (a strip of deleted body under a gap). The outfit's materials must draw both
        /// faces (_Cull 0): one-sided, every open hem shows the background too. C32a (fixed): Unity discarded no polygon
        /// of the model on import (a bent quad it finds self-intersecting leaves a hole).</summary>
        static void SeeThrough(CharacterSpec spec, GameObject prefab, CharacterReport report)
        {
            var o = spec.outfit;
            var oneSided = new List<string>();
            foreach (var r in prefab.GetComponentsInChildren<Renderer>(true))
                foreach (var m in r.sharedMaterials)
                    if (m != null && (m.name.Contains("Outfit") || m.name.Contains("Garment")) && m.HasProperty("_Cull") && m.GetFloat("_Cull") != 0f)
                        oneSided.Add(m.name);
            if (o == null || o.preset == "none") { report.Skip("C32", "see-through", o == null ? "no outfit record" : "no outfit"); }
            else if (o.seeThroughPx < 0 || !o.seeThroughTwoSided)
                report.Gate("C32", "see-through", false, "not checked", "char_dress.py's see-through render, two-sided",
                    "the dress step did not run it (or an older one-sided count). Fix: characters.py add <game> --force with Blender installed");
            else
            {
                var ok = o.seeThroughPx <= SeeThroughPx && oneSided.Count == 0;
                report.Gate("C32", "see-through", ok,
                    $"largest hole {o.seeThroughPx} px ({o.seeThroughView}), {o.seeThroughPixels} px in all 13 views; one-sided it would be {o.seeThroughOneSidedPx} px",
                    $"<= {SeeThroughPx} px in every view (about 1 cm), the outfit two-sided",
                    (oneSided.Count > 0 ? $"one-sided outfit material(s) {string.Join(", ", oneSided.Distinct())}: set _Cull 0 (characters.py's restyle row does). " : "")
                    + (o.seeThroughPx <= SeeThroughPx ? "" : "a camera sees the background straight through the outfit: a strip of body deleted under a gap. ")
                    + $"Sheet (holes in magenta): Logs/characters/{spec.name}_seethrough.png");
            }
            // C32a: a polygon Unity discards on import is a hole in every view
            var log = AssetImporter.GetImportLog(spec.model);
            var dropped = new List<string>();
            if (log != null && log.logEntries != null)
                foreach (var e in log.logEntries)
                {
                    var m = e.message.Split('\n')[0];
                    if (m.IndexOf("discarded", StringComparison.OrdinalIgnoreCase) >= 0 || m.IndexOf("self-intersecting", StringComparison.OrdinalIgnoreCase) >= 0)
                        dropped.Add(m);
                }
            report.Fixed("C32a", "no polygon discarded", dropped.Count == 0, dropped.Count == 0 ? "none" : $"{dropped.Count} discarded",
                "0 polygons Unity discards on import", dropped.Count == 0 ? $"{Path.GetFileName(spec.model)}: Unity kept every polygon"
                : $"{string.Join(" | ", dropped.Take(3))}. Fix: write the mesh in triangles (char_dress.py does), or mend the polygon");
        }

        /// <summary>C29: each held prop sits on its socket (a hand, or its holster) under the right bone (fixed). Through
        /// every slot's clip, sampled with the prop in the hand and the grip applied: each finger tip closes round the
        /// grip axis, and the prop does not go into the body ([P]). A body with finger bones must have a grip pose.</summary>
        static void Held(CharacterSpec spec, CharacterImport.Result imported, GameObject prefab, CharacterReport report)
        {
            if (spec.props.Length == 0) { report.Skip("C29", "held props", "empty hands (the attack is unarmed)"); return; }
            var go = (GameObject)PrefabUtility.InstantiatePrefab(prefab);
            PrefabUtility.UnpackPrefabInstance(go, PrefabUnpackMode.Completely, InteractionMode.AutomatedAction);   // the gear moves props
            try
            {
                var animator = go.GetComponentInChildren<Animator>();
                var gear = go.GetComponentInChildren<CharacterGear>();
                foreach (var p in spec.props)
                {
                    var hand = animator != null && animator.isHuman ? animator.GetBoneTransform(p.Right ? HumanBodyBones.RightHand : HumanBodyBones.LeftHand) : null;
                    var socket = gear != null ? gear.Socket(p.socket) : null;
                    var home = gear != null ? gear.Socket(p.Home) : null;
                    var homeBone = animator == null ? null
                        : p.holster == "hip" ? animator.GetBoneTransform(HumanBodyBones.RightUpperLeg)
                        : p.holster == "chest" || p.holster == "back" ? (animator.GetBoneTransform(HumanBodyBones.UpperChest) ?? animator.GetBoneTransform(HumanBodyBones.Chest))
                        : p.holster == "belt" ? animator.GetBoneTransform(HumanBodyBones.LeftUpperLeg) : hand;
                    var on = hand != null && socket != null && socket.parent == hand && home != null && home.parent == homeBone && home.childCount > 0;
                    report.Fixed("C29a", $"{p.name} on its socket", on, on ? $"{home.GetChild(0).name} on {home.name} under {homeBone.name}" + (p.Holstered ? $", drawn to {socket.name}" : "") : "not on its socket",
                        "the prop under its socket under its bone", on ? "" : "Fix: characters.py build (the prefab gets its sockets and props from the spec's \"props\")");
                    if (!on) continue;
                    gear.Draw();
                    var prop = socket.GetChild(0);
                    foreach (var r in prop.GetComponentsInChildren<Renderer>(true)) r.enabled = true;
                    var tips = new List<(string name, Transform t)>();
                    foreach (var f in new[] { "Index", "Middle", "Ring", "Little" })
                    {
                        var t = animator.GetBoneTransform((HumanBodyBones)Enum.Parse(typeof(HumanBodyBones), (p.Right ? "Right" : "Left") + f + "Distal"));
                        if (t != null) tips.Add((f, t));
                    }
                    var middle = animator.GetBoneTransform(p.Right ? HumanBodyBones.RightMiddleProximal : HumanBodyBones.LeftMiddleProximal);
                    var hasFingers = tips.Count >= 3 && middle != null;
                    if (hasFingers && !gear.HasGrip(p.Right))
                    {
                        report.Gate("C29", $"{p.name} gripped", false, "no grip pose", "a body with finger bones holds its prop with a grip pose",
                            $"the fingers stay open round {p.name}. Fix: a grip clip in the spec's prop (\"grip\", \"gripSource\"), then characters.py build");
                        continue;
                    }
                    var size = hasFingers ? (middle.position - hand.position).magnitude / 0.11f : 1f;
                    var limit = GripReachCm / 100f * size;
                    var localAt = hand.InverseTransformPoint(socket.position);
                    var reach = new Dictionary<string, float>();
                    float drift = 0f, inside = 0f;
                    string insideClip = "", reachClip = "";
                    // the body and the outfit, less the hand that holds (its fingers close round the grip)
                    var skins = go.GetComponentsInChildren<SkinnedMeshRenderer>().Where(r => r.sharedMesh != null).ToList();
                    var handBones = new HashSet<Transform>(hand.GetComponentsInChildren<Transform>());
                    var keepVerts = skins.Select(r =>
                    {
                        var bw = r.sharedMesh.boneWeights;
                        return bw.Select(w => w.boneIndex0 >= 0 && w.boneIndex0 < r.bones.Length && !handBones.Contains(r.bones[w.boneIndex0])).ToArray();
                    }).ToList();
                    var propMesh = prop.GetComponentInChildren<MeshFilter>()?.sharedMesh;
                    var propVerts = propMesh != null ? propMesh.vertices : new Vector3[0];
                    var propT = prop.GetComponentInChildren<MeshFilter>()?.transform;
                    var baked = new Mesh();
                    var gun = p.kind == "pistol" || p.kind == "rifle";
                    // a holstered prop is in the hand only in the states it is used in (attack, shoot, reload)
                    var clips = spec.slots.Where(x => imported.clips.ContainsKey(x.id)
                                                      && (!p.Holstered || x.id.StartsWith("attack", StringComparison.Ordinal) || x.id == "shoot" || x.id == "reload" || x.id == "melee"))
                        .Select(x => imported.clips[x.id]).Distinct().ToList();
                    foreach (var clip in clips)
                        for (var k = 0; k < 5; k++)
                        {
                            clip.SampleAnimation(go, clip.length * k / 4f);
                            gear.ApplyGrip();
                            foreach (var (name, t) in tips)
                            {
                                if (!hasFingers || !gear.Gripping(p.Right)) break;
                                var tip = t.position + (t.position - t.parent.position) * 0.6f;
                                var dd = Vector3.ProjectOnPlane(tip - socket.position, socket.up).magnitude;
                                var lim = limit;
                                // a gun's index lies along the frame, off the trigger: it is held to the frame's line
                                if (name == "Index" && gun)
                                    dd = Mathf.Min(dd, Vector3.Cross(tip - (socket.position + socket.up * 0.06f * size), socket.forward).magnitude);
                                if (!reach.ContainsKey(name) || dd / lim > reach[name]) { reach[name] = dd / lim; if (dd > lim) reachClip = clip.name; }
                            }
                            drift = Mathf.Max(drift, (hand.InverseTransformPoint(socket.position) - localAt).magnitude * hand.lossyScale.x);
                            // the prop into the body: each prop vertex against the nearest body vertex and its normal
                            if (propT != null && k % 2 == 0)
                                for (var si = 0; si < skins.Count; si++)
                                {
                                    skins[si].BakeMesh(baked, true);
                                    var bv = baked.vertices;
                                    var bn = baked.normals;
                                    var tr = skins[si].transform;
                                    for (var pi = 0; pi < propVerts.Length; pi += 2)
                                    {
                                        var pw = propT.TransformPoint(propVerts[pi]);
                                        var pl = tr.InverseTransformPoint(pw);
                                        float best = float.MaxValue; var bi = -1;
                                        for (var vi = 0; vi < bv.Length; vi++)
                                        {
                                            if (!keepVerts[si][vi]) continue;
                                            var d2 = (bv[vi] - pl).sqrMagnitude;
                                            if (d2 < best) { best = d2; bi = vi; }
                                        }
                                        if (bi < 0 || best > 0.0025f) continue;
                                        var depth = -Vector3.Dot(pl - bv[bi], bn[bi]);
                                        if (depth > inside) { inside = depth; insideClip = clip.name; }
                                    }
                                }
                        }
                    // put away (a holster, the back, the belt): in every other clip the prop must stay out of the body too
                    // (nothing left out: no hand holds it)
                    float away = 0f;
                    string awayClip = "";
                    // (out of sight in HolsterSocket_C: nothing to see). The arms are left out: an arm swung past a holster
                    // or a crouch's arm by a tool on the belt brushes it, as one does; the body, the legs and the head
                    // must not take it in.
                    var others = p.Holstered && p.holster != "chest" ? spec.slots.Where(x => imported.clips.ContainsKey(x.id)).Select(x => imported.clips[x.id]).Distinct().Where(c => !clips.Contains(c)).ToList() : new List<AnimationClip>();
                    var forearms = new HashSet<Transform>(new[] { HumanBodyBones.LeftUpperArm, HumanBodyBones.RightUpperArm }
                        .Select(animator.GetBoneTransform).Where(t => t != null).SelectMany(t => t.GetComponentsInChildren<Transform>()));
                    // and the holster's own leather round it (the outfit within 8 cm of the rest socket as the prefab stands)
                    var bound = new Mesh();
                    var awayVerts = skins.Select(r =>
                    {
                        r.BakeMesh(bound, true);
                        var bv0 = bound.vertices;
                        var sock = home != null ? r.transform.InverseTransformPoint(home.position) : Vector3.positiveInfinity;
                        var bw = r.sharedMesh.boneWeights;
                        return Enumerable.Range(0, bw.Length).Select(i => bw[i].boneIndex0 >= 0 && bw[i].boneIndex0 < r.bones.Length && !forearms.Contains(r.bones[bw[i].boneIndex0])
                            && !(p.holster == "hip" && i < bv0.Length && (bv0[i] - sock).magnitude < 0.08f)).ToArray();
                    }).ToList();
                    UnityEngine.Object.DestroyImmediate(bound);
                    if (others.Count > 0 && propT != null && home != null)
                    {
                        prop.SetParent(home, false);
                        prop.localPosition = Vector3.zero;
                        prop.localRotation = Quaternion.identity;
                        foreach (var clip in others)
                            for (var k = 0; k < 5; k++)
                            {
                                clip.SampleAnimation(go, clip.length * k / 4f);
                                for (var si = 0; si < skins.Count; si++)
                                {
                                    skins[si].BakeMesh(baked, true);
                                    var bv = baked.vertices;
                                    var bn = baked.normals;
                                    var tr = skins[si].transform;
                                    for (var pi = 0; pi < propVerts.Length; pi += 2)
                                    {
                                        var pl = tr.InverseTransformPoint(propT.TransformPoint(propVerts[pi]));
                                        float best = float.MaxValue; var bi = -1;
                                        for (var vi = 0; vi < bv.Length; vi++)
                                        {
                                            if (!awayVerts[si][vi]) continue;
                                            var d2 = (bv[vi] - pl).sqrMagnitude;
                                            if (d2 < best) { best = d2; bi = vi; }
                                        }
                                        // within 3 cm of a body vertex: 5 cm off a curved surface (a buttock beside a
                                        // sword's tip) its tangent plane put an outside point 4 cm "in"
                                        if (bi < 0 || best > 0.0009f) continue;
                                        var depth = -Vector3.Dot(pl - bv[bi], bn[bi]);
                                        if (depth > away)
                                        {
                                            away = depth;
                                            var bw0 = skins[si].sharedMesh.boneWeights[bi].boneIndex0;
                                            awayClip = $"{clip.name}, {skins[si].name} on {(bw0 >= 0 && bw0 < skins[si].bones.Length ? skins[si].bones[bw0].name : "?")}";
                                        }
                                    }
                                }
                            }
                    }
                    UnityEngine.Object.DestroyImmediate(baked);
                    var worstTip = reach.Count > 0 ? reach.OrderByDescending(x => x.Value).First() : new KeyValuePair<string, float>("-", 0f);
                    var gripOk = reach.Values.All(v => v <= 1f);
                    var ok = gripOk && drift < 0.005f && inside * 100f <= PropInsideCm && away * 100f <= PropInsideCm;
                    report.Gate("C29", $"{p.name} gripped", ok,
                        (hasFingers ? $"each finger tip within its reach: worst {worstTip.Key} at {worstTip.Value * 100f:0} % of it" + (gripOk ? "" : $" ({reachClip})") : "no finger bones: the prop rides on the hand socket")
                        + $"; the prop {inside * 100f:0.0} cm into the body at worst" + (inside > 0f ? $" ({insideClip})" : "") + $"; {clips.Count} clips x 5"
                        + (others.Count > 0 ? $"; put away on {home.name}: {away * 100f:0.0} cm into the body at worst" + (away > 0f ? $" ({awayClip})" : "") + $", {others.Count} clips x 5" : ""),
                        $"each tip <= {limit * 100f:0.0} cm from the grip axis (a gun's index from its frame), the socket fixed on the hand, <= {PropInsideCm} cm into the body",
                        ok ? $"the fingers hold the pose of {p.grip}" : "Fix: another grip clip in the spec's prop (\"grip\"), or the socket's place (CharacterAnimatorBuilder.Fist), or a shorter prop");
                }
            }
            finally { UnityEngine.Object.DestroyImmediate(go); }
        }

        // --- C19b: every animation event has a receiver on the Animator's object --------------------------------------

        static readonly Type[] EventArgs = { typeof(AnimationEvent), typeof(int), typeof(float), typeof(string), typeof(UnityEngine.Object) };

        static bool Receives(Type type, string method)
        {
            for (var t = type; t != null && t != typeof(MonoBehaviour); t = t.BaseType)
                foreach (var m in t.GetMethods(BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly).Where(m => m.Name == method))
                {
                    var p = m.GetParameters();
                    if (p.Length == 0 || (p.Length == 1 && EventArgs.Any(a => a.IsAssignableFrom(p[0].ParameterType) || p[0].ParameterType.IsAssignableFrom(a) && a != typeof(UnityEngine.Object))))
                        return true;
                }
            return false;
        }

        static void Receivers(CharacterSpec spec, CharacterImport.Result imported, GameObject prefab, AnimatorController ctl, CharacterReport report)
        {
            var animator = prefab.GetComponentInChildren<Animator>(true);
            var clips = ctl.animationClips.Concat(imported.clips.Values).Where(c => c != null).Distinct().ToList();
            var wanted = new Dictionary<string, List<string>>();
            foreach (var c in clips)
                foreach (var e in AnimationUtility.GetAnimationEvents(c))
                {
                    if (!wanted.TryGetValue(e.functionName, out var on)) wanted[e.functionName] = on = new List<string>();
                    if (!on.Contains(c.name)) on.Add(c.name);
                }
            if (wanted.Count == 0) { report.Skip("C19b", "event receivers", "no clip carries an event"); return; }
            if (animator == null)
            {
                report.Fixed("C19b", "event receivers", false, "no Animator", "a method for every event, on the Animator's object", "the prefab has no Animator");
                return;
            }
            var types = animator.GetComponents<MonoBehaviour>().Where(b => b != null).Select(b => b.GetType()).ToList();
            var missingScripts = animator.GetComponents<MonoBehaviour>().Count(b => b == null);
            var lost = wanted.Where(kv => !types.Any(t => Receives(t, kv.Key))).ToList();
            report.Fixed("C19b", "event receivers", lost.Count == 0, $"{wanted.Count - lost.Count} of {wanted.Count} events received",
                "a method for every event, on the Animator's object",
                lost.Count == 0 ? $"{string.Join(", ", wanted.Keys)} by {string.Join(", ", types.Select(t => t.Name))}"
                : string.Join("; ", lost.Select(kv => $"{kv.Key} ({kv.Value.Count} clips: {string.Join(", ", kv.Value.Take(3))}{(kv.Value.Count > 3 ? " ..." : "")})")) +
                  $" has no receiver on {animator.name}" + (missingScripts > 0 ? $" ({missingScripts} missing script(s))" : "") +
                  ": every such event logs an error in play. Put the CharacterAnimator bridge back on the object with the Animator (build does)");
        }

        // --- an instance of the prefab, stepped in edit mode ------------------------------------------------------------

        sealed class Body : IDisposable
        {
            public readonly GameObject motor, go;
            public readonly Animator animator;
            public readonly CharacterAnimator bridge;
            public readonly Transform[] feet, track;
            public readonly string[] trackNames;
            public readonly bool[] trackEnds;
            public readonly float height, size, scale;
            public readonly int[] still;
            /// <summary>Each foot's sole in the rest pose (the lowest vertex the foot or its ball carries, body space): a
            /// planted foot stands there.</summary>
            public readonly float[] restSoles = Array.Empty<float>();
            CharacterMeasure.Soles soles;
            /// <summary>Seconds the bridge takes to fade a full-body action layer in or out (CharacterAnimator.stillFade).</summary>
            readonly float stillFade = 0.15f;

            public Body(CharacterSpec spec, GameObject prefab, CharacterReport report)
            {
                motor = new GameObject("GateMotor");
                go = (GameObject)PrefabUtility.InstantiatePrefab(prefab);
                go.transform.SetParent(motor.transform, false);
                animator = go.GetComponentInChildren<Animator>();
                bridge = animator != null ? animator.GetComponent<CharacterAnimator>() : null;
                height = report.height > 0f ? report.height : 1.8f;
                size = height >= 1.5f && height <= 2.0f ? 1f : height / 1.8f;   // the centimetre limits are for an adult
                scale = Mathf.Max(1e-4f, go.transform.lossyScale.y);
                if (animator == null) { feet = track = Array.Empty<Transform>(); trackNames = Array.Empty<string>(); trackEnds = Array.Empty<bool>(); still = Array.Empty<int>(); return; }
                animator.cullingMode = AnimatorCullingMode.AlwaysAnimate;
                animator.applyRootMotion = false;
                CharacterMeasure.Rig.Find(spec, animator.gameObject, animator, out feet, out var hips, out var ends);
                var list = new List<(Transform t, bool end)>();
                if (hips != null) list.Add((hips, false));
                if (spec.Humanoid && animator.isHuman && animator.GetBoneTransform(HumanBodyBones.Head) != null) list.Add((animator.GetBoneTransform(HumanBodyBones.Head), false));
                foreach (var e in ends.Concat(feet)) if (!list.Any(x => x.t == e)) list.Add((e, true));
                track = list.Select(x => x.t).ToArray();
                trackNames = track.Select(t => t.name).ToArray();
                trackEnds = list.Select(x => x.end).ToArray();
                soles = new CharacterMeasure.Soles(animator.gameObject, animator.transform, feet);
                restSoles = Soles();   // before the Animator first poses it
                if (bridge != null) stillFade = new SerializedObject(bridge).FindProperty("stillFade")?.floatValue ?? stillFade;
                Reset();
                still = spec.layers.Where(l => l.fullBodyWhenStill).Select(l => animator.GetLayerIndex(l.name + Layer.StillSuffix)).Where(i => i > 0).ToArray();
            }

            public void Reset()
            {
                motor.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
                go.transform.localRotation = Quaternion.identity;
                animator.Rebind();
                animator.Update(0f);
            }

            /// <summary>One frame: the full-body copies of the action layers fade toward 1 while the body stands and 0 while
            /// it moves, over stillFade seconds (the bridge's Update does this in play), then the Animator.</summary>
            public void Step()
            {
                if (bridge != null)
                {
                    // the bridge's own before and after (its Update and LateUpdate in play): still layers, IsActing
                    bridge.BeforeAnimator(Dt);
                    animator.Update(Dt);
                    bridge.AfterAnimator();
                    return;
                }
                if (still.Length > 0)
                {
                    var target = Has("Speed") && animator.GetFloat("Speed") < 0.1f ? 1f : 0f;
                    foreach (var l in still) animator.SetLayerWeight(l, Mathf.MoveTowards(animator.GetLayerWeight(l), target, Dt / Mathf.Max(0.01f, stillFade)));
                }
                animator.Update(Dt);
            }

            public bool Has(string parameter) => animator.parameters.Any(p => p.name == parameter);

            /// <summary>A bone in the body's own space, unscaled: centimetres compare across prefab scales.</summary>
            public Vector3 Local(Transform t) => animator.transform.InverseTransformPoint(t.position);

            /// <summary>Each foot's lowest vertex now, body space, unscaled; NaN for a foot no mesh carries.</summary>
            public float[] Soles() => soles != null ? soles.Now() : Enumerable.Repeat(float.NaN, feet.Length).ToArray();

            public void Dispose()
            {
                soles?.Dispose();
                UnityEngine.Object.DestroyImmediate(motor);
            }
        }

        // --- C19a: each footstep names the foot that came down ---------------------------------------------------------

        static void Feet(CharacterSpec spec, CharacterImport.Result imported, Body body, CharacterReport report)
        {
            if (body.feet.Length < 2) { report.Skip("C19a", "footstep feet", "the rig has fewer than two feet"); return; }
            var tol = CharacterMeasure.Tolerance(body.height);
            var wrong = new List<string>();
            var checkedSteps = 0;
            // each clip in a state of its own, in a controller that lives only here: the Animator plays it as the game
            // does (Humanoid retargeting, the importer's mirror), where AnimationClip.SampleAnimation would not mirror
            var animator = body.animator;
            var original = animator.runtimeAnimatorController;
            var temp = new AnimatorController { name = "CharacterGates.Feet", hideFlags = HideFlags.DontSave };
            temp.AddLayer("Clips");
            var sm = temp.layers[0].stateMachine;
            var states = new List<(Slot slot, AnimationClip clip, AnimatorState state, List<AnimationEvent> steps)>();
            foreach (var s in spec.slots.Where(s => s.footsteps))
            {
                if (!imported.clips.TryGetValue(s.id, out var clip)) continue;
                var steps = AnimationUtility.GetAnimationEvents(clip).Where(e => e.functionName == "OnFootstep").ToList();
                if (steps.Count == 0) continue;
                var st = sm.AddState(s.id);
                st.motion = clip;
                states.Add((s, clip, st, steps));
            }
            try
            {
                animator.runtimeAnimatorController = temp;
                animator.fireEvents = false;
                animator.Rebind();
                foreach (var (s, clip, st, steps) in states)
                {
                    float[] Heights(float t)
                    {
                        animator.Play(st.nameHash, 0, Mathf.Repeat(t, clip.length) / clip.length);
                        animator.Update(0f);
                        return body.feet.Select(f => body.Local(f).y).ToArray();
                    }
                    var bad = 0;
                    foreach (var e in steps)
                    {
                        if (e.intParameter < 0 || e.intParameter >= body.feet.Length) { bad++; checkedSteps++; continue; }
                        // the foot that came down: the lower one at the event, or the one that fell the most over the
                        // 0.1 s before it (a run's flight). Wrong only when the named foot is neither
                        var at = Heights(e.time);
                        var before = Heights(e.time - 0.1f);
                        var fell = before.Select((y, k) => y - at[k]).ToArray();
                        var named = e.intParameter;
                        var others = Enumerable.Range(0, fell.Length).Where(k => k != named).ToList();
                        if (others.Any(k => at[named] > at[k] + tol) && others.Any(k => fell[k] > fell[named] + tol)) bad++;
                        checkedSteps++;
                    }
                    if (bad > 0) wrong.Add($"{s.id} ({clip.name}{(s.mirror ? ", mirrored" : "")}) {bad} of {steps.Count}");
                }
            }
            finally
            {
                animator.runtimeAnimatorController = original;
                animator.fireEvents = true;
                foreach (var o in new UnityEngine.Object[] { sm, temp }.Concat(states.Select(x => (UnityEngine.Object)x.state))) UnityEngine.Object.DestroyImmediate(o);
                body.Reset();
            }
            if (checkedSteps == 0) { report.Skip("C19a", "footstep feet", "no clip carries footstep events"); return; }
            report.Fixed("C19a", "footstep feet", wrong.Count == 0, wrong.Count == 0 ? $"{checkedSteps} of {checkedSteps} name the foot that came down" : $"{wrong.Count} clip(s) name the other foot",
                "each OnFootstep names the foot that came down, played through the Animator (mirror applied)",
                wrong.Count == 0 ? "" : $"{string.Join("; ", wrong)}: a mirrored clip whose events were not swapped, or a clip mirrored on its importer by hand. Run build");
        }

        // --- C22: pops in the transitions ------------------------------------------------------------------------------

        [Serializable]
        public class PopRow
        {
            public string layer = "", transition = "", bone = "";
            public float duration, ratio, share, jumpCm, medianCm, poseCm;
            /// <summary>The largest gap between the two states' poses over all bones (cm, 1.80 m body), and its bone.</summary>
            public float gapCm;
            public string gapBone = "";
            /// <summary>The cap of the worst bone, cm: PopCm scaled to the body; for an action entering its layer, the
            /// action's own fastest step (any bone) if that is more.</summary>
            public float capCm = PopCm;
            /// <summary>An action entering its layer from the layer's resting state (Empty -> Attack).</summary>
            public bool entry;
            public bool pops;
            public bool Pops => pops;
            public bool reached;
            public string note = "";
            /// <summary>The worst bone over the blend, frame by frame: its step / the source's own / the destination's
            /// own, cm (-1: that state was not playing).</summary>
            public string trace = "";
        }

        static Dictionary<string, AnimatorControllerParameterType> Types(AnimatorController ctl) =>
            ctl.parameters.GroupBy(p => p.name).ToDictionary(g => g.Key, g => g.First().type);

        /// <summary>Sets a parameter so that a condition holds. Speed (with MoveZ) goes to the walk when it must be above
        /// a small value, to 0 when below.</summary>
        static void Hold(Body b, Dictionary<string, AnimatorControllerParameterType> types, AnimatorCondition c, float walk, bool triggers)
        {
            if (!types.TryGetValue(c.parameter, out var type)) return;
            var a = b.animator;
            var speed = c.parameter == "Speed" || c.parameter == "MoveZ";
            switch (type)
            {
                case AnimatorControllerParameterType.Trigger:
                    if (triggers && c.mode == AnimatorConditionMode.If) a.SetTrigger(c.parameter);
                    break;
                case AnimatorControllerParameterType.Bool:
                    if (c.mode == AnimatorConditionMode.If || c.mode == AnimatorConditionMode.IfNot) a.SetBool(c.parameter, c.mode == AnimatorConditionMode.If);
                    break;
                case AnimatorControllerParameterType.Float:
                    var v = c.mode == AnimatorConditionMode.Greater ? (speed ? Mathf.Max(walk, c.threshold + 0.05f) : c.threshold + 1f)
                        : c.mode == AnimatorConditionMode.Less ? (speed ? Mathf.Min(0f, c.threshold - 0.05f) : c.threshold - 1f) : a.GetFloat(c.parameter);
                    a.SetFloat(c.parameter, v);
                    if (speed) foreach (var n in new[] { "Speed", "MoveZ" }) if (types.ContainsKey(n)) a.SetFloat(n, v);
                    break;
                case AnimatorControllerParameterType.Int:
                    if (c.mode == AnimatorConditionMode.Equals) a.SetInteger(c.parameter, (int)c.threshold);
                    else if (c.mode == AnimatorConditionMode.NotEqual) a.SetInteger(c.parameter, (int)c.threshold + 1);
                    else if (c.mode == AnimatorConditionMode.Greater) a.SetInteger(c.parameter, (int)c.threshold + 1);
                    else if (c.mode == AnimatorConditionMode.Less) a.SetInteger(c.parameter, (int)c.threshold - 1);
                    break;
            }
        }

        static void Pops(AnimatorController ctl, Body body, CharacterReport report)
        {
            var types = Types(ctl);
            var walk = report.slots.Where(r => r.wire == "locomotion" && r.speed > 0f).Select(r => r.speed).DefaultIfEmpty(1f).Min();
            var rows = new List<PopRow>();
            var layers = ctl.layers;
            for (var li = 0; li < layers.Length; li++)
            {
                if (layers[li].syncedLayerIndex >= 0) continue;   // a synced layer plays its source's transitions
                var sm = layers[li].stateMachine;
                var ways = sm.anyStateTransitions.Select(t => (from: (AnimatorState)null, t))
                    .Concat(sm.states.SelectMany(st => st.state.transitions.Select(t => (from: st.state, t)))).ToList();
                // what keeps the body in a state: the conditions of a way into it (Dead true keeps the death). A layer's
                // default state needs none: it is where the layer rests (Dead also leads back to Empty)
                var into = new Dictionary<AnimatorState, AnimatorCondition[]>();
                foreach (var w in ways.Where(w => w.t.destinationState != null && w.t.destinationState != sm.defaultState))
                    if (!into.ContainsKey(w.t.destinationState)) into[w.t.destinationState] = w.t.conditions;
                foreach (var (from, t) in ways)
                {
                    var dest = t.destinationState;
                    var source = from ?? sm.defaultState;
                    if (dest == null || source == null || source == dest) continue;   // a hit that restarts itself blends a pose into itself
                    var row = Pop(body, types, walk, li, layers[li].name, source, from == null, t, into.TryGetValue(source, out var keep) ? keep : new AnimatorCondition[0],
                        entry: li > 0 && from != null && source == sm.defaultState);
                    rows.Add(row);
                    stepped[t] = row;
                }
            }
            body.Reset();
            report.pops = rows;
            var reached = rows.Where(r => r.reached).ToList();
            var bad = reached.Where(r => r.Pops).OrderByDescending(r => r.jumpCm).ToList();
            var unreached = rows.Where(r => !r.reached).ToList();
            var top = bad.FirstOrDefault() ?? reached.OrderByDescending(r => r.jumpCm).FirstOrDefault();
            var cap = PopCm * body.size;
            if (top == null) { report.Skip("C22", "transition pops", rows.Count == 0 ? "no transitions" : "no transition could be stepped"); return; }
            report.Gate("C22", "transition pops", bad.Count == 0,
                $"{(bad.Count == 0 ? "largest" : "worst")}: {top.transition}, {top.bone} {top.jumpCm:0.0} cm in one frame beyond either state alone, {top.ratio:0.0}x its median step",
                $"no frame in which a blend moves a bone both > {PopCm:0} cm further than either state alone (1.80 m body, 60 fps: 6 m/s; an action entering its layer: or the action's own fastest step, or {EntryShare * 100f:0} % of the bone's gap) and > {PopRatio:0}x its median step (floor {PopFloorBody:0.0} / {PopFloorEnds:0.0} cm)",
                (bad.Count == 0 ? $"{reached.Count} transitions stepped" : string.Join("; ", bad.Take(5).Select(r => $"{r.transition}: {r.bone} jumps {r.jumpCm:0.0} cm in one frame, cap {r.capCm:0.0} ({r.duration:0.###} s blend over {r.gapCm:0} cm)"))
                 + $": lengthen the blend in the spec's profile (at least the poses' gap / {BlendSpeed:0} m/s, gate C21), or start the next clip nearer the pose") +
                (unreached.Count > 0 ? $". Not reached by stepping ({unreached.Count}): {string.Join(", ", unreached.Take(4).Select(r => r.transition + " " + r.note))}" : ""));
        }

        /// <summary>The transitions stepped by C22, for C21's minimum duration.</summary>
        static readonly Dictionary<AnimatorStateTransition, PopRow> stepped = new Dictionary<AnimatorStateTransition, PopRow>();

        /// <summary>C21: the controller lint. Every transition has a fixed duration, at most LongestTransition and at least
        /// the time a blend needs to carry the two poses' largest gap at BlendSpeed (and ShortestTransition); every state
        /// can be reached.</summary>
        static void Lint(AnimatorController ctl, float size, CharacterReport report)
        {
            var named = ctl.layers.Where(l => l.syncedLayerIndex < 0).SelectMany(l => l.stateMachine.anyStateTransitions.Select(t => (from: "Any State", t))
                .Concat(l.stateMachine.states.SelectMany(st => st.state.transitions.Select(t => (from: st.state.name, t))))).ToList();
            var odd = new List<string>();
            foreach (var (from, t) in named)
            {
                var label = $"{from} -> {(t.destinationState != null ? t.destinationState.name : "exit")}";
                var gap = stepped.TryGetValue(t, out var row) && row.reached ? row.gapCm : 0f;
                var least = Mathf.Max(ShortestTransition, gap / 100f / (BlendSpeed * size));
                if (!t.hasFixedDuration) odd.Add($"{label}: not a fixed duration");
                else if (t.duration > LongestTransition + 1e-4f) odd.Add($"{label} {t.duration:0.###} s: longer than {LongestTransition:0.#} s");
                else if (t.duration < least - 1e-4f)
                    odd.Add($"{label} {t.duration:0.###} s: " + (gap > 0f ? $"its poses are {gap:0} cm apart ({row.gapBone}), at least {least:0.##} s" : $"at least {least:0.##} s"));
            }
            var unreached = new List<string>();
            foreach (var l in ctl.layers.Where(l => l.syncedLayerIndex < 0))
            {
                var lm = l.stateMachine;
                var into = new HashSet<AnimatorState>(lm.anyStateTransitions.Select(t => t.destinationState)
                    .Concat(lm.states.SelectMany(st => st.state.transitions.Select(t => t.destinationState))).Where(x => x != null)) { lm.defaultState };
                unreached.AddRange(lm.states.Select(st => st.state).Where(st => !into.Contains(st)).Select(st => $"{l.name}.{st.name}"));
            }
            var shortest = named.Select(x => x.t.duration).DefaultIfEmpty(0f).Min();
            var longest = named.Select(x => x.t.duration).DefaultIfEmpty(0f).Max();
            report.Gate("C21", "controller lint", odd.Count == 0 && unreached.Count == 0,
                $"{named.Count} transitions, {shortest:0.###} to {longest:0.###} s; {odd.Count} too short or too long; {unreached.Count} state(s) unreachable",
                $"every transition fixed, at most {LongestTransition:0.#} s and at least its poses' largest gap / {BlendSpeed:0} m/s (1.80 m body; {ShortestTransition:0.##} s at least); every state reachable",
                (odd.Count > 0 ? string.Join("; ", odd.Take(6)) + (odd.Count > 6 ? $" and {odd.Count - 6} more" : "") + ": set the blend times in the spec's profile, then build. " : "")
                + (unreached.Count > 0 ? $"No way in: {string.Join(", ", unreached)}" : ""));
        }

        /// <summary>Steps one transition the way a game takes it and measures the largest bone step during its blend.</summary>
        static PopRow Pop(Body b, Dictionary<string, AnimatorControllerParameterType> types, float walk, int li, string layerName, AnimatorState source, bool any, AnimatorStateTransition t, AnimatorCondition[] keep, bool entry)
        {
            var dest = t.destinationState;
            var row = new PopRow { capCm = PopCm * b.size, entry = entry, layer = layerName, transition = $"{(any ? "Any State" : source.name)} -> {dest.name}" + (li > 0 ? $" ({layerName})" : ""), duration = t.duration };
            var a = b.animator;
            b.Reset();
            foreach (var c in keep) Hold(b, types, c, walk, false);
            var lead = 0.5f;
            // a layer's synced copies (the full-body layer of an upper-body one) play the same state
            var synced = b.animator.runtimeAnimatorController is AnimatorController ac
                ? Enumerable.Range(0, ac.layers.Length).Where(x => ac.layers[x].syncedLayerIndex == li).ToArray() : new int[0];
            void Play(AnimatorState state, float at)
            {
                a.Play(state.nameHash, li, at);
                foreach (var x in synced) a.Play(state.nameHash, x, at);
                a.Update(0f);
            }
            Play(source, 0f);
            var length = Mathf.Max(0.05f, a.GetCurrentAnimatorStateInfo(li).length);
            // an exit-time transition: from half a second before its exit time (the source's own pace is measured there)
            var start = t.hasExitTime ? Mathf.Max(0f, t.exitTime - lead / length) : 0f;
            Play(source, start);
            if (t.hasExitTime) foreach (var c in t.conditions) Hold(b, types, c, walk, true);
            var frames = new List<Vector3[]>();
            var srcAt = new List<float>();   // per frame, the source's and the destination's normalized time (-1: not playing)
            var dstAt = new List<float>();
            int begin = -1, end = -1;
            var limit = Mathf.CeilToInt((lead + 3f) / Dt);
            for (var i = 0; i < limit; i++)
            {
                if (!t.hasExitTime && i == Mathf.RoundToInt(lead / Dt)) foreach (var c in t.conditions) Hold(b, types, c, walk, true);
                b.Step();
                frames.Add(b.track.Select(b.Local).ToArray());
                var inTransition = a.IsInTransition(li);
                var current = a.GetCurrentAnimatorStateInfo(li);
                var next = inTransition ? a.GetNextAnimatorStateInfo(li) : current;
                srcAt.Add(current.shortNameHash == source.nameHash ? current.normalizedTime : -1f);
                dstAt.Add(next.shortNameHash == dest.nameHash ? next.normalizedTime : -1f);
                var there = next.shortNameHash == dest.nameHash;
                if (begin < 0 && there) begin = i;
                if (begin >= 0 && end < 0 && !inTransition && current.shortNameHash == dest.nameHash) end = i;
                if (begin >= 0 && !there && end < 0) { row.note = "left for another state"; break; }
                if (end >= 0 && i >= end + Mathf.RoundToInt(lead / Dt)) break;
            }
            if (begin < 1 || end < 0) { row.note = string.IsNullOrEmpty(row.note) ? (begin == 0 ? "taken on the first frame" : "not reached") : row.note; return row; }
            row.reached = true;
            // each state alone at the same moments, without the blend: what the clips do by themselves (a hit's own
            // jerk, a sped-up jump start) is not the transition's
            var last = Math.Min(frames.Count - 1, end + 1);
            Vector3[] Alone(AnimatorState state, float at)
            {
                Play(state, at);
                return b.track.Select(b.Local).ToArray();
            }
            var src = new Vector3[frames.Count][];
            var dst = new Vector3[frames.Count][];
            for (var i = begin - 1; i <= last; i++)
            {
                if (srcAt[i] >= 0f) src[i] = Alone(source, srcAt[i]);
                if (dstAt[i] >= 0f) dst[i] = Alone(dest, dstAt[i]);
            }
            if (begin + 1 <= last && dstAt[begin] >= 0f && dstAt[begin + 1] >= 0f)   // the destination one frame before it began
                dst[begin - 1] = Alone(dest, Mathf.Max(0f, 2f * dstAt[begin] - dstAt[begin + 1]));
            // an action entering its layer: the action alone over its whole clip, for its own top pace per bone
            var ownTop = new float[b.track.Length];
            if (entry)
            {
                Play(dest, 0f);
                var len = Mathf.Max(0.05f, a.GetCurrentAnimatorStateInfo(li).length);
                var n = Mathf.Clamp(Mathf.RoundToInt(len / Dt), 2, 1200);
                Vector3[] before = null;
                for (var i = 0; i <= n; i++)
                {
                    var now = Alone(dest, (float)i / n);
                    if (before != null)
                        for (var k = 0; k < now.Length; k++) ownTop[k] = Mathf.Max(ownTop[k], (now[k] - before[k]).magnitude / b.size * 100f);
                    before = now;
                }
            }
            var worst = 0f;
            for (var k = 0; k < b.track.Length; k++)
            {
                float Step(Vector3[][] track, int i) => track[i] != null && track[i - 1] != null ? (track[i][k] - track[i - 1][k]).magnitude / b.size * 100f : -1f;
                var steps = new float[frames.Count];
                for (var i = 1; i < frames.Count; i++) steps[i] = (frames[i][k] - frames[i - 1][k]).magnitude / b.size * 100f;
                var outside = Enumerable.Range(1, frames.Count - 1).Where(i => i < begin || i > end + 1).Select(i => steps[i]).ToList();
                var median = outside.Count > 0 ? CharacterMeasure.Median(outside) : 0f;
                var floor = b.trackEnds[k] ? PopFloorEnds : PopFloorBody;
                // the blend's own step: how much further the bone moves in a frame than either state moves alone
                var jump = 0f;
                for (var i = begin; i <= last; i++)
                {
                    var own = Mathf.Max(Step(src, i), Step(dst, i));
                    jump = Mathf.Max(jump, steps[i] - Mathf.Max(0f, own));
                }
                // how far apart the two states hold this bone during the blend: what a blend spreads over its frames
                // and a snap moves in one
                var change = 0f;
                for (var i = begin - 1; i <= last; i++)
                    if (src[i] != null && dst[i] != null) change = Mathf.Max(change, (dst[i][k] - src[i][k]).magnitude / b.size * 100f);
                var ratio = jump / Mathf.Max(median, floor);
                var share = jump / Mathf.Max(change, 0.01f);
                if (change > row.gapCm) { row.gapCm = change; row.gapBone = b.trackNames[k]; }
                // Unity moves a layer most in the first frames of a blend out of a state without motion: an action entering
                // its layer is held to the action's own top pace (its fastest bone's fastest step) or to EntryShare of the
                // bone's gap in one frame, when either is more than the cap
                var cap = PopCm * b.size;
                if (entry) cap = Mathf.Max(cap, Mathf.Max(ownTop.DefaultIfEmpty(0f).Max(), EntryShare * change));
                var bonePops = ratio > PopRatio && jump > cap;
                row.pops |= bonePops;
                // the bone that pops worst: the largest extra step among those that pop; else the largest
                var score = bonePops ? 1000f + jump : jump;
                if (score > worst)
                {
                    worst = score;
                    row.capCm = cap;
                    row.ratio = ratio;
                    row.share = Mathf.Min(1f, share);
                    row.bone = b.trackNames[k];
                    row.jumpCm = jump;
                    row.medianCm = median;
                    row.poseCm = change;
                    // the window, frame by frame: the blended step, then each state's own (cm)
                    row.trace = string.Join(" ", Enumerable.Range(begin, last - begin + 1).Select(i => $"{steps[i]:0.0}/{Step(src, i):0.0}/{Step(dst, i):0.0}"));
                }
            }
            return row;
        }

        // --- C30: no moonwalk ---------------------------------------------------------------------------------------------

        /// <summary>C30: the body never travels on legs that do not walk. The bridge drives an action (the attack, else the
        /// first one-shot that roots the body), standing and while moving at walk speed; movement is asked all through it
        /// (from 0.25 s in, standing) and the motor moves the body by what Move returns, as a game's does. On every frame
        /// the body travels faster than MoonwalkSpeed, the legs must take at least LegsLocomotion of their pose from the
        /// locomotion tree (the base layer's blend, less what a full-body copy of an action layer overrides); a contact
        /// of a planted foot must not slide more than MoonwalkSlideCm. And the body must walk away within 4 s.</summary>
        static void Moonwalk(CharacterSpec spec, Body body, CharacterReport report)
        {
            if (body.bridge == null) { report.Skip("C30", "no moonwalk", "no CharacterAnimator bridge on the prefab"); return; }
            var a = body.animator;
            var trigger = body.Has("Attack") ? "Attack" : spec.slots.Where(x => CharacterAnimatorBuilder.IsActingSlot(x.id) && !x.id.StartsWith("death", StringComparison.Ordinal))
                .Select(CharacterSpec.ParameterOf).FirstOrDefault(body.Has);
            if (trigger == null) { report.Skip("C30", "no moonwalk", "no action in the set"); return; }
            var walk = report.slots.Where(r => r.wire == "locomotion" && r.speed > 0f).OrderBy(r => r.speed).Select(r => r.speed).FirstOrDefault();
            if (walk <= 0f) { report.Skip("C30", "no moonwalk", "no measured walk speed"); return; }
            float worstSpeed = 0f, worstLegs = 1f, worstSlide = 0f;
            var bad = new List<string>();
            foreach (var moving in new[] { false, true })
            {
                body.Reset();
                body.bridge.ResetTriggers();
                var want = Vector3.forward * walk * body.scale;
                var asked = false;
                var feet = body.feet;
                var low = feet.Select(_ => float.MaxValue).ToArray();
                var start = new Vector3?[feet.Length];
                var run = new int[feet.Length];
                Vector3 Step(bool ask)
                {
                    var v = body.bridge.Move(ask ? want : Vector3.zero, Dt);
                    body.motor.transform.position += v * Dt;
                    body.Step();
                    return v;
                }
                for (var t = 0f; t < 1f; t += Dt) Step(moving);
                for (var i = 0; i < feet.Length; i++) low[i] = feet[i].position.y;
                var prev = feet.Select(f => f.position).ToArray();
                body.bridge.Trigger(trigger);
                var walked = 0f;
                for (var t = 0f; t < 6f; t += Dt)
                {
                    asked |= moving || t >= 0.25f;
                    var before = body.motor.transform.position;
                    var v = Step(asked);
                    var speed = v.magnitude / body.scale;
                    var legs = Legs(a, body.still);
                    if (speed > MoonwalkSpeed)
                    {
                        worstLegs = Mathf.Min(worstLegs, legs);
                        if (legs < LegsLocomotion && bad.Count < 3) bad.Add($"{(moving ? "moving" : "standing")}: {speed:0.00} m/s at {t:0.00} s on legs {legs * 100f:0} % locomotion");
                    }
                    worstSpeed = Mathf.Max(worstSpeed, legs < LegsLocomotion ? speed : 0f);
                    // a planted foot (C23's rule): low and slower over the ground than PlantedSpeed of the walk; 3 frames
                    // or more in a row are a contact, and its drift from where it began is the slide
                    for (var i = 0; i < feet.Length; i++)
                    {
                        var p = feet[i].position;
                        low[i] = Mathf.Min(low[i], p.y);
                        var step = Vector3.ProjectOnPlane(p - prev[i], Vector3.up).magnitude / body.scale / Dt;
                        prev[i] = p;
                        if (p.y < low[i] + 0.02f * body.scale && step < PlantedSpeed * walk)
                        {
                            if (start[i] == null) start[i] = p;
                            run[i]++;
                            if (run[i] >= 3) worstSlide = Mathf.Max(worstSlide, Vector3.ProjectOnPlane(p - start[i].Value, Vector3.up).magnitude / body.scale * 100f);
                        }
                        else { start[i] = null; run[i] = 0; }
                    }
                    if (!body.bridge.IsActing && t > 0.5f) walked += Vector3.ProjectOnPlane(body.motor.transform.position - before, Vector3.up).magnitude / body.scale;
                    if (walked > 0.5f) break;
                }
                if (walked <= 0.5f && bad.Count < 3) bad.Add($"{(moving ? "moving" : "standing")}: the body did not walk away within 6 s ({walked:0.00} m)");
            }
            var (startCm, stopCm, full) = StartAndStop(body);
            var limit = MoonwalkSlideCm * body.size;
            // the stop is reported, not judged: its feet hold by IK, which runs only in Play Mode (the PlayMode test
            // Run_start_and_stop_keep_planted_feet judges it)
            // (with travelWithThePose off the motor ramps the speed itself: the start at once is reported, not judged)
            var pose = body.bridge.travelWithThePose;
            var ok = bad.Count == 0 && worstSlide <= limit && (!pose || startCm <= limit);
            report.Gate("C30", "no moonwalk", ok,
                $"{trigger} standing and moving, movement asked through it: legs {worstLegs * 100f:0} % locomotion at worst while the body travels; planted feet slide {worstSlide:0.0} cm at most"
                + $"; a run started from idle{(pose ? "" : " (travelWithThePose off: not judged)")}: planted feet slide {startCm:0.0} cm, full speed {(full < 0f ? "never" : $"{full:0.00} s")} after the input; its stop {stopCm:0.0} cm without IK (not judged)"
                + (bad.Count > 0 ? $" ({string.Join("; ", bad)})" : ""),
                $"travel above {MoonwalkSpeed} m/s only on legs >= {LegsLocomotion * 100f:0} % locomotion; a planted foot <= {limit:0.0} cm (in the action and a run's start); walks away",
                ok ? "Move returns 0 while IsActing and the pose's speed as the legs speed up or slow down" : "Fix: CharacterAnimator (IsActing, CanCancel, Cancel, travelWithThePose) or the action's exit transition (CharacterAnimatorBuilder)");
        }

        /// <summary>C30's locomotion start and stop (the stop only reported: IK holds its feet in play): from idle the run is asked at once (a motor with no ramp of its own)
        /// and the body travels by what Move returns for 1.5 s, then nothing is asked for 1.2 s. A contact is a run of
        /// frames with the foot within 2 cm of the lowest it has been and not rising or falling faster than 0.3 m/s (no
        /// speed rule: a skating foot is fast); its horizontal drift from where it began is the slide (cm, 1.80 m body).
        /// full: seconds from the input to 95 % of the run speed (-1: never).</summary>
        static (float start, float stop, float full) StartAndStop(Body body)
        {
            var run = body.bridge.TopSpeed;
            if (run <= 0f || body.feet.Length == 0) return (0f, 0f, 0f);
            body.Reset();
            body.bridge.ResetTriggers();
            var feet = body.feet;
            float Move(Vector3 want)
            {
                var v = body.bridge.Move(want, Dt);
                body.motor.transform.position += v * Dt;
                body.Step();
                return v.magnitude;
            }
            for (var t = 0f; t < 1f; t += Dt) Move(Vector3.zero);
            var low = feet.Select(f => f.position.y).ToArray();
            var lastY = feet.Select(f => f.position.y).ToArray();
            var begin = new Vector3?[feet.Length];
            float worst = 0f, full = -1f;
            void Sample()
            {
                for (var i = 0; i < feet.Length; i++)
                {
                    var p = feet[i].position;
                    low[i] = Mathf.Min(low[i], p.y);
                    var vertical = Mathf.Abs(p.y - lastY[i]) / Dt / body.scale;
                    lastY[i] = p.y;
                    if (p.y > low[i] + 0.02f * body.scale || vertical > 0.3f) { begin[i] = null; continue; }
                    if (begin[i] == null) begin[i] = p;
                    worst = Mathf.Max(worst, Vector3.ProjectOnPlane(p - begin[i].Value, Vector3.up).magnitude / body.scale * 100f);
                }
            }
            for (var t = 0f; t < 1.5f; t += Dt)
            {
                var v = Move(body.motor.transform.forward * run);
                Sample();
                if (full < 0f && v >= 0.95f * run) full = t + Dt;
            }
            var start = worst;
            worst = 0f;
            for (var i = 0; i < feet.Length; i++) begin[i] = null;
            for (var t = 0f; t < 1.2f; t += Dt) { Move(Vector3.zero); Sample(); }
            return (start, worst, full);
        }

        /// <summary>The share of the legs' pose the locomotion tree gives now: the base layer's weight on Locomotion or
        /// Crouch (blending into or out of it), less what weighted full-body copies of action layers override.</summary>
        static float Legs(Animator a, int[] still)
        {
            bool Loco(AnimatorStateInfo i) => i.IsName("Locomotion") || i.IsName("Crouch");
            var cur = a.GetCurrentAnimatorStateInfo(0);
            float w;
            if (a.IsInTransition(0))
            {
                var tr = a.GetAnimatorTransitionInfo(0).normalizedTime;
                var next = a.GetNextAnimatorStateInfo(0);
                w = (Loco(cur) ? 1f - tr : 0f) + (Loco(next) ? tr : 0f);
            }
            else w = Loco(cur) ? 1f : 0f;
            foreach (var l in still)
            {
                var c = a.GetCurrentAnimatorStateInfo(l);
                var over = a.GetLayerWeight(l);
                if (a.IsInTransition(l))
                {
                    var tr = a.GetAnimatorTransitionInfo(l).normalizedTime;
                    var n = a.GetNextAnimatorStateInfo(l);
                    over *= (c.IsName(CharacterAnimator.EmptyState) ? 0f : 1f - tr) + (n.IsName(CharacterAnimator.EmptyState) ? 0f : tr);
                }
                else if (c.IsName(CharacterAnimator.EmptyState)) over = 0f;
                w *= 1f - Mathf.Clamp01(over);
            }
            return w;
        }

        // --- C23: foot slide while the bridge drives the trees -----------------------------------------------------------

        [Serializable]
        public class SlideRow
        {
            public string at = "";
            public bool between, crouch;
            public Vector2 velocity;
            public float slideCm;
            public int contacts;
            /// <summary>The velocity the planted feet give the body (m/s, x right, y forward), and how far it turns
            /// from the velocity asked, degrees.</summary>
            public Vector2 feet;
            public float headingOff;
            /// <summary>The clip's own drift per contact at its own speed (the larger of two neighbours'), cm; -1 unknown.</summary>
            public float ownCm = -1f;
            /// <summary>How high the planted ball sits above its rest-pose height, cm (the median of each contact, the worst).</summary>
            public float liftCm;
            /// <summary>How far the feet's speed is from the speed asked, as a share of it.</summary>
            public float slip;
        }

        static float Flat(Vector3 v) => new Vector2(v.x, v.z).magnitude;

        static void Slide(AnimatorController ctl, Body body, CharacterReport report)
        {
            if (body.feet.Length == 0) { report.Skip("C23", "foot slide in Unity", "the rig has no feet to measure"); return; }
            var samples = new List<SlideRow>();
            var twoD = TwoD(report);
            var moving = report.slots.Where(r => (r.wire == "locomotion" || r.wire == "strafe") && r.speed > 0f && r.threshold >= 0f).ToList();
            Vector2 V(SlotReport r) => twoD ? (r.velocity.sqrMagnitude > 1e-6f ? r.velocity : new Vector2(0f, r.speed)) : new Vector2(0f, r.speed);
            foreach (var r in moving) samples.Add(new SlideRow { at = r.id, velocity = V(r), ownCm = r.ownSlideCm });
            foreach (var (x, y) in Neighbours(moving, twoD))
                samples.Add(new SlideRow { at = $"{x.id}|{y.id}", between = true, velocity = (V(x) + V(y)) * 0.5f, ownCm = x.ownSlideCm < 0f || y.ownSlideCm < 0f ? -1f : Mathf.Max(x.ownSlideCm, y.ownSlideCm) });
            var first = moving.Where(r => r.wire == "locomotion").OrderBy(r => r.speed).FirstOrDefault();
            if (first != null) samples.Add(new SlideRow { at = $"idle|{first.id}", between = true, velocity = V(first) * 0.5f, ownCm = first.ownSlideCm });
            var crouching = report.slots.Where(r => r.wire == "crouch" && r.speed > 0f).ToList();
            if (body.Has("Crouch")) foreach (var r in crouching) samples.Add(new SlideRow { at = r.id, crouch = true, velocity = new Vector2(0f, r.speed), ownCm = r.ownSlideCm });
            if (samples.Count == 0) { report.Skip("C23", "foot slide in Unity", "no moving clip in the trees"); return; }
            var longest = report.slots.Where(r => r.speed > 0f).Select(r => r.length).DefaultIfEmpty(1f).Max();
            var tol = CharacterMeasure.Tolerance(body.height);
            var a = body.animator;
            foreach (var s in samples)
            {
                body.Reset();
                if (s.crouch) a.SetBool("Crouch", true);
                var world = (Vector3.right * s.velocity.x + Vector3.forward * s.velocity.y) * body.scale;
                void Frame()
                {
                    body.motor.transform.position += world * Dt;
                    if (body.bridge != null) body.bridge.Move(world, Dt);
                    else
                    {
                        // no bridge: the parameters as the bridge sets them (without its damping)
                        if (body.Has("Speed")) a.SetFloat("Speed", s.velocity.magnitude);
                        if (body.Has("MoveX")) a.SetFloat("MoveX", s.velocity.x);
                        if (body.Has("MoveZ")) a.SetFloat("MoveZ", s.velocity.y);
                    }
                    body.Step();
                }
                for (var t = 0f; t < 1.2f; t += Dt) Frame();   // the bridge's damping and the blend settle
                var n = Mathf.CeilToInt(Mathf.Max(2.2f, 2.2f * longest) / Dt);
                var feet = new Vector3[body.feet.Length][];
                var sole = new float[body.feet.Length][];
                for (var f = 0; f < feet.Length; f++) { feet[f] = new Vector3[n]; sole[f] = new float[n]; }
                for (var i = 0; i < n; i++)
                {
                    Frame();
                    for (var f = 0; f < feet.Length; f++) feet[f][i] = body.feet[f].position / body.scale;
                    if (s.between) continue;   // the sole is judged at a child's own place
                    var now = body.Soles();
                    for (var f = 0; f < feet.Length; f++) sole[f][i] = now[f];
                }
                // low frames: within the tolerance of the foot's lowest point and slower over the ground than the body (a
                // swing foot passes the body); their steps say what velocity the feet give the body. Planted frames: low,
                // and slower than PlantedSpeed of the body's speed; 3 or more in a row are a contact, judged for its drift
                // and its height (a contact cut by the start or the end of the recording is not)
                var steps = new List<Vector2>();
                var speed = Mathf.Max(0.25f, s.velocity.magnitude);
                for (var f = 0; f < feet.Length; f++)
                {
                    var low = feet[f].Min(p => p.y);
                    var from = -1;
                    for (var i = 0; i <= n; i++)
                    {
                        var step = i > 0 && i < n ? Flat(feet[f][i] - feet[f][i - 1]) : 0f;
                        var lowNow = i < n && feet[f][i].y < low + tol;
                        if (lowNow && i > 0 && step <= speed * Dt) steps.Add(new Vector2(feet[f][i].x - feet[f][i - 1].x, feet[f][i].z - feet[f][i - 1].z));
                        var planted = lowNow && (i == 0 || step <= Mathf.Max(PlantedSpeed * speed, 0.05f) * Dt);
                        if (planted && from < 0) from = i;
                        if (planted || from < 0) continue;
                        if (from > 0 && i < n && i - from >= 3)
                        {
                            s.contacts++;
                            var o = feet[f][from];
                            for (var k = from; k < i; k++)
                                s.slideCm = Mathf.Max(s.slideCm, new Vector2(feet[f][k].x - o.x, feet[f][k].z - o.z).magnitude * 100f / body.size);
                            if (!s.between && f < body.restSoles.Length && !float.IsNaN(body.restSoles[f]))
                                s.liftCm = Mathf.Max(s.liftCm, (CharacterMeasure.Median(Enumerable.Range(from, i - from).Select(k => sole[f][k])) - body.restSoles[f]) * 100f / body.size);
                        }
                        from = -1;
                    }
                }
                if (steps.Count >= 4)
                {
                    // the body's velocity as the planted feet carry it: the motor's, less how the feet slide
                    var slip = new Vector2(CharacterMeasure.Median(steps.Select(v => v.x)), CharacterMeasure.Median(steps.Select(v => v.y))) / Dt;
                    s.feet = s.velocity - slip;
                    s.headingOff = s.velocity.sqrMagnitude > 1e-4f && s.feet.sqrMagnitude > 1e-4f ? Vector2.Angle(s.velocity, s.feet) : 0f;
                }
            }
            body.Reset();
            report.slides = samples;
            foreach (var x in samples)
                x.slip = x.contacts > 0 && x.velocity.sqrMagnitude > 1e-4f ? Mathf.Abs(x.feet.magnitude - x.velocity.magnitude) / x.velocity.magnitude : 0f;
            // drift and height are judged at a child's own place, where the clip plays alone: between two children the
            // blend of two strides drifts by itself (printed, not judged)
            bool Drifts(SlideRow x) => !x.between && x.ownCm >= 0f && x.slideCm > x.ownCm + SlideOverOwnCm;
            bool Bad(SlideRow x) => x.contacts == 0 || x.slip > (x.between ? SlipBetween : SlipAtChild) || x.headingOff > (x.between ? HeadingBetween : HeadingAtChild)
                || Drifts(x) || (!x.between && x.liftCm > FootLiftCm);
            var bad = samples.Where(Bad).OrderByDescending(x => x.headingOff + 100f * x.slip).ToList();
            var at = samples.Where(x => !x.between).OrderByDescending(x => x.slideCm - Mathf.Max(0f, x.ownCm)).First();
            var lifted = samples.Where(x => !x.between).OrderByDescending(x => x.liftCm).First();
            var blend = samples.Where(x => x.between).OrderByDescending(x => x.slideCm).FirstOrDefault();
            var turned = samples.OrderByDescending(x => x.headingOff).First();
            var slow = samples.OrderByDescending(x => x.slip).First();
            string Show(SlideRow x) => $"{x.at.Replace("|", " / ")}: asked ({x.velocity.x:0.00}, {x.velocity.y:0.00}) m/s, the feet carry ({x.feet.x:0.00}, {x.feet.y:0.00}), " +
                $"{x.headingOff:0} degrees and {x.slip * 100f:0} % off, {x.slideCm:0.0} cm per contact (the clip alone {x.ownCm:0.0}), planted sole {x.liftCm:0.0} cm above its rest height" + (x.contacts == 0 ? " (no planted foot found)" : "");
            report.Gate("C23", "foot slide in Unity", bad.Count == 0,
                $"worst heading {turned.headingOff:0} degrees ({turned.at.Replace("|", " / ")}), worst speed {slow.slip * 100f:0} % ({slow.at.Replace("|", " / ")}); " +
                $"drift {at.slideCm:0.0} cm per contact against {Mathf.Max(0f, at.ownCm):0.0} alone ({at.at}); planted sole up to {lifted.liftCm:0.0} cm above its rest height ({lifted.at})" +
                (blend != null ? $"; between children up to {blend.slideCm:0.0} cm ({blend.at.Replace("|", " / ")}, not judged)" : ""),
                $"the planted feet carry the body within {HeadingAtChild:0} degrees and {SlipAtChild * 100f:0} % of the velocity at each child's place, {HeadingBetween:0} degrees and {SlipBetween * 100f:0} % between; " +
                $"at a child, drift per contact <= the clip's own (C9 rule, the clip alone at its speed) + {SlideOverOwnCm:0.0} cm and a planted foot's lowest vertex <= {FootLiftCm:0} cm above its rest height ({samples.Count} velocities, 60 fps)",
                (bad.Count == 0 ? (body.bridge != null ? "driven by CharacterAnimator.Move" : "no bridge: parameters set directly")
                 : string.Join("; ", bad.Take(4).Select(Show)) + ": the feet slide. A threshold off its clip's speed (C13), a clip the Animator turns off its facing (\"orientation\"), or clips of different cadence side by side (C16)"));
        }
    }
}
