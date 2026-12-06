"""Button hints, the sync status and the global Start action in PyUI's bottom bar.

PyUI draws the theme's bottom bar on every frame, and since SpruceOS 4.7 its hints follow the
user's "Show Bottom Bar Buttons" setting (Off, On or Contextual). We don't control PyUI's views'
render loops, so for the app's lifetime the bridge wraps the bar's render method: it hands PyUI
the current screen's hints as ``BottomBarHint``s, then draws the sync status after them
(.agents/pyui.md, "Bottom bar hook"). Screens set their hints (``choose(hints=...)``,
``begin(hints=...)``) and supply the status through a :data:`StatusSource`. :func:`press_start`
runs the global Start action; ``choose`` and ``wait_for`` call it on every screen.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from cheevos.ui.pyui.bar_layout import HINTS_LEFT, HintSize, Metrics, Placement, place
from cheevos.ui.pyui.buttons import Button
from cheevos.ui.pyui.text import Text, displayable, fit_text, font_purpose, text_width

logger = logging.getLogger(__name__)

_PAD = 5  # PyUI's padding in its "On" bar (render_standard_bottom_bar)
_EDGE = 12  # between the status and the theme's "On" hints, or the index text
_INDEX_PAD = 10  # PyUI's padding right of the index text and left of its letter
_HINTS_RIGHT_PAD = 10  # PyUI fits its hints this far from the right edge (fit_hint_count)
# "On" hints that end past this share of the width were pushed off-screen on purpose
# (SPRUCE draws 640 px wide transparent A/B icons), so the whole strip is free.
_HIDDEN_HINTS_SHARE = 0.6
_OPAQUE = 255  # alpha that makes PyUI draw text without caching its texture
_HINTS_ARG = 2  # position of render_bottom_bar's bottom_bar_hints
_AB = frozenset({Button.A, Button.B})  # PyUI's hints start with these


class Verb(Enum):
    """Hint labels PyUI already has, in PyUI's language: the words every Spruce menu uses."""

    OPEN = ("openText", "Open")
    BACK = ("backText", "Back")
    SELECT = ("selectText", "Select")
    CLOSE = ("closeText", "Close")


Hint = tuple[Button, str | Verb]  # button and what it does, e.g. (Button.SELECT, "Details")


@dataclass(frozen=True, slots=True)
class BarStatus:
    """What the bottom bar says about sync.

    Attributes:
        text: Status line, e.g. "Synced 5 min ago" (shortened to fit).
        icon: Image left of the text, drawn at its natural size.
        action: Label of the Start hint, e.g. "Sync"; empty for no hint.
        live: The text changes every few frames (progress). PyUI caches a texture for every
            string it draws and never evicts them, so live text is drawn uncached.
    """

    text: str
    icon: Path | None = None
    action: str = ""
    live: bool = False


# Called on every bottom-bar draw with ``detailed`` (see :func:`detailed`). ``None``: no status.
StatusSource = Callable[[bool], BarStatus | None]

# The visible list's index, as PyUI draws it bottom-right: (item count, with a first letter
# before it: PyUI adds one when the items are in alphabetical order).
IndexSource = Callable[[], tuple[int, bool]]


@dataclass(frozen=True, slots=True)
class _Frame:
    """One bottom-bar draw: what PyUI gets, and the status drawn after it.

    Attributes:
        hints: ``BottomBarHint``s for PyUI, or ``None`` to leave its own (not Contextual).
        status: The status, or ``None``.
        placement: Where the status goes.
    """

    hints: list[Any] | None
    status: BarStatus | None
    placement: Placement


def _label(label: str | Verb) -> str:
    """Return a hint's text.

    Args:
        label: Our text, or one of PyUI's labels.

    Returns:
        The text.
    """
    if isinstance(label, Verb):
        from menus.language.language import Language

        key, default = label.value
        return str(Language.label(key, default))
    return label


def _least_width(text: str) -> int:
    """Return the narrowest a status text may get: its first word, and "..." if more follows.

    Args:
        text: Status text.

    Returns:
        Width in pixels in the status font (0 for no text).
    """
    first, _, rest = text.strip().partition(" ")
    if not first:
        return 0
    width = text_width(displayable(first, Text.BODY), Text.BODY)
    return width + (text_width("...", Text.BODY) if rest.strip() else 0)


