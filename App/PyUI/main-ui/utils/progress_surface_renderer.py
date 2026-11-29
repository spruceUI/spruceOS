"""Single seam for drawing progress surfaces.

A :class:`ProgressReading` is the neutral description of a progress update;
:func:`render_progress` is the ONE decision point that picks a style and draws
it.  Ticket 01 moved the legacy segmented box row here verbatim from
``realtime_message_network_listener``; ticket 02 added the opt-in themed
full-screen art style.  Emitters never draw art themselves.

This module is SDL-free at import time: the theme is imported lazily and any
theme config problem means "use legacy"; display helpers are imported through
the same stubbable names the listener uses.
"""

import bisect
import math
import os
import re
from dataclasses import dataclass

from devices.device import Device
from display.display import Display
from display.font_purpose import FontPurpose
from display.render_mode import RenderMode
from utils.progress_bar_geometry import progress_bar_geometry


# Style identifiers.
LEGACY_STYLE = "legacy"
THEMED_STYLE = "themed"

# Stable surface ids used by emitters for per-surface config overrides.
SURFACE_OTA_DOWNLOAD = "otaDownload"
SURFACE_OPTIMIZE_ART = "optimizeArt"
SURFACE_BOXART_SCRAPE = "boxartScrape"
SURFACE_RAPROXY_CACHE = "raproxyCache"
SURFACE_CHEATS_DOWNLOAD = "cheatsDownload"
SURFACE_UPDATER_EXTRACTION = "updaterExtraction"

# Default loading-surface values. A theme that SHIPS matching art gets these
# automatically; any loadingScreens key (including a per-surface override)
# wins over them. x/y are fractions of the screen; the percent color comes
# from the theme's LIST selected color (white only as a fallback).
DEFAULT_LOADING_PREFIX = "app_loading"
_DEFAULT_PERCENT = {"x": 0.5, "y": 0.62}
_DEFAULT_PRIMARY_Y = 0.25
_DEFAULT_AUX_Y = 0.8


def read_loading_config(data=None):
    """Return the active theme's ``loadingScreens`` group, or ``{}``.

    The theme is imported lazily so this module still imports without SDL,
    and ANY failure means "no config" (legacy). ``data`` may be injected for
    pure tests; otherwise ``Theme._data`` is read.
    """
    try:
        if data is None:
            from themes.theme import Theme

            data = getattr(Theme, "_data", None) or {}
        loading = (data or {}).get("loadingScreens")
        if not isinstance(loading, dict) or not loading:
            return {}
        return loading
    except Exception:
        return {}


def resolve_loading_options(loading, surface=None):
    """Resolve effective options for one surface.

    Order: built-in default -> top-level ``loadingScreens`` field -> the
    per-surface override in ``surfaces[<surface>]``. The nested ``percent``
    dict is merged field-by-field, so an override of just ``y`` keeps the
    top-level ``x``/``fontSize``/``color``.
    """
    loading = loading if isinstance(loading, dict) else {}
    surfaces = loading.get("surfaces")
    override = None
    if surface is not None and isinstance(surfaces, dict):
        candidate = surfaces.get(surface)
        if isinstance(candidate, dict):
            override = candidate

    def field(key, default=None):
        if override is not None and key in override and override[key] is not None:
            return override[key]
        if key in loading and loading[key] is not None:
            return loading[key]
        return default

    percent = dict(_DEFAULT_PERCENT)
    for source in (loading.get("percent"), override.get("percent") if override else None):
        if isinstance(source, dict):
            percent.update({k: v for k, v in source.items() if v is not None})

    prefix_declared = "loadingPrefix" in loading or (
        override is not None and "loadingPrefix" in override
    )
    return {
        "loadingPrefix": field("loadingPrefix", DEFAULT_LOADING_PREFIX),
        "useThemedArt": bool(field("useThemedArt", True)),
        "percent": percent,
        "prefixDeclared": prefix_declared,
    }


def _lazy_theme(theme_obj=None):
    if theme_obj is not None:
        return theme_obj
    try:
        from themes.theme import Theme

        return Theme
    except Exception:
        return None


