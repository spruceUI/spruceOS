#version 450

// Spruce "svideo": vertical Quilez interpolation + per-channel horizontal offset (slang port of svideo.glsl)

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
layout(location = 1) out vec2 ogl2pos;
layout(location = 2) out vec2 ps;

void main()
{
   gl_Position = global.MVP * Position;
   vTexCoord = TexCoord;
   ogl2pos = vTexCoord * params.SourceSize.xy;
   ps = vec2(params.SourceSize.z, 0.0);
}

#pragma stage fragment
layout(location = 0) in vec2 vTexCoord;
layout(location = 1) in vec2 ogl2pos;
layout(location = 2) in vec2 ps;
layout(location = 0) out vec4 FragColor;
layout(set = 0, binding = 2) uniform sampler2D Source;

void main()
{
   float near = floor(ogl2pos.y) + 0.5;
   float n    = ogl2pos.y - near;
   float quil = (near + 4.0*n*n*n) * params.SourceSize.w;
   vec2 pos = vec2(vTexCoord.x, quil);

   vec3 res  = texture(Source, pos).rgb * 0.5;
   vec3 res1 = texture(Source, pos + ps).rgb * 0.5;
   vec3 res0 = texture(Source, pos - ps).rgb * 0.5;
   FragColor = vec4(res.r + res1.r, res.g + res0.g, res.b + res1.b, 1.0);
}
