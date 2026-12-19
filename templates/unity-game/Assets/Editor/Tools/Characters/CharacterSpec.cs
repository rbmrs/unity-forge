// A character's spec: Assets/Characters/<Name>/<Name>.character.json, written by
//   python3 <forge>/tools/characters.py add <game> --genre <genre> --tier m ...
// and edited by hand afterwards (restyle, events, a slot's clip). It is the one source the importer, the Animator
// builder and the strip read; nothing here names a game, a genre or a pack. Run it again after an edit with
//   python3 <forge>/tools/characters.py build <game>      (or forge.py step --method ...Characters.CharacterPipeline.Run)
// The report of a run (measured speeds, thresholds, checks, timings) goes to Logs/characters/<Name>.report.json.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using __PROJECT__.Characters;

namespace __PROJECT__.EditorTools.Characters
{
    [Serializable]
    public class CharacterSpec
    {
        public const string Folder = "Assets/Characters";

        public string schema = "forge-character/v1";
        public string name = "";
        public string genre = "";
        public string tier = "m";
        /// <summary>The budget class of gates C2 to C4: hero, npc or crowd (empty: hero). `add --class` writes it.</summary>
        public string @class = "";
        /// <summary>"humanoid" (Unity retargets the clips through a Humanoid avatar) or "generic" (clips play on the
        /// bones they were made for: creatures, robots, arms, anything with fewer than 15 human bones).</summary>
        public string rig = "humanoid";
        /// <summary>The model file inside the project (FBX, GLB with an importer, ...).</summary>
        public string model = "";
        /// <summary>Multiplies the model file's own scale, for a file in the wrong unit. A file has one scale: every
        /// spec that uses the file must give the same.</summary>
        public float scale = 1f;
        /// <summary>Above 0: this character stands this tall, in metres. Set as the prefab's scale, so two characters
        /// can share one model file at different sizes. Thresholds and measured speeds stay at scale 1;
        /// CharacterAnimator converts.</summary>
        public float height = 0f;
        /// <summary>The files the clips come from. May be the model itself.</summary>
        public string[] clipSources = Array.Empty<string>();
        public GenericRig generic = new GenericRig();
        public Profile profile = new Profile();
        public Slot[] slots = Array.Empty<Slot>();
        public Restyle restyle = new Restyle();
        /// <summary>Layers above the base layer, each with its AvatarMask (built by script) and the slots it plays:
        /// the upper-body layer plays actions (a combo, shoot, reload, equip) while the legs keep the base layer.</summary>
        public Layer[] layers = Array.Empty<Layer>();
        /// <summary>What the character wears (characters.py add dresses a pack's base body): the theme, the parts and
        /// their licences, the skin materials, and the poke-through check of char_dress.py. Null: no record (a model
        /// the game made, or a spec from before outfits).</summary>
        public Outfit outfit;
        /// <summary>Held props: each on a hand socket the prefab gets (HandSocket_R, HandSocket_L), with the clip whose
        /// fingers close round its grip (CharacterGear holds that pose over every clip).</summary>
        public Prop[] props = Array.Empty<Prop>();

        /// <summary>The override controllers of this character (Overrides/<Name>.override.json): not in the spec file.</summary>
        [NonSerialized] public List<Override> overrides = new List<Override>();

        public bool Humanoid => rig == "humanoid";
        public string OverridesDir => $"{Dir}/Overrides";

        /// <summary>Every override's slots, as slots of this spec with their own clip: what the importer and the
        /// measurement treat like the spec's own.</summary>
        public IEnumerable<Slot> OverrideSlots() => overrides.SelectMany(o => o.slots.Select(x =>
        {
            var b = Slot(x.id);
            return new Slot
            {
                id = b.id, wire = b.wire, clip = x.clip, source = x.source, parameter = b.parameter, loop = b.loop, speed = b.speed,
                orientation = b.orientation, footsteps = b.footsteps, mirror = b.mirror, events = b.events, variant = o.name,
            };
        }));

        public IEnumerable<Slot> AllSlots() => slots.Concat(OverrideSlots());

        /// <summary>Every file the clips come from, the overrides' too.</summary>
        public IEnumerable<string> AllSources() => clipSources.Concat(overrides.SelectMany(o => o.slots.Select(x => x.source))).Distinct();

