// Builds a character's Animator Controller and prefab from its spec and its measured clips.
//
// The parameter contract (the same for every genre; the runtime side is Assets/Scripts/Characters/CharacterAnimator.cs):
//   Speed          float    the body's speed over the ground, m/s at prefab scale 1   set by the game's motor
//   MotionSpeed    float    playback rate of the locomotion clips, 1 by default       set by CharacterAnimator.Move
//   Grounded       bool     true on the ground (default true)                         motor   (sets with a jump clip)
//   VerticalSpeed  float    m/s, up is positive                                       motor   (sets with a jump clip)
//   Jump           trigger  plays jump_start                                          motor   (sets with jump_start)
//   <Parameter>    trigger  one per "trigger" slot: Attack, Hit, Roll, Interact ...   game
//   <Parameter>    bool     one per "hold" slot: Victory, Sit ...                     game
//   Dead           bool     true plays the death and holds its last pose              game    (sets with a death clip)
//
// The base layer:
//   Locomotion     a 1D blend tree on Speed: idle at 0, every other clip at its MEASURED ground speed
//   JumpStart -> JumpAir -> JumpLand -> Locomotion   (Jump; Grounded false; Grounded true; exit time, or at once
//                  when Speed is above 0.1). The start skips its wind-up and takes the profile's jumpStart seconds;
//                  the landing starts just before its squash: both found from the hips (CharacterMeasure.Jump)
//   one state per trigger slot, from Any State, back to Locomotion by exit time
//   one state per hold slot, from Any State while its bool is true
//   Death          from Any State while Dead is true, no way out but Dead = false
// Every transition has a fixed duration in seconds (the spec's profile). A state is named after its slot: jump_start
// is "JumpStart". Layers with masks (upper body, additive) are not built in v1: the spec's "layers" is kept for them,
// and Build() makes one layer at a time so more can follow.
using System;
using System.Collections.Generic;
using System.Linq;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;
using __PROJECT__.Characters;

namespace __PROJECT__.EditorTools.Characters
{
    public static class CharacterAnimatorBuilder
    {
        public const string Locomotion = "Locomotion";

