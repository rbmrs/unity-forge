// Tracer scene step (forge-game, "Tracer build"): builds Assets/Scenes/Tracer.unity from Docs/Tracer.json, which the
// tracer command writes (python3 <forge>/tools/forge.py tracer ...). Run it again after editing that file:
//   python3 Scripts/forge.py step --method __PROJECT__.EditorSteps.TracerScene.Build
// What it places, all from the json (every path inside the project):
//   ground   the ground prefab tiled over the arena and a margin past it
//   walls    the wall prefab around the arena's edge, facing in
//   layout   "ring" (landmark at the centre, targets round it), "lanes" (landmark at the far end, targets in staggered
//            rows), "clusters" (landmark in a corner, targets in groups), "platforms" (a platformer: each target on a
//            platform, reached by a jump)
//   landmark one large prop (the thing a player remembers); targets: TracerTarget objectives from the target prefabs
//   decor    props in clusters of two to four along the walls (more clusters in a bigger arena), clear of the start,
//            the targets and the landmark
//   set      the setting's set pieces beside the play path (the autopilot's nearest-first route from the start through
//            the targets), never on it; ground dressing patches over the arena and past the walls; a ring of
//            backdrop silhouettes outside the walls, scaled up, casting no shadow, so the arena never ends in a void
//   player   CharacterController + TracerInput + TracerMotor + TracerAutopilot (off) + TracerCineActor, the character
//            prefab as a child
//   camera   Main Camera with a CinemachineBrain; a CinemachineCamera with OrbitalFollow (third person, turned by
//            TracerOrbit) or Follow (top-down), and a RotationComposer
//   light    one sun, a fill under the camera (look.fill of the sun), trilight ambient, the sky (the json's sky material, else a procedural sky in the palette), fog
//            and a post volume as the art style says
//   UI       an overlay canvas (1920x1080, Expand) with an AspectFrame: title card, HUD, result card in TextMeshPro
//            with a font asset made from the style's font file
//   sound    TracerAudio with the json's cues (import settings set for each clip)
// It saves the scene, puts it first in the build list, and logs one [forge] row with its checks: a missing font or
// sound cue is a failed check (exit 1), never skipped. A game replaces this step with its own levels.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using __PROJECT__.Characters;
using __PROJECT__.EditorTools;
using __PROJECT__.Tracer;
using TMPro;
using Unity.Cinemachine;
using Unity.Cinemachine.TargetTracking;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;
using UnityEngine.TextCore.LowLevel;
using UnityEngine.UI;
using Object = UnityEngine.Object;

namespace __PROJECT__.EditorSteps
{
    public static class TracerScene
    {
        const string PlanPath = "Docs/Tracer.json";
        const string Generated = "Assets/Settings/Tracer";

        [Serializable]
        public class Cue
        {
            public string cue;
            public string[] clips = new string[0];
            public float volume = 1f;
            public bool spatial = true;
        }

        [Serializable]
        public class Palette
        {
            public string light = "#f2f2f2", dark = "#2b2b33", accent = "#e8553d", accent2 = "#f2d15c", sky = "#8fc3e8",
                horizon = "#d8e4ec", ground = "#6b7a5a", sun = "#fff4e0";
        }

        [Serializable]
        public class Look
        {
            public string tonemapping = "Neutral";   // None, Neutral, ACES
            public bool bloom;
            public bool fog;
            public float fogDensity = 0.012f;
            public bool hardShadows;
            public float sunPitch = 50f, sunYaw = -35f, sunIntensity = 1.3f;
            public float fill = 0.6f, fillMin = 0.9f;              // the camera fill, a share of the sun (the render pack's lighting.fill wins)
            public float saturation, contrast;   // Color Adjustments, -100..100
            public bool vignette, grain;
        }

        [Serializable]
        public class Plan
        {
            public string title = "Tracer";
            public string view = "third-person";
            public string layout = "ring";      // ring, lanes, clusters, platforms
            public string scene = "Assets/Scenes/Tracer.unity";
            public string character;
            public float arena = 24f;
            public int seed = 1;
            public float timeLimit = 90f;
            public string ground, wall, landmark, platform, sky, font;
            public string[] decor = new string[0];
            public string set = "";
            public string[] setPieces = new string[0];
            public string[] patches = new string[0];
            public string[] backdrops = new string[0];
            public string[] targets = new string[0];
            public int targetCount = 6;
            public int targetHealth = 3;
            public Palette palette = new Palette();
            public Look look = new Look();
            public Cue[] sfx = new Cue[0];
            public string controls;
        }

