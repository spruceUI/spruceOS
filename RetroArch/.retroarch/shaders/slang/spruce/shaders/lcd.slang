#version 450

/*
   Spruce "lcd": fragment shader based on "Improved texture interpolation" by Inigo Quilez
   Original description: http://www.iquilezles.org/www/articles/texture/texture.htm
   Every other output column is halved in brightness (slang port of lcd.glsl).
*/

layout(push_constant) uniform Push
{
   vec4 SourceSize;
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
   vTexCoord = TexCoord * 1.0001;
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
   vec3 res = texture(Source, p).rgb;
   float pos = mod(gl_FragCoord.x, 2.0);
   if (pos < 1.0) res *= 0.5; else res *= 1.0;

   FragColor = vec4(res, 1.0);
}
