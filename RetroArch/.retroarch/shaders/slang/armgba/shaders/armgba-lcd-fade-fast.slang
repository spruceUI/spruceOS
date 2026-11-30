#version 450

// Copyright (c) 2026 Magnominus
// Mozilla Public License 2.0.

// Lower-cost gamma-encoded approximation of armgba-lcd-fade.slang.
// Port of armgba-lcd-fade-fast.glsl to RetroArch Slang.

layout(push_constant) uniform Push {
    vec4 SourceSize;
    uint FrameCount;
    float GHOSTING;
    float INTERLACED;
    float GHOST_DARKEN;
    float GHOST_LIGHTEN;
    float DRIVEN_SHARE;
} params;

#pragma parameter GHOSTING "LCD Ghosting (0 Off, 0.25 to 1)" 1.0 0.0 1.0 0.25
#pragma parameter INTERLACED "Interlaced Rows (Color and Advance)" 0.0 0.0 1.0 1.0
#pragma parameter GHOST_DARKEN "Ghosting: Time to Darken (ms)" 15.0 5.0 200.0 1.0
#pragma parameter GHOST_LIGHTEN "Ghosting: Time to Lighten (ms)" 30.0 5.0 200.0 1.0
#pragma parameter DRIVEN_SHARE "Interlaced Rows: Driven Rows' Share of the Time" 0.8 0.5 1.0 0.05

layout(std140, set = 0, binding = 0) uniform UBO {
    mat4 MVP;
} global;

#pragma stage vertex
layout(location = 0) in vec4 Position;
layout(location = 1) in vec2 TexCoord;
layout(location = 0) out vec2 vTexCoord;

void main() {
    gl_Position = global.MVP * Position;
    vTexCoord = TexCoord;
}

#pragma stage fragment
layout(location = 0) in vec2 vTexCoord;
layout(location = 0) out vec4 FragColor;
layout(set = 0, binding = 2) uniform sampler2D Source;
layout(set = 0, binding = 3) uniform sampler2D PassFeedback0;

void main() {
    vec3 now = texture(Source, vTexCoord).rgb;
    vec3 before = texture(PassFeedback0, vTexCoord).rgb;
    bool interlaced = params.INTERLACED > 0.5;

    if (params.FrameCount < 2u || (params.GHOSTING <= 0.0 && !interlaced)) {
        FragColor = vec4(now, 1.0);
        return;
    }

    float row = floor(vTexCoord.y * params.SourceSize.y);
    bool weak = interlaced && mod(row + float(params.FrameCount), 2.0) > 0.5;
    if (params.GHOSTING <= 0.0) {
        FragColor = vec4(weak ? before : now, 1.0);
        return;
    }

    float lead = params.DRIVEN_SHARE;
    float scale = !interlaced ? 1.0 : weak ? 1.0 / (2.0 - 1.0 / lead) : lead;
    float frames = 16.743 / params.GHOSTING / scale;
    float dark = 1.0 - exp(-frames / params.GHOST_DARKEN);
    float light = 1.0 - exp(-frames / params.GHOST_LIGHTEN);

    // Lite path: calculate directly in gamma-encoded 8-bit values.
    vec3 was = floor(before * 255.0 + 0.5);
    vec3 want = floor(now * 255.0 + 0.5);
    vec3 diff = want - was;
    vec3 moved = was + diff * mix(vec3(dark), vec3(light), step(vec3(0.0), diff));
    vec3 next = floor(moved + 0.5);
    next += sign(diff) * step(abs(next - was), vec3(0.0))
        * step(0.5, abs(diff));

    FragColor = vec4(next / 255.0, 1.0);
}
