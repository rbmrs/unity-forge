// The motor's rule that animation drives movement (forge-game, "Tracer build"), in the real tracer scene with the real
// character, driven through the same input a person uses:
//   - while an attack plays the body does not translate, whatever the input asks;
//   - asked to go the other way, the body first turns in place (no translation while it faces more than the align
//     angle off), then moves, facing within that angle of where it goes;
//   - moving, the body's ground speed is the playing locomotion clip's measured speed;
//   - through an autopilot round, every frame the body travels on the ground the base layer plays Locomotion.
// Run: python3 Scripts/forge.py test --platform PlayMode
using System.Collections;
using System.IO;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

namespace __PROJECT__.Tracer.Tests
{
    public class TracerMotorTests
    {
        const string Scene = "Assets/Scenes/Tracer.unity";
        const float Align = 45f;      // the motor's moveAlignDegrees is 40: a frame's turn of margin

        TracerGame game;
        TracerMotor motor;
        TracerInput input;

        IEnumerator Play()
        {
            if (!File.Exists(Scene)) Assert.Ignore($"no {Scene} yet (the tracer scene step makes it)");
            AudioListener.volume = 0f;
            SceneManager.LoadScene(Scene);
            yield return null;
            yield return null;
            game = TracerGame.Instance;
            Assert.IsNotNull(game, "the tracer scene has no TracerGame");
            motor = game.Player;
            input = motor.GetComponent<TracerInput>();
            Assert.IsTrue(motor.ActionLocksMovement, "the tracer motor locks movement during actions by default");
            game.StartPlay();
            input.Scripted = true;
            input.Move = Vector2.zero;
            for (var i = 0; i < 10; i++) yield return null;
        }

        static Vector3 Flat(Vector3 v) => new Vector3(v.x, 0f, v.z);

        /// <summary>A world direction with 6 m clear in front of the body, as far from where it faces as possible.</summary>
        Vector3 ClearDirection()
        {
            var from = motor.transform.position + Vector3.up * 0.9f;
            Vector3 best = -motor.transform.forward;
            var bestScore = -1f;
            for (var k = 0; k < 16; k++)
            {
                var d = Quaternion.Euler(0f, k * 22.5f, 0f) * Vector3.forward;
                var clear = !Physics.SphereCast(from, 0.4f, d, out _, 6f, ~0, QueryTriggerInteraction.Ignore);
                var score = (clear ? 1000f : 0f) + Vector3.Angle(motor.transform.forward, d);
                if (score > bestScore)
                {
                    bestScore = score;
                    best = d;
                }
            }
            return best;
        }

        [UnityTest]
        public IEnumerator NoTranslationDuringAnAttack()
        {
            yield return Play();
            if (!motor.Character.Has("Attack")) Assert.Ignore("the character has no attack");
            // the button held until the Animator takes the attack (as the autopilot presses it), then let go
            var waited = 0f;
            while (!motor.Acting && waited < 2f)
            {
                input.Attack = true;
                waited += Time.deltaTime;
                yield return null;
            }
            input.Attack = false;
            Assert.IsTrue(motor.Acting, $"the attack did not start in {waited:0.0} s");
            // the attack is under way once the Animator has left Locomotion (base layer) or entered an action layer
            for (var i = 0; i < 30 && motor.BaseOnLocomotion() && !motor.Character.ActionPlaying(); i++) yield return null;
            var start = Flat(motor.transform.position);
            var frames = 0;
            input.Move = motor.InputFor(motor.transform.forward);      // the person pushes forward the whole swing
            while (motor.Acting && frames < 300)
            {
                frames++;
                yield return null;
            }
            input.Move = Vector2.zero;
            var moved = (Flat(motor.transform.position) - start).magnitude;
            Assert.Less(moved, 0.05f, $"the body slid {moved:0.00} m while the attack played ({frames} frames)");
        }

