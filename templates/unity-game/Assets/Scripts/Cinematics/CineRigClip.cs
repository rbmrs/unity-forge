// forge-cinematics: the two Timeline tracks a BEATS.json cutscene adds to Cinemachine's own (CineBuilder makes them; this file
// holds CineRigClip):
//   CineRigTrack    "Camera moves": one clip per beat, on the same span as the beat's CinemachineShot; it eases the
//                   beat's CineRig (angle, dist, height, lens start -> end) frame by frame
//   CineActorTrack  "Subject": bound to the subject; one clip per beat says what it does (idle, walk, run, attack) through
//                   the game's ICineActor, so the game's own motor moves it: an action holds the body still, a new
//                   heading turns it in place first, then it moves (the CharacterAnimator bridge's rule)
// Timeline animation tracks are not used for the subject: they would override its Animator Controller and bypass the
// bridge (measured clip speeds, turn-then-move, planted feet).
using System;
using UnityEngine;
using UnityEngine.Playables;
using UnityEngine.Timeline;

namespace __PROJECT__.Cinematics
{
    [Serializable]
    public class CineRigClip : PlayableAsset, ITimelineClipAsset
    {
        public ExposedReference<CineRig> Rig;
        public ClipCaps clipCaps => ClipCaps.None;

        public override Playable CreatePlayable(PlayableGraph graph, GameObject owner)
        {
            var p = ScriptPlayable<CineRigBehaviour>.Create(graph);
            p.GetBehaviour().Rig = Rig.Resolve(graph.GetResolver());
            return p;
        }
    }

    public class CineRigBehaviour : PlayableBehaviour
    {
        public CineRig Rig;

        public override void OnBehaviourPlay(Playable playable, FrameData info)
        {
            if (Rig != null) Rig.Restart();
        }

        public override void ProcessFrame(Playable playable, FrameData info, object playerData)
        {
            if (Rig == null) return;
            Rig.Apply(Rig.First + (float)playable.GetTime() * Rig.Fps);
        }
    }
}
