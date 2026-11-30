/*
  PT SkyWalker541  v2.1.0  -  GLSL LITE
  by SkyWalker541  |  RetroArch GLSL

  Lighter, faster variant of the GLSL shader. Same look, same menu, same
  parameter names, ranges and defaults as the full version (so saved values
  carry over), with these differences:

    * One texture read per pixel instead of two (the drop shadow tap is the
      only extra one, and only while Drop shadow opacity is above 0).
      The "raw" frame used for white / black detection is read from Texture.
      That is identical to the full version in a one-pass preset. Only if you
      put another pass before this one (for example a color-correction
      shader) do Texture and OrigTexture differ; in that case set
      LITE_USE_ORIGINAL_FRAME to 1 just below.
    * Everything that depends only on the settings (white threshold, bezel
      scale, shadow offset, backing tint, glare size, dot radius, texture
      coordinate scaling, aspect ratio) is worked out in the vertex shader
      instead of per pixel.
    * Fewer branches and fewer operations in the pixel effects (same maths,
      folded together). White mode is done with arithmetic instead of a branch
      on pixel data (identical result), which also suits strict mobile GPU
      drivers.
    * Removed: Sheen ripple and Sheen ripple size (the uneven-film option of
      Glare and sheen, the most expensive part of that feature). Glare,
      Sheen bands, hue turn and light drift are all still there.

  Pixel transparency shader inspired by mattakins' pixel transparency work.
  Pixel Effect LCD Dot mode inspired by Themaister's dot shader (public
  domain). Original code and parameters by SkyWalker541; see the full
  version for the complete change history.

  Written without a compiler available and not measured on a device: please
  report any error shown in the RetroArch log.
*/

// 0 = read the raw frame from Texture (one tap, fastest)
// 1 = read it from OrigTexture (needed only if another pass runs before this one)
#define LITE_USE_ORIGINAL_FRAME 0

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

// -- VERTEX SHADER ------------------------------------------------------------
#if defined(VERTEX)

#if __VERSION__ >= 130
#define COMPAT_VARYING    out
#define COMPAT_ATTRIBUTE  in
#define COMPAT_TEXTURE    texture
#else
#define COMPAT_VARYING    varying
#define COMPAT_ATTRIBUTE  attribute
#define COMPAT_TEXTURE    texture2D
#endif

#ifdef GL_ES
#define COMPAT_PRECISION mediump
#define COMPAT_HIGHP     highp
#else
#define COMPAT_PRECISION
#define COMPAT_HIGHP
#endif

COMPAT_ATTRIBUTE vec4 VertexCoord;
COMPAT_ATTRIBUTE vec4 TexCoord;

// vCoord : xy = texture coordinate, zw = the same scaled to the picture (0..1)
// vLight : xyz = light point for Glare and sheen (xy position, z sheen phase),
//          w = aspect ratio of the picture
// vC0    : x = white threshold, y = threshold * 0.9, z = bezel scale,
//          w = 1 / glare spread^2
// vC1    : xy = shadow offset in texture coordinates, z = base dot radius,
//          w = 1 / minimum brightness for dots
// vTint  : backing color tint
COMPAT_VARYING   vec4 vCoord;
COMPAT_VARYING   vec4 vLight;
COMPAT_VARYING   vec4 vC0;
COMPAT_VARYING   vec4 vC1;
COMPAT_VARYING   vec3 vTint;

uniform mat4 MVPMatrix;
uniform COMPAT_PRECISION vec2 TextureSize;
uniform COMPAT_PRECISION vec2 InputSize;
uniform COMPAT_HIGHP int FrameCount;

