// The render packs' style values as material fields (Forge/Style Lit, Forge/TreeWind): FORGE_STYLE_FIELDS goes inside
// the shader's UnityPerMaterial buffer. The helpers that read them: ForgeStyleCommon.hlsl, ForgeStyleLighting.hlsl.
#ifndef FORGE_STYLE_FIELDS_INCLUDED
#define FORGE_STYLE_FIELDS_INCLUDED
#define FORGE_STYLE_FIELDS \
    half _UseTexture; half _Bands; half _BandSoft; half _BandNoise; half _Wrap; half4 _ShadowColor; half _ShadowFloor; \
    half _Ambient; half _Spec; half _SpecSize; half _Rim; half _RimWidth; half4 _RimColor; half _RimHard; half _Facet; \
    half _Unlit; half _TriTone; half _Mono; half _Key; float _Snap; half _Affine; half _Noise; float _NoiseScale; \
    half _Sheen; half _EdgeGlow; half4 _EdgeGlowColor; half _EmissionBoost; half _Styled;
#endif