        /// <summary>The key of a slot's clip in CharacterImport.Result.clips: its id, or "Override:id".</summary>
        public static string ClipKey(Slot s) => string.IsNullOrEmpty(s.variant) ? s.id : s.variant + ":" + s.id;
        public string Dir => $"{Folder}/{name}";
        public string ControllerPath => $"{Dir}/{name}.controller";
        public string PrefabPath => $"{Dir}/{name}.prefab";
        public string MaterialsDir => $"{Dir}/Materials";

        public static string PathOf(string name) => $"{Folder}/{name}/{name}.character.json";

        /// <summary>Every spec in the project, by name: Assets/Characters/<Name>/<Name>.character.json, and nothing
        /// else (tools/characters.py finds specs by the same rule).</summary>
        public static List<string> Names()
        {
            if (!Directory.Exists(Folder)) return new List<string>();
            return Directory.GetDirectories(Folder).Select(Path.GetFileName).Where(n => File.Exists(PathOf(n)))
                .OrderBy(n => n, StringComparer.Ordinal).ToList();
        }

        public static CharacterSpec Load(string name)
        {
            var path = PathOf(name);
            if (!File.Exists(path)) throw new Exception($"no spec at {path}");
            var spec = JsonUtility.FromJson<CharacterSpec>(File.ReadAllText(path));
            if (spec == null) throw new Exception($"{path} is not a character spec");
            if (spec.name != name) throw new Exception($"{path}: \"name\" is \"{spec.name}\", the file says \"{name}\"");
            if (spec.rig != "humanoid" && spec.rig != "generic") throw new Exception($"{path}: \"rig\" must be humanoid or generic, not \"{spec.rig}\"");
            if (string.IsNullOrEmpty(spec.model)) throw new Exception($"{path}: no \"model\"");
            spec.clipSources = spec.clipSources ?? Array.Empty<string>();
            if (spec.clipSources.Length == 0) spec.clipSources = new[] { spec.model };
            spec.slots = spec.slots ?? Array.Empty<Slot>();
            spec.generic = spec.generic ?? new GenericRig();
            spec.generic.feet = spec.generic.feet ?? Array.Empty<string>();
            spec.profile = spec.profile ?? new Profile();
            spec.restyle = spec.restyle ?? new Restyle();
            spec.restyle.materials = spec.restyle.materials ?? Array.Empty<MaterialRule>();
            spec.layers = spec.layers ?? Array.Empty<Layer>();
            spec.props = spec.props ?? Array.Empty<Prop>();
            if (spec.outfit != null && string.IsNullOrEmpty(spec.outfit.preset)) spec.outfit = null;
            if (spec.outfit != null)
            {
                spec.outfit.skinMaterials = spec.outfit.skinMaterials ?? Array.Empty<string>();
                spec.outfit.pokeClips = spec.outfit.pokeClips ?? Array.Empty<string>();
                spec.outfit.parts = spec.outfit.parts ?? Array.Empty<OutfitPart>();
            }
            foreach (var p in spec.props)
                if (string.IsNullOrEmpty(p.model)) throw new Exception($"{path}: a prop needs a \"model\"");
            foreach (var l in spec.layers)
            {
                l.mask = l.mask ?? Array.Empty<string>();
                l.slots = l.slots ?? Array.Empty<string>();
                if (string.IsNullOrEmpty(l.name)) throw new Exception($"{path}: a layer needs a \"name\"");
                var unknown = l.slots.Where(id => spec.slots.All(s => s.id != id)).ToList();
                if (unknown.Count > 0) throw new Exception($"{path}: layer {l.name} names slots the spec does not have: {string.Join(", ", unknown)}");
            }
            foreach (var s in spec.slots)
            {
                s.events = s.events ?? Array.Empty<ClipEvent>();
                if (string.IsNullOrEmpty(s.source)) s.source = spec.clipSources[0];
                if (string.IsNullOrEmpty(s.id) || string.IsNullOrEmpty(s.clip)) throw new Exception($"{path}: a slot needs \"id\" and \"clip\"");
            }
            var twice = spec.slots.GroupBy(s => s.id).FirstOrDefault(g => g.Count() > 1);
            if (twice != null) throw new Exception($"{path}: slot \"{twice.Key}\" is listed twice");
            if (Directory.Exists(spec.OverridesDir))
                foreach (var file in Directory.GetFiles(spec.OverridesDir, "*.override.json").OrderBy(f => f, StringComparer.Ordinal))
                {
                    var o = JsonUtility.FromJson<Override>(File.ReadAllText(file));
                    if (o == null || string.IsNullOrEmpty(o.name)) throw new Exception($"{file}: not an override (it needs \"name\")");
                    o.slots = o.slots ?? Array.Empty<OverrideSlot>();
                    foreach (var x in o.slots)
                    {
                        if (spec.Slot(x.id) == null) throw new Exception($"{file}: {spec.name} has no slot \"{x.id}\"");
                        if (string.IsNullOrEmpty(x.clip)) throw new Exception($"{file}: slot {x.id} needs a \"clip\"");
                        if (string.IsNullOrEmpty(x.source)) x.source = spec.Slot(x.id).source;
                    }
                    spec.overrides.Add(o);
                }
            return spec;
        }

