// forge-cinematics: plays a named shot list (CineShots) and captures it frame-exact: one PNG per frame plus the frame log
// tools/cine_gates.py reads (FrameLog). Started by the player's command line, development builds only (a release build
// ignores it):
//   python3 Scripts/forge.py cine <name> [--scenario <n>] [--fps 30] [--width 1920] [--height 1080]
// runs the development player with graphics and
//   -cinematic <name> -cine-out <dir> [-cine-fps 30] [-cine-width 1920] [-cine-height 1080] [-cine-subject <object>]
//   [-cine-warmup 15] -mute
// Time.captureFramerate = fps, so game time moves exactly 1/fps per rendered frame however long a frame takes to render
// and save: the video plays at the game's own speed. The main camera renders into a width x height RenderTexture for
// the capture, so the frame size never depends on the window or a Retina screen; screen-space UI (Canvases) is hidden.
// The subject is -cine-subject, else the object tagged Player, else the one named Player. The other Cinemachine cameras
// are off while the shots play; the brain cuts between shots (no blend). Silent unless -sound.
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
        Texture2D readback;
        FrameLog log;
        List<CineShot> shots;
        readonly List<FrameLog.Shot> logShots = new List<FrameLog.Shot>();
        readonly List<Behaviour> disabled = new List<Behaviour>();
        bool done;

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
            var p = new GameObject("CinePlayer").AddComponent<CinePlayer>();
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

        IEnumerator Run()
        {
            Time.captureFramerate = fps;
            for (var i = 0; i < warmup; i++) yield return null;   // the scene settles (the game's own Start, the first pose)

            cam = Camera.main;
            if (cam == null) { Fail("no Main Camera (a Camera tagged MainCamera)"); yield break; }
            var brain = cam.GetComponent<CinemachineBrain>();
            if (brain == null) brain = cam.gameObject.AddComponent<CinemachineBrain>();
            brain.DefaultBlend = new CinemachineBlendDefinition(CinemachineBlendDefinition.Styles.Cut, 0f);
            brain.UpdateMethod = CinemachineBrain.UpdateMethods.LateUpdate;

            var subject = FindSubject();
            if (subject == null) { Fail($"no subject (-cine-subject {subjectName ?? "-"}, a Player tag or an object named Player)"); yield break; }
            var target = new GameObject("CineTarget").AddComponent<CineTarget>();
            target.Subject = subject;
            target.Height = HeightOf(subject);
            target.Snap();

            shots = CineShots.Build(cineName, target, cam);
            if (shots == null) { Fail($"unknown cinematic '{cineName}' (known: {string.Join(", ", CineShots.Names)})"); yield break; }

            // only the cinematic's cameras, no screen-space UI
            foreach (var root in SceneManager.GetActiveScene().GetRootGameObjects())
            {
                foreach (var c in root.GetComponentsInChildren<CinemachineVirtualCameraBase>())
                    if (c.enabled) { c.enabled = false; disabled.Add(c); }
                foreach (var c in root.GetComponentsInChildren<Canvas>())
                    if (c.enabled && c.isRootCanvas && c.renderMode != RenderMode.WorldSpace) { c.enabled = false; disabled.Add(c); }
            }

            var frames = Path.Combine(outDir, "frames");
            Directory.CreateDirectory(frames);
            foreach (var old in Directory.GetFiles(frames, "*.png")) File.Delete(old);
            rt = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB) { name = "CineCapture" };
            rt.Create();
            readback = new Texture2D(width, height, TextureFormat.RGB24, false);
            cam.targetTexture = rt;
            cam.aspect = width / (float)height;
            log = new FrameLog(cam, subject);
            var total = 0;
            foreach (var s in shots)
            {
                logShots.Add(new FrameLog.Shot { Name = s.Name, Type = s.Type, First = total, Last = total + s.Frames - 1, Subject = s.Subject });
                total += s.Frames;
            }
            Debug.Log($"[cine] start {cineName}: {shots.Count} shots, {total} frames at {fps} fps, {width}x{height}, " +
                      $"subject {subject.name} ({target.Height:0.00} m, feet: {log.FeetSource}), out {outDir}");

            var eof = new WaitForEndOfFrame();
            var frame = 0;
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
                    frame++;
                    yield return null;
                }
            }
            Finish();
        }

        void Grab(string path)
        {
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
                     $"  \"complete\": {(complete ? "true" : "false")},\n  \"capture\": \"camera-rendertexture\",\n  \"warmup_frames\": {warmup}");
            Debug.Log($"[cine] log {path}: {log.Count} frames{(complete ? "" : " (cut short)")}");
        }

        void Finish()
        {
            done = true;
            cam.targetTexture = null;
            cam.ResetAspect();
            foreach (var s in shots) if (s.Rig != null) s.Rig.SetActive(false);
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
