#version 450

// Copyright (c) 2026 Magnominus
// Mozilla Public License 2.0.

 // Lower-cost LCD grid approximation for slower GPUs.
// Port of armgba-lcd-fast.glsl to RetroArch Slang.

layout(push_constant) uniform Push {
    vec4 SourceSize;
    vec4 OutputSize;
    float PIXEL_GAPS;
    float GAP_SHARE;
    float GAP_ACROSS;
    float GAP_DOWN;
    float GAP_RED;
    float GAP_GREEN;
    float GAP_BLUE;
    float KEEP_BRIGHTNESS;
} params;

#pragma parameter PIXEL_GAPS "Pixel Gaps" 1.0 0.0 1.0 1.0
#pragma parameter GAP_SHARE "Gap Width (Share of a Pixel)" 0.15 0.0 0.5 0.01
#pragma parameter GAP_ACROSS "Gap Strength Between Columns" 0.75 0.0 1.0 0.05
#pragma parameter GAP_DOWN "Gap Strength Between Rows" 0.75 0.0 1.0 0.05
#pragma parameter GAP_RED "Gap Color Red" 0.0 0.0 255.0 1.0
#pragma parameter GAP_GREEN "Gap Color Green" 0.0 0.0 255.0 1.0
#pragma parameter GAP_BLUE "Gap Color Blue" 0.0 0.0 255.0 1.0
#pragma parameter KEEP_BRIGHTNESS "Keep the Screen's Brightness (Approximate)" 0.0 0.0 1.0 1.0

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

float gapCoverage(float x, float pitch) {
    // Integrate periodic gaps over one output pixel without snapping their edges.
    float from = fract(x / pitch + params.GAP_SHARE * 0.5);
    float to = from + 1.0 / pitch;
    return clamp(pitch * (floor(to) * params.GAP_SHARE
        + min(fract(to), params.GAP_SHARE)
        - min(from, params.GAP_SHARE)), 0.0, 1.0);
}

float gridFade(float pitch) {
    return clamp((pitch - 1.0) * 0.5, 0.0, 1.0);
}

void main() {
    vec2 at = vTexCoord * params.SourceSize.xy;
    vec2 size = params.SourceSize.xy * params.OutputSize.zw;
    vec2 shown = floor((floor(at / size) + 0.5) * size + 0.001);
    vec3 color = texture(Source, (shown + 0.5) * params.SourceSize.zw).rgb;
    vec3 gap = vec3(params.GAP_RED, params.GAP_GREEN, params.GAP_BLUE) / 255.0;
    float gapAcross = params.GAP_ACROSS * params.PIXEL_GAPS;
    float gapDown = params.GAP_DOWN * params.PIXEL_GAPS;
    float fade = gridFade(1.0 / max(size.x, size.y));
    vec2 pixel = floor(at / size);
    float across = gapCoverage(pixel.x, 1.0 / size.x) * gapAcross * fade;
    float down = gapCoverage(pixel.y, 1.0 / size.y) * gapDown * fade;
    float covered = across + down - across * down;

    if (params.KEEP_BRIGHTNESS > 0.5) {
        float averageAcross = params.GAP_SHARE * gapAcross * fade;
        float averageDown = params.GAP_SHARE * gapDown * fade;
        float averageCovered = averageAcross + averageDown - averageAcross * averageDown;
        vec3 inside = clamp((color - gap * averageCovered)
            / max(1.0 - averageCovered, 0.0001), 0.0, 1.0);
        color = mix(inside, gap, covered);
    } else {
        color = mix(color, gap, covered);
    }

    FragColor = vec4(color, 1.0);
}
