// What a character holds: hand sockets and the props on them, written on the prefab by the character tools
// (python3 <forge>/tools/characters.py add, a spec's "props"). A held prop sits on a socket under the hand bone, so it
// follows the hand through every clip. The clips' fingers are open or relaxed; while a prop is held, the fingers of
// its hand take the grip pose the build sampled from a clip that holds something (a sword's, a pistol's, a torch's),
// after the Animator every frame.
//   gear.Hold(swordPrefab)              a prop of the game's into the right hand (the old one goes)
//   gear.Hold(torch, CharacterGear.LeftHand)
//   gear.Drop()                         empty hands: the fingers play the clips again
//   gear.Socket(CharacterGear.RightHand) the socket transform: its origin is the grip, +Y runs along the grip out of
//                                        the thumb side of the fist, +Z points where the knuckles point
// A holstered prop (a pistol) rides in HolsterSocket_R on the right hip (or out of sight in HolsterSocket_C, inside a
// coat) and comes to the hand while the Animator plays
// a state tagged "Use" (the attack, shoot and reload slots), then goes back after holsterDelay seconds.
// A blade or a staff rests in BackSocket across the back, a tool in BeltSocket_L on the left hip, the same way: in the
// hand only while it is used, so a hit or a death (unarmed clips) never swings it into the body.
// A game swaps the Animator's controller to match what is held (characters.py override): an empty hand jabs, a sword
// swings, a pistol fires.
using System;
using UnityEngine;

namespace __PROJECT__.Characters
{
    [DisallowMultipleComponent]
    [DefaultExecutionOrder(10000)]   // after every other LateUpdate: the Animator's pose, then the grip on top
    public class CharacterGear : MonoBehaviour
    {
        public const string RightHand = "HandSocket_R";
        public const string LeftHand = "HandSocket_L";
        public const string Holster = "HolsterSocket_R";
        /// <summary>A rest out of sight (inside a coat): a prop there is not drawn.</summary>
        public const string Hidden = "HolsterSocket_C";
        /// <summary>The Animator state tag of the states a held weapon is used in (the character tools set it).</summary>
        public const string UseTag = "Use";
        /// <summary>A blade or a staff across the back (the grip over the right shoulder).</summary>
        public const string Back = "BackSocket";
        /// <summary>A tool hanging on the left hip.</summary>
        public const string Belt = "BeltSocket_L";

        [Tooltip("The sockets: transforms under the hand bones. Written by the character tools.")]
        [SerializeField] Transform[] sockets = Array.Empty<Transform>();
        [Tooltip("The finger bones of each hand, and their local rotations while they grip. Written by the character tools.")]
        [SerializeField] Transform[] rightFingers = Array.Empty<Transform>();
        [SerializeField] Quaternion[] rightGrip = Array.Empty<Quaternion>();
        [SerializeField] Transform[] leftFingers = Array.Empty<Transform>();
        [SerializeField] Quaternion[] leftGrip = Array.Empty<Quaternion>();
        [Tooltip("How far the fingers close round a held prop (0 = the clips' own fingers, 1 = the grip pose).")]
        [Range(0f, 1f)] public float gripWeight = 1f;
        [Tooltip("Seconds a holstered prop stays in the hand after its last use.")]
        public float holsterDelay = 0.6f;
        [Tooltip("For each hand socket, the socket its prop rests in when not in use (itself: always held). Written by the character tools.")]
        [SerializeField] string[] homeOf = Array.Empty<string>();
        [SerializeField] string[] homeIs = Array.Empty<string>();
        float sinceUse = 999f;
        Animator animator;

        /// <summary>A socket by name (RightHand, LeftHand), or null.</summary>
        public Transform Socket(string name)
        {
            foreach (var s in sockets)
                if (s != null && s.name == name) return s;
            return null;
        }

        /// <summary>What a socket holds (its first child), or null.</summary>
        public GameObject Held(string socket = RightHand)
        {
            var s = Socket(socket);
            return s != null && s.childCount > 0 ? s.GetChild(0).gameObject : null;
        }

        /// <summary>Puts an instance of a prop on a socket, its origin on the grip; what the socket held goes.</summary>
        public GameObject Hold(GameObject prefab, string socket = RightHand)
        {
            var s = Socket(socket);
            if (s == null) throw new ArgumentException($"{name} has no socket {socket}");
            Drop(socket);
            if (prefab == null) return null;
            var go = Instantiate(prefab, s, false);
            go.transform.localPosition = Vector3.zero;
            go.transform.localRotation = Quaternion.identity;
            return go;
        }

        /// <summary>Empties a socket.</summary>
        public void Drop(string socket = RightHand)
        {
            var s = Socket(socket);
            if (s == null) return;
            for (var i = s.childCount - 1; i >= 0; i--)
            {
                var c = s.GetChild(i).gameObject;
                if (Application.isPlaying) Destroy(c);
                else DestroyImmediate(c);
            }
        }