def _skin_folder(theme_path, width, height, theme_obj=None):
    """Resolve the skin folder the same way ``Theme`` does, plus the legacy
    ``skin_<w>_<h>`` spelling used by 640x480 builds."""
    candidates = [f"skin_{width}x{height}", f"skin_{width}_{height}"]
    if theme_obj is not None and hasattr(theme_obj, "_get_asset_folder"):
        try:
            resolved = theme_obj._get_asset_folder(theme_path, "skin", width, height)
            if resolved and resolved != "skin":
                candidates.insert(0, resolved)
        except Exception:
            pass
    candidates.append("skin")
    for name in dict.fromkeys(candidates):
        folder = os.path.join(theme_path, name)
        if os.path.isdir(folder):
            return folder
    return None


def _readable_file(path):
    """A role is only usable if it is a regular, readable file."""
    try:
        return os.path.isfile(path) and os.access(path, os.R_OK)
    except Exception:
        return False


def scan_loading_art(prefix, theme_obj=None, theme_path=None, width=None, height=None):
    """Scan the active theme's skin folder for ``<prefix>`` art.

    Roles come from the suffix: ``_merged`` (precomposite), ``_bg``
    (background) and ``_NN`` frames sorted by filename. The first usable
    skin folder wins, resolution-specific before plain ``skin``. Any problem
    yields an empty result; never raises.
    """
    empty = {"folder": None, "merged": None, "bg": None, "frames": []}
    if not prefix or not isinstance(prefix, str):
        return empty
    try:
        theme = _lazy_theme(theme_obj)
        if theme_path is None and theme is not None:
            theme_path = theme.get_theme_path()
        if not theme_path or not os.path.isdir(theme_path):
            return empty
        if width is None or height is None:
            device = Device.get_device()
            if width is None:
                width = device.screen_width()
            if height is None:
                height = device.screen_height()
        folder = _skin_folder(theme_path, width, height, theme)
        if not folder:
            return empty

        merged = os.path.join(folder, f"{prefix}_merged.png")
        bg = os.path.join(folder, f"{prefix}_bg.png")
        frame_re = re.compile(rf"^{re.escape(prefix)}_(\d+)\.png$")
        frames = []
        for name in os.listdir(folder):
            match = frame_re.match(name)
            if match:
                path = os.path.join(folder, name)
                if _readable_file(path):
                    frames.append((name, path))
        frames.sort(key=lambda item: item[0])

        return {
            "folder": folder,
            "merged": merged if _readable_file(merged) else None,
            "bg": bg if _readable_file(bg) else None,
            "frames": [path for _, path in frames],
        }
    except Exception:
        return empty


def art_is_usable(art):
    """True when at least one image role can actually be drawn."""
    art = art if isinstance(art, dict) else {}
    return bool(art.get("merged") or art.get("bg") or art.get("frames"))


def has_complete_frame_set(art, prefix):
    """True only when the full ``<prefix>_01..05.png`` set is present.

    A lone background (or merged still) is not a loading *animation*: such a
    theme keeps the legacy progress row instead of a half-themed screen.
    """
    if not prefix or not isinstance(art, dict):
        return False
    names = {os.path.basename(path) for path in (art.get("frames") or [])}
    return all(f"{prefix}_{i:02d}.png" in names for i in range(1, 6))


_FIVE_FRAME_THRESHOLDS = (0, 25, 50, 75, 90)


def frame_thresholds(count):
    """The agreed increasing percent thresholds for ``count`` sorted frames.

    Five or more frames use ``(0, 25, 50, 75, 90)``; one to four use the first
    N of those same thresholds. Fewer than two cannot show progress.
    """
    try:
        count = int(count)
    except (TypeError, ValueError):
        return ()
    if count < 2:
        return ()
    return _FIVE_FRAME_THRESHOLDS[:min(count, len(_FIVE_FRAME_THRESHOLDS))]


def choose_frame(art, percent=None):
    """Pick the sorted frame whose threshold is the last one at/below percent.

    Deterministic and monotonic. ``None`` means no usable selection, so the
    caller falls back to merged art (then background/legacy) instead of a
    blank screen.
    """
    if percent is None:
        return None
    frames = art.get("frames") if isinstance(art, dict) else None
    if not isinstance(frames, (list, tuple)):
        return None
    frames = sorted(frames, key=str)
    thresholds = frame_thresholds(len(frames))
    if not thresholds:
        return None
    try:
        value = float(percent)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    value = max(0.0, min(100.0, value))
    return frames[bisect.bisect_right(thresholds, value) - 1]