        public static void Build()
        {
            var checks = new Dictionary<string, object>();
            var failed = new List<string>();
            Plan plan;
            try
            {
                plan = JsonUtility.FromJson<Plan>(File.ReadAllText(PlanPath));
            }
            catch (Exception e)
            {
                ForgeLog.Row("tracer.scene", PlanPath, new Dictionary<string, object> { ["error"] = e.Message }, status: "failed");
                EditorApplication.Exit(1);
                return;
            }
            var topDown = plan.view == "top-down";   // "third-person" and "platformer" orbit the body
            var rng = new System.Random(plan.seed);

            // the scene first: NewScene unloads what was loaded before it (forge-game, "Unity gotchas")
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            Directory.CreateDirectory(Generated);
            AssetDatabase.Refresh();

            var half = plan.arena / 2f;
            var level = new GameObject("Level").transform;

            // ground: the prefab tiled past the walls, far enough that the camera never sees its edge
            var ground = Need<GameObject>(plan.ground, "ground", failed);
            var tiles = 0;
            if (ground != null)
            {
                var tile = Size(ground);
                var step = Mathf.Max(1f, Mathf.Min(tile.x, tile.z));
                var reach = half + (topDown ? 18f : 42f);   // under the backdrop ring too
                var n = Mathf.CeilToInt(reach / step);
                for (var ix = -n; ix < n; ix++)
                for (var iz = -n; iz < n; iz++)
                {
                    Place(ground, level, new Vector3((ix + 0.5f) * step, 0f, (iz + 0.5f) * step), 0f, "Ground");
                    tiles++;
                }
            }
            checks["ground_tiles"] = tiles;

            // walls round the edge, facing in
            var wall = Need<GameObject>(plan.wall, "wall", failed);
            var walls = 0;
            if (wall != null)
            {
                var length = Mathf.Max(0.5f, Size(wall).x);
                var per = Mathf.CeilToInt(plan.arena / length);
                var edge = per * length / 2f;
                for (var side = 0; side < 4; side++)
                for (var i = 0; i < per; i++)
                {
                    var along = -edge + (i + 0.5f) * length;
                    var yaw = side * 90f;
                    var pos = Quaternion.Euler(0f, yaw, 0f) * new Vector3(along, 0f, edge);
                    Place(wall, level, pos, yaw + 180f, "Wall");
                    walls++;
                }
                half = edge;
            }
            checks["walls"] = walls;

            // the layout (plan.layout): where the landmark, the targets and the decor clusters stand
            var start = new Vector3(0f, 0f, -half + (topDown ? 4f : 7.5f));   // the camera behind the body stays inside
            var landmark = Need<GameObject>(plan.landmark, "landmark", failed);
            var landmarkRadius = landmark != null ? Mathf.Max(Size(landmark).x, Size(landmark).z) / 2f : 1f;
            var platform = plan.layout == "platforms" ? Need<GameObject>(plan.platform, "platform", failed) : null;
            var platformTop = platform != null ? Size(platform).y : 0f;
            var count = Mathf.Max(1, plan.targetCount);
            var landmarkPos = Vector3.zero;
            var spots = new List<Vector3>();
            float Rand(float lo, float hi) => lo + (float)rng.NextDouble() * (hi - lo);
            switch (plan.layout)
            {
                case "lanes":
                    // the landmark at the far end, the targets in staggered rows of three between it and the start
                    landmarkPos = new Vector3(Rand(-2f, 2f), 0f, half - landmarkRadius - 2f);
                    var rows = Mathf.CeilToInt(count / 3f);
                    var z0 = start.z + 5f;
                    var z1 = landmarkPos.z - landmarkRadius - 2.5f;
                    for (var i = 0; i < count; i++)
                    {
                        int row = i / 3, col = i % 3;
                        var z = rows > 1 ? Mathf.Lerp(z0, z1, row / (rows - 1f)) : (z0 + z1) / 2f;
                        var x = (col - 1) * half * 0.42f + (row % 2 == 1 ? half * 0.18f : 0f) + Rand(-0.8f, 0.8f);
                        spots.Add(new Vector3(x, 0f, z));
                    }
                    break;
                case "clusters":
                    // the landmark in a far corner, the targets in two or three groups around the arena
                    landmarkPos = new Vector3((rng.NextDouble() < 0.5 ? -1f : 1f) * (half - landmarkRadius - 2f), 0f, half - landmarkRadius - 2f);
                    var groups = count <= 4 ? 2 : 3;
                    var centres = new List<Vector3>();
                    for (var tries = 0; centres.Count < groups && tries < 400; tries++)
                    {
                        var c = new Vector3(Rand(-half + 4f, half - 4f), 0f, Rand(-half + 4f, half - 4f));
                        if ((c - start).magnitude < 7f || (c - landmarkPos).magnitude < landmarkRadius + 5f) continue;
                        if (centres.Any(o => (o - c).magnitude < 7f)) continue;
                        centres.Add(c);
                    }
                    for (var i = 0; i < count; i++)
                    {
                        var c = centres.Count > 0 ? centres[i % centres.Count] : Vector3.zero;
                        var k = i / Mathf.Max(1, centres.Count);
                        var a = k * 2.1f + Rand(-0.3f, 0.3f);
                        spots.Add(c + new Vector3(Mathf.Sin(a), 0f, Mathf.Cos(a)) * (k == 0 ? 0f : Rand(1.8f, 2.6f)));
                    }
                    break;
                default:
                    // "ring" and "platforms": the landmark at the centre, the targets on a ring round it (a platformer
                    // puts each on a platform: reached only by a jump)
                    var ring = Mathf.Max(landmarkRadius + 4f, half * 0.55f);
                    for (var i = 0; i < count; i++)
                    {
                        var a = (i + 0.5f) / count * Mathf.PI * 2f + Rand(-0.15f, 0.15f);
                        var r = ring * Rand(0.85f, 1.15f);
                        spots.Add(new Vector3(Mathf.Sin(a) * r, 0f, Mathf.Cos(a) * r));
                    }
                    break;
            }
            if (landmark != null) Place(landmark, level, landmarkPos, (float)rng.NextDouble() * 360f, "Landmark");
            checks["layout"] = plan.layout;

            var sound = new GameObject("Sound").AddComponent<TracerAudio>();
            var targetPrefabs = plan.targets.Select(p => Need<GameObject>(p, "target", failed)).Where(p => p != null).ToArray();
            var placed = 0;
            var platforms = 0;
            for (var i = 0; targetPrefabs.Length > 0 && i < spots.Count; i++)
            {
                var pos = spots[i];
                if (platform != null)
                {
                    Place(platform, level, pos, (float)rng.NextDouble() * 90f, $"Platform{i + 1}");
                    pos.y = platformTop;
                    platforms++;
                }
                var go = Place(targetPrefabs[i % targetPrefabs.Length], level, pos, (float)rng.NextDouble() * 360f, $"Target{i + 1}");
                foreach (var t in go.GetComponentsInChildren<Transform>()) GameObjectUtility.SetStaticEditorFlags(t.gameObject, 0);   // it moves
                var target = go.AddComponent<TracerTarget>();
                Set(target, "health", plan.targetHealth);
                Set(target, "flash", Hex(plan.palette.accent2));
                Set(target, "sound", sound);
                placed++;
            }
            checks["targets"] = placed;
            if (platform != null) checks["platforms"] = platforms;
            if (placed == 0) failed.Add("no target placed");

            // decor in clusters of two to four along the walls (and beside the target groups), clear of the start, the
            // targets and the landmark
            var decor = plan.decor.Select(p => Need<GameObject>(p, "decor", failed)).Where(p => p != null).ToArray();
            var props = 0;
            if (decor.Length > 0)
            {
                var anchors = new List<Vector3>();
                var inset = half - 1.8f;
                var clusters = Mathf.Max(5, Mathf.RoundToInt(plan.arena * 0.35f));    // 26 m: 9, 18 m: 6
                for (var k = 0; k < clusters; k++)
                {
                    var side = rng.Next(4);
                    anchors.Add(Quaternion.Euler(0f, side * 90f, 0f) * new Vector3(Rand(-inset + 2f, inset - 2f), 0f, inset));
                }
                var taken = new List<Vector3>(spots) { start };
                foreach (var anchor in anchors)
                {
                    var n = rng.Next(2, 5);
                    for (var k = 0; k < n; k++)
                    {
                        var p = anchor + new Vector3(Rand(-1.6f, 1.6f), 0f, Rand(-1.6f, 1.6f));
                        if (Mathf.Abs(p.x) > half - 0.8f || Mathf.Abs(p.z) > half - 0.8f) continue;
                        if ((p - start).magnitude < 3f || (p - landmarkPos).magnitude < landmarkRadius + 1.2f) continue;
                        if (taken.Any(o => (o - p).magnitude < 1.4f)) continue;
                        Place(decor[rng.Next(decor.Length)], level, p, (float)rng.NextDouble() * 360f, "Decor");
                        taken.Add(p);
                        props++;
                    }
                }
            }
            checks["decor"] = props;
            PlaceSet(plan, level, rng, half, start, spots, landmarkPos, landmarkRadius, checks, failed);

            // the player: motor and collider on the root, the character prefab under it
            var character = Need<GameObject>(plan.character, "character", failed);
            var player = new GameObject("Player");
            player.transform.SetPositionAndRotation(start, Quaternion.identity);
            var controller = player.AddComponent<CharacterController>();
            var input = player.AddComponent<TracerInput>();
            var motor = player.AddComponent<TracerMotor>();
            var autopilot = player.AddComponent<TracerAutopilot>();
            autopilot.enabled = false;
            player.AddComponent<TracerCineActor>();   // a BEATS.json cutscene drives the player through it (forge-cinematics)
            var height = 1.8f;
            if (character != null)
            {
                var body = (GameObject)PrefabUtility.InstantiatePrefab(character, player.transform);
                body.transform.localPosition = Vector3.zero;
                body.transform.localRotation = Quaternion.identity;
                var b = BoundsOf(body);
                if (b.size.y > 0.3f) height = b.size.y;
                Set(motor, "character", body.GetComponent<CharacterAnimator>());
                if (body.GetComponent<CharacterAnimator>() == null) failed.Add("the character prefab has no CharacterAnimator");
            }
            controller.height = height;
            controller.radius = Mathf.Clamp(height * 0.18f, 0.2f, 0.5f);
            controller.center = new Vector3(0f, height / 2f + controller.skinWidth, 0f);
            controller.stepOffset = Mathf.Min(0.35f, height * 0.2f);
            controller.minMoveDistance = 0f;
            var aim = new GameObject("CameraTarget").transform;
            aim.SetParent(player.transform, false);
            aim.localPosition = new Vector3(0f, height * 0.85f, 0f);
            Set(motor, "input", input);
            Set(motor, "sound", sound);
            Set(motor, "view", topDown ? (int)TracerMotor.ViewKind.TopDown : (int)TracerMotor.ViewKind.ThirdPerson);
            Set(autopilot, "motor", motor);
            Set(autopilot, "input", input);
            checks["character_height_m"] = Math.Round(height, 2);

            // cameras: the Main Camera follows a CinemachineCamera
            var camGo = new GameObject("Main Camera") { tag = "MainCamera" };
            var cam = camGo.AddComponent<Camera>();
            cam.fieldOfView = topDown ? 40f : 50f;
            cam.nearClipPlane = 0.1f;
            cam.farClipPlane = 300f;
            camGo.AddComponent<AudioListener>();
            camGo.AddComponent<CinemachineBrain>();
            var camData = cam.GetUniversalAdditionalCameraData();
            camData.renderPostProcessing = true;
            camData.antialiasing = AntialiasingMode.SubpixelMorphologicalAntiAliasing;
            var vcamGo = new GameObject("PlayerCamera");
            var vcam = vcamGo.AddComponent<CinemachineCamera>();
            vcam.Follow = aim;
            vcam.Lens.FieldOfView = cam.fieldOfView;
            vcam.Lens.NearClipPlane = cam.nearClipPlane;
            vcam.Lens.FarClipPlane = cam.farClipPlane;
            TracerOrbit orbit = null;
            Vector3 camPos;
            var topPitch = 58f;
            if (topDown)
            {
                // a fixed pitch, no aim: the body sits low in the frame and the far end of the arena (the landmark)
                // stays in view ahead of it; the frame never swings as the body turns
                var follow = vcamGo.AddComponent<CinemachineFollow>();
                follow.FollowOffset = new Vector3(0f, 15f, -6.5f);
                follow.TrackerSettings.BindingMode = BindingMode.WorldSpace;
                follow.TrackerSettings.PositionDamping = new Vector3(0.6f, 0.6f, 0.6f);
                camPos = aim.position + follow.FollowOffset;
                cam.fieldOfView = vcam.Lens.FieldOfView = 45f;
            }
            else
            {
                var orbital = vcamGo.AddComponent<CinemachineOrbitalFollow>();
                orbital.OrbitStyle = CinemachineOrbitalFollow.OrbitStyles.Sphere;
                orbital.Radius = Mathf.Max(4.5f, height * 3f);
                orbital.TrackerSettings.BindingMode = BindingMode.WorldSpace;
                orbital.TrackerSettings.PositionDamping = new Vector3(0.15f, 0.15f, 0.15f);
                var h = orbital.HorizontalAxis;
                h.Range = new Vector2(-180f, 180f);
                h.Wrap = true;
                h.Value = 0f;
                orbital.HorizontalAxis = h;
                var v = orbital.VerticalAxis;
                v.Range = new Vector2(-10f, 70f);
                v.Value = 16f;
                orbital.VerticalAxis = v;
                orbit = vcamGo.AddComponent<TracerOrbit>();
                Set(orbit, "input", input);
                camPos = aim.position + Quaternion.Euler(16f, 0f, 0f) * new Vector3(0f, 0f, -orbital.Radius);
                Set(motor, "viewTransform", camGo.transform);
            }
            if (topDown)
                camGo.transform.SetPositionAndRotation(camPos, Quaternion.Euler(topPitch, 0f, 0f));
            else
            {
                var composer = vcamGo.AddComponent<CinemachineRotationComposer>();
                composer.TargetOffset = new Vector3(0f, height * 0.25f, 0f);   // the body sits low in the frame
                composer.Damping = new Vector2(0.3f, 0.3f);
                // the saved scene's view (forge.py shot) is the camera's first pose
                var lookAt = aim.position + composer.TargetOffset;
                camGo.transform.SetPositionAndRotation(camPos, Quaternion.LookRotation(lookAt - camPos));
            }
            vcamGo.transform.SetPositionAndRotation(camGo.transform.position, camGo.transform.rotation);

            // light, sky, fog and post, from the style
            var sunGo = new GameObject("Sun");
            var sun = sunGo.AddComponent<Light>();
            sun.type = LightType.Directional;
            sun.color = Hex(plan.palette.sun);
            sun.intensity = plan.look.sunIntensity;
            sun.shadows = plan.look.hardShadows ? LightShadows.Hard : LightShadows.Soft;
            sunGo.transform.rotation = Quaternion.Euler(plan.look.sunPitch, plan.look.sunYaw, 0f);
            RenderSettings.sun = sun;
            // a fill under the camera, from over its right shoulder: the side of the hero the camera sees is lit
            // whichever way the sun falls (issue #17); no shadows, so it never doubles the sun's
            var fillGo = new GameObject("Fill");
            fillGo.transform.SetParent(camGo.transform, false);
            fillGo.transform.localRotation = Quaternion.Euler(25f, -20f, 0f);
            var fill = fillGo.AddComponent<Light>();
            fill.type = LightType.Directional;
            fill.color = Color.Lerp(Hex(plan.palette.sun), Color.white, 0.5f);
            fill.intensity = Mathf.Max(plan.look.sunIntensity * plan.look.fill, plan.look.fillMin);
            fill.shadows = LightShadows.None;
            checks["fill"] = fill.intensity.ToString("0.00");
            RenderSettings.ambientMode = AmbientMode.Trilight;
            RenderSettings.ambientSkyColor = Hex(plan.palette.sky) * 0.9f;
            RenderSettings.ambientEquatorColor = Hex(plan.palette.horizon) * 0.7f;
            RenderSettings.ambientGroundColor = Hex(plan.palette.ground) * 0.45f;
            var skyMat = string.IsNullOrEmpty(plan.sky) ? null : Need<Material>(plan.sky, "sky", failed);
            if (skyMat == null) skyMat = ProceduralSky(plan.palette);
            RenderSettings.skybox = skyMat;
            checks["sky"] = AssetDatabase.GetAssetPath(skyMat);
            RenderSettings.fog = plan.look.fog;
            RenderSettings.fogMode = FogMode.ExponentialSquared;
            RenderSettings.fogDensity = plan.look.fogDensity;
            RenderSettings.fogColor = Hex(plan.palette.horizon);
            if (!plan.look.fog && checks.TryGetValue("backdrops", out var drops) && (int)drops > 0)
            {
                // a style without fog still gets air between the arena and its backdrop: linear fog that starts past
                // the walls, so the arena stays clear and the silhouettes blend toward the horizon colour
                RenderSettings.fog = true;
                RenderSettings.fogMode = FogMode.Linear;
                RenderSettings.fogStartDistance = half + 10f;
                RenderSettings.fogEndDistance = half + 110f;
                checks["fog"] = "linear past the walls (the backdrop)";
            }
            checks["shadows"] = Shadows(plan.look, topDown);
            // the art style's render pack owns tonemapping, bloom and the grade (the pipeline's default profile, set by
            // RenderPackSetup.Apply): a global Volume here would override it, so with a pack there is none
            if (File.Exists("Docs/RenderPack.json")) checks["post"] = "the render pack's (no scene Volume)";
            else
            {
                var volume = new GameObject("Post").AddComponent<Volume>();
                volume.isGlobal = true;
                volume.sharedProfile = PostProfile(plan.look);
                checks["post"] = "Tracer_Post";
            }

            // sound
            var cues = new List<TracerAudio.Cue>();
            foreach (var c in plan.sfx)
            {
                var clips = c.clips.Select(p => ClipAt(p, c.spatial, failed)).Where(x => x != null).ToArray();
                cues.Add(new TracerAudio.Cue { name = c.cue, clips = clips, volume = Mathf.Clamp01(c.volume), spatial = c.spatial });
            }
            foreach (var need in new[] { "footstep", "swing", "hit", "break", "win", "lose" })
                if (!cues.Any(c => c.name == need && c.clips.Length > 0)) failed.Add($"no sound for the cue {need}");
            Set(sound, "cues", cues.ToArray());
            checks["sound_cues"] = string.Join(",", cues.Where(c => c.clips.Length > 0).Select(c => $"{c.name}x{c.clips.Length}"));

            // UI in the style's font
            var font = FontAsset(plan.font, failed);
            checks["font"] = font != null ? AssetDatabase.GetAssetPath(font) : "none";
            var hud = BuildUi(plan, font);

            // the loop
            var game = new GameObject("Game").AddComponent<TracerGame>();
            Set(game, "gameTitle", plan.title);
            if (!string.IsNullOrEmpty(plan.controls)) Set(game, "controls", plan.controls);
            else if (topDown) Set(game, "controls", "WASD move   click or J attack\nENTER to start");
            Set(game, "timeLimit", plan.timeLimit);
            Set(game, "player", motor);
            Set(game, "hud", hud);
            Set(game, "sound", sound);
            Set(game, "orbit", orbit);
            Set(game, "autopilot", autopilot);

            Directory.CreateDirectory(Path.GetDirectoryName(plan.scene));
            if (!EditorSceneManager.SaveScene(scene, plan.scene))
                failed.Add($"could not save {plan.scene}");
            var list = EditorBuildSettings.scenes.Where(s => s.path != plan.scene).ToList();
            list.Insert(0, new EditorBuildSettingsScene(plan.scene, true));
            EditorBuildSettings.scenes = list.ToArray();
            AssetDatabase.SaveAssets();

            checks["scene"] = plan.scene;
            checks["view"] = plan.view;
            if (failed.Count > 0) checks["failed"] = failed.ToArray();
            ForgeLog.Row("tracer.scene", plan.scene, checks, status: failed.Count == 0 ? "ok" : "failed");
            if (failed.Count > 0) EditorApplication.Exit(1);
        }

