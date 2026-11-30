#version 450

/*
 * sharp-shimmerless-2-core
 * Author: zadpos (analytical single-tap core & linear-light band-limiting)
 * License: Public domain
 *
 * Unified analytical shimmerless scaler using a single hardware bilinear fetch
 * with zero fragment divisions. Supports exact Box, C1 Tent, and Raised-Cosine
 * (Hann) partition-of-unity kernels, plus optional linear-to-sRGB output encoding
 * with a float-FBO alpha canary (disable via FLOAT_FBO_CANARY for sRGB8 intermediates, which
 * enable the vertex-stage SRGB_FBO_PROBE instead).
 */

#pragma parameter FILTER_MODE "Filter (0=Box, 1=Tent, 2=Hann)" 0.0 0.0 2.0 1.0
#pragma parameter GAMMA_OUT "Gamma Output (0=Off, 1=Fast 2.0, 2=Exact sRGB)" 0.0 0.0 2.0 1.0
#pragma parameter SNAP_INT_AXES "Snap Exact Integer Axes to Box" 1.0 0.0 1.0 1.0
#pragma parameter FLOAT_FBO_CANARY "Require Float FBO (Magenta if Missing)" 1.0 0.0 1.0 1.0
#pragma parameter SRGB_FBO_PROBE "Verify sRGB8 FBO (Cyan/Yellow/Green if Broken)" 0.0 0.0 1.0 1.0

layout(push_constant) uniform Push
{
    vec4 OutputSize;
    vec4 OriginalSize;
    vec4 SourceSize;
    uint FrameCount;
    float FILTER_MODE;
    float GAMMA_OUT;
    float SNAP_INT_AXES;
    float FLOAT_FBO_CANARY;
    float SRGB_FBO_PROBE;
} params;

layout(std140, set = 0, binding = 0) uniform UBO
{
    mat4 MVP;
} global;

layout(set = 0, binding = 2) uniform sampler2D Source;
layout(set = 0, binding = 3) uniform sampler2D Original;

#pragma stage vertex
layout(location = 0) in vec4 Position;
layout(location = 1) in vec2 TexCoord;
layout(location = 0) out vec2 pixel;
layout(location = 1) out vec2 invscale;
layout(location = 2) out vec2 scale;
layout(location = 3) out vec2 use_smooth;
layout(location = 4) flat out float probe_code;

vec3 srgb_eotf(vec3 c)
{
    return mix(pow((c + 0.055) / 1.055, vec3(2.4)), c / 12.92, step(c, vec3(0.04045)));
}

float max3(vec3 v)
{
    return max(v.x, max(v.y, v.z));
}

// Runs per vertex (4x per frame), so the 8x4 probe grid costs ~nothing per pixel. A real sRGB8
// intermediate decodes texel centers to exactly the EOTF of the original frame; a silent RGBA8
// fallback rounds linear values by up to 1/510, and decode-after-filter darkens edge midpoints
// below the linear-light mean. Flat black/white frames cannot trip it (exact in every format).
// Returns a failure code for the fragment stage: 0 = OK, 1 = not sRGB8 storage, 2 = sRGB decoded
// after filtering, 3 = Original matches the intermediate only when flipped (a probe false alarm).
float srgb_fbo_probe()
{
    vec2 in_size = params.SourceSize.xy;
    float err_store = 0.0;
    float err_flip = 0.0;
    float err_filter = 0.0;
    for (int j = 0; j < 4; j++) {
        for (int i = 0; i < 8; i++) {
            vec2 t = floor((vec2(float(i), float(j)) + 0.5) * in_size / vec2(8.0, 4.0));
            t.x = min(t.x, in_size.x - 2.0);
            vec3 l0 = textureLod(Source, (t + vec2(0.5, 0.5)) * params.SourceSize.zw, 0.0).rgb;
            vec3 l1 = textureLod(Source, (t + vec2(1.5, 0.5)) * params.SourceSize.zw, 0.0).rgb;
            vec3 lm = textureLod(Source, (t + vec2(1.0, 0.5)) * params.SourceSize.zw, 0.0).rgb;
            vec3 o0 = srgb_eotf(textureLod(Original, (t + 0.5) * params.OriginalSize.zw, 0.0).rgb);
            vec2 t_flip = vec2(t.x + 0.5, in_size.y - t.y - 0.5);
            vec3 o_flip = srgb_eotf(textureLod(Original, t_flip * params.OriginalSize.zw, 0.0).rgb);
            err_store = max(err_store, max3(abs(l0 - o0)));
            err_flip = max(err_flip, max3(abs(l0 - o_flip)));
            // 0.01 stays above hardware midpoint-weight error (<= 1/256 of the texel difference).
            err_filter = max(err_filter, max3(0.5 * (l0 + l1) - lm));
        }
    }
    if (err_store > 0.0005 && err_flip <= 0.0005) {
        return 3.0;
    }
    if (err_filter > 0.01) {
        return 2.0;
    }
    return step(0.0005, err_store);
}