@dataclass(frozen=True)
class ProgressReading:
    """Neutral description of one progress update.

    ``surface`` is an optional key for per-surface overrides (tickets 02+);
    ``percent`` may be ``None`` when a surface has no known total.
    """

    text: str
    percent: float | None
    bottom_text: str | None = None
    surface: str | None = None


def detect_loading_prefix(theme_obj=None, theme_path=None, width=None, height=None):
    """Find a prefix that actually has art in the active theme's skin folder.

    ``app_loading`` is the shipped convention and wins ties; otherwise the
    ``<name>_(bg|merged|NN).png`` suffix pattern decides. Never raises.
    """
    try:
        theme = _lazy_theme(theme_obj)
        if theme_path is None and theme is not None:
            theme_path = theme.get_theme_path()
        if not theme_path or not os.path.isdir(theme_path):
            return None
        if width is None or height is None:
            device = Device.get_device()
            width = device.screen_width() if width is None else width
            height = device.screen_height() if height is None else height
        folder = _skin_folder(theme_path, width, height, theme)
        if not folder:
            return None
        counts = {}
        for name in os.listdir(folder):
            match = re.match(r"^(.+)_(bg|merged|\d+)\.png$", name)
            if not match or not _readable_file(os.path.join(folder, name)):
                continue
            prefix = match.group(1)
            counts[prefix] = counts.get(prefix, 0) + 1
        if not counts:
            return None
        if DEFAULT_LOADING_PREFIX in counts:
            return DEFAULT_LOADING_PREFIX
        return sorted(counts, key=lambda name: (-counts[name], name))[0]
    except Exception:
        return None


def _resolve_themed_draw(reading):
    """Return ``(art, options)`` when a themed surface is available, else None.

    Defaults apply to ANY theme that ships usable art; a theme's
    ``loadingScreens`` config (including per-surface overrides) wins over
    them. An explicit prefix that has no art, an explicit opt-out, or any
    exception means legacy.
    """
    theme = _lazy_theme()
    if theme is None:
        return None
    try:
        loading = read_loading_config(getattr(theme, "_data", None) or {})
        options = resolve_loading_options(loading, reading.surface)
        if not options.get("useThemedArt"):
            return None
        prefix = options.get("loadingPrefix")
        art = scan_loading_art(prefix, theme_obj=theme) if prefix else {}
        if not art_is_usable(art) and not options.get("prefixDeclared"):
            # No declared prefix: adopt whatever art the theme actually ships.
            detected = detect_loading_prefix(theme_obj=theme)
            if detected:
                options["loadingPrefix"] = detected
                art = scan_loading_art(detected, theme_obj=theme)
                prefix = detected
        if not has_complete_frame_set(art, prefix):
            return None
        return art, options
    except Exception:
        return None


def select_progress_style(reading: ProgressReading) -> str:
    """Pick the style used to draw ``reading``.

    A theme that declares no loading config, opts out, lacks the complete
    ``<prefix>_01..05.png`` frame set, or raises while its config is read
    selects the legacy box row. A lone background is not enough. The theme is
    imported lazily and every failure is swallowed.
    """
    return THEMED_STYLE if _resolve_themed_draw(reading) else LEGACY_STYLE


def _percent_color(value):
    """Resolve a config color; the default follows ordinary on-screen text.

    ``LIST`` selected color (used by the legacy bar) can be black on a dark
    theme, so the percent prefers ``MESSAGE`` / normal text color instead.
    Any failure falls back to the legacy bar fill, then white.
    """
    if value is None:
        try:
            from themes.theme import Theme

            return _normalize_color(Theme.text_color(FontPurpose.MESSAGE))
        except Exception:
            return bar_colors()[0]
    try:
        if isinstance(value, str):
            from themes.theme import Theme

            return _normalize_color(Theme.hex_to_color(value))
        return _normalize_color(value)
    except Exception:
        return _PROGRESS_BAR_FILL_FALLBACK


def _zoom_resize_type():
    """Lazy ResizeType.ZOOM; None when display modules are not available."""
    try:
        from display.resize_type import ResizeType

        return ResizeType.ZOOM
    except Exception:
        return None


# Progress ticks arrive every ~0.1s; cache custom fonts by (path, size) so a
# long download does not open a new SDL font on every frame.
_CUSTOM_FONT_CACHE = {}


