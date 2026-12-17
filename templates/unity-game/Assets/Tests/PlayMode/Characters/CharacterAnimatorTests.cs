// The character gate in play mode: every prefab in Assets/Characters is driven through the CharacterAnimator bridge
// only, the way a game's motor drives it, and must reach each state of its set and never play a state later than
// asked. Any error logged fails a test, so a clip event without a receiver is caught too.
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
        readonly List<string> log = new List<string>();

        [SetUp] public void Clock() => Time.captureDeltaTime = 1f / 60f;

        [TearDown]
        public void Clean()
        {
            Time.captureDeltaTime = 0f;
            if (go != null) Object.Destroy(go);
            log.Clear();
        }

        IEnumerator Spawn(string path)
        {
            if (path == None) Assert.Ignore("no character prefab in Assets/Characters: run characters.py add first");
#if UNITY_EDITOR
            go = Object.Instantiate(UnityEditor.AssetDatabase.LoadAssetAtPath<GameObject>(path));
#endif
            character = go.GetComponent<CharacterAnimator>();
            animator = go.GetComponent<Animator>();
            Assert.NotNull(character, "no CharacterAnimator on the prefab");
            animator.cullingMode = AnimatorCullingMode.AlwaysAnimate;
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
            foreach (var p in Triggers())   // every one-shot of the set, by its trigger: Attack, Hit, Roll, ...
            {
                character.Trigger(p);
                yield return Reach(p);
                yield return Reach("Locomotion");
            }
            if (character.Has("Dead"))
            {
                character.Dead = true;
                yield return Reach("Death");
                yield return Hold(3f, null);
                Assert.IsTrue(animator.GetCurrentAnimatorStateInfo(0).IsName("Death"), "the death did not hold");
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
            yield return Reach("Death");
            foreach (var p in triggers) character.Trigger(p);
            character.Jump();
            yield return Hold(0.5f, null);
            foreach (var p in triggers.Append("Jump").Where(character.Has))
                Assert.IsFalse(animator.GetBool(p), $"{p} is still set while dead: it would play on revive");
            character.Dead = false;
            yield return Reach("Locomotion");
            yield return Never(triggers.Append("JumpStart"), 1.5f, "after revive");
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
            character.Jump();
            yield return Hold(0.1f, null);
            Assert.IsFalse(animator.GetBool("Jump"), "Jump is still set during the attack: it would play when the attack ends");
            yield return Reach("Locomotion");
            yield return Never(new[] { "JumpStart" }, 1f, "after the attack");
        }

        IEnumerable<string> Triggers() => animator.parameters
            .Where(p => p.type == AnimatorControllerParameterType.Trigger && p.name != "Jump" && p.name != "Land").Select(p => p.name);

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
                if (animator.GetCurrentAnimatorStateInfo(0).IsName(state) && !animator.IsInTransition(0)) { log.Add(state); yield break; }
                yield return null;
            }
            Assert.Fail($"the Animator did not reach {state} (it is in the state with hash {animator.GetCurrentAnimatorStateInfo(0).shortNameHash}); so far: {string.Join(" > ", log)}");
        }

        /// <summary>None of these states starts, or is blended into, for this long.</summary>
        IEnumerator Never(IEnumerable<string> states, float seconds, string when)
        {
            var list = states.ToList();
            for (var t = 0f; t < seconds; t += Time.deltaTime)
            {
                foreach (var s in list)
                    if (animator.GetCurrentAnimatorStateInfo(0).IsName(s) || animator.GetNextAnimatorStateInfo(0).IsName(s))
                        Assert.Fail($"{s} played {when}, {t:0.00} s later: a trigger fired earlier waited and fired late");
                yield return null;
            }
        }
    }
}
