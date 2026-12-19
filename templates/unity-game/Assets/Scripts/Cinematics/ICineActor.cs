// forge-cinematics: the game's side of a BEATS.json cutscene's "Subject" track (CineActorTrack): what the subject
// does, through the game's own motor. The tracer's is TracerCineActor.
using UnityEngine;

namespace __PROJECT__.Cinematics
{
    /// <summary>What the subject of a cutscene does, through the game's own motor (the tracer: TracerCineActor).</summary>
    public interface ICineActor
    {
        /// <summary>A cutscene takes the subject: the game's input and AI let go of it.</summary>
        void CineBegin();
        /// <summary>Each frame of a beat: do (idle, walk, run, attack) toward a world direction (zero: stand); attack
        /// is true on the frames an attack starts.</summary>
        void CineAct(string action, Vector3 worldDirection, bool attack);
        /// <summary>The cutscene is over: the game has the subject again.</summary>
        void CineEnd();
    }
}