class _Bar:
    """The installed status source, Start action and hints, plus per-theme measurements.

    Args:
        source: Supplies the status on every draw.
        on_start: Runs when Start is pressed.
    """

    def __init__(self, source: StatusSource, on_start: Callable[[], None]) -> None:
        self.source = source
        self.on_start = on_start
        self.detailed = False
        self.hidden = 0
        self.hints: tuple[Hint, ...] = ()
        self.index: IndexSource | None = None
        self._widths: dict[str, int] = {}  # image path or text -> width
        self._on_left: int | None = None

    def _image_width(self, path: str | Path | None) -> int:
        """Return an image's width (PyUI loads the file to measure it, so it's cached).

        Args:
            path: Image, or ``None``.

        Returns:
            Width in pixels (0 for ``None``).
        """
        if not path:
            return 0
        key = str(path)
        if key not in self._widths:
            from display.display import Display

            self._widths[key] = int(Display.get_image_dimensions(key)[0])
        return self._widths[key]

    def _text_width(self, value: str, purpose: str = "BOTTOM_BAR_HINT") -> int:
        """Return a text's width, measured as PyUI measures it (cached).

        Args:
            value: Text.
            purpose: PyUI ``FontPurpose`` name; the hint font by default.

        Returns:
            Width in pixels.
        """
        key = f"\0{purpose}\0{value}"  # never an image path
        if key not in self._widths:
            from display.display import Display
            from display.font_purpose import FontPurpose

            self._widths[key] = int(Display.get_text_dimensions(FontPurpose[purpose], value)[0])
        return self._widths[key]

    def _measure_on_hints(self) -> int:
        """Find where the theme's "On" hints ("A Okay / B Back") end (once per theme).

        Replicates PyUI's ``render_standard_bottom_bar``.

        Returns:
            The first free x for the status.
        """
        from devices.device import Device
        from display.display import Display
        from display.font_purpose import FontPurpose
        from menus.language.language import Language
        from themes.theme import Theme

        width = int(Device.get_device().screen_width())
        font = FontPurpose.DESCRIPTIVE_LIST_TITLE
        confirm = Language.label("confirmText", Theme.confirm_text())
        back = Language.label("backText", Theme.back_text())
        ends = _PAD + self._image_width(Theme.confirm_icon()) + _PAD
        ends += int(Display.get_text_dimensions(font, confirm)[0]) + _PAD
        ends += self._image_width(Theme.back_icon()) + _PAD
        ends += int(Display.get_text_dimensions(font, back)[0]) + _PAD
        return HINTS_LEFT if ends > width * _HIDDEN_HINTS_SHARE else ends + _EDGE

    def _right(self) -> int:
        """Find the last free x: before PyUI's index text on lists, else before the edge.

        Mirrors ``Display.add_index_text``: the count ("12") in the theme's total font after
        the index ("12/", padded to the count's digits) in its index font, and a letter before
        them ("W", the widest) when the list is in alphabetical order.

        Returns:
            The x.
        """
        from devices.device import Device

        right = int(Device.get_device().screen_width()) - _INDEX_PAD
        if self.index is not None:
            count, lettered = self.index()
            index = self._text_width(str(count), "LIST_TOTAL")
            index += self._text_width(f"{count}/", "LIST_INDEX")
            right -= index + _EDGE
            if lettered:
                right -= self._text_width("W", "LIST_INDEX") + _INDEX_PAD
        return right

    def _pyui_hints(self, hints: Sequence[Hint]) -> tuple[list[Any], list[HintSize]]:
        """Turn hints into PyUI's, with their sizes as PyUI will draw them.

        A button the theme has no icon for (L1, R1) is named in its label: "L1: Shift".

        Args:
            hints: Buttons and what they do.

        Returns:
            ``(BottomBarHint list, sizes)``.
        """
        from controller.controller_inputs import ControllerInput
        from menus.common.bottom_bar import BottomBarHint
        from themes.theme import Theme

        shown, sizes = [], []
        for button, label in hints:
            pyui_button = ControllerInput[button.value]
            icon = Theme.context_icon(pyui_button)
            text = _label(label) if icon else f"{button.name.title()}: {_label(label)}"
            text = displayable(text, Text.HINT)
            shown.append(BottomBarHint(pyui_button, text))
            sizes.append(HintSize(self._image_width(icon), self._text_width(text)))
        return shown, sizes

    def frame(self, *, covered: bool, buttons: bool = True) -> _Frame | None:
        """Decide this draw's hints and status, before PyUI draws the bar.

        Args:
            covered: A popup's frozen backdrop is on screen. It already holds the status, and
                redrawing changed text over it would smear on translucent bars (SPRUCE).
            buttons: PyUI draws its button hints on this frame (``render_bottom_bar``'s
                ``render_bottom_bar_icons_and_images``; off for its messages).

        Returns:
            The frame, or ``None`` when the theme has no bottom bar.
        """
        from themes.theme import Theme

        if not Theme.show_bottom_bar():
            return None
        status = None if self.hidden or covered else self.source(self.detailed)
        hints = list(self.hints)
        lead = next((i for i, (button, _) in enumerate(hints) if button not in _AB), len(hints))
        if status is not None and status.action:
            # Right after A and B, and kept like them: it goes with the status, and in a game
            # opened from Spruce's menu it is the session's main action ("Refresh game").
            hints.insert(lead, (Button.START, status.action))
            lead += 1
        from devices.device import Device

        shows = buttons and Theme.show_bottom_bar_buttons()
        contextual = shows and Theme.context_buttons_enabled()
        shown, sizes = self._pyui_hints(hints) if contextual else ([], [])
        if self._on_left is None:
            self._on_left = self._measure_on_hints()
        metrics = Metrics(
            left=self._on_left if shows and not contextual else HINTS_LEFT,
            right=self._right(),
            limit=int(Device.get_device().screen_width()) - _HINTS_RIGHT_PAD,
            space=self._text_width(" ") or 5,  # PyUI's fallback
            icon=self._image_width(status.icon) if status else 0,
            least=_least_width(status.text) if status else 0,
        )
        placement = place(
            status.text if status else "",
            hints=sizes,
            metrics=metrics,
            fit=lambda value, room: fit_text(value, Text.BODY, room),
            keep=lead,
        )
        return _Frame(shown[: placement.hints] if contextual else None, status, placement)

    def draw(self, frame: _Frame) -> None:
        """Draw the status after the bar PyUI just drew, on the hints' baseline.

        The status is information, not a button, so it uses the smaller description font.

        Args:
            frame: This draw's frame.
        """
        from devices.device import Device
        from display.display import Display
        from display.render_mode import RenderMode
        from themes.theme import Theme

        status, placement = frame.status, frame.placement
        if status is None:
            return
        # PyUI draws hint labels and the index with their bottoms this far above the screen's
        # edge, and lifts the icons by half the hint font's baseline offset (bottom_bar.py).
        hint_font = font_purpose(Text.HINT)
        font = font_purpose(Text.BODY)
        hint_baseline = Display.get_font_baseline_offset(hint_font)
        bottom = int(Device.get_device().screen_height()) - max(
            5, Display.get_bottom_bar_height() // 4
        )
        mode = RenderMode.BOTTOM_LEFT_ALIGNED
        if placement.icon_x is not None and status.icon is not None:
            icon_bottom = bottom - hint_baseline // 2
            Display.render_image(str(status.icon), placement.icon_x, icon_bottom, mode)
        if placement.text:
            # The same baseline as the hints' labels, in a font that reaches less far below it.
            text_bottom = bottom - hint_baseline + Display.get_font_baseline_offset(font)
            alpha = _OPAQUE if status.live else None
            color = Theme.text_color(font)
            Display.render_text(
                placement.text, placement.text_x, text_bottom, color, font, mode, alpha=alpha
            )


