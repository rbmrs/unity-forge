// forge-cinematics: a beat's clip on the "Subject" track (CineActorTrack): the action, through the game's ICineActor.
using System;
using UnityEngine;
using UnityEngine.Playables;
using UnityEngine.Timeline;

namespace __PROJECT__.Cinematics
{
    [Serializable]
    public class CineActorClip : PlayableAsset, ITimelineClipAsset
    {
        public string Action = "idle";
        [Tooltip("Degrees from the subject's facing when the cutscene starts, + to its right.")]
        public float Heading;
        [Tooltip("Frames inside the clip (0 = its first) on which an attack starts.")]
        public int[] AttackFrames = new int[0];
        public int Fps = 30;
        public ClipCaps clipCaps => ClipCaps.None;

        public override Playable CreatePlayable(PlayableGraph graph, GameObject owner)
        {
            var p = ScriptPlayable<CineActorBehaviour>.Create(graph);
            var b = p.GetBehaviour();
            b.Action = Action;
            b.Heading = Heading;
            b.AttackFrames = AttackFrames ?? new int[0];
            b.Fps = Fps;
            b.Cutscene = owner != null ? owner.GetComponent<CineCutscene>() : null;
            return p;
        }
    }

    public class CineActorBehaviour : PlayableBehaviour
    {
        public string Action;
        public float Heading;
        public int[] AttackFrames;
        public int Fps;
        public CineCutscene Cutscene;
        int last = -1;

        public override void OnBehaviourPlay(Playable playable, FrameData info) => last = -1;

        public override void ProcessFrame(Playable playable, FrameData info, object playerData)
        {
            var actor = Cutscene != null ? Cutscene.Actor : null;
            if (actor == null) return;
            var frame = Mathf.FloorToInt((float)playable.GetTime() * Fps + 1e-3f);
            var attack = false;
            foreach (var k in AttackFrames)
                if (k > last && k <= frame) attack = true;
            last = frame;
            var moving = Action == "walk" || Action == "run";
            var dir = moving ? Quaternion.Euler(0f, Cutscene.StartYaw + Heading, 0f) * Vector3.forward : Vector3.zero;
            actor.CineAct(Action, dir, attack);
        }
    }
}
