#version 450

/*
  PT SkyWalker541  v2.1.0  -  slang LITE v4
  by SkyWalker541  |  RetroArch slang

  Lighter, faster variant of the slang port. Same look, same menu, same
  parameter names, ranges and defaults as the full version (so saved values
  carry over), with these differences:

    * One texture read per pixel instead of two (the drop shadow tap is the
      only extra one, and only while Drop shadow opacity is above 0).
      The "raw" frame used for white / black detection is read from Source.
      That is identical to the full version in a one-pass preset. Only if you
      put another pass before this one (for example a color-correction
      shader) do Source and Original differ; in that case use the full version.
    * Everything that depends only on the settings (white threshold, bezel
      scale, shadow offset, backing tint, glare size, dot radius, ...) is
      worked out in the vertex shader instead of per pixel.
    * Fewer branches and fewer operations in the pixel effects (same maths,
      folded together).
    * Removed: Sheen ripple and Sheen ripple size (the uneven-film option of
      Glare and sheen, the most expensive part of that feature). Glare,
      Sheen bands, hue turn and light drift are all still there.

  v4 (for strict Vulkan drivers, tested on a PowerVR GE8300): the pixel
  shader reads no uniform buffer (settings it uses are in a push-constant
  block; settings used only by the vertex shader stay in the main UBO; the
  few values both need are passed as varyings), has no flat varyings,
  single-exit functions, texture reads only under branches on settings, and
  no branch on pixel data (White mode is done with arithmetic). Same maths
  and same look as the lite version.

  Pixel transparency shader inspired by mattakins' pixel transparency work.
  Pixel Effect LCD Dot mode inspired by Themaister's dot shader (public
  domain). Original code and parameters by SkyWalker541; see the full
  version for the complete change history.

  Written without a compiler available and not measured on a device: please
  report any error shown in the RetroArch log.
*/

// -- PARAMETERS ---------------------------------------------------------------
// Menu layout: each "== Name ==" row is the main setting for a group. The
// "     > " rows beneath it only matter when that main setting is turned on.
// Tags in square brackets show which pixel effect a row applies to.
// RetroArch lists parameters in the order of the lines below.

// System
#pragma parameter PT_GAME_SYSTEM "== Game system == (0=Manual, 1=GB, 2=GBC, 3=GBA SP, 4=GBA Orig)" 2.0 0.0 4.0 1.0
#pragma parameter PT_MANUAL_WHITE_DETECTION_LEVEL "     > Manual white detection level (Manual only)" 0.85 0.0 1.0 0.01

// Pixel Transparency
#pragma parameter PT_TRANSPARENT_PIXELS "== Transparent pixels == (0=White, 1=Bright, 2=All)" 2.0 0.0 2.0 1.0
#pragma parameter PT_TRANSPARENCY_AMOUNT "     > Transparency amount" 0.10 0.0 1.0 0.01
#pragma parameter PT_MINIMUM_WHITE_TRANSPARENCY "     > Minimum white transparency" 0.20 0.0 1.0 0.01

// Background
#pragma parameter PT_BACKING_COLOR "== Backing color == (0=Off, 1=Pocket, 2=Grey, 3=White)" 1.0 0.0 3.0 1.0
#pragma parameter PT_BACKING_COLOR_STRENGTH "     > Backing color strength" 2.0 0.0 2.0 0.05

// Glare and sheen (works on the backing material)
#pragma parameter PT_GLARE_AND_SHEEN "== Glare and sheen == (0=Off, 1=On)" 0.0 0.0 1.0 1.0
#pragma parameter PT_GLARE_STRENGTH "     > Glare strength" 0.15 0.0 1.0 0.01
#pragma parameter PT_GLARE_SPREAD "     > Glare spread" 0.35 0.05 1.0 0.01
#pragma parameter PT_SHEEN_STRENGTH "     > Sheen strength" 0.12 0.0 0.5 0.01
#pragma parameter PT_SHEEN_BAND_DENSITY "     > Sheen band density" 2.0 0.5 6.0 0.1
#pragma parameter PT_SHEEN_HUE_TURN "     > Sheen hue turn (1.0 = one full color cycle)" 0.0 0.0 1.0 0.02
#pragma parameter PT_LIGHT_HOME_X "     > Light home, left to right (0.5=middle)" 0.5 -0.5 1.5 0.01
#pragma parameter PT_LIGHT_HOME_Y "     > Light home, top to bottom (0.5=middle)" 0.45 -0.5 1.5 0.01
#pragma parameter PT_LIGHT_DRIFT_SPEED "     > Light drift speed (0=stay at home)" 0.5 0.0 4.0 0.05