// Parameters the vertex stage needs. Declared with the same precision as the
// fragment stage, because a uniform shared by both stages must match.
#ifdef PARAMETER_UNIFORM
uniform COMPAT_PRECISION float PT_GAME_SYSTEM;
uniform COMPAT_PRECISION float PT_MANUAL_WHITE_DETECTION_LEVEL;
uniform COMPAT_PRECISION float PT_BACKING_COLOR;
uniform COMPAT_PRECISION float PT_GLARE_AND_SHEEN;
uniform COMPAT_PRECISION float PT_GLARE_SPREAD;
uniform COMPAT_PRECISION float PT_LIGHT_HOME_X;
uniform COMPAT_PRECISION float PT_LIGHT_HOME_Y;
uniform COMPAT_PRECISION float PT_LIGHT_DRIFT_SPEED;
uniform COMPAT_PRECISION float PT_SHEEN_HUE_TURN;
uniform COMPAT_PRECISION float PT_DOT_SIZE;
uniform COMPAT_PRECISION float PT_MIN_BRIGHTNESS_FOR_DOTS;
uniform COMPAT_PRECISION float PT_SHADOW_DISTANCE;
uniform COMPAT_PRECISION float PT_SHADOW_DIRECTION;
#else
#define PT_GAME_SYSTEM                     2.0
#define PT_MANUAL_WHITE_DETECTION_LEVEL    0.85
#define PT_BACKING_COLOR                   1.0
#define PT_GLARE_AND_SHEEN                 0.0
#define PT_GLARE_SPREAD                    0.35
#define PT_LIGHT_HOME_X                    0.5
#define PT_LIGHT_HOME_Y                    0.45
#define PT_LIGHT_DRIFT_SPEED               0.5
#define PT_SHEEN_HUE_TURN                  0.0
#define PT_DOT_SIZE                        0.90
#define PT_MIN_BRIGHTNESS_FOR_DOTS         0.15
#define PT_SHADOW_DISTANCE                 1.0
#define PT_SHADOW_DIRECTION                0.0
#endif

void main()
{
    gl_Position = MVPMatrix * VertexCoord;

    vec2 coord  = TexCoord.xy;
    vec2 gameUV = coord * (TextureSize / InputSize);
    vCoord = vec4(coord, gameUV);

    // White detection level for the chosen game system.
    float th;
    if      (PT_GAME_SYSTEM < 0.5) th = PT_MANUAL_WHITE_DETECTION_LEVEL;
    else if (PT_GAME_SYSTEM < 1.5) th = 0.90;
    else if (PT_GAME_SYSTEM < 2.5) th = 0.85;
    else if (PT_GAME_SYSTEM < 3.5) th = 0.80;
    else                           th = 0.75;

    // Bezel edge shadow scale for the chosen game system.
    float bezelScale;
    if      (PT_GAME_SYSTEM < 1.5) bezelScale = 22.0;
    else if (PT_GAME_SYSTEM < 2.5) bezelScale = 35.0;
    else if (PT_GAME_SYSTEM < 3.5) bezelScale = 70.0;
    else                           bezelScale = 55.0;

    // Drop shadow direction (same four directions as the full version).
    vec2 sd;
    if      (PT_SHADOW_DIRECTION < 0.5) sd = vec2(-1.0,  1.0);  // Down Right
    else if (PT_SHADOW_DIRECTION < 1.5) sd = vec2( 1.0,  1.0);  // Down Left
    else if (PT_SHADOW_DIRECTION < 2.5) sd = vec2(-1.0, -1.0);  // Up Right
    else                                sd = vec2( 1.0, -1.0);  // Up Left

    // Backing color tint (only used when Backing color is not Off).
    vec3 tint;
    if      (PT_BACKING_COLOR < 1.5) tint = vec3(0.651, 0.675, 0.518);
    else if (PT_BACKING_COLOR < 2.5) tint = vec3(0.737, 0.737, 0.737);
    else                             tint = vec3(1.0, 1.0, 1.0);

    // Light point for Glare and sheen, with optional slow drift.
    vec3 light = vec3(PT_LIGHT_HOME_X, PT_LIGHT_HOME_Y, PT_SHEEN_HUE_TURN);
    if (PT_GLARE_AND_SHEEN > 0.5 && PT_LIGHT_DRIFT_SPEED > 0.001) {
        float t = float(FrameCount) * PT_LIGHT_DRIFT_SPEED * 0.01;
        light += vec3(0.6 * sin(t - 0.34),
                      0.4 * sin(t * 0.73 - 0.52),
                      t * 0.15);
    }

    vLight = vec4(light, InputSize.x / InputSize.y);
    vC0    = vec4(th, th * 0.9, bezelScale, 1.0 / (PT_GLARE_SPREAD * PT_GLARE_SPREAD));
    vC1    = vec4(sd * PT_SHADOW_DISTANCE / TextureSize,
                  PT_DOT_SIZE * 0.5,
                  1.0 / max(PT_MIN_BRIGHTNESS_FOR_DOTS, 0.001));
    vTint  = tint;
}

