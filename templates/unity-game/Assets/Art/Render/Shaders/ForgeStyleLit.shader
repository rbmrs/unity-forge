// Forge/Style Lit: the surface shader of the render packs (docs/art-styles/render-packs.md). One shader for every
// family, driven by material values rather than keywords, so a player build compiles every family's code once:
//   bands (toon, ink, painterly), wrap and shadow tint (stylised, craft), facets and tri-tone (flat), vertex snap and
//   affine textures (PS1), mono with a key colour (noir), surface grain and sheen (clay, felt, paper), edge glow (neon).
// The URP Lit property names keep URP Lit's meaning (RenderPack.Apply swaps a URP Lit material to this shader in place).
// The lighting is ForgeStyleLighting.hlsl, shared with Forge/TreeWind.
// Passes: UniversalForwardOnly (main light with shadows, additional lights, the Forward+ cluster loop, lightmaps or
// probes, fog), ShadowCaster, DepthOnly, DepthNormals (Forward and Forward+: the normals the style pass outlines read),
// DepthNormalsOnly (Deferred: this forward-only material's normals in the G-buffer, octahedral when the renderer keeps
// accurate G-buffer normals) and Meta. Forward, Forward+ and Deferred all draw it (Deferred draws it forward). LOD
// cross-fade in every pass but Meta. Every property sits in one UnityPerMaterial buffer (SRP Batcher). Opaque and
// alpha-clipped surfaces only.
Shader "Forge/Style Lit"
{
    Properties
    {
        [MainTexture] _BaseMap ("Base Map", 2D) = "white" {}
        [MainColor] _BaseColor ("Base Color", Color) = (1, 1, 1, 1)
        _Cutoff ("Alpha Cutoff", Range(0, 1)) = 0.5
        [Toggle(_ALPHATEST_ON)] _AlphaClip ("Alpha Clip", Float) = 0
        [Enum(UnityEngine.Rendering.CullMode)] _Cull ("Cull", Float) = 2
        [Normal] _BumpMap ("Normal Map", 2D) = "bump" {}
        _BumpScale ("Normal Scale", Float) = 1
        _MetallicGlossMap ("Mask (R metallic, A smoothness)", 2D) = "white" {}
        _Metallic ("Metallic", Range(0, 1)) = 0
        _Smoothness ("Smoothness", Range(0, 1)) = 0.3
        _OcclusionMap ("Occlusion (G)", 2D) = "white" {}
        _OcclusionStrength ("Occlusion", Range(0, 1)) = 1
        _EmissionMap ("Emission Map", 2D) = "white" {}
        [HDR] _EmissionColor ("Emission", Color) = (0, 0, 0, 1)

        [Header(Style)]
        _UseTexture ("Use Base Map", Range(0, 1)) = 1
        _Bands ("Bands (0 smooth)", Range(0, 8)) = 0
        _BandSoft ("Band Edge Softness", Range(0, 0.5)) = 0.02
        _BandNoise ("Band Edge Noise", Range(0, 0.5)) = 0
        _Wrap ("Wrap", Range(0, 1)) = 0
        _ShadowColor ("Shadow Tint", Color) = (1, 1, 1, 1)
        _ShadowFloor ("Shadow Floor", Range(0, 1)) = 0.2
        _Ambient ("Ambient", Range(0, 2)) = 1
        _Spec ("Highlight", Range(0, 2)) = 0
        _SpecSize ("Highlight Size", Range(0, 1)) = 0.3
        _Rim ("Rim", Range(0, 2)) = 0
        _RimWidth ("Rim Width", Range(0, 1)) = 0.3
        _RimColor ("Rim Color", Color) = (1, 1, 1, 1)
        _RimHard ("Rim Hard Edge", Range(0, 1)) = 0
        _Facet ("Facets", Range(0, 1)) = 0
        _Unlit ("Unlit", Range(0, 1)) = 0
        _TriTone ("Tri-tone", Range(0, 1)) = 0
        _Mono ("Mono", Range(0, 1)) = 0
        _Key ("Key Colour (stays in colour)", Range(0, 1)) = 0
        _Snap ("Vertex Snap Rows (0 off)", Float) = 0
        _Affine ("Affine Texture Warp", Range(0, 1)) = 0
        _Noise ("Surface Grain", Range(0, 1)) = 0
        _NoiseScale ("Grain per Metre", Float) = 8
        _Sheen ("Sheen", Range(0, 2)) = 0
        _EdgeGlow ("Edge Glow", Range(0, 8)) = 0
        [HDR] _EdgeGlowColor ("Edge Glow Color", Color) = (0, 0.9, 1, 1)
        _EmissionBoost ("Emission Boost", Range(0, 16)) = 1
        [HideInInspector] _Styled ("Styled", Float) = 1
        // the colour the material had before RenderPack.Apply first changed it (palette snap, base-map mean), so every
        // later Apply starts from it: alpha 0 = not recorded yet
        [HideInInspector] _ForgeSourceColor ("Source Base Color", Color) = (1, 1, 1, 0)
    }

    SubShader
    {
        Tags { "RenderType" = "Opaque" "RenderPipeline" = "UniversalPipeline" "Queue" = "Geometry" "UniversalMaterialType" = "Lit" }
        LOD 300

        HLSLINCLUDE
        #include "ForgeStyleInput.hlsl"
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
            #pragma shader_feature_local _NORMALMAP
            #pragma shader_feature_local_fragment _METALLICSPECGLOSSMAP
            #pragma shader_feature_local_fragment _OCCLUSIONMAP
            #pragma multi_compile _ _MAIN_LIGHT_SHADOWS _MAIN_LIGHT_SHADOWS_CASCADE _MAIN_LIGHT_SHADOWS_SCREEN
            #pragma multi_compile _ _ADDITIONAL_LIGHTS
            #pragma multi_compile_fragment _ _ADDITIONAL_LIGHT_SHADOWS
            #pragma multi_compile_fragment _ _SHADOWS_SOFT _SHADOWS_SOFT_LOW _SHADOWS_SOFT_MEDIUM _SHADOWS_SOFT_HIGH
            #pragma multi_compile_fragment _ _REFLECTION_PROBE_BLENDING
            #pragma multi_compile_fragment _ _REFLECTION_PROBE_BOX_PROJECTION
            #pragma multi_compile_fragment _ _SCREEN_SPACE_OCCLUSION
            #pragma multi_compile _ _CLUSTER_LIGHT_LOOP
            #pragma multi_compile _ LIGHTMAP_ON
            #pragma multi_compile _ LIGHTMAP_SHADOW_MIXING
            #pragma multi_compile _ SHADOWS_SHADOWMASK
            #pragma multi_compile _ EVALUATE_SH_MIXED EVALUATE_SH_VERTEX
            #pragma multi_compile _ LOD_FADE_CROSSFADE
            #pragma multi_compile_fog
            #pragma multi_compile_instancing
            #include_with_pragmas "Packages/com.unity.render-pipelines.universal/ShaderLibrary/ProbeVolumeVariants.hlsl"
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Lighting.hlsl"
            #include "ForgeStyleLighting.hlsl"

            struct Attributes
            {
                float4 positionOS : POSITION;
                float3 normalOS : NORMAL;
                float4 tangentOS : TANGENT;
                float2 uv : TEXCOORD0;
                float2 staticLightmapUV : TEXCOORD1;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };

            struct Varyings
            {
                float4 positionCS : SV_POSITION;
                float2 uv : TEXCOORD0;
                noperspective float3 uvAffine : TEXCOORD1;
                float3 positionWS : TEXCOORD2;
                float3 normalWS : TEXCOORD3;
                float4 tangentWS : TEXCOORD4;
                float fog : TEXCOORD5;
                DECLARE_LIGHTMAP_OR_SH(staticLightmapUV, vertexSH, 6);
                #if defined(USE_APV_PROBE_OCCLUSION)
                    float4 probeOcclusion : TEXCOORD7;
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
                o.positionWS = TransformObjectToWorld(input.positionOS.xyz);
                o.positionCS = ForgeSnap(TransformWorldToHClip(o.positionWS));
                o.normalWS = TransformObjectToWorldNormal(input.normalOS);
                o.tangentWS = float4(TransformObjectToWorldDir(input.tangentOS.xyz), input.tangentOS.w * GetOddNegativeScale());
                o.uv = TRANSFORM_TEX(input.uv, _BaseMap);
                o.uvAffine = ForgeAffineUV(o.uv, o.positionCS);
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
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(input);
                float2 uv = ForgeUV(input.uv, input.uvAffine);
                half4 base = ForgeBase(uv);
                ForgeLODFade(input.positionCS);
                float3 v = GetWorldSpaceNormalizeViewDir(input.positionWS);

                // normal: per triangle (facets), else the vertex normal with the normal map
                float3 n = normalize(input.normalWS) * (front ? 1.0 : -1.0);
                if (_Facet > 0.5)
                {
                    n = normalize(cross(ddy(input.positionWS), ddx(input.positionWS)));
                    if (dot(n, v) < 0) n = -n;
                }
                #if defined(_NORMALMAP)
                else
                {
                    half3 nts = UnpackNormalScale(SAMPLE_TEXTURE2D(_BumpMap, sampler_BumpMap, uv), _BumpScale);
                    float3 t = normalize(input.tangentWS.xyz);
                    float3 b = cross(n, t) * input.tangentWS.w;
                    n = normalize(mul(nts, float3x3(t, b, n)));
                }
                #endif

                ForgeSurface s = (ForgeSurface)0;
                s.albedo = base.rgb;
                #if defined(_METALLICSPECGLOSSMAP)
                    half4 mask = SAMPLE_TEXTURE2D(_MetallicGlossMap, sampler_MetallicGlossMap, uv);
                    s.metallic = mask.r;
                    s.smooth = mask.a * _Smoothness;
                #else
                    s.metallic = _Metallic;
                    s.smooth = _Smoothness;
                #endif
                s.occlusion = 1;
                #if defined(_OCCLUSIONMAP)
                    s.occlusion = lerp(1, SAMPLE_TEXTURE2D(_OcclusionMap, sampler_OcclusionMap, uv).g, _OcclusionStrength);
                #endif
                s.emission = SAMPLE_TEXTURE2D(_EmissionMap, sampler_EmissionMap, uv).rgb * _EmissionColor.rgb;
                s.positionWS = input.positionWS;
                s.normalWS = n;
                s.viewWS = v;

                FORGE_INPUT_DATA(inputData, input, n, v)
                half3 colour = ForgeStyleShade(s, inputData);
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

            struct Attributes { float4 positionOS : POSITION; float3 normalOS : NORMAL; float2 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Varyings { float4 positionCS : SV_POSITION; float2 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };

            Varyings Vert(Attributes input)
            {
                Varyings o = (Varyings)0;
                UNITY_SETUP_INSTANCE_ID(input);
                UNITY_TRANSFER_INSTANCE_ID(input, o);
                float3 positionWS = TransformObjectToWorld(input.positionOS.xyz);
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
                ForgeBase(input.uv);            // the light's view: perspective UVs (the affine warp is a camera effect)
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

            struct Attributes { float4 positionOS : POSITION; float2 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Varyings { float4 positionCS : SV_POSITION; float2 uv : TEXCOORD0; noperspective float3 uvAffine : TEXCOORD1; UNITY_VERTEX_INPUT_INSTANCE_ID };

            Varyings Vert(Attributes input)
            {
                Varyings o = (Varyings)0;
                UNITY_SETUP_INSTANCE_ID(input);
                UNITY_TRANSFER_INSTANCE_ID(input, o);
                o.positionCS = ForgeSnap(TransformObjectToHClip(input.positionOS.xyz));
                o.uv = TRANSFORM_TEX(input.uv, _BaseMap);
                o.uvAffine = ForgeAffineUV(o.uv, o.positionCS);
                return o;
            }

            half4 Frag(Varyings input) : SV_Target
            {
                UNITY_SETUP_INSTANCE_ID(input);
                ForgeBase(ForgeUV(input.uv, input.uvAffine));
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
            #pragma vertex Vert
            #pragma fragment Frag
            #pragma shader_feature_local _ALPHATEST_ON
            #pragma shader_feature_local _NORMALMAP
            #pragma multi_compile _ LOD_FADE_CROSSFADE
            #pragma multi_compile_instancing
            #include "ForgeStyleDepthNormals.hlsl"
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
            #pragma vertex Vert
            #pragma fragment Frag
            #pragma shader_feature_local _ALPHATEST_ON
            #pragma shader_feature_local _NORMALMAP
            #pragma multi_compile_fragment _ _GBUFFER_NORMALS_OCT
            #pragma multi_compile _ LOD_FADE_CROSSFADE
            #pragma multi_compile_instancing
            #include "ForgeStyleDepthNormals.hlsl"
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
                m.Albedo = ForgeBase(input.uv).rgb;
                m.Emission = SAMPLE_TEXTURE2D(_EmissionMap, sampler_EmissionMap, input.uv).rgb * _EmissionColor.rgb * _EmissionBoost;
                return UnityMetaFragment(m);
            }
            ENDHLSL
        }
    }
    FallBack "Hidden/Universal Render Pipeline/FallbackError"
}