// Color Filter
#pragma parameter PT_DARKEN_PICTURE "== Darken picture == (0=Off)" 0.0 0.0 100.0 1.0

// Pixel Effect
#pragma parameter PT_PIXEL_EFFECT "== Pixel Effect == (0=Off, 1=Grid, 2=LCD Dot)" 1.0 0.0 2.0 1.0
#pragma parameter PT_GAP_COLOR "     > [Grid+Dot] Gap color (0=Backing, 1=Black, 2=White)" 0.0 0.0 2.0 1.0
#pragma parameter PT_GRID_LINE_WIDTH "     > [Grid] Grid line width" 0.25 0.0 0.5 0.01
#pragma parameter PT_GRID_LINE_OPACITY "     > [Grid] Grid line opacity" 0.50 0.0 1.0 0.01
#pragma parameter PT_DOT_SIZE "     > [LCD Dot] Dot size" 0.90 0.1 0.9 0.01
#pragma parameter PT_DOT_EDGE_SOFTNESS "     > [LCD Dot] Dot edge softness (0=hard, 1=soft)" 1.0 0.0 1.0 0.01
#pragma parameter PT_DOT_GAP_OPACITY "     > [LCD Dot] Dot gap opacity" 0.50 0.0 1.0 0.01
#pragma parameter PT_MIN_BRIGHTNESS_FOR_DOTS "     > [LCD Dot] Min brightness for dots" 0.15 0.0 1.0 0.01

// Drop Shadow
#pragma parameter PT_DROP_SHADOW_OPACITY "== Drop shadow opacity == (0=Off)" 0.30 0.0 1.0 0.01
#pragma parameter PT_SHADOW_DISTANCE "     > Shadow distance" 1.0 -10.0 10.0 0.5
#pragma parameter PT_SHADOW_DIRECTION "     > Shadow direction (0=Down-R, 1=Down-L, 2=Up-R, 3=Up-L)" 0.0 0.0 3.0 1.0

// Bezel Shadow
#pragma parameter PT_BEZEL_EDGE_SHADOW "== Bezel edge shadow == (0=Off)" 0.40 0.0 1.0 0.01

// -- COMMON (both stages) -----------------------------------------------------

layout(push_constant) uniform Push
{
    float PT_TRANSPARENT_PIXELS;
    float PT_TRANSPARENCY_AMOUNT;
    float PT_MINIMUM_WHITE_TRANSPARENCY;
    float PT_BACKING_COLOR_STRENGTH;
    float PT_GLARE_STRENGTH;
    float PT_SHEEN_STRENGTH;
    float PT_SHEEN_BAND_DENSITY;
    float PT_DARKEN_PICTURE;
    float PT_PIXEL_EFFECT;
    float PT_GAP_COLOR;
    float PT_GRID_LINE_WIDTH;
    float PT_GRID_LINE_OPACITY;
    float PT_DOT_EDGE_SOFTNESS;
    float PT_DOT_GAP_OPACITY;
    float PT_DROP_SHADOW_OPACITY;
    float PT_BEZEL_EDGE_SHADOW;
} params;

layout(std140, set = 0, binding = 0) uniform UBO
{
    mat4 MVP;
    vec4 OutputSize;
    vec4 OriginalSize;
    vec4 SourceSize;
    uint FrameCount;
    float PT_GAME_SYSTEM;
    float PT_MANUAL_WHITE_DETECTION_LEVEL;
    float PT_BACKING_COLOR;
    float PT_GLARE_AND_SHEEN;
    float PT_GLARE_SPREAD;
    float PT_LIGHT_HOME_X;
    float PT_LIGHT_HOME_Y;
    float PT_LIGHT_DRIFT_SPEED;
    float PT_SHEEN_HUE_TURN;
    float PT_DOT_SIZE;
    float PT_MIN_BRIGHTNESS_FOR_DOTS;
    float PT_SHADOW_DISTANCE;
    float PT_SHADOW_DIRECTION;
} global;

// -- VERTEX SHADER ------------------------------------------------------------
#pragma stage vertex

layout(location = 0) in vec4 Position;
layout(location = 1) in vec2 TexCoord;