def _custom_percent_font(pixel_size):
    """Open a LIST-font at an explicit pixel size for a config ``fontSize``.

    Returns ``None`` (→ plain ``render_text``) on any failure; SDL is only
    touched inside this helper so importing the seam stays SDL-free.
    """
    try:
        from display.loaded_font import LoadedFont
        from themes.theme import Theme
        import sdl2.sdlttf as ttf

        font_path = Theme.get_font(FontPurpose.LIST)
        pixel_size = int(pixel_size)
        key = (str(font_path), pixel_size)
        if key in _CUSTOM_FONT_CACHE:
            return _CUSTOM_FONT_CACHE[key]
        font = ttf.TTF_OpenFont(str(font_path).encode("utf-8"), pixel_size)
        if not font:
            return None
        loaded = LoadedFont(font, ttf.TTF_FontHeight(font), font_path)
        _CUSTOM_FONT_CACHE[key] = loaded
        return loaded
    except Exception:
        return None


def render_themed_progress(reading: ProgressReading, art=None, options=None) -> None:
    """Full-screen loading art plus the percent text at config pixel coords.

    A known percent selects one of the sorted frames at (0, 25, 50, 75, 90):
    the bg is drawn full-screen and the frame at its NATIVE size, centred (a
    100x480 indicator stretched by ZOOM would be cropped to a sliver). Without
    a usable frame, fall back to the merged composite, then the background,
    then the legacy box row. Percent/aux placement follows the agreed defaults.
    """
    if art is None or options is None:
        resolved = _resolve_themed_draw(reading)
        if resolved is None:
            render_legacy_progress(reading)
            return
        art, options = resolved

    device = Device.get_device()
    screen_w = device.screen_width()
    screen_h = device.screen_height()
    Display.clear("", render_bottom_bar_icons_and_images=False)

    zoom = _zoom_resize_type()

    art = art if isinstance(art, dict) else {}
    frame = choose_frame(art, reading.percent)
    if frame:
        bg = art.get("bg")
        if bg:
            Display.render_image(bg, 0, 0, RenderMode.TOP_LEFT_ALIGNED,
                                 screen_w, screen_h, zoom)
        Display.render_image(frame, screen_w // 2, screen_h // 2,
                             RenderMode.MIDDLE_CENTER_ALIGNED)
    else:
        still = art.get("merged") or art.get("bg")
        if not still:
            render_legacy_progress(reading)
            return
        Display.render_image(still, 0, 0, RenderMode.TOP_LEFT_ALIGNED,
                             screen_w, screen_h, zoom)

    # The primary line stays where the legacy text was; the aux line moves
    # below the percent so the two never collide.
    Display.write_message_multiline(
        Display.split_message(reading.text, FontPurpose.LIST,
                              clip_to_device_width=True),
        screen_h * _DEFAULT_PRIMARY_Y,
    )

    if reading.percent is not None:
        pct = (options or {}).get("percent") or {}
        try:
            x = int(float(pct.get("x", _DEFAULT_PERCENT["x"])) * screen_w)
            y = int(float(pct.get("y", _DEFAULT_PERCENT["y"])) * screen_h)
        except (TypeError, ValueError):
            x = int(_DEFAULT_PERCENT["x"] * screen_w)
            y = int(_DEFAULT_PERCENT["y"] * screen_h)
        color = _percent_color(pct.get("color"))
        text = f"{reading.percent}%"
        font_size = pct.get("fontSize")
        loaded = None
        if font_size:
            try:
                loaded = _custom_percent_font(int(float(font_size) * screen_h))
            except Exception:
                loaded = None
        if loaded is not None:
            # alpha=255 bypasses the text texture cache (its key omits the
            # font size), so a default-size texture cannot leak in here.
            Display.render_text_using_font(loaded, text, x, y, color,
                                           FontPurpose.LIST,
                                           RenderMode.MIDDLE_CENTER_ALIGNED,
                                           alpha=255)
        else:
            Display.render_text(text, x, y, color, FontPurpose.LIST,
                                RenderMode.MIDDLE_CENTER_ALIGNED)

    if reading.bottom_text is not None:
        Display.write_message_multiline(
            Display.split_message(reading.bottom_text, FontPurpose.LIST,
                                  clip_to_device_width=True),
            screen_h * _DEFAULT_AUX_Y,
        )
    Display.present()


# Segmented progress-bar fallback colors (white fill / grey track).
# bar_colors() tries the active Theme first and falls back to these.
_PROGRESS_BAR_FILL_FALLBACK = (255, 255, 255)
_PROGRESS_BAR_TRACK_FALLBACK = (128, 128, 128)