        public Slot Slot(string id) => slots.FirstOrDefault(s => s.id == id);
        public IEnumerable<Slot> Wired(string wire) => slots.Where(s => s.wire == wire);

        /// <summary>The clip name the importer gives a mirrored slot's clip: its own clip, so its events (which foot
        /// lands) are its own.</summary>
        public const string MirrorSuffix = "_Mirror";
        public static string ImportedName(Slot s) => s.mirror ? s.clip + MirrorSuffix : s.clip;

        /// <summary>The layer a slot plays on: null for the base layer.</summary>
        public Layer LayerOf(string slotId) => layers.FirstOrDefault(l => l.slots.Contains(slotId));

        /// <summary>The Animator layer index of a slot: 0 for the base layer, then the spec's layers in order (each
        /// followed by its synced full-body layer when it has one).</summary>
        public int LayerIndex(string slotId)
        {
            var l = LayerOf(slotId);
            if (l == null) return 0;
            var i = 1;
            foreach (var x in layers)
            {
                if (x == l) return i;
                i += x.fullBodyWhenStill ? 2 : 1;
            }
            return 0;
        }

        /// <summary>The Animator parameter of a trigger, hold, action, turn or death slot.</summary>
        public static string ParameterOf(Slot s) => string.IsNullOrEmpty(s.parameter) || s.parameter == "-" || s.parameter.Contains(",")
            ? StateName(s.id) : s.parameter;

        /// <summary>"jump_start" -> "JumpStart": the state a slot gets in the controller.</summary>
        public static string StateName(string slotId) =>
            string.Concat(slotId.Split('_').Where(w => w.Length > 0).Select(w => char.ToUpperInvariant(w[0]) + w.Substring(1)));
    }

    /// <summary>What a Generic rig cannot say about itself. Empty fields are found by name where possible.</summary>
    [Serializable]
    public class GenericRig
    {
        /// <summary>The root motion bone, when the rig has one above the hips. Empty: none.</summary>
        public string root = "";
        /// <summary>The hips or body bone, for the in-place check.</summary>
        public string hips = "";
        /// <summary>The bones that touch the ground, for the speed measurement and the footstep events.</summary>
        public string[] feet = Array.Empty<string>();
    }

    /// <summary>Transition times in seconds; every transition has a fixed duration. Exit times are a share of the clip.</summary>
    [Serializable]
    public class Profile
    {
        public float actionIn = 0.1f;
        public float actionOut = 0.2f;
        public float actionExit = 0.85f;
        public float jumpIn = 0.08f;
        /// <summary>Seconds the jump start takes from its push-off to the air loop, whatever the clip's own length:
        /// the motor lifts the body at once, so the clip's wind-up is skipped and the rest is played at this pace.</summary>
        public float jumpStart = 0.25f;
        public float airIn = 0.12f;
        public float landIn = 0.08f;
        public float landOut = 0.15f;
        public float landExit = 0.7f;
        public float hitIn = 0.08f;
        public float deathIn = 0.12f;
        /// <summary>An action entering and leaving its layer (Empty -> Attack, Attack -> Empty); below 0: actionIn and
        /// actionOut. A layer blend out of Empty moves most in its first frames, so it may want other times than a
        /// base-layer one-shot.</summary>
        public float layerIn = -1f;
        public float layerOut = -1f;
        public float LayerIn => layerIn >= 0f ? layerIn : actionIn;
        public float LayerOut => layerOut >= 0f ? layerOut : actionOut;
    }