        public static AnimatorController Build(CharacterSpec spec, CharacterImport.Result imported, CharacterReport report)
        {
            var ctl = AssetDatabase.LoadAssetAtPath<AnimatorController>(spec.ControllerPath);
            if (ctl == null) ctl = AnimatorController.CreateAnimatorControllerAtPath(spec.ControllerPath);
            else
            {
                // built again in the same asset: its GUID, and so every reference to it, stays
                foreach (var o in AssetDatabase.LoadAllAssetsAtPath(spec.ControllerPath))
                    if (o != null && o != ctl) UnityEngine.Object.DestroyImmediate(o, true);
                ctl.layers = new AnimatorControllerLayer[0];
                ctl.parameters = new AnimatorControllerParameter[0];
                ctl.AddLayer("Base Layer");
            }
            var p = spec.profile;
            var sm = ctl.layers[0].stateMachine;
            AnimationClip Clip(Slot s) => s != null && imported.clips.TryGetValue(s.id, out var c) ? c : null;

            // --- locomotion: each clip at its measured ground speed ------------------------------------------------
            Float(ctl, "Speed", 0f);
            Float(ctl, "MotionSpeed", 1f);
            var loco = ctl.CreateBlendTreeInController(Locomotion, out var tree, 0);
            tree.blendType = BlendTreeType.Simple1D;
            tree.blendParameter = "Speed";
            tree.useAutomaticThresholds = false;
            var tiers = spec.Wired("locomotion").Select(s => new { slot = s, clip = Clip(s), row = report.Slot(s.id) })
                .Where(t => t.clip != null && t.row != null && t.row.speed >= 0f).OrderBy(t => t.row.speed).ToList();
            foreach (var t in tiers) tree.AddChild(t.clip, t.row.speed);
            var children = tree.children;   // a copy: set it back
            for (var i = 0; i < children.Length; i++) { children[i].threshold = tiers[i].row.speed; children[i].timeScale = 1f; }
            tree.children = children;
            loco.speedParameterActive = true;
            loco.speedParameter = "MotionSpeed";
            loco.iKOnFeet = spec.Humanoid;   // Humanoid: the feet go back to where the clip put them after retargeting
            sm.defaultState = loco;

            var dead = spec.Wired("death").FirstOrDefault(s => Clip(s) != null);
            if (dead != null) Bool(ctl, Param(dead, "Dead"), false);

            // --- jump: start (trigger) -> air (not grounded) -> land (grounded) -> locomotion -------------------------
            var startSlot = spec.Wired("jump_start").FirstOrDefault(s => Clip(s) != null);
            var airSlot = spec.Wired("jump_air").FirstOrDefault(s => Clip(s) != null);
            var landSlot = spec.Wired("jump_land").FirstOrDefault(s => Clip(s) != null);
            if (startSlot != null || airSlot != null || landSlot != null)
            {
                Bool(ctl, "Grounded", true);
                Float(ctl, "VerticalSpeed", 0f);
            }
            AnimatorState start = null, air = null, land = null;
            if (startSlot != null) { Trigger(ctl, "Jump"); start = State(sm, startSlot, Clip(startSlot), spec); }
            if (airSlot != null) air = State(sm, airSlot, Clip(airSlot), spec);
            if (landSlot != null) land = State(sm, landSlot, Clip(landSlot), spec);
            var afterAir = land ?? loco;
            var landRow = landSlot != null ? report.Slot(landSlot.id) : null;
            var landAt = land != null && landRow != null ? landRow.offset : 0f;   // just before the squash
            if (start != null)
            {
                // the start begins at its push-off and takes the profile's jumpStart seconds (CharacterMeasure.Jump)
                var row = report.Slot(startSlot.id);
                start.speed = row.stateSpeed;
                // listed before "not grounded": a jump pressed on the frame the body leaves the ground plays its start
                var go = When(loco.AddTransition(start), p.jumpIn);
                go.AddCondition(AnimatorConditionMode.If, 0f, "Jump");
                go.offset = row.offset;
                if (land != null)
                {
                    var again = When(land.AddTransition(start), p.jumpIn);
                    again.AddCondition(AnimatorConditionMode.If, 0f, "Jump");
                    again.offset = row.offset;
                }
                var next = Exit(start.AddTransition(air ?? afterAir), 0.95f, p.airIn);
                if (air == null) next.offset = landAt;
            }
            if (air != null)
            {
                When(loco.AddTransition(air), p.airIn).AddCondition(AnimatorConditionMode.IfNot, 0f, "Grounded");
                var down = When(air.AddTransition(afterAir), p.landIn);
                down.AddCondition(AnimatorConditionMode.If, 0f, "Grounded");
                down.offset = landAt;
            }
            if (land != null)
            {
                if (air == null && start == null)
                {
                    Trigger(ctl, "Land");   // a set with only a landing: the game fires it
                    var only = When(loco.AddTransition(land), p.landIn);
                    only.AddCondition(AnimatorConditionMode.If, 0f, "Land");
                    only.offset = landAt;
                }
                // moving: straight back to locomotion, the squash is a short accent; standing: the clip recovers first
                When(land.AddTransition(loco), p.landOut).AddCondition(AnimatorConditionMode.Greater, 0.1f, "Speed");
                Exit(land.AddTransition(loco), landRow != null && landRow.exit > 0f ? landRow.exit : p.landExit, p.landOut);
            }

            // --- one-shots and holds, from Any State; never while dead ------------------------------------------------
            foreach (var s in spec.Wired("trigger").Where(s => Clip(s) != null))
            {
                var name = Param(s, CharacterSpec.StateName(s.id));
                Trigger(ctl, name);
                var state = State(sm, s, Clip(s), spec);
                var isHit = s.id.StartsWith("hit", StringComparison.Ordinal);
                var t = When(sm.AddAnyStateTransition(state), isHit ? p.hitIn : p.actionIn);
                t.AddCondition(AnimatorConditionMode.If, 0f, name);
                if (dead != null) t.AddCondition(AnimatorConditionMode.IfNot, 0f, Param(dead, "Dead"));
                t.canTransitionToSelf = isHit;   // a second hit starts the reaction again; a second attack waits
                Exit(state.AddTransition(loco), p.actionExit, p.actionOut);
            }
            foreach (var s in spec.Wired("hold").Where(s => Clip(s) != null))
            {
                var name = Param(s, CharacterSpec.StateName(s.id));
                Bool(ctl, name, false);
                var state = State(sm, s, Clip(s), spec);
                var t = When(sm.AddAnyStateTransition(state), p.actionIn);
                t.AddCondition(AnimatorConditionMode.If, 0f, name);
                if (dead != null) t.AddCondition(AnimatorConditionMode.IfNot, 0f, Param(dead, "Dead"));
                t.canTransitionToSelf = false;
                When(state.AddTransition(loco), p.actionOut).AddCondition(AnimatorConditionMode.IfNot, 0f, name);
            }
            if (dead != null)
            {
                var state = State(sm, dead, Clip(dead), spec);
                var t = When(sm.AddAnyStateTransition(state), p.deathIn);
                t.AddCondition(AnimatorConditionMode.If, 0f, Param(dead, "Dead"));
                t.canTransitionToSelf = false;
                When(state.AddTransition(loco), 0.25f).AddCondition(AnimatorConditionMode.IfNot, 0f, Param(dead, "Dead"));   // revive
            }

            EditorUtility.SetDirty(ctl);
            AssetDatabase.SaveAssets();
            report.controller = spec.ControllerPath;
            return ctl;
        }

