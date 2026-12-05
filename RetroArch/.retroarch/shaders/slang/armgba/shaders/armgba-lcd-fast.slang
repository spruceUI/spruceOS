#version 450

// Copyright (c) 2026 Magnominus
//
// This Source Code Form is subject to the terms of the Mozilla Public
// License, v. 2.0. If a copy of the MPL was not distributed with this
// file, You can obtain one at http://mozilla.org/MPL/2.0/.

// The full grid's gap placement and linear-light brightness, without subpixels or shadows.
// Uniform gap colors and average coverage are calculated once per vertex.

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
	float UNLIT_RED;
	float UNLIT_GREEN;
	float UNLIT_BLUE;
} params;

#pragma parameter PIXEL_GAPS "Pixel Gaps" 1.0 0.0 1.0 1.0
#pragma parameter GAP_SHARE "Gap Width (Share of a Pixel)" 0.15 0.0 0.5 0.01
#pragma parameter GAP_ACROSS "Gap Strength Between Columns" 0.75 0.0 1.0 0.05
#pragma parameter GAP_DOWN "Gap Strength Between Rows" 0.75 0.0 1.0 0.05
#pragma parameter GAP_RED "Gap Color Red" 0.0 0.0 255.0 1.0
#pragma parameter GAP_GREEN "Gap Color Green" 0.0 0.0 255.0 1.0
#pragma parameter GAP_BLUE "Gap Color Blue" 0.0 0.0 255.0 1.0
#pragma parameter KEEP_BRIGHTNESS "Keep the Screen's Brightness" 0.0 0.0 1.0 1.0
#pragma parameter UNLIT_RED "Unlit Screen Red" 0.0 0.0 255.0 1.0
#pragma parameter UNLIT_GREEN "Unlit Screen Green" 0.0 0.0 255.0 1.0
#pragma parameter UNLIT_BLUE "Unlit Screen Blue" 0.0 0.0 255.0 1.0

layout(std140, set = 0, binding = 0) uniform UBO {
	mat4 MVP;
} global;

vec3 toLinear(vec3 c) {
	return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c));
}

#pragma stage vertex
layout(location = 0) in vec4 Position;
layout(location = 1) in vec2 TexCoord;
layout(location = 0) out vec2 vTexCoord;
layout(location = 1) flat out vec3 linearGap;
layout(location = 2) flat out float averageCovered;

void main() {
	gl_Position = global.MVP * Position;
	vTexCoord = TexCoord;
	linearGap = toLinear(vec3(params.GAP_RED, params.GAP_GREEN, params.GAP_BLUE) / 255.0);
	vec2 size = params.SourceSize.xy * params.OutputSize.zw;
	float fade = clamp((1.0 / max(size.x, size.y) - 1.0) * 0.5, 0.0, 1.0);
	float across = params.GAP_SHARE * (params.GAP_ACROSS * params.PIXEL_GAPS) * fade;
	float down = params.GAP_SHARE * (params.GAP_DOWN * params.PIXEL_GAPS) * fade;
	averageCovered = max(across + down - across * down, 0.0001);
}

#pragma stage fragment
layout(location = 0) in vec2 vTexCoord;
layout(location = 1) flat in vec3 linearGap;
layout(location = 2) flat in float averageCovered;
layout(location = 0) out vec4 FragColor;
layout(set = 0, binding = 2) uniform sampler2D Source;

// How much of the gaps either side output pixel x shows, along one way: n source pixels over m output
// pixels, each gap centered on the output pixel edge where one source pixel gives way to the next (the
// picture's edges too), as wide as the screen's gaps, so that every gap is drawn alike however the
// pixels fall (libretro/lcd.h's libretroLcdEdgeGap, as the core's Fit Screen draws them).
float edgeGap(float x, float n, float m) {
	float pitch = m / n;
	float s = floor((x + 0.5) / pitch + 0.001);
	float first = ceil((s - 0.001) * pitch - 0.5);
	float next = ceil((s + 1.0 - 0.001) * pitch - 0.5);
	float halfGap = params.GAP_SHARE * pitch * 0.5;
	return min(clamp(halfGap - (x - first), 0.0, 1.0) + clamp(halfGap - (next - x - 1.0), 0.0, 1.0), 1.0);
}

// How strongly the grid shows, a dot being pitch output pixels wide, as lcd.h's libretroLcdFade: none
// at 1x, all of it from 3x on; smaller, a gap is under a pixel wide.
float gridFade(float pitch) {
	return clamp((pitch - 1.0) * 0.5, 0.0, 1.0);
}

// Linear light back to the encoded output color.
vec3 fromLinear(vec3 l) {
	return mix(l * 12.92, 1.055 * pow(l, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, l));
}

void main() {
	vec2 at = vTexCoord * params.SourceSize.xy;
	vec2 size = params.SourceSize.xy * params.OutputSize.zw;
	// The pixel shown: the one the output pixel's middle falls in, from the output pixel's column and
	// row; a middle on an edge takes the right or lower source pixel, as in the full grid.
	vec2 shown = floor((floor(at / size) + 0.5) * size + 0.001);
	vec3 color = texture(Source, (shown + 0.5) * params.SourceSize.zw).rgb;
	vec3 gap = vec3(params.GAP_RED, params.GAP_GREEN, params.GAP_BLUE) / 255.0;
	float gapAcross = params.GAP_ACROSS * params.PIXEL_GAPS, gapDown = params.GAP_DOWN * params.PIXEL_GAPS;
	float fade = gridFade(1.0 / max(size.x, size.y));
	vec2 pixel = floor(at / size);
	float across = edgeGap(pixel.x, params.SourceSize.xy.x, params.SourceSize.xy.x / size.x) * gapAcross * fade;
	float down = edgeGap(pixel.y, params.SourceSize.xy.y, params.SourceSize.xy.y / size.y) * gapDown * fade;
	float covered = across + down - across * down;
	vec3 unlit = vec3(params.UNLIT_RED, params.UNLIT_GREEN, params.UNLIT_BLUE) / 255.0;
	if (params.KEEP_BRIGHTNESS > 0.5) {
		vec3 gapShown = vec3(averageCovered);
		vec3 want = toLinear(color);
		vec3 lit = linearGap;
		vec3 inside = (want - gapShown * lit) / (1.0 - gapShown);
		lit = mix(lit, want / gapShown, step(inside, vec3(0.0)));
		// On a black matrix, beside a color too bright for it, the gaps lighten, but only until the
		// square is nine tenths of the color, so the grid still shows on white.
		if (all(equal(unlit, vec3(0.0)))) {
			lit = mix(lit, clamp((want * 0.9 - (1.0 - gapShown)) / gapShown, 0.0, 1.0), step(vec3(1.0), inside));
		}
		color = fromLinear(mix(clamp(inside, 0.0, 1.0), clamp(lit, 0.0, 1.0), covered));
	} else {
		color = mix(color, gap, covered);
	}

	FragColor = vec4(color, 1.0);
}