        // --- the set: pieces beside the play path, ground dressing, a backdrop ring -----------------------------------

        static void PlaceSet(Plan plan, Transform level, System.Random rng, float half, Vector3 start, List<Vector3> spots,
                             Vector3 landmarkPos, float landmarkRadius, Dictionary<string, object> checks, List<string> failed)
        {
            float Rand(float lo, float hi) => lo + (float)rng.NextDouble() * (hi - lo);
            checks["set"] = string.IsNullOrEmpty(plan.set) ? "none" : plan.set;
            // the play path: the autopilot's route, nearest target first from the start
            var path = new List<Vector3> { start };
            var left = new List<Vector3>(spots);
            while (left.Count > 0)
            {
                var at = path[path.Count - 1];
                var next = left.OrderBy(p => (p - at).sqrMagnitude).First();
                path.Add(new Vector3(next.x, 0f, next.z));
                left.Remove(next);
            }
            float ToPath(Vector3 p)
            {
                var best = float.MaxValue;
                for (var i = 0; i + 1 < path.Count; i++)
                {
                    var a = path[i];
                    var ab = path[i + 1] - a;
                    var t = Mathf.Clamp01(Vector3.Dot(p - a, ab) / Mathf.Max(ab.sqrMagnitude, 1e-4f));
                    best = Mathf.Min(best, (a + ab * t - p).magnitude);
                }
                return path.Count > 1 ? best : (p - start).magnitude;
            }
            var used = new List<(Vector3 pos, float radius)>();
            foreach (var t in spots) used.Add((t, 1.2f));
            used.Add((start, 2.5f));
            used.Add((landmarkPos, landmarkRadius + 0.8f));
            foreach (Transform t in level)
                if (t.name == "Decor") used.Add((t.position, 0.8f));

            // set pieces: beside the path (their edge 1.6 to 4 m from it), facing it, more in a bigger arena
            var pieces = plan.setPieces.Select(p => Need<GameObject>(p, "set piece", failed)).Where(p => p != null).ToArray();
            var placed = 0;
            var want = Mathf.Clamp(Mathf.RoundToInt(plan.arena * plan.arena / 110f), 3, 8);
            for (var tries = 0; pieces.Length > 0 && placed < want && tries < 600; tries++)
            {
                var prefab = pieces[placed % pieces.Length];
                var size = Size(prefab);
                var r = Mathf.Max(size.x, size.z) / 2f;
                var seg = rng.Next(Mathf.Max(1, path.Count - 1));
                var a = path[seg];
                var b = path.Count > 1 ? path[seg + 1] : start + Vector3.forward * 6f;
                var along = a + (b - a) * Rand(0.2f, 0.8f);
                var side = Vector3.Cross(Vector3.up, (b - a).normalized) * (rng.NextDouble() < 0.5 ? -1f : 1f);
                var pos = along + side * (r + Rand(1.6f, 4f));
                if (Mathf.Abs(pos.x) > half - r - 0.8f || Mathf.Abs(pos.z) > half - r - 0.8f) continue;
                if (ToPath(pos) < r + 1.5f) continue;
                if (used.Any(u => (u.pos - pos).magnitude < u.radius + r + 0.6f)) continue;
                var face = along - pos;
                Place(prefab, level, pos, Mathf.Atan2(face.x, face.z) * Mathf.Rad2Deg + Rand(-15f, 15f), $"SetPiece{placed + 1}");
                used.Add((pos, r));
                placed++;
            }
            checks["set_pieces"] = placed;
            if (pieces.Length > 0 && placed == 0) failed.Add("no set piece found room beside the path");

            // ground dressing: flat patches of a second surface, in the arena and past the walls
            var patches = plan.patches.Select(p => Need<GameObject>(p, "patch", failed)).Where(p => p != null).ToArray();
            var laid = 0;
            // top-down has no backdrop ring: the dressing reaches further past the walls instead (the camera sees ground)
            var reach = plan.view == "top-down" ? 14f : 6f;
            var wantPatches = Mathf.RoundToInt((plan.arena + 2f * reach) * (plan.arena + 2f * reach) / 46f);
            // patches never overlap (two at one height fight for the same depth: DecalCheck's z-fight scan): each keeps a
            // circle round its corners clear of the others, so all lie flat at one height, 5 mm over the ground
            var laidAt = new List<(Vector3 pos, float radius)>();
            for (var tries = 0; patches.Length > 0 && laid < wantPatches && tries < 1600; tries++)
            {
                var pos = new Vector3(Rand(-half - reach, half + reach), 0.005f, Rand(-half - reach, half + reach));
                var prefab = patches[rng.Next(patches.Length)];
                var sx = Rand(0.8f, 1.3f);
                var sz = Rand(0.8f, 1.3f);
                var foot = Size(prefab);
                var radius = 0.5f * Mathf.Sqrt(foot.x * sx * foot.x * sx + foot.z * sz * foot.z * sz) + 0.05f;
                if (laidAt.Any(u => (u.pos - pos).magnitude < u.radius + radius)) continue;
                var inside = Mathf.Abs(pos.x) < half && Mathf.Abs(pos.z) < half;
                if (inside && (spots.Any(t => (t - pos).magnitude < 1.8f) || (pos - landmarkPos).magnitude < landmarkRadius + 1f)) continue;
                if (Mathf.Abs(Mathf.Abs(pos.x) - half) < 1.4f || Mathf.Abs(Mathf.Abs(pos.z) - half) < 1.4f) continue;   // not under a wall
                var go = Place(prefab, level, pos, rng.Next(4) * 90f + Rand(-8f, 8f), $"Patch{laid + 1}");
                go.transform.localScale = new Vector3(sx, 1f, sz);
                laidAt.Add((pos, radius));
                laid++;
            }
            checks["patches"] = laid;

            // the backdrop: silhouettes in two rings outside the walls (a near one and a far, larger one, their gaps
            // apart), facing in, casting no shadow, each a little taller or lower; none in top-down (the camera looks
            // at the ground: the dressing covers past the walls instead)
            var drops = plan.backdrops.Select(p => Need<GameObject>(p, "backdrop", failed)).Where(p => p != null).ToArray();
            var ring = 0;
            if (drops.Length > 0 && plan.view != "top-down")
            {
                var width = Mathf.Max(2f, Size(drops[0]).x);
                foreach (var (gap, scale, turn) in new[] { (22f, 2.0f, 0f), (40f, 3.0f, 0.5f) })
                {
                    var radius = half + gap;
                    var count = Mathf.CeilToInt(2f * Mathf.PI * radius / (width * scale * 0.85f));
                    for (var i = 0; i < count; i++)
                    {
                        var ang = (i + turn + Rand(-0.2f, 0.2f)) / count * Mathf.PI * 2f;
                        var r = radius + Rand(0f, 6f);
                        var pos = new Vector3(Mathf.Sin(ang) * r, 0f, Mathf.Cos(ang) * r);
                        var go = Place(drops[rng.Next(drops.Length)], level, pos, Mathf.Atan2(-pos.x, -pos.z) * Mathf.Rad2Deg + Rand(-12f, 12f), $"Backdrop{ring + 1}");
                        var k = scale * Rand(0.85f, 1.15f);
                        go.transform.localScale = new Vector3(k * (rng.NextDouble() < 0.5 ? -1f : 1f), k * Rand(0.7f, 1.3f), k);
                        foreach (var rend in go.GetComponentsInChildren<Renderer>()) rend.shadowCastingMode = ShadowCastingMode.Off;
                        ring++;
                    }
                }
            }
            checks["backdrops"] = ring;
        }

