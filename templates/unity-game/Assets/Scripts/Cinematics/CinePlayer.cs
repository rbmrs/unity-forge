// forge-cinematics: plays a named shot list (CineShots) and captures it frame-exact: one PNG per frame plus the frame log
// tools/cine_gates.py reads (FrameLog). Started by the player's command line, development builds only (a release build
// ignores it):
//   python3 Scripts/forge.py cine <name> [--scenario <n>] [--fps 30] [--width 1920] [--height 1080]
// runs the development player with graphics and
//   -cinematic <name> -cine-out <dir> [-cine-fps 30] [-cine-width 1920] [-cine-height 1080] [-cine-subject <object>]
//   [-cine-warmup 15] -mute
// Time.captureFramerate = fps, so game time moves exactly 1/fps per rendered frame however long a frame takes to render
// and save: the video plays at the game's own speed. The main camera is rendered by hand (Camera.Render) into a
// width x height RenderTexture at the end of each frame and read back, so the frame size never depends on the window
// or a Retina screen, and the capture also runs in -batchmode with graphics (no window: a batchmode player renders no
// camera by itself, and a windowed player stalls in its Metal present while the Mac's screen is locked).
// Screen-space UI (Canvases) is hidden: the capture holds the camera's picture only.
// A BEATS.json cutscene (Resources/Cinematics/<name>.prefab, forge.py cine-build) plays its own Timeline (CineCutscene)
// in game time, so Timeline frame k is capture frame k; its beats make the frame log's shot list (cuts, whips, height
// bands, stills). Else <name> is a shot list in code (CineShots).
// The subject is -cine-subject, else the object tagged Player, else the one named Player. The other Cinemachine cameras
// are off while the shots play; the brain cuts between shots (no blend). Silent unless -sound.
// A portrait size (height > width, the vertical format) is its own pass: CineShots reframes the presets for it, and a
// cutscene reframes every beat's rig (CineRig.Portrait); the log says "portrait_reframed": true only then, and logs
// the portrait height bands (CineRig.PortraitBand).
// Output: <dir>/frames/00000.png ..., <dir>/framelog.json; one "[cine]" line per step in the player log; the player
// quits with 0 when every frame is saved, 2 on a setup error (no camera, unknown name).
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using Unity.Cinemachine;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace __PROJECT__.Cinematics
{
    public class CinePlayer : MonoBehaviour
    {
        string cineName, outDir, subjectName;
        int fps = 30, width = 1920, height = 1080, warmup = 15;
        Camera cam;
        RenderTexture rt;
        Rect rectBefore;
        Texture2D readback;
        FrameLog log;
        List<CineShot> shots;
        CineCutscene cut;
        readonly List<FrameLog.Shot> logShots = new List<FrameLog.Shot>();
        readonly List<Behaviour> disabled = new List<Behaviour>();
        bool done, started, portrait, reframed;
        int settled;

        public static CinePlayer Instance { get; private set; }
        /// <summary>A capture is running: game code can skip what a cinematic should not show.</summary>
        public static bool Capturing => Instance != null && !Instance.done;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Boot()
        {
            var args = Environment.GetCommandLineArgs();
            var name = Arg(args, "-cinematic");
            if (name == null || Instance != null) return;
            if (!Debug.isDebugBuild)
            {
                Debug.Log("[cine] a release build ignores -cinematic (development builds only)");
                return;
            }
            var go = new GameObject("CinePlayer");
            DontDestroyOnLoad(go);   // a scenario may load its scene again right after the first one
            var p = go.AddComponent<CinePlayer>();
            p.cineName = name;
            p.outDir = Arg(args, "-cine-out") ?? Path.Combine(Application.persistentDataPath, "cine", name);
            p.subjectName = Arg(args, "-cine-subject");
            p.fps = Int(args, "-cine-fps", 30);
            p.width = Int(args, "-cine-width", 1920);
            p.height = Int(args, "-cine-height", 1080);
            p.warmup = Int(args, "-cine-warmup", 15);
            if (Array.IndexOf(args, "-sound") < 0) AudioListener.volume = 0f;   // captures are silent
            Instance = p;
        }

        static string Arg(string[] args, string name)
        {
            var i = Array.IndexOf(args, name);
            return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
        }

        static int Int(string[] args, string name, int fallback) =>
            int.TryParse(Arg(args, name), NumberStyles.Integer, CultureInfo.InvariantCulture, out var v) && v > 0 ? v : fallback;

        void Start() => StartCoroutine(Run());

        void OnEnable() => SceneManager.sceneLoaded += Loaded;

        void OnDisable() => SceneManager.sceneLoaded -= Loaded;

        void Loaded(Scene scene, LoadSceneMode mode)
        {
            if (!started) settled = 0;   // the warm-up counts from the last scene load
            else if (!done) Debug.LogWarning($"[cine] scene {scene.name} loaded during the capture: the shots lose their subject");
        }

        IEnumerator Run()
        {
            Time.captureFramerate = fps;
            // the scene settles (the game's own Start, the first pose, a scenario's own scene load)
            for (settled = 0; settled < warmup; settled++) yield return null;
            started = true;

            cam = Camera.main;
            if (cam == null) { Fail("no Main Camera (a Camera tagged MainCamera)"); yield break; }
            var brain = cam.GetComponent<CinemachineBrain>();
            if (brain == null) brain = cam.gameObject.AddComponent<CinemachineBrain>();
            brain.DefaultBlend = new CinemachineBlendDefinition(CinemachineBlendDefinition.Styles.Cut, 0f);
            brain.UpdateMethod = CinemachineBrain.UpdateMethods.LateUpdate;

            // a BEATS.json cutscene (Resources/Cinematics/<name>, forge.py cine-build) plays its own Timeline; else a
            // shot list in code (CineShots)
            if (Resources.Load<GameObject>("Cinematics/" + cineName) != null && Array.IndexOf(CineShots.Names, cineName) < 0)
            {
                cut = CineCutscene.Spawn(cineName);
                if (cut == null) { Fail($"cutscene '{cineName}' did not load"); yield break; }
            }
            var subject = !string.IsNullOrEmpty(subjectName) || cut == null ? FindSubject() : CineCutscene.FindSubject(cut.SubjectName);
            if (subject == null) { Fail($"no subject (-cine-subject {subjectName ?? "-"}, a Player tag or an object named Player)"); yield break; }
            CineTarget target = null;
            if (cut == null)
            {
                target = new GameObject("CineTarget").AddComponent<CineTarget>();
                target.Subject = subject;
                target.Height = HeightOf(subject);
                target.Snap();
            }

            // only the cinematic's cameras, no screen-space UI (before the rigs exist: GetComponentsInChildren on an
            // inactive root still returns the root's own components)
            foreach (var root in SceneManager.GetActiveScene().GetRootGameObjects())
            {
                if (cut != null && root == cut.gameObject) continue;
                foreach (var c in root.GetComponentsInChildren<CinemachineVirtualCameraBase>())
                    if (c.enabled) { c.enabled = false; disabled.Add(c); }
                foreach (var c in root.GetComponentsInChildren<Canvas>())
                    if (c.enabled && c.isRootCanvas && c.renderMode != RenderMode.WorldSpace) { c.enabled = false; disabled.Add(c); }
            }

            portrait = height > width;   // the vertical format: its own pass, the presets reframed (not a crop)
            if (cut == null)
            {
                shots = CineShots.Build(cineName, target, cam, portrait);
                if (shots == null) { Fail($"unknown cinematic '{cineName}' (known: {string.Join(", ", CineShots.Names)}, or a cutscene in Resources/Cinematics)"); yield break; }
            }
            reframed = portrait;   // CineShots.Build(portrait) and Begin(portrait) both reframe every shot

            var frames = Path.Combine(outDir, "frames");
            Directory.CreateDirectory(frames);
            foreach (var old in Directory.GetFiles(frames, "*.png")) File.Delete(old);
            rt = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB) { name = "CineCapture" };
            rt.Create();
            readback = new Texture2D(width, height, TextureFormat.RGB24, false);
            cam.targetTexture = rt;
            rectBefore = cam.rect;
            cam.rect = new Rect(0f, 0f, 1f, 1f);   // AspectLock letterboxed it to the window; it skips a camera with a target
            cam.aspect = width / (float)height;
            cam.enabled = false;   // rendered by hand at the end of each frame (Grab): the same in a window and in -batchmode
            log = new FrameLog(cam, subject);
            var total = 0;
            if (cut != null)
            {
                for (var i = 0; i < cut.Beats.Length; i++)
                {
                    var b = cut.Beats[i];
                    var rig = i < cut.Rigs.Length ? cut.Rigs[i] : null;
                    var band = portrait ? CineRig.PortraitBand(b.Shot, b.HeightLo, b.HeightHi, rig != null ? rig.FollowPct : 60f)
                             : b.HeightHi > 0f ? new Vector2(b.HeightLo, b.HeightHi) : (Vector2?)null;
                    logShots.Add(new FrameLog.Shot { Name = b.Id, Type = b.Shot, First = b.First, Last = b.Last,
                                                     Subject = b.SubjectInFrame, Stills = b.Stills, Whip = b.Whip, Blend = b.BlendIn,
                                                     HeightBand = band, FeetHidden = !b.FeetVisible, Occluded = b.Occluded });
                }
                total = cut.Frames;
            }
            else
                foreach (var s in shots)
                {
                    var stills = new List<int>();
                    if (s.Stills != null)
                        foreach (var k in s.Stills)
                            if (k >= 0 && k < s.Frames) stills.Add(total + k);
                    logShots.Add(new FrameLog.Shot { Name = s.Name, Type = s.Type, First = total, Last = total + s.Frames - 1,
                                                     Subject = s.Subject, Stills = stills.ToArray(), HeightBand = s.HeightBand });
                    total += s.Frames;
                }
            Debug.Log($"[cine] start {cineName}: {(cut != null ? cut.Beats.Length + " beats (Timeline)" : shots.Count + " shots")}, {total} frames at {fps} fps, {width}x{height}, " +
                      $"{(portrait ? "portrait, " : "")}subject {subject.name} ({(target != null ? target.Height : CineCutscene.HeightOf(subject)):0.00} m, feet: {log.FeetSource}), out {outDir}");

            var eof = new WaitForEndOfFrame();
            var frame = 0;
            if (cut != null)
            {
                // the Timeline stepped by hand, frame k at k / fps, while Time.captureFramerate steps the game 1/fps
                if (!cut.Begin(subject, null, cam, manual: true, portrait: portrait)) { Fail($"cutscene {cineName} did not start"); yield break; }
                var beat = 0;
                double drift = 0;
                for (; frame < total; frame++)
                {
                    if (frame > 0) cut.Step(frame);   // frame 0: Begin showed it
                    yield return eof;
                    Grab(Path.Combine(frames, frame.ToString("00000", CultureInfo.InvariantCulture) + ".png"));
                    log.Sample(frame, Time.time);
                    if (cut != null && cut.Playing)
                        drift = Math.Max(drift, Math.Abs(cut.Director.time * fps - frame));
                    if (beat < cut.Beats.Length && cut.Beats[beat].First == frame)
                    {
                        var b = cut.Beats[beat++];
                        Debug.Log($"[cine] beat {b.Id} ({b.Shot}, {(b.BlendIn > 0 ? "blend " + b.BlendIn : "cut")}) frames {b.First}-{b.Last}: " +
                                  $"live {brain.ActiveVirtualCamera?.Name ?? "none"}, Timeline frame {(cut.Playing ? cut.Director.time * fps : -1):0.00}");
                    }
                    yield return null;
                }
                Debug.Log($"[cine] Timeline frame drift: at most {drift:0.000} frames from the capture frame");
                Finish();
                yield break;
            }
            CineShot live = null;
            foreach (var s in shots)
            {
                if (live != null) live.Rig.SetActive(false);
                s.Rig.SetActive(true);
                live = s;
                for (var k = 0; k < s.Frames; k++)
                {
                    s.Tick?.Invoke(k);       // after the game's Update, before Cinemachine's LateUpdate
                    yield return eof;        // the frame has rendered into rt
                    Grab(Path.Combine(frames, frame.ToString("00000", CultureInfo.InvariantCulture) + ".png"));
                    log.Sample(frame, Time.time);
                    if (k == 0)
                        Debug.Log($"[cine] shot {s.Name} ({s.Type}) frames {frame}-{frame + s.Frames - 1}: live {brain.ActiveVirtualCamera?.Name ?? "none"}");
                    frame++;
                    yield return null;
                }
            }
            Finish();
        }

        void Grab(string path)
        {
            cam.Render();
            var was = RenderTexture.active;
            RenderTexture.active = rt;
            readback.ReadPixels(new Rect(0, 0, width, height), 0, 0, false);
            RenderTexture.active = was;
            File.WriteAllBytes(path, readback.EncodeToPNG());
        }

        Transform FindSubject()
        {
            GameObject go = null;
            if (!string.IsNullOrEmpty(subjectName)) go = GameObject.Find(subjectName);
            else
            {
                go = GameObject.FindWithTag("Player");
                if (go == null) go = GameObject.Find("Player");
            }
            return go != null ? go.transform : null;
        }

        static float HeightOf(Transform subject)
        {
            var any = false;
            var b = new Bounds();
            foreach (var r in subject.GetComponentsInChildren<Renderer>())
            {
                if (!r.enabled || r is ParticleSystemRenderer) continue;
                if (!any) { b = r.bounds; any = true; } else b.Encapsulate(r.bounds);
            }
            if (any && b.size.y > 0.3f) return b.size.y;
            var cc = subject.GetComponent<CharacterController>();
            return cc != null ? cc.height : 1.8f;
        }

        void Save(bool complete)
        {
            if (log == null) return;
            var path = Path.Combine(outDir, "framelog.json");
            log.Save(path, fps, width, height, logShots, cineName,
                     $"  \"complete\": {(complete ? "true" : "false")},\n  \"capture\": \"camera-rendertexture\",\n  \"portrait\": {(portrait ? "true" : "false")},\n  \"portrait_reframed\": {(reframed ? "true" : "false")},\n  \"warmup_frames\": {warmup}");
            Debug.Log($"[cine] log {path}: {log.Count} frames{(complete ? "" : " (cut short)")}");
        }

        void Finish()
        {
            done = true;
            cam.targetTexture = null;
            cam.rect = rectBefore;
            cam.ResetAspect();
            cam.enabled = true;
            if (shots != null) foreach (var s in shots) if (s.Rig != null) s.Rig.SetActive(false);
            if (cut != null) cut.Skip();
            foreach (var b in disabled) if (b != null) b.enabled = true;
            Save(true);
            Time.captureFramerate = 0;
            Debug.Log($"[cine] done {cineName}: {log.Count} frames");
            Quit(0);
        }

        void Fail(string why)
        {
            done = true;
            Debug.LogError("[cine] " + why);
            Quit(2);
        }

        void OnApplicationQuit()
        {
            if (!done && log != null)
            {
                done = true;
                Save(false);   // the game quit first (a scenario ended): keep what was captured
            }
        }

        void OnDestroy()
        {
            if (Instance == this) Instance = null;
            if (rt != null) { if (cam != null && cam.targetTexture == rt) cam.targetTexture = null; rt.Release(); Destroy(rt); }
            if (readback != null) Destroy(readback);
            log?.Release();
        }

        static void Quit(int code)
        {
            Console.Out.Flush();
            if (Application.isEditor) return;
            // a player launched in the background can hang in Application.Quit: a watchdog ends it with the same code
            var watchdog = new System.Threading.Thread(() =>
            {
                System.Threading.Thread.Sleep(5000);
                Environment.Exit(code);
            }) { IsBackground = true, Name = "cine-quit-watchdog" };
            watchdog.Start();
            Application.Quit(code);
        }
    }
}
