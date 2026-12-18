// Forge/TreeWind: URP lit shader for trees built by forge-models (model_parts leaf cards and bark). A plain FBX tree
// carries no wind data for Wind Zones, so the motion comes from vertex colours baked in Blender:
//   R = sway (0 at the trunk base, growing with height and reach)   G = leaf flutter   B = phase (one per branch or card)
// Sway bends the whole tree in world space along _WindDirection; flutter shakes the leaf cards along their normal.
// Both run in every pass (colour, shadows, depth), so shadows move with the leaves. Alpha clip with _Cutoff for leaf
// cards (_ALPHATEST_ON), two-sided by _Cull. GPU instancing on: terrain trees and many copies batch.
// The material properties use URP Lit's names (_BaseMap, _BaseColor, _MetallicGlossMap, _Smoothness, _Cutoff, _Cull),
// so the forge-models import fills them the same way. Every property sits in one UnityPerMaterial buffer, the same in
// every pass (SRP Batcher). Light: main and additional lights with shadows, lightmaps (a tree placed as a static
// object), Adaptive Probe Volumes or light probes; a Meta pass for the bake; LOD cross-fade in every pass. The colour
// pass is UniversalForwardOnly, so the Deferred renderer draws it forward too (with a DepthNormalsOnly pass for its
// G-buffer normals).
// Render packs (docs/art-styles/render-packs.md): RenderPack.Apply sets the game's style values here as on
// Forge/Style Lit and turns _Styled on; the colour pass then lights with the same code (ForgeStyleLighting.hlsl, in
// Assets/Art/Render/Shaders), the leaf translucency on top. _Styled 0 (no pack, or a realistic pack): URP's PBR.
Shader "Forge/TreeWind"
{
    Properties
    {
        [MainTexture] _BaseMap ("Base Map", 2D) = "white" {}
        [MainColor] _BaseColor ("Base Color", Color) = (1, 1, 1, 1)
        _MetallicGlossMap ("Mask (R metallic, G occlusion, A smoothness)", 2D) = "white" {}
        _Metallic ("Metallic", Range(0, 1)) = 0
        _Smoothness ("Smoothness", Range(0, 1)) = 0.3
        _OcclusionStrength ("Occlusion", Range(0, 1)) = 1
        _Cutoff ("Alpha Cutoff", Range(0, 1)) = 0.5
        [Toggle(_ALPHATEST_ON)] _AlphaClip ("Alpha Clip", Float) = 0
        [Enum(UnityEngine.Rendering.CullMode)] _Cull ("Cull", Float) = 2
        _WindDirection ("Wind Direction (world XZ)", Vector) = (1, 0, 0.3, 0)
        _WindStrength ("Sway (m at the top)", Float) = 0.12
        _WindSpeed ("Sway Speed", Float) = 1.1
        _Flutter ("Leaf Flutter (m)", Float) = 0.035
        _FlutterSpeed ("Flutter Speed", Float) = 6.0
        _Translucency ("Leaf Translucency", Range(0, 1)) = 0.35

        // the render pack's style values (RenderPack.Apply writes them; the meaning: Forge/Style Lit)
        [HideInInspector] _Styled ("Styled", Float) = 0
        [HideInInspector] _UseTexture ("Use Base Map", Float) = 1
        [HideInInspector] _Bands ("Bands", Float) = 0
        [HideInInspector] _BandSoft ("Band Edge Softness", Float) = 0.02
        [HideInInspector] _BandNoise ("Band Edge Noise", Float) = 0
        [HideInInspector] _Wrap ("Wrap", Float) = 0
        [HideInInspector] _ShadowColor ("Shadow Tint", Color) = (1, 1, 1, 1)
        [HideInInspector] _ShadowFloor ("Shadow Floor", Float) = 0.2
        [HideInInspector] _Ambient ("Ambient", Float) = 1
        [HideInInspector] _Spec ("Highlight", Float) = 0
        [HideInInspector] _SpecSize ("Highlight Size", Float) = 0.3
        [HideInInspector] _Rim ("Rim", Float) = 0
        [HideInInspector] _RimWidth ("Rim Width", Float) = 0.3
        [HideInInspector] _RimColor ("Rim Color", Color) = (1, 1, 1, 1)
        [HideInInspector] _RimHard ("Rim Hard Edge", Float) = 0
        [HideInInspector] _Facet ("Facets", Float) = 0
        [HideInInspector] _Unlit ("Unlit", Float) = 0
        [HideInInspector] _TriTone ("Tri-tone", Float) = 0
        [HideInInspector] _Mono ("Mono", Float) = 0
        [HideInInspector] _Key ("Key Colour", Float) = 0
        [HideInInspector] _Snap ("Vertex Snap Rows", Float) = 0
        [HideInInspector] _Affine ("Affine Texture Warp", Float) = 0
        [HideInInspector] _Noise ("Surface Grain", Float) = 0
        [HideInInspector] _NoiseScale ("Grain per Metre", Float) = 8
        [HideInInspector] _Sheen ("Sheen", Float) = 0
        [HideInInspector] _EdgeGlow ("Edge Glow", Float) = 0
        [HideInInspector] _EdgeGlowColor ("Edge Glow Color", Color) = (0, 0.9, 1, 1)
        [HideInInspector] _EmissionBoost ("Emission Boost", Float) = 1
        [HideInInspector] _ForgeSourceColor ("Source Base Color", Color) = (1, 1, 1, 0)
    }

    SubShader
    {
        Tags { "RenderType" = "Opaque" "RenderPipeline" = "UniversalPipeline" "Queue" = "Geometry" "UniversalMaterialType" = "Lit" }
        LOD 300

        HLSLINCLUDE
        #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
        #include "../Render/Shaders/ForgeStyleFields.hlsl"

        TEXTURE2D(_BaseMap);            SAMPLER(sampler_BaseMap);
        TEXTURE2D(_MetallicGlossMap);   SAMPLER(sampler_MetallicGlossMap);

        CBUFFER_START(UnityPerMaterial)
            float4 _BaseMap_ST;
            half4 _BaseColor;
            half _Metallic;
            half _Smoothness;
            half _OcclusionStrength;
            half _Cutoff;
            float4 _WindDirection;
            float _WindStrength;
            float _WindSpeed;
            float _Flutter;
            float _FlutterSpeed;
            half _Translucency;
            FORGE_STYLE_FIELDS
        CBUFFER_END

        #include "../Render/Shaders/ForgeStyleCommon.hlsl"

        // world-space position after the wind; colour: R sway, G flutter, B phase
        float3 WindWorld(float3 positionOS, float3 normalOS, float4 colour)
        {
            float3 pos = TransformObjectToWorld(positionOS);
            float3 origin = TransformObjectToWorld(float3(0, 0, 0));
            float3 dir = normalize(float3(_WindDirection.x, 0, _WindDirection.z) + 1e-5);
            float t = _Time.y * _WindSpeed;
            float phase = colour.b * 6.2831853 + dot(origin.xz, float2(0.13, 0.071));
            // a slow main sway with a gust on top, always mostly downwind
            float sway = (0.65 + 0.35 * sin(t + phase * 0.25)) + 0.25 * sin(t * 2.3 + phase);
            pos += dir * (sway * _WindStrength * colour.r);
            pos.y -= abs(sway) * _WindStrength * colour.r * colour.r * 0.15;      // bending lowers the tips a little
            float3 n = TransformObjectToWorldNormal(normalOS);
            pos += n * (sin(_Time.y * _FlutterSpeed + phase * 7.0) * _Flutter * colour.g);
            return pos;
        }

        half4 BaseColour(float2 uv)
        {
            return ForgeBase(uv);       // the base map (its alpha only, with a pack's texture 0) times _BaseColor, clipped
        }

        // the depth-normals passes: DepthNormals (Forward, Forward+) and DepthNormalsOnly (Deferred's G-buffer normals)
        struct DNAttributes { float4 positionOS : POSITION; float3 normalOS : NORMAL; float2 uv : TEXCOORD0; float4 colour : COLOR; UNITY_VERTEX_INPUT_INSTANCE_ID };
        struct DNVaryings { float4 positionCS : SV_POSITION; float2 uv : TEXCOORD0; float3 normalWS : TEXCOORD1; UNITY_VERTEX_INPUT_INSTANCE_ID };

        DNVaryings DNVert(DNAttributes input)
        {
            DNVaryings o = (DNVaryings)0;
            UNITY_SETUP_INSTANCE_ID(input);
            UNITY_TRANSFER_INSTANCE_ID(input, o);
            o.positionCS = ForgeSnap(TransformWorldToHClip(WindWorld(input.positionOS.xyz, input.normalOS, input.colour)));
            o.normalWS = TransformObjectToWorldNormal(input.normalOS);
            o.uv = TRANSFORM_TEX(input.uv, _BaseMap);
            return o;
        }

        half4 DNFrag(DNVaryings input, bool front : SV_IsFrontFace) : SV_Target
        {
            UNITY_SETUP_INSTANCE_ID(input);
            BaseColour(input.uv);
            ForgeLODFade(input.positionCS);
            return ForgePackNormal(normalize(input.normalWS) * (front ? 1.0 : -1.0));
        }
        ENDHLSL

        Pass
        {
            Name "ForwardLit"
            Tags { "LightMode" = "UniversalForwardOnly" }
            Cull [_Cull]

            HLSLPROGRAM
            #pragma target 3.0
            #pragma vertex Vert
            #pragma fragment Frag
            #pragma shader_feature_local _ALPHATEST_ON
            #pragma multi_compile _ _MAIN_LIGHT_SHADOWS _MAIN_LIGHT_SHADOWS_CASCADE _MAIN_LIGHT_SHADOWS_SCREEN
            #pragma multi_compile _ _ADDITIONAL_LIGHTS_VERTEX _ADDITIONAL_LIGHTS
            #pragma multi_compile_fragment _ _ADDITIONAL_LIGHT_SHADOWS
            #pragma multi_compile_fragment _ _SHADOWS_SOFT _SHADOWS_SOFT_LOW _SHADOWS_SOFT_MEDIUM _SHADOWS_SOFT_HIGH
            #pragma multi_compile_fragment _ _SCREEN_SPACE_OCCLUSION
            #pragma multi_compile _ _CLUSTER_LIGHT_LOOP
            #pragma multi_compile _ LOD_FADE_CROSSFADE
            #pragma multi_compile _ LIGHTMAP_ON
            #pragma multi_compile _ LIGHTMAP_SHADOW_MIXING
            #pragma multi_compile _ SHADOWS_SHADOWMASK
            #pragma multi_compile _ EVALUATE_SH_MIXED EVALUATE_SH_VERTEX
            #pragma multi_compile_fog
            #pragma multi_compile_instancing
            #include_with_pragmas "Packages/com.unity.render-pipelines.universal/ShaderLibrary/ProbeVolumeVariants.hlsl"
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Lighting.hlsl"
            #include "../Render/Shaders/ForgeStyleLighting.hlsl"

            struct Attributes
            {
                float4 positionOS : POSITION;
                float3 normalOS : NORMAL;
                float2 uv : TEXCOORD0;
                float2 staticLightmapUV : TEXCOORD1;
                float4 colour : COLOR;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };

            struct Varyings
            {
                float4 positionCS : SV_POSITION;
                float2 uv : TEXCOORD0;
                float3 positionWS : TEXCOORD1;
                float3 normalWS : TEXCOORD2;
                float fog : TEXCOORD3;
                DECLARE_LIGHTMAP_OR_SH(staticLightmapUV, vertexSH, 4);
                #if defined(USE_APV_PROBE_OCCLUSION)
                    float4 probeOcclusion : TEXCOORD5;
                #endif
                UNITY_VERTEX_INPUT_INSTANCE_ID
                UNITY_VERTEX_OUTPUT_STEREO
            };

            Varyings Vert(Attributes input)
            {
                Varyings o = (Varyings)0;
                UNITY_SETUP_INSTANCE_ID(input);
                UNITY_TRANSFER_INSTANCE_ID(input, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.positionWS = WindWorld(input.positionOS.xyz, input.normalOS, input.colour);
                o.positionCS = ForgeSnap(TransformWorldToHClip(o.positionWS));
                o.normalWS = TransformObjectToWorldNormal(input.normalOS);
                o.uv = TRANSFORM_TEX(input.uv, _BaseMap);
                o.fog = ComputeFogFactor(o.positionCS.z);
                OUTPUT_LIGHTMAP_UV(input.staticLightmapUV, unity_LightmapST, o.staticLightmapUV);
                #if defined(USE_APV_PROBE_OCCLUSION)
                    OUTPUT_SH4(o.positionWS, o.normalWS, GetWorldSpaceNormalizeViewDir(o.positionWS), o.vertexSH, o.probeOcclusion);
                #else
                    float4 unusedOcclusion = 0;
                    OUTPUT_SH4(o.positionWS, o.normalWS, GetWorldSpaceNormalizeViewDir(o.positionWS), o.vertexSH, unusedOcclusion);
                #endif
                return o;
            }

            half4 Frag(Varyings input, bool front : SV_IsFrontFace) : SV_Target
            {
                UNITY_SETUP_INSTANCE_ID(input);
                half4 base = BaseColour(input.uv);
                ForgeLODFade(input.positionCS);
                half4 mask = SAMPLE_TEXTURE2D(_MetallicGlossMap, sampler_MetallicGlossMap, input.uv);
                float3 n = normalize(input.normalWS) * (front ? 1.0 : -1.0);
                float3 v = GetWorldSpaceNormalizeViewDir(input.positionWS);
                FORGE_INPUT_DATA(inputData, input, n, v)

                half3 colour;
                if (_Styled > 0.5)
                {
                    // the render pack's lighting, as on every Forge/Style Lit surface
                    ForgeSurface fs = (ForgeSurface)0;
                    fs.albedo = base.rgb;
                    fs.metallic = mask.r * _Metallic;
                    fs.smooth = mask.a * _Smoothness;
                    fs.occlusion = lerp(1, mask.g, _OcclusionStrength);
                    fs.positionWS = input.positionWS;
                    fs.normalWS = n;
                    fs.viewWS = v;
                    colour = ForgeStyleShade(fs, inputData);
                }
                else
                {
                    SurfaceData s = (SurfaceData)0;
                    s.albedo = base.rgb;
                    s.alpha = 1;
                    s.metallic = mask.r * _Metallic;
                    s.smoothness = mask.a * _Smoothness;
                    s.occlusion = lerp(1, mask.g, _OcclusionStrength);
                    s.specular = half3(0, 0, 0);
                    s.normalTS = half3(0, 0, 1);
                    colour = UniversalFragmentPBR(inputData, s).rgb;
                }
                // light through the leaves: the main light seen from behind a card brightens it a little (a lit,
                // unlit or mono style keeps its own rule: the translucency follows the style's grey and flatness)
                Light sun = GetMainLight(inputData.shadowCoord);
                half back = saturate(dot(-n, sun.direction)) * sun.shadowAttenuation * _Translucency * (1 - mask.r);
                half3 through = base.rgb * sun.color * back * (1 - _Unlit * _Styled);
                if (_Styled > 0.5 && _Mono > 0 && _Key < 0.5) through = lerp(through, Luminance(through).xxx, _Mono);
                colour += through;
                colour = MixFog(colour, input.fog);
                return half4(colour, 1);
            }
            ENDHLSL
        }

        Pass
        {
            Name "ShadowCaster"
            Tags { "LightMode" = "ShadowCaster" }
            ZWrite On
            ZTest LEqual
            ColorMask 0
            Cull [_Cull]

            HLSLPROGRAM
            #pragma target 3.0
            #pragma vertex Vert
            #pragma fragment Frag
            #pragma shader_feature_local _ALPHATEST_ON
            #pragma multi_compile_vertex _ _CASTING_PUNCTUAL_LIGHT_SHADOW
            #pragma multi_compile _ LOD_FADE_CROSSFADE
            #pragma multi_compile_instancing
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Shadows.hlsl"

            float3 _LightDirection;
            float3 _LightPosition;

            struct Attributes { float4 positionOS : POSITION; float3 normalOS : NORMAL; float2 uv : TEXCOORD0; float4 colour : COLOR; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Varyings { float4 positionCS : SV_POSITION; float2 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };

            Varyings Vert(Attributes input)
            {
                Varyings o = (Varyings)0;
                UNITY_SETUP_INSTANCE_ID(input);
                UNITY_TRANSFER_INSTANCE_ID(input, o);
                float3 positionWS = WindWorld(input.positionOS.xyz, input.normalOS, input.colour);
                float3 normalWS = TransformObjectToWorldNormal(input.normalOS);
                #if _CASTING_PUNCTUAL_LIGHT_SHADOW
                    float3 lightDirectionWS = normalize(_LightPosition - positionWS);
                #else
                    float3 lightDirectionWS = _LightDirection;
                #endif
                o.positionCS = ApplyShadowClamping(TransformWorldToHClip(ApplyShadowBias(positionWS, normalWS, lightDirectionWS)));
                o.uv = TRANSFORM_TEX(input.uv, _BaseMap);
                return o;
            }

            half4 Frag(Varyings input) : SV_Target
            {
                UNITY_SETUP_INSTANCE_ID(input);
                BaseColour(input.uv);
                ForgeLODFade(input.positionCS);
                return 0;
            }
            ENDHLSL
        }

        Pass
        {
            Name "DepthOnly"
            Tags { "LightMode" = "DepthOnly" }
            ZWrite On
            ColorMask R
            Cull [_Cull]

            HLSLPROGRAM
            #pragma target 3.0
            #pragma vertex Vert
            #pragma fragment Frag
            #pragma shader_feature_local _ALPHATEST_ON
            #pragma multi_compile _ LOD_FADE_CROSSFADE
            #pragma multi_compile_instancing

            struct Attributes { float4 positionOS : POSITION; float3 normalOS : NORMAL; float2 uv : TEXCOORD0; float4 colour : COLOR; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Varyings { float4 positionCS : SV_POSITION; float2 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };

            Varyings Vert(Attributes input)
            {
                Varyings o = (Varyings)0;
                UNITY_SETUP_INSTANCE_ID(input);
                UNITY_TRANSFER_INSTANCE_ID(input, o);
                o.positionCS = ForgeSnap(TransformWorldToHClip(WindWorld(input.positionOS.xyz, input.normalOS, input.colour)));
                o.uv = TRANSFORM_TEX(input.uv, _BaseMap);
                return o;
            }

            half4 Frag(Varyings input) : SV_Target
            {
                UNITY_SETUP_INSTANCE_ID(input);
                BaseColour(input.uv);
                ForgeLODFade(input.positionCS);
                return input.positionCS.z;
            }
            ENDHLSL
        }

        Pass
        {
            Name "DepthNormals"
            Tags { "LightMode" = "DepthNormals" }
            ZWrite On
            Cull [_Cull]

            HLSLPROGRAM
            #pragma target 3.0
            #pragma vertex DNVert
            #pragma fragment DNFrag
            #pragma shader_feature_local _ALPHATEST_ON
            #pragma multi_compile _ LOD_FADE_CROSSFADE
            #pragma multi_compile_instancing
            ENDHLSL
        }

        Pass
        {
            Name "DepthNormalsOnly"
            Tags { "LightMode" = "DepthNormalsOnly" }
            ZWrite On
            Cull [_Cull]

            HLSLPROGRAM
            #pragma target 3.0
            #pragma vertex DNVert
            #pragma fragment DNFrag
            #pragma shader_feature_local _ALPHATEST_ON
            #pragma multi_compile_fragment _ _GBUFFER_NORMALS_OCT
            #pragma multi_compile _ LOD_FADE_CROSSFADE
            #pragma multi_compile_instancing
            ENDHLSL
        }

        Pass
        {
            Name "Meta"
            Tags { "LightMode" = "Meta" }
            Cull Off

            HLSLPROGRAM
            #pragma target 3.0
            #pragma vertex Vert
            #pragma fragment Frag
            #pragma shader_feature_local _ALPHATEST_ON
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/MetaInput.hlsl"

            struct Attributes { float4 positionOS : POSITION; float2 uv : TEXCOORD0; float2 uv1 : TEXCOORD1; float2 uv2 : TEXCOORD2; };
            struct Varyings { float4 positionCS : SV_POSITION; float2 uv : TEXCOORD0; };

            Varyings Vert(Attributes input)
            {
                Varyings o = (Varyings)0;
                o.positionCS = UnityMetaVertexPosition(input.positionOS.xyz, input.uv1, input.uv2);
                o.uv = TRANSFORM_TEX(input.uv, _BaseMap);
                return o;
            }

            half4 Frag(Varyings input) : SV_Target
            {
                UnityMetaInput m = (UnityMetaInput)0;
                m.Albedo = BaseColour(input.uv).rgb;
                m.Emission = 0;
                return UnityMetaFragment(m);
            }
            ENDHLSL
        }
    }
    FallBack "Hidden/Universal Render Pipeline/FallbackError"
}
