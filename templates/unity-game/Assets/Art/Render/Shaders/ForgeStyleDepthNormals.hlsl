// Forge/Style Lit: the depth-normals passes. DepthNormals (Forward and Forward+: the normals the style pass outlines
// read, SSAO) and DepthNormalsOnly (Deferred: the forward-only material's normals in the G-buffer, octahedral with
// accurate G-buffer normals) share this code. The vertex snap, the affine UVs, the alpha clip, the facets and the LOD
// cross-fade match the colour pass, so the prepass and the colour pass cover the same pixels.
#ifndef FORGE_STYLE_DEPTH_NORMALS_INCLUDED
#define FORGE_STYLE_DEPTH_NORMALS_INCLUDED

struct Attributes { float4 positionOS : POSITION; float3 normalOS : NORMAL; float4 tangentOS : TANGENT; float2 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };
struct Varyings
{
    float4 positionCS : SV_POSITION;
    float2 uv : TEXCOORD0;
    noperspective float3 uvAffine : TEXCOORD1;
    float3 normalWS : TEXCOORD2;
    float3 positionWS : TEXCOORD3;
    float4 tangentWS : TEXCOORD4;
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
    return o;
}

half4 Frag(Varyings input, bool front : SV_IsFrontFace) : SV_Target
{
    UNITY_SETUP_INSTANCE_ID(input);
    UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(input);
    float2 uv = ForgeUV(input.uv, input.uvAffine);
    ForgeBase(uv);
    ForgeLODFade(input.positionCS);
    float3 n = normalize(input.normalWS) * (front ? 1.0 : -1.0);
    if (_Facet > 0.5)
    {
        n = normalize(cross(ddy(input.positionWS), ddx(input.positionWS)));
        if (dot(n, GetWorldSpaceNormalizeViewDir(input.positionWS)) < 0) n = -n;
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
    return ForgePackNormal(n);
}

#endif