        /// <summary>Whether the fingers of a hand close round something now.</summary>
        public bool Gripping(bool right) => Held(right ? RightHand : LeftHand) != null && (right ? rightFingers : leftFingers).Length > 0;

        /// <summary>Whether a grip pose was written for a hand.</summary>
        public bool HasGrip(bool right) => (right ? rightFingers : leftFingers).Length > 0;

        void LateUpdate() => Sync(Time.deltaTime);

        /// <summary>A holstered prop to the hand while the Animator plays a "Use" state, back to its holster after
        /// holsterDelay; then the grip. Edit-mode tools that step the Animator call it after each step.</summary>
        public void Sync(float deltaTime)
        {
            if (homeOf.Length > 0)
            {
                var using_ = Playing(UseTag);
                sinceUse = using_ ? 0f : sinceUse + deltaTime;
                for (var i = 0; i < homeOf.Length; i++)
                    if (homeIs[i] != homeOf[i]) Move(sinceUse <= holsterDelay ? homeIs[i] : homeOf[i], sinceUse <= holsterDelay ? homeOf[i] : homeIs[i]);
            }
            ApplyGrip();
        }

        /// <summary>Whether a state with this tag plays on any layer, or is being entered.</summary>
        bool Playing(string tag)
        {
            if (animator == null) animator = GetComponent<Animator>();
            if (animator == null || animator.runtimeAnimatorController == null || !animator.isInitialized) return false;
            for (var l = 0; l < animator.layerCount; l++)
                if (animator.GetCurrentAnimatorStateInfo(l).IsTag(tag) || (animator.IsInTransition(l) && animator.GetNextAnimatorStateInfo(l).IsTag(tag)))
                    return true;
            return false;
        }

        /// <summary>Draws every holstered prop to its hand now (a cutscene, a tool that wants it in hand).</summary>
        public void Draw()
        {
            sinceUse = 0f;
            for (var i = 0; i < homeOf.Length; i++) Move(homeIs[i], homeOf[i]);
        }

        void Move(string from, string to)
        {
            var a = Socket(from);
            var b = Socket(to);
            if (a == null || b == null || a.childCount == 0) return;
            var c = a.GetChild(0);
            c.SetParent(b, false);
            c.localPosition = Vector3.zero;
            c.localRotation = Quaternion.identity;
            foreach (var r in c.GetComponentsInChildren<Renderer>(true)) r.enabled = to != Hidden;
        }

        /// <summary>Where the prop of a hand socket rests when not in use (the character tools write it).</summary>
        public void SetHome(string handSocket, string home)
        {
            var i = Array.IndexOf(homeOf, handSocket);
            if (home == handSocket) return;
            var a = new System.Collections.Generic.List<string>(homeOf);
            var b = new System.Collections.Generic.List<string>(homeIs);
            if (i >= 0) { b[i] = home; }
            else { a.Add(handSocket); b.Add(home); }
            homeOf = a.ToArray();
            homeIs = b.ToArray();
        }

        /// <summary>The grip pose on the fingers of each hand that holds a prop. Edit-mode tools that step the Animator
        /// call it after each step (LateUpdate does not run there).</summary>
        public void ApplyGrip()
        {
            if (gripWeight <= 0f) return;
            if (Gripping(true)) Pose(rightFingers, rightGrip);
            if (Gripping(false)) Pose(leftFingers, leftGrip);
        }

        void Pose(Transform[] bones, Quaternion[] pose)
        {
            for (var i = 0; i < bones.Length && i < pose.Length; i++)
                if (bones[i] != null)
                    bones[i].localRotation = gripWeight >= 1f ? pose[i] : Quaternion.Slerp(bones[i].localRotation, pose[i], gripWeight);
        }

        /// <summary>The finger bones of a hand and their grip pose (the character tools write them).</summary>
        public void SetGrip(bool right, Transform[] bones, Quaternion[] pose)
        {
            if (right) { rightFingers = bones; rightGrip = pose; }
            else { leftFingers = bones; leftGrip = pose; }
        }

        public void SetSockets(Transform[] value) => sockets = value;

        /// <summary>The finger bones of a hand, by the Humanoid avatar: proximal, intermediate, distal of each finger.</summary>
        public static Transform[] Fingers(Animator animator, bool right)
        {
            if (animator == null || !animator.isHuman) return Array.Empty<Transform>();
            var first = right ? HumanBodyBones.RightThumbProximal : HumanBodyBones.LeftThumbProximal;
            var list = new System.Collections.Generic.List<Transform>();
            for (var i = 0; i < 15; i++)
            {
                var t = animator.GetBoneTransform(first + i);
                if (t != null) list.Add(t);
            }
            return list.ToArray();
        }
    }
}
