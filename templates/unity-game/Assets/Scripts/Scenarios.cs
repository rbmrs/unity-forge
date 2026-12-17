// The game's scenarios, numbered 1..n as the design doc numbers them: scenario n's scene and name.
// Started with -scenario <n> (python3 Scripts/forge.py play --scenario <n>), the player skips menus and loads scenario n
// straight into its start state, so any situation can be tested in a short play.
// Fill in Scenes and Names as scenarios are made; the scenario's own code reads Current to apply its start state.
using System;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace __PROJECT__
{
    public static class Scenarios
    {
        /// <summary>Scenario n's scene at index n - 1, as it is in the build list, e.g. "Assets/Scenes/Harbor.unity".</summary>
        public static readonly string[] Scenes = { };

        /// <summary>Scenario n's name at index n - 1, as the design doc names it, e.g. "First Night".</summary>
        public static readonly string[] Names = { };

        /// <summary>The scenario being played, 0 in normal play from the menus.</summary>
        public static int Current { get; private set; }

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Boot()
        {
            var args = Environment.GetCommandLineArgs();
            var i = Array.IndexOf(args, "-scenario");
            if (i >= 0 && i + 1 < args.Length && int.TryParse(args[i + 1], out var n) && n > 0) Load(n);
        }

        /// <summary>Loads scenario n's scene (the scene's own code then applies its start state).</summary>
        public static void Load(int n)
        {
            if (n < 1 || n > Scenes.Length || string.IsNullOrEmpty(Scenes[n - 1]))
            {
                Debug.LogError($"no scene for scenario {n}: Scenarios.Scenes lists {Scenes.Length}");
                return;
            }
            Current = n;
            SceneManager.LoadScene(Scenes[n - 1]);
        }
    }
}
