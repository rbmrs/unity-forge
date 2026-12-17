// The sidecar files tools/models.py and its Blender scripts write beside every asset under Assets/Art/Models/<Kit>/
// (forge-models skill): SM_<Kit>_<Name>.model.json for an FBX, M_<Kit>_<Name>.material.json for a PNG set,
// Sky_<Kit>_<Name>.material.json for an HDRI. They say what the files are; ModelPostprocessor and ModelImport read
// them and never guess. Field names are the JSON keys.
using System;
using System.IO;
using UnityEngine;

namespace __PROJECT__.EditorTools.Models
{
    [Serializable]
    public class MaterialSidecar
    {
        public string schema, name, kit, kind, shader;          // kind: unique | tiling | palette | trim | sky
        public string base_map, normal_map, mask_map, emission_map;
        public float[] base_color;
        public float metallic, smoothness = 0.5f, bump_scale = 1f, occlusion = 1f;
        public float[] emission_color;
        public float emission_intensity = 1f;
        public bool alpha_clip;
        public float cutoff = 0.5f;
        public bool double_sided;
        public float[] tiling;
        public int size_px, max_px_pc = 2048, max_px_mobile = 1024;
        public string filter = "trilinear";
        public bool mipmaps = true;
        public int aniso = 1;
        public string[] float_names;                           // the style profile's material override table
        public float[] float_values;
        public string[] color_names;
        public string[] color_values;                          // "r g b a" each
        public float exposure = 1f, rotation;                  // sky
        public string style_hash;
        public string surface;                                 // "transparent" for glass; otherwise opaque
        public bool preserve_coverage;                         // leaf cards: mip levels keep the alpha-tested coverage
    }

    [Serializable]
    public class ModelLod
    {
        public string @object;
        public int tris;
        public float screen;                                   // LOD Group: the screen height under which the next level shows
    }

    [Serializable]
    public class ModelCollider
    {
        public string @object;
        public string type;                                    // box | capsule | convex | mesh
        public int tris;
    }

    [Serializable]
    public class ModelSlot
    {
        public string slot, material, kind;
        public int size_px;
    }

    [Serializable]
    public class ModelSidecar
    {
        public string schema, name, kit, @class, mode, platform, fbx, prefab, pivot, uv, lightmap_uv;
        public bool @static;
        public ModelLod[] lods;
        public ModelCollider[] colliders;
        public ModelSlot[] materials;
        public string[] lod_materials;
        public int tris_lod0;
        public float[] dims_m;                                 // Blender axes: x, y (depth), z (up)
        public string style_hash;
        // assets with moving parts (model_parts.Assembly): the FBX keeps its object hierarchy
        public string assembly;                                // prop | door | building | vehicle; empty for one-piece assets
        public string root;                                    // the root node, SM_<Asset>
        public bool hierarchy;
        public ModelPart[] parts;
        public ModelSocket[] sockets;
        public VehicleSpec vehicle;
        public int material_budget = 3;
    }

    [Serializable]
    public class PartLod
    {
        public string @object;
        public int level, tris;
    }

    /// <summary>One part of an assembly. Positions and axes are in Blender's asset space (x, y, z up).</summary>
    [Serializable]
    public class ModelPart
    {
        public string name, node, role, parent, material;      // role: shell | interior | hinge | wheel | glass | lights | part
        public float[] pivot, axis;
        public PartLod[] lods;
        public int until;                                      // the last LOD level that shows it
        public ModelCollider[] colliders;
        public bool @static, cast_shadows = true;
        public float open, closed, duration = 0.6f, event_at = 0.6f;
        public int sign;
        public float[] open_dir, towards;                      // where the part's centre goes when it opens (Blender space)
        public float radius;
        public bool steer, drive;
    }

    [Serializable]
    public class ModelSocket
    {
        public string name, node, parent;
        public float[] pos;
    }

    [Serializable]
    public class VehicleSpec
    {
        public float mass = 800f, motor_torque = 450f, brake_torque = 1500f, max_steer = 30f;
        public float suspension = 0.2f, spring = 25000f, damper = 2500f, wheel_mass = 20f, max_speed_kmh = 70f;
    }

    public static class ModelSidecars
    {
        public const string Root = "Assets/Art/Models";

        /// <summary>Blender asset space (x, y, z up; front -Y) to Unity (x right, y up, z forward), as the FBX import with
        /// bakeAxisConversion reads it: (x, y, z) -> (-x, z, -y). ModelImport checks it on every part it builds.</summary>
        public static Vector3 FromBlender(float[] v) => v == null || v.Length < 3 ? Vector3.zero : new Vector3(-v[0], v[2], -v[1]);

        public static T Load<T>(string path) where T : class
        {
            try
            {
                return File.Exists(path) ? JsonUtility.FromJson<T>(File.ReadAllText(path)) : null;
            }
            catch (Exception e)
            {
                Debug.LogError($"[forge] model.sidecar {path} FAILED error={e.Message}");
                return null;
            }
        }

        /// <summary>The material sidecar a texture belongs to: T_<Kit>_<Name>_<Map>.png -> M_<Kit>_<Name>.material.json,
        /// HDRI_<Kit>_<Name>.hdr -> Sky_<Kit>_<Name>.material.json, in the texture's own folder.</summary>
        public static string ForTexture(string texturePath)
        {
            var folder = Path.GetDirectoryName(texturePath).Replace('\\', '/');
            var file = Path.GetFileNameWithoutExtension(texturePath);
            if (file.StartsWith("HDRI_")) return $"{folder}/Sky_{file.Substring(5)}.material.json";
            if (!file.StartsWith("T_")) return null;
            var cut = file.LastIndexOf('_');
            return cut > 2 ? $"{folder}/M_{file.Substring(2, cut - 2)}.material.json" : null;
        }
    }
}
