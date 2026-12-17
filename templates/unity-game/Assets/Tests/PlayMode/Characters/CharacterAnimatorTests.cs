// The character gate in play mode: every prefab in Assets/Characters is driven through the CharacterAnimator bridge
// only, the way a game's motor drives it, and must reach each state of its set (on every layer), go the way it is
// moved, keep its legs under an upper-body action, and never play a state later than asked. Any error logged fails a
// test, so a clip event without a receiver is caught too.
//   python3 Scripts/forge.py test --platform PlayMode
// The assembly compiles only with the Unity Test Framework (com.unity.test-framework, added by forge.py setup).
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.TestTools;

namespace __PROJECT__.Characters.Tests
{
    public class CharacterAnimatorTests
    {
        const string None = "(no character yet)";

        static IEnumerable<string> Prefabs()
        {
#if UNITY_EDITOR
            var paths = UnityEditor.AssetDatabase.FindAssets("t:Prefab", new[] { "Assets/Characters" })
                .Select(UnityEditor.AssetDatabase.GUIDToAssetPath)
                .Where(p => UnityEditor.AssetDatabase.LoadAssetAtPath<GameObject>(p)?.GetComponent<CharacterAnimator>() != null)
                .OrderBy(p => p).ToArray();
            if (paths.Length > 0) return paths;
#endif
            return new[] { None };
        }

        GameObject go;
        CharacterAnimator character;
        Animator animator;
        readonly List<GameObject> spawned = new List<GameObject>();
        readonly List<string> log = new List<string>();

        [SetUp] public void Clock() => Time.captureDeltaTime = 1f / 60f;

        [TearDown]
        public void Clean()
        {
            Time.captureDeltaTime = 0f;
            foreach (var o in spawned) if (o != null) Object.Destroy(o);
            spawned.Clear();
            log.Clear();
        }

        GameObject Instantiate(string path, Vector3 at)
        {
#if UNITY_EDITOR
            var o = Object.Instantiate(UnityEditor.AssetDatabase.LoadAssetAtPath<GameObject>(path), at, Quaternion.identity);
            spawned.Add(o);
            o.GetComponent<Animator>().cullingMode = AnimatorCullingMode.AlwaysAnimate;
            return o;
#else
            return null;
#endif
        }

        IEnumerator Spawn(string path)
        {
            if (path == None) Assert.Ignore("no character prefab in Assets/Characters: run characters.py add first");
            go = Instantiate(path, Vector3.zero);
            character = go.GetComponent<CharacterAnimator>();
            animator = go.GetComponent<Animator>();
            Assert.NotNull(character, "no CharacterAnimator on the prefab");
            yield return null;
            yield return Reach("Locomotion");
        }