// -- FRAGMENT SHADER ----------------------------------------------------------
#elif defined(FRAGMENT)

#ifdef GL_ES
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
#define COMPAT_PRECISION mediump
#else
#define COMPAT_PRECISION
#endif

#if __VERSION__ >= 130
#define COMPAT_VARYING  in
#define COMPAT_TEXTURE  texture
out COMPAT_PRECISION vec4 FragColor;
#else
#define COMPAT_VARYING  varying
#define FragColor       gl_FragColor
#define COMPAT_TEXTURE  texture2D
#endif

uniform COMPAT_PRECISION vec2 TextureSize;
uniform sampler2D Texture;
#if LITE_USE_ORIGINAL_FRAME
uniform COMPAT_PRECISION vec2 OrigTextureSize;
uniform COMPAT_PRECISION vec2 OrigInputSize;
uniform sampler2D OrigTexture;
#endif

COMPAT_VARYING vec4 vCoord;
COMPAT_VARYING vec4 vLight;
COMPAT_VARYING vec4 vC0;
COMPAT_VARYING vec4 vC1;
COMPAT_VARYING vec3 vTint;

// -- PARAMETER UNIFORMS / FALLBACKS -------------------------------------------
#ifdef PARAMETER_UNIFORM
uniform COMPAT_PRECISION float PT_TRANSPARENT_PIXELS;
uniform COMPAT_PRECISION float PT_TRANSPARENCY_AMOUNT;
uniform COMPAT_PRECISION float PT_MINIMUM_WHITE_TRANSPARENCY;
uniform COMPAT_PRECISION float PT_BACKING_COLOR_STRENGTH;
uniform COMPAT_PRECISION float PT_GLARE_STRENGTH;
uniform COMPAT_PRECISION float PT_SHEEN_STRENGTH;
uniform COMPAT_PRECISION float PT_SHEEN_BAND_DENSITY;
uniform COMPAT_PRECISION float PT_DARKEN_PICTURE;
uniform COMPAT_PRECISION float PT_PIXEL_EFFECT;
uniform COMPAT_PRECISION float PT_GAP_COLOR;
uniform COMPAT_PRECISION float PT_GRID_LINE_WIDTH;
uniform COMPAT_PRECISION float PT_GRID_LINE_OPACITY;
uniform COMPAT_PRECISION float PT_DOT_EDGE_SOFTNESS;
uniform COMPAT_PRECISION float PT_DOT_GAP_OPACITY;
uniform COMPAT_PRECISION float PT_DROP_SHADOW_OPACITY;
uniform COMPAT_PRECISION float PT_BEZEL_EDGE_SHADOW;
uniform COMPAT_PRECISION float PT_BACKING_COLOR;
uniform COMPAT_PRECISION float PT_GLARE_AND_SHEEN;
#else
// Fallback defaults - identical to the parameter defaults above.
#define PT_TRANSPARENT_PIXELS              2.0
#define PT_TRANSPARENCY_AMOUNT             0.10
#define PT_MINIMUM_WHITE_TRANSPARENCY      0.20
#define PT_BACKING_COLOR_STRENGTH          2.0
#define PT_GLARE_STRENGTH                  0.15
#define PT_SHEEN_STRENGTH                  0.12
#define PT_SHEEN_BAND_DENSITY              2.0
#define PT_DARKEN_PICTURE                  0.0
#define PT_PIXEL_EFFECT                    1.0
#define PT_GAP_COLOR                       0.0
#define PT_GRID_LINE_WIDTH                 0.25
#define PT_GRID_LINE_OPACITY               0.50
#define PT_DOT_EDGE_SOFTNESS               1.0
#define PT_DOT_GAP_OPACITY                 0.50
#define PT_DROP_SHADOW_OPACITY             0.30
#define PT_BEZEL_EDGE_SHADOW               0.40
#define PT_BACKING_COLOR                   1.0
#define PT_GLARE_AND_SHEEN                 0.0
#endif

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
    vec2  cellUV    = fract(vCoord.xy * TextureSize);
    vec2  e         = min(cellUV, 1.0 - cellUV);
    float edgeDist  = min(e.x, e.y);
    float halfWidth = PT_GRID_LINE_WIDTH * 0.5;
    float lineMask  = 1.0 - smoothstep(halfWidth - 0.04, halfWidth, edgeDist);
    return mix(color, gapColor, lineMask * PT_GRID_LINE_OPACITY);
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

        vec2  delta = fract(vCoord.xy * TextureSize) - 0.5;
        float dist  = sqrt(dot(delta, delta));

        // Bright pixels get slightly larger dots.
        float radius   = vC1.z + 0.08 * getBrightness(color);
        float softEdge = max(PT_DOT_EDGE_SOFTNESS * radius, 0.02);
        float dotMask  = clamp((radius - dist) / softEdge, 0.0, 1.0);

        // Same result as the two nested mixes of the full version, in one.
        result = mix(color, gapColor, (1.0 - dotMask) * PT_DOT_GAP_OPACITY * lumaFade);
    }
    return result;
}