        // --- the UI ---------------------------------------------------------------------------------------------------

        static TracerHud BuildUi(Plan plan, TMP_FontAsset font)
        {
            var canvasGo = new GameObject("UI");
            var canvas = canvasGo.AddComponent<Canvas>();
            canvas.renderMode = RenderMode.ScreenSpaceOverlay;
            var scaler = canvasGo.AddComponent<CanvasScaler>();
            scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
            scaler.referenceResolution = new Vector2(1920f, 1080f);
            scaler.screenMatchMode = CanvasScaler.ScreenMatchMode.Expand;
            var frame = Box("Frame", canvasGo.transform, Vector2.zero, Vector2.one, Vector2.zero, Vector2.zero);
            frame.gameObject.AddComponent<AspectFrame>();

            var light = Hex(plan.palette.light);
            var dark = Hex(plan.palette.dark);
            var accent = Hex(plan.palette.accent);
            var panel = dark;
            panel.a = 0.82f;

            var title = Box("TitleCard", frame, new Vector2(0.5f, 0.5f), new Vector2(0.5f, 0.5f), new Vector2(0f, 160f), new Vector2(1240f, 480f));
            Panel(title, panel);
            var titleText = Label("Title", title, font, plan.title.ToUpperInvariant(), 120f, light, new Vector2(0f, 70f), new Vector2(1160f, 200f));
            var prompt = Label("Prompt", title, font, "", 34f, light, new Vector2(0f, -120f), new Vector2(1160f, 160f));

            var hud = Box("Hud", frame, Vector2.zero, Vector2.one, Vector2.zero, Vector2.zero);
            var left = Box("Targets", hud, new Vector2(0f, 1f), new Vector2(0f, 1f), new Vector2(190f, -80f), new Vector2(300f, 110f));
            Panel(left, panel);
            var targets = Label("Count", left, font, "0 / 0", 64f, light, Vector2.zero, new Vector2(280f, 100f));
            var right = Box("Timer", hud, new Vector2(1f, 1f), new Vector2(1f, 1f), new Vector2(-190f, -80f), new Vector2(300f, 110f));
            Panel(right, panel);
            var timer = Label("Time", right, font, "0:00", 64f, light, Vector2.zero, new Vector2(280f, 100f));

            var result = Box("ResultCard", frame, new Vector2(0.5f, 0.5f), new Vector2(0.5f, 0.5f), new Vector2(0f, 220f), new Vector2(1000f, 380f));   // above the body
            Panel(result, panel);
            var resultText = Label("Result", result, font, "", 140f, accent, new Vector2(0f, 50f), new Vector2(960f, 200f));
            var resultPrompt = Label("Prompt", result, font, "", 34f, light, new Vector2(0f, -110f), new Vector2(960f, 80f));

            title.gameObject.SetActive(true);
            hud.gameObject.SetActive(false);
            result.gameObject.SetActive(false);
            var pause = Box("PauseCard", frame, new Vector2(0.5f, 0.5f), new Vector2(0.5f, 0.5f), new Vector2(0f, 160f), new Vector2(900f, 320f));
            Panel(pause, panel);
            Label("Paused", pause, font, "PAUSED", 110f, light, new Vector2(0f, 40f), new Vector2(860f, 160f));
            Label("Prompt", pause, font, "ESC resume     Q quit", 34f, light, new Vector2(0f, -100f), new Vector2(860f, 80f));
            pause.gameObject.SetActive(false);
            var h = canvasGo.AddComponent<TracerHud>();
            Set(h, "pauseCard", pause.gameObject);
            Set(h, "titleCard", title.gameObject);
            Set(h, "hud", hud.gameObject);
            Set(h, "resultCard", result.gameObject);
            Set(h, "title", titleText);
            Set(h, "prompt", prompt);
            Set(h, "targets", targets);
            Set(h, "timer", timer);
            Set(h, "result", resultText);
            Set(h, "resultPrompt", resultPrompt);
            return h;
        }