        [UnityTest]
        public IEnumerator TurnsBeforeItMovesThenRunsAtTheClipSpeed()
        {
            yield return Play();
            var dir = ClearDirection();
            var off = Vector3.Angle(motor.transform.forward, dir);
            if (off < 90f) Assert.Ignore($"no clear direction far enough off the body's facing ({off:0} deg)");
            var start = Flat(motor.transform.position);
            input.Move = motor.InputFor(dir);
            var turned = false;
            var t = 0f;
            var samples = 0;
            var speedSum = 0f;
            var clipSum = 0f;
            Vector3? last = null;
            var turnedAt = float.MaxValue;
            // a standing turn steps the feet at the bridge's StandingTurnRate (160 deg/s): a 180 takes over a second
            while (t < 3.5f && t < turnedAt + 0.95f)   // ClearDirection is clear for 6 m: about 5 m of run
            {
                yield return null;
                t += Time.deltaTime;
                input.Move = motor.InputFor(dir);
                var facing = Vector3.Angle(motor.transform.forward, dir);
                var here = Flat(motor.transform.position);
                if (!turned)
                {
                    if (facing > Align)
                    {
                        Assert.Less((here - start).magnitude, 0.02f, $"the body moved while it still faced {facing:0} deg off");
                        Assert.IsTrue(motor.Turning || motor.Acting, "facing far off the move but the motor is not turning");
                    }
                    else { turned = true; turnedAt = t; }
                }
                else if (motor.GroundSpeed > 0f)
                {
                    Assert.LessOrEqual(facing, Align, $"moving while facing {facing:0} deg off the move");
                    // the run is up to speed (the travel ramp and the Speed damping) 0.5 s after the turn
                    if (last.HasValue && Time.deltaTime > 0f && t > turnedAt + 0.5f)
                    {
                        speedSum += (here - last.Value).magnitude / Time.deltaTime;
                        clipSum += motor.GroundSpeed;
                        samples++;
                    }
                }
                last = here;
            }
            input.Move = Vector2.zero;
            Assert.IsTrue(turned, "the body never turned to face the move");
            Assert.Greater(samples, 5, "the body never moved after its turn");
            var clip = motor.Character.SpeedOf("run") > 0f ? motor.Character.SpeedOf("run") : motor.Character.TopSpeed;
            var mean = speedSum / samples;
            Assert.AreEqual(clip, clipSum / samples, clip * 0.02f, "the motor asks for the run clip's measured speed");
            Assert.AreEqual(clip, mean, clip * 0.15f, $"the body moves at {mean:0.00} m/s, the run clip at {clip:0.00} m/s");
        }

        [UnityTest]
        public IEnumerator TravelsOnlyOnLocomotion()
        {
            yield return Play();
            game.Autopilot.enabled = true;
            var last = Flat(motor.transform.position);
            var t = 0f;
            var travelled = 0;
            var wasGrounded = motor.Grounded;
            while (t < 15f && game.State == TracerGame.Phase.Playing)
            {
                yield return null;
                t += Time.deltaTime;
                var here = Flat(motor.transform.position);
                // on the ground for the whole frame (the frame a jump lands still moves as in the air)
                var grounded = motor.Grounded && wasGrounded;
                wasGrounded = motor.Grounded;
                // travelling: over 0.2 m/s this frame (an uncapped editor frame moves well under a millimetre)
                if (grounded && Time.deltaTime > 0f && (here - last).magnitude / Time.deltaTime > 0.2f)
                {
                    travelled++;
                    Assert.IsFalse(motor.Acting, $"the body travelled {(here - last).magnitude * 1000f:0.0} mm while an action held it");
                    Assert.IsTrue(motor.BaseOnLocomotion(),
                        $"the body travelled while the base layer played {motor.Character.Animator.GetCurrentAnimatorStateInfo(0).shortNameHash}, not Locomotion");
                }
                last = here;
            }
            game.Autopilot.enabled = false;
            Assert.Greater(travelled, 30, "the autopilot hardly moved the body");
        }
    }
}