    [Serializable]
    public class Slot
    {
        /// <summary>The slot's name in the animation set: idle, walk, run, jump_start, attack, ...</summary>
        public string id = "";
        /// <summary>How the builder connects it: locomotion, strafe, crouch, turn, jump_start, jump_air, jump_land,
        /// trigger, action (a layer's one-shot), hold, death.</summary>
        public string wire = "trigger";
        /// <summary>The clip's name in its source file (the take's name after "|", or the file's name for a one-take file).</summary>
        public string clip = "";
        public string source = "";
        /// <summary>The Animator parameter of a trigger, hold or death slot.</summary>
        public string parameter = "";
        public bool loop;
        /// <summary>Above or at 0: the locomotion clip's ground speed in m/s, for a rig whose feet cannot be measured.</summary>
        public float speed = -1f;
        /// <summary>"body" turns the clip to the body's own average facing (packs differ in how they face); "original"
        /// keeps the facing as authored.</summary>
        public string orientation = "body";
        /// <summary>Locomotion: put an OnFootstep event where each foot lands.</summary>
        public bool footsteps;
        /// <summary>Play the clip mirrored (Humanoid only): the right side of a strafe, turn or hit made from the left.</summary>
        public bool mirror;
        public ClipEvent[] events = Array.Empty<ClipEvent>();
        /// <summary>The override this slot belongs to; empty for the spec's own slots.</summary>
        [NonSerialized] public string variant = "";
    }

    /// <summary>Overrides/<Name>.override.json beside a spec: an AnimatorOverrideController of the character's controller
    /// with other clips in some slots (a weapon, another character on the same rig), written by `characters.py
    /// override`. With "prefab": true it also gets a prefab variant that uses it.</summary>
    [Serializable]
    public class Override
    {
        public string schema = "forge-character-override/v1";
        public string name = "";
        public bool prefab;
        public OverrideSlot[] slots = Array.Empty<OverrideSlot>();
        public string ControllerPath(CharacterSpec spec) => $"{spec.OverridesDir}/{name}.overrideController";
        public string PrefabPath(CharacterSpec spec) => $"{spec.OverridesDir}/{spec.name}{name}.prefab";
    }

    [Serializable]
    public class OverrideSlot
    {
        public string id = "";
        public string clip = "";
        public string source = "";
    }

    /// <summary>An event on a clip: CharacterAnimator.AnimEvent fires with this name. time is 0..1 along the clip.</summary>
    [Serializable]
    public class ClipEvent
    {
        public string name = "";
        public float time;
    }

    /// <summary>The restyle hook: how the character's materials are brought to the game's art style.</summary>
    [Serializable]
    public class Restyle
    {
        /// <summary>The shader every material gets, unless its rule names another.</summary>
        public string shader = "Universal Render Pipeline/Lit";
        /// <summary>The override table: the first rule whose match fits a material's name applies.</summary>
        public MaterialRule[] materials = Array.Empty<MaterialRule>();
    }

    [Serializable]
    public class MaterialRule
    {
        /// <summary>A material name as the model imports it; * and ? are wildcards.</summary>
        public string match = "*";
        /// <summary>#RRGGBB base colour. Empty keeps the imported colour.</summary>
        public string color = "";
        /// <summary>Empty keeps the imported texture, "none" drops it, else a texture path inside the project.</summary>
        public string baseMap = "";
        public float smoothness = -1f;
        public float metallic = -1f;
        /// <summary>#RRGGBB emission colour. Empty: none.</summary>
        public string emission = "";
        /// <summary>Empty keeps the imported normal map, "none" drops it, else a texture path (imported as a normal map).</summary>
        public string normalMap = "";
        /// <summary>A metallic map (R metallic, A smoothness) inside the project; empty: none.</summary>
        public string metallicMap = "";
        /// <summary>A shader for this material only (the game's toon or outline shader).</summary>
        public string shader = "";
        /// <summary>Any other shader properties, by name.</summary>
        public NamedFloat[] floats = Array.Empty<NamedFloat>();
        public NamedColor[] colors = Array.Empty<NamedColor>();
    }

    [Serializable]
    public class NamedFloat
    {
        public string name = "";
        public float value;
    }

    [Serializable]
    public class NamedColor
    {
        public string name = "";
        public string value = "";
    }