        static RectTransform Box(string name, Transform parent, Vector2 anchorMin, Vector2 anchorMax, Vector2 pos, Vector2 size)
        {
            var go = new GameObject(name, typeof(RectTransform));
            var rt = (RectTransform)go.transform;
            rt.SetParent(parent, false);
            rt.anchorMin = anchorMin;
            rt.anchorMax = anchorMax;
            rt.anchoredPosition = pos;
            rt.sizeDelta = size;
            return rt;
        }

        static void Panel(RectTransform rt, Color colour)
        {
            var img = rt.gameObject.AddComponent<Image>();
            img.sprite = AssetDatabase.GetBuiltinExtraResource<Sprite>("UI/Skin/UISprite.psd");
            img.type = Image.Type.Sliced;
            img.pixelsPerUnitMultiplier = 0.25f;   // rounder corners
            img.color = colour;
            img.raycastTarget = false;
        }

        static TMP_Text Label(string name, RectTransform parent, TMP_FontAsset font, string text, float size, Color colour, Vector2 pos, Vector2 box)
        {
            var rt = Box(name, parent, new Vector2(0.5f, 0.5f), new Vector2(0.5f, 0.5f), pos, box);
            var t = rt.gameObject.AddComponent<TextMeshProUGUI>();
            if (font != null) t.font = font;
            t.text = text;
            t.fontSize = size;
            t.color = colour;
            t.alignment = TextAlignmentOptions.Center;
            t.textWrappingMode = TextWrappingModes.Normal;
            t.raycastTarget = false;
            return t;
        }

