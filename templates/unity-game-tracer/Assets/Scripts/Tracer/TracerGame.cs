// Tracer starter (forge-game, "Tracer build"): the game-state loop. Title -> Playing -> Won (every target broken) or
// Lost (the time runs out) -> restart. It freezes the motor outside play, shows the HUD, plays the result cues and
// the character's result pose, and logs one "[tracer]" line per state, which Scripts/forge.py play and the tracer
// command read.
// Scenarios (Scripts/forge.py play --scenario n, as Scenarios.cs lists them):
//   1  straight into play, past the title (any build)
//   2  the autopilot plays to a win; the player quits with 0 on Won, 1 on Lost (development builds and the editor)
//   3  nobody plays and the time is 3 s: the player quits with 0 on Lost, 1 on Won (development builds and the editor)
// -shots saves JPG frames (start, first hit, result) beside the player (macOS: next to the .app); development builds.
// In a window a shot is the screen (ScreenCapture). Offscreen (-batchmode with a graphics device: forge.py play --offscreen,
// and play --render while the Mac's screen is locked, where a window's Metal present never returns) the main camera is
// rendered by hand (Camera.Render) into a texture of a fixed size (-shot-width, -shot-height; default 1920 on the long
// side, the game's shape), with the screen-space UI drawn on it, and runs at 60 frames a second like a window.
// A scripted play makes no sound: -mute, a scenario or the autopilot mutes the AudioListener unless -sound is given
// (Scripts/forge.py play passes -mute; play --sound opts in).
// -review-window (Scripts/forge.py play --render passes it; --no-review-window does not) moves the window onto the
// laptop's built-in screen ("Built-in" or "Color LCD"; else a screen that is not the main one), about 1280x800 points,
// centred, so a person working on the main screen can glance at a scripted play.
// -review-code <code> -review-slug <slug> (forge.py play --render passes them) draws "amber-fox-07 · gear-works" at the
// top left over everything, in development builds only: the person names the window, forge.py whois <code> finds the run.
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
        bool shots, struckShot, offscreen;
        int shotWidth, shotHeight;
        string reviewLabel;
        GUIStyle reviewStyle;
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
        /// <summary>No sound out (a scripted play, -mute): AudioListener.volume is 0.</summary>
        public static bool Muted { get; private set; }

        void Awake()
        {
            Instance = this;
            input = player.GetComponent<TracerInput>();
            var args = Environment.GetCommandLineArgs();
            var i = Array.IndexOf(args, "-scenario");
            if (i >= 0 && i + 1 < args.Length) int.TryParse(args[i + 1], out scenario);
            shots = Array.IndexOf(args, "-shots") >= 0;
            // batchmode with a graphics device: nothing draws by itself, so a shot renders the camera by hand
            offscreen = Application.isBatchMode && SystemInfo.graphicsDeviceType != UnityEngine.Rendering.GraphicsDeviceType.Null;
            if (offscreen)
            {
                QualitySettings.vSyncCount = 0;
                Application.targetFrameRate = 60;   // a window's pace: batchmode would otherwise run unbounded
                // the game's shape (AspectLock.Target, in Assembly-CSharp, which this assembly cannot reference)
                var shape = Type.GetType("__PROJECT__.AspectLock, Assembly-CSharp")?.GetField("Target")?.GetValue(null) as float? ?? 16f / 9f;
                shotWidth = shape >= 1f ? 1920 : Mathf.RoundToInt(1920 * shape / 2f) * 2;
                shotHeight = shape >= 1f ? Mathf.RoundToInt(1920 / shape / 2f) * 2 : 1920;
                var w = Array.IndexOf(args, "-shot-width");
                if (w >= 0 && w + 1 < args.Length) int.TryParse(args[w + 1], out shotWidth);
                var h = Array.IndexOf(args, "-shot-height");
                if (h >= 0 && h + 1 < args.Length) int.TryParse(args[h + 1], out shotHeight);
                Debug.Log($"[tracer] offscreen: batchmode with {SystemInfo.graphicsDeviceType}, shots {shotWidth}x{shotHeight} by Camera.Render");
            }
            var c = Array.IndexOf(args, "-review-code");
            if (Debug.isDebugBuild && c >= 0 && c + 1 < args.Length)
            {
                var sl = Array.IndexOf(args, "-review-slug");
                reviewLabel = args[c + 1] + (sl >= 0 && sl + 1 < args.Length ? " \u00b7 " + args[sl + 1] : "");
                Debug.Log($"[tracer] review code {reviewLabel}");
            }
            Muted = Array.IndexOf(args, "-mute") >= 0 || (scenario > 0 && Array.IndexOf(args, "-sound") < 0);
            if (Muted)
            {
                AudioListener.volume = 0f;
                Debug.Log("[tracer] audio muted: AudioListener.volume 0 (-sound to hear it)");
            }
            TracerMotor.LogPhases = scenario >= 2;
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
            if (!Application.isEditor && Array.IndexOf(Environment.GetCommandLineArgs(), "-review-window") >= 0)
                StartCoroutine(ReviewWindow());
            targets = new List<TracerTarget>(TracerTarget.All).ToArray();
            foreach (var t in targets) t.Broke += OnBroke;
            player.Struck += OnStruck;
            if (scenario == 3) timeLimit = 3f;
            if (scenario >= 1) StartPlay();
            else Enter(Phase.Title);
            if (scenario == 2) autopilot.enabled = true;
            if (autopilot.enabled && Array.IndexOf(Environment.GetCommandLineArgs(), "-sound") < 0)
            {
                Muted = true;              // the autopilot plays by itself: nobody listens
                AudioListener.volume = 0f;
            }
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
            var code = result == expected ? 0 : 1;
            Debug.Log($"[tracer] scenario {scenario} done: {(code == 0 ? "pass" : "FAIL")}");
            Console.Out.Flush();
            // a player launched in the background can hang in Application.Quit (no window to close): a watchdog on
            // its own thread, in real time, ends the process with the same exit code 5 s later
            var watchdog = new System.Threading.Thread(() =>
            {
                System.Threading.Thread.Sleep(5000);
                Console.Out.Flush();
                Environment.Exit(code);
            }) { IsBackground = true, Name = "tracer-quit-watchdog" };
            watchdog.Start();
            Application.Quit(code);
        }

        /// <summary>The run's code name over everything, top left (development builds, -review-code).</summary>
        void OnGUI()
        {
            if (string.IsNullOrEmpty(reviewLabel)) return;
            GUI.depth = -1000;
            var k = Mathf.Max(1f, Screen.height / 800f);
            if (reviewStyle == null || reviewStyle.fontSize != Mathf.RoundToInt(18 * k))
                reviewStyle = new GUIStyle(GUI.skin.label)
                {
                    fontSize = Mathf.RoundToInt(18 * k), fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleLeft, wordWrap = false, clipping = TextClipping.Overflow,
                    normal = { textColor = Color.white }, padding = new RectOffset(Mathf.RoundToInt(8 * k), Mathf.RoundToInt(8 * k), 0, 0)
                };
            var size = reviewStyle.CalcSize(new GUIContent(reviewLabel));
            // below the HUD's top-left card would hide it: the very corner, on a solid black plate
            var rect = new Rect(4f * k, 4f * k, size.x, 28f * k);
            var was = GUI.color;
            GUI.color = new Color(0f, 0f, 0f, 0.85f);
            GUI.DrawTexture(rect, Texture2D.whiteTexture);
            GUI.color = was;
            GUI.Label(rect, reviewLabel, reviewStyle);
        }

        /// <summary>The window onto the built-in screen (else a screen that is not the main one), about 1280x800 points,
        /// windowed and centred; the choice goes to the player log.</summary>
        IEnumerator ReviewWindow()
        {
            yield return null;
            var displays = new List<DisplayInfo>();
            Screen.GetDisplayLayout(displays);
            if (displays.Count == 0)
            {
                Debug.Log("[tracer] review window: no display layout");
                yield break;
            }
            var main = Screen.mainWindowDisplayInfo;
            var pick = displays.FindIndex(d => d.name.Contains("Built-in") || d.name.Contains("Color LCD"));
            if (pick < 0) pick = displays.FindIndex(d => d.name != main.name || d.workArea.x != main.workArea.x);
            if (pick < 0) pick = 0;
            var display = displays[pick];
            // DisplayInfo is in pixels; a Retina screen (over 2500 px wide) has two pixels to a point
            var scale = display.width > 2500 ? 2 : 1;
            var w = Mathf.Min(1280 * scale, display.workArea.width - 40);
            var h = Mathf.Min(800 * scale, display.workArea.height - 60);
            Screen.SetResolution(w, h, FullScreenMode.Windowed);
            yield return null;
            var at = new Vector2Int((display.workArea.width - w) / 2, (display.workArea.height - h) / 2);
            var move = Screen.MoveMainWindowTo(display, at);
            yield return move;
            Debug.Log($"[tracer] review window: on \"{display.name}\" ({display.width}x{display.height}, work area " +
                      $"{display.workArea}), {w}x{h} at {at}; displays: " +
                      string.Join(", ", displays.ConvertAll(d => $"\"{d.name}\" {d.width}x{d.height}")) +
                      $"; now on \"{Screen.mainWindowDisplayInfo.name}\", window {Screen.width}x{Screen.height}");
        }

        IEnumerator Shot(string label, float delay)
        {
            yield return new WaitForSeconds(delay);
            yield return new WaitForEndOfFrame();
            var tex = offscreen ? RenderShot() : ScreenCapture.CaptureScreenshotAsTexture();
            if (tex == null)
            {
                Debug.LogError($"[tracer] shot {label}: no main camera to render");
                yield break;
            }
            var dir = ShotsFolder();
            Directory.CreateDirectory(dir);
            var file = Path.Combine(dir, $"tracer_s{scenario}_{label}.jpg");
            File.WriteAllBytes(file, tex.EncodeToJPG(90));
            Destroy(tex);
            Debug.Log($"[tracer] shot {file}");
            var box = HeroBox();
            if (box.HasValue)   // the hero's screen box: the tracer measures its light against the scene (#17)
                Debug.Log(FormattableString.Invariant(
                    $"[tracer] shot {label} hero={box.Value.xMin:0.000},{box.Value.yMin:0.000},{box.Value.xMax:0.000},{box.Value.yMax:0.000}"));
        }

        /// <summary>Offscreen: the main camera rendered by hand into a shotWidth x shotHeight texture, full frame (no
        /// AspectLock bars), with every screen-space overlay canvas drawn by that camera for the one render, so the
        /// shot holds the HUD and the result card as a window would. Null without a main camera.</summary>
        Texture2D RenderShot()
        {
            var cam = Camera.main;
            if (cam == null) return null;
            var rt = RenderTexture.GetTemporary(shotWidth, shotHeight, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            var (target, rect, enabled) = (cam.targetTexture, cam.rect, cam.enabled);
            var canvases = new List<Canvas>();
            foreach (var c in FindObjectsByType<Canvas>(FindObjectsSortMode.None))
                if (c.isRootCanvas && c.isActiveAndEnabled && c.renderMode == RenderMode.ScreenSpaceOverlay) canvases.Add(c);
            var frames = new List<(RectTransform rt, Vector2 min, Vector2 max)>();
            foreach (var f in FindObjectsByType<RectTransform>(FindObjectsSortMode.None))
            {
                // AspectFrame (Assembly-CSharp) holds the UI inside the screen's bars: none in a texture of the game's shape
                if (f.GetComponent("AspectFrame") == null) continue;
                var r = f;
                frames.Add((r, r.anchorMin, r.anchorMax));
                r.anchorMin = Vector2.zero;
                r.anchorMax = Vector2.one;
            }
            cam.targetTexture = rt;
            cam.rect = new Rect(0f, 0f, 1f, 1f);
            cam.aspect = shotWidth / (float)shotHeight;
            foreach (var c in canvases)
            {
                c.renderMode = RenderMode.ScreenSpaceCamera;
                c.worldCamera = cam;
                c.planeDistance = cam.nearClipPlane + 0.05f;
            }
            Canvas.ForceUpdateCanvases();
            cam.Render();
            var was = RenderTexture.active;
            RenderTexture.active = rt;
            var tex = new Texture2D(shotWidth, shotHeight, TextureFormat.RGB24, false);
            tex.ReadPixels(new Rect(0, 0, shotWidth, shotHeight), 0, 0, false);
            tex.Apply(false);
            RenderTexture.active = was;
            foreach (var c in canvases)
            {
                c.renderMode = RenderMode.ScreenSpaceOverlay;
                c.worldCamera = null;
            }
            foreach (var (r, min, max) in frames) { r.anchorMin = min; r.anchorMax = max; }
            cam.targetTexture = target;
            cam.rect = rect;
            cam.ResetAspect();
            cam.enabled = enabled;
            RenderTexture.ReleaseTemporary(rt);
            return tex;
        }

        /// <summary>The player's renderers on screen, in fractions of the frame from the top left; null when off screen.</summary>
        Rect? HeroBox()
        {
            var cam = Camera.main;
            if (cam == null || player == null) return null;
            var any = false;
            var b = new Bounds();
            foreach (var r in player.GetComponentsInChildren<Renderer>())
            {
                if (!r.enabled || r is ParticleSystemRenderer) continue;
                if (!any) { b = r.bounds; any = true; } else b.Encapsulate(r.bounds);
            }
            if (!any) return null;
            float x0 = 1f, y0 = 1f, x1 = 0f, y1 = 0f;
            for (var i = 0; i < 8; i++)
            {
                var c = b.center + Vector3.Scale(b.extents, new Vector3((i & 1) == 0 ? -1 : 1, (i & 2) == 0 ? -1 : 1, (i & 4) == 0 ? -1 : 1));
                var v = cam.WorldToViewportPoint(c);
                if (v.z <= 0f) return null;
                x0 = Mathf.Min(x0, v.x); x1 = Mathf.Max(x1, v.x);
                y0 = Mathf.Min(y0, 1f - v.y); y1 = Mathf.Max(y1, 1f - v.y);
            }
            x0 = Mathf.Clamp01(x0); y0 = Mathf.Clamp01(y0); x1 = Mathf.Clamp01(x1); y1 = Mathf.Clamp01(y1);
            return x1 > x0 && y1 > y0 ? Rect.MinMaxRect(x0, y0, x1, y1) : (Rect?)null;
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
