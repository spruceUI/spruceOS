#version 450

/*
   Author: rsn8887 (modified by ChatGPT)
   License: Public domain

   This is an integer prescale filter that should be combined
   with a bilinear hardware filtering (GL_BILINEAR filter or some such) to achieve
   a smooth scaling result with minimum blur. This is good for pixelgraphics
   that are scaled by non-integer factors.

   The prescale factor and texel coordinates are precalculated
   in the vertex shader for speed.
   Spruce: 4-tone colour mapping (Virtual Boy palettes). Slang port of vb_palette*.glsl.
*/

// === Palette Parameters ===
#pragma parameter COLOR1_R "Color 1 - R" 0.95 0.0 1.0 0.01
#pragma parameter COLOR1_G "Color 1 - G" 0.75 0.0 1.0 0.01
#pragma parameter COLOR1_B "Color 1 - B" 0.2 0.0 1.0 0.01

#pragma parameter COLOR2_R "Color 2 - R" 0.8 0.0 1.0 0.01
#pragma parameter COLOR2_G "Color 2 - G" 0.1 0.0 1.0 0.01
#pragma parameter COLOR2_B "Color 2 - B" 0.1 0.0 1.0 0.01

#pragma parameter COLOR3_R "Color 3 - R" 0.1 0.0 1.0 0.01
#pragma parameter COLOR3_G "Color 3 - G" 0.2 0.0 1.0 0.01
#pragma parameter COLOR3_B "Color 3 - B" 0.8 0.0 1.0 0.01

#pragma parameter COLOR4_R "Color 4 - R" 0.0 0.0 1.0 0.01
#pragma parameter COLOR4_G "Color 4 - G" 0.0 0.0 1.0 0.01
#pragma parameter COLOR4_B "Color 4 - B" 0.0 0.0 1.0 0.01

layout(push_constant) uniform Push
{
   vec4 SourceSize;
   vec4 OutputSize;
   float COLOR1_R;
   float COLOR1_G;
   float COLOR1_B;
   float COLOR2_R;
   float COLOR2_G;
   float COLOR2_B;
   float COLOR3_R;
   float COLOR3_G;
   float COLOR3_B;
   float COLOR4_R;
   float COLOR4_G;
   float COLOR4_B;
} params;

layout(std140, set = 0, binding = 0) uniform UBO
{
   mat4 MVP;
} global;

#pragma stage vertex
layout(location = 0) in vec4 Position;
layout(location = 1) in vec2 TexCoord;
layout(location = 0) out vec2 vTexCoord;
layout(location = 1) out vec2 precalc_texel;
layout(location = 2) out vec2 precalc_scale;

void main()
{
   gl_Position = global.MVP * Position;
   vTexCoord = TexCoord;

   precalc_texel = vTexCoord * params.SourceSize.xy;
   precalc_scale = max(floor(params.OutputSize.xy / params.SourceSize.xy), vec2(1.0, 1.0));
}

#pragma stage fragment
layout(location = 0) in vec2 vTexCoord;
layout(location = 1) in vec2 precalc_texel;
layout(location = 2) in vec2 precalc_scale;
layout(location = 0) out vec4 FragColor;
layout(set = 0, binding = 2) uniform sampler2D Source;

void main()
{
   vec2 texel = precalc_texel;
   vec2 scale = precalc_scale;

   vec2 texel_floored = floor(texel);
   vec2 s = fract(texel);
   vec2 region_range = 0.5 - 0.5 / scale;

   // Figure out where in the texel to sample to get correct pre-scaled bilinear.
   // Uses the hardware bilinear interpolator to avoid having to sample 4 times manually.

   vec2 center_dist = s - 0.5;
   vec2 f = (center_dist - clamp(center_dist, -region_range, region_range)) * scale + 0.5;

   vec2 mod_texel = texel_floored + f;

   vec4 res = vec4(texture(Source, mod_texel * params.SourceSize.zw).rgb, 1.0);
   vec3 color1 = vec3(params.COLOR1_R, params.COLOR1_G, params.COLOR1_B);
   vec3 color2 = vec3(params.COLOR2_R, params.COLOR2_G, params.COLOR2_B);
   vec3 color3 = vec3(params.COLOR3_R, params.COLOR3_G, params.COLOR3_B);
   vec3 color4 = vec3(params.COLOR4_R, params.COLOR4_G, params.COLOR4_B);

   if (res.x > 0.85)
       res.rgb = color1;
   else if (res.x > 0.6)
       res.rgb = color2;
   else if (res.x > 0.3)
       res.rgb = color3;
   else
       res.rgb = color4;

   FragColor = res;
}