_bar: _Bar | None = None


def _wrap_render(bar: _Bar, original: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap PyUI's ``BottomBar.render_bottom_bar`` to supply the hints and add the status.

    Args:
        bar: Installed state.
        original: PyUI's bound method.

    Returns:
        The replacement.
    """
    from display.display import Display

    def render_bottom_bar(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — PyUI signature
        """Give PyUI our hints, let it draw the bar, then add the status."""
        text = args[0] if args else kwargs.get("bottom_bar_text")
        buttons = args[1] if len(args) > 1 else kwargs.get("render_bottom_bar_icons_and_images")
        frame = None
        # Leave the bar alone when PyUI shows its own text or hints.
        if text is None and len(args) <= _HINTS_ARG and kwargs.get("bottom_bar_hints") is None:
            try:
                covered = Display.bg_canvas is not None
                frame = bar.frame(covered=covered, buttons=buttons is not False)
            except Exception:  # a broken status must never take the screen down
                logger.exception("Could not lay out the bottom bar")
        if frame is not None and frame.hints is not None:
            kwargs["bottom_bar_hints"] = frame.hints
        result = original(*args, **kwargs)
        if frame is not None and Display.bottom_bar.get_bottom_bar_height() > 0:
            try:
                bar.draw(frame)
            except Exception:
                logger.exception("Could not draw the bottom-bar status")
        return result

    return render_bottom_bar


@contextlib.contextmanager
def installed(source: StatusSource, on_start: Callable[[], None]) -> Iterator[None]:
    """Show the status and hints on every screen and handle Start for the duration of the block.

    Args:
        source: Supplies the status on every draw.
        on_start: Runs when Start is pressed on any screen (popups excepted).

    Yields:
        Nothing.
    """
    global _bar  # noqa: PLW0603 — PyUI's display is a process-wide singleton too
    from display.display import Display

    target = Display.bottom_bar
    original = getattr(target, "render_bottom_bar", None)
    if original is None:
        logger.warning("PyUI has no bottom-bar renderer; hints and sync status stay hidden")
        yield
        return
    _bar = _Bar(source, on_start)
    target.render_bottom_bar = _wrap_render(_bar, original)
    try:
        yield
    finally:
        del target.render_bottom_bar  # back to the class method
        _bar = None


@contextlib.contextmanager
def detailed(enabled: bool = True) -> Iterator[None]:  # noqa: FBT001, FBT002 — a mode switch
    """Ask the status source for the detailed status (with hints) during the block.

    Args:
        enabled: Detailed (home, settings) or progress only (every other screen).

    Yields:
        Nothing.
    """
    bar = _bar
    if bar is None:
        yield
        return
    previous, bar.detailed = bar.detailed, enabled
    try:
        yield
    finally:
        bar.detailed = previous


def set_hints(hints: Sequence[Hint]) -> None:
    """Show these button hints until a screen sets others (custom screens, every frame).

    Args:
        hints: Buttons and what they do, in PyUI's order: A, B, then the screen's own.
    """
    if _bar is not None:
        _bar.hints = tuple(hints)
        _bar.index = None


@contextlib.contextmanager
def hints(shown: Sequence[Hint], index: IndexSource | None = None) -> Iterator[None]:
    """Show these button hints during the block (list views and the keyboard).

    Args:
        shown: Buttons and what they do, in PyUI's order: A, B, then the screen's own.
        index: The list's index, which PyUI draws on the right; ``None`` for no list.

    Yields:
        Nothing.
    """
    bar = _bar
    if bar is None:
        yield
        return
    previous = bar.hints, bar.index
    bar.hints, bar.index = tuple(shown), index
    try:
        yield
    finally:
        bar.hints, bar.index = previous


@contextlib.contextmanager
def hidden() -> Iterator[None]:
    """Hide the status and the Start action during the block; hints still show.

    For the on-screen keyboard, where Start submits the text.

    Yields:
        Nothing.
    """
    bar = _bar
    if bar is None:
        yield
        return
    bar.hidden += 1
    try:
        yield
    finally:
        bar.hidden -= 1


def press_start() -> bool:
    """Run the Start action, if one is installed.

    Returns:
        ``True`` if the press was handled.
    """
    bar = _bar
    if bar is None or bar.hidden:
        return False
    # The action may show pages of its own (key entry), which set their hints; the screen
    # Start was pressed on gets its own back.
    shown = bar.hints, bar.index
    try:
        bar.on_start()
    finally:
        bar.hints, bar.index = shown
    return True
