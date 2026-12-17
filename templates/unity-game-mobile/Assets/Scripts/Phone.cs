// This game is an Android phone game, held in __ORIENTATION__ and played by touch (Platform.json at the repo root says
// so). On the computer it is built and played as its desktop player (macOS or Windows) in a window of the phone's size,
// __PHONE_WIDTH__x__PHONE_HEIGHT__, drawn with the project's one quality level (Mobile): in a window of that size, or,
// on a display too small to hold one (a phone held upright is 1920 pixels high), full screen scaled to fit.
using UnityEngine;

namespace __PROJECT__
{
    public static class Phone
    {
        public const bool Portrait = __PORTRAIT__;
        public const int Width = __PHONE_WIDTH__, Height = __PHONE_HEIGHT__;

        /// <summary>The phone's shape, for AspectLock's letterbox (everywhere, the editor included).</summary>
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void Shape() => AspectLock.Target = (float)Width / Height;

#if UNITY_STANDALONE && !UNITY_EDITOR
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void Size()
        {
            if (Application.isBatchMode) return;
            var display = Screen.currentResolution;
            var mode = display.width >= Width && display.height >= Height ? FullScreenMode.Windowed : FullScreenMode.FullScreenWindow;
            if (Screen.fullScreenMode != mode || Screen.width != Width || Screen.height != Height) Screen.SetResolution(Width, Height, mode);
        }
#endif
    }
}