vec3 resolveGapColor(vec3 bg)
{
    vec3 gc = vec3(1.0);                               // White
    if      (PT_GAP_COLOR < 0.5) gc = bg;              // Backing
    else if (PT_GAP_COLOR < 1.5) gc = vec3(0.0);       // Black
    return gc;
}

vec3 applyPixelEffect(vec3 color, float rawLuma, vec3 bg)
{
    vec3 result = color;
    if (PT_PIXEL_EFFECT > 0.5) {
        vec3 gapColor = resolveGapColor(bg);
        if (PT_PIXEL_EFFECT < 1.5) result = applyGrid(color, gapColor);
        else                       result = applyLCDDot(color, rawLuma, gapColor);
    }
    return result;
}

// -- BEZEL SHADOW -------------------------------------------------------------
vec3 applyBezelShadow(vec3 color)
{
    vec3 result = color;
    if (PT_BEZEL_EDGE_SHADOW >= 0.001) {
        vec2 uv = vCoord.zw * 2.0 - 1.0;
        vec2 s  = clamp((1.0 - abs(uv)) * vC0.z, 0.0, 1.0);
        result  = color * mix(1.0 - PT_BEZEL_EDGE_SHADOW, 1.0, s.x * s.y);
    }
    return result;
}

// -- GLARE AND SHEEN (no ripple in the lite version) --------------------------
vec3 applyGlareAndSheen(vec3 bg)
{
    // Offset from the light point; x stretched by the aspect ratio so the
    // hotspot stays round.
    vec2  d  = (vCoord.zw - vLight.xy) * vec2(vLight.w, 1.0);
    float d2 = dot(d, d);

    if (PT_SHEEN_STRENGTH > 0.001) {
        float ph = sqrt(d2) * PT_SHEEN_BAND_DENSITY + vLight.z;
        vec3  h  = fract(ph + vec3(0.0, 0.3333, 0.6667));
        vec3  w  = abs(h * 2.0 - 1.0);
        vec3  r  = w * w * (3.0 - 2.0 * w);
        r  = r - vec3(dot(r, vec3(0.3333)));
        bg = bg + r * PT_SHEEN_STRENGTH;
    }

    if (PT_GLARE_STRENGTH > 0.001) {
        float q     = d2 * vC0.w;
        float glare = PT_GLARE_STRENGTH / (1.0 + q * q);
        bg = mix(bg, vec3(1.0), min(glare, 0.85));
    }

    return clamp(bg, 0.0, 1.0);
}

