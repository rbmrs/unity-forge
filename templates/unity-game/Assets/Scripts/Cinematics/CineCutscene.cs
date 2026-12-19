// forge-cinematics: a cutscene built from Cinematics/<name>/BEATS.json (python3 Scripts/forge.py cine-build <name>, which
// runs CineBuilder). The prefab Assets/Resources/Cinematics/<name>.prefab holds a PlayableDirector with the Timeline,
// one CineRig camera per beat under "Rigs", and this component with the beat rows. It plays in the game at runtime:
//   CineCutscene.Play("intro", player, c => { ... });   // finished: the game has the camera and the player again
// and `forge.py cine <name>` captures the same Timeline frame-exact (CinePlayer). Play binds the Timeline to the scene
// at runtime (the prefab knows no scene): the Cinemachine track to the main camera's CinemachineBrain, the "Subject"
// track to the subject, the "Stills" signals to this object; the rigs follow a CineTarget on the subject (smoothed,
// mid-body, 0.5 m ahead). The subject acts through the game's ICineActor (its own motor); with none it stands.
// Screen-space UI is hidden while it plays. Each start and end is one "[cine] cutscene" line in the player log.
// Development builds also take -cutscene <name> on the command line: the cutscene plays once the scene has settled
// (-cutscene-warmup frames, default 15), and -cutscene-quit quits the player with 0 when it finished (forge.py play).
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using Unity.Cinemachine;
using UnityEngine;
using UnityEngine.Playables;
using UnityEngine.SceneManagement;
using UnityEngine.Timeline;

namespace __PROJECT__.Cinematics
{
    [RequireComponent(typeof(PlayableDirector))]
    public class CineCutscene : MonoBehaviour, INotificationReceiver
    {
        [Serializable]
        public class Beat
        {
            public string Id, Shot, Action;
            public int First, Last, BlendIn;
            public bool SubjectInFrame = true, Whip;
            public bool FeetVisible = true;    // false: the subject's feet are out of frame (the feet gate skips it)
            public bool Occluded;              // the beat means to hide the subject (the occlusion gate skips it)
            public int[] Stills = new int[0];
            public float HeightLo, HeightHi;   // 0, 0: the shot type's band
        }

        public string CutsceneName;
        public int Fps = 30;
        public int Frames;
        [Tooltip("The object the shots frame and the actions drive; empty: tagged Player, else named Player.")]
        public string SubjectName;
        public Beat[] Beats = new Beat[0];
        public CineRig[] Rigs = new CineRig[0];
        public bool HideScreenUI = true;

        /// <summary>The subject's ICineActor (null: the subject only stands).</summary>
        public ICineActor Actor { get; private set; }
        /// <summary>The subject's yaw when the cutscene started: beat headings count from it.</summary>
        public float StartYaw { get; private set; }
        public Transform Subject { get; private set; }
        public CineTarget Target { get; private set; }
        public PlayableDirector Director => director != null ? director : director = GetComponent<PlayableDirector>();
        public bool Playing { get; private set; }
        /// <summary>Played for a portrait frame: every rig reframed (CineRig.Portrait), the vertical pass.</summary>
        public bool Portrait { get; private set; }
        /// <summary>A still frame's signal fired (capture-wide frame).</summary>
        public event Action<int> Still;
        public event Action<CineCutscene> Finished;

        PlayableDirector director;
        readonly List<Behaviour> hidden = new List<Behaviour>();
        Action<CineCutscene> onFinished;
        float startedAt;
        int startFrame;

        /// <summary>Starts cutscene `name` (Resources/Cinematics/<name>) on subject (null: SubjectName, the Player tag,
        /// an object named Player); null when it cannot (logged).</summary>
        public static CineCutscene Play(string name, Transform subject = null, Action<CineCutscene> finished = null)
        {
            var c = Spawn(name);
            if (c == null) return null;
            if (!c.Begin(subject, finished)) { Destroy(c.gameObject); return null; }
            return c;
        }