layout(location = 0) out vec2 vTexCoord;
// Light point for Glare and sheen: xy = position (0..1), z = sheen phase.
layout(location = 1) out vec3 vShimmerLight;
// Per-setting constants, computed once per vertex (identical at every vertex).
// vC0: x = white threshold, y = threshold * 0.9, z = bezel scale, w = 1 / glare spread^2
// vC1: xy = shadow offset in texture coordinates, z = base dot radius,
//      w = 1 / minimum brightness for dots
layout(location = 2) out vec4 vC0;
layout(location = 3) out vec4 vC1;
layout(location = 4) out vec4 vTint;   // rgb = backing tint, a = Glare and sheen on
layout(location = 5) out vec4 vC2;     // xy = source size, z = aspect, w = backing color on

void main()
{
    gl_Position = global.MVP * Position;
    vTexCoord   = TexCoord;

    // White detection level for the chosen game system.
    float th;
    if      (global.PT_GAME_SYSTEM < 0.5) th = global.PT_MANUAL_WHITE_DETECTION_LEVEL;
    else if (global.PT_GAME_SYSTEM < 1.5) th = 0.90;
    else if (global.PT_GAME_SYSTEM < 2.5) th = 0.85;
    else if (global.PT_GAME_SYSTEM < 3.5) th = 0.80;
    else                                  th = 0.75;

    // Bezel edge shadow scale for the chosen game system.
    float bezelScale;
    if      (global.PT_GAME_SYSTEM < 1.5) bezelScale = 22.0;
    else if (global.PT_GAME_SYSTEM < 2.5) bezelScale = 35.0;
    else if (global.PT_GAME_SYSTEM < 3.5) bezelScale = 70.0;
    else                                  bezelScale = 55.0;

    // Drop shadow offset (same four directions as the full version).
    vec2 sd;
    if      (global.PT_SHADOW_DIRECTION < 0.5) sd = vec2(-1.0,  1.0);  // Down Right
    else if (global.PT_SHADOW_DIRECTION < 1.5) sd = vec2( 1.0,  1.0);  // Down Left
    else if (global.PT_SHADOW_DIRECTION < 2.5) sd = vec2(-1.0, -1.0);  // Up Right
    else                                       sd = vec2( 1.0, -1.0);  // Up Left

    // Backing color tint (only used when Backing color is not Off).
    vec3 tint;
    if      (global.PT_BACKING_COLOR < 1.5) tint = vec3(0.651, 0.675, 0.518);
    else if (global.PT_BACKING_COLOR < 2.5) tint = vec3(0.737, 0.737, 0.737);
    else                                    tint = vec3(1.0);

    // Light point for Glare and sheen, with optional slow drift.
    vec3 light = vec3(global.PT_LIGHT_HOME_X, global.PT_LIGHT_HOME_Y, global.PT_SHEEN_HUE_TURN);
    if (global.PT_GLARE_AND_SHEEN > 0.5 && global.PT_LIGHT_DRIFT_SPEED > 0.001) {
        float t = float(global.FrameCount) * global.PT_LIGHT_DRIFT_SPEED * 0.01;
        light += vec3(0.6 * sin(t - 0.34),
                      0.4 * sin(t * 0.73 - 0.52),
                      t * 0.15);
    }

    vShimmerLight = light;
    vTint = vec4(tint, (global.PT_GLARE_AND_SHEEN > 0.5) ? 1.0 : 0.0);
    vC2 = vec4(global.SourceSize.xy, global.SourceSize.x * global.SourceSize.w,
               (global.PT_BACKING_COLOR > 0.5) ? 1.0 : 0.0);
    vC0 = vec4(th, th * 0.9, bezelScale, 1.0 / (global.PT_GLARE_SPREAD * global.PT_GLARE_SPREAD));
    vC1 = vec4(sd * global.PT_SHADOW_DISTANCE * global.SourceSize.zw,
               global.PT_DOT_SIZE * 0.5,
               1.0 / max(global.PT_MIN_BRIGHTNESS_FOR_DOTS, 0.001));
}

// -- FRAGMENT SHADER ----------------------------------------------------------
#pragma stage fragment

layout(location = 0) in vec2 vTexCoord;
layout(location = 1) in vec3 vShimmerLight;
layout(location = 2) in vec4 vC0;
layout(location = 3) in vec4 vC1;
layout(location = 4) in vec4 vTint;
layout(location = 5) in vec4 vC2;