        [UnityTest]
        public IEnumerator Bridge_reaches_every_state([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            var steps = 0;
            character.Footstep += _ => steps++;
            // move at the fastest clip's own speed: Speed follows, the feet report their steps
            var top = character.TopSpeed;
            Assert.Greater(top, 0f, "no measured locomotion speed on the bridge");
            yield return Hold(1.5f, () => character.Move(top, Time.deltaTime));
            Assert.AreEqual(top / go.transform.lossyScale.y, animator.GetFloat("Speed"), 0.02f * top, "Speed did not follow the body");
            Assert.Greater(steps, 0, "no footstep events while moving");
            yield return Hold(0.6f, () => character.Move(0f, Time.deltaTime));

            if (character.Has("Jump"))
            {
                character.Jump();
                yield return Reach("JumpStart");
                character.SetGrounded(false, 5f);
                yield return Reach("JumpAir");
                character.SetGrounded(true);
                yield return Reach("JumpLand");
                yield return Reach("Locomotion");
            }
            if (character.Has("Crouch"))
            {
                character.Crouch = true;
                yield return Reach("Crouch");
                character.Crouch = false;
                yield return Reach("Locomotion");
            }
            foreach (var p in Triggers())   // every one-shot of the set, by its trigger: Attack, Hit, Roll, TurnLeft, ...
            {
                character.Trigger(p);
                yield return Reach(StateOf(p));
                yield return Settle();
            }
            if (character.Has("Dead"))
            {
                character.Dead = true;
                yield return ReachDeath();
                yield return Hold(3f, null);
                Assert.IsTrue(InDeath(), "the death did not hold");
                character.Dead = false;
                yield return Reach("Locomotion");
            }
            Debug.Log($"[characters] {path}: {string.Join(" > ", log)}");
        }

        [UnityTest]
        public IEnumerator Triggers_fired_while_dead_do_not_play_on_revive([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            if (!character.Has("Dead")) Assert.Ignore("this set has no death");
            var triggers = Triggers().ToList();
            // fired on the frame of the death, then while dead
            character.Attack();
            character.Hit();
            character.Dead = true;
            yield return ReachDeath();
            foreach (var p in triggers) character.Trigger(p);
            character.Jump();
            yield return Hold(0.5f, null);
            foreach (var p in triggers.Append("Jump").Where(character.Has))
                Assert.IsFalse(animator.GetBool(p), $"{p} is still set while dead: it would play on revive");
            Assert.IsFalse(character.ActionPlaying(), "an action layer still plays an action while dead");
            character.Dead = false;
            yield return Reach("Locomotion");
            yield return Never(triggers.Select(StateOf).Append("JumpStart"), 1.5f, "after revive");
        }

        [UnityTest]
        public IEnumerator Jump_in_the_air_is_dropped([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            if (!character.Has("Jump") || !character.Has("Grounded")) Assert.Ignore("this set has no jump");
            character.SetGrounded(false, -1f);   // walked off a ledge
            yield return Reach("JumpAir");
            character.Jump();
            yield return Hold(0.3f, null);
            Assert.IsFalse(animator.GetBool("Jump"), "Jump is still set in the air: it would play on landing");
            character.SetGrounded(true);
            yield return Never(new[] { "JumpStart" }, 1.5f, "after landing");
        }

        [UnityTest]
        public IEnumerator Jump_during_an_attack_is_dropped([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            if (!character.Has("Jump") || !character.Has("Attack")) Assert.Ignore("this set has no jump or no attack");
            character.Attack();
            yield return Reach("Attack");
            if (LayerOf("Attack") > 0) Assert.Ignore("the attack plays on an upper-body layer: the legs may jump under it");
            character.Jump();
            yield return Hold(0.1f, null);
            Assert.IsFalse(animator.GetBool("Jump"), "Jump is still set during the attack: it would play when the attack ends");
            yield return Reach("Locomotion");
            yield return Never(new[] { "JumpStart" }, 1f, "after the attack");
        }

        // --- the standard set: strafes, layers, combos, turns ---------------------------------------------------------

        [UnityTest]
        public IEnumerator Strafe_direction_matches_velocity([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            if (!character.Has("MoveX")) Assert.Ignore("this set has no strafes (a 1D Locomotion tree)");
            var feet = Feet(animator);
            if (feet.Length < 2) Assert.Ignore("no feet to read the ground from");
            var speed = character.SpeedOf("walk");
            Assert.Greater(speed, 0f, "no walk speed on the bridge");
            var steps = new List<int>();
            character.Footstep += f => steps.Add(f);
            // the motor's axes (the body may turn itself onto a diagonal): forward, the sides, back, the diagonals
            for (var k = 0; k < 8; k++)
            {
                var a = k * 45f * Mathf.Deg2Rad;
                var velocity = new Vector3(Mathf.Sin(a), 0f, Mathf.Cos(a)) * speed;
                yield return Hold(0.8f, () => character.Move(velocity, Time.deltaTime));
                // the planted feet ride the ground backward (world space): the body goes the other way
                var track = new List<Vector3>[feet.Length];
                for (var f = 0; f < feet.Length; f++) track[f] = new List<Vector3>();
                int right = 0, wrong = 0;
                for (var t = 0f; t < 2f; t += Time.deltaTime)
                {
                    steps.Clear();
                    character.Move(velocity, Time.deltaTime);
                    yield return null;
                    for (var f = 0; f < feet.Length; f++) track[f].Add(feet[f].position);
                    // a footstep names the foot that lands: the lower one (a mirrored clip has its feet swapped)
                    foreach (var f in steps.Where(x => x < 2))
                        if (feet[f].position.y <= feet[1 - f].position.y + 0.01f) right++; else wrong++;
                }
                var moves = new List<Vector2>();
                for (var f = 0; f < feet.Length; f++)
                {
                    var low = track[f].Min(p => p.y);
                    for (var i = 1; i < track[f].Count; i++)
                        if (track[f][i].y < low + 0.015f && track[f][i - 1].y < low + 0.015f)
                            moves.Add(new Vector2(track[f][i].x - track[f][i - 1].x, track[f][i].z - track[f][i - 1].z));
                }
                var name = Name(velocity);
                Assert.Greater(moves.Count, 4, $"no planted foot found moving {name}");
                var mean = moves.Aggregate(Vector2.zero, (sum, v) => sum + v).normalized;
                var along = Median(moves.Select(v => Vector2.Dot(v, mean)));
                var across = Median(moves.Select(v => Vector2.Dot(v, new Vector2(-mean.y, mean.x))));
                var body = -(mean * along + new Vector2(-mean.y, mean.x) * across) / Time.deltaTime;
                var want = new Vector2(velocity.x, velocity.z);
                var angle = Vector2.Angle(body, want);
                Debug.Log($"[characters] {path}: moved {name} at {speed:0.00} m/s, the feet say {body.magnitude:0.00} m/s, {angle:0} deg off; body turned {Vector3.SignedAngle(Vector3.forward, go.transform.forward, Vector3.up):0} deg; footsteps on the lower foot {right} of {right + wrong}");
                Assert.Less(angle, 20f, $"moved {name}, but the feet carry the body {angle:0} degrees off: a strafe clip in the wrong place of the 2D tree");
                Assert.AreEqual(speed, body.magnitude, 0.12f * speed, $"moved {name} at {speed:0.00} m/s, the feet go {body.magnitude:0.00} m/s");
                Assert.GreaterOrEqual(right, 2 * wrong, $"moved {name}: {wrong} footsteps named the foot in the air (a mirrored clip's feet not swapped?)");
            }
        }

        [UnityTest]
        public IEnumerator Standing_action_plays_full_body([ValueSource(nameof(Prefabs))] string path)
        {
            if (path == None) Assert.Ignore("no character prefab in Assets/Characters: run characters.py add first");
            var a = Instantiate(path, Vector3.zero);
            var b = Instantiate(path, new Vector3(4f, 0f, 0f));
            go = a;
            character = a.GetComponent<CharacterAnimator>();
            animator = a.GetComponent<Animator>();
            yield return null;
            var still = Enumerable.Range(1, animator.layerCount - 1).FirstOrDefault(l => animator.GetLayerName(l).EndsWith("Still"));
            if (still == 0) Assert.Ignore("this set has no full-body copy of an action layer");
            var trigger = Triggers().FirstOrDefault(p => LayerOf(StateOf(p)) == still - 1);
            if (trigger == null) Assert.Ignore("no action on the layer");
            var other = b.GetComponent<CharacterAnimator>();
            yield return Hold(0.5f, () => { character.Move(0f, Time.deltaTime); other.Move(0f, Time.deltaTime); });
            Assert.AreEqual(1f, animator.GetLayerWeight(still), 1e-3f, $"{animator.GetLayerName(still)} is not at full weight while the body stands");
            var animB = b.GetComponent<Animator>();
            var lower = new[] { HumanBodyBones.Hips, HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg, HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg };
            character.Trigger(trigger);
            var most = 0f;
            for (var t = 0f; t < 1f; t += Time.deltaTime)
            {
                character.Move(0f, Time.deltaTime);
                other.Move(0f, Time.deltaTime);
                yield return null;
                most = Mathf.Max(most, lower.Max(h => WorldAngle(animator, animB, h)));
            }
            Debug.Log($"[characters] {path}: {trigger} standing: hips and legs differ from a still body by {most:0.0} deg at most");
            Assert.Greater(most, 2f, $"{trigger} standing did not move the hips or the legs: the full-body layer does not play");
            // and when the body moves, the masked layer has it alone
            yield return Hold(0.6f, () => character.Move(character.SpeedOf("walk") > 0f ? character.SpeedOf("walk") : character.TopSpeed, Time.deltaTime));
            Assert.AreEqual(0f, animator.GetLayerWeight(still), 1e-3f, $"{animator.GetLayerName(still)} still plays while the body moves");
        }

        [UnityTest]
        public IEnumerator Upper_body_layer_keeps_the_legs([ValueSource(nameof(Prefabs))] string path)
        {
            if (path == None) Assert.Ignore("no character prefab in Assets/Characters: run characters.py add first");
            var a = Instantiate(path, Vector3.zero);
            var b = Instantiate(path, new Vector3(4f, 0f, 0f));
            go = a;
            character = a.GetComponent<CharacterAnimator>();
            animator = a.GetComponent<Animator>();
            yield return null;
            var action = Enumerable.Range(1, animator.layerCount - 1).FirstOrDefault(l => animator.GetLayerWeight(l) > 0f);
            if (action == 0) Assert.Ignore("this set has no action layer");
            Assert.AreEqual(1f, animator.GetLayerWeight(action), 1e-4f, $"layer {animator.GetLayerName(action)} does not play at full weight");
#if UNITY_EDITOR
            var ctl = Controller(animator);
            var mask = ctl.layers[action].avatarMask;
            Assert.NotNull(mask, $"layer {animator.GetLayerName(action)} has no AvatarMask");
            foreach (var part in new[] { AvatarMaskBodyPart.Root, AvatarMaskBodyPart.LeftLeg, AvatarMaskBodyPart.RightLeg, AvatarMaskBodyPart.LeftFootIK, AvatarMaskBodyPart.RightFootIK })
                Assert.IsFalse(mask.GetHumanoidBodyPartActive(part), $"the mask of {animator.GetLayerName(action)} lets it move {part}");
#endif
            var trigger = Triggers().FirstOrDefault(p => LayerOf(StateOf(p)) == action);
            if (trigger == null) Assert.Ignore("no action on the layer");
            var other = b.GetComponent<CharacterAnimator>();
            var legs = new[] { HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot, HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot };
            var arms = new[] { HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm, HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm, HumanBodyBones.Spine, HumanBodyBones.Chest };
            var animB = b.GetComponent<Animator>();
            var walk = character.SpeedOf("walk") > 0f ? character.SpeedOf("walk") : character.TopSpeed;
            // two bodies walk in step; one of them plays the action
            yield return Hold(1f, () => { character.Move(walk, Time.deltaTime); other.Move(walk, Time.deltaTime); });
            character.Trigger(trigger);
            float worstLeg = 0f, mostArm = 0f;
            for (var t = 0f; t < 0.8f; t += Time.deltaTime)
            {
                character.Move(walk, Time.deltaTime);
                other.Move(walk, Time.deltaTime);
                yield return null;
                worstLeg = Mathf.Max(worstLeg, legs.Max(h => WorldAngle(animator, animB, h)));
                mostArm = Mathf.Max(mostArm, arms.Max(h => WorldAngle(animator, animB, h)));
            }
            Debug.Log($"[characters] {path}: {trigger} on {animator.GetLayerName(action)} while walking: legs differ by {worstLeg:0.00} deg at most, arms and spine by {mostArm:0.0} deg");
            Assert.Less(worstLeg, 2f, $"{trigger} on {animator.GetLayerName(action)} moved the legs ({worstLeg:0.0} degrees): the mask does not hold them");
            Assert.Greater(mostArm, 10f, $"{trigger} on {animator.GetLayerName(action)} did not move the arms or the spine: the layer does not play");
        }

        [UnityTest]
        public IEnumerator Combo_chains_inside_its_window([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            if (!character.Has("Attack") || animator.layerCount < 2 || LayerOfState("Attack2") < 0) Assert.Ignore("this set has no combo");
            var hit = false;
            character.AnimEvent += e => hit |= e == "HitStart";
            character.Attack();
            yield return Reach("Attack");
            foreach (var next in new[] { "Attack2", "Attack3" }.Where(s => LayerOfState(s) >= 0))
            {
                character.Attack();   // outside the window: nothing
                yield return null;
                Assert.IsFalse(animator.GetBool("Attack"), "Attack is still set outside the combo window");
                for (var t = 0f; t < 3f && !character.ComboOpen; t += Time.deltaTime) yield return null;
                Assert.IsTrue(character.ComboOpen, "the combo window never opened (no ComboOpen event)");
                character.Attack();
                yield return Reach(next);
            }
            Assert.IsTrue(hit, "no HitStart event arrived during the attacks");
            yield return Settle();
            yield return Never(new[] { "Attack", "Attack2", "Attack3" }, 1f, "after the combo ended");
        }

        [UnityTest]
        public IEnumerator New_triggers_never_latch([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            var checkedAny = false;
            // a turn asked while moving is not taken: it must not play when the body stops
            foreach (var turn in new[] { "TurnLeft", "TurnRight" }.Where(character.Has))
            {
                yield return Hold(0.5f, () => character.Move(character.SpeedOf("walk"), Time.deltaTime));
                character.Trigger(turn);
                yield return Hold(0.05f, () => character.Move(character.SpeedOf("walk"), Time.deltaTime));
                Assert.IsFalse(animator.GetBool(turn), $"{turn} is still set while moving: it would play when the body stops");
                yield return Hold(1.5f, () => character.Move(0f, Time.deltaTime));
                checkedAny = true;
                yield return Never(new[] { turn }, 0.5f, "after the body stopped");
            }
            // a one-shot fired again while it plays (or while another action plays) is not taken: it must not play later
            foreach (var p in Triggers().Where(p => !p.StartsWith("Hit") && p != "Stagger" && !p.StartsWith("Turn")))
            {
                character.Trigger(p);
                yield return Reach(StateOf(p));
                character.Trigger(p);
                yield return null;
                yield return null;
                Assert.IsFalse(animator.GetBool(p), $"{p} fired during {StateOf(p)} is still set: it would play when it ends");
                yield return Settle();
                yield return Never(new[] { StateOf(p) }, 1f, $"after {StateOf(p)} ended");
                checkedAny = true;
            }
            if (!checkedAny) Assert.Ignore("this set has no trigger to check");
        }

        [UnityTest]
        public IEnumerator Turn_gives_its_rotation_to_the_motor([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            if (!character.Has("TurnLeft") && !character.Has("TurnRight")) Assert.Ignore("this set has no turn in place");
            foreach (var (degrees, state) in new[] { (-90f, "TurnLeft"), (90f, "TurnRight") })
            {
                if (!character.Has(state)) continue;
                character.TakeTurn();
                character.TurnInPlace(degrees);
                yield return Reach(state);
                var turned = 0f;
                for (var t = 0f; t < 3f && !In("Locomotion", out _); t += Time.deltaTime)
                {
                    yield return null;
                    var step = character.TakeTurn();
                    turned += step;
                    go.transform.Rotate(0f, step, 0f);   // the motor's part: the body turns by what the clip turned
                }
                turned += character.TakeTurn();
                Debug.Log($"[characters] {path}: {state} turned the body {turned:0.0} degrees");
                Assert.AreEqual(degrees, turned, 25f, $"{state} gave the motor {turned:0.0} degrees, not about {degrees}");
                yield return Settle();
            }
            // TurnInPlace stops at the angle asked: one clip scaled, or clips in a row
            foreach (var degrees in new[] { -60f, 180f })
            {
                character.TakeTurn();
                character.TurnInPlace(degrees);
                var turned = 0f;
                for (var t = 0f; t < 4f; t += Time.deltaTime)
                {
                    yield return null;
                    var step = character.TakeTurn();
                    turned += step;
                    go.transform.Rotate(0f, step, 0f);
                    if (t > 0.3f && In("Locomotion", out _) && Mathf.Abs(degrees - turned) < 1f) break;
                }
                yield return Hold(0.5f, () => { var step = character.TakeTurn(); turned += step; go.transform.Rotate(0f, step, 0f); });
                Debug.Log($"[characters] {path}: TurnInPlace({degrees:0}) turned the body {turned:0.0} degrees");
                Assert.AreEqual(degrees, turned, 3f, $"TurnInPlace({degrees:0}) turned the body {turned:0.0} degrees");
                yield return Settle();
            }
        }

        // --- helpers --------------------------------------------------------------------------------------------------

        IEnumerable<string> Triggers() => animator.parameters
            .Where(p => p.type == AnimatorControllerParameterType.Trigger && p.name != "Jump" && p.name != "Land").Select(p => p.name);

        static Transform[] Feet(Animator a)
        {
            var toes = new[] { a.GetBoneTransform(HumanBodyBones.LeftToes), a.GetBoneTransform(HumanBodyBones.RightToes) };
            if (toes.All(t => t != null)) return toes;
            return new[] { a.GetBoneTransform(HumanBodyBones.LeftFoot), a.GetBoneTransform(HumanBodyBones.RightFoot) }.Where(t => t != null).ToArray();
        }

        /// <summary>How far a bone of two bodies (same facing, side by side) points differently, in world space.</summary>
        static float WorldAngle(Animator a, Animator b, HumanBodyBones bone)
        {
            var x = a.GetBoneTransform(bone);
            var y = b.GetBoneTransform(bone);
            return x == null || y == null ? 0f : Quaternion.Angle(x.rotation, y.rotation);
        }

        static float Median(IEnumerable<float> values)
        {
            var v = values.OrderBy(x => x).ToList();
            return v.Count == 0 ? 0f : v.Count % 2 == 1 ? v[v.Count / 2] : 0.5f * (v[v.Count / 2 - 1] + v[v.Count / 2]);
        }

        static string Name(Vector3 local) => new[] { "forward", "forward-right", "right", "back-right", "back", "back-left", "left", "forward-left" }
            [Mathf.RoundToInt(Mathf.Repeat(Mathf.Atan2(local.x, local.z) * Mathf.Rad2Deg, 360f) / 45f) % 8];

        /// <summary>The layer whose state machine plays the state of this name, or -1.</summary>
        int LayerOfState(string state)
        {
#if UNITY_EDITOR
            var ctl = Controller(animator);
            if (ctl != null)
                for (var i = 0; i < ctl.layers.Length; i++)
                    if (ctl.layers[i].stateMachine.states.Any(s => s.state.name == state)) return i;
#endif
            return -1;
        }

#if UNITY_EDITOR
        /// <summary>The Animator Controller behind an animator, through an override controller too.</summary>
        static UnityEditor.Animations.AnimatorController Controller(Animator a)
        {
            var c = a.runtimeAnimatorController;
            while (c is AnimatorOverrideController o) c = o.runtimeAnimatorController;
            return UnityEditor.AssetDatabase.LoadAssetAtPath<UnityEditor.Animations.AnimatorController>(UnityEditor.AssetDatabase.GetAssetPath(c));
        }
#endif

        int LayerOf(string state) => Mathf.Max(0, LayerOfState(state));

        /// <summary>The state a trigger starts first (from Any State, Locomotion or a layer's Empty): PickUp starts Pickup.</summary>
        string StateOf(string trigger)
        {
#if UNITY_EDITOR
            var ctl = Controller(animator);
            if (ctl != null)
                foreach (var l in ctl.layers)
                {
                    var m = l.stateMachine;
                    var from = m.anyStateTransitions.Concat(m.states.Where(s => s.state.name == "Locomotion" || s.state.name == CharacterAnimator.EmptyState)
                        .SelectMany(s => s.state.transitions));
                    var t = from.FirstOrDefault(x => x.destinationState != null && x.conditions.Any(c => c.parameter == trigger));
                    if (t != null) return t.destinationState.name;
                }
#endif
            return trigger;
        }

        bool In(string state, out int layer)
        {
            for (layer = 0; layer < animator.layerCount; layer++)
                if (animator.GetCurrentAnimatorStateInfo(layer).IsName(state) && !animator.IsInTransition(layer)) return true;
            return false;
        }

        bool InDeath() => Enumerable.Range(0, 4).Any(i => In(i == 0 ? "Death" : $"Death{i + 1}", out _));

        IEnumerator Hold(float seconds, System.Action each)
        {
            for (var t = 0f; t < seconds; t += Time.deltaTime)
            {
                each?.Invoke();
                yield return null;
            }
        }

        IEnumerator Reach(string state)
        {
            for (var t = 0f; t < 6f; t += Time.deltaTime)
            {
                if (In(state, out _)) { log.Add(state); yield break; }
                yield return null;
            }
            Assert.Fail($"the Animator did not reach {state} (base layer state hash {animator.GetCurrentAnimatorStateInfo(0).shortNameHash}); so far: {string.Join(" > ", log)}");
        }

        IEnumerator ReachDeath()
        {
            for (var t = 0f; t < 6f; t += Time.deltaTime)
            {
                if (InDeath()) { log.Add("Death"); yield break; }
                yield return null;
            }
            Assert.Fail($"the Animator did not reach a death; so far: {string.Join(" > ", log)}");
        }

        /// <summary>Back to Locomotion on the base layer and Empty on every other layer.</summary>
        IEnumerator Settle()
        {
            for (var t = 0f; t < 6f; t += Time.deltaTime)
            {
                var done = animator.GetCurrentAnimatorStateInfo(0).IsName("Locomotion") && !animator.IsInTransition(0)
                    && Enumerable.Range(1, animator.layerCount - 1).All(l => animator.GetCurrentAnimatorStateInfo(l).IsName(CharacterAnimator.EmptyState) && !animator.IsInTransition(l));
                if (done) yield break;
                yield return null;
            }
            Assert.Fail($"the Animator did not settle back to Locomotion (and Empty on its layers); so far: {string.Join(" > ", log)}");
        }

        /// <summary>None of these states starts, or is blended into, on any layer, for this long.</summary>
        IEnumerator Never(IEnumerable<string> states, float seconds, string when)
        {
            var list = states.ToList();
            for (var t = 0f; t < seconds; t += Time.deltaTime)
            {
                foreach (var s in list)
                    for (var l = 0; l < animator.layerCount; l++)
                        if (animator.GetCurrentAnimatorStateInfo(l).IsName(s) || animator.GetNextAnimatorStateInfo(l).IsName(s))
                            Assert.Fail($"{s} played {when}, {t:0.00} s later: a trigger fired earlier waited and fired late");
                yield return null;
            }
        }
    }
}