        /// <summary>The cutscene's prefab made in the scene, not started (CinePlayer binds and starts it itself).</summary>
        public static CineCutscene Spawn(string name)
        {
            var prefab = Resources.Load<GameObject>("Cinematics/" + name);
            if (prefab == null)
            {
                Debug.LogError($"[cine] no cutscene '{name}' (Resources/Cinematics/{name}.prefab: run forge.py cine-build {name})");
                return null;
            }
            var go = Instantiate(prefab);
            go.name = prefab.name;
            var c = go.GetComponent<CineCutscene>();
            if (c == null) Debug.LogError($"[cine] Resources/Cinematics/{name} has no CineCutscene");
            return c;
        }

        /// <summary>Binds the Timeline to the scene and plays it from frame 0, through camera (null: the main camera).
        /// Manual (a capture): the Timeline moves only on Step, one call per frame. Portrait: every beat reframed for a
        /// tall frame (CineRig), as the vertical pass needs.</summary>
        public bool Begin(Transform subject = null, Action<CineCutscene> finished = null, Camera camera = null, bool manual = false,
                          bool portrait = false)
        {
            Portrait = portrait;
            Subject = subject != null ? subject : FindSubject(SubjectName);
            if (Subject == null)
            {
                Debug.LogError($"[cine] cutscene {CutsceneName}: no subject ({(string.IsNullOrEmpty(SubjectName) ? "a Player tag or an object named Player" : SubjectName)})");
                return false;
            }
            var cam = camera != null ? camera : Camera.main;
            if (cam == null)
            {
                Debug.LogError($"[cine] cutscene {CutsceneName}: no Main Camera");
                return false;
            }
            var brain = cam.GetComponent<CinemachineBrain>();
            if (brain == null) brain = cam.gameObject.AddComponent<CinemachineBrain>();
            onFinished = finished;
            StartYaw = Subject.eulerAngles.y;
            Target = new GameObject("CineTarget " + CutsceneName).AddComponent<CineTarget>();
            Target.Subject = Subject;
            Target.Height = HeightOf(Subject);
            Target.Snap();
            foreach (var r in Rigs) if (r != null) r.Bind(Target, Target.Height, cam, portrait);
            var timeline = Director.playableAsset as TimelineAsset;
            if (timeline == null)
            {
                Debug.LogError($"[cine] cutscene {CutsceneName}: the director has no Timeline");
                return false;
            }
            foreach (var track in timeline.GetOutputTracks())
            {
                if (track is CinemachineTrack) Director.SetGenericBinding(track, brain);
                else if (track is CineActorTrack) Director.SetGenericBinding(track, Subject.gameObject);
                else if (track is SignalTrack) Director.SetGenericBinding(track, gameObject);
            }
            Actor = Subject.GetComponentInParent<ICineActor>();
            if (Actor == null) Actor = Subject.GetComponentInChildren<ICineActor>();
            if (Actor == null) Debug.LogWarning($"[cine] cutscene {CutsceneName}: {Subject.name} has no ICineActor: it stands through the actions");
            else Actor.CineBegin();
            if (HideScreenUI)
                foreach (var root in SceneManager.GetActiveScene().GetRootGameObjects())
                    foreach (var c in root.GetComponentsInChildren<Canvas>())
                        if (c.enabled && c.isRootCanvas && c.renderMode != RenderMode.WorldSpace) { c.enabled = false; hidden.Add(c); }
            // game time: a capture's Time.captureFramerate steps it 1/fps a frame; but the frame Play is called in
            // already moves it one step (the director updates after the scripts), so a capture steps it by hand
            Director.timeUpdateMode = manual ? DirectorUpdateMode.Manual : DirectorUpdateMode.GameTime;
            Director.extrapolationMode = DirectorWrapMode.None;
            Director.stopped += Stopped;
            Playing = true;
            startedAt = Time.time;
            startFrame = Time.frameCount;
            Director.time = 0;
            Director.Play();
            Director.Evaluate();   // frame 0 now, before the camera renders this frame
            Debug.Log($"[cine] cutscene {CutsceneName} play: {Beats.Length} beats, {Frames} frames at {Fps} fps " +
                      $"({Frames / (float)Mathf.Max(1, Fps):0.00} s), subject {Subject.name} ({Target.Height:0.00} m), " +
                      $"actor {(Actor != null ? Actor.GetType().Name : "none")}");
            return true;
        }

