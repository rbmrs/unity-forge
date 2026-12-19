// forge-cinematics: the "Subject" track of a BEATS.json cutscene, bound to the subject (CineActorClip).
using System;
using UnityEngine;
using UnityEngine.Playables;
using UnityEngine.Timeline;

namespace __PROJECT__.Cinematics
{
    [TrackColor(0.9f, 0.55f, 0.25f)]
    [TrackClipType(typeof(CineActorClip))]
    [TrackBindingType(typeof(GameObject))]
    public class CineActorTrack : TrackAsset { }
}