    [Serializable]
    public class Layer
    {
        public string name = "";
        /// <summary>"override" (the layer's pose replaces the base one where the mask lets it) or "additive".</summary>
        public string blending = "override";
        public float weight = 1f;
        /// <summary>The AvatarMask body parts the layer plays on (AvatarMaskBodyPart names: Body, Head, LeftArm,
        /// RightArm, LeftFingers, RightFingers, LeftHandIK, RightHandIK, Root, LeftLeg, RightLeg, LeftFootIK,
        /// RightFootIK). The others keep the layers below.</summary>
        public string[] mask = Array.Empty<string>();
        public string[] slots = Array.Empty<string>();
        /// <summary>A second layer, synced to this one and without a mask, plays the same actions on the whole body
        /// while the character stands (the bridge sets its weight from Speed): a standing attack keeps its step and
        /// its pelvis turn, a moving one keeps the legs walking.</summary>
        public bool fullBodyWhenStill = true;
        public const string StillSuffix = "Still";
    }

    /// <summary>The outfit record of a spec (written by characters.py add).</summary>
    [Serializable]
    public class Outfit
    {
        /// <summary>The theme (soldier, frontier, steampunk, knight, mage, hero, noir, street, explorer, casual), or
        /// "none": the bare base body, which gate C27 fails.</summary>
        public string preset = "";
        public string style = "";
        public long seed;
        public string signature = "";
        public string weapon = "";
        /// <summary>The materials that are bare skin (the body's own), for the coverage gate C27.</summary>
        public string[] skinMaterials = Array.Empty<string>();
        public OutfitPart[] parts = Array.Empty<OutfitPart>();
        /// <summary>The share of the body's surface left bare (Blender, rest pose).</summary>
        public float skinLeft = 1f;
        /// <summary>char_dress.py's check over every clip played (cm and shares on a 1.80 m body; -1: not run). Gate C28
        /// holds them to CharacterGates' limits: a kept body edge through the cloth, the share of those edge vertices
        /// no cloth face is over any more, how far a layer leaves the place the body under it would carry it, the
        /// share of layer vertices inside the body, the thinnest layer at rest (mm), cloth through cloth.</summary>
        public float pokeWorstCm = -1f;
        public float pokeLost = -1f;
        public float followCm = -1f;
        public float insideShare = -1f;
        public float thickMm = -1f;
        public float pokeLayersCm = -1f;
        /// <summary>char_dress.py's see-through render (gate C32): the largest hole in any view (pixels; -1: not run),
        /// that view, and the holes' pixels in all 13 views.</summary>
        public int seeThroughPx = -1;
        public string seeThroughView = "";
        public int seeThroughPixels = -1;
        /// <summary>The largest hole the same outfit would show one-sided (back faces culled), and whether
        /// seeThroughPx was measured two-sided (the outfit's materials draw both faces).</summary>
        public int seeThroughOneSidedPx = -1;
        public bool seeThroughTwoSided;
        /// <summary>What makes the hero look like itself (characters.py compares heroes by them).</summary>
        public string[] features = Array.Empty<string>();
        public string[] pokeClips = Array.Empty<string>();
        public string[] pokeRegions = Array.Empty<string>();
        public int triangles;
    }

    [Serializable]
    public class OutfitPart
    {
        public string part = "";
        public string source = "";
        public string licence = "";
    }

    [Serializable]
    public class Prop
    {
        public string kind = "";
        public string name = "";
        /// <summary>The prop's model inside the project: its origin is the grip, +Y along the grip (out of the thumb
        /// side of the fist), +Z where the knuckles point (a barrel, a lantern's body).</summary>
        public string model = "";
        public string hand = "right";
        public string socket = "HandSocket_R";
        /// <summary>The clip whose fingers close round the grip, its file, and the moment (seconds).</summary>
        public string grip = "";
        public string gripSource = "";
        public float gripTime;
        /// <summary>Where the prop rests when not in use: "" (always in the hand), "hip" (a holster on the right hip,
        /// HolsterSocket_R), "chest" (out of sight inside a coat, HolsterSocket_C), "back" (a blade or a staff across
        /// the back, BackSocket) or "belt" (a tool hanging on the left hip, BeltSocket_L). It comes to the hand while a
        /// state tagged Use plays (attack, shot, reload) and goes back after it: a hit or a death never finds it in
        /// the hand (an unarmed reaction's fists fly to the chest: a sword's hilt went 4.2 cm into the body).</summary>
        public string holster = "";
        public bool Holstered => holster == "hip" || holster == "chest" || holster == "back" || holster == "belt";
        /// <summary>The socket the prop rests in (its own hand socket when it is never put away).</summary>
        public string Home => holster == "hip" ? CharacterGear.Holster : holster == "chest" ? CharacterGear.Hidden
            : holster == "back" ? CharacterGear.Back : holster == "belt" ? CharacterGear.Belt : socket;
        public bool Right => hand != "left";
    }

