// Tracer starter (forge-game, "Tracer build"): the game-state loop. Title -> Playing -> Won (every target broken) or
// Lost (the time runs out) -> restart. It freezes the motor outside play, shows the HUD, plays the result cues and
// the character's result pose, and logs one "[tracer]" line per state, which Scripts/forge.py play and the tracer
// command read.
// Scenarios (Scripts/forge.py play --scenario n, as Scenarios.cs lists them):
//   1  straight into play, past the title (any build)
//   2  the autopilot plays to a win; the player quits with 0 on Won, 1 on Lost (development builds and the editor)
//   3  nobody plays and the time is 3 s: the player quits with 0 on Lost, 1 on Won (development builds and the editor)
// -shots saves JPG frames (start, first hit, result) beside the player (macOS: next to the .app); development builds.
// A release build ignores 2, 3 and -shots: a player could otherwise win by a command-line flag. The tracer makes its
// scripted plays on a development build (Scripts/forge.py build --development), then the release build.
// Escape pauses (the clock and the world stop, the cursor is free); Q in the pause quits.
// The game replaces the rules (its own win and lose); keep a scenario per state worth reaching.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace __PROJECT__.Tracer
{
    public class TracerGame : MonoBehaviour
    {
        public enum Phase { Title, Playing, Won, Lost }

        [SerializeField] string gameTitle = "Game";
        [SerializeField, TextArea] string controls = "WASD move   mouse look   click attack   space jump\nENTER to start";
        [SerializeField] float timeLimit = 90f;
        [SerializeField] TracerMotor player;
        [SerializeField] TracerHud hud;
        [SerializeField] TracerAudio sound;
        [SerializeField] TracerOrbit orbit;
        [SerializeField] TracerAutopilot autopilot;

        TracerTarget[] targets = new TracerTarget[0];
        TracerInput input;
        float resultAt, timeLeft, nextTrace;
        bool shots, struckShot;
        int scenario;

        public static TracerGame Instance { get; private set; }
        public Phase State { get; private set; } = Phase.Title;
        /// <summary>The pause card is up: time stands still.</summary>
        public bool Paused { get; private set; }
        public int Broken { get; private set; }
        public int Total => targets.Length;
        public float TimeLeft => timeLeft;
        public TracerMotor Player => player;
        public TracerAutopilot Autopilot => autopilot;
        /// <summary>Seconds a round lasts; set before StartPlay.</summary>
        public float TimeLimit { get => timeLimit; set => timeLimit = value; }
        public event Action<Phase> Changed;

        void Awake()
        {
            Instance = this;
            input = player.GetComponent<TracerInput>();
            var args = Environment.GetCommandLineArgs();
            var i = Array.IndexOf(args, "-scenario");
            if (i >= 0 && i + 1 < args.Length) int.TryParse(args[i + 1], out scenario);
            shots = Array.IndexOf(args, "-shots") >= 0;
            if (!Debug.isDebugBuild && (scenario >= 2 || shots))
            {
                Debug.Log($"[tracer] a release build ignores -scenario {scenario} and -shots (development builds only)");
                if (scenario >= 2) scenario = 1;
                shots = false;
            }
        }

        void OnDestroy()
        {
            if (Instance == this) Instance = null;
            Time.timeScale = 1f;
        }

        void Start()
        {
            targets = new List<TracerTarget>(TracerTarget.All).ToArray();
            foreach (var t in targets) t.Broke += OnBroke;
            player.Struck += OnStruck;
            if (scenario == 3) timeLimit = 3f;
            if (scenario >= 1) StartPlay();
            else Enter(Phase.Title);
            if (scenario == 2) autopilot.enabled = true;
            if (scenario == 3) input.Scripted = true;   // nobody plays
        }

        /// <summary>From the title into play: the clock starts.</summary>
        public void StartPlay()
        {
            timeLeft = timeLimit;
            Enter(Phase.Playing);
            if (shots) StartCoroutine(Shot("start", 0.6f));
        }

        /// <summary>The scene again from its start state.</summary>
        public void Restart() => SceneManager.LoadScene(SceneManager.GetActiveScene().path);

        /// <summary>Stop or restart time; the pause card shows, the cursor is free.</summary>
        public void Pause(bool on)
        {
            if (Paused != on) Debug.Log($"[tracer] {(on ? "paused" : "resumed")} by {input.PauseControl}");
            Paused = on;
            Time.timeScale = on ? 0f : 1f;
            hud.ShowPause(on);
            player.Frozen = on || State != Phase.Playing;
            if (orbit != null) orbit.Frozen = on || State == Phase.Title;
            Cursor.lockState = !on && State == Phase.Playing && orbit != null && !Application.isBatchMode
                ? CursorLockMode.Locked : CursorLockMode.None;
            Cursor.visible = Cursor.lockState != CursorLockMode.Locked;
        }

        void Update()
        {
            // a scripted play (scenario 2 or 3) never pauses: nobody is there to resume it
            if (input.Pause && scenario < 2) Pause(!Paused);
            if (Paused)
            {
                if (input.Quit) Application.Quit();
                return;
            }
            switch (State)
            {
                case Phase.Title:
                    if (input.Confirm || input.Attack) StartPlay();
                    break;
                case Phase.Playing:
                    timeLeft -= Time.deltaTime;
                    if (scenario >= 2 && Time.time >= nextTrace)
                    {
                        // a scripted play leaves a trail in the player log: where the body is, what it has done
                        nextTrace = Time.time + 5f;
                        var p = player.transform.position;
                        Debug.Log($"[tracer] t={timeLimit - timeLeft:0} pos=({p.x:0.0}, {p.y:0.0}, {p.z:0.0}) speed={player.Character.Animator.GetFloat("Speed"):0.0} broken={Broken}/{Total}");
                    }
                    hud.ShowPlay(Broken, Total, timeLeft);
                    if (timeLeft <= 0f) Enter(Phase.Lost);
                    break;
                default:
                    if (Time.time - resultAt > 1f && (input.Confirm || input.Restart)) Restart();
                    break;
            }
        }

        void OnBroke(TracerTarget t)
        {
            if (State != Phase.Playing) return;
            Broken++;
            hud.ShowPlay(Broken, Total, timeLeft);
            if (Broken >= Total) Enter(Phase.Won);
        }

        void OnStruck(TracerTarget t)
        {
            if (!shots || struckShot) return;
            struckShot = true;
            StartCoroutine(Shot("action", 0.15f));
        }

        void Enter(Phase next)
        {
            State = next;
            var playing = next == Phase.Playing;
            player.Frozen = !playing;
            if (orbit != null) orbit.Frozen = next == Phase.Title;
            Cursor.lockState = playing && orbit != null && !Application.isBatchMode ? CursorLockMode.Locked : CursorLockMode.None;
            Cursor.visible = Cursor.lockState != CursorLockMode.Locked;
            switch (next)
            {
                case Phase.Title:
                    hud.ShowTitle(gameTitle, controls);
                    break;
                case Phase.Playing:
                    hud.ShowPlay(Broken, Total, timeLeft);
                    break;
                case Phase.Won:
                    resultAt = Time.time;
                    player.Character.Hold("Victory", true);
                    sound.Play("win");
                    hud.ShowResult(true, "R or ENTER to play again");
                    break;
                case Phase.Lost:
                    resultAt = Time.time;
                    player.Character.Dead = true;
                    sound.Play("lose");
                    hud.ShowResult(false, "R or ENTER to try again");
                    break;
            }
            Debug.Log($"[tracer] state={next} broken={Broken}/{Total} time_left={Mathf.Max(0f, timeLeft):0.0} scenario={scenario}");
            Changed?.Invoke(next);
            if (next == Phase.Won || next == Phase.Lost) StartCoroutine(Finish(next));
        }

        IEnumerator Finish(Phase result)
        {
            if (shots) yield return Shot("result", 1.2f);
            if (scenario < 2) yield break;
            yield return new WaitForSecondsRealtime(1f);
            var expected = scenario == 2 ? Phase.Won : Phase.Lost;
            Debug.Log($"[tracer] scenario {scenario} done: {(result == expected ? "pass" : "FAIL")}");
            Application.Quit(result == expected ? 0 : 1);
        }

        IEnumerator Shot(string label, float delay)
        {
            yield return new WaitForSeconds(delay);
            yield return new WaitForEndOfFrame();
            var tex = ScreenCapture.CaptureScreenshotAsTexture();
            var dir = ShotsFolder();
            Directory.CreateDirectory(dir);
            var file = Path.Combine(dir, $"tracer_s{scenario}_{label}.jpg");
            File.WriteAllBytes(file, tex.EncodeToJPG(90));
            Destroy(tex);
            Debug.Log($"[tracer] shot {file}");
        }

        /// <summary>Beside the player: the folder of the .app on macOS, of the .exe elsewhere; Logs/ in the editor.</summary>
        static string ShotsFolder()
        {
            if (Application.isEditor) return Path.GetFullPath(Path.Combine(Application.dataPath, "..", "Logs", "tracer"));
            var up = Application.platform == RuntimePlatform.OSXPlayer ? Path.Combine("..", "..") : "..";
            return Path.GetFullPath(Path.Combine(Application.dataPath, up));
        }
    }
}