# Track cells are the fill color dimmed by this factor.
_TRACK_DIM_FACTOR = 0.35


def _dim_track(color):
    """Dim a fill color into its track color (pure, no Theme needed)."""
    return tuple(
        max(0, min(255, int(round(c * _TRACK_DIM_FACTOR)))) for c in color
    )


def _normalize_color(value):
    """Coerce a Theme color to a 3-tuple of ints; raise if unparsable."""
    seq = tuple(value)
    if len(seq) != 3:
        raise ValueError(f"expected 3 components, got {value!r}")
    color = (int(seq[0]), int(seq[1]), int(seq[2]))
    if any(not 0 <= c <= 255 for c in color):
        raise ValueError(f"components out of range: {value!r}")
    return color


def bar_colors():
    """Return (fill, track) colors for the segmented progress bar.

    Fill comes from the theme's LIST selected color; track is the fill
    dimmed to 35% so the two states stay distinguishable. ANY failure
    (Theme unavailable / uninitialized, unparsable value) falls back to
    the white/grey defaults. Theme is imported lazily so this module still
    imports without a display/theme initialized.
    """
    try:
        from themes.theme import Theme

        fill = _normalize_color(Theme.text_color_selected(FontPurpose.LIST))
        return (fill, _dim_track(fill))
    except Exception:
        return (_PROGRESS_BAR_FILL_FALLBACK, _PROGRESS_BAR_TRACK_FALLBACK)


def render_percentage_bar(percentage):
    """Draw the segmented box bar plus a separate percent text line.

    Moved verbatim from the listener's ``_render_percentage_bar``; every
    number, string and call is preserved.
    """
    if percentage is None:
        percentage = 0
    device = Device.get_device()
    screen_w = device.screen_width()
    screen_h = device.screen_height()
    bar_y = int(screen_h * 0.6)
    try:
        geo = progress_bar_geometry(
            screen_w=screen_w,
            percent=percentage,
            cell_px=Display.get_line_height(FontPurpose.LIST),
        )
    except ValueError:
        # e.g. LIST line height wider than the bar on tiny screens
        geo = progress_bar_geometry(screen_w=screen_w, percent=percentage)
    fill, track = bar_colors()
    cell = int(round(geo.cell_size))
    for i in range(geo.cells):
        x = int(round(geo.x + i * (geo.cell_size + geo.gap)))
        Display.render_box(fill if i < geo.lit_cells else track, x, bar_y, cell, cell)
    # Percent sits on the same row, right of the bar: the bar has a
    # fixed geometry so nothing shifts as the number grows. Left edge
    # one margin past the bar end, vertically centered on the bar.
    bar_end = int(round(geo.x + geo.bar_width))
    pct_x = bar_end + max(4, int(screen_w * 0.01))
    pct_y = bar_y + cell // 2
    Display.render_text(
        f"{percentage}%",
        pct_x,
        pct_y,
        fill,
        FontPurpose.LIST,
        RenderMode.MIDDLE_LEFT_ALIGNED,
    )


def render_legacy_progress(reading: ProgressReading) -> None:
    """Reproduce the pre-seam ``TEXT_WITH_PERCENTAGE_BAR`` draw sequence.

    Call order and arguments are byte-for-byte the legacy behaviour; the
    only change is that text/percent/bottom come from ``reading``.
    """
    Display.clear("", render_bottom_bar_icons_and_images=False)
    Display.write_message_multiline(
        Display.split_message(reading.text, FontPurpose.LIST, clip_to_device_width=True),
        Device.get_device().screen_height() * 0.35,
    )
    render_percentage_bar(reading.percent)
    if reading.bottom_text is not None:
        Display.write_message_multiline(
            Display.split_message(
                reading.bottom_text, FontPurpose.LIST, clip_to_device_width=True
            ),
            Device.get_device().screen_height() * 0.7,
        )
    Display.present()


# Registered style drawers.
_STYLE_DRAWERS = {
    LEGACY_STYLE: render_legacy_progress,
    THEMED_STYLE: render_themed_progress,
}


def render_progress(reading: ProgressReading) -> None:
    """The ONE decision point: select a style and draw ``reading`` with it."""
    style = select_progress_style(reading)
    drawer = _STYLE_DRAWERS.get(style, render_legacy_progress)
    drawer(reading)
