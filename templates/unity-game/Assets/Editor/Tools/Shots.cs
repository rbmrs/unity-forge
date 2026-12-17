// Renders scenes to PNG from their main camera, so the look can be checked without opening the editor:
//   python3 Scripts/forge.py shot [--scene Assets/Scenes/X.unity] [--width 1920] [--height 1080]
// which runs  Unity -batchmode -quit -executeMethod __PROJECT__.EditorTools.Shots.Capture (with graphics: no -nographics)
// Every enabled build scene, else every scene under Assets/Scenes, else -shotScene. Output: Logs/shots/<scene>.png.
// It shows the scene as saved (camera where the scene leaves it, before any script runs); for views during play, give
// the game a flag that saves frames with ScreenCapture.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace __PROJECT__.EditorTools
{
    public static class Shots
    {
        public static void Capture()
        {
            var args = Environment.GetCommandLineArgs();
            var width = int.TryParse(Arg(args, "-shotWidth"), out var w) ? w : 1920;
            var height = int.TryParse(Arg(args, "-shotHeight"), out var h) ? h : 1080;
            var only = Arg(args, "-shotScene");
            var scenes = only != null ? new[] { only }
                : EditorBuildSettings.scenes.Where(s => s.enabled).Select(s => s.path).ToArray();
            if (scenes.Length == 0)
                scenes = AssetDatabase.FindAssets("t:Scene", new[] { "Assets/Scenes" }).Select(AssetDatabase.GUIDToAssetPath).ToArray();
            if (scenes.Length == 0)
            {
                ForgeLog.Row("shot", "-", new Dictionary<string, object> { ["error"] = "no scene: pass --scene or add scenes to the build list" }, status: "failed");
                EditorApplication.Exit(1);
                return;
            }

            var outDir = Path.Combine(ForgeLog.ProjectRoot, "Logs", "shots");
            Directory.CreateDirectory(outDir);
            var failed = 0;
            foreach (var path in scenes)
            {
                try
                {
                    EditorSceneManager.OpenScene(path, OpenSceneMode.Single);
                    var cam = Camera.main ?? UnityEngine.Object.FindObjectsByType<Camera>(FindObjectsSortMode.None)
                        .FirstOrDefault(c => c.enabled && c.gameObject.activeInHierarchy);
                    if (cam == null) throw new Exception("no enabled camera in the scene");
                    var file = Path.Combine(outDir, Path.GetFileNameWithoutExtension(path) + ".png");
                    Render(cam, width, height, file);
                    ForgeLog.Row("shot", path, new Dictionary<string, object> { ["camera"] = cam.name, ["file"] = "Logs/shots/" + Path.GetFileName(file) });
                }
                catch (Exception e)
                {
                    failed++;
                    ForgeLog.Row("shot", path, new Dictionary<string, object> { ["error"] = e.Message }, status: "failed");
                }
            }
            EditorApplication.Exit(failed == 0 ? 0 : 1);
        }

        static void Render(Camera cam, int width, int height, string file)
        {
            var rt = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB) { antiAliasing = 4 };
            var before = cam.targetTexture;
            var active = RenderTexture.active;
            try
            {
                cam.targetTexture = rt;
                // The first render after a scene opens in batchmode can draw every object with one material's
                // colour (seen on macOS / Metal, Unity 6000.5): render once to warm up, then the frame that is kept.
                cam.Render();
                cam.Render();
                RenderTexture.active = rt;
                var tex = new Texture2D(width, height, TextureFormat.RGB24, false);
                tex.ReadPixels(new Rect(0, 0, width, height), 0, 0);
                tex.Apply();
                File.WriteAllBytes(file, tex.EncodeToPNG());
                UnityEngine.Object.DestroyImmediate(tex);
            }
            finally
            {
                cam.targetTexture = before;
                RenderTexture.active = active;
                rt.Release();
                UnityEngine.Object.DestroyImmediate(rt);
            }
        }

        static string Arg(string[] args, string name)
        {
            var i = Array.IndexOf(args, name);
            return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
        }
    }
}
