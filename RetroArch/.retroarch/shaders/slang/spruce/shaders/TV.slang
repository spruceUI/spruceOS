#version 450

// Spruce "TV": vertical Quilez interpolation + every other output line darkened (slang port of TV.glsl)

layout(push_constant) uniform Push
{
   vec4 SourceSize;
   vec4 OutputSize;
} params;

layout(std140, set = 0, binding = 0) uniform UBO
{
   mat4 MVP;
} global;

#pragma stage vertex
layout(location = 0) in vec4 Position;
layout(location = 1) in vec2 TexCoord;
layout(location = 0) out vec2 vTexCoord;
layout(location = 1) out vec2 ogl2pos;

void main()
{
   gl_Position = global.MVP * Position;
   vTexCoord = TexCoord * 1.0001;
   ogl2pos = vTexCoord * params.SourceSize.xy;
}

#pragma stage fragment
layout(location = 0) in vec2 vTexCoord;
layout(location = 1) in vec2 ogl2pos;
layout(location = 0) out vec4 FragColor;
layout(set = 0, binding = 2) uniform sampler2D Source;

void main()
{
   float near = floor(ogl2pos.y) + 0.5;
   float n    = ogl2pos.y - near;
   float quil = (near + 4.0*n*n*n) * params.SourceSize.w;
   vec2 pos = vec2(vTexCoord.x, quil);

   vec3 res = texture(Source, pos).rgb;

   float scanner = gl_FragCoord.y;
   // auto-detect (roughly) if tate
   if (params.OutputSize.x < params.OutputSize.y) scanner = gl_FragCoord.x;
   float spos = mod(scanner, 2.0);
   if (spos < 1.0) res *= 0.6;

   FragColor = vec4(res, 1.0);
}
