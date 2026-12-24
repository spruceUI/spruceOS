"""Progress renderer: one place that decides and draws a progress reading.

A :class:`ProgressReading` is the neutral description of a progress update;
``ProgressRenderer.render_progress`` is the ONE decision point that picks a
style and draws it. Ticket 01 moved the legacy segmented box row here verbatim from
``realtime_message_network_listener``; ticket 02 added the opt-in themed
full-screen art style.  Emitters never draw art themselves.

The active theme and SDL-heavy helpers are imported lazily: a broken theme
config means "use legacy", and tests can stub display modules. ``Display``
itself IS imported at module load, so this module is not SDL-free at import.
"""

import bisect
import math
import os
import re
from dataclasses import dataclass
from enum import Enum

from devices.device import Device
from display.display import Display
from display.font_purpose import FontPurpose
from display.render_mode import RenderMode
from utils.progress_bar_geometry import ProgressBarLayout


# Style identifiers. str-Enums keep the exact wire/dict strings while giving
# the two kinds a named type instead of bare magic strings.
class ProgressStyle(str, Enum):
    LEGACY = "legacy"
    THEMED = "themed"


# The themedLoadingScreens theme setting. Declaration order is menu order.
class LoadingScreensMode(str, Enum):
    OFF = "Off"
    THEME_DEFAULT = "Theme Default"
    ALWAYS = "Always"


# Loading screens that can report progress. Values are the theme JSON keys
# and wire arguments and must never change.
class LoadingScreen(str, Enum):
    OTA_DOWNLOAD = "otaDownload"
    OPTIMIZE_ART = "optimizeArt"
    BOXART_SCRAPE = "boxartScrape"
    RAPROXY_CACHE = "raproxyCache"
    CHEATS_DOWNLOAD = "cheatsDownload"
    UPDATER_EXTRACTION = "updaterExtraction"


@dataclass(frozen=True)
class ProgressReading:
    """Neutral description of one progress update.

    Emitters pass raw ``current``/``total`` counts: the conversion to a
    ``percent`` (0..100, or ``None`` with no usable total) happens HERE, below
    the emitter. Callers that already know the percent may still pass it
    directly, and ``loading_screen`` selects per-screen config overrides.
    ``show_percent`` keeps the number for frame choice but hides it on
    screen; ``bottom_lines`` carries the original count/detail lines.
    """

    text: str
    percent: float | None = None
    bottom_text: str | None = None
    loading_screen: str | None = None
    current: float | None = None
    total: float | None = None
    show_percent: bool = True
    bottom_lines: tuple[str, ...] | None = None

    def __post_init__(self):
        if self.percent is None and self.current is not None and self.total is not None:
            object.__setattr__(
                self, "percent", Progress.get_renderer().percent_from_counts(self.current, self.total)
            )


