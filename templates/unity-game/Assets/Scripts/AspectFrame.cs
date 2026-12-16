// Put on a full-size child of a Screen Space - Overlay canvas and build the UI under it: the frame follows
// AspectLock.Viewport, so menus and HUD stay inside the game's 16:9 (or phone) rectangle, clear of the black bars.
using UnityEngine;

namespace __PROJECT__
{
    [RequireComponent(typeof(RectTransform))]
    public class AspectFrame : MonoBehaviour
    {
        RectTransform rt;
        Rect applied = new Rect(-1f, -1f, -1f, -1f);

        void Awake()
        {
            rt = (RectTransform)transform;
            rt.offsetMin = rt.offsetMax = Vector2.zero;
            Apply();
        }

        void LateUpdate() => Apply();

        void Apply()
        {
            var v = AspectLock.Viewport;
            if (v == applied) return;
            applied = v;
            rt.anchorMin = v.min;
            rt.anchorMax = v.max;
            rt.offsetMin = rt.offsetMax = Vector2.zero;
        }
    }
}