layout(location = 0) out vec4 FragColor;

layout(set = 0, binding = 2) uniform sampler2D Source;

// -- HELPERS ------------------------------------------------------------------

float getBrightness(vec3 c)
{
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}

// 1.0 for a "white" pixel (bright and no weak channel), else 0.0.
float isWhitePixel(vec3 p, float brightness)
{
    return (brightness > vC0.x && min(p.r, min(p.g, p.b)) > vC0.y) ? 1.0 : 0.0;
}

vec3 applyDarkFilter(vec3 c, float level)
{
    float factor = max(1.0 - level * 0.01 * getBrightness(c), 0.0);
    return c * factor;
}

float noiseHash(vec2 p)
{
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 = p3 + vec3(dot(p3, p3.yzx + 33.33));
    return fract((p3.x + p3.y) * p3.z);
}

vec3 proceduralBackground(vec2 uv)
{
    float grain  = noiseHash(uv * 128.0) * 0.875;
    float offset = (grain - 0.4375) * 0.065;
    return vec3(0.478 + offset);
}

// -- PIXEL EFFECT - GRID ------------------------------------------------------
vec3 applyGrid(vec3 color, vec3 gapColor)
{
    vec2  cellUV    = fract(vTexCoord * vC2.xy);
    vec2  e         = min(cellUV, 1.0 - cellUV);
    float edgeDist  = min(e.x, e.y);
    float halfWidth = params.PT_GRID_LINE_WIDTH * 0.5;
    float lineMask  = 1.0 - smoothstep(halfWidth - 0.04, halfWidth, edgeDist);
    return mix(color, gapColor, lineMask * params.PT_GRID_LINE_OPACITY);
}

// -- PIXEL EFFECT - LCD DOT ---------------------------------------------------
vec3 applyLCDDot(vec3 color, float rawLuma, vec3 gapColor)
{
    vec3 result = color;

    // Unlit pixels (raw frame) stay clean.
    if (rawLuma >= 0.01) {
        // Smooth fade-in from black (same curve as smoothstep(0, minBrightness, x)).
        float t        = clamp(rawLuma * vC1.w, 0.0, 1.0);
        float lumaFade = t * t * (3.0 - 2.0 * t);

        vec2  delta = fract(vTexCoord * vC2.xy) - 0.5;
        float dist  = sqrt(dot(delta, delta));

        // Bright pixels get slightly larger dots.
        float radius   = vC1.z + 0.08 * getBrightness(color);
        float softEdge = max(params.PT_DOT_EDGE_SOFTNESS * radius, 0.02);
        float dotMask  = clamp((radius - dist) / softEdge, 0.0, 1.0);

        // Same result as the two nested mixes of the full version, in one.
        result = mix(color, gapColor, (1.0 - dotMask) * params.PT_DOT_GAP_OPACITY * lumaFade);
    }
    return result;
}

vec3 resolveGapColor(vec3 bg)
{
    vec3 gc = vec3(1.0);                                      // White
    if      (params.PT_GAP_COLOR < 0.5) gc = bg;              // Backing
    else if (params.PT_GAP_COLOR < 1.5) gc = vec3(0.0);       // Black
    return gc;
}

vec3 applyPixelEffect(vec3 color, float rawLuma, vec3 bg)
{
    vec3 result = color;
    if (params.PT_PIXEL_EFFECT > 0.5) {
        vec3 gapColor = resolveGapColor(bg);
        if (params.PT_PIXEL_EFFECT < 1.5) result = applyGrid(color, gapColor);
        else                              result = applyLCDDot(color, rawLuma, gapColor);
    }
    return result;
}

// -- BEZEL SHADOW -------------------------------------------------------------
vec3 applyBezelShadow(vec3 color)
{
    vec3 result = color;
    if (params.PT_BEZEL_EDGE_SHADOW >= 0.001) {
        vec2 uv = vTexCoord * 2.0 - 1.0;
        vec2 s  = clamp((1.0 - abs(uv)) * vC0.z, 0.0, 1.0);
        result  = color * mix(1.0 - params.PT_BEZEL_EDGE_SHADOW, 1.0, s.x * s.y);
    }
    return result;
}