    /// <summary>What one run found and made. Logs/characters/<Name>.report.json.</summary>
    [Serializable]
    public class CharacterReport
    {
        public string name = "";
        public string rig = "";
        public bool avatarValid;
        /// <summary>The model's own height in metres, at prefab scale 1.</summary>
        public float height;
        public float modelScale;
        /// <summary>The prefab's scale: 1, or what brings the model to the spec's height.</summary>
        public float prefabScale = 1f;
        public string[] feet = Array.Empty<string>();
        public string controller = "";
        public string prefab = "";
        public string strip = "";
        /// <summary>Every picture of the strip: the base layer's states, the directions of the 2D tree, each layer's actions.</summary>
        public List<string> strips = new List<string>();
        public List<SlotReport> slots = new List<SlotReport>();
        /// <summary>The overrides' clips, measured like the spec's own (variant names the override).</summary>
        public List<SlotReport> overrides = new List<SlotReport>();
        public List<MaterialReport> materials = new List<MaterialReport>();
        public List<PoseReport> poses = new List<PoseReport>();
        public List<Check> checks = new List<Check>();
        /// <summary>Gate C22: every transition stepped, with its largest bone step against the bone's median step.</summary>
        public List<CharacterGates.PopRow> pops = new List<CharacterGates.PopRow>();
        /// <summary>Gate C23: each velocity the trees were driven at, with the worst planted-foot drift.</summary>
        public List<CharacterGates.SlideRow> slides = new List<CharacterGates.SlideRow>();
        public List<string> warnings = new List<string>();
        public List<Timing> timings = new List<Timing>();

        public bool Ok => checks.All(c => c.ok);

        public void Check(string name, bool ok, string detail) => checks.Add(new Check { name = name, ok = ok, detail = detail });

        /// <summary>A numbered gate (references/gates.md, C13 on): PASS or FAIL against a stated threshold, with the
        /// value found. The same row in add, build and gate-unity. proposal: the threshold is a proposal ([P]): add and
        /// build warn on its failure (exit 1 only with --strict); gate-unity fails.</summary>
        public void Gate(string id, string name, bool ok, string value, string threshold, string detail = "", bool proposal = true) =>
            checks.Add(new Check { id = id, name = name, ok = ok, value = value, threshold = threshold, detail = detail, proposal = proposal });

        /// <summary>A gate whose rule is fixed, not a tuned number (an unmapped bone, a missing receiver): its failure
        /// stops add and build too.</summary>
        public void Fixed(string id, string name, bool ok, string value, string threshold, string detail = "") =>
            Gate(id, name, ok, value, threshold, detail, proposal: false);

        /// <summary>Whether a check stops a build: every failed check, except a failed [P] gate unless strict.</summary>
        public static bool Stops(Check c, bool strict) => !c.ok && (strict || !c.proposal);
        public static bool Strict => Environment.GetEnvironmentVariable("FORGE_STRICT") == "1";

        /// <summary>A gate that does not apply here, or cannot be measured: it neither passes nor fails.</summary>
        public void Skip(string id, string name, string why) =>
            checks.Add(new Check { id = id, name = name, ok = true, skipped = true, detail = why });

        public SlotReport Slot(string id) => slots.FirstOrDefault(s => s.id == id);
        public SlotReport Row(Slot s) => string.IsNullOrEmpty(s.variant) ? Slot(s.id) : overrides.FirstOrDefault(r => r.id == s.id && r.variant == s.variant);

        /// <summary>Logs/characters/<Name>.report.json (a build), or <Name>.gates.json (characters.py gate-unity).</summary>
        public void Save(string kind = "report")
        {
            var dir = Path.Combine(ForgeLog.ProjectRoot, "Logs", "characters");
            Directory.CreateDirectory(dir);
            File.WriteAllText(Path.Combine(dir, $"{name}.{kind}.json"), JsonUtility.ToJson(this, true));
        }
    }

