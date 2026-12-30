#include "Carbon/SpaceScene/PerSceneData.fxh"

EveSpaceSceneDataVS PerFrameVS : register(PERFRAME_VS_STARTREGISTER);
struct ObjectTransforms { float4x4 WorldMat : World; } PerObjectVS : register(PEROBJECT_VS_STARTREGISTER);

struct Vertex
{
    float4 position : SV_Position;
    float3 normal : TEXCOORD0;
    float3 local : TEXCOORD1;
    float cap : TEXCOORD2;
    float keep : SV_ClipDistance0;
};

Vertex VS(float3 cube : POSITION, float4 a : TEXCOORD8, float3 b : TEXCOORD9, float3 c : TEXCOORD10)
{
    // The negative Z side of the unit cube supplies the indices. Collapse
    // its top edge onto C so one triangle remains for each instance.
    Vertex v;
    v.local = cube.y > 0 ? c : (cube.x > 0 ? b : a.xyz);
    v.normal = normalize(mul(float4(cross(b - a.xyz, c - a.xyz), 0), PerObjectVS.WorldMat).xyz);
    v.position = mul(mul(float4(v.local, 1), PerObjectVS.WorldMat), PerFrameVS.ViewProjectionMat);
    v.cap = a.w;
    v.keep = -cube.z;
    return v;
}

float4 Surface(Vertex v) : SV_Target
{
    float illumination = .52 + .48 * abs(dot(v.normal, float3(.35, .7, .62)));
    float hatch = .9 + .1 * cos(dot(v.local, float3(.86, 1.12, .55)));
    float3 hull = illumination * float3(.22, .32, .36);
    float3 cut = hatch * float3(1, .29, .07);
    return float4(lerp(hull, cut, v.cap), 1);
}

technique Main
{
    pass P0
    {
        ZEnable = TRUE; ZWriteEnable = TRUE; ZFunc = LESSEQUAL;
        CullMode = NONE; AlphaBlendEnable = FALSE;
        VertexShader = compile vs_5_0 VS(); PixelShader = compile ps_5_0 Surface();
    }
}
technique Depth
{
    pass P0
    {
        ZEnable = TRUE; ZWriteEnable = TRUE; ZFunc = LESSEQUAL;
        CullMode = NONE; AlphaBlendEnable = FALSE;
        VertexShader = compile vs_5_0 VS(); PixelShader = NULL;
    }
}
