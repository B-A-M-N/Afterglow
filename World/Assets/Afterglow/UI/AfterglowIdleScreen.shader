// Afterglow standby screen. A thin overlay quad sits just in front of the
// shared video surface while nothing plays, so an idle room reads as a dark
// warm cinema instead of a bright empty video texture. It is switched off by
// AfterglowView while a video or cast plays. Unlit and opaque.
Shader "Afterglow/IdleScreen"
{
    Properties
    {
        _Base ("Base", Color) = (0.0863, 0.0706, 0.1137, 1)      // #16121d
        _Glow ("Horizon glow", Color) = (1, 0.671, 0.529, 1)     // #ffab87
        _GlowStrength ("Glow strength", Range(0, 1)) = 0.34
        _Vignette ("Vignette", Range(0, 1)) = 0.55
    }
    SubShader
    {
        Tags { "Queue"="Geometry+10" "RenderType"="Opaque" }
        Cull Back
        Lighting Off
        ZWrite On
        Pass
        {
            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #include "UnityCG.cginc"

            struct appdata { float4 vertex : POSITION; float2 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct v2f { float4 pos : SV_POSITION; float2 uv : TEXCOORD0; UNITY_VERTEX_OUTPUT_STEREO };
            fixed4 _Base, _Glow;
            float _GlowStrength, _Vignette;

            v2f vert (appdata v)
            {
                v2f o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(v2f, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.pos = UnityObjectToClipPos(v.vertex);
                o.uv = v.uv;
                return o;
            }

            fixed4 frag (v2f i) : SV_Target
            {
                float2 c = float2((i.uv.x - 0.5) * 1.78, i.uv.y - 0.12);   // glow sits low, near the horizon
                float glow = exp(-dot(c, c) * 5.5) * _GlowStrength;
                float2 e = i.uv - 0.5;
                float vig = 1.0 - _Vignette * saturate(dot(e, e) * 2.2);
                float3 rgb = (_Base.rgb + _Glow.rgb * glow) * vig;
                return fixed4(rgb, 1);
            }
            ENDCG
        }
    }
}