        void Stopped(PlayableDirector d)
        {
            if (!Playing) return;
            Playing = false;
            Director.stopped -= Stopped;
            Actor?.CineEnd();
            foreach (var b in hidden) if (b != null) b.enabled = true;
            hidden.Clear();
            Debug.Log($"[cine] cutscene {CutsceneName} finished: {Time.frameCount - startFrame} frames, " +
                      $"{Time.time - startedAt:0.00} s of game time (Timeline {Frames / (float)Mathf.Max(1, Fps):0.00} s)");
            if (Target != null) Destroy(Target.gameObject);
            var f = onFinished;
            onFinished = null;
            f?.Invoke(this);
            Finished?.Invoke(this);
            Destroy(gameObject);
        }

        /// <summary>A manual cutscene (a capture) shows capture-wide frame: call once per frame, after the scripts'
        /// Update, before the cameras' LateUpdate (a coroutine's yield return null resumes there).</summary>
        public void Step(int frame)
        {
            if (!Playing) return;
            Director.time = frame / (double)Mathf.Max(1, Fps);
            Director.Evaluate();
        }

        /// <summary>Ends the cutscene now (a skip): the same as reaching its end.</summary>
        public void Skip()
        {
            if (Playing) Director.Stop();
        }

        void OnDestroy()
        {
            if (Playing)
            {
                Playing = false;
                Actor?.CineEnd();
                foreach (var b in hidden) if (b != null) b.enabled = true;
                if (Target != null) Destroy(Target.gameObject);
            }
        }

        public void OnNotify(Playable origin, INotification notification, object context)
        {
            if (!(notification is SignalEmitter e)) return;
            var frame = Mathf.RoundToInt((float)e.time * Fps);
            Debug.Log($"[cine] cutscene {CutsceneName} still frame {frame}");
            Still?.Invoke(frame);
        }

        public static Transform FindSubject(string name)
        {
            GameObject go = null;
            if (!string.IsNullOrEmpty(name)) go = GameObject.Find(name);
            else
            {
                go = GameObject.FindWithTag("Player");
                if (go == null) go = GameObject.Find("Player");
            }
            return go != null ? go.transform : null;
        }

        /// <summary>The subject's height, metres: its renderers' box, else its CharacterController, else 1.8.</summary>
        public static float HeightOf(Transform subject)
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

        // -cutscene <name>: play it at runtime once the scene settles (development builds; forge.py play --extra)
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Boot()
        {
            var args = Environment.GetCommandLineArgs();
            var i = Array.IndexOf(args, "-cutscene");
            if (i < 0 || i + 1 >= args.Length) return;
            if (!Debug.isDebugBuild)
            {
                Debug.Log("[cine] a release build ignores -cutscene (development builds only)");
                return;
            }
            var w = Array.IndexOf(args, "-cutscene-warmup");
            var warmup = w >= 0 && w + 1 < args.Length && int.TryParse(args[w + 1], NumberStyles.Integer, CultureInfo.InvariantCulture, out var n) ? n : 15;
            var go = new GameObject("CineCutsceneBoot");
            DontDestroyOnLoad(go);
            go.AddComponent<Runner>().Go(args[i + 1], warmup, Array.IndexOf(args, "-cutscene-quit") >= 0);
        }

        class Runner : MonoBehaviour
        {
            public void Go(string name, int warmup, bool quit) => StartCoroutine(Run(name, warmup, quit));

            IEnumerator Run(string name, int warmup, bool quit)
            {
                for (var k = 0; k < warmup; k++) yield return null;
                var done = false;
                var c = Play(name, null, _ => done = true);
                if (c == null)
                {
                    if (quit) Application.Quit(2);
                    yield break;
                }
                while (!done) yield return null;
                Debug.Log($"[cine] cutscene {name}: the director finished; the game has the camera back");
                if (quit)
                {
                    yield return null;
                    Application.Quit(0);
                }
                Destroy(gameObject);
            }
        }
    }
}
