// Builds a character's Animator Controller and prefab from its spec and its measured clips.
//
// The parameter contract (the same for every genre; the runtime side is Assets/Scripts/Characters/CharacterAnimator.cs).
// A controller holds only the parameters its set needs:
//   Speed          float    the body's speed over the ground, m/s at prefab scale 1   set by the game's motor (Move)
//   MoveX, MoveZ   float    the body's velocity in its own axes (x right, z forward)  Move(velocity)   (with strafes)
//   MotionSpeed    float    playback rate of the locomotion clips, 1 by default       set by CharacterAnimator.Move
//   Grounded       bool     true on the ground (default true)                         motor   (with a jump clip)
//   VerticalSpeed  float    m/s, up is positive                                       motor   (with a jump clip)
//   Jump           trigger  plays jump_start                                          motor   (with jump_start)
//   Crouch         bool     the Crouch tree instead of Locomotion                     motor   (with crouch clips)
//   TurnLeft/Right trigger  turn in place from a standing Locomotion                  TurnInPlace(degrees)
//   <Parameter>    trigger  one per "trigger" slot: Attack, Hit, HitBack, Roll ...     game
//   <Parameter>    trigger  one per "action" parameter on a layer: Attack (a combo), Shoot, Reload
//   <Parameter>    bool     one per "hold" slot: Victory, Sit ...                     game
//   Dead           bool     true plays a death and holds its last pose                game    (with a death clip)
//   DeathIndex     int      which death, when there are several                       CharacterAnimator (at random)
//
// The base layer:
//   Locomotion     a blend tree: 1D on Speed (idle at 0, every other clip at its MEASURED ground speed), or, with
//                  strafes, Freeform Directional 2D on MoveX, MoveZ (idle at the centre, every clip at its MEASURED
//                  velocity; a right side made from the left one is mirrored). Every child gets the cycle offset that
//                  lands its left foot with the walk's
//   Crouch         a 1D tree on Speed, while Crouch is true
//   TurnLeft/Right from a standing Locomotion; the clip's root rotation goes to the motor
//   JumpStart -> JumpAir -> JumpLand -> Locomotion   (Jump; Grounded false; Grounded true; exit time, or at once
//                  when Speed is above 0.1). The start skips its wind-up and takes the profile's jumpStart seconds;
//                  the landing starts just before its squash: both found from the hips (CharacterMeasure.Jump)
//   one state per trigger slot, from Any State, back to Locomotion by exit time
//   one state per hold slot, from Any State while its bool is true
//   Death (Death2 ...) from Any State while Dead is true, no way out but Dead = false
// Each spec layer (the upper body): an AvatarMask built here (a sub-asset of the controller), an Empty default state
// that lets the base layer show, and one state per action slot from Empty on its trigger; the actions on one
// parameter chain into a combo (Attack -> Attack2 -> Attack3, each on Attack, taken at once: the bridge only fires it
// inside the measured combo window). Dead sends the layer back to Empty.
// Every transition has a fixed duration in seconds (the spec's profile). A state is named after its slot: jump_start
// is "JumpStart".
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
        public const string Crouch = "Crouch";
        public const string Empty = "Empty";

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
            if (spec.Humanoid)
            {
                // the base layer's IK pass: the bridge holds planted feet while a standing action plays (OnAnimatorIK)
                var baseLayers = ctl.layers;
                baseLayers[0].iKPass = true;
                ctl.layers = baseLayers;
            }
            var sm = ctl.layers[0].stateMachine;
            AnimationClip Clip(Slot s) => s != null && imported.clips.TryGetValue(s.id, out var c) ? c : null;

            // --- locomotion: each clip at its measured ground speed (1D) or velocity (2D) --------------------------
            Float(ctl, "Speed", 0f);
            Float(ctl, "MotionSpeed", 1f);
            var moving = spec.slots.Where(s => (s.wire == "locomotion" || s.wire == "strafe") && Clip(s) != null)
                .Select(s => new { slot = s, clip = Clip(s), row = report.Slot(s.id) })
                .Where(t => t.row != null && t.row.speed >= 0f).OrderBy(t => t.row.speed).ToList();
            var twoD = moving.Any(t => t.slot.wire == "strafe");
            var loco = ctl.CreateBlendTreeInController(Locomotion, out var tree, 0);
            tree.useAutomaticThresholds = false;
            var reference = ReferenceGait(report);
            if (twoD)
            {
                Float(ctl, "MoveX", 0f);
                Float(ctl, "MoveZ", 0f);
                tree.blendType = BlendTreeType.FreeformDirectional2D;
                tree.blendParameter = "MoveX";
                tree.blendParameterY = "MoveZ";
                tree.children = moving.Select(t => new ChildMotion
                {
                    motion = t.clip, timeScale = 1f, directBlendParameter = "Speed",
                    position = t.row.speed <= 0f ? Vector2.zero : t.row.velocity,
                    cycleOffset = t.row.cycleOffset = CycleOffset(reference, t.row),
                }).ToArray();
            }
            else
            {
                tree.blendType = BlendTreeType.Simple1D;
                tree.blendParameter = "Speed";
                tree.children = moving.Select(t => new ChildMotion
                {
                    motion = t.clip, timeScale = 1f, threshold = t.row.speed, directBlendParameter = "Speed",
                    cycleOffset = t.row.cycleOffset = CycleOffset(reference, t.row),
                }).ToArray();
            }
            loco.speedParameterActive = true;
            loco.speedParameter = "MotionSpeed";
            loco.iKOnFeet = spec.Humanoid;   // Humanoid: the feet go back to where the clip put them after retargeting
            sm.defaultState = loco;

            var deaths = spec.Wired("death").Where(s => Clip(s) != null).ToList();
            var dead = deaths.Count > 0 ? CharacterSpec.ParameterOf(deaths[0]) : null;
            if (dead != null) Bool(ctl, dead, false);
            void NotDead(AnimatorStateTransition t) { if (dead != null) t.AddCondition(AnimatorConditionMode.IfNot, 0f, dead); }

            // --- crouch: a second tree on Speed -------------------------------------------------------------------
            var crouching = spec.Wired("crouch").Where(s => Clip(s) != null)
                .Select(s => new { slot = s, clip = Clip(s), row = report.Slot(s.id) }).Where(t => t.row != null && t.row.speed >= 0f)
                .OrderBy(t => t.row.speed).ToList();
            AnimatorState crouch = null;
            if (crouching.Count > 0)
            {
                Bool(ctl, "Crouch", false);
                crouch = ctl.CreateBlendTreeInController(Crouch, out var ctree, 0);
                ctree.blendType = BlendTreeType.Simple1D;
                ctree.blendParameter = "Speed";
                ctree.useAutomaticThresholds = false;
                ctree.children = crouching.Select(t => new ChildMotion { motion = t.clip, timeScale = 1f, threshold = t.row.speed, directBlendParameter = "Speed" }).ToArray();
                crouch.iKOnFeet = spec.Humanoid;
                var down = When(loco.AddTransition(crouch), p.actionIn);
                down.AddCondition(AnimatorConditionMode.If, 0f, "Crouch");
                NotDead(down);
                When(crouch.AddTransition(loco), p.actionIn).AddCondition(AnimatorConditionMode.IfNot, 0f, "Crouch");
            }

            // --- turn in place: from a standing Locomotion; the root rotation is the motor's ------------------------
            foreach (var s in spec.Wired("turn").Where(s => Clip(s) != null))
            {
                var name = CharacterSpec.ParameterOf(s);
                Trigger(ctl, name);
                var state = State(sm, s, Clip(s), spec);
                var t = When(loco.AddTransition(state), p.actionIn);
                t.AddCondition(AnimatorConditionMode.If, 0f, name);
                t.AddCondition(AnimatorConditionMode.Less, 0.1f, "Speed");
                NotDead(t);
                Exit(state.AddTransition(loco), 0.9f, p.actionOut);
            }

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
                var name = CharacterSpec.ParameterOf(s);
                Trigger(ctl, name);
                var state = State(sm, s, Clip(s), spec);
                var isHit = IsReaction(s.id);
                var t = When(sm.AddAnyStateTransition(state), isHit ? p.hitIn : p.actionIn);
                t.AddCondition(AnimatorConditionMode.If, 0f, name);
                NotDead(t);
                t.canTransitionToSelf = isHit;   // a second hit starts the reaction again; a second attack waits
                // back to where the body was: crouched stays crouched
                if (crouch != null) Exit(state.AddTransition(crouch), p.actionExit, p.actionOut).AddCondition(AnimatorConditionMode.If, 0f, "Crouch");
                Exit(state.AddTransition(loco), p.actionExit, p.actionOut);
            }
            foreach (var s in spec.Wired("hold").Where(s => Clip(s) != null))
            {
                var name = CharacterSpec.ParameterOf(s);
                Bool(ctl, name, false);
                var state = State(sm, s, Clip(s), spec);
                var t = When(sm.AddAnyStateTransition(state), p.actionIn);
                t.AddCondition(AnimatorConditionMode.If, 0f, name);
                NotDead(t);
                t.canTransitionToSelf = false;
                When(state.AddTransition(loco), p.actionOut).AddCondition(AnimatorConditionMode.IfNot, 0f, name);
            }
            if (deaths.Count > 1) ctl.AddParameter(new AnimatorControllerParameter { name = "DeathIndex", type = AnimatorControllerParameterType.Int, defaultInt = 0 });
            for (var i = 0; i < deaths.Count; i++)
            {
                var state = State(sm, deaths[i], Clip(deaths[i]), spec);
                var t = When(sm.AddAnyStateTransition(state), p.deathIn);
                t.AddCondition(AnimatorConditionMode.If, 0f, dead);
                if (deaths.Count > 1) t.AddCondition(AnimatorConditionMode.Equals, i, "DeathIndex");
                t.canTransitionToSelf = false;
                When(state.AddTransition(loco), 0.25f).AddCondition(AnimatorConditionMode.IfNot, 0f, dead);   // revive
            }

            // --- layers: a mask, an Empty state, the actions (a combo on one parameter) -------------------------------
            for (var li = 0; li < spec.layers.Length; li++)
            {
                var spec_layer = spec.layers[li];
                var mask = Mask(spec, spec_layer);
                AssetDatabase.AddObjectToAsset(mask, ctl);
                ctl.AddLayer(spec_layer.name);
                var all = ctl.layers;   // a copy: set it back
                var at = all.Length - 1;
                all[at].avatarMask = mask;
                all[at].defaultWeight = spec_layer.weight;
                all[at].blendingMode = spec_layer.blending == "additive" ? AnimatorLayerBlendingMode.Additive : AnimatorLayerBlendingMode.Override;
                all[at].iKPass = false;
                ctl.layers = all;
                var lsm = ctl.layers[at].stateMachine;
                var empty = lsm.AddState(Empty);
                lsm.defaultState = empty;
                var actions = spec_layer.slots.Select(spec.Slot).Where(s => s != null && Clip(s) != null).ToList();
                foreach (var group in actions.GroupBy(CharacterSpec.ParameterOf))
                {
                    Trigger(ctl, group.Key);
                    AnimatorState previous = null;
                    foreach (var s in group)
                    {
                        var state = State(lsm, s, Clip(s), spec);
                        state.iKOnFeet = false;
                        // the first from Empty; each next one from the one before, at once (the bridge fires the trigger
                        // only inside the combo window the measurement found)
                        var t = When((previous ?? empty).AddTransition(state), previous == null ? p.LayerIn : p.actionIn);
                        t.AddCondition(AnimatorConditionMode.If, 0f, group.Key);
                        NotDead(t);
                        Exit(state.AddTransition(empty), p.actionExit, p.LayerOut);
                        previous = state;
                    }
                }
                if (dead != null)
                {
                    var t = When(lsm.AddAnyStateTransition(empty), p.deathIn);
                    t.AddCondition(AnimatorConditionMode.If, 0f, dead);
                    t.canTransitionToSelf = false;
                }
                if (spec_layer.fullBodyWhenStill)
                {
                    // the same states on the whole body, synced to the masked layer: the bridge gives it weight 1 while
                    // the body stands (a standing attack keeps its step and pelvis turn) and 0 while it moves
                    var source = ctl.layers.Length - 1;
                    var still = new AnimatorControllerLayer
                    {
                        name = spec_layer.name + Layer.StillSuffix, defaultWeight = 0f, syncedLayerIndex = source,
                        // its IK pass: the bridge holds planted feet while a standing action plays (OnAnimatorIK)
                        blendingMode = AnimatorLayerBlendingMode.Override, iKPass = spec.Humanoid,
                        stateMachine = new AnimatorStateMachine { name = spec_layer.name + Layer.StillSuffix, hideFlags = HideFlags.HideInHierarchy },
                    };
                    AssetDatabase.AddObjectToAsset(still.stateMachine, ctl);
                    foreach (var st in lsm.states.Where(x => x.state.motion != null)) still.SetOverrideMotion(st.state, st.state.motion);
                    ctl.AddLayer(still);
                }
            }

            EditorUtility.SetDirty(ctl);
            AssetDatabase.SaveAssets();
            report.controller = spec.ControllerPath;
            return ctl;
        }

        /// <summary>Hits and staggers: a new one starts the reaction again, and the bridge sends the action layers back
        /// to Empty (CharacterAnimator.IsReaction holds the same rule).</summary>
        public static bool IsReaction(string slotId) => slotId.StartsWith("hit", StringComparison.Ordinal) || slotId == "stagger";

        /// <summary>The one-shots during which the body stays where it is (CharacterAnimator.IsActing): attacks, shots,
        /// reloads, hits, deaths, interactions and pick-ups. A roll, a jump or a turn moves the body: not these.</summary>
        public static bool IsActingSlot(string slotId) =>
            slotId.StartsWith("attack", StringComparison.Ordinal) || slotId.StartsWith("death", StringComparison.Ordinal)
            || IsReaction(slotId) || slotId == "shoot" || slotId == "reload" || slotId == "reload_empty" || slotId == "melee"
            || slotId == "interact" || slotId == "pickup" || slotId == "draw" || slotId == "holster";

        /// <summary>The walk (else the slowest moving clip with footsteps): every other child of a tree is offset so that
        /// its left foot lands when this one's does.</summary>
        public static SlotReport ReferenceGait(CharacterReport report)
        {
            var moving = report.slots.Where(r => (r.wire == "locomotion" || r.wire == "strafe") && r.footsteps.Length > 0 && r.speed > 0f).ToList();
            return moving.FirstOrDefault(r => r.id == "walk") ?? moving.OrderBy(r => r.speed).FirstOrDefault();
        }

        /// <summary>The cycle offset that lands a child's left foot (foot 0) when the reference's does: the child plays
        /// at the tree's normalized time plus this.</summary>
        static float CycleOffset(SlotReport reference, SlotReport row)
        {
            float Left(SlotReport r)
            {
                for (var i = 0; i < r.footsteps.Length; i++) if (r.footstepFeet[i] == 0) return r.footsteps[i];
                return -1f;
            }
            if (reference == null || row == reference) return 0f;
            float a = Left(row), b = Left(reference);
            if (a < 0f || b < 0f) return 0f;
            var c = Mathf.Repeat(a - b, 1f);
            return c > 0.995f ? 0f : c;
        }

        /// <summary>The AvatarMask of a layer: only the body parts it names play from it.</summary>
        static AvatarMask Mask(CharacterSpec spec, Layer layer)
        {
            var mask = new AvatarMask { name = $"{spec.name}_{layer.name}" };
            var parts = Enum.GetNames(typeof(AvatarMaskBodyPart)).Where(n => n != nameof(AvatarMaskBodyPart.LastBodyPart)).ToList();
            var unknown = layer.mask.Where(m => !parts.Contains(m)).ToList();
            if (unknown.Count > 0) throw new Exception($"layer {layer.name}: no body part named {string.Join(", ", unknown)} (AvatarMaskBodyPart: {string.Join(", ", parts)})");
            if (!spec.Humanoid) throw new Exception($"layer {layer.name}: a mask of body parts needs a Humanoid rig; a Generic rig plays its actions on the base layer (move the slots out of \"layers\")");
            foreach (var n in parts)
            {
                var part = (AvatarMaskBodyPart)Enum.Parse(typeof(AvatarMaskBodyPart), n);
                mask.SetHumanoidBodyPartActive(part, layer.mask.Contains(n));
            }
            return mask;
        }

        static AnimatorState State(AnimatorStateMachine sm, Slot s, AnimationClip clip, CharacterSpec spec)
        {
            var state = sm.AddState(CharacterSpec.StateName(s.id));
            state.motion = clip;
            // the tags CharacterAnimator.IsActing reads (the body does not travel while one plays) and CharacterGear
            // acts on: Use (a held weapon is used: a holstered prop comes to the hand), Action (any other one-shot that
            // roots the body: a hit, a death, an interaction, a pick-up)
            if (s.id.StartsWith("attack", StringComparison.Ordinal) || s.id == "shoot" || s.id == "reload" || s.id == "melee")
                state.tag = CharacterGear.UseTag;
            else if (IsActingSlot(s.id))
                state.tag = CharacterAnimator.ActionTag;
            // foot IK on every base-layer state, the air loop too: a transition between a state with it and one
            // without snaps the feet when it ends (gate C22 found 7.6 cm in one frame at JumpStart -> JumpAir)
            state.iKOnFeet = spec.Humanoid;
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
                Gear(spec, imported, go, animator, report);   // before the restyle: a prop's materials are restyled too
                CharacterImport.Restyle(spec, go, report);

                var bridge = go.GetComponent<CharacterAnimator>();
                if (bridge == null) bridge = go.AddComponent<CharacterAnimator>();
                // every moving clip's measured speed (SpeedOf), the fastest forward one (MotionSpeed above it), how many
                // deaths (DeathIndex), the layers whose actions a reaction or a death interrupts
                var tiers = report.slots.Where(s => (s.wire == "locomotion" || s.wire == "strafe" || s.wire == "crouch") && s.speed >= 0f)
                    .OrderBy(s => s.speed).ToList();
                var forward = report.slots.Where(s => s.wire == "locomotion" && s.speed >= 0f).Select(s => s.speed).DefaultIfEmpty(0f).Max();
                var so = new SerializedObject(bridge);
                Fill(so.FindProperty("locomotionSlots"), tiers.Count, (e, i) => e.stringValue = tiers[i].id);
                Fill(so.FindProperty("locomotionSpeeds"), tiers.Count, (e, i) => e.floatValue = tiers[i].speed);
                so.FindProperty("topSpeed").floatValue = forward;
                so.FindProperty("deaths").intValue = spec.Wired("death").Count(s => imported.clips.ContainsKey(s.id));
                Fill(so.FindProperty("actionLayers"), spec.layers.Length, (e, i) => e.stringValue = spec.layers[i].name);
                var stills = spec.layers.Where(l => l.fullBodyWhenStill).Select(l => l.name + Layer.StillSuffix).ToList();
                Fill(so.FindProperty("stillLayers"), stills.Count, (e, i) => e.stringValue = stills[i]);
                // the triggers of the masked action layers: fired while the body moves, the legs keep walking under them
                var onLayers = spec.layers.SelectMany(l => l.slots).Select(spec.Slot).Where(x => x != null).Select(CharacterSpec.ParameterOf).Distinct().ToList();
                Fill(so.FindProperty("layerTriggers"), onLayers.Count, (e, i) => e.stringValue = onLayers[i]);
                var turn = report.slots.Where(r => r.wire == "turn" && Mathf.Abs(r.turnDegrees) > 1f).Select(r => Mathf.Abs(r.turnDegrees)).DefaultIfEmpty(90f).Min();
                so.FindProperty("turnDegrees").floatValue = turn;
                // diagonals and no side strafe: a side move turns the body onto a diagonal (CharacterAnimator.Move)
                var ids = new HashSet<string>(report.slots.Where(r => r.wire == "strafe" && r.speed > 0f).Select(r => r.id));
                so.FindProperty("sideByTurning").boolValue = ids.Any(x => x.Contains("fwd_")) && !ids.Any(x => x.EndsWith("_left") && !x.Contains("fwd_") && !x.Contains("back_"));
                so.ApplyModifiedPropertiesWithoutUndo();
                so.ApplyModifiedPropertiesWithoutUndo();

                var prefab = PrefabUtility.SaveAsPrefabAsset(go, spec.PrefabPath, out var saved);
                if (!saved || prefab == null) throw new Exception($"could not save {spec.PrefabPath}");
                report.prefab = spec.PrefabPath;
                return prefab;
            }
            finally { UnityEngine.Object.DestroyImmediate(go); }
        }

        // --- held props: hand sockets, the props on them, the grip pose ----------------------------------------------

        /// <summary>Hand sockets under the hand bones (placed in the hollow of the fist the grip clip makes), a holster
        /// socket on the right hip for a holstered prop, an instance of each prop (in its holster, or in its hand), and
        /// the grip pose of the fingers, all in a CharacterGear. No props: no gear.</summary>
        static void Gear(CharacterSpec spec, CharacterImport.Result imported, GameObject go, Animator animator, CharacterReport report)
        {
            var old = go.GetComponent<CharacterGear>();
            if (spec.props.Length == 0 || !spec.Humanoid || animator == null || !animator.isHuman)
            {
                if (old != null) UnityEngine.Object.DestroyImmediate(old);
                if (spec.props.Length > 0) report.Check("props", false, "held props need a Humanoid avatar (their sockets sit on the hand bones)");
                return;
            }
            var gear = old != null ? old : go.AddComponent<CharacterGear>();
            var sockets = new List<Transform>();
            var placed = new List<string>();
            foreach (var right in new[] { true, false })
            {
                var p = spec.props.FirstOrDefault(x => x.Right == right && imported.grips.ContainsKey(x.name));
                var fingers = CharacterGear.Fingers(animator, right);
                Quaternion[] pose = Array.Empty<Quaternion>();
                Transform socket;
                if (p != null && fingers.Length > 0)
                {
                    // the grip pose sampled on this body; the socket where that fist is hollow; then the bind pose back
                    var all = go.GetComponentsInChildren<Transform>(true);
                    var keep = all.Select(t => (t.localPosition, t.localRotation, t.localScale)).ToArray();
                    imported.grips[p.name].SampleAnimation(go, p.gripTime);
                    pose = fingers.Select(f => f.localRotation).ToArray();
                    var at = Fist(animator, right);
                    var hand = animator.GetBoneTransform(right ? HumanBodyBones.RightHand : HumanBodyBones.LeftHand);
                    Vector3 localPos = Vector3.zero;
                    Quaternion localRot = Quaternion.identity;
                    if (at.HasValue)
                    {
                        localPos = hand.InverseTransformPoint(at.Value.pos);
                        localRot = Quaternion.Inverse(hand.rotation) * at.Value.rot;
                    }
                    for (var i = 0; i < all.Length; i++) { all[i].localPosition = keep[i].Item1; all[i].localRotation = keep[i].Item2; all[i].localScale = keep[i].Item3; }
                    socket = at.HasValue ? NewSocket(hand, right ? CharacterGear.RightHand : CharacterGear.LeftHand, localPos, localRot) : Socket(animator, right);
                    gear.SetGrip(right, fingers, pose);
                    placed.Add($"{(right ? "right" : "left")} fingers grip as in {p.grip}, the socket in the fist they make");
                }
                else
                {
                    socket = Socket(animator, right);
                    gear.SetGrip(right, Array.Empty<Transform>(), Array.Empty<Quaternion>());
                }
                if (socket != null) sockets.Add(socket);
            }
            if (spec.props.Any(x => x.holster == "hip"))
            {
                var h = Holster(go, animator);
                if (h != null) sockets.Add(h);
            }
            if (spec.props.Any(x => x.holster == "chest"))
            {
                var chest = animator.GetBoneTransform(HumanBodyBones.UpperChest) ?? animator.GetBoneTransform(HumanBodyBones.Chest);
                if (chest != null) sockets.Add(NewSocket(chest, CharacterGear.Hidden, Vector3.zero, Quaternion.identity));
            }
            var backProp = spec.props.FirstOrDefault(x => x.holster == "back");
            if (backProp != null)
            {
                var b = BackSocket(go, animator, backProp.kind);
                if (b != null) sockets.Add(b);
            }
            if (spec.props.Any(x => x.holster == "belt"))
            {
                var b = BeltSocket(go, animator);
                if (b != null) sockets.Add(b);
            }
            gear.SetSockets(sockets.ToArray());
            foreach (var p in spec.props)
            {
                var home = p.Home;
                var socket = sockets.FirstOrDefault(x => x.name == home);
                if (socket == null) { report.Check($"prop {p.name}", false, $"no socket {home} (no bone for it on this avatar)"); continue; }
                // the prop's own file: its mesh axes are the socket's (+Y along the grip, +Z forward); no rig, no clips
                if (AssetImporter.GetAtPath(p.model) is ModelImporter mi)
                {
                    if (mi.bakeAxisConversion || mi.animationType != ModelImporterAnimationType.None || mi.importAnimation)
                    {
                        mi.bakeAxisConversion = false;
                        mi.animationType = ModelImporterAnimationType.None;
                        mi.importAnimation = false;
                        mi.SaveAndReimport();
                    }
                }
                var asset = AssetDatabase.LoadAssetAtPath<GameObject>(p.model);
                if (asset == null) { report.Check($"prop {p.name}", false, $"{p.model} did not import as a model"); continue; }
                var inst = (GameObject)PrefabUtility.InstantiatePrefab(asset, socket);
                inst.name = p.name;
                inst.transform.localPosition = Vector3.zero;
                inst.transform.localRotation = Quaternion.identity;
                inst.transform.localScale = Vector3.one;
                if (home == CharacterGear.Hidden) foreach (var r in inst.GetComponentsInChildren<Renderer>(true)) r.enabled = false;
                gear.SetHome(p.socket, home);
                placed.Add($"{p.name} on {home}" + (p.Holstered ? $", to {p.socket} to use it" : ""));
            }
            if (placed.Count > 0) report.warnings.Add($"held: {string.Join("; ", placed)}");
        }

        /// <summary>Where a fist made by the grip pose is hollow: halfway from the middle and ring knuckles to their
        /// curled tips; +Y from the little finger to the index, +Z from the wrist to the knuckles. Null without the bones.</summary>
        static (Vector3 pos, Quaternion rot)? Fist(Animator a, bool right)
        {
            Transform B(HumanBodyBones l, HumanBodyBones r) => a.GetBoneTransform(right ? r : l);
            var hand = B(HumanBodyBones.LeftHand, HumanBodyBones.RightHand);
            var index = B(HumanBodyBones.LeftIndexProximal, HumanBodyBones.RightIndexProximal);
            var middle = B(HumanBodyBones.LeftMiddleProximal, HumanBodyBones.RightMiddleProximal);
            var ring = B(HumanBodyBones.LeftRingProximal, HumanBodyBones.RightRingProximal);
            var little = B(HumanBodyBones.LeftLittleProximal, HumanBodyBones.RightLittleProximal);
            var mt = B(HumanBodyBones.LeftMiddleDistal, HumanBodyBones.RightMiddleDistal);
            var rt = B(HumanBodyBones.LeftRingDistal, HumanBodyBones.RightRingDistal);
            if (hand == null || index == null || middle == null || ring == null || little == null || mt == null || rt == null) return null;
            Vector3 Tip(Transform t) => t.position + (t.position - t.parent.position) * 0.6f;
            var knuckles = (middle.position + ring.position) * 0.5f;
            var tips = (Tip(mt) + Tip(rt)) * 0.5f;
            var y = (index.position - little.position).normalized;
            var z = Vector3.ProjectOnPlane(knuckles - hand.position, y).normalized;
            return ((knuckles + tips) * 0.5f, Quaternion.LookRotation(z, y));
        }

        static Transform NewSocket(Transform parent, string name, Vector3 localPos, Quaternion localRot)
        {
            var t = new GameObject(name).transform;
            t.SetParent(parent, false);
            t.localPosition = localPos;
            t.localRotation = localRot;
            return t;
        }

        /// <summary>The holster socket on the right hip: 17 cm below the hip joint on the outside of the thigh, where
        /// char_dress.py put the holster (the same rule: a ray from the side onto the dressed body); the barrel down,
        /// the grip back.</summary>
        static Transform Holster(GameObject go, Animator a)
        {
            var thigh = a.GetBoneTransform(HumanBodyBones.RightUpperLeg);
            var hips = a.GetBoneTransform(HumanBodyBones.Hips);
            if (thigh == null || hips == null) return null;
            var root = go.transform;
            var side = Vector3.ProjectOnPlane(thigh.position - hips.position, root.up).normalized;
            var height = thigh.position - root.up * 0.17f;   // 13 cm: the grip rode up into the hip as the thigh swung
            // the surface there: the dressed body's vertices near that height on the outside
            var best = height + side * 0.1f;
            var far = -1f;
            foreach (var r in go.GetComponentsInChildren<SkinnedMeshRenderer>())
            {
                var m = new Mesh();
                r.BakeMesh(m, true);
                foreach (var v in m.vertices)
                {
                    var w = r.transform.TransformPoint(v);
                    var d = w - height;
                    if (Mathf.Abs(Vector3.Dot(d, root.up)) > 0.02f || Vector3.ProjectOnPlane(d, side).magnitude > 0.05f) continue;
                    var out_ = Vector3.Dot(d, side);
                    if (out_ > far) { far = out_; best = w; }
                }
                UnityEngine.Object.DestroyImmediate(m);
            }
            var centre = best + side * 0.045f - root.up * 0.02f;
            var t = new GameObject(CharacterGear.Holster).transform;
            t.SetParent(thigh, false);
            t.SetPositionAndRotation(centre + root.up * 0.08f - root.forward * 0.075f, Quaternion.LookRotation(-root.up, root.forward));
            return t;
        }

        /// <summary>The outermost point of the dressed body (baked as it stands) along a direction from a point,
        /// within a radius of the line through it: where a socket rides on the clothes.</summary>
        static Vector3 Surface(GameObject go, Vector3 from, Vector3 dir, float radius)
        {
            var best = from;
            var far = float.MinValue;
            foreach (var r in go.GetComponentsInChildren<SkinnedMeshRenderer>())
            {
                var m = new Mesh();
                r.BakeMesh(m, true);
                foreach (var v in m.vertices)
                {
                    var w = r.transform.TransformPoint(v);
                    var d = w - from;
                    if (Vector3.ProjectOnPlane(d, dir).magnitude > radius) continue;
                    var out_ = Vector3.Dot(d, dir);
                    if (out_ > far) { far = out_; best = w; }
                }
                UnityEngine.Object.DestroyImmediate(m);
            }
            return far > float.MinValue ? best : from + dir * 0.12f;
        }

        /// <summary>BackSocket under the chest: a blade's grip over the right shoulder blade, the blade down across
        /// the back to the left hip, a staff across the shoulder blades 22 degrees off level; 11 cm off the clothes (14 for a staff) (4 cm:
        /// a landing's arch brought the back 2.2 cm into it).</summary>
        static Transform BackSocket(GameObject go, Animator a, string kind)
        {
            var chest = a.GetBoneTransform(HumanBodyBones.UpperChest) ?? a.GetBoneTransform(HumanBodyBones.Chest);
            if (chest == null) return null;
            var root = go.transform;
            var staff = kind == "staff";
            // a staff (its grip near its middle) across the shoulder blades, its top clear of the head
            // (steeper, the head came 3.9 cm into it in a hit), its foot clear of the thighs; a blade's grip over the
            // right shoulder blade
            var at = Surface(go, chest.position + root.right * (staff ? 0f : 0.07f), -root.forward, 0.03f);
            // grip to tip: a blade down to the left hip; a staff across the shoulder blades, its longer end up to the
            // right, 22 degrees off level (lower and steeper, the left buttock and thigh came 2.6 to 2.8 cm into it in a
            // jog or a crouch)
            var y = staff ? (root.up * 0.4f + root.right).normalized : (-root.up - root.right * 0.55f).normalized;
            var z = Vector3.Cross(y, root.forward).normalized;                    // the blade's width, along the back
            var t = new GameObject(CharacterGear.Back).transform;
            t.SetParent(chest, false);
            t.SetPositionAndRotation(at - root.forward * (staff ? 0.14f : 0.11f) + root.up * (staff ? 0.05f : 0.06f), Quaternion.LookRotation(z, y));
            return t;
        }

        /// <summary>BeltSocket_L under the left thigh: a tool hanging on the outside of the hip, its head down, 9 cm
        /// off the clothes and 2 cm under the hip joint; it swings with the thigh (on the hips, a fall's bent thigh came
        /// 4.9 cm into it; 7 cm off and 4 cm over the joint, a jump's lifted thigh brought it 2.6 cm into a hip-length
        /// coat, which moves with the spine).</summary>
        static Transform BeltSocket(GameObject go, Animator a)
        {
            var hips = a.GetBoneTransform(HumanBodyBones.Hips);
            var thigh = a.GetBoneTransform(HumanBodyBones.LeftUpperLeg);
            if (hips == null || thigh == null) return null;
            var root = go.transform;
            var side = Vector3.ProjectOnPlane(thigh.position - hips.position, root.up).normalized;
            var at = Surface(go, thigh.position + root.up * 0.03f, side, 0.04f);
            var t = new GameObject(CharacterGear.Belt).transform;
            t.SetParent(thigh, false);
            t.SetPositionAndRotation(at + side * 0.09f - root.up * 0.02f, Quaternion.LookRotation(root.forward, -root.up));
            return t;
        }

        /// <summary>A socket under a hand bone without a grip pose (no finger bones: a phone body): in front of the hand
        /// along the forearm, +Y toward the body's front.</summary>
        public static Transform Socket(Animator a, bool right)
        {
            var hand = a.GetBoneTransform(right ? HumanBodyBones.RightHand : HumanBodyBones.LeftHand);
            if (hand == null) return null;
            var lower = a.GetBoneTransform(right ? HumanBodyBones.RightLowerArm : HumanBodyBones.LeftLowerArm);
            var z = lower != null ? (hand.position - lower.position).normalized : hand.forward;
            var y = Vector3.ProjectOnPlane(a.transform.forward, z).normalized;
            var t = new GameObject(right ? CharacterGear.RightHand : CharacterGear.LeftHand).transform;
            t.SetParent(hand, false);
            t.SetPositionAndRotation(hand.position + z * 0.07f * a.transform.lossyScale.y, Quaternion.LookRotation(z, y));
            return t;
        }

        /// <summary>A velocity as a word: forward, forward-left, left ...</summary>
        public static string Direction(Vector2 v)
        {
            if (v.sqrMagnitude < 1e-6f) return "nowhere";
            string[] names = { "forward", "forward-right", "right", "back-right", "back", "back-left", "left", "forward-left" };
            var a = Mathf.Atan2(v.x, v.y) * Mathf.Rad2Deg;
            return names[Mathf.RoundToInt(Mathf.Repeat(a, 360f) / 45f) % 8];
        }

        /// <summary>Gate C13: a blend child sits within this share of its measured speed [P].</summary>
        public const float SpeedMargin = 0.05f;
        /// <summary>Below this speed (m/s), C13 compares against it instead (idle sits at 0).</summary>
        const float SpeedFloor = 0.1f;
        /// <summary>Gate C14: a moving clip goes the way its slot says within this many degrees [P].</summary>
        public const float DirectionDegrees = 10f;
        /// <summary>Gate C15: an in-place loop's hips travel at most this far per loop (m), an idle at most this fast
        /// (m/s), on a 1.80 m body [research section 5].</summary>
        public const float DriftPerLoop = 0.01f, IdleCreep = 0.01f;

        /// <summary>How far, in degrees, a strafe slot's measured velocity is from the way its name says.</summary>
        static float Off(string id, Vector2 v)
        {
            var x = id.Contains("left") ? -1f : id.Contains("right") ? 1f : 0f;
            var y = id.Contains("back") ? -1f : id.Contains("fwd") || x == 0f ? 1f : 0f;   // a gait without a side: ahead
            var want = new Vector2(x, y);
            return want.sqrMagnitude > 0f && v.sqrMagnitude > 0f ? Vector2.Angle(want, v) : 180f;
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
            var twoD = tree != null && tree.blendType == BlendTreeType.FreeformDirectional2D;
            var worst = 0f;      // the largest gap between a child's place and its measured speed, as a share of that speed
            var lines = new List<string>();
            var locomotion = report.slots.Where(s => s.wire == "locomotion" || s.wire == "strafe").ToList();
            foreach (var row in locomotion)
            {
                var clip = imported.clips.TryGetValue(row.id, out var c) ? c : null;
                var child = tree != null && clip != null ? tree.children.Where(ch => ch.motion == clip).Select(ch => (ChildMotion?)ch).FirstOrDefault() : null;
                if (child == null || row.speed < 0f) { worst = float.MaxValue; lines.Add($"{row.id}: {(row.speed < 0f ? "no speed" : "not in the tree")}"); continue; }
                row.cycleOffset = child.Value.cycleOffset;
                if (twoD)
                {
                    row.position = child.Value.position;
                    var want = row.speed <= 0f ? Vector2.zero : row.velocity;
                    row.threshold = row.position.magnitude;
                    worst = Mathf.Max(worst, (row.position - want).magnitude / Mathf.Max(SpeedFloor, want.magnitude));
                    lines.Add($"{row.id} ({row.position.x:0.00}, {row.position.y:0.00})" + (row.mirror ? " mirrored" : "") + (row.cycleOffset > 0f ? $" offset {row.cycleOffset:0.00}" : ""));
                }
                else
                {
                    row.threshold = child.Value.threshold;
                    worst = Mathf.Max(worst, Mathf.Abs(child.Value.threshold - row.speed) / Mathf.Max(SpeedFloor, row.speed));
                    lines.Add($"{row.id} {child.Value.threshold:0.###}={row.speed:0.###}" + (row.cycleOffset > 0f ? $" offset {row.cycleOffset:0.00}" : ""));
                }
            }
            var moving = report.slots.Where(s => s.wire == "locomotion" || s.wire == "strafe" || s.wire == "crouch").ToList();
            var unmeasured = moving.Where(r => r.speedSource == "none").Select(r => r.id).ToList();
            report.Check("ground speed", unmeasured.Count == 0, unmeasured.Count == 0
                ? string.Join(", ", moving.Select(r => $"{r.id} {r.speed:0.00} m/s ({r.speedSource}" + (r.wire == "strafe" ? $", toward {Direction(r.velocity)}" : "") + ")"))
                : $"not measurable for {string.Join(", ", unmeasured)} (no foot found on the ground): give the speed in the spec (\"speed\") or name the feet (generic.feet)");
            // the forward children of the tree must rise in speed (walk slower than run): a pack's "jog" may be a run
            var order = spec.Wired("locomotion").Select(s => report.Slot(s.id)).Where(r => r != null && r.speed >= 0f).Select(r => r.speed).ToList();
            var rising = order.SequenceEqual(order.OrderBy(v => v));
            report.Gate("C13", twoD ? "2D positions = measured velocities" : "thresholds = measured speeds", tree != null && locomotion.Count > 0 && worst <= SpeedMargin && rising,
                tree == null ? "no Locomotion blend tree" : worst == float.MaxValue ? "a child not placed" : $"largest gap {worst * 100f:0.0} %",
                $"<= {SpeedMargin * 100f:0} % of the measured speed; forward clips in rising speed",
                (rising ? "" : "the locomotion clips are not in rising speed order as listed (walk slower than run?): check the slots' clips. ") +
                (tree == null ? "" : string.Join(", ", lines)) + (worst > SpeedMargin ? ": run build to place the children at their measured speeds again" : ""));
            var places = locomotion.Where(r => r.speed >= 0f).Select(r => twoD ? (r.speed <= 0f ? Vector2.zero : r.velocity) : new Vector2(r.speed, 0f)).ToList();
            var twins = places.Where((v, i) => places.Skip(i + 1).Any(w => (v - w).magnitude < 0.01f)).Count();
            if (twins > 0)
                report.Check("thresholds differ", false, twoD ? "two children of the 2D tree sit at the same velocity: the tree needs each at its own place"
                    : "two locomotion clips have the same speed: a 1D tree needs each at its own threshold");
            // C14: every moving clip goes the way its slot says, as the Animator plays it: a strafe its side, a gait and a
            // crouch walk straight ahead (left is -x, back is -y)
            var going = report.slots.Where(r => (r.wire == "locomotion" || r.wire == "strafe" || r.wire == "crouch") && r.speed > 0f).ToList();
            if (going.Count > 0)
            {
                var wrong = going.Where(r => Off(r.id, r.velocity) > DirectionDegrees).Select(r => $"{r.id} goes {Direction(r.velocity)} ({Off(r.id, r.velocity):0} degrees off)").ToList();
                var top = going.OrderByDescending(r => Off(r.id, r.velocity)).First();
                report.Gate("C14", "directions", wrong.Count == 0, $"largest {Off(top.id, top.velocity):0.0} degrees ({top.id})", $"<= {DirectionDegrees:0} degrees from the slot's direction, through the Animator", wrong.Count == 0
                    ? string.Join(", ", going.Where(r => r.wire == "strafe").Select(r => $"{r.id} {Direction(r.velocity)}"))
                    : $"{string.Join(", ", wrong)}: a clip in the wrong slot, or a clip the Animator turns off its facing (build turns a forward gait straight with a rotation offset; a strafe: \"orientation\")");
            }

            // every transition of every layer a fixed duration; every state has its clip (a layer's Empty state lets
            // the layers below show and has none)
            var machines = ctl.layers.Select(l => l.stateMachine).ToList();
            var all = machines.SelectMany(m => m.anyStateTransitions.Concat(m.states.SelectMany(s => s.state.transitions))).ToList();
            var loose = all.Count(t => !t.hasFixedDuration);
            report.Check("fixed-duration transitions", loose == 0, $"{all.Count - loose} of {all.Count} transitions have a fixed duration in seconds");
            var states = machines.SelectMany((m, i) => m.states.Select(s => new { layer = i, s.state })).ToList();
            var empty = states.Where(x => x.state.motion == null && !(x.layer > 0 && x.state.name == Empty)).Select(x => x.state.name).ToList();
            report.Check("states", empty.Count == 0, empty.Count == 0
                ? string.Join("; ", ctl.layers.Select((l, i) => $"{l.name}: " + string.Join(", ", l.stateMachine.states.Select(s => s.state.name))))
                : $"no motion in {string.Join(", ", empty)}");
            for (var i = 1; i < ctl.layers.Length; i++)
            {
                var l = ctl.layers[i];
                if (l.syncedLayerIndex >= 0)
                {
                    var src = ctl.layers[l.syncedLayerIndex];
                    var motions = src.stateMachine.states.Count(st => st.state.motion != null && l.GetOverrideMotion(st.state) == st.state.motion);
                    var want = src.stateMachine.states.Count(st => st.state.motion != null);
                    report.Check($"layer {l.name}", l.avatarMask == null && motions == want && want > 0, $"synced to {src.name}, the whole body, " +
                        $"{motions} of {want} actions; weight from Speed by the bridge (1 standing, 0 moving)");
                    continue;
                }
                var m = l.avatarMask;
                var legs = new[] { AvatarMaskBodyPart.Root, AvatarMaskBodyPart.LeftLeg, AvatarMaskBodyPart.RightLeg, AvatarMaskBodyPart.LeftFootIK, AvatarMaskBodyPart.RightFootIK };
                var on = m == null ? new List<string>() : Enum.GetValues(typeof(AvatarMaskBodyPart)).Cast<AvatarMaskBodyPart>()
                    .Where(b => b != AvatarMaskBodyPart.LastBodyPart && m.GetHumanoidBodyPartActive(b)).Select(b => b.ToString()).ToList();
                var holds = m != null && legs.All(b => !m.GetHumanoidBodyPartActive(b));
                var specLayer = spec.layers.FirstOrDefault(x => x.name == l.name);
                var wantLegs = specLayer != null && specLayer.mask.Any(n => legs.Select(b => b.ToString()).Contains(n));
                report.Check($"layer {l.name}", m != null && l.defaultWeight > 0f && (holds || wantLegs), m == null ? "no AvatarMask"
                    : $"weight {l.defaultWeight:0.##}, {l.blendingMode}, mask: {string.Join(", ", on)}" + (holds ? "; the legs and the root keep the base layer" : ""));
            }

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
            // C15: an in-place loop leaves its hips where they started, and an idle does not creep
            var size = Mathf.Max(0.5f, report.height) / 1.8f;   // the limits are for a 1.80 m body
            var loops = report.slots.Where(r => (r.wire == "locomotion" || r.wire == "strafe" || r.wire == "crouch") && r.length > 0.05f).ToList();
            var travels = loops.Where(r => r.travel * r.length > DriftPerLoop * size || (r.speed == 0f && r.travel > IdleCreep * size)).ToList();
            var most = loops.OrderByDescending(r => r.travel * r.length).FirstOrDefault();
            report.Gate("C15", "root drift in place", travels.Count == 0,
                most == null ? "no loop" : $"largest {most.travel * most.length * 100f:0.00} cm per loop ({most.id})",
                $"<= {DriftPerLoop * 100f * size:0.0} cm per loop, idle <= {IdleCreep * size:0.00} m/s",
                travels.Count == 0 ? "the hips end each loop where they began (sampled on this body)"
                : $"{string.Join(", ", travels.Select(r => $"{r.id} travels {r.travel * r.length * 100f:0.0} cm per loop ({r.travel:0.000} m/s)"))}: v1 needs in-place clips (Mixamo: tick In Place; or remove the travel in Blender)");
            // one-shots too: a roll, dash or attack that carries the hips away moves the body off its collider, and it
            // snaps back when the state ends (the prefab applies no root motion; the motor moves the body)
            foreach (var r in report.slots.Where(r => (r.wire == "trigger" || r.wire == "action") && r.travel * r.length > Mathf.Max(0.1f, 0.1f * report.height / 1.8f)))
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
                    var frame = 1f / Mathf.Max(8, Mathf.RoundToInt(clip.length * clip.frameRate)) + 1e-3f;   // one frame, as a share of the clip
                    if (got.Count != want.Count || got.Where((t, i) => Mathf.Abs(t - want[i]) > frame).Any())
                        off.Add($"{r.id}: wanted {string.Join(" ", want.Select(t => t.ToString("0.00")))}, the clip has {string.Join(" ", got.Select(t => t.ToString("0.00")))}");
                }
                var none = steps.Where(r => r.footsteps.Length == 0).Select(r => r.id).ToList();
                report.Fixed("C19d", "footstep timing", off.Count == 0, off.Count == 0 ? $"{steps.Sum(r => r.footsteps.Length)} events on their landings" : $"{off.Count} clip(s) off",
                    "each OnFootstep within one frame of the landing measured on this body", off.Count == 0
                    ? string.Join(", ", steps.Select(r => $"{r.id} at {string.Join(" ", r.footsteps.Select(t => t.ToString("0.00")))}"))
                    : string.Join("; ", off));
                if (none.Count > 0) report.warnings.Add($"no footstep found in {string.Join(", ", none)} (no foot leaves the ground, or the rig has no feet)");
            }

            // the hit windows, contacts and combo windows the measurement found, on the clips as imported
            var acting = spec.slots.Where(s => !s.mirror).Select(s => report.Slot(s.id)).Where(r => r != null && r.measuredEvents.Count > 0).ToList();
            if (acting.Count > 0)
            {
                var lost = new List<string>();
                foreach (var r in acting)
                {
                    var on = AnimationUtility.GetAnimationEvents(imported.clips[r.id]).Where(e => e.functionName == "OnAnimEvent").Select(e => e.stringParameter).ToList();
                    lost.AddRange(r.measuredEvents.Where(e => !on.Contains(e.name)).Select(e => $"{r.id} {e.name}"));
                }
                // C19c: a hit window opens before it closes, its contact inside it
                var disorder = acting.Where(r =>
                {
                    float At(string n) => r.measuredEvents.Where(e => e.name == n).Select(e => e.time).DefaultIfEmpty(-1f).First();
                    float a = At("HitStart"), c = At("Contact"), b = At("HitEnd");
                    return a >= 0f && b >= 0f && (a >= b || (c >= 0f && (c < a - 1e-4f || c > b + 1e-4f)));
                }).Select(r => r.id).ToList();
                report.Fixed("C19c", "action event order", disorder.Count == 0, disorder.Count == 0 ? "in order" : $"{disorder.Count} out of order",
                    "HitStart < HitEnd, Contact between them", disorder.Count == 0 ? "" : $"out of order: {string.Join(", ", disorder)}");
                report.Check("action events", lost.Count == 0, lost.Count == 0
                    ? string.Join("; ", acting.Select(r => $"{r.id}: " + string.Join(" ", r.measuredEvents.Select(e => $"{e.name} {e.time:0.00}"))))
                    : $"not on the imported clips: {string.Join(", ", lost)}");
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