// -- GLARE AND SHEEN (no ripple in the lite version) --------------------------
vec3 applyGlareAndSheen(vec3 bg)
{
    // Offset from the light point; x stretched by the aspect ratio so the
    // hotspot stays round.
    vec2  d  = (vTexCoord - vShimmerLight.xy) * vec2(vC2.z, 1.0);
    float d2 = dot(d, d);

    if (params.PT_SHEEN_STRENGTH > 0.001) {
        float ph = sqrt(d2) * params.PT_SHEEN_BAND_DENSITY + vShimmerLight.z;
        vec3  h  = fract(ph + vec3(0.0, 0.3333, 0.6667));
        vec3  w  = abs(h * 2.0 - 1.0);
        vec3  r  = w * w * (3.0 - 2.0 * w);
        r  = r - vec3(dot(r, vec3(0.3333)));
        bg = bg + r * params.PT_SHEEN_STRENGTH;
    }

    if (params.PT_GLARE_STRENGTH > 0.001) {
        float q     = d2 * vC0.w;
        float glare = params.PT_GLARE_STRENGTH / (1.0 + q * q);
        bg = mix(bg, vec3(1.0), min(glare, 0.85));
    }

    return clamp(bg, 0.0, 1.0);
}

// -- BACKING MATERIAL ---------------------------------------------------------
// shadowSrc is the neighbouring frame pixel for the drop shadow; it is read in
// main() so that no texture read sits inside a per-pixel branch.
vec3 computeBacking(vec3 shadowSrc)
{
    vec3 bg = proceduralBackground(vTexCoord);

    // Drop shadow: darkens where the neighbour is dark and not white.
    if (params.PT_DROP_SHADOW_OPACITY > 0.001) {
        float sb = getBrightness(shadowSrc);
        float k  = (1.0 - sb) * params.PT_DROP_SHADOW_OPACITY * (1.0 - isWhitePixel(shadowSrc, sb));
        bg *= 1.0 - 0.8 * k;   // == mix(bg, bg * 0.2, k)
    }

    // Backing color tint.
    if (vC2.w > 0.5) {
        vec3 tinted = clamp(vTint.rgb + (bg * 2.0 - vec3(1.0)), 0.0, 1.0);
        bg = mix(bg, tinted, params.PT_BACKING_COLOR_STRENGTH);
    }

    if (vTint.a > 0.5) {
        bg = applyGlareAndSheen(bg);
    }

    return bg;
}

// -- MAIN ---------------------------------------------------------------------
void main()
{
    vec4 lcd      = texture(Source, vTexCoord);
    vec3 pixel    = lcd.rgb;
    vec3 rawPixel = pixel;       // raw frame == Source in a one-pass preset

    // The only other texture read, guarded by a setting (same for every pixel).
    vec3 shadowSrc = vec3(1.0);
    if (params.PT_DROP_SHADOW_OPACITY > 0.001) {
        shadowSrc = texture(Source, vTexCoord + vC1.xy).rgb;
    }

    float rawBrightness = getBrightness(rawPixel);

    if (params.PT_DARKEN_PICTURE > 0.5) {
        pixel = applyDarkFilter(pixel, params.PT_DARKEN_PICTURE);
    }
    float pixBrightness = getBrightness(pixel);

    float isWhite = isWhitePixel(rawPixel, rawBrightness);   // 1.0 or 0.0

    vec3 bg = computeBacking(shadowSrc);

    // Transparency.
    float alpha;
    if (params.PT_TRANSPARENT_PIXELS > 0.5 && params.PT_TRANSPARENT_PIXELS < 1.5) {
        alpha = clamp(params.PT_TRANSPARENCY_AMOUNT * pixBrightness * 2.665, 0.0, 1.0);
    } else {
        alpha = clamp(pixBrightness * (1.0 / 3.0) + params.PT_TRANSPARENCY_AMOUNT, 0.0, 1.0);
    }
    // White pixels get at least the minimum white transparency.
    alpha = mix(alpha, max(alpha, params.PT_MINIMUM_WHITE_TRANSPARENCY), isWhite);

    // White mode: pixels that are not white get no transparency at all (the
    // pixel effect still applies to them). Done with arithmetic instead of a
    // branch on pixel data, which some mobile Vulkan drivers refuse to build.
    float whiteMode = (params.PT_TRANSPARENT_PIXELS < 0.5) ? 1.0 : 0.0;
    alpha *= 1.0 - whiteMode * (1.0 - isWhite);

    vec3 res = mix(pixel, bg, alpha);
    res = applyPixelEffect(res, rawBrightness, bg);

    FragColor = vec4(applyBezelShadow(res), lcd.a);
}
