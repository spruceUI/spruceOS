"""Single seam for drawing progress surfaces.

A :class:`ProgressReading` is the neutral description of a progress update;
:func:`render_progress` is the ONE decision point that picks a style and draws
it.  Ticket 01 only wires up the legacy segmented box row, moved here verbatim
from ``realtime_message_network_listener`` so emitters no longer draw it
themselves.  Later tickets add themed styles without touching those emitters.

This module is SDL-free at import time: the theme is imported lazily and any
theme config problem means "use legacy"; display helpers are imported through
the same stubbable names the listener uses.
"""

from dataclasses import dataclass

from devices.device import Device
from display.display import Display
from display.font_purpose import FontPurpose
from display.render_mode import RenderMode
from utils.progress_bar_geometry import progress_bar_geometry


# Style identifiers. Themed styles are registered by later tickets.
LEGACY_STYLE = "legacy"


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


def select_progress_style(reading: ProgressReading) -> str:
    """Pick the style used to draw ``reading``.

    A theme that declares no loading config (or no prefix, or opts out, or
    raises while its config is read) always selects the legacy box row: no
    new behaviour leaks to themes that have not opted in.  The theme is
    imported lazily and every failure is swallowed, mirroring ``_bar_colors``.
    """
    try:
        from themes.theme import Theme

        data = getattr(Theme, "_data", None) or {}
        loading = data.get("loadingScreens") or {}
        if not loading:
            return LEGACY_STYLE
        prefix = loading.get("loadingPrefix") or data.get("loadingPrefix")
        if not prefix:
            return LEGACY_STYLE
        if not loading.get("useThemedArt", data.get("useThemedArt", False)):
            return LEGACY_STYLE
        # No themed drawer is registered yet (tickets 02-05); stay legacy.
        return LEGACY_STYLE
    except Exception:
        return LEGACY_STYLE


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


# Registered style drawers. Later tickets add themed styles here.
_STYLE_DRAWERS = {LEGACY_STYLE: render_legacy_progress}


def render_progress(reading: ProgressReading) -> None:
    """The ONE decision point: select a style and draw ``reading`` with it."""
    style = select_progress_style(reading)
    drawer = _STYLE_DRAWERS.get(style, render_legacy_progress)
    drawer(reading)