void main()
{
    gl_Position = global.MVP * Position;
    probe_code = params.SRGB_FBO_PROBE > 0.5 ? srgb_fbo_probe() : 0.0;
    vec2 raw_scale = params.OutputSize.xy * params.SourceSize.zw;
    pixel = TexCoord * params.OutputSize.xy;
    invscale = params.SourceSize.xy * params.OutputSize.zw;
    scale = max(raw_scale, vec2(1.0));

    // Width-2 Tent/Hann fits inside 1 texel (1 bilinear fetch) iff scale >= 2.0.
    vec2 is_int_axis = step(abs(raw_scale - floor(raw_scale + 0.5)), vec2(0.001));
    use_smooth = step(vec2(1.999), raw_scale) * (vec2(1.0) - params.SNAP_INT_AXES * is_int_axis);
}

#pragma stage fragment
layout(location = 0) in vec2 pixel;
layout(location = 1) in vec2 invscale;
layout(location = 2) in vec2 scale;
layout(location = 3) in vec2 use_smooth;
layout(location = 4) flat in float probe_code;
layout(location = 0) out vec4 FragColor;

void main()
{
    // One solid color per probe failure, distinct from the float canary's magenta:
    // cyan = not sRGB8 storage, yellow = decoded after filtering, green = flipped Original (false alarm).
    if (probe_code > 0.5) {
        FragColor = probe_code > 2.5 ? vec4(0.0, 1.0, 0.0, 1.0)
                  : (probe_code > 1.5 ? vec4(1.0, 1.0, 0.0, 1.0) : vec4(0.0, 1.0, 1.0, 1.0));
        return;
    }
    // Snap to exact output pixel centers to eliminate hardware barycentric interpolation jitter.
    vec2 texel = (floor(pixel) + 0.5) * invscale;
    vec2 m = floor(texel + 0.5);
    vec2 d = (texel - m) * scale;
    vec2 w_box = clamp(d + 0.5, 0.0, 1.0);
    vec2 w = w_box;

    if (params.FILTER_MODE > 0.5) {
        vec2 ds = clamp(d, -1.0, 1.0);
        vec2 w_smooth;
        if (params.FILTER_MODE < 1.5) {
            // Exact CDF of width-2 triangle (Tent) filter: -26 dB sidelobes, exact partition of unity.
            w_smooth = 0.5 + ds - 0.5 * ds * abs(ds);
        } else {
            // Exact CDF of width-2 Raised-Cosine (Hann) filter: -31.5 dB sidelobes.
            w_smooth = 0.5 * (1.0 + ds + sin(3.14159265 * ds) * 0.31830989);
        }
        w = mix(w_box, w_smooth, use_smooth);
    }

    vec2 u = clamp(m - 0.5 + w, vec2(0.5), params.SourceSize.xy - vec2(0.5));
    vec4 sample_rgba = texture(Source, u * params.SourceSize.zw);
    vec3 color = sample_rgba.rgb;

    if (params.GAMMA_OUT > 0.5) {
        // Fail loudly in solid magenta if Pass 0 did not provide an unclamped float FBO.
        if (params.FLOAT_FBO_CANARY > 0.5 && sample_rgba.a < 1.5) {
            FragColor = vec4(1.0, 0.0, 1.0, 1.0);
            return;
        }
        color = max(color, vec3(0.0));
        if (params.GAMMA_OUT < 1.5) {
            color = sqrt(color);
        } else {
            vec3 lo = color * 12.92;
            vec3 hi = 1.055 * pow(color, vec3(1.0 / 2.4)) - 0.055;
            color = mix(hi, lo, step(color, vec3(0.0031308)));
        }
    }

    FragColor = vec4(color, 1.0);
}
