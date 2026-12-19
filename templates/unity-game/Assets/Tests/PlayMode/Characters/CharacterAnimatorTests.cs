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

        [SetUp]
        public void Clock()
        {
            Time.captureDeltaTime = 1f / 60f;
            AudioListener.volume = 0f;   // a test run makes no sound (footstep and hit sounds a game hooks up)
        }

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
        public IEnumerator Held_prop_stays_in_the_hand([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            var gear = go.GetComponent<CharacterGear>();
            var holster = gear != null ? new[] { CharacterGear.Holster, CharacterGear.Hidden, CharacterGear.Back, CharacterGear.Belt }
                .Select(gear.Socket).FirstOrDefault(x => x != null && x.childCount > 0) : null;
            if (gear == null || (gear.Held(CharacterGear.RightHand) == null && gear.Held(CharacterGear.LeftHand) == null
                                 && (holster == null || holster.childCount == 0)))
                Assert.Ignore("empty hands: nothing held");
            var right = gear.Held(CharacterGear.LeftHand) == null;
            var socket = gear.Socket(right ? CharacterGear.RightHand : CharacterGear.LeftHand);
            var hand = animator.GetBoneTransform(right ? HumanBodyBones.RightHand : HumanBodyBones.LeftHand);
            var tip = animator.GetBoneTransform(right ? HumanBodyBones.RightMiddleDistal : HumanBodyBones.LeftMiddleDistal);
            var size = tip != null ? (animator.GetBoneTransform(right ? HumanBodyBones.RightMiddleProximal : HumanBodyBones.LeftMiddleProximal).position - hand.position).magnitude / 0.11f : 1f;
            Transform Prop() => socket.childCount > 0 ? socket.GetChild(0) : holster != null && holster.childCount > 0 ? holster.GetChild(0) : null;
            var prop = Prop();
            Assert.NotNull(prop, "no prop on the hand socket or in the holster");
            var inHand = false;
            // walk, run, attack: the prop sits in the hand while it is used (from a holster too), the fingers round it
            for (var f = 0; f < 180; f++)
            {
                character.Move(f < 60 ? character.SpeedOf("walk") : character.TopSpeed, Time.deltaTime);
                if (f == 90) character.Attack();
                yield return null;
                var held = socket.childCount > 0;
                Assert.IsTrue(held || (holster != null && holster.childCount > 0), $"{prop.name} is neither in the hand nor in its holster at frame {f}");
                inHand |= held;
                if (held && tip != null && gear.Gripping(right))
                {
                    Assert.Less(socket.GetChild(0).localPosition.magnitude, 0.001f, $"{prop.name} moved in the hand at frame {f}");
                    Assert.Less(Vector3.ProjectOnPlane(tip.position - socket.position, socket.up).magnitude, 0.06f * size,
                        $"the fingers left the grip at frame {f}");
                }
            }
            Assert.IsTrue(inHand, $"{prop.name} never came to the hand through an attack");
            gear.Drop(right ? CharacterGear.RightHand : CharacterGear.LeftHand);
            if (holster != null) gear.Drop(holster.name);
            yield return null;
            Assert.IsNull(Prop(), "Drop left the prop on the character");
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
            character.moveWhileActing = true;   // the opt-out: the body keeps walking under the upper-body action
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
        public IEnumerator Action_roots_the_body([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            var trigger = ActionTrigger();
            if (trigger == null) Assert.Ignore("this set has no action");
            var feet = Feet(animator);
            var walk = character.SpeedOf("walk") > 0f ? character.SpeedOf("walk") : character.TopSpeed;
            var recovered = 0;
            character.ActionRecovered += () => recovered++;
            var v = Vector3.zero;
            // the motor: it moves the body by what the bridge returns, as a game's does
            void Step(bool ask) { v = character.Move(ask ? go.transform.forward * walk : Vector3.zero, Time.deltaTime); go.transform.position += v * Time.deltaTime; }
            yield return Hold(0.5f, () => Step(false));
            character.Trigger(trigger);
            Assert.IsTrue(character.IsActing, $"{trigger}: IsActing is not true on the frame the action is asked");
            // movement asked at once and held: before the recovery the body stays, its planted feet too
            var root = go.transform.position;
            var ground = feet.Length > 0 ? feet.Min(f => f.position.y) : 0f;
            var last = feet.Select(f => f.position).ToArray();
            float slide = 0f;
            var frames = 0;
            while (character.IsActing && !character.CanCancel && frames++ < 600)
            {
                Step(true);
                yield return null;
                for (var i = 0; i < feet.Length; i++)
                {
                    var p = feet[i].position;
                    // planted: low and slow (a lunge's foot sweeping low over the ground is a step, not a slide)
                    var step = Vector3.ProjectOnPlane(p - last[i], Vector3.up).magnitude;
                    if (p.y < ground + 0.02f && last[i].y < ground + 0.02f && step < 0.5f * Time.deltaTime) slide += step;
                    last[i] = p;
                }
            }
            var moved = Vector3.ProjectOnPlane(go.transform.position - root, Vector3.up).magnitude;
            Debug.Log($"[characters] {path}: {trigger} standing, movement asked through it: the root moved {moved * 100f:0.0} cm and the planted feet slid {slide * 100f:0.0} cm in {frames} frames before the recovery");
            Assert.Less(frames, 600, $"{trigger}: the action never reached its recovery");
            Assert.Less(moved, 0.01f, $"{trigger}: the body travelled {moved * 100f:0.0} cm before the action's recovery");
            Assert.Less(slide, 0.03f, $"{trigger}: the planted feet slid {slide * 100f:0.0} cm over the ground during the action");
            // in the recovery the held movement cancels it: the body walks away
            for (var t = 0f; t < 3f && character.IsActing; t += Time.deltaTime) { Step(true); yield return null; }
            Assert.IsFalse(character.IsActing, $"{trigger}: movement in the recovery did not cancel the action");
            Assert.AreEqual(1, recovered, $"{trigger}: ActionRecovered fired {recovered} times");
            // the feet step back under the pose first (up to ~0.45 s, the body waits), then it walks away
            yield return Hold(1.2f, () => Step(true));
            Assert.Greater(Vector3.ProjectOnPlane(go.transform.position - root, Vector3.up).magnitude, 0.2f, "the body did not travel after the action");
        }

        [UnityTest]
        public IEnumerator No_moonwalk([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            var trigger = ActionTrigger();
            if (trigger == null) Assert.Ignore("this set has no action");
            var walk = character.SpeedOf("walk") > 0f ? character.SpeedOf("walk") : character.TopSpeed;
            var still = Enumerable.Range(1, animator.layerCount - 1).Where(l => animator.GetLayerName(l).EndsWith("Still")).ToArray();
            // standing and moving: an action, movement asked through it, a walk away; the body travels only on walking legs
            foreach (var moving in new[] { false, true })
            {
                go.transform.position = Vector3.zero;
                yield return Hold(1f, () => go.transform.position += character.Move(moving ? go.transform.forward * walk : Vector3.zero, Time.deltaTime) * Time.deltaTime);
                character.Trigger(trigger);
                var start = go.transform.position;
                float worst = 1f, travelled = 0f;
                for (var t = 0f; t < 6f && travelled < 1f; t += Time.deltaTime)
                {
                    var v = character.Move(go.transform.forward * walk, Time.deltaTime);
                    go.transform.position += v * Time.deltaTime;
                    yield return null;
                    if (v.magnitude <= 0.2f * go.transform.lossyScale.y) continue;
                    var legs = LegsOnLocomotion(still);
                    worst = Mathf.Min(worst, legs);
                    Assert.GreaterOrEqual(legs, 0.9f, $"{(moving ? "moving" : "standing")}: the body travelled {v.magnitude:0.00} m/s {t:0.00} s after {trigger} on legs {legs * 100f:0} % locomotion: a moonwalk");
                    travelled = Vector3.ProjectOnPlane(go.transform.position - start, Vector3.up).magnitude;
                }
                Debug.Log($"[characters] {path}: {trigger} {(moving ? "moving" : "standing")}: the legs {worst * 100f:0} % locomotion at worst while the body travelled; it walked {travelled:0.00} m");
                Assert.Greater(travelled, 0.5f, $"{(moving ? "moving" : "standing")}: the body did not walk away after {trigger}");
                yield return Hold(0.5f, () => character.Move(Vector3.zero, Time.deltaTime));
                yield return Settle();
            }
        }

        /// <summary>The attack, else the first one-shot that roots the body (a hit, an interaction).</summary>
        string ActionTrigger() => character.Has("Attack") ? "Attack" : Triggers().FirstOrDefault(p => p.StartsWith("Hit") || p == "Interact" || p == "PickUp");

        /// <summary>The share of the legs' pose the locomotion tree gives now (the base layer blending into or out of
        /// Locomotion or Crouch, less what weighted full-body copies of action layers override).</summary>
        float LegsOnLocomotion(int[] still)
        {
            bool Loco(AnimatorStateInfo i) => i.IsName("Locomotion") || i.IsName("Crouch");
            var cur = animator.GetCurrentAnimatorStateInfo(0);
            float w;
            if (animator.IsInTransition(0))
            {
                var tr = animator.GetAnimatorTransitionInfo(0).normalizedTime;
                w = (Loco(cur) ? 1f - tr : 0f) + (Loco(animator.GetNextAnimatorStateInfo(0)) ? tr : 0f);
            }
            else w = Loco(cur) ? 1f : 0f;
            foreach (var l in still)
            {
                var over = animator.GetLayerWeight(l);
                var c = animator.GetCurrentAnimatorStateInfo(l);
                if (animator.IsInTransition(l))
                {
                    var tr = animator.GetAnimatorTransitionInfo(l).normalizedTime;
                    over *= (c.IsName(CharacterAnimator.EmptyState) ? 0f : 1f - tr) + (animator.GetNextAnimatorStateInfo(l).IsName(CharacterAnimator.EmptyState) ? 0f : tr);
                }
                else if (c.IsName(CharacterAnimator.EmptyState)) over = 0f;
                w *= 1f - Mathf.Clamp01(over);
            }
            return w;
        }

        [UnityTest]
        public IEnumerator Standing_turn_keeps_planted_feet([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            if (!animator.isHuman || !character.stepFeetWhileTurning) Assert.Ignore("the feet step only on a Humanoid with stepFeetWhileTurning");
            var feet = Feet(animator);
            yield return Hold(1f, () => character.Move(Vector3.zero, Time.deltaTime));
            var contacts = new Contacts(feet);
            // the motor turns the body by hand while it stands (a lock-on, a set without turn clips): 180 one way, 90 back
            foreach (var degrees in new[] { 180f, -90f })
            {
                var left = Mathf.Abs(degrees);
                while (left > 0f)
                {
                    var step = Mathf.Min(left, character.StandingTurnRate * Time.deltaTime);
                    left -= step;
                    character.Move(Vector3.zero, Time.deltaTime);
                    go.transform.Rotate(0f, Mathf.Sign(degrees) * step, 0f);
                    yield return null;
                    contacts.Sample();
                }
                yield return Hold(1f, () => { character.Move(Vector3.zero, Time.deltaTime); contacts.Sample(); });
            }
            Debug.Log($"[characters] {path}: standing turn at {character.StandingTurnRate:0} deg/s: {contacts}");
            Assert.LessOrEqual(contacts.Worst, 0.02f * go.transform.lossyScale.y, $"a planted foot slid during a standing turn: {contacts}");
        }

        [UnityTest]
        public IEnumerator Action_end_steps_the_feet([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            var trigger = ActionTrigger();
            if (trigger == null) Assert.Ignore("this set has no action");
            if (!animator.isHuman || !character.lockFeetWhileActing) Assert.Ignore("the action foot lock is on a Humanoid only");
            var feet = Feet(animator);
            var ground = 0f;
            // walk into the action (the run's last stride leaves the feet apart), then stand through it and after it
            var walk = character.SpeedOf("walk") > 0f ? character.SpeedOf("walk") : character.TopSpeed;
            yield return Hold(1f, () => go.transform.position += character.Move(go.transform.forward * walk, Time.deltaTime) * Time.deltaTime);
            character.Trigger(trigger);
            var lowest = float.MaxValue;
            for (var t = 0f; t < 6f && character.IsActing; t += Time.deltaTime)
            {
                go.transform.position += character.Move(Vector3.zero, Time.deltaTime) * Time.deltaTime;
                yield return null;
                lowest = Mathf.Min(lowest, feet.Min(f => f.position.y));
            }
            Assert.IsFalse(character.IsActing, $"{trigger} never recovered");
            ground = go.transform.position.y;
            // from the end of the action: a foot the lock held steps (lifted) to the idle stance, it does not slide there
            var contacts = new Contacts(feet);
            yield return Hold(1.5f, () => { go.transform.position += character.Move(Vector3.zero, Time.deltaTime) * Time.deltaTime; contacts.Sample(); });
            Debug.Log($"[characters] {path}: after {trigger} standing: {contacts}; the feet {(lowest - ground) * 100f:0.0} cm above the root at their lowest in the action");
            Assert.LessOrEqual(contacts.Worst, 0.02f * go.transform.lossyScale.y, $"a foot slid into the idle stance after {trigger}: {contacts}");
        }

        /// <summary>Planted contacts of the feet (a run of samples with the foot within 2 cm of the lowest height it has
        /// been at and not rising or falling faster than 0.3 m/s): the largest horizontal drift of one contact from where
        /// it began, so a foot that slides or pops sideways at ground height is caught, and a foot that lifts to step (or
        /// sets down at the end of a step) is not.</summary>
        class Contacts
        {
            readonly Transform[] feet;
            readonly float[] low;
            readonly Vector3?[] start;
            readonly float[] lastY;
            public float Worst { get; private set; }
            public int Count { get; private set; }

            /// <param name="floor">each foot's height standing on the ground, when the sampling starts with a foot in
            /// the air (a stop from a run: a foot coming down is not on the ground yet)</param>
            public Contacts(Transform[] feet, float[] floor = null)
            {
                this.feet = feet;
                low = floor != null ? (float[])floor.Clone() : feet.Select(f => f.position.y).ToArray();
                start = new Vector3?[feet.Length];
                lastY = feet.Select(f => f.position.y).ToArray();
            }

            public void Sample()
            {
                for (var i = 0; i < feet.Length; i++)
                {
                    var p = feet[i].position;
                    low[i] = Mathf.Min(low[i], p.y);
                    var vertical = Time.deltaTime > 0f ? Mathf.Abs(p.y - lastY[i]) / Time.deltaTime : 0f;
                    lastY[i] = p.y;
                    if (p.y > low[i] + 0.02f || vertical > 0.3f) { start[i] = null; continue; }
                    if (start[i] == null) { start[i] = p; Count++; }
                    Worst = Mathf.Max(Worst, Vector3.ProjectOnPlane(p - start[i].Value, Vector3.up).magnitude);
                }
            }

            public override string ToString() => $"{Count} planted contacts, the worst drifted {Worst * 100f:0.0} cm";
        }

        [UnityTest]
        public IEnumerator Run_start_and_stop_keep_planted_feet([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            if (!character.travelWithThePose) Assert.Ignore("travelWithThePose is off: the motor ramps the speed itself");
            var feet = Feet(animator);
            if (feet.Length < 2) Assert.Ignore("no feet to read the ground from");
            var run = character.SpeedOf("run") > 0f ? character.SpeedOf("run") : character.TopSpeed;
            Assert.Greater(run, 0f, "no run speed on the bridge");
            var scale = go.transform.lossyScale.y;
            yield return Hold(1f, () => character.Move(Vector3.zero, Time.deltaTime));
            var floor = feet.Select(f => f.position.y).ToArray();
            // from idle the motor asks for the run at once (no ramp of its own): the body travels by what Move returns,
            // so it speeds up with the legs and a planted foot does not skate (a 0.15 s ramp to 3.7 m/s skated it 29 cm)
            var start = new Contacts(feet);
            var full = -1f;
            for (var t = 0f; t < 1.5f; t += Time.deltaTime)
            {
                var v = character.Move(go.transform.forward * run, Time.deltaTime);
                go.transform.position += v * Time.deltaTime;
                yield return null;
                start.Sample();
                if (full < 0f && v.magnitude >= 0.95f * run) full = t + Time.deltaTime;
            }
            // the stop: the body slows down with the legs, it does not stand on a running pose
            var stop = new Contacts(feet, floor);
            var from = go.transform.position;
            // (sampled after the Animator's update: a foot read before it still rides the body's move of this frame)
            for (var t = 0f; t < 1.2f; t += Time.deltaTime)
            {
                go.transform.position += character.Move(Vector3.zero, Time.deltaTime) * Time.deltaTime;
                yield return null;
                stop.Sample();
            }
            var coast = Vector3.ProjectOnPlane(go.transform.position - from, Vector3.up).magnitude;
            Debug.Log($"[characters] {path}: run start to {run:0.00} m/s: 95 % of it {full:0.00} s after the input; {start}. Stop: coasted {coast:0.00} m; {stop}");
            Assert.Greater(full, 0f, "the body never reached 95 % of the run speed in 1.5 s");
            Assert.LessOrEqual(full, 0.6f, $"the body took {full:0.00} s to reach 95 % of the run speed: not responsive");
            Assert.LessOrEqual(start.Worst, 0.03f * scale, $"a planted foot skated as the run started: {start}");
            Assert.LessOrEqual(stop.Worst, 0.03f * scale, $"a planted foot slid as the run stopped: {stop}");
        }

        [UnityTest]
        public IEnumerator Stop_then_go_does_not_wait([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            if (!character.travelWithThePose) Assert.Ignore("travelWithThePose is off");
            var feet = Feet(animator);
            if (feet.Length < 2) Assert.Ignore("no feet to read the ground from");
            var run = character.SpeedOf("run") > 0f ? character.SpeedOf("run") : character.TopSpeed;
            yield return Hold(1f, () => character.Move(Vector3.zero, Time.deltaTime));
            var floor = feet.Select(f => f.position.y).ToArray();
            void Step(float speed) => go.transform.position += character.Move(go.transform.forward * speed, Time.deltaTime) * Time.deltaTime;
            yield return Hold(1f, () => Step(run));
            // a stop, the body stands, its feet step under the pose ... and the input comes back at once: the body goes,
            // it does not wait for the steps (a stop's settle held the body ~0.4 s)
            var contacts = new Contacts(feet, floor);
            for (var t = 0f; t < 0.6f; t += Time.deltaTime) { Step(0f); yield return null; contacts.Sample(); }
            var from = go.transform.position;
            var moved = -1f;
            for (var t = 0f; t < 1f && moved < 0f; t += Time.deltaTime)
            {
                Step(run);
                yield return null;
                contacts.Sample();
                if (Vector3.ProjectOnPlane(go.transform.position - from, Vector3.up).magnitude > 0.05f * go.transform.lossyScale.y) moved = t + Time.deltaTime;
            }
            Debug.Log($"[characters] {path}: stop 0.6 s then go: the body moved 5 cm {moved:0.00} s after the input; {contacts}");
            Assert.Greater(moved, 0f, "the body did not go again within 1 s of the input after a stop");
            Assert.LessOrEqual(moved, 0.2f, $"the body went {moved:0.00} s after the input: it waited for the stop's steps");
        }

        [UnityTest]
        public IEnumerator Turn_asked_while_coasting_brakes_then_turns([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            if (!character.travelWithThePose) Assert.Ignore("travelWithThePose is off");
            var feet = Feet(animator);
            if (feet.Length < 2) Assert.Ignore("no feet to read the ground from");
            var run = character.SpeedOf("run") > 0f ? character.SpeedOf("run") : character.TopSpeed;
            yield return Hold(1f, () => character.Move(Vector3.zero, Time.deltaTime));
            var floor = feet.Select(f => f.position.y).ToArray();
            for (var t = 0f; t < 1f; t += Time.deltaTime)
            {
                var v = character.TurnThenMove(Vector3.forward * run, Time.deltaTime, out var yaw);
                go.transform.Rotate(0f, yaw, 0f);
                go.transform.position += v * Time.deltaTime;
                yield return null;
            }
            // the way back, asked at a run: the legs brake, the body coasts straight (no yaw while it coasts: the held
            // feet would twist), then it turns and runs back
            var contacts = new Contacts(feet, floor);
            var from = go.transform.position;
            float coast = 0f, back = -1f, worst = 0f;
            for (var t = 0f; t < 3f; t += Time.deltaTime)
            {
                var coasting = character.Coasting;
                var v = character.TurnThenMove(Vector3.back * run, Time.deltaTime, out var yaw);
                // (still carried ahead by the run: not yet the run back, which turns at turnRate as it goes)
                if (coasting && v.z > 0.05f && Mathf.Abs(yaw) > 0.01f) worst = Mathf.Max(worst, Mathf.Abs(yaw));
                go.transform.Rotate(0f, yaw, 0f);
                go.transform.position += v * Time.deltaTime;
                yield return null;
                if (back < 0f) contacts.Sample();
                if (back < 0f && v.z >= 0f) coast = Mathf.Max(coast, go.transform.position.z - from.z);
                if (back < 0f && v.z < -0.5f * run) back = t + Time.deltaTime;
            }
            Debug.Log($"[characters] {path}: a turn back asked at a run: coasted {coast:0.00} m, running back at half speed {back:0.00} s after; {contacts}");
            Assert.AreEqual(0f, worst, 0.001f, $"the body yawed {worst:0.0} degrees in a frame while it still coasted");
            Assert.Greater(back, 0f, "the body never ran back within 3 s");
            Assert.LessOrEqual(back, 1.5f, $"the body ran back {back:0.00} s after the input: too slow");
            Assert.LessOrEqual(coast, 0.4f * go.transform.lossyScale.y, $"the body coasted {coast:0.00} m before it turned");
            Assert.LessOrEqual(contacts.Worst, 0.03f * go.transform.lossyScale.y, $"a planted foot slid in the turn: {contacts}");
        }

        [UnityTest]
        public IEnumerator Running_turn_keeps_the_stance_foot([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            if (!character.travelWithThePose || !character.holdStanceFeet || !animator.isHuman) Assert.Ignore("the stance hold needs travelWithThePose and holdStanceFeet on a Humanoid");
            var feet = Feet(animator);
            if (feet.Length < 2) Assert.Ignore("no feet to read the ground from");
            var run = character.SpeedOf("run") > 0f ? character.SpeedOf("run") : character.TopSpeed;
            yield return Hold(1f, () => character.Move(Vector3.zero, Time.deltaTime));
            var floor = feet.Select(f => f.position.y).ToArray();
            void Step(Vector3 way)
            {
                var v = character.TurnThenMove(way * run, Time.deltaTime, out var yaw);
                go.transform.Rotate(0f, yaw, 0f);
                go.transform.position += v * Time.deltaTime;
            }
            yield return Hold(1.5f, () => Step(Vector3.forward));
            // the way asked swings round at the turn rate while the body runs (a running turn, half a circle): each
            // stance foot stays where it landed, the body turns over its ball (a 360°/s turn swung it 12 cm)
            var contacts = new Contacts(feet, floor);
            var heading = 0f;
            var turned = 0f;
            for (var t = 0f; t < 180f / character.turnRate; t += Time.deltaTime)
            {
                heading += character.turnRate * Time.deltaTime;
                Step(Quaternion.Euler(0f, heading, 0f) * Vector3.forward);
                yield return null;
                contacts.Sample();
                turned = go.transform.eulerAngles.y;
            }
            Debug.Log($"[characters] {path}: a running turn at {character.turnRate:0} deg/s ({turned:0} degrees): {contacts}");
            Assert.Greater(contacts.Count, 0, "no foot touched the ground in the running turn");
            Assert.LessOrEqual(contacts.Worst, 0.03f * go.transform.lossyScale.y, $"a stance foot slid in the running turn: {contacts}");
        }

        [UnityTest]
        public IEnumerator Run_deflected_along_a_wall_keeps_planted_feet([ValueSource(nameof(Prefabs))] string path, [Values(30, 45)] int angle, [Values(60, 30)] int fps)
        {
            Time.captureDeltaTime = 1f / fps;   // a cutscene captures at 30 fps: the deflection of one frame doubles
            yield return Spawn(path);
            var run = WallRunSpeed();
            var r = new WallRun();
            yield return RunAtWalls(angle, false, _ => 0f, 1.5f, r);
            var scale = go.transform.lossyScale.y;
            var facing = Vector3.Angle(Vector3.ProjectOnPlane(go.transform.forward, Vector3.up), Vector3.forward);
            Debug.Log($"[characters] {path}: a run at {run:0.00} m/s asked {angle} degrees into a wall at {fps} fps: slid {r.slid:0.00} m along it in 1.5 s, facing {facing:0} degrees off it at the end; {r.contacts}");
            Assert.Greater(r.touched, 0f, "the run never reached the wall");
            Assert.Greater(r.contacts.Count, 0, "no foot touched the ground along the wall");
            // (a 45-degree way brakes, turns, then runs: about 0.6 of the slide's speed over the 1.5 s)
            var least = 0.6f * run * Mathf.Cos(angle * Mathf.Deg2Rad) * 1.5f;
            Assert.Greater(r.slid, least, $"the body slid {r.slid:0.00} m along the wall in 1.5 s, under {least:0.00} m: it stuck");
            Assert.LessOrEqual(facing, 20f, $"the body faces {facing:0} degrees off the wall it runs along: it did not turn along the slide");
            Assert.LessOrEqual(r.contacts.Worst, 0.03f * scale, $"a planted foot slid as the wall deflected the run: {r.contacts}");
        }

        [UnityTest]
        public IEnumerator Run_deflected_along_a_wall_skids_without_the_slide([ValueSource(nameof(Prefabs))] string path)
        {
            // the control: slideAlongColliders off, the controller deflects the run under legs that still run the way
            // asked, and a planted foot skids (28 cm at 45 degrees): the test above measures what the slide changes
            Time.captureDeltaTime = 1f / 30f;
            yield return Spawn(path);
            WallRunSpeed();
            character.slideAlongColliders = false;
            var r = new WallRun();
            yield return RunAtWalls(45f, false, _ => 0f, 1.5f, r);
            Debug.Log($"[characters] {path}: control, no slide, a run asked 45 degrees into a wall at 30 fps: {r.contacts}");
            Assert.Greater(r.touched, 0f, "the run never reached the wall");
            Assert.Greater(r.contacts.Worst, 0.03f * go.transform.lossyScale.y, $"without the slide no planted foot skidded: the wall test measures nothing ({r.contacts})");
        }

        [UnityTest]
        public IEnumerator Run_nearly_head_on_into_a_wall_stands([ValueSource(nameof(Prefabs))] string path)
        {
            // 5 degrees off the wall's normal, the side flipping every 0.1 s (stick noise): the body stands at the wall;
            // it does not turn 85 degrees one way and the other to creep along it
            yield return Spawn(path);
            WallRunSpeed();
            var r = new WallRun();
            yield return RunAtWalls(90f, false, t => Mathf.Repeat(t, 0.2f) < 0.1f ? -5f : 5f, 1.5f, r);
            var scale = go.transform.lossyScale.y;
            Debug.Log($"[characters] {path}: a run asked 5 degrees off a wall's normal, the side flipping: turned {r.yawHigh - r.yawLow:0} degrees at the wall, {r.endSpeed:0.00} m/s and legs at {r.endLegs:0.00} at the end; {r.contacts}");
            Assert.Greater(r.touched, 0f, "the run never reached the wall");
            Assert.LessOrEqual(r.yawHigh - r.yawLow, 15f, $"the body turned {r.yawHigh - r.yawLow:0} degrees at the wall: it flip-flopped along it");
            Assert.Less(r.endSpeed, 0.3f * scale, $"the body still travels {r.endSpeed:0.00} m/s head-on into the wall");
            Assert.Less(r.endLegs, 0.3f, $"the legs still run ({r.endLegs:0.00} m/s) against the wall");
            Assert.LessOrEqual(r.contacts.Worst, 0.03f * scale, $"a planted foot slid at the wall: {r.contacts}");
        }

        [UnityTest]
        public IEnumerator Run_into_an_acute_corner_stands([ValueSource(nameof(Prefabs))] string path)
        {
            // the run slides along a wall into a 60-degree corner closed to it: the body stops there, its legs stand
            // (no run in place) and the planted feet stay
            yield return Spawn(path);
            WallRunSpeed();
            var r = new WallRun();
            yield return RunAtWalls(30f, true, _ => 0f, 6f, r);
            var scale = go.transform.lossyScale.y;
            Debug.Log($"[characters] {path}: a run along a wall into a 60-degree corner: {r.endSpeed:0.00} m/s and legs at {r.endLegs:0.00} at the end, at z {go.transform.position.z:0.00}; {r.contacts}");
            Assert.Greater(r.touched, 0f, "the run never reached the wall");
            Assert.Less(r.endSpeed, 0.3f * scale, $"the body still travels {r.endSpeed:0.00} m/s in the corner");
            Assert.Less(r.endLegs, 0.3f, $"the legs run in place ({r.endLegs:0.00} m/s) in the corner");
            Assert.LessOrEqual(r.contacts.Worst, 0.03f * scale, $"a planted foot slid in the corner: {r.contacts}");
        }

        class WallRun
        {
            public Contacts contacts;
            public float touched = -1f, slid, endSpeed, endLegs, yawLow = float.MaxValue, yawHigh = float.MinValue;
        }

        float WallRunSpeed()
        {
            if (!character.travelWithThePose || !character.holdStanceFeet || !animator.isHuman) Assert.Ignore("the stance hold needs travelWithThePose and holdStanceFeet on a Humanoid");
            if (Feet(animator).Length < 2) Assert.Ignore("no feet to read the ground from");
            return character.SpeedOf("run") > 0f ? character.SpeedOf("run") : character.TopSpeed;
        }

        /// <summary>A motor as a game's: a CharacterController moved by what TurnThenMove returns, the way asked
        /// `angle` degrees right of +z (plus noise(t)) into a wall along +z whose face is at x = 1 (60 m long); with
        /// `corner` a second wall closes it 60 degrees at z = 12. Samples the feet from the frame the wall first takes
        /// the run (the controller hits it, the capsule comes within 30 cm of it, or the body travels 5 degrees off the
        /// way asked) for `after` seconds.</summary>
        IEnumerator RunAtWalls(float angle, bool corner, System.Func<float, float> noise, float after, WallRun r)
        {
            var scale = go.transform.lossyScale.y;
            var run = character.SpeedOf("run") > 0f ? character.SpeedOf("run") : character.TopSpeed;
            var feet = Feet(animator);
            foreach (var c in go.GetComponentsInChildren<Collider>()) c.enabled = false;
            var body = go.AddComponent<CharacterController>();
            body.height = 1.8f;   // (local: the body's scale scales the capsule)
            body.radius = 0.3f;
            body.center = new Vector3(0f, 0.92f, 0f);
            body.minMoveDistance = 0f;
            var wall = GameObject.CreatePrimitive(PrimitiveType.Cube);
            spawned.Add(wall);
            wall.transform.position = new Vector3(1.5f, 1.5f, 0f) * scale;
            wall.transform.localScale = new Vector3(1f, 3f, 60f) * scale;
            if (corner)
            {
                // from the corner (1, 12) back toward -z at 60 degrees off the first wall; its face toward the runner
                var cornerAt = new Vector3(1f, 0f, 12f) * scale;
                var along = new Vector3(-Mathf.Sin(60f * Mathf.Deg2Rad), 0f, -Mathf.Cos(60f * Mathf.Deg2Rad));
                var face = new Vector3(-along.z, 0f, along.x);   // (0.5, 0, -0.87): into the corner's opening
                var second = GameObject.CreatePrimitive(PrimitiveType.Cube);
                spawned.Add(second);
                second.transform.rotation = Quaternion.LookRotation(along);
                second.transform.position = cornerAt + along * 9f * scale - face * 0.5f * scale + Vector3.up * 1.5f * scale;
                second.transform.localScale = new Vector3(1f, 3f, 20f) * scale;
            }
            // started 6 m from the wall's face (the run is at full speed when it gets there), 10 m back along it
            var start = Quaternion.Euler(0f, angle, 0f) * Vector3.forward;
            go.transform.position = new Vector3(-6f, 0f, -10f) * scale;
            go.transform.rotation = Quaternion.LookRotation(start);
            Physics.SyncTransforms();
            yield return Hold(1f, () => character.Move(Vector3.zero, Time.deltaTime));
            var floor = feet.Select(f => f.position.y).ToArray();
            float along0 = 0f;
            for (var t = 0f; t < 12f && (r.touched < 0f || t - r.touched < after); t += Time.deltaTime)
            {
                var way = Quaternion.Euler(0f, angle + noise(t), 0f) * Vector3.forward;
                // turn, then move: the way asked into the wall, the body turns along the slide it leaves
                var v = character.TurnThenMove(way * run, Time.deltaTime, out var yaw);
                go.transform.Rotate(0f, yaw, 0f);
                var from = go.transform.position;
                body.Move(v * Time.deltaTime);
                var moved = Vector3.ProjectOnPlane(go.transform.position - from, Vector3.up);
                // (or the capsule within 30 cm of the face: a body that stands head-on before it neither hits nor turns)
                var near = go.transform.position.x + (body.radius + body.skinWidth + 0.3f) * scale >= 1f * scale;
                if (r.touched < 0f && ((body.collisionFlags & CollisionFlags.Sides) != 0 || near || (moved.magnitude > 1e-4f && Vector3.Angle(moved, way) > 5f)))
                {
                    r.touched = t;
                    r.contacts = new Contacts(feet, floor);
                    along0 = go.transform.position.z;
                }
                yield return null;
                if (r.contacts == null) continue;
                r.contacts.Sample();
                var y = go.transform.eulerAngles.y;
                r.yawLow = Mathf.Min(r.yawLow, y);
                r.yawHigh = Mathf.Max(r.yawHigh, y);
                r.slid = go.transform.position.z - along0;
                r.endSpeed = moved.magnitude / Time.deltaTime;
                r.endLegs = animator.GetFloat("Speed") * scale;
            }
        }

        [UnityTest]
        public IEnumerator Turn_then_move_keeps_facing_and_travel_together([ValueSource(nameof(Prefabs))] string path)
        {
            yield return Spawn(path);
            var speed = character.SpeedOf("walk") > 0f ? character.SpeedOf("walk") : character.TopSpeed;
            float worst = 0f, travelled = 0f;
            // ask for the way back, then to the right: the body turns first, then walks where it faces
            foreach (var dir in new[] { Vector3.back, Vector3.right, Vector3.forward })
                for (var t = 0f; t < 2.5f; t += Time.deltaTime)
                {
                    var v = character.TurnThenMove(dir * speed, Time.deltaTime, out var yaw);
                    go.transform.Rotate(0f, yaw, 0f);
                    go.transform.position += v * Time.deltaTime;
                    if (v.magnitude > 0.05f)
                    {
                        worst = Mathf.Max(worst, Vector3.Angle(go.transform.forward, v));
                        travelled += v.magnitude * Time.deltaTime;
                    }
                    yield return null;
                }
            Debug.Log($"[characters] {path}: TurnThenMove: facing and travel {worst:0} deg apart at most; travelled {travelled:0.0} m");
            Assert.Greater(travelled, 1f, "TurnThenMove never let the body travel");
            Assert.LessOrEqual(worst, character.moveAngle + 1f, $"the body travelled {worst:0} degrees off where it faced");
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
