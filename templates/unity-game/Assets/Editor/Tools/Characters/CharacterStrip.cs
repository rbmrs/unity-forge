// Renders a character's states to images, so an agent (or a person) can see that it is animated and not in its rest
// pose. One column per state, three rows = three moments of that state; past ten columns the states are split evenly
// over bands, one below the other. One picture per group:
//   Logs/characters/<Name>_strip.png          the base layer: each forward speed, crouch, turns, jump, one-shots,
//                                             holds, deaths
//   Logs/characters/<Name>_strip_move.png     the 2D tree: each direction at its measured velocity (with strafes)
//   Logs/characters/<Name>_strip_<layer>.png  each action of a layer, played while the body walks forward (the legs
//                                             must keep walking); a combo's later hits are reached through its window
// The states are reached the way a game reaches them: the prefab's Animator is stepped with Animator.Update while the
// parameters of the contract are set (Speed and MoveX, MoveZ at each child's place, Jump, Grounded, Crouch, each
// trigger, Dead). A column whose state was not reached, or whose picture is the picture of the rest pose, fails the
// "strip" check.
// In edit mode a camera render does not skin a mesh again after its bones moved: each frame is baked with
// SkinnedMeshRenderer.BakeMesh and drawn as a plain mesh. (Moved bones alone prove nothing: the first version of this
// tool passed its bone check while every tile showed the T-pose.)
// Needs graphics: python3 Scripts/forge.py step --method ...Characters.CharacterPipeline.Run --render
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace __PROJECT__.EditorTools.Characters
{
    public static class CharacterStrip
    {
        const int Tile = 256;
        const int Rows = 3;
        const int MaxPerBand = 10;   // columns side by side; more states continue in bands below
        const float Step = 1f / 120f;

        sealed class Pose
        {
            public string label, state;
            public int layer;
            public Action<Animator> begin;
            public float[] at;        // loop: seconds after settling; one-shot: share of the clip, 0..1
            public bool loop;
            public float length;
        }

        public static void Render(CharacterSpec spec, CharacterReport report)
        {
            // a new scene first, then load what goes in it: opening a scene unloads assets loaded before it
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(spec.PrefabPath);
            if (prefab == null) throw new Exception($"no prefab at {spec.PrefabPath}");
            var go = (GameObject)PrefabUtility.InstantiatePrefab(prefab);
            PrefabUtility.UnpackPrefabInstance(go, PrefabUnpackMode.Completely, InteractionMode.AutomatedAction);   // the gear moves props
            go.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);   // the prefab keeps its own scale
            var animator = go.GetComponent<Animator>();
            animator.cullingMode = AnimatorCullingMode.AlwaysAnimate;
            animator.applyRootMotion = false;
            var bones = go.GetComponentsInChildren<Transform>().Where(t => t != go.transform).ToArray();
            var rest = bones.Select(b => b.localRotation).ToArray();
            // each skinned mesh is drawn through a baked copy under its own transform
            var skins = go.GetComponentsInChildren<SkinnedMeshRenderer>();
            var baked = new Mesh[skins.Length];
            for (var i = 0; i < skins.Length; i++)
            {
                var copy = new GameObject(skins[i].name + " (baked)");
                copy.transform.SetParent(skins[i].transform, false);
                baked[i] = new Mesh();
                copy.AddComponent<MeshFilter>().sharedMesh = baked[i];
                copy.AddComponent<MeshRenderer>().sharedMaterials = skins[i].sharedMaterials;
                skins[i].forceRenderingOff = true;
            }
            var gear = go.GetComponentInChildren<__PROJECT__.Characters.CharacterGear>();
            void Bake()
            {
                if (gear != null) gear.Sync(1f / 30f);   // LateUpdate does not run here: holster or hand, and the grip, before each picture
                for (var i = 0; i < skins.Length; i++)
                {
                    skins[i].BakeMesh(baked[i], true);
                    baked[i].RecalculateBounds();
                }
            }
            // the frame: one and a half times the character's largest side, so a long creature and a fallen body fit
            Bake();
            var box = new Bounds(Vector3.up * report.height * report.prefabScale * 0.5f, Vector3.zero);
            foreach (var r in go.GetComponentsInChildren<MeshRenderer>()) box.Encapsulate(r.bounds);
            var h = Mathf.Max(0.05f, box.size.y);
            var side = Mathf.Max(h, box.size.x, box.size.z);

            RenderSettings.ambientMode = UnityEngine.Rendering.AmbientMode.Flat;
            RenderSettings.ambientLight = new Color(0.5f, 0.5f, 0.54f);
            var light = new GameObject("Key").AddComponent<Light>();
            light.type = LightType.Directional;
            light.intensity = 1.3f;
            light.shadows = LightShadows.Soft;
            light.transform.rotation = Quaternion.Euler(42f, 205f, 0f);
            var ground = GameObject.CreatePrimitive(PrimitiveType.Plane);
            UnityEngine.Object.DestroyImmediate(ground.GetComponent<Collider>());
            ground.transform.localScale = Vector3.one * side * 2f;
            var groundShader = Shader.Find("Universal Render Pipeline/Lit") ?? Shader.Find("Standard");
            var groundMat = new Material(groundShader) { color = new Color(0.46f, 0.47f, 0.5f) };
            ground.GetComponent<Renderer>().sharedMaterial = groundMat;
            var cam = new GameObject("StripCamera").AddComponent<Camera>();
            cam.clearFlags = CameraClearFlags.SolidColor;
            cam.backgroundColor = new Color(0.27f, 0.29f, 0.33f);
            cam.fieldOfView = 26f;
            cam.nearClipPlane = side * 0.05f;
            cam.farClipPlane = side * 40f;
            var target = new Vector3(0f, h * 0.48f, 0f);
            var distance = side * 1.5f * 0.5f / Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad);
            cam.transform.position = target + Quaternion.Euler(0f, 38f, 0f) * Vector3.forward * distance + Vector3.up * side * 0.18f;   // in front (+Z), a little to the side
            cam.transform.LookAt(target);

            var groups = Plan(spec, report, animator);
            var rt = new RenderTexture(Tile, Tile, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB) { antiAliasing = 4 };
            var tile = new Texture2D(Tile, Tile, TextureFormat.RGB24, false);
            var active = RenderTexture.active;
            try
            {
                cam.targetTexture = rt;
                cam.Render();   // the first render after a scene opens in batchmode can come out wrong: one to warm up
                var restPicture = Shoot(cam, rt, tile);   // the model as its file poses it: what a broken Animator would show
                foreach (var group in groups.Where(g => g.Value.Count > 0))
                {
                    var poses = group.Value;
                    var bands = Mathf.Max(1, (poses.Count + MaxPerBand - 1) / MaxPerBand);
                    var perBand = Mathf.Max(1, (poses.Count + bands - 1) / bands);
                    var width = perBand * Tile;
                    var height = bands * Rows * Tile;
                    var pixels = new Color32[width * height];
                    var backdrop = (Color32)cam.backgroundColor;
                    for (var i = 0; i < pixels.Length; i++) pixels[i] = backdrop;
                    for (var col = 0; col < poses.Count; col++)
                    {
                        var pose = poses[col];
                        animator.Rebind();
                        animator.Update(0f);
                        pose.begin(animator);
                        var row = new PoseReport { label = pose.label, state = pose.state, reached = Goto(animator, pose.state, pose.layer) };
                        var angles = new List<float[]>();
                        row.picture = 1f;
                        if (pose.loop) Advance(animator, 0.4f);
                        for (var r = 0; r < Rows; r++)
                        {
                            if (pose.loop) Advance(animator, r == 0 ? 0f : pose.length / Rows);
                            else AdvanceTo(animator, pose.state, pose.at[r], pose.layer);
                            row.reached &= animator.GetCurrentAnimatorStateInfo(pose.layer).IsName(pose.state);
                            angles.Add(bones.Select((b, i) => Quaternion.Angle(rest[i], b.localRotation)).ToArray());
                            Bake();
                            var px = Shoot(cam, rt, tile);
                            row.picture = Mathf.Min(row.picture, Difference(px, restPicture));
                            var y0 = height - ((col / perBand) * Rows + r + 1) * Tile;   // pixel rows count from the bottom
                            for (var y = 0; y < Tile; y++) Array.Copy(px, y * Tile, pixels, (y0 + y) * width + (col % perBand) * Tile, Tile);
                        }
                        row.fromRest = angles.Max(x => x.Average());
                        row.moves = bones.Length == 0 ? 0f : Enumerable.Range(0, bones.Length).Max(i => angles.Max(x => x[i]) - angles.Min(x => x[i]));
                        report.poses.Add(row);
                        var top = (col / perBand) * Rows * Tile;
                        Text(pixels, width, height, (col % perBand) * Tile + 6, top + 6, pose.label, new Color32(255, 255, 255, 255));
                        if (!row.reached) Text(pixels, width, height, (col % perBand) * Tile + 6, top + 20, "not reached", new Color32(255, 90, 80, 255));
                    }
                    var image = new Texture2D(width, height, TextureFormat.RGBA32, false);
                    image.SetPixels32(pixels);
                    image.Apply();
                    var dir = Path.Combine(ForgeLog.ProjectRoot, "Logs", "characters");
                    Directory.CreateDirectory(dir);
                    var file = $"{spec.name}_strip{group.Key}.png";
                    File.WriteAllBytes(Path.Combine(dir, file), image.EncodeToPNG());
                    UnityEngine.Object.DestroyImmediate(image);
                    report.strips.Add($"Logs/characters/{file}");
                }
                report.strip = report.strips.FirstOrDefault() ?? "";
                Turnaround(spec, report, animator, cam, target, distance, side, Bake);
            }
            finally
            {
                cam.targetTexture = null;
                RenderTexture.active = active;
                rt.Release();
                UnityEngine.Object.DestroyImmediate(rt);
                UnityEngine.Object.DestroyImmediate(tile);
                UnityEngine.Object.DestroyImmediate(groundMat);
                foreach (var m in baked) UnityEngine.Object.DestroyImmediate(m);
            }

            var unreached = report.poses.Where(p => !p.reached).Select(p => p.label).ToList();
            // at least 1 % of the picture must differ from the rest pose's picture in every frame shown
            var still = report.poses.Where(p => p.fromRest < 1f || p.picture < 0.01f).Select(p => p.label).ToList();
            report.Check("strip", unreached.Count == 0 && still.Count == 0 && report.poses.Count > 0,
                unreached.Count > 0 ? $"the Animator did not reach {string.Join(", ", unreached)}"
                : still.Count > 0 ? $"still in the rest pose: {string.Join(", ", still)}"
                : $"{report.poses.Count} columns reached their state and differ from the rest pose by {report.poses.Min(p => p.picture) * 100f:0.0} % of the picture or more");
        }

        /// <summary>Logs/characters/<Name>_turnaround.png: the idle pose from eight sides (front, then every 45 degrees
        /// to the right), larger tiles than the strip, to judge the outfit and what the hands hold.</summary>
        static void Turnaround(CharacterSpec spec, CharacterReport report, Animator animator, Camera cam, Vector3 target, float distance, float side, Action bake)
        {
            const int T = 384, Views = 8;
            animator.Rebind();
            animator.Update(0f);
            Advance(animator, 0.6f);
            bake();
            var rt = new RenderTexture(T, T * 2, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB) { antiAliasing = 4 };
            var tile = new Texture2D(T, T * 2, TextureFormat.RGB24, false);
            var was = (cam.transform.position, cam.transform.rotation, cam.fieldOfView);
            var pixels = new Color32[T * Views * T * 2];
            var active = RenderTexture.active;
            try
            {
                cam.targetTexture = rt;
                cam.fieldOfView = 24f;
                var d = distance * 0.9f;
                for (var v = 0; v < Views; v++)
                {
                    cam.transform.position = target + Quaternion.Euler(0f, v * 45f, 0f) * Vector3.forward * d + Vector3.up * side * 0.1f;
                    cam.transform.LookAt(target);
                    cam.Render();
                    RenderTexture.active = rt;
                    tile.ReadPixels(new Rect(0, 0, T, T * 2), 0, 0);
                    tile.Apply();
                    var px = tile.GetPixels32();
                    for (var y = 0; y < T * 2; y++) Array.Copy(px, y * T, pixels, y * T * Views + v * T, T);
                }
                var image = new Texture2D(T * Views, T * 2, TextureFormat.RGBA32, false);
                image.SetPixels32(pixels);
                image.Apply();
                var dir = Path.Combine(ForgeLog.ProjectRoot, "Logs", "characters");
                Directory.CreateDirectory(dir);
                File.WriteAllBytes(Path.Combine(dir, $"{spec.name}_turnaround.png"), image.EncodeToPNG());
                UnityEngine.Object.DestroyImmediate(image);
                report.strips.Add($"Logs/characters/{spec.name}_turnaround.png");
            }
            finally
            {
                cam.targetTexture = null;
                RenderTexture.active = active;
                cam.transform.SetPositionAndRotation(was.Item1, was.Item2);
                cam.fieldOfView = was.Item3;
                rt.Release();
                UnityEngine.Object.DestroyImmediate(rt);
                UnityEngine.Object.DestroyImmediate(tile);
            }
        }

        static Color32[] Shoot(Camera cam, RenderTexture rt, Texture2D tile)
        {
            cam.Render();
            RenderTexture.active = rt;
            tile.ReadPixels(new Rect(0, 0, Tile, Tile), 0, 0);
            tile.Apply();
            return tile.GetPixels32();
        }

        /// <summary>The share of pixels that clearly differ between two pictures, 0..1.</summary>
        static float Difference(Color32[] a, Color32[] b)
        {
            var n = 0;
            for (var i = 0; i < a.Length; i++)
                if (Mathf.Abs(a[i].r - b[i].r) + Mathf.Abs(a[i].g - b[i].g) + Mathf.Abs(a[i].b - b[i].b) > 40) n++;
            return (float)n / a.Length;
        }

        /// <summary>The columns of each picture, by its file suffix: the base layer, the 2D tree's directions, each layer.</summary>
        static List<KeyValuePair<string, List<Pose>>> Plan(CharacterSpec spec, CharacterReport report, Animator animator)
        {
            var has = new HashSet<string>(animator.parameters.Select(p => p.name));
            var twoD = has.Contains("MoveX");
            void Velocity(Animator a, Vector2 v)
            {
                a.SetFloat("Speed", v.magnitude);
                if (twoD) { a.SetFloat("MoveX", v.x); a.SetFloat("MoveZ", v.y); }
            }
            var walk = report.slots.FirstOrDefault(r => r.id == "walk" && r.speed > 0f);
            var walking = walk == null ? Vector2.zero : twoD ? walk.velocity : new Vector2(0f, walk.speed);
            var base_ = new List<Pose>();
            var move = new List<Pose>();
            var layers = spec.layers.Select(_ => new List<Pose>()).ToList();
            List<Pose> Layered(int animatorLayer)
            {
                for (var i = 0; i < spec.layers.Length; i++)
                    if (spec.layers[i].slots.Any(id => spec.LayerIndex(id) == animatorLayer)) return layers[i];
                return base_;
            }
            foreach (var row in report.slots.Where(s => (s.wire == "locomotion" || s.wire == "strafe") && s.speed >= 0f).OrderBy(s => s.speed))
            {
                var v = row.speed <= 0f ? Vector2.zero : twoD ? row.velocity : new Vector2(0f, row.speed);
                var pose = new Pose
                {
                    label = $"{row.id} {row.speed:0.00}", state = CharacterAnimatorBuilder.Locomotion, loop = true, length = row.length,
                    begin = a => Velocity(a, v),
                };
                (row.wire == "strafe" ? move : base_).Add(pose);
            }
            if (move.Count > 0)
            {
                // the forward clips again, so the directions read as one set
                move.InsertRange(0, base_.Where(p => !p.label.StartsWith("idle", StringComparison.Ordinal)).Select(p => new Pose
                {
                    label = p.label, state = p.state, loop = true, length = p.length, begin = p.begin,
                }).ToList());
                move.Sort((x, y) => string.CompareOrdinal(Gait(x.label), Gait(y.label)));
            }
            foreach (var row in report.slots.Where(s => s.wire == "crouch" && s.speed >= 0f).OrderBy(s => s.speed))
            {
                var speed = row.speed;
                base_.Add(new Pose
                {
                    label = $"{row.id} {speed:0.00}", state = CharacterAnimatorBuilder.Crouch, loop = true, length = row.length,
                    begin = a => { a.SetBool("Crouch", true); Velocity(a, new Vector2(0f, speed)); },
                });
            }
            var deathIndex = 0;
            var standingPoses = new List<KeyValuePair<int, Pose>>();   // after the walking ones, in the same picture
            foreach (var row in report.slots.Where(s => s.wire != "locomotion" && s.wire != "strafe" && s.wire != "crouch" && s.length > 0f))
            {
                var slot = spec.Slot(row.id);
                var pose = new Pose { label = row.id, state = row.state, layer = row.layer, length = row.length, loop = slot.loop, at = new[] { 0.2f, 0.45f, 0.7f } };
                var parameter = CharacterSpec.ParameterOf(slot);
                switch (slot.wire)
                {
                    case "jump_start":
                        pose.begin = a => a.SetTrigger("Jump");
                        pose.at = new[] { Mathf.Lerp(row.offset, 0.95f, 0.15f), Mathf.Lerp(row.offset, 0.95f, 0.5f), Mathf.Lerp(row.offset, 0.95f, 0.85f) };
                        break;
                    case "jump_air": pose.begin = a => a.SetBool("Grounded", false); break;
                    case "jump_land":
                        pose.begin = a =>
                        {
                            if (has.Contains("Land")) { a.SetTrigger("Land"); return; }
                            a.SetBool("Grounded", false);
                            Advance(a, 0.6f);   // in the air first, then the ground comes back
                            a.SetBool("Grounded", true);
                        };
                        pose.at = new[] { row.offset + 0.02f, Mathf.Lerp(row.offset, row.exit, 0.4f), Mathf.Lerp(row.offset, row.exit, 0.85f) };
                        break;
                    case "turn":
                        pose.begin = a => a.SetTrigger(parameter);
                        pose.at = new[] { 0.25f, 0.55f, 0.85f };
                        break;
                    case "trigger": pose.begin = a => a.SetTrigger(parameter); break;
                    case "hold": pose.begin = a => a.SetBool(parameter, true); break;
                    case "action":
                    {
                        // played while walking forward: the legs must keep walking under the action. A combo's later
                        // hits: the earlier ones first, each next one fired inside the window the measurement found
                        var chain = spec.slots.Where(x => x.wire == "action" && CharacterSpec.ParameterOf(x) == parameter && spec.LayerIndex(x.id) == row.layer).ToList();
                        var before = chain.TakeWhile(x => x != slot).Select(x => report.Slot(x.id)).ToList();
                        var layer = row.layer;
                        var still = layer + 1 < animator.layerCount && animator.GetLayerName(layer + 1) == animator.GetLayerName(layer) + Layer.StillSuffix ? layer + 1 : -1;
                        Action<Animator> start = a =>
                        {
                            Advance(a, 0.3f);
                            a.SetTrigger(parameter);
                            foreach (var prev in before)
                            {
                                Goto(a, prev.state, layer);
                                var open = prev.measuredEvents.FirstOrDefault(e => e.name == "ComboOpen");
                                AdvanceTo(a, prev.state, open != null ? open.time + 0.01f : 0.5f, layer);
                                a.SetTrigger(parameter);
                            }
                        };
                        pose.begin = a => { Velocity(a, walking); if (still > 0) a.SetLayerWeight(still, 0f); start(a); };
                        pose.label = $"{row.id} walking";
                        if (still > 0 && row.layer <= layers.Count * 2)
                        {
                            // standing: the synced full-body layer plays it, the legs step and the pelvis turns
                            var standing = new Pose { label = $"{row.id} standing", state = row.state, layer = row.layer, length = row.length, loop = false, at = pose.at };
                            standing.begin = a => { Velocity(a, Vector2.zero); a.SetLayerWeight(still, 1f); start(a); };
                            standingPoses.Add(new KeyValuePair<int, Pose>(row.layer, standing));
                        }
                        break;
                    }
                    case "death":
                    {
                        var index = deathIndex++;
                        pose.begin = a => { if (has.Contains("DeathIndex")) a.SetInteger("DeathIndex", index); a.SetBool(parameter, true); };
                        pose.at = new[] { 0.25f, 0.6f, 1f };
                        break;
                    }
                    default: continue;
                }
                if (row.layer > 0) Layered(row.layer).Add(pose);
                else base_.Add(pose);
            }
            foreach (var kv in standingPoses) Layered(kv.Key).Add(kv.Value);
            var groups = new List<KeyValuePair<string, List<Pose>>> { new KeyValuePair<string, List<Pose>>("", base_) };
            if (move.Count > 0) groups.Add(new KeyValuePair<string, List<Pose>>("_move", move));
            for (var i = 0; i < layers.Count; i++)
                groups.Add(new KeyValuePair<string, List<Pose>>("_" + spec.layers[i].name.ToLowerInvariant(), layers[i]));
            return groups;
        }

        /// <summary>"walk_left 0.98" -> "walk": the 2D picture keeps each gait's directions together.</summary>
        static string Gait(string label)
        {
            var name = label.Split(' ')[0];
            var cut = name.IndexOf('_');
            return (cut > 0 ? name.Substring(0, cut) : name) + (cut > 0 ? "1" : "0") + name;
        }

        static void Advance(Animator a, float seconds)
        {
            for (var t = 0f; t < seconds; t += Step) a.Update(Step);
        }

        /// <summary>Steps until the Animator's layer is in the state and no longer blending into it.</summary>
        static bool Goto(Animator a, string state, int layer = 0)
        {
            for (var t = 0f; t < 3f; t += Step)
            {
                a.Update(Step);
                if (a.GetCurrentAnimatorStateInfo(layer).IsName(state) && !a.IsInTransition(layer)) return true;
            }
            return a.GetCurrentAnimatorStateInfo(layer).IsName(state);
        }

        /// <summary>Steps a one-shot to a share of its clip, stopping if the state ends first.</summary>
        static void AdvanceTo(Animator a, string state, float normalized, int layer = 0)
        {
            for (var guard = 0; guard < 2400; guard++)
            {
                var info = a.GetCurrentAnimatorStateInfo(layer);
                if (!info.IsName(state) || info.normalizedTime >= normalized) return;
                a.Update(Step);
            }
        }

        // --- labels: a 3x5 pixel font, drawn at twice its size -----------------------------------------------------
        static readonly Dictionary<char, string> Font = new Dictionary<char, string>
        {
            ['a'] = "010101111101101", ['b'] = "110101110101110", ['c'] = "011100100100011", ['d'] = "110101101101110",
            ['e'] = "111100110100111", ['f'] = "111100110100100", ['g'] = "011100101101011", ['h'] = "101101111101101",
            ['i'] = "111010010010111", ['j'] = "001001001101010", ['k'] = "101101110101101", ['l'] = "100100100100111",
            ['m'] = "101111111101101", ['n'] = "110101101101101", ['o'] = "010101101101010", ['p'] = "110101110100100",
            ['q'] = "010101101110011", ['r'] = "110101110101101", ['s'] = "011100010001110", ['t'] = "111010010010010",
            ['u'] = "101101101101111", ['v'] = "101101101101010", ['w'] = "101101111111101", ['x'] = "101101010101101",
            ['y'] = "101101010010010", ['z'] = "111001010100111", ['0'] = "111101101101111", ['1'] = "010110010010111",
            ['2'] = "111001111100111", ['3'] = "111001111001111", ['4'] = "101101111001001", ['5'] = "111100111001111",
            ['6'] = "111100111101111", ['7'] = "111001001001001", ['8'] = "111101111101111", ['9'] = "111101111001111",
            ['.'] = "000000000000010", ['_'] = "000000000000111", ['-'] = "000000111000000", ['/'] = "001001010100100",
        };

        /// <summary>Text with its top left corner x, y pixels from the image's top left.</summary>
        static void Text(Color32[] pixels, int width, int height, int x, int y, string text, Color32 colour)
        {
            var shadow = new Color32(0, 0, 0, 255);
            foreach (var pass in new[] { 1, 0 })
            {
                var cx = x;
                foreach (var ch in text.ToLowerInvariant())
                {
                    if (Font.TryGetValue(ch, out var glyph))
                        for (var i = 0; i < 15; i++)
                        {
                            if (glyph[i] != '1') continue;
                            for (var dy = 0; dy < 2; dy++)
                                for (var dx = 0; dx < 2; dx++)
                                {
                                    var px = cx + (i % 3) * 2 + dx + pass;
                                    var py = height - 1 - (y + (i / 3) * 2 + dy + pass);
                                    if (px >= 0 && px < width && py >= 0 && py < height) pixels[py * width + px] = pass == 1 ? shadow : colour;
                                }
                        }
                    cx += 8;
                }
            }
        }
    }
}
