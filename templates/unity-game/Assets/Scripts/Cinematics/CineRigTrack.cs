// forge-cinematics: the "Camera moves" track of a BEATS.json cutscene (its clips: CineRigClip; both tracks are described in CineRigClip.cs).
using System;
using UnityEngine;
using UnityEngine.Playables;
using UnityEngine.Timeline;

namespace __PROJECT__.Cinematics
{
    [TrackColor(0.35f, 0.6f, 0.9f)]
    [TrackClipType(typeof(CineRigClip))]
    public class CineRigTrack : TrackAsset { }
}