// -- BACKING MATERIAL ---------------------------------------------------------
// shadowSrc is the neighbouring frame pixel for the drop shadow; it is read in
// main() so that no texture read sits inside a per-pixel branch.
vec3 computeBacking(vec3 shadowSrc)
{
    vec3 bg = proceduralBackground(vCoord.xy);

    // Drop shadow: darkens where the neighbour is dark and not white.
    if (PT_DROP_SHADOW_OPACITY > 0.001) {
        float sb = getBrightness(shadowSrc);
        float k  = (1.0 - sb) * PT_DROP_SHADOW_OPACITY * (1.0 - isWhitePixel(shadowSrc, sb));
        bg *= 1.0 - 0.8 * k;   // == mix(bg, bg * 0.2, k)
    }

    // Backing color tint.
    if (PT_BACKING_COLOR > 0.5) {
        vec3 tinted = clamp(vTint + (bg * 2.0 - vec3(1.0)), 0.0, 1.0);
        bg = mix(bg, tinted, PT_BACKING_COLOR_STRENGTH);
    }

    if (PT_GLARE_AND_SHEEN > 0.5) {
        bg = applyGlareAndSheen(bg);
    }

    return bg;
}

// -- MAIN ---------------------------------------------------------------------
void main()
{
    vec4 lcd   = COMPAT_TEXTURE(Texture, vCoord.xy);
    vec3 pixel = lcd.rgb;
#if LITE_USE_ORIGINAL_FRAME
    vec2 origCoord = vCoord.zw * (OrigInputSize / OrigTextureSize);
    vec3 rawPixel  = COMPAT_TEXTURE(OrigTexture, origCoord).rgb;
#else
    vec3 rawPixel  = pixel;
#endif

    // The only other texture read, guarded by a setting (same for every pixel).
    vec3 shadowSrc = vec3(1.0);
    if (PT_DROP_SHADOW_OPACITY > 0.001) {
#if LITE_USE_ORIGINAL_FRAME
        shadowSrc = COMPAT_TEXTURE(OrigTexture, origCoord + vC1.xy).rgb;
#else
        shadowSrc = COMPAT_TEXTURE(Texture, vCoord.xy + vC1.xy).rgb;
#endif
    }

    float rawBrightness = getBrightness(rawPixel);

    if (PT_DARKEN_PICTURE > 0.5) {
        pixel = applyDarkFilter(pixel, PT_DARKEN_PICTURE);
    }
    float pixBrightness = getBrightness(pixel);

    float isWhite = isWhitePixel(rawPixel, rawBrightness);   // 1.0 or 0.0

    vec3 bg = computeBacking(shadowSrc);

    // Transparency.
    float alpha;
    if (PT_TRANSPARENT_PIXELS > 0.5 && PT_TRANSPARENT_PIXELS < 1.5) {
        alpha = clamp(PT_TRANSPARENCY_AMOUNT * pixBrightness * 2.665, 0.0, 1.0);
    } else {
        alpha = clamp(pixBrightness * (1.0 / 3.0) + PT_TRANSPARENCY_AMOUNT, 0.0, 1.0);
    }
    // White pixels get at least the minimum white transparency.
    alpha = mix(alpha, max(alpha, PT_MINIMUM_WHITE_TRANSPARENCY), isWhite);

    // White mode: pixels that are not white get no transparency at all (the
    // pixel effect still applies to them). Done with arithmetic instead of a
    // branch on pixel data.
    float whiteMode = (PT_TRANSPARENT_PIXELS < 0.5) ? 1.0 : 0.0;
    alpha *= 1.0 - whiteMode * (1.0 - isWhite);

    vec3 res = mix(pixel, bg, alpha);
    res = applyPixelEffect(res, rawBrightness, bg);

    FragColor = vec4(applyBezelShadow(res), lcd.a);
}
#endif