        /// <summary>A static TextMeshPro font asset (printable ASCII) made from the style's font file, or null (a
        /// failed check: the default font is never the game's).</summary>
        static TMP_FontAsset FontAsset(string fontPath, List<string> failed)
        {
            if (string.IsNullOrEmpty(fontPath))
            {
                failed.Add("no font: the style's display font (a .ttf or .otf with its licence) is missing; pass --font to the tracer");
                return null;
            }
            var source = AssetDatabase.LoadAssetAtPath<Font>(fontPath);
            if (source == null)
            {
                failed.Add($"{fontPath} is not a font Unity can read");
                return null;
            }
            var path = $"{Generated}/{Path.GetFileNameWithoutExtension(fontPath)} SDF.asset";
            AssetDatabase.DeleteAsset(path);
            var fa = TMP_FontAsset.CreateFontAsset(source, 72, 8, GlyphRenderMode.SDFAA, 1024, 1024, AtlasPopulationMode.Dynamic, true);
            if (fa == null)
            {
                failed.Add($"TextMeshPro could not make a font asset from {fontPath}");
                return null;
            }
            fa.name = Path.GetFileNameWithoutExtension(path);
            var ascii = new string(Enumerable.Range(32, 95).Select(i => (char)i).ToArray());
            fa.TryAddCharacters(ascii, out var missing);
            fa.atlasPopulationMode = AtlasPopulationMode.Static;   // a build never needs the source file
            AssetDatabase.CreateAsset(fa, path);
            foreach (var tex in fa.atlasTextures)
            {
                tex.name = fa.name + " Atlas";
                AssetDatabase.AddObjectToAsset(tex, fa);
            }
            fa.material.name = fa.name + " Material";
            AssetDatabase.AddObjectToAsset(fa.material, fa);
            EditorUtility.SetDirty(fa);
            AssetDatabase.SaveAssets();
            if (!string.IsNullOrEmpty(missing)) failed.Add($"{fontPath} lacks the characters {missing}");
            return AssetDatabase.LoadAssetAtPath<TMP_FontAsset>(path);
        }

