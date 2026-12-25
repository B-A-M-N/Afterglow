// Afterglow glass UI shader. One shared material draws every rounded surface:
// the corner radius, rim and fill are computed from the element's own size
// (taken from screen-space derivatives of its local position and UV), so no
// sprite is stretched and one material serves panels, pills and cards.
// Unlit, no grab pass, no extra passes. Works on PC and Quest.
Shader "Afterglow/UI/Glass"
{
    Properties
    {
        [PerRendererData] _MainTex ("Sprite", 2D) = "white" {}
        _Color ("Tint", Color) = (1,1,1,1)
        // Glass gradient (used when _Fill = 0): #181622 -> #100f17, alpha .86
        _TopColor ("Glass top", Color) = (0.0941, 0.0863, 0.1333, 0.86)
        _BottomColor ("Glass bottom", Color) = (0.0627, 0.0588, 0.0902, 0.86)
        // Luminous rim: #ffffff24
        _RimColor ("Rim", Color) = (1, 1, 1, 0.141)
        _RimWidth ("Rim width (canvas px)", Float) = 1.5
        _Radius ("Corner radius (canvas px)", Float) = 28
        _RadiusFrac ("Radius as fraction of short side (0 = use px)", Range(0, 0.5)) = 0
        _Specular ("Top highlight", Range(0, 1)) = 0.10
        // 0 = glass gradient, 1 = fill with the element's own colour
        _Fill ("Use vertex colour fill", Float) = 0

        _StencilComp ("Stencil Comparison", Float) = 8
        _Stencil ("Stencil ID", Float) = 0
        _StencilOp ("Stencil Operation", Float) = 0
        _StencilWriteMask ("Stencil Write Mask", Float) = 255
        _StencilReadMask ("Stencil Read Mask", Float) = 255
        _ColorMask ("Color Mask", Float) = 15
    }

    SubShader
    {
        Tags { "Queue"="Transparent" "IgnoreProjector"="True" "RenderType"="Transparent"
               "PreviewType"="Plane" "CanUseSpriteAtlas"="True" }
        Stencil
        {
            Ref [_Stencil]
            Comp [_StencilComp]
            Pass [_StencilOp]
            ReadMask [_StencilReadMask]
            WriteMask [_StencilWriteMask]
        }
        Cull Off
        Lighting Off
        ZWrite Off
        ZTest [unity_GUIZTestMode]
        Blend SrcAlpha OneMinusSrcAlpha
        ColorMask [_ColorMask]

        Pass
        {
            Name "Default"
            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma target 3.0
            #include "UnityCG.cginc"

            struct appdata
            {
                float4 vertex : POSITION;
                float4 color : COLOR;
                float2 uv : TEXCOORD0;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };

            struct v2f
            {
                float4 pos : SV_POSITION;
                fixed4 color : COLOR;
                float2 uv : TEXCOORD0;
                float2 local : TEXCOORD1;
                UNITY_VERTEX_OUTPUT_STEREO
            };

            fixed4 _Color, _TopColor, _BottomColor, _RimColor;
            float _RimWidth, _Radius, _RadiusFrac, _Specular, _Fill;

            v2f vert (appdata v)
            {
                v2f o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(v2f, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.pos = UnityObjectToClipPos(v.vertex);
                o.uv = v.uv;
                o.local = v.vertex.xy;
                o.color = v.color * _Color;
                return o;
            }

            fixed4 frag (v2f i) : SV_Target
            {
                // Element size in canvas px: how fast local position changes
                // per unit of UV along each axis. Independent of stage scale
                // and of the viewing angle.
                float2 gu = float2(ddx(i.uv.x), ddy(i.uv.x));
                float2 gv = float2(ddx(i.uv.y), ddy(i.uv.y));
                float2 gx = float2(ddx(i.local.x), ddy(i.local.x));
                float2 gy = float2(ddx(i.local.y), ddy(i.local.y));
                float2 size = float2(length(gx) / max(length(gu), 1e-6),
                                     length(gy) / max(length(gv), 1e-6));
                size = clamp(size, 2.0, 8192.0);
                float shortSide = min(size.x, size.y);

                float2 p = (i.uv - 0.5) * size;
                float rad = _RadiusFrac > 0.0 ? _RadiusFrac * shortSide : min(_Radius, 0.5 * shortSide);
                float2 q = abs(p) - (size * 0.5 - rad);
                float d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - rad;   // < 0 inside, canvas px
                float aa = max(fwidth(d), 1e-3);

                float coverage = saturate(0.5 - d / aa);
                float depth = -d;
                float rim = saturate((_RimWidth - depth) / aa + 0.5);

                fixed4 baseCol = (_Fill > 0.5) ? i.color
                    : fixed4(lerp(_BottomColor.rgb, _TopColor.rgb, i.uv.y), _TopColor.a * i.color.a);

                // Soft sheen over the top half plus a brighter top rim glint.
                float sheen = _Specular * pow(saturate((i.uv.y - 0.5) * 2.0), 2.5);
                float glint = saturate((i.uv.y - 0.82) / 0.18);
                float fade = i.color.a;
                float3 rgb = baseCol.rgb + sheen * fade;
                float rimA = rim * _RimColor.a * (1.0 + 1.6 * glint) * fade;
                rgb = lerp(rgb, _RimColor.rgb, saturate(rimA));
                float alpha = max(baseCol.a, saturate(rimA)) * coverage;
                return fixed4(saturate(rgb), alpha);
            }
            ENDCG
        }
    }
}
