// forge-cinematics: builds a cutscene's Timeline from its beat sheet. Run by
//   python3 Scripts/forge.py cine-build <name>
// which checks Cinematics/<name>/BEATS.json (cine_beats.py), writes STORYBOARD.md beside it and the normalised rows
// (every preset default filled) to Logs/cine/<name>/beats.build.json, then runs this with -cineBeats <that file>.
// It makes, each time from scratch (a fix is a number edit in BEATS.json and a rerun):
//   Assets/Cinematics/<name>/<name>.playable    the Timeline, at the beat sheet's fps:
//     "Rigs"          activation track: the beat cameras are on only while the cutscene plays
//     "Cameras"       Cinemachine track: one CinemachineShot per beat; a blend of N frames is the outgoing shot running
//                     N frames into the next beat (Timeline blends the overlap), a cut is clips end to start
//     "Camera moves"  CineRigTrack: each beat's camera numbers eased start -> end
//     "Subject"       CineActorTrack: what the subject does (idle, walk, run, attack) through the game's ICineActor
//     "Stills"        signal track: a CineStill signal on each still frame
//   Assets/Cinematics/<name>/CineStill.signal    the stills' signal
//   Assets/Resources/Cinematics/<name>.prefab     PlayableDirector + CineCutscene (the beat rows) + one CinemachineCamera
//                                                 per beat (OrbitalFollow + RotationComposer + CineRig) under "Rigs"
// The scene bindings (brain, subject) are made at runtime by CineCutscene.Play: the prefab works in any scene.
using System;
using System.Collections.Generic;
using System.IO;
using Unity.Cinemachine;
using UnityEditor;
using UnityEngine;
using UnityEngine.Playables;
using UnityEngine.Timeline;
using __PROJECT__.Cinematics;

namespace __PROJECT__.EditorTools.Cinematics
{
    public static class CineBuilder
    {
        [Serializable]
        public class Row
        {
            public string id, shot, action;
            public int first, last, blendIn;
            public float heading;
            public int[] attackFrames = new int[0];
            public float angle0, angle1, dist0, dist1, height0, height1, lens0, lens1;
            public bool whip, subjectInFrame = true, worldBinding, feetVisible = true, occluded;
            public int[] stills = new int[0];
            public float heightLo, heightHi, damping, aimDamping, screenX, screenY;
        }

        [Serializable]
        public class Sheet
        {
            public string name, subject;
            public int fps, frames;
            public float followPct = 60f, sensorMm = 24f;
            public Row[] beats = new Row[0];
        }

        /// <summary>-cineBeats <beats.build.json>: builds that cutscene. Exits 0, or 1 with a [forge] FAILED row.</summary>
        public static void Build()
        {
            var args = Environment.GetCommandLineArgs();
            var i = Array.IndexOf(args, "-cineBeats");
            if (i < 0 || i + 1 >= args.Length)
            {
                ForgeLog.Row("cine-build", "-", new Dictionary<string, object> { ["why"] = "no -cineBeats <file>" }, "failed");
                EditorApplication.Exit(1);
                return;
            }
            try
            {
                var sheet = JsonUtility.FromJson<Sheet>(File.ReadAllText(args[i + 1]));
                Build(sheet);
            }
            catch (Exception e)
            {
                ForgeLog.Row("cine-build", args[i + 1], new Dictionary<string, object> { ["why"] = e.GetType().Name + ": " + e.Message }, "failed");
                Debug.LogException(e);
                EditorApplication.Exit(1);
            }
        }

