// Holds the game to one screen shape. Desktop games are 16:9; a phone game is its orientation's shape (Phone.cs sets
// Target before the first scene). On any other window or display shape every camera draws in the largest centred
// Target rectangle and the rest is black bars (letterbox or pillarbox). UI under a Screen Space - Overlay canvas stays
// inside it by living under an AspectFrame (AspectFrame.cs); give that canvas's CanvasScaler ScaleWithScreenSize, the
// reference resolution (1920x1080 desktop) and screenMatchMode Expand.
using UnityEngine;

namespace __PROJECT__
{
    public class AspectLock : MonoBehaviour
    {
        /// <summary>Width / height the game is made for.</summary>
        public static float Target = 16f / 9f;

        /// <summary>The game's rectangle in normalised screen coordinates (0..1).</summary>
        public static Rect Viewport { get; private set; } = new Rect(0f, 0f, 1f, 1f);

        Camera bars;
        int lastWidth, lastHeight, lastCameras;
        float lastTarget;
        Camera[] cameras = new Camera[8];

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Boot()
        {
            if (FindAnyObjectByType<AspectLock>() != null) return;
            var go = new GameObject("AspectLock");
            DontDestroyOnLoad(go);
            go.AddComponent<AspectLock>();
        }

        void Awake()
        {
            // drawn first, full screen: clears the bars to black
            bars = gameObject.AddComponent<Camera>();
            bars.depth = -100f;
            bars.clearFlags = CameraClearFlags.SolidColor;
            bars.backgroundColor = Color.black;
            bars.cullingMask = 0;
            bars.orthographic = true;
            bars.enabled = false;
        }

        void LateUpdate()
        {
            var count = Camera.allCamerasCount;
            if (Screen.width == lastWidth && Screen.height == lastHeight && count == lastCameras && Mathf.Approximately(Target, lastTarget)) return;
            lastWidth = Screen.width; lastHeight = Screen.height; lastCameras = count; lastTarget = Target;

            var screen = (float)Screen.width / Mathf.Max(1, Screen.height);
            var r = new Rect(0f, 0f, 1f, 1f);
            if (screen > Target + 0.001f) { r.width = Target / screen; r.x = (1f - r.width) * 0.5f; }        // pillarbox
            else if (screen < Target - 0.001f) { r.height = screen / Target; r.y = (1f - r.height) * 0.5f; }  // letterbox
            Viewport = r;
            bars.enabled = r.width < 1f || r.height < 1f;

            if (cameras.Length < count) cameras = new Camera[count * 2];
            var n = Camera.GetAllCameras(cameras);
            for (var i = 0; i < n; i++)
                if (cameras[i] != bars && cameras[i].targetTexture == null) cameras[i].rect = r;
        }
    }
}