    [Serializable]
    public class SlotReport
    {
        public string id = "";
        /// <summary>The override the row belongs to; empty for the spec's own slots.</summary>
        public string variant = "";
        public string wire = "";
        public string clip = "";
        public string source = "";
        public string state = "";
        public float length;
        public float frameRate;
        /// <summary>Measured ground speed in m/s, -1 when the slot is not a locomotion slot.</summary>
        public float speed = -1f;
        /// <summary>How the speed was found: measured (planted foot), declared (the spec), none.</summary>
        public string speedSource = "";
        /// <summary>The blend tree threshold read back from the saved controller, -1 when not in the tree.</summary>
        public float threshold = -1f;
        /// <summary>The body's measured velocity over the ground, m/s in its own axes (x right, y forward), at scale 1:
        /// a strafe child's position in the 2D tree. Mirrored slots have x turned over.</summary>
        public Vector2 velocity;
        /// <summary>The 2D tree position read back from the saved controller.</summary>
        public Vector2 position;
        public bool mirror;
        /// <summary>The child's cycle offset in its tree, so that its left foot lands when the forward clip's does.</summary>
        public float cycleOffset;
        /// <summary>The Animator layer the state is on (0 = base).</summary>
        public int layer;
        /// <summary>How fast the hips leave their place over the clip, m/s: near 0 for an in-place clip.</summary>
        public float travel;
        /// <summary>How far a looping clip's feet and hips are apart between its last and first frame, metres.</summary>
        public float seam;
        /// <summary>Jump start and landing: where in the clip the state starts (0..1), where it leaves (0..1), and how
        /// fast it plays. Found from the hips: a start begins at its push-off, a landing just before its squash.</summary>
        public float offset;
        public float exit = -1f;
        public float stateSpeed = 1f;
        /// <summary>Where a foot lands, 0..1 along the clip, and which foot (0 = the first foot of the rig).</summary>
        public float[] footsteps = Array.Empty<float>();
        public int[] footstepFeet = Array.Empty<int>();
        public int events;
        /// <summary>A turn's root rotation over the clip, degrees, Unity yaw (positive = right).</summary>
        public float turnDegrees;
        /// <summary>Moving loops: how far the Animator's travel turns from straight ahead, degrees (positive = right),
        /// before the build's yaw correction, and the importer's rotation offset that corrects it.</summary>
        public float heading;
        public float rotationOffset;
        /// <summary>Moving loops: how high the planted soles stand above the rest pose's (m), as played through the
        /// Animator, and the importer's height offset that corrects it.</summary>
        public float soleLift = float.NaN;
        public float heightOffset;
        /// <summary>The clip's own foot slide at its own speed (Blender's C9 rule, on this body through the Animator):
        /// the largest drift of a planted ball from the ground's track over one contact, cm on a 1.80 m body.</summary>
        public float ownSlideCm = -1f;
        /// <summary>Events found from the motion (HitStart, Contact, HitEnd, ComboOpen, ComboClose), 0..1 along the clip.</summary>
        public List<ClipEvent> measuredEvents = new List<ClipEvent>();
        public string note = "";
    }

    [Serializable]
    public class MaterialReport
    {
        public string slot = "";
        public string material = "";
        public string shader = "";
        public string rule = "";
        public bool texture;
    }

    [Serializable]
    public class PoseReport
    {
        public string label = "";
        public string state = "";
        public bool reached;
        /// <summary>Mean angle, in degrees, between the bones in this pose and in the model's rest pose.</summary>
        public float fromRest;
        /// <summary>Largest change of that pose across the three frames shown, degrees: above 0 means it moves.</summary>
        public float moves;
        /// <summary>The share of the picture that differs from the rest pose's picture, 0..1, in the frame nearest to it.</summary>
        public float picture;
    }

    [Serializable]
    public class Check
    {
        /// <summary>The gate's number in references/gates.md (C13 ...); empty for a build check.</summary>
        public string id = "";
        public string name = "";
        public bool ok;
        public bool skipped;
        /// <summary>The threshold is a proposal ([P]): its failure is a warning in add and build.</summary>
        public bool proposal;
        /// <summary>The number found, and the limit it is held to.</summary>
        public string value = "";
        public string threshold = "";
        public string detail = "";
    }

    [Serializable]
    public class Timing
    {
        public string phase = "";
        public float seconds;
    }
}