        /// <summary>Builds the Timeline, the signal and the prefab of a normalised beat sheet; returns the prefab path.</summary>
        public static string Build(Sheet sheet)
        {
            if (string.IsNullOrEmpty(sheet.name)) throw new ArgumentException("the sheet has no name");
            if (sheet.beats == null || sheet.beats.Length == 0) throw new ArgumentException("the sheet has no beats");
            var fps = Mathf.Max(1, sheet.fps);
            var folder = $"Assets/Cinematics/{sheet.name}";
            var resources = "Assets/Resources/Cinematics";
            Directory.CreateDirectory(Path.Combine(ForgeLog.ProjectRoot, folder));
            Directory.CreateDirectory(Path.Combine(ForgeLog.ProjectRoot, resources));
            var timelinePath = $"{folder}/{sheet.name}.playable";
            var signalPath = $"{folder}/CineStill.signal";
            var prefabPath = $"{resources}/{sheet.name}.prefab";
            AssetDatabase.DeleteAsset(prefabPath);
            AssetDatabase.DeleteAsset(timelinePath);
            AssetDatabase.DeleteAsset(signalPath);

            var timeline = ScriptableObject.CreateInstance<TimelineAsset>();
            timeline.editorSettings.frameRate = fps;
            AssetDatabase.CreateAsset(timeline, timelinePath);   // first: tracks and clips become its sub-assets
            var still = ScriptableObject.CreateInstance<SignalAsset>();
            AssetDatabase.CreateAsset(still, signalPath);

            var root = new GameObject($"Cutscene {sheet.name}");
            var director = root.AddComponent<PlayableDirector>();
            director.playableAsset = timeline;
            director.playOnAwake = false;
            director.extrapolationMode = DirectorWrapMode.None;
            director.timeUpdateMode = DirectorUpdateMode.GameTime;
            var cut = root.AddComponent<CineCutscene>();
            cut.CutsceneName = sheet.name;
            cut.Fps = fps;
            cut.Frames = sheet.frames;
            cut.SubjectName = sheet.subject ?? "";
            var rigsRoot = new GameObject("Rigs");
            rigsRoot.transform.SetParent(root.transform, false);
            rigsRoot.SetActive(false);   // the activation track turns the beat cameras on while the cutscene plays

            double T(int frame) => frame / (double)fps;
            var end = T(sheet.frames);

            var rigsTrack = timeline.CreateTrack<ActivationTrack>(null, "Rigs");
            rigsTrack.postPlaybackState = ActivationTrack.PostPlaybackState.Inactive;
            var on = rigsTrack.CreateDefaultClip();
            on.start = 0;
            on.duration = end;
            on.displayName = "cameras on";
            director.SetGenericBinding(rigsTrack, rigsRoot);

            var camTrack = timeline.CreateTrack<CinemachineTrack>(null, "Cameras");
            var moveTrack = timeline.CreateTrack<CineRigTrack>(null, "Camera moves");
            var actorTrack = timeline.CreateTrack<CineActorTrack>(null, "Subject");
            var stillTrack = timeline.CreateTrack<SignalTrack>(null, "Stills");
            director.SetGenericBinding(stillTrack, root);

            var beats = new List<CineCutscene.Beat>();
            var rigs = new List<CineRig>();
            var stills = 0;
            for (var k = 0; k < sheet.beats.Length; k++)
            {
                var b = sheet.beats[k];
                var blendOut = k + 1 < sheet.beats.Length ? sheet.beats[k + 1].blendIn : 0;
                var go = new GameObject($"Cam {b.id} ({b.shot})");
                go.transform.SetParent(rigsRoot.transform, false);
                var rig = go.AddComponent<CineRig>();
                rig.BeatId = b.id;
                rig.Shot = b.shot;
                rig.First = b.first;
                rig.Last = b.last;
                rig.Fps = fps;
                rig.Angle0 = b.angle0; rig.Angle1 = b.angle1;
                rig.Dist0 = b.dist0; rig.Dist1 = b.dist1;
                rig.Height0 = b.height0; rig.Height1 = b.height1;
                rig.Lens0 = b.lens0; rig.Lens1 = b.lens1;
                rig.WorldBinding = b.worldBinding;
                rig.Whip = b.whip;
                rig.Damping = b.damping;
                rig.AimDamping = b.aimDamping;
                rig.Screen = new Vector2(b.screenX, b.screenY);
                rig.FollowPct = sheet.followPct;
                rig.SensorMm = sheet.sensorMm;
                rig.Configure(null);
                rigs.Add(rig);

                // the camera's span: the beat, plus the next beat's blend-in (the overlap Timeline blends)
                var shotClip = camTrack.CreateClip<CinemachineShot>();
                shotClip.start = T(b.first);
                shotClip.duration = T(b.last + 1 + blendOut) - T(b.first);
                shotClip.displayName = $"{b.id} {b.shot}";
                var shot = (CinemachineShot)shotClip.asset;
                shot.DisplayName = b.id;
                shot.VirtualCamera.exposedName = Guid.NewGuid().ToString("N");
                director.SetReferenceValue(shot.VirtualCamera.exposedName, rig.Cam);
                if (b.blendIn > 0) shotClip.blendInDuration = T(b.blendIn);
                if (blendOut > 0) shotClip.blendOutDuration = T(blendOut);

                var moveClip = moveTrack.CreateClip<CineRigClip>();
                moveClip.start = shotClip.start;
                moveClip.duration = shotClip.duration;
                moveClip.displayName = $"{b.id} move";
                var move = (CineRigClip)moveClip.asset;
                move.Rig.exposedName = Guid.NewGuid().ToString("N");
                director.SetReferenceValue(move.Rig.exposedName, rig);

                var actClip = actorTrack.CreateClip<CineActorClip>();
                actClip.start = T(b.first);
                actClip.duration = T(b.last + 1) - T(b.first);
                actClip.displayName = $"{b.id} {b.action}";
                var act = (CineActorClip)actClip.asset;
                act.Action = b.action;
                act.Heading = b.heading;
                act.Fps = fps;
                var local = new int[b.attackFrames?.Length ?? 0];
                for (var j = 0; j < local.Length; j++) local[j] = b.attackFrames[j] - b.first;
                act.AttackFrames = local;

                foreach (var f in b.stills ?? new int[0])
                {
                    var m = stillTrack.CreateMarker<SignalEmitter>(T(f));
                    m.asset = still;
                    m.retroactive = false;
                    m.emitOnce = false;
                    stills++;
                }
                beats.Add(new CineCutscene.Beat
                {
                    Id = b.id, Shot = b.shot, Action = b.action, First = b.first, Last = b.last, BlendIn = b.blendIn,
                    SubjectInFrame = b.subjectInFrame, Whip = b.whip, Stills = b.stills ?? new int[0],
                    HeightLo = b.heightLo, HeightHi = b.heightHi, FeetVisible = b.feetVisible, Occluded = b.occluded,
                });
            }
            cut.Beats = beats.ToArray();
            cut.Rigs = rigs.ToArray();
            EditorUtility.SetDirty(timeline);
            AssetDatabase.SaveAssets();
            var prefab = PrefabUtility.SaveAsPrefabAsset(root, prefabPath, out var saved);
            UnityEngine.Object.DestroyImmediate(root);
            if (!saved || prefab == null) throw new IOException($"could not save {prefabPath}");
            AssetDatabase.SaveAssets();

            // the saved prefab keeps its bindings and camera references
            var check = prefab.GetComponent<PlayableDirector>();
            var unresolved = 0;
            foreach (var track in timeline.GetOutputTracks())
                foreach (var clip in track.GetClips())
                {
                    if (clip.asset is CinemachineShot s && check.GetReferenceValue(s.VirtualCamera.exposedName, out _) == null) unresolved++;
                    if (clip.asset is CineRigClip c && check.GetReferenceValue(c.Rig.exposedName, out _) == null) unresolved++;
                }
            var rigsBound = check.GetGenericBinding(rigsTrack) != null;
            if (unresolved > 0 || !rigsBound)
                throw new InvalidOperationException($"the saved prefab lost {unresolved} camera reference(s){(rigsBound ? "" : " and the Rigs binding")}");
            ForgeLog.Row("cine-build", sheet.name, new Dictionary<string, object>
            {
                ["beats"] = sheet.beats.Length, ["frames"] = sheet.frames, ["fps"] = fps,
                ["seconds"] = (sheet.frames / (float)fps).ToString("0.00"), ["stills"] = stills,
                ["timeline"] = timelinePath, ["prefab"] = prefabPath,
            });
            return prefabPath;
        }
    }
}
