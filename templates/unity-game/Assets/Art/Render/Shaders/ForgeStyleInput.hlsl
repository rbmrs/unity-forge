// Forge/Style Lit: the material buffer and the helpers every pass shares. One UnityPerMaterial buffer, the same in
// every pass, so the SRP Batcher batches every material of the shader. The property names that URP Lit also has
// (_BaseMap, _BaseColor, _BumpMap, _MetallicGlossMap, _OcclusionMap, _EmissionMap, ...) keep URP Lit's meaning, so a
// material made for URP Lit switches to this shader in place and keeps its textures and colours. The style values
// (FORGE_STYLE_FIELDS) and their helpers are shared with Forge/TreeWind (ForgeStyleCommon.hlsl).
#ifndef FORGE_STYLE_INPUT_INCLUDED
#define FORGE_STYLE_INPUT_INCLUDED

#include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
#include "ForgeStyleFields.hlsl"

TEXTURE2D(_BaseMap);            SAMPLER(sampler_BaseMap);
TEXTURE2D(_BumpMap);            SAMPLER(sampler_BumpMap);
TEXTURE2D(_MetallicGlossMap);   SAMPLER(sampler_MetallicGlossMap);
TEXTURE2D(_OcclusionMap);       SAMPLER(sampler_OcclusionMap);
TEXTURE2D(_EmissionMap);        SAMPLER(sampler_EmissionMap);

CBUFFER_START(UnityPerMaterial)
    float4 _BaseMap_ST;
    half4 _BaseColor;
    half _Cutoff;
    half _BumpScale;
    half _Metallic;
    half _Smoothness;
    half _OcclusionStrength;
    half4 _EmissionColor;
    FORGE_STYLE_FIELDS
CBUFFER_END

#include "ForgeStyleCommon.hlsl"

#endif