class ProgressRenderer:
    """Resolve and draw loading progress through one shared renderer."""

    def __init__(self):
        self._SCREEN_GATE_CACHE = {}
        self._CUSTOM_FONT_CACHE = {}

    def loading_mode(self) -> LoadingScreensMode:
        """The theme's themedLoadingScreens setting; anything unreadable is Theme Default."""
        try:
            return LoadingScreensMode(self._lazy_theme().get_themed_loading_screens())
        except Exception:
            return LoadingScreensMode.THEME_DEFAULT

    def theme_declares_loading(self, data) -> bool:
        """True iff the theme config has a ``loadingScreens`` object (even empty)."""
        return isinstance(data, dict) and isinstance(data.get("loadingScreens"), dict)

    def read_loading_config(self, data=None):
        """Return the active theme's ``loadingScreens`` group, or ``{}``.

        The theme is imported lazily so this module still imports without SDL,
        and ANY failure means "no config" (legacy). ``data`` may be injected for
        pure tests; otherwise ``Theme._data`` is read.
        """
        try:
            if data is None:
                theme = self._lazy_theme()
                data = getattr(theme, "_data", None) or {} if theme is not None else {}
            loading = (data or {}).get("loadingScreens")
            if not isinstance(loading, dict) or not loading:
                return {}
            return loading
        except Exception:
            return {}


    def resolve_loading_options(self, loading, loading_screen=None):
        """Resolve effective options for one loading screen.

        Order: built-in default -> top-level ``loadingScreens`` field -> the
        per-screen override in ``screens[<loadingScreen>]``. The nested ``percent``
        dict is merged field-by-field, so an override of just ``y`` keeps the
        top-level ``x``/``fontSize``/``color``.
        """
        loading = loading if isinstance(loading, dict) else {}
        screens = loading.get("screens")
        override = None
        if loading_screen is not None and isinstance(screens, dict):
            candidate = screens.get(loading_screen)
            if isinstance(candidate, dict):
                override = candidate

        def field(key, default=None):
            if override is not None and key in override and override[key] is not None:
                return override[key]
            if key in loading and loading[key] is not None:
                return loading[key]
            return default

        percent = dict(ProgressRenderer._DEFAULT_PERCENT)
        for source in (loading.get("percent"), override.get("percent") if override else None):
            if isinstance(source, dict):
                percent.update({k: v for k, v in source.items() if v is not None})

        prefix_declared = "loadingPrefix" in loading or (
            override is not None and "loadingPrefix" in override
        )
        return {
            "loadingPrefix": field("loadingPrefix", ProgressRenderer.DEFAULT_LOADING_PREFIX),
            "useThemedArt": bool(field("useThemedArt", True)),
            "percent": percent,
            "prefixDeclared": prefix_declared,
        }


    def _lazy_theme(self, theme_obj=None):
        if theme_obj is not None:
            return theme_obj
        try:
            from themes.theme import Theme

            return Theme
        except Exception:
            return None


    def _skin_folder(self, theme_path, width, height, theme_obj=None):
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


    def _readable_file(self, path):
        """A role is only usable if it is a regular, readable file."""
        try:
            return os.path.isfile(path) and os.access(path, os.R_OK)
        except Exception:
            return False


    def scan_loading_art(self, prefix, theme_obj=None, theme_path=None, width=None, height=None):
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
            theme = self._lazy_theme(theme_obj)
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
            folder = self._skin_folder(theme_path, width, height, theme)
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
                    if self._readable_file(path):
                        frames.append((name, path))
            frames.sort(key=lambda item: item[0])

            return {
                "folder": folder,
                "merged": merged if self._readable_file(merged) else None,
                "bg": bg if self._readable_file(bg) else None,
                "frames": [path for _, path in frames],
            }
        except Exception:
            return empty


    def art_is_usable(self, art):
        """True when at least one image role can actually be drawn."""
        art = art if isinstance(art, dict) else {}
        return bool(art.get("merged") or art.get("bg") or art.get("frames"))


    def has_complete_frame_set(self, art, prefix):
        """True only when the full ``<prefix>_01..05.png`` set is present.

        A lone background (or merged still) is not a loading *animation*: such a
        theme keeps the legacy progress row instead of a half-themed screen.
        """
        if not prefix or not isinstance(art, dict):
            return False
        names = {os.path.basename(path) for path in (art.get("frames") or [])}
        return all(f"{prefix}_{i:02d}.png" in names for i in range(1, 6))


    _FIVE_FRAME_THRESHOLDS = (0, 25, 50, 75, 90)


    def frame_thresholds(self, count):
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
        return self._FIVE_FRAME_THRESHOLDS[:min(count, len(self._FIVE_FRAME_THRESHOLDS))]


    def percent_from_counts(self, current, total):
        """Convert ``current / total`` into an integer percent, 0..100.

        Return ``None`` when the denominator is unknown or not positive (never
        invent a fake 100%). A bad numerator is likewise unknown. Any coercion
        failure returns ``None`` instead of raising: emitters call this on every
        progress frame and must never break the operation they are reporting on.
        """
        try:
            total = float(total)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(total) or total <= 0:
            return None
        try:
            current = float(current)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(current):
            return None
        return int(round(max(0.0, min(100.0, current / total * 100.0))))


    def choose_frame(self, art, percent=None):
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
        thresholds = self.frame_thresholds(len(frames))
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


    def detect_loading_prefix(self, theme_obj=None, theme_path=None, width=None, height=None):
        """Find a prefix that actually has art in the active theme's skin folder.

        ``app_loading`` is the shipped convention and wins ties; otherwise the
        ``<name>_(bg|merged|NN).png`` suffix pattern decides. Never raises.
        """
        try:
            theme = self._lazy_theme(theme_obj)
            if theme_path is None and theme is not None:
                theme_path = theme.get_theme_path()
            if not theme_path or not os.path.isdir(theme_path):
                return None
            if width is None or height is None:
                device = Device.get_device()
                width = device.screen_width() if width is None else width
                height = device.screen_height() if height is None else height
            folder = self._skin_folder(theme_path, width, height, theme)
            if not folder:
                return None
            counts = {}
            for name in os.listdir(folder):
                match = re.match(r"^(.+)_(bg|merged|\d+)\.png$", name)
                if not match or not self._readable_file(os.path.join(folder, name)):
                    continue
                prefix = match.group(1)
                counts[prefix] = counts.get(prefix, 0) + 1
            if not counts:
                return None
            if ProgressRenderer.DEFAULT_LOADING_PREFIX in counts:
                return ProgressRenderer.DEFAULT_LOADING_PREFIX
            return sorted(counts, key=lambda name: (-counts[name], name))[0]
        except Exception:
            return None


    def _resolve_themed_draw(self, reading):
        """Return ``(art, options)`` when a themed screen is available, else None.

        Gated by the themedLoadingScreens setting: Off is always legacy; Theme
        Default requires the theme to declare ``loadingScreens``; Always
        auto-detects shipped art. Defaults then apply to any theme that ships
        usable art; the theme's ``loadingScreens`` config (including per-screen
        overrides) wins over them. An explicit prefix that has no art, an
        explicit opt-out, or any exception means legacy.
        """
        theme = self._lazy_theme()
        if theme is None:
            return None
        try:
            mode = self.loading_mode()
            if mode == LoadingScreensMode.OFF:
                return None
            data = getattr(theme, "_data", None) or {}
            if (mode == LoadingScreensMode.THEME_DEFAULT
                    and not self.theme_declares_loading(data)):
                return None
            loading = self.read_loading_config(data)
            options = self.resolve_loading_options(loading, reading.loading_screen)
            if not options.get("useThemedArt"):
                return None
            prefix = options.get("loadingPrefix")
            art = self.scan_loading_art(prefix, theme_obj=theme) if prefix else {}
            if not self.art_is_usable(art) and not options.get("prefixDeclared"):
                # No declared prefix: adopt whatever art the theme actually ships.
                detected = self.detect_loading_prefix(theme_obj=theme)
                if detected:
                    options["loadingPrefix"] = detected
                    art = self.scan_loading_art(detected, theme_obj=theme)
                    prefix = detected
            if not self.has_complete_frame_set(art, prefix):
                return None
            return art, options
        except Exception:
            return None


    def select_progress_style(self, reading: ProgressReading) -> str:
        """Pick the style used to draw ``reading``.

        The setting is Off, the theme (under Theme Default) declares no
        ``loadingScreens`` config, the theme opts out, lacks the complete
        ``<prefix>_01..05.png`` frame set, or raises while its config is read
        selects the legacy box row. A lone background is not enough. The theme is
        imported lazily and every failure is swallowed.
        """
        return (ProgressStyle.THEMED if self._resolve_themed_draw(reading)
                else ProgressStyle.LEGACY)


    # Emitters of in-process loading screens (optimize art, boxart scrape, ...) ask this
    # gate once per scanned image. The theme config and art folder are fixed for a
    # run, so cache the verdict instead of re-scanning the skin folder per image.

    def reset_screen_gate_cache(self):
        """Forget cached gate results (e.g. after a theme switch, or in tests)."""
        self._SCREEN_GATE_CACHE.clear()


    def is_themed_loading_screen(self, loading_screen):
        """True only when the theme opts ``loading_screen`` into usable themed art.

        This reuses the exact decision :func:`select_progress_style` makes for a
        :class:`ProgressReading`, so there is no second config/art mechanism: the
        setting being Off, a theme without loading config (under Theme
        Default), with ``useThemedArt: false`` (globally or per-screen), or
        without readable art always gets ``False`` here.
        """
        if loading_screen not in self._SCREEN_GATE_CACHE:
            self._SCREEN_GATE_CACHE[loading_screen] = (
                self.select_progress_style(ProgressReading(
                    "", None, loading_screen=loading_screen))
                == ProgressStyle.THEMED
            )
        return self._SCREEN_GATE_CACHE[loading_screen]


    def begin_progress_run(self, loading_screen):
        """Start one emitter run: forget the previous gate verdict and return it.

        Gate results are cached for one run only (the theme cannot change mid
        scan). Entry points call this once instead of each copying the reset call.
        """
        self.reset_screen_gate_cache()
        return self.is_themed_loading_screen(loading_screen)


    def _percent_color(self, value):
        """Resolve a config color; the default follows ordinary on-screen text.

        The default is the ordinary on-screen text colour, the same source as
        the bar fill; any failure falls back to white. An explicit config colour
        still wins.
        """
        if value is None:
            return self.screen_text_color() or self._PROGRESS_BAR_FILL_FALLBACK
        try:
            if isinstance(value, str):
                theme = self._lazy_theme()
                if theme is None:
                    return self._PROGRESS_BAR_FILL_FALLBACK
                return self.normalize_color(theme.hex_to_color(value))
            return self.normalize_color(value)
        except Exception:
            return self._PROGRESS_BAR_FILL_FALLBACK


    def _zoom_resize_type(self):
        """Lazy ResizeType.ZOOM; None when display modules are not available."""
        try:
            from display.resize_type import ResizeType

            return ResizeType.ZOOM
        except Exception:
            return None


    # Progress ticks arrive every ~0.1s; cache custom fonts by (path, size) so a
    # long download does not open a new SDL font on every frame.

    def _custom_percent_font(self, pixel_size):
        """Open a LIST-font at an explicit pixel size for a config ``fontSize``.

        Returns ``None`` (→ plain ``render_text``) on any failure; SDL is only
        touched inside this helper; the renderer itself does no SDL work here.
        """
        try:
            from display.loaded_font import LoadedFont
            import sdl2.sdlttf as ttf

            theme = self._lazy_theme()
            if theme is None:
                return None
            font_path = theme.get_font(FontPurpose.LIST)
            pixel_size = int(pixel_size)
            key = (str(font_path), pixel_size)
            if key in self._CUSTOM_FONT_CACHE:
                return self._CUSTOM_FONT_CACHE[key]
            font = ttf.TTF_OpenFont(str(font_path).encode("utf-8"), pixel_size)
            if not font:
                return None
            loaded = LoadedFont(font, ttf.TTF_FontHeight(font), font_path)
            self._CUSTOM_FONT_CACHE[key] = loaded
            return loaded
        except Exception:
            return None


    def render_themed_progress(self, reading: ProgressReading, art=None, options=None) -> None:
        """Full-screen loading art plus the percent text at config pixel coords.

        A known percent selects one of the sorted frames at (0, 25, 50, 75, 90):
        the bg is drawn full-screen and the frame at its NATIVE size, centred (a
        100x480 indicator stretched by ZOOM would be cropped to a sliver). Without
        a usable frame, fall back to the merged composite, then the background,
        then the legacy box row. Percent/aux placement follows the agreed defaults.
        """
        if art is None or options is None:
            resolved = self._resolve_themed_draw(reading)
            if resolved is None:
                self.render_legacy_progress(reading)
                return
            art, options = resolved

        device = Device.get_device()
        screen_w = device.screen_width()
        screen_h = device.screen_height()
        Display.clear("", render_bottom_bar_icons_and_images=False)

        zoom = self._zoom_resize_type()

        art = art if isinstance(art, dict) else {}
        frame = self.choose_frame(art, reading.percent)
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
                self.render_legacy_progress(reading)
                return
            Display.render_image(still, 0, 0, RenderMode.TOP_LEFT_ALIGNED,
                                 screen_w, screen_h, zoom)

        # The title stays above the frame; the percent is only an internal
        # input to self.choose_frame() when this screen hides it.
        Display.write_message_multiline(
            Display.split_message(reading.text, FontPurpose.LIST,
                                  clip_to_device_width=True),
            screen_h * ProgressRenderer._DEFAULT_PRIMARY_Y,
        )

        if reading.show_percent and reading.percent is not None:
            pct = (options or {}).get("percent") or {}
            try:
                x = int(float(pct.get("x", ProgressRenderer._DEFAULT_PERCENT["x"])) * screen_w)
                y = int(float(pct.get("y", ProgressRenderer._DEFAULT_PERCENT["y"])) * screen_h)
            except (TypeError, ValueError):
                x = int(ProgressRenderer._DEFAULT_PERCENT["x"] * screen_w)
                y = int(ProgressRenderer._DEFAULT_PERCENT["y"] * screen_h)
            color = self._percent_color(pct.get("color"))
            text = f"{reading.percent}%"
            font_size = pct.get("fontSize")
            loaded = None
            if font_size:
                try:
                    loaded = self._custom_percent_font(int(float(font_size) * screen_h))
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

        if reading.bottom_lines:
            step = max(1, int(screen_h * 0.045))
            y = screen_h * ProgressRenderer._DEFAULT_AUX_Y
            for line in reading.bottom_lines:
                if not line:
                    continue
                Display.write_message_multiline(
                    Display.split_message(line, FontPurpose.LIST,
                                          clip_to_device_width=True),
                    y)
                y += step
        elif reading.bottom_text is not None:
            Display.write_message_multiline(
                Display.split_message(reading.bottom_text, FontPurpose.LIST,
                                      clip_to_device_width=True),
                screen_h * ProgressRenderer._DEFAULT_AUX_Y,
            )
        Display.present()


    # Segmented progress-bar fallback colors (white fill / grey track).
    # self.bar_colors() tries the active Theme first and falls back to these.
    _PROGRESS_BAR_FILL_FALLBACK = (255, 255, 255)
    _PROGRESS_BAR_TRACK_FALLBACK = (128, 128, 128)

    # Track cells are the fill color dimmed by this factor.
    _TRACK_DIM_FACTOR = 0.35


    def fallback_bar_colors(self):
        """The (fill, track) colors used when the theme has no usable color."""
        return (self._PROGRESS_BAR_FILL_FALLBACK, self._PROGRESS_BAR_TRACK_FALLBACK)


    def dim_track(self, color):
        """Dim a fill color into its track color (pure, no Theme needed)."""
        return tuple(
            max(0, min(255, int(round(c * self._TRACK_DIM_FACTOR)))) for c in color
        )


    def normalize_color(self, value):
        """Coerce a Theme color to a 3-tuple of ints; raise if unparsable."""
        seq = tuple(value)
        if len(seq) != 3:
            raise ValueError(f"expected 3 components, got {value!r}")
        color = (int(seq[0]), int(seq[1]), int(seq[2]))
        if any(not 0 <= c <= 255 for c in color):
            raise ValueError(f"components out of range: {value!r}")
        return color


    # Private aliases kept for existing callers/tests; the public names above are
    # the supported seam API.
    _dim_track = dim_track
    _normalize_color = normalize_color


    def screen_text_color(self):
        """The colour of ordinary on-screen text (the "Now downloading" line).

        One source for the label, the bar fill and the percent. Returns ``None``
        on ANY failure (Theme unavailable / unparsable value).
        """
        try:
            theme = self._lazy_theme()
            if theme is None:
                return None
            return self.normalize_color(theme.text_color(FontPurpose.MESSAGE))
        except Exception:
            return None


    def bar_colors(self):
        """Return (fill, track) for the box row: screen text colour + dimmed track.

        Track is the fill dimmed to 35% so lit/unlit cells stay distinguishable.
        With no usable theme colour, keep the original white/grey fallback pair.
        """
        fill = self.screen_text_color()
        if fill is None:
            return self.fallback_bar_colors()
        return (fill, self.dim_track(fill))


    def render_percentage_bar(self, percentage):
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
            geo = ProgressBarLayout().compute(
                screen_w=screen_w,
                percent=percentage,
                cell_px=Display.get_line_height(FontPurpose.LIST),
            )
        except ValueError:
            # e.g. LIST line height wider than the bar on tiny screens
            geo = ProgressBarLayout().compute(screen_w=screen_w, percent=percentage)
        fill, track = self.bar_colors()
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


    def render_legacy_progress(self, reading: ProgressReading) -> None:
        """Reproduce the pre-seam ``TEXT_WITH_PERCENTAGE_BAR`` draw sequence.

        Call order and arguments are byte-for-byte the legacy behaviour; the
        only change is that text/percent/bottom come from ``reading``.
        """
        Display.clear("", render_bottom_bar_icons_and_images=False)
        Display.write_message_multiline(
            Display.split_message(reading.text, FontPurpose.LIST, clip_to_device_width=True),
            Device.get_device().screen_height() * 0.35,
        )
        self.render_percentage_bar(reading.percent)
        if reading.bottom_text is not None:
            Display.write_message_multiline(
                Display.split_message(
                    reading.bottom_text, FontPurpose.LIST, clip_to_device_width=True
                ),
                Device.get_device().screen_height() * 0.7,
            )
        Display.present()


    def render_progress(self, reading: ProgressReading) -> None:
        """The ONE decision point: select a style and draw ``reading`` with it."""
        style = self.select_progress_style(reading)
        if style == ProgressStyle.THEMED:
            self.render_themed_progress(reading)
        else:
            self.render_legacy_progress(reading)


    def emit_progress(self, kind, payload, legacy_display) -> None:
        """Dispatch one emitter payload without repeating the themed switch.

        ``legacy_display`` is the site's own legacy drawing callable; themed
        payloads always go through :func:`render_progress`. Wire kind strings stay
        exactly ``"legacy"`` / ``"themed"``.
        """
        if kind == ProgressStyle.THEMED:
            self.render_progress(payload)
        else:
            legacy_display(payload)

    # Default loading-screen values. A theme that declares loadingScreens (or any
    # theme when the themedLoadingScreens setting is Always) and SHIPS matching art
    # gets these automatically; any loadingScreens key (including a per-screen
    # override) wins over them. x/y are fractions of the screen; the percent color
    # comes from the theme's MESSAGE text color (white only as a fallback).
    DEFAULT_LOADING_PREFIX = "app_loading"

    _DEFAULT_PERCENT = {"x": 0.5, "y": 0.62}

    _DEFAULT_PRIMARY_Y = 0.25

    _DEFAULT_AUX_Y = 0.8


class Progress:
    """Holds the one shared ProgressRenderer, as Device holds the device:
    Progress.get_renderer().render_progress(...). It starts with one, so its font and
    screen caches are shared by every caller with no setup."""
    _impl: ProgressRenderer = ProgressRenderer()

    @staticmethod
    def init(impl: ProgressRenderer):
        Progress._impl = impl

    @staticmethod
    def get_renderer() -> ProgressRenderer:
        return Progress._impl
