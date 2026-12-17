// Import settings for everything under Assets/Art/Models (forge-models skill), set as each file is imported, so
// the first import is already right:
//   FBX      1 m file scale, normals imported (weighted normals survive), MikkTSpace tangents, no animation,
//            cameras or lights, no auto collider, lightmap UVs when the sidecar asks.
//   T_*.png  by map: _BaseMap sRGB, _Normal a normal map, _Mask linear (R metallic, G occlusion, A smoothness),
//            _Emission sRGB; mipmaps, filter and largest size from the material sidecar; per platform BC7 / BC5 on
//            desktop and ASTC 6x6 / 4x4 at the mobile size on Android. A palette texture stays uncompressed.
//   HDRI_*   by the sky sidecar's shader: Skybox/Cubemap (default) a cubemap from the latitude-longitude image, with
//            glossy-reflection mips (sky and reflection source in one asset); Skybox/Panoramic the 2D image as it is.
//            HDR formats per platform (BC6H, ASTC HDR 6x6) and a smaller size on Android.
// Each file depends on its sidecar: a changed filter, size or lightmap setting there re-imports it.
using System.IO;
using UnityEditor;
using UnityEngine;

namespace __PROJECT__.EditorTools.Models
{
    public class ModelPostprocessor : AssetPostprocessor
    {
        public override uint GetVersion() => 8;

        void OnPreprocessModel()
        {
            if (!assetPath.StartsWith(ModelSidecars.Root + "/")) return;
            var m = (ModelImporter)assetImporter;
            var sidecar = Path.ChangeExtension(assetPath, null) + ".model.json";
            context.DependsOnSourceAsset(sidecar);
            var side = ModelSidecars.Load<ModelSidecar>(sidecar);
            m.globalScale = 1f;
            m.useFileScale = true;
            // an assembly keeps its hierarchy: the axis conversion is baked into meshes and node positions, so the root
            // carries no -90 degree X rotation and every part's local rotation stays 0 (gate M1)
            var hierarchy = side != null && side.hierarchy;
            m.bakeAxisConversion = hierarchy;
            m.preserveHierarchy = hierarchy;
            m.importNormals = ModelImporterNormals.Import;
            m.importTangents = ModelImporterTangents.CalculateMikk;
            m.importBlendShapes = false;
            m.importVisibility = false;
            m.importCameras = false;
            m.importLights = false;
            m.animationType = ModelImporterAnimationType.None;
            m.importAnimation = false;
            m.meshCompression = ModelImporterMeshCompression.Off;
            m.isReadable = false;
            m.addCollider = false;
            m.weldVertices = true;
            m.materialImportMode = ModelImporterMaterialImportMode.ImportViaMaterialDescription;
            m.materialLocation = ModelImporterMaterialLocation.InPrefab;
            m.generateSecondaryUV = side != null && side.lightmap_uv == "generate";
        }

        void OnPreprocessTexture()
        {
            if (!assetPath.StartsWith(ModelSidecars.Root + "/")) return;
            var sidecar = ModelSidecars.ForTexture(assetPath);
            if (sidecar == null) return;
            context.DependsOnSourceAsset(sidecar);
            var side = ModelSidecars.Load<MaterialSidecar>(sidecar);
            if (side == null) return;
            var t = (TextureImporter)assetImporter;
            var file = Path.GetFileNameWithoutExtension(assetPath);
            if (side.kind == "sky")
            {
                var cube = side.shader != "Skybox/Panoramic";
                var s = new TextureImporterSettings();
                t.ReadTextureSettings(s);
                s.textureType = TextureImporterType.Default;
                s.textureShape = cube ? TextureImporterShape.TextureCube : TextureImporterShape.Texture2D;
                if (cube)
                {
                    s.generateCubemap = TextureImporterGenerateCubemap.Cylindrical;
                    s.cubemapConvolution = TextureImporterCubemapConvolution.Specular;
                    s.seamlessCubemap = true;
                }
                s.mipmapEnabled = true;
                s.sRGBTexture = false;
                s.wrapMode = TextureWrapMode.Repeat;
                t.SetTextureSettings(s);
                var div = cube ? 2 : 1;                                         // a cube's size is per face
                t.maxTextureSize = Mathf.Max(256, side.max_px_pc / div);
                // HDR formats named: an overridden "Automatic" picks an LDR one and clips the sky's light
                Platform(t, "Standalone", Mathf.Max(256, side.max_px_pc / div), TextureImporterFormat.BC6H);
                Platform(t, "Android", Mathf.Max(128, side.max_px_mobile / div), TextureImporterFormat.ASTC_HDR_6x6);
                return;
            }

            var normal = file.EndsWith("_Normal");
            var mask = file.EndsWith("_Mask");
            var palette = side.kind == "palette";
            t.textureType = normal ? TextureImporterType.NormalMap : TextureImporterType.Default;
            t.textureShape = TextureImporterShape.Texture2D;
            if (!normal) t.sRGBTexture = !mask;
            var alpha = mask || (file.EndsWith("_BaseMap") && (side.alpha_clip || side.surface == "transparent"));
            t.alphaSource = alpha ? TextureImporterAlphaSource.FromInput : TextureImporterAlphaSource.None;
            t.alphaIsTransparency = alpha && !mask;
            t.mipmapEnabled = side.mipmaps;
            // leaf cards: each mip keeps the share of texels over the cutoff, or canopies thin out with distance
            var coverage = file.EndsWith("_BaseMap") && side.alpha_clip && side.mipmaps;
            t.mipMapsPreserveCoverage = coverage;
            if (coverage) t.alphaTestReferenceValue = side.cutoff;
            t.streamingMipmaps = side.mipmaps && !palette;
            t.filterMode = side.filter == "point" ? FilterMode.Point : side.filter == "bilinear" ? FilterMode.Bilinear : FilterMode.Trilinear;
            t.anisoLevel = Mathf.Max(1, side.aniso);
            t.wrapMode = palette ? TextureWrapMode.Clamp : TextureWrapMode.Repeat;
            t.npotScale = TextureImporterNPOTScale.None;
            t.maxTextureSize = Mathf.Max(32, side.max_px_pc);
            t.textureCompression = palette ? TextureImporterCompression.Uncompressed : TextureImporterCompression.CompressedHQ;

            Platform(t, "Standalone", side.max_px_pc, palette ? TextureImporterFormat.RGBA32 : normal ? TextureImporterFormat.BC5 : TextureImporterFormat.BC7);
            Platform(t, "Android", side.max_px_mobile, palette ? TextureImporterFormat.RGBA32 : normal ? TextureImporterFormat.ASTC_4x4 : TextureImporterFormat.ASTC_6x6);
        }

        static void Platform(TextureImporter t, string name, int maxSize, TextureImporterFormat format)
        {
            var p = t.GetPlatformTextureSettings(name);
            p.overridden = true;
            p.maxTextureSize = Mathf.Max(32, maxSize);
            p.format = format;
            t.SetPlatformTextureSettings(p);
        }
    }
}
