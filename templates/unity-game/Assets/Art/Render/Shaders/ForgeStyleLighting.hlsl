// The render packs' lighting (docs/art-styles/render-packs.md): one function for every family, driven by the style
// values (FORGE_STYLE_FIELDS, ForgeStyleCommon.hlsl), shared by Forge/Style Lit and Forge/TreeWind:
//   bands (toon, ink, painterly), wrap and shadow tint (stylised, craft), tri-tone (flat), mono with a key colour
//   (noir), surface grain and sheen (clay, felt, paper), highlights, rim and edge glow (neon).
// Include after Lighting.hlsl and ForgeStyleCommon.hlsl. The light loop uses URP's own
// macros, which name the InputData `inputData`: main light with shadows, additional lights (the Forward+ cluster loop
// with its directional lights first, else the per-object list), baked GI or probes, reflections, SSAO.
#ifndef FORGE_STYLE_LIGHTING_INCLUDED
#define FORGE_STYLE_LIGHTING_INCLUDED

struct ForgeSurface
{
    half3 albedo;
    half metallic;
    half smooth;
    half occlusion;
    half3 emission;          // the material's own emission (the edge glow is added here)
    float3 positionWS;
    float3 normalWS;         // unit, facing the viewer
    float3 viewWS;           // unit, surface to camera
};

// InputData for the colour pass from the Varyings fields URP's macros declare (positionWS, positionCS, fog,
// staticLightmapUV or vertexSH, probeOcclusion with APV)
#if defined(LIGHTMAP_ON)
    #define FORGE_BAKED_GI(inputData, input, n) \
        inputData.bakedGI = SAMPLE_GI(input.staticLightmapUV, input.vertexSH, n); \
        inputData.shadowMask = SAMPLE_SHADOWMASK(input.staticLightmapUV);
#elif defined(PROBE_VOLUMES_L1) || defined(PROBE_VOLUMES_L2)
    #if defined(USE_APV_PROBE_OCCLUSION)
        #define FORGE_PROBE_OCCLUSION(input) input.probeOcclusion
    #else
        #define FORGE_PROBE_OCCLUSION(input) float4(1, 1, 1, 1)
    #endif
    #define FORGE_BAKED_GI(inputData, input, n) \
        inputData.bakedGI = SAMPLE_GI(input.vertexSH, GetAbsolutePositionWS(inputData.positionWS), n, inputData.viewDirectionWS, \
                                      input.positionCS.xy, FORGE_PROBE_OCCLUSION(input), inputData.shadowMask);
#else
    #define FORGE_BAKED_GI(inputData, input, n) \
        inputData.bakedGI = SAMPLE_GI(input.staticLightmapUV, input.vertexSH, n);
#endif

#define FORGE_INPUT_DATA(inputData, input, n, v) \
    InputData inputData = (InputData)0; \
    inputData.positionWS = input.positionWS; \
    inputData.positionCS = input.positionCS; \
    inputData.normalWS = n; \
    inputData.viewDirectionWS = v; \
    inputData.shadowCoord = TransformWorldToShadowCoord(input.positionWS); \
    inputData.fogCoord = input.fog; \
    inputData.normalizedScreenSpaceUV = GetNormalizedScreenSpaceUV(input.positionCS); \
    inputData.shadowMask = half4(1, 1, 1, 1); \
    FORGE_BAKED_GI(inputData, input, n)

// the light term cut into _Bands flat steps (0 = smooth), each edge _BandSoft wide
half ForgeBand(half d)
{
    if (_Bands < 0.5) return d;
    if (_Bands < 1.5) return 1.0;
    half s = max(_BandSoft, 0.002);
    half v = 0;
    [loop] for (int i = 1; i < (int)(_Bands + 0.5); i++)
    {
        half t = i / _Bands;
        v += smoothstep(t - s, t + s, d);
    }
    return v / (_Bands - 1.0);
}

half ForgeHighlight(half3 n, half3 l, half3 v, half smooth)
{
    half nh = saturate(dot(n, normalize(l + v)));
    half s = pow(nh, exp2(lerp(10.0, 2.0, _SpecSize))) * lerp(0.35, 1.0, smooth);
    if (_Bands > 0.5) s = smoothstep(0.45 - _BandSoft, 0.55 + _BandSoft, s);
    return s;
}

// one additional light: wrapped, banded diffuse and the highlight
void ForgeAddLight(Light l, ForgeSurface s, half3 diffuseAlbedo, inout half3 colour, inout half3 spec)
{
    half da = saturate((dot(s.normalWS, l.direction) + _Wrap) / (1.0 + _Wrap)) * l.shadowAttenuation * l.distanceAttenuation;
    colour += diffuseAlbedo * l.color * ForgeBand(saturate(da));
    spec += l.color * l.distanceAttenuation * ForgeHighlight(s.normalWS, l.direction, s.viewWS, s.smooth) * l.shadowAttenuation;
}