        // --- look -----------------------------------------------------------------------------------------------------

        static Material ProceduralSky(Palette p)
        {
            var path = $"{Generated}/Tracer_Sky.mat";
            AssetDatabase.DeleteAsset(path);
            var m = new Material(Shader.Find("Skybox/Procedural"));
            m.SetColor("_SkyTint", Hex(p.sky));
            m.SetColor("_GroundColor", Hex(p.ground));
            m.SetFloat("_AtmosphereThickness", 0.8f);
            m.SetFloat("_Exposure", 1.2f);
            m.SetFloat("_SunSize", 0.03f);
            AssetDatabase.CreateAsset(m, path);
            return m;
        }

        /// <summary>The project's URP asset: a sharper main-light shadow over the distance the camera sees, soft or hard
        /// as the guide says. (A project-wide setting: the shippable game tunes it per quality level.)</summary>
        static string Shadows(Look look, bool topDown)
        {
            var asset = GraphicsSettings.defaultRenderPipeline as UniversalRenderPipelineAsset;
            if (asset == null) return "no URP asset";
            var so = new SerializedObject(asset);
            void Int(string name, int v) { var p = so.FindProperty(name); if (p != null) p.intValue = v; }
            void Float(string name, float v) { var p = so.FindProperty(name); if (p != null) p.floatValue = v; }
            void Bool(string name, bool v) { var p = so.FindProperty(name); if (p != null) p.boolValue = v; }
            Int("m_MainLightShadowmapResolution", 4096);
            Float("m_ShadowDistance", topDown ? 35f : 60f);
            Int("m_ShadowCascadeCount", topDown ? 1 : 2);
            Bool("m_SoftShadowsSupported", !look.hardShadows);
            so.ApplyModifiedPropertiesWithoutUndo();
            EditorUtility.SetDirty(asset);
            return $"4096 px, {(topDown ? 35 : 60)} m, {(look.hardShadows ? "hard" : "soft")}";
        }

