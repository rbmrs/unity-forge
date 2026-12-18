// The render packs' shared surface code (docs/art-styles/render-packs.md), used by Forge/Style Lit and Forge/TreeWind.
// Include ForgeStyleFields.hlsl first and put FORGE_STYLE_FIELDS (the style values) inside the shader's own
// UnityPerMaterial buffer (one buffer, the same in every pass, so the SRP Batcher keeps batching; the shader's
// Properties block names them too); include this file after the buffer for the helpers below (noise, vertex snap,
// affine UVs, the base colour, LOD cross-fade, the packed normal of the depth-normals passes).
// The helpers expect _BaseMap (with sampler_BaseMap), _BaseColor and _Cutoff declared by the shader.

#ifndef FORGE_STYLE_COMMON_INCLUDED
#define FORGE_STYLE_COMMON_INCLUDED

#if defined(LOD_FADE_CROSSFADE)
    #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/LODCrossFade.hlsl"
#endif

// --- noise --------------------------------------------------------------------------------------------------------------

float ForgeHash31(float3 p)
{
    p = frac(p * 0.1031);
    p += dot(p, p.zyx + 31.32);
    return frac((p.x + p.y) * p.z);
}

// smooth 3D value noise in 0..1
float ForgeNoise3(float3 p)
{
    float3 i = floor(p);
    float3 f = frac(p);
    float3 u = f * f * (3.0 - 2.0 * f);
    float n000 = ForgeHash31(i);
    float n100 = ForgeHash31(i + float3(1, 0, 0));
    float n010 = ForgeHash31(i + float3(0, 1, 0));
    float n110 = ForgeHash31(i + float3(1, 1, 0));
    float n001 = ForgeHash31(i + float3(0, 0, 1));
    float n101 = ForgeHash31(i + float3(1, 0, 1));
    float n011 = ForgeHash31(i + float3(0, 1, 1));
    float n111 = ForgeHash31(i + float3(1, 1, 1));
    return lerp(lerp(lerp(n000, n100, u.x), lerp(n010, n110, u.x), u.y),
                lerp(lerp(n001, n101, u.x), lerp(n011, n111, u.x), u.y), u.z);
}

// two octaves: fine grain over a broad wobble
float ForgeGrain(float3 p)
{
    return ForgeNoise3(p) * 0.65 + ForgeNoise3(p * 2.7 + 17.0) * 0.35;
}

// --- vertex -------------------------------------------------------------------------------------------------------------

// PS1-style wobble: the clip-space position snapped to a grid of _Snap rows (and as many columns as the aspect gives)
float4 ForgeSnap(float4 positionCS)
{
    if (_Snap > 0.5)
    {
        float2 grid = float2(_Snap * _ScreenParams.x / max(_ScreenParams.y, 1.0), _Snap) * 0.5;
        float w = max(positionCS.w, 1e-4);
        positionCS.xy = round(positionCS.xy / w * grid) / grid * w;
    }
    return positionCS;
}

// the affine (unperspective) UV: interpolate float3(uv * w, w) with noperspective, then ForgeUV in the fragment.
// Every pass that samples the base map uses it, so the depth prepass clips the same texels as the colour pass.
float3 ForgeAffineUV(float2 uv, float4 positionCS)
{
    return float3(uv * positionCS.w, positionCS.w);
}

float2 ForgeUV(float2 uv, float3 uvAffine)
{
    return _Affine > 0 ? lerp(uv, uvAffine.xy / max(uvAffine.z, 1e-4), _Affine) : uv;
}

// --- fragment -----------------------------------------------------------------------------------------------------------

// the base colour: the base map (or none, _UseTexture 0: its alpha still clips) times _BaseColor, alpha-clipped
half4 ForgeBase(float2 uv)
{
    half4 tex = SAMPLE_TEXTURE2D(_BaseMap, sampler_BaseMap, uv);
    half4 c = lerp(half4(1, 1, 1, tex.a), tex, _UseTexture) * _BaseColor;
    #if defined(_ALPHATEST_ON)
        clip(c.a - _Cutoff);
    #endif
    return c;
}

void ForgeLODFade(float4 positionCS)
{
    #if defined(LOD_FADE_CROSSFADE)
        LODFadeCrossFade(positionCS);
    #endif
}

// a world normal as the depth-normals passes write it: plain, or octahedral in 888 when the Deferred renderer keeps
// accurate G-buffer normals (_GBUFFER_NORMALS_OCT, the DepthNormalsOnly pass)
half4 ForgePackNormal(float3 normalWS)
{
    #if defined(_GBUFFER_NORMALS_OCT)
        float2 oct = PackNormalOctQuadEncode(normalize(normalWS));
        return half4(PackFloat2To888(saturate(oct * 0.5 + 0.5)), 0.0);
    #else
        return half4(NormalizeNormalPerPixel(normalWS), 0.0);
    #endif
}

#endif
