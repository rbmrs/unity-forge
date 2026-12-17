// The tracer's PlayMode smoke test (forge-game, "Tracer build"): the real tracer scene, the real character and its
// clip events, driven through the same input a person uses. Any error logged fails a test (the Test Framework does
// that by itself).
//   - the autopilot breaks every target and the round ends Won, before the time runs out;
//   - with nobody playing and a short clock the round ends Lost, and the body plays its death;
//   - Restart from a result brings the round back to its start state;
//   - the saved scene has the autopilot off and the input the person's.
// Run: python3 Scripts/forge.py test --platform PlayMode
using System.Collections;
using System.IO;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

namespace __PROJECT__.Tracer.Tests
{
    public class TracerLoopTests
    {
        const string Scene = "Assets/Scenes/Tracer.unity";

        static IEnumerator Load()
        {
            if (!File.Exists(Scene)) Assert.Ignore($"no {Scene} yet (the tracer scene step makes it)");
            SceneManager.LoadScene(Scene);
            yield return null;
            yield return null;
            Assert.IsNotNull(TracerGame.Instance, "the tracer scene has no TracerGame");
            Assert.IsFalse(TracerGame.Instance.Autopilot.enabled, "the saved scene has the autopilot on: a person could not play");
            Assert.IsFalse(TracerGame.Instance.Player.GetComponent<TracerInput>().Scripted, "the saved scene's input is scripted");
        }

        [UnityTest]
        public IEnumerator AutopilotWins()
        {
            yield return Load();
            var game = TracerGame.Instance;
            Assert.AreEqual(TracerGame.Phase.Title, game.State, "a round starts on the title");
            Assert.Greater(game.Total, 0, "the scene has no TracerTarget");
            var limit = game.TimeLimit;
            game.StartPlay();
            game.Autopilot.enabled = true;
            var strikes = 0;
            game.Player.Struck += _ => strikes++;
            var start = Time.time;
            Time.timeScale = 2f;
            try
            {
                while (game.State == TracerGame.Phase.Playing && Time.time - start < limit + 5f) yield return null;
            }
            finally
            {
                Time.timeScale = 1f;
            }
            Assert.AreEqual(TracerGame.Phase.Won, game.State,
                $"the autopilot broke {game.Broken} of {game.Total} targets in {Time.time - start:0} s (limit {limit:0} s)");
            Assert.GreaterOrEqual(strikes, game.Total, "every target was broken by hits on the attack's Contact event");
            Assert.IsTrue(game.Player.Frozen, "the motor stops at the result");
        }

        [UnityTest]
        public IEnumerator PauseStopsTheClock()
        {
            yield return Load();
            var game = TracerGame.Instance;
            game.StartPlay();
            yield return null;
            game.Pause(true);
            var left = game.TimeLeft;
            for (var i = 0; i < 10; i++) yield return null;
            Assert.AreEqual(0f, Time.timeScale, "pause stops time");
            Assert.AreEqual(left, game.TimeLeft, "the clock stands still in the pause");
            Assert.IsTrue(game.Player.Frozen, "the body takes no input in the pause");
            game.Pause(false);
            Assert.AreEqual(1f, Time.timeScale);
            Assert.IsFalse(game.Player.Frozen);
        }

        [UnityTest]
        public IEnumerator ClockLosesAndRestartResets()
        {
            yield return Load();
            var game = TracerGame.Instance;
            game.TimeLimit = 1.5f;
            game.StartPlay();
            game.Player.GetComponent<TracerInput>().Scripted = true;   // nobody plays
            var start = Time.time;
            while (game.State == TracerGame.Phase.Playing && Time.time - start < 5f) yield return null;
            Assert.AreEqual(TracerGame.Phase.Lost, game.State, "the clock ran out without a loss");
            Assert.IsTrue(game.Player.Character.Dead, "the body plays its death at a loss");

            var total = game.Total;
            game.Restart();
            yield return null;
            yield return null;
            var again = TracerGame.Instance;
            Assert.AreNotSame(game, again, "Restart loads the scene again");
            Assert.AreEqual(TracerGame.Phase.Title, again.State);
            Assert.AreEqual(0, again.Broken);
            Assert.AreEqual(total, again.Total, "every target stands again");
            Assert.IsFalse(again.Player.Character.Dead);
        }
    }
}