        static VolumeProfile PostProfile(Look look)
        {
            var path = $"{Generated}/Tracer_Post.asset";
            AssetDatabase.DeleteAsset(path);
            var profile = ScriptableObject.CreateInstance<VolumeProfile>();
            AssetDatabase.CreateAsset(profile, path);
            var tone = profile.Add<Tonemapping>(true);
            tone.mode.Override(look.tonemapping == "ACES" ? TonemappingMode.ACES
                : look.tonemapping == "None" ? TonemappingMode.None : TonemappingMode.Neutral);
            AssetDatabase.AddObjectToAsset(tone, profile);
            if (look.bloom)
            {
                var bloom = profile.Add<Bloom>(true);
                bloom.intensity.Override(0.6f);
                bloom.threshold.Override(1.1f);
                AssetDatabase.AddObjectToAsset(bloom, profile);
            }
            if (Mathf.Abs(look.saturation) > 0.5f || Mathf.Abs(look.contrast) > 0.5f)
            {
                var grade = profile.Add<ColorAdjustments>(true);
                grade.saturation.Override(look.saturation);
                grade.contrast.Override(look.contrast);
                AssetDatabase.AddObjectToAsset(grade, profile);
            }
            if (look.vignette)
            {
                var v = profile.Add<Vignette>(true);
                v.intensity.Override(0.22f);
                v.smoothness.Override(0.4f);
                AssetDatabase.AddObjectToAsset(v, profile);
            }
            if (look.grain)
            {
                var g = profile.Add<FilmGrain>(true);
                g.intensity.Override(0.25f);
                AssetDatabase.AddObjectToAsset(g, profile);
            }
            EditorUtility.SetDirty(profile);
            AssetDatabase.SaveAssets();
            return profile;
        }

        // --- helpers --------------------------------------------------------------------------------------------------

        static AudioClip ClipAt(string path, bool spatial, List<string> failed)
        {
            var importer = AssetImporter.GetAtPath(path) as AudioImporter;
            if (importer == null)
            {
                failed.Add($"no audio clip at {path}");
                return null;
            }
            // forge-sound, "Into the engine": short clips decompressed on load and preloaded; world sounds mono
            var settings = importer.defaultSampleSettings;
            settings.loadType = AudioClipLoadType.DecompressOnLoad;
            settings.preloadAudioData = true;
            importer.defaultSampleSettings = settings;
            importer.forceToMono = spatial;
            importer.SaveAndReimport();
            return AssetDatabase.LoadAssetAtPath<AudioClip>(path);
        }

        static T Need<T>(string path, string what, List<string> failed) where T : Object
        {
            if (string.IsNullOrEmpty(path))
            {
                failed.Add($"no {what} in {PlanPath}");
                return null;
            }
            var asset = AssetDatabase.LoadAssetAtPath<T>(path);
            if (asset == null) failed.Add($"{what}: nothing at {path}");
            return asset;
        }

        static GameObject Place(GameObject prefab, Transform parent, Vector3 pos, float yaw, string name)
        {
            var go = (GameObject)PrefabUtility.InstantiatePrefab(prefab, parent);
            go.transform.SetPositionAndRotation(pos, Quaternion.Euler(0f, yaw, 0f));
            go.name = name;
            return go;
        }

        /// <summary>A prefab's size from its renderers (LOD0 and all), in metres.</summary>
        static Vector3 Size(GameObject prefab)
        {
            var go = (GameObject)PrefabUtility.InstantiatePrefab(prefab);
            var size = BoundsOf(go).size;
            Object.DestroyImmediate(go);
            return size;
        }

        static Bounds BoundsOf(GameObject go)
        {
            var rs = go.GetComponentsInChildren<Renderer>();
            if (rs.Length == 0) return new Bounds(go.transform.position, Vector3.zero);
            var b = rs[0].bounds;
            foreach (var r in rs) b.Encapsulate(r.bounds);
            return b;
        }

        static Color Hex(string hex) => ColorUtility.TryParseHtmlString(hex, out var c) ? c : Color.magenta;

        /// <summary>A serialized field by name (private fields too), read back so a lost reference fails loudly.</summary>
        static void Set(Object target, string field, object value)
        {
            var so = new SerializedObject(target);
            var p = so.FindProperty(field) ?? throw new Exception($"{target.GetType().Name} has no field {field}");
            switch (value)
            {
                case null: p.objectReferenceValue = null; break;
                case int i when p.propertyType == SerializedPropertyType.Enum: p.enumValueIndex = i; break;
                case int i: p.intValue = i; break;
                case float f: p.floatValue = f; break;
                case string s: p.stringValue = s; break;
                case bool b: p.boolValue = b; break;
                case Color c: p.colorValue = c; break;
                case Object o: p.objectReferenceValue = o; break;
                case TracerAudio.Cue[] cues:
                    p.arraySize = cues.Length;
                    for (var k = 0; k < cues.Length; k++)
                    {
                        var e = p.GetArrayElementAtIndex(k);
                        e.FindPropertyRelative("name").stringValue = cues[k].name;
                        e.FindPropertyRelative("volume").floatValue = cues[k].volume;
                        e.FindPropertyRelative("spatial").boolValue = cues[k].spatial;
                        e.FindPropertyRelative("pitch").vector2Value = new Vector2(0.94f, 1.06f);
                        var clips = e.FindPropertyRelative("clips");
                        clips.arraySize = cues[k].clips.Length;
                        for (var j = 0; j < cues[k].clips.Length; j++) clips.GetArrayElementAtIndex(j).objectReferenceValue = cues[k].clips[j];
                    }
                    break;
                default: throw new Exception($"Set: {value.GetType().Name} not handled");
            }
            so.ApplyModifiedPropertiesWithoutUndo();
            if (value is Object want && p.objectReferenceValue != want)
                throw new Exception($"{target.GetType().Name}.{field} did not keep its reference");
        }
    }
}