        static string Param(Slot s, string fallback) => string.IsNullOrEmpty(s.parameter) || s.parameter == "-" ? fallback : s.parameter;

        static AnimatorState State(AnimatorStateMachine sm, Slot s, AnimationClip clip, CharacterSpec spec)
        {
            var state = sm.AddState(CharacterSpec.StateName(s.id));
            state.motion = clip;
            state.iKOnFeet = spec.Humanoid && s.wire != "jump_air";
            return state;
        }

        /// <summary>A transition on a condition: no exit time, a fixed duration in seconds.</summary>
        static AnimatorStateTransition When(AnimatorStateTransition t, float seconds)
        {
            t.hasExitTime = false;
            t.hasFixedDuration = true;
            t.duration = seconds;
            t.offset = 0f;
            return t;
        }

        /// <summary>A transition at the end of a one-shot: exit time as a share of the clip, a fixed duration in seconds.</summary>
        static AnimatorStateTransition Exit(AnimatorStateTransition t, float exitTime, float seconds)
        {
            t.hasExitTime = true;
            t.exitTime = exitTime;
            t.hasFixedDuration = true;
            t.duration = seconds;
            t.offset = 0f;
            return t;
        }

        static void Float(AnimatorController ctl, string name, float value) =>
            ctl.AddParameter(new AnimatorControllerParameter { name = name, type = AnimatorControllerParameterType.Float, defaultFloat = value });

        static void Bool(AnimatorController ctl, string name, bool value)
        {
            if (ctl.parameters.All(x => x.name != name))
                ctl.AddParameter(new AnimatorControllerParameter { name = name, type = AnimatorControllerParameterType.Bool, defaultBool = value });
        }

        static void Trigger(AnimatorController ctl, string name)
        {
            if (ctl.parameters.All(x => x.name != name))
                ctl.AddParameter(new AnimatorControllerParameter { name = name, type = AnimatorControllerParameterType.Trigger });
        }

        /// <summary>The prefab: the model with its Animator on the controller, the restyled materials, and the runtime
        /// bridge holding the measured speeds. Built again on every run: keep the game's own components on a parent
        /// object or a prefab variant.</summary>
        public static GameObject Prefab(CharacterSpec spec, CharacterImport.Result imported, AnimatorController ctl, CharacterReport report)
        {
            var go = (GameObject)PrefabUtility.InstantiatePrefab(imported.model);
            try
            {
                go.name = spec.name;
                // the character's own size sits on the prefab: the model file may serve other characters
                report.prefabScale = spec.height > 0f && report.height > 0.0001f ? spec.height / report.height : 1f;
                go.transform.localScale = Vector3.one * report.prefabScale;
                var animator = go.GetComponent<Animator>();
                if (animator == null) animator = go.AddComponent<Animator>();
                animator.avatar = imported.avatar;
                animator.runtimeAnimatorController = ctl;
                animator.applyRootMotion = false;   // every clip is in place: the game's motor moves the body
                CharacterImport.Restyle(spec, go, report);

                var bridge = go.GetComponent<CharacterAnimator>();
                if (bridge == null) bridge = go.AddComponent<CharacterAnimator>();
                var tiers = report.slots.Where(s => s.wire == "locomotion" && s.speed >= 0f).OrderBy(s => s.speed).ToList();
                var so = new SerializedObject(bridge);
                Fill(so.FindProperty("locomotionSlots"), tiers.Count, (e, i) => e.stringValue = tiers[i].id);
                Fill(so.FindProperty("locomotionSpeeds"), tiers.Count, (e, i) => e.floatValue = tiers[i].speed);
                so.ApplyModifiedPropertiesWithoutUndo();

                var prefab = PrefabUtility.SaveAsPrefabAsset(go, spec.PrefabPath, out var saved);
                if (!saved || prefab == null) throw new Exception($"could not save {spec.PrefabPath}");
                report.prefab = spec.PrefabPath;
                return prefab;
            }
            finally { UnityEngine.Object.DestroyImmediate(go); }
        }

        static void Fill(SerializedProperty array, int count, Action<SerializedProperty, int> set)
        {
            array.arraySize = count;
            for (var i = 0; i < count; i++) set(array.GetArrayElementAtIndex(i), i);
        }

