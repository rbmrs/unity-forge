// A performance audit inside the built player. With -perf on the command line it turns vSync and the frame cap off (to
// show the real headroom), waits -perfWarmup seconds (default 3), measures -perfSeconds (default 30), logs [perf] lines
// and writes perf.txt beside the player (Build/<OS>/), then quits.
//   python3 Scripts/forge.py play --render --scenario n --seconds 50 --extra "-perf"
// Reports: frame time (avg, p95, p99, max), CPU main thread time, GC allocated per frame, GC collections, draw calls,
// SetPass calls, used memory and live Mesh count at the start and the end (a growing Mesh count is a leak).
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Unity.Profiling;
using UnityEngine;

namespace __PROJECT__
{
    public class PerfProbe : MonoBehaviour
    {
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Boot()
        {
            var args = System.Environment.GetCommandLineArgs();
            if (System.Array.IndexOf(args, "-perf") < 0 || FindAnyObjectByType<PerfProbe>() != null) return;
            var go = new GameObject("PerfProbe");
            DontDestroyOnLoad(go);
            var p = go.AddComponent<PerfProbe>();
            p.warmup = Arg(args, "-perfWarmup", 3f);
            p.seconds = Arg(args, "-perfSeconds", 30f);
        }

        static float Arg(string[] args, string name, float fallback)
        {
            var i = System.Array.IndexOf(args, name);
            return i >= 0 && i + 1 < args.Length && float.TryParse(args[i + 1], System.Globalization.NumberStyles.Float,
                System.Globalization.CultureInfo.InvariantCulture, out var v) ? v : fallback;
        }

        float warmup, seconds;
        ProfilerRecorder mainThread, gcAlloc, drawCalls, setPass, usedMemory;
        readonly List<float> frameMs = new List<float>(20000);
        readonly List<float> cpuMs = new List<float>(20000);
        readonly List<long> allocs = new List<long>(20000);
        readonly List<long> draws = new List<long>(20000);
        readonly List<long> passes = new List<long>(20000);
        bool measuring;

        IEnumerator Start()
        {
            QualitySettings.vSyncCount = 0;
            Application.targetFrameRate = -1;
            mainThread = ProfilerRecorder.StartNew(ProfilerCategory.Internal, "CPU Main Thread Frame Time");
            gcAlloc = ProfilerRecorder.StartNew(ProfilerCategory.Memory, "GC Allocated In Frame");
            drawCalls = ProfilerRecorder.StartNew(ProfilerCategory.Render, "Draw Calls Count");
            setPass = ProfilerRecorder.StartNew(ProfilerCategory.Render, "SetPass Calls Count");
            usedMemory = ProfilerRecorder.StartNew(ProfilerCategory.Memory, "Total Used Memory");
            yield return new WaitForSecondsRealtime(warmup);
            var meshesStart = Resources.FindObjectsOfTypeAll<Mesh>().Length;
            var memStart = usedMemory.LastValue;
            var gcStart = System.GC.CollectionCount(0);
            measuring = true;
            Debug.Log($"[perf] measuring {seconds:0} s");
            yield return new WaitForSecondsRealtime(seconds);
            measuring = false;
            var meshesEnd = Resources.FindObjectsOfTypeAll<Mesh>().Length;
            Report(meshesStart, meshesEnd, memStart, usedMemory.LastValue, System.GC.CollectionCount(0) - gcStart);
            Application.Quit();
        }

        void Update()
        {
            if (!measuring) return;
            frameMs.Add(Time.unscaledDeltaTime * 1000f);
            if (mainThread.Valid) cpuMs.Add(mainThread.LastValue * 1e-6f);
            if (gcAlloc.Valid) allocs.Add(gcAlloc.LastValue);
            if (drawCalls.Valid) draws.Add(drawCalls.LastValue);
            if (setPass.Valid) passes.Add(setPass.LastValue);
        }

        static float Pct(List<float> v, float p)
        {
            if (v.Count == 0) return 0f;
            var s = v.OrderBy(x => x).ToList();
            return s[Mathf.Clamp(Mathf.CeilToInt(p * s.Count) - 1, 0, s.Count - 1)];
        }

        void Report(int meshesStart, int meshesEnd, long memStart, long memEnd, int gcCount)
        {
            string F(float x) => x.ToString("0.00", System.Globalization.CultureInfo.InvariantCulture);
            var lines = new List<string>
            {
                $"frames={frameMs.Count} fps_avg={F(frameMs.Count / Mathf.Max(0.001f, frameMs.Sum() / 1000f))}",
                $"frame_ms avg={F(frameMs.DefaultIfEmpty().Average())} p95={F(Pct(frameMs, 0.95f))} p99={F(Pct(frameMs, 0.99f))} max={F(frameMs.DefaultIfEmpty().Max())}",
                cpuMs.Count > 0 ? $"cpu_main_ms avg={F(cpuMs.Average())} p99={F(Pct(cpuMs, 0.99f))}" : "cpu_main_ms unavailable",
                allocs.Count > 0 ? $"gc_alloc_per_frame avg={allocs.Average():0} B max={allocs.Max()} B frames_allocating={allocs.Count(a => a > 0)}/{allocs.Count}" : "gc_alloc unavailable",
                $"gc_collections={gcCount}",
                draws.Count > 0 ? $"draw_calls avg={draws.Average():0} max={draws.Max()} setpass avg={passes.DefaultIfEmpty().Average():0}" : "draw_calls unavailable",
                $"used_memory_mb start={memStart / 1048576f:0.0} end={memEnd / 1048576f:0.0}",
                $"meshes start={meshesStart} end={meshesEnd}",
            };
            foreach (var l in lines) Debug.Log("[perf] " + l);
            var root = Application.platform == RuntimePlatform.OSXPlayer
                ? Path.GetFullPath(Path.Combine(Application.dataPath, "..", ".."))
                : Directory.GetCurrentDirectory();
            File.WriteAllText(Path.Combine(root, "perf.txt"), string.Join("\n", lines) + "\n");
        }

        void OnDestroy()
        {
            mainThread.Dispose(); gcAlloc.Dispose(); drawCalls.Dispose(); setPass.Dispose(); usedMemory.Dispose();
        }
    }
}