// the styled colour, before fog
half3 ForgeStyleShade(ForgeSurface s, InputData inputData)
{
    float3 n = s.normalWS;
    float3 v = s.viewWS;
    half3 albedo = s.albedo;
    if (_Noise > 0)
        albedo *= 1.0 + (ForgeGrain(s.positionWS * _NoiseScale) - 0.5) * 2.0 * _Noise;
    half bandShift = _BandNoise > 0 ? (ForgeNoise3(s.positionWS * 1.7) - 0.5) * _BandNoise * 2.0 : 0;

    AmbientOcclusionFactor ao = CreateAmbientOcclusionFactor(inputData.normalizedScreenSpaceUV, s.occlusion);
    Light sun = GetMainLight(inputData, inputData.shadowMask, ao);
    half3 specColor = lerp(half3(1, 1, 1), albedo, s.metallic);
    half banded = _Bands > 0.5 || _TriTone > 0.5 ? 1.0 : 0.0;
    // smooth styles: metals lose their diffuse as in PBR; banded styles keep flat colours
    half3 diffuseAlbedo = albedo * (1.0 - s.metallic * 0.85 * (1.0 - banded));

    // ambient: by normal for smooth styles, one value per object for banded and tri-tone ones (flat stays flat)
    half3 ambient = lerp(inputData.bakedGI, SampleSH(half3(0, 0, 0)), banded) * _Ambient * ao.indirectAmbientOcclusion;

    half3 colour;
    half3 spec = 0;
    if (_TriTone > 0.5)
    {
        // shade by the face's axis: tops lit, the two side axes mid and dark, undersides darkest
        float3 a = abs(n);
        half k = a.y >= max(a.x, a.z) ? (n.y > 0 ? 1.0 : 0.45) : (a.x >= a.z ? 0.78 : 0.58);
        half lit = lerp(_ShadowFloor, 1.0, sun.shadowAttenuation);
        half3 tint = lerp(_ShadowColor.rgb, half3(1, 1, 1), k * lit);
        colour = diffuseAlbedo * (k * lit + ambient * 0.25) * tint;
    }
    else
    {
        half ndl = dot(n, sun.direction);
        half dm = saturate((ndl + _Wrap) / (1.0 + _Wrap)) * sun.shadowAttenuation * sun.distanceAttenuation;
        // band-edge noise only where the light changes across the surface (curved forms): a flat floor
        // that sits on a band edge would otherwise break into blotches
        half vm = ForgeBand(saturate(dm + bandShift * saturate(fwidth(dm) * 150.0)));
        half k = lerp(_ShadowFloor, 1.0, vm);
        // the shadow tint colours the whole shadow side, the ambient fill included, and reaches into the mid tones
        // (painters' cool shade under warm light); hard bands (0 or 1) are unchanged
        half3 tint = lerp(_ShadowColor.rgb, half3(1, 1, 1), vm * vm);
        colour = diffuseAlbedo * (sun.color * k + ambient) * tint;
        spec += sun.color * ForgeHighlight(n, sun.direction, v, s.smooth) * sun.shadowAttenuation * step(0, ndl);

        #if defined(_ADDITIONAL_LIGHTS)
            uint count = GetAdditionalLightsCount();
            #if USE_CLUSTER_LIGHT_LOOP
            [loop] for (uint lightIndex = 0; lightIndex < min(URP_FP_DIRECTIONAL_LIGHTS_COUNT, MAX_VISIBLE_LIGHTS); lightIndex++)
            {
                CLUSTER_LIGHT_LOOP_SUBTRACTIVE_LIGHT_CHECK
                ForgeAddLight(GetAdditionalLight(lightIndex, inputData, inputData.shadowMask, ao), s, diffuseAlbedo, colour, spec);
            }
            #endif
            LIGHT_LOOP_BEGIN(count)
                ForgeAddLight(GetAdditionalLight(lightIndex, inputData, inputData.shadowMask, ao), s, diffuseAlbedo, colour, spec);
            LIGHT_LOOP_END
        #endif
    }
    colour += spec * specColor * _Spec;

    half nv = saturate(dot(n, v));
    // reflections for the smooth styles (metal, lacquer); banded styles keep flat highlights only
    if (banded < 0.5 && _Spec > 0)
    {
        half3 r = reflect(-v, n);
        half3 env = GlossyEnvironmentReflection(r, s.positionWS, 1.0 - s.smooth, s.occlusion, inputData.normalizedScreenSpaceUV);
        half f0 = lerp(0.04, 1.0, s.metallic);
        half fres = f0 + (1.0 - f0) * pow(1.0 - nv, 5.0) * s.smooth;
        colour += env * lerp(half3(1, 1, 1), albedo, s.metallic) * fres * s.smooth * min(_Spec, 1.0);
    }
    if (_Rim > 0)
    {
        half r = pow(1.0 - nv, lerp(6.0, 1.5, _RimWidth));
        r = lerp(r, smoothstep(0.45, 0.55, r), _RimHard);
        colour += _RimColor.rgb * r * _Rim;
    }
    if (_Sheen > 0)
    {
        half wrapLight = saturate(dot(n, sun.direction) * 0.5 + 0.5);
        colour += (albedo * 0.5 + 0.5) * pow(1.0 - nv, 3.0) * _Sheen * (sun.color * wrapLight + ambient);
    }

    half3 emission = s.emission * _EmissionBoost;
    // edge glow on walls and props, not on floors seen at a grazing angle (they would light the frame)
    emission += _EdgeGlowColor.rgb * pow(1.0 - nv, 2.5) * _EdgeGlow * saturate(1.0 - n.y * n.y * 1.3);
    colour = lerp(colour, albedo, _Unlit) + emission;

    if (_Key > 0.5)
        colour = albedo + emission;                         // a key colour: flat, never grey
    else if (_Mono > 0)
        colour = lerp(colour, Luminance(colour).xxx, _Mono);
    return colour;
}

#endif