        /// <summary>Reads the saved controller and prefab back from disk and checks them against the measurements.</summary>
        public static void Verify(CharacterSpec spec, CharacterImport.Result imported, CharacterReport report)
        {
            AssetDatabase.SaveAssets();
            AssetDatabase.ImportAsset(spec.ControllerPath, ImportAssetOptions.ForceUpdate);
            var ctl = AssetDatabase.LoadAssetAtPath<AnimatorController>(spec.ControllerPath);
            var sm = ctl.layers[0].stateMachine;
            var loco = sm.states.Select(s => s.state).FirstOrDefault(s => s.name == Locomotion);
            var tree = loco != null ? loco.motion as BlendTree : null;
            var worst = 0f;
            var lines = new List<string>();
            var locomotion = report.slots.Where(s => s.wire == "locomotion").ToList();
            foreach (var row in locomotion)
            {
                var clip = imported.clips.TryGetValue(row.id, out var c) ? c : null;
                var child = tree != null && clip != null ? tree.children.Where(ch => ch.motion == clip).Select(ch => (float?)ch.threshold).FirstOrDefault() : null;
                if (child == null || row.speed < 0f) { worst = float.MaxValue; lines.Add($"{row.id}: {(row.speed < 0f ? "no speed" : "not in the tree")}"); continue; }
                row.threshold = child.Value;
                worst = Mathf.Max(worst, Mathf.Abs(child.Value - row.speed));
                lines.Add($"{row.id} {child.Value:0.###}={row.speed:0.###}");
            }
            var unmeasured = locomotion.Where(r => r.speedSource == "none").Select(r => r.id).ToList();
            report.Check("ground speed", unmeasured.Count == 0, unmeasured.Count == 0
                ? string.Join(", ", locomotion.Select(r => $"{r.id} {r.speed:0.00} m/s ({r.speedSource})"))
                : $"not measurable for {string.Join(", ", unmeasured)} (no foot found on the ground): give the speed in the spec (\"speed\") or name the feet (generic.feet)");
            report.Check("thresholds = measured speeds", tree != null && locomotion.Count > 0 && worst < 0.0005f,
                tree == null ? "no Locomotion blend tree" : string.Join(", ", lines));
            var rising = locomotion.Where(r => r.speed >= 0f).Select(r => r.speed).ToList();
            var order = spec.Wired("locomotion").Select(s => report.Slot(s.id)).Where(r => r != null && r.speed >= 0f).Select(r => r.speed).ToList();
            if (!order.SequenceEqual(order.OrderBy(v => v)))
                report.warnings.Add("the locomotion clips are not in rising speed order as listed (walk slower than run?): check the slots' clips");
            if (rising.Distinct().Count() != rising.Count)
                report.Check("thresholds differ", false, "two locomotion clips have the same speed: a 1D tree needs each at its own threshold");

            // every transition a fixed duration
            var all = sm.anyStateTransitions.Concat(sm.states.SelectMany(s => s.state.transitions)).ToList();
            var loose = all.Count(t => !t.hasFixedDuration);
            report.Check("fixed-duration transitions", loose == 0, $"{all.Count - loose} of {all.Count} transitions have a fixed duration in seconds");

            // every state has its clip
            var empty = sm.states.Where(s => s.state.motion == null).Select(s => s.state.name).ToList();
            report.Check("states", empty.Count == 0, empty.Count == 0
                ? string.Join(", ", sm.states.Select(s => s.state.name)) : $"no motion in {string.Join(", ", empty)}");

            // the clips play on this model
            if (spec.Humanoid)
            {
                var notHuman = imported.clips.Where(kv => !kv.Value.isHumanMotion).Select(kv => kv.Key).ToList();
                report.Check("humanoid clips", notHuman.Count == 0, notHuman.Count == 0 ? $"{imported.clips.Count} clips are Humanoid motion" : $"not Humanoid: {string.Join(", ", notHuman)}");
            }
            else
            {
                var paths = new HashSet<string>(imported.model.GetComponentsInChildren<Transform>(true).Select(t => AnimationUtility.CalculateTransformPath(t, imported.model.transform)));
                var bad = new List<string>();
                foreach (var kv in imported.clips)
                {
                    var bindings = AnimationUtility.GetCurveBindings(kv.Value);
                    var bound = bindings.Count(b => paths.Contains(b.path));
                    if (bindings.Length == 0 || bound < bindings.Length * 0.9f) bad.Add($"{kv.Key} {bound}/{bindings.Length}");
                }
                report.Check("generic clips bind", bad.Count == 0, bad.Count == 0 ? $"{imported.clips.Count} clips move bones this model has" : $"curves with no bone in the model: {string.Join(", ", bad)}");
            }

            // in place, and loops that close
            var travels = report.slots.Where(r => r.wire == "locomotion" && r.travel > Mathf.Max(0.05f, 0.05f * report.height)).ToList();
            report.Check("in place", travels.Count == 0, travels.Count == 0 ? "no locomotion clip carries the hips away"
                : $"{string.Join(", ", travels.Select(r => $"{r.id} travels {r.travel:0.00} m/s"))}: v1 needs in-place clips (Mixamo: tick In Place; or remove the travel in Blender)");
            // one-shots too: a roll, dash or attack that carries the hips away moves the body off its collider, and it
            // snaps back when the state ends (the prefab applies no root motion; the motor moves the body)
            foreach (var r in report.slots.Where(r => r.wire == "trigger" && r.travel * r.length > Mathf.Max(0.1f, 0.1f * report.height / 1.8f)))
                report.warnings.Add($"{r.id} ({r.clip}) carries root motion: its hips travel {r.travel * r.length:0.00} m in {r.length:0.00} s, and the body " +
                    "snaps back when it ends. Take the pack's in-place copy, or have the motor move the body that far over the clip (references/unity-wiring.md, \"Root motion\")");
            foreach (var r in report.slots.Where(r => r.seam > Mathf.Max(0.02f, 0.02f * report.height)))
                report.warnings.Add($"{r.id}: the loop does not close ({r.seam * 100f:0.0} cm between its last and first frame)");

            // events as imported: the importer takes 0..1, the clip holds seconds
            foreach (var kv in imported.clips)
            {
                var row = report.Slot(kv.Key);
                if (row != null) row.events = AnimationUtility.GetAnimationEvents(kv.Value).Length;
            }
            var steps = spec.slots.Where(s => s.footsteps).Select(s => report.Slot(s.id)).Where(r => r != null).ToList();
            if (steps.Count > 0)
            {
                // the importer takes an event's time as 0..1 along the clip; the imported clip holds seconds
                var off = new List<string>();
                foreach (var r in steps.Where(r => r.footsteps.Length > 0))
                {
                    var clip = imported.clips[r.id];
                    var got = AnimationUtility.GetAnimationEvents(clip).Where(e => e.functionName == "OnFootstep").Select(e => e.time / clip.length).OrderBy(t => t).ToList();
                    var want = r.footsteps.OrderBy(t => t).ToList();
                    if (got.Count != want.Count || got.Where((t, i) => Mathf.Abs(t - want[i]) > 0.035f).Any())
                        off.Add($"{r.id}: wanted {string.Join(" ", want.Select(t => t.ToString("0.00")))}, the clip has {string.Join(" ", got.Select(t => t.ToString("0.00")))}");
                }
                var none = steps.Where(r => r.footsteps.Length == 0).Select(r => r.id).ToList();
                report.Check("footstep events", off.Count == 0, off.Count == 0
                    ? string.Join(", ", steps.Select(r => $"{r.id} at {string.Join(" ", r.footsteps.Select(t => t.ToString("0.00")))}"))
                    : string.Join("; ", off));
                if (none.Count > 0) report.warnings.Add($"no footstep found in {string.Join(", ", none)} (no foot leaves the ground, or the rig has no feet)");
            }

            // the prefab as saved
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(spec.PrefabPath);
            var animator = prefab != null ? prefab.GetComponent<Animator>() : null;
            var okPrefab = animator != null && animator.runtimeAnimatorController == ctl && prefab.GetComponent<CharacterAnimator>() != null
                && (!spec.Humanoid || animator.avatar == imported.avatar);
            report.Check("prefab", okPrefab, okPrefab ? $"{spec.PrefabPath}: Animator on {spec.ControllerPath}, CharacterAnimator bridge" : "the saved prefab lost its Animator, controller, avatar or bridge");
            var shaders = prefab != null ? prefab.GetComponentsInChildren<Renderer>(true).SelectMany(r => r.sharedMaterials).Where(m => m != null).ToList() : new List<Material>();
            var broken = shaders.Where(m => m.shader == null || m.shader.name == "Hidden/InternalErrorShader").Select(m => m.name).ToList();
            report.Check("materials", shaders.Count > 0 && broken.Count == 0, broken.Count == 0
                ? string.Join(", ", shaders.Distinct().Select(m => $"{m.name} ({m.shader.name})")) : $"error shader (magenta) on {string.Join(", ", broken)}");
        }
    }
}
