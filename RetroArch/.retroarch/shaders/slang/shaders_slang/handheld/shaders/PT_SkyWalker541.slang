#version 450

/*
  PT SkyWalker541  v2.1.0
  by SkyWalker541  |  RetroArch GLSL

  Pixel transparency shader inspired by mattakins' pixel transparency work.
  Restores GB/GBC/GBA backing material appearance on white/bright pixels.

  Pixel Effect LCD Dot mode inspired by Themaister's dot shader
  (public domain).

  v1.7.0 - replaced PT_PIXEL_BORDER with unified Pixel Effect system:
            Grid, LCD Dot (Gaussian falloff), CRT Phosphor (9-sample
            neighbourhood, RGB subpixels, scanlines, bloom). All effect
            parameters strictly gated to their own mode for minimum cost
            when not selected.

  v1.7.1 - added Black Level Threshold parameter shared by LCD Dot and
            CRT Phosphor modes. Black detection uses the raw input frame
            before color correction so unlit pixels remain clean regardless
            of emulator color settings. Hard gate on truly black pixels
            ensures clean blacks at zero cost regardless of threshold value.

  v1.8.0 - added PT_GAP_GRID_COLOR and PT_GAP_GRID_COLOR_INTENSITY parameters.
            Gap / Grid color applies to Grid, LCD Dot, and CRT Phosphor modes.
            Backing Texture option uses the already-computed bg value at zero
            extra cost. Black and White options use PT_GAP_GRID_COLOR_INTENSITY
            for opacity control. Removed Dot brightness compensation and
            Phosphor brightness comp parameters - these were designed to recover
            brightness lost to pure black gaps. PT_GAP_GRID_COLOR now solves
            this at the source making compensation redundant. Also renamed all
            parameter code names to closely match their menu label names.
            Added PT_SHADOW_DIRECTION parameter - lets the user choose from
            four drop shadow directions (Down Right, Down Left, Up Right,
            Up Left). Default is Down Right. Corrected shadow offset direction
            to cast down and to the right by default.

  v2.0.0 - major release (supersedes the unreleased 1.8.1 work). Parameter
            code names changed, so saved presets from 1.x fall back to the
            default values and should be re-saved. Removed CRT Phosphor mode
            (it does not apply to the reflective LCD systems this shader
            targets) and made the shader safer on low-end / strict GLSL ES
            drivers.
            * Pixel Effect now has three modes: Off, Grid, LCD Dot.
            * Removed all PT_PHOSPHOR_* parameters.
            * Menu labels renamed to say plainly what each setting does.
            * Menu reorganised: each group has a "== Name ==" main row with its
              dependent settings indented beneath it, and effect-specific rows
              tagged [Grid], [LCD Dot] or [Grid+Dot].
            * Code names now match the menu labels (old -> new):
                PT_SYSTEM                        -> PT_GAME_SYSTEM
                PT_MANUAL_SENSITIVITY_THRESHOLD  -> PT_MANUAL_WHITE_DETECTION_LEVEL
                PT_PIXEL_MODE                    -> PT_TRANSPARENT_PIXELS
                PT_BASE_TRANSPARENCY_AMOUNT      -> PT_TRANSPARENCY_AMOUNT
                PT_WHITE_PIXEL_MIN_TRANSPARENCY  -> PT_MINIMUM_WHITE_TRANSPARENCY
                PT_BACKGROUND_TINT               -> PT_BACKING_COLOR
                PT_TINT_INTENSITY                -> PT_BACKING_COLOR_STRENGTH
                PT_DARK_COLOR_FILTER             -> PT_DARKEN_PICTURE
                PT_GRID_WIDTH                    -> PT_GRID_LINE_WIDTH (now a real line width)
                PT_DOT_SHARPNESS                 -> PT_DOT_EDGE_SOFTNESS (new range and meaning)
                PT_BLACK_LEVEL_THRESHOLD         -> PT_MIN_BRIGHTNESS_FOR_DOTS
                PT_GAP_GRID_COLOR                -> PT_GAP_COLOR
                PT_GAP_GRID_COLOR_INTENSITY      -> split into PT_GRID_LINE_OPACITY and
                                                    PT_DOT_GAP_OPACITY
                PT_SHADOW_OPACITY                -> PT_DROP_SHADOW_OPACITY
                PT_SHADOW_OFFSET                 -> PT_SHADOW_DISTANCE
                PT_BEZEL_SHADOW_STRENGTH         -> PT_BEZEL_EDGE_SHADOW
              Presets that saved an old name fall back to the default value.
            * Backing gap fix: with Gap color = Backing, gaps around non-white
              pixels in White mode used to come out black. They now use the
              real backing color, built by a shared computeBacking() function
              that white pixels use too (their result is unchanged).
            * Grid reworked: Grid line width is now a real line thickness, and
              Grid has its own opacity (PT_GRID_LINE_OPACITY).
              Width is a fraction of one game pixel. With integer scaling at
              N times, one screen pixel is 1/N of a game pixel, so very thin
              widths (roughly below 1/N) fade out or do not show.
            * LCD Dot reworked: Dot edge softness (formerly Dot sharpness) sets
              how soft the dot's edge is (0 = hard edge, 1 = soft, which
              matches the old default look), and LCD Dot has its own opacity
              (PT_DOT_GAP_OPACITY).
              The shared gap strength setting no longer exists.
            * New defaults: Game system GBC, Transparent pixels All, Transparency
              amount 0.10, Backing color strength 2.0, Grid line width 0.25,
              Grid line opacity 0.50, Dot size 0.90, Dot gap opacity 0.50.
            * Vertex shader now passes only TEX0, texel and orig_coord
              (3 varyings instead of 8).
            * Source is now pure ASCII (box-drawing characters, em dashes and
              arrows removed from comments) - some mobile GLSL compilers
              reject non-ASCII bytes even inside comments.
            * Guarded smoothstep() against a zero Black Level Threshold
              (undefined behaviour when both edges are equal).
            * Fallback #define defaults now match the #pragma defaults.

  v2.0.1 - fixes only; no parameter names, ranges or defaults changed, so
            presets saved with 2.0.0 keep working.
            * The Shadow direction menu label was 74 characters. RetroArch
              rejects a parameter label longer than 63 characters,
              and on builds that enforce this the shader's parameters did not
              appear at all. The label is now
              "Shadow direction (0=Down-R, 1=Down-L, 2=Up-R, 3=Up-L)".
            * Fragment precision statement now comes before the FragColor
              output (required by GLSL ES 3.00 / GLES3 contexts, where an
              output without a precision qualifier fails to compile).

  v2.1.0 - new optional feature: Glare and sheen. It is OFF by default, so
            output is identical to 2.0.1 until the user turns it on, and
            settings saved with 2.0.x keep working (no parameter was renamed,
            removed or changed).
            * New menu group "== Glare and sheen ==" (11 parameters), placed
              under Backing color because it only changes the backing material:
              the transparent areas, and the gaps when Gap color = Backing.
            * Glare: a soft white hotspot around a light point.
            * Sheen: a faint rainbow tint in bands around the light point, like
              the colored sheen of an LCD's polarizer film in sunlight.
            * Light home (left to right, top to bottom) sets where the light
              sits. With Light drift speed above 0 it wanders slowly around
              that point with the frame counter; at 0 it stays at home. It is
              worked out in the vertex shader (new varying shimmerLight).
            * Sheen hue turn shifts the rainbow colors. Sheen ripple (and its
              size) makes the bands uneven, like uneven film.
            * Per-pixel cost with the feature On: about 50 scalar ops, one
              square root and two reciprocals, plus about 25 more only while
              Sheen ripple is above 0. No texture reads, no noise function and
              no trig in the pixel shader. With the master switch Off the cost
              is one branch on a uniform. Not measured on a device.
            * The feature is a matter of taste: adjust it to your liking, or
              leave it Off.
            * Original code written for this shader; no code from other
              shaders. No tilt sensor input.
            * Adds one varying (4 in total) and 11 parameters (31 in total).

  slang port  - converted from the GLSL v2.1.0 original and rewritten for
  strict mobile Vulkan drivers (built and tested step by step on a PowerVR
  GE8300).
            * Same look and behaviour as the GLSL version. All 31 parameter
              names, ranges and defaults are unchanged, so values saved in
              presets carry over.
            * Source replaces Texture and Original replaces OrigTexture. slang
              textures are never padded, so the GLSL coordinate rescaling
              collapses to the plain texture coordinate.
            * The pixel shader reads no uniform buffer: the settings it uses
              are in a push-constant block, the settings used only by the
              vertex shader stay in the main UBO, and the few values both need
              (source size, aspect, backing tint, on/off flags, thresholds,
              shadow offset) are computed in the vertex shader and passed as
              varyings.
            * White mode is done with arithmetic, not with a branch on pixel
              data (identical result); functions have a single exit.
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
#pragma parameter PT_SHEEN_RIPPLE "     > Sheen ripple (0=smooth bands)" 0.0 0.0 1.0 0.05
#pragma parameter PT_SHEEN_RIPPLE_SIZE "     > Sheen ripple size" 0.6 0.1 3.0 0.05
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
    float PT_SHEEN_RIPPLE;
    float PT_SHEEN_RIPPLE_SIZE;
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
    vC1 = vec4(sd * global.PT_SHADOW_DISTANCE * global.OriginalSize.zw,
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
layout(set = 0, binding = 3) uniform sampler2D Original;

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

// -- GLARE AND SHEEN  --------------------------
vec3 applyGlareAndSheen(vec3 bg)
{
    // Offset from the light point; x stretched by the aspect ratio so the
    // hotspot stays round.
    vec2  d  = (vTexCoord - vShimmerLight.xy) * vec2(vC2.z, 1.0);
    float d2 = dot(d, d);

    if (params.PT_SHEEN_STRENGTH > 0.001) {
        float ph = sqrt(d2) * params.PT_SHEEN_BAND_DENSITY + vShimmerLight.z;
        if (params.PT_SHEEN_RIPPLE > 0.001) {
            // Uneven bands: three smoothed triangle waves at unrelated angles
            // and spacings push the band phase around (uneven film look).
            float f  = 3.0 / params.PT_SHEEN_RIPPLE_SIZE;
            vec2  u  = vTexCoord * f;
            vec3  t3 = abs(fract(vec3(u.x * 1.00 + u.y * 0.37,
                                      u.y * 1.13 - u.x * 0.61 + 0.31,
                                      u.x * 0.43 - u.y * 1.71 + 0.72)) * 2.0 - 1.0);
            t3 = t3 * t3 * (3.0 - 2.0 * t3);
            ph += (t3.x + t3.y + t3.z - 1.5) * params.PT_SHEEN_RIPPLE * 0.45;
        }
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
    vec3 rawPixel = texture(Original, vTexCoord).rgb;   // raw frame, before any earlier pass

    // The only other texture read, guarded by a setting (same for every pixel).
    vec3 shadowSrc = vec3(1.0);
    if (params.PT_DROP_SHADOW_OPACITY > 0.001) {
        shadowSrc = texture(Original, vTexCoord + vC1.xy).rgb;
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
