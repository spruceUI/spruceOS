#version 450

/*
   Fragment shader based on "Improved texture interpolation" by Inigo Quilez
   Original description: http://www.iquilezles.org/www/articles/texture/texture.htm
   Modified by DariusG for Miyoo A30. (slang port of colors.glsl)
*/

#pragma parameter bri "BRIGHTNESS" 1.0 0.0 2.0 0.05
#pragma parameter sat "SATURATION" 1.0 0.0 3.0 0.05
#pragma parameter gam "GAMMA" 1.0 0.0 3.0 0.05
#pragma parameter rr "RED" 1.0 0.0 2.0 0.01
#pragma parameter gg "GREEN" 1.0 0.0 2.0 0.01
#pragma parameter bb "BLUE" 1.0 0.0 2.0 0.01

layout(push_constant) uniform Push
{
   vec4 SourceSize;
   float bri;
   float sat;
   float gam;
   float rr;
   float gg;
   float bb;
} params;

layout(std140, set = 0, binding = 0) uniform UBO
{
   mat4 MVP;
} global;

#pragma stage vertex
layout(location = 0) in vec4 Position;
layout(location = 1) in vec2 TexCoord;
layout(location = 0) out vec2 vTexCoord;

void main()
{
   gl_Position = global.MVP * Position;
   vTexCoord = TexCoord;
}

#pragma stage fragment
layout(location = 0) in vec2 vTexCoord;
layout(location = 0) out vec4 FragColor;
layout(set = 0, binding = 2) uniform sampler2D Source;

void main()
{
   vec2 p = vTexCoord.xy;

   p = p * params.SourceSize.xy + vec2(0.5, 0.5);

   vec2 i = floor(p);
   vec2 f = p - i;
   f = f * f * f * (f * (f * 6.0 - vec2(15.0, 15.0)) + vec2(10.0, 10.0));
   p = i + f;

   p = (p - vec2(0.5, 0.5)) * params.SourceSize.zw;
   vec4 res = texture(Source, p);
   res.rgb = pow(res.rgb, vec3(params.gam));

   float gray = dot(vec3(0.33), res.rgb);
   res.rgb = mix(vec3(gray), res.rgb, params.sat);
   res *= params.bri;
   res.rgb *= vec3(params.rr, params.gg, params.bb);

   FragColor = res;
}
