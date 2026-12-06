"""Pure layout of the bottom bar: PyUI's button hints, then the sync status.

PyUI draws the hints from the left edge (``BottomBar.render_context_bottom_bar``) and the
index text on the right; the bridge draws the status between them. To know where the hints
end, and how many leave room for the status, this mirrors PyUI's arithmetic: the hints start
20 px from the edge, and each one is its button icon, a space, its label and three spaces.

No PyUI or SDL here: widths come in as numbers and through a ``fit`` callable, so the
arithmetic is unit-tested on its own.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

HINTS_LEFT = 20  # PyUI's x_padding in render_context_bottom_bar
GAP_SPACES = 3  # PyUI's gap between hints, in spaces
PYUI_KEEP = 2  # hints PyUI's own fitting never drops (fit_hint_count's keep)


@dataclass(frozen=True, slots=True)
class HintSize:
    """A button hint as PyUI will draw it.

    Attributes:
        icon: Button icon width (0: none).
        label: Label width (0: none).
    """

    icon: int
    label: int


@dataclass(frozen=True, slots=True)
class Metrics:
    """Space available in the bar.

    Attributes:
        left: Where the hints start, or the status when there are none.
        right: Last free x before the index text.
        limit: Where PyUI's own fitting stops the hints, counting the gap after the last one
            (``fit_hint_count``: 10 px from the screen's right edge).
        space: Width of a space in the hint font (PyUI's unit for the gaps).
        icon: Status icon width (0: none).
        least: Narrowest the status text may get before hints make room for it, e.g. its
            first word and an ellipsis (0: no text).
    """

    left: int
    right: int
    limit: int
    space: int
    icon: int
    least: int = 0


@dataclass(frozen=True, slots=True)
class Placement:
    """How many hints PyUI draws, and where the status goes (left edges).

    Attributes:
        hints: How many of the hints, from the first, to hand to PyUI.
        icon_x: Status icon, or ``None`` when there is no room for it.
        text: Fitted status text (empty when there is no room).
        text_x: Status text.
    """

    hints: int
    icon_x: int | None
    text: str
    text_x: int


def hint_width(hint: HintSize, space: int) -> int:
    """Return a hint's width as PyUI lays it out, including the gap after it.

    Args:
        hint: The hint.
        space: Width of a space in the hint font.

    Returns:
        Width in pixels.
    """
    inner = space if hint.icon and hint.label else 0
    return hint.icon + inner + hint.label + space * GAP_SPACES


def place(
    text: str,
    *,
    hints: Sequence[HintSize],
    metrics: Metrics,
    fit: Callable[[str, int], str],
    keep: int = 2,
) -> Placement:
    """Choose how many hints PyUI draws and place the status after them.

    The status text is shortened to fit after the hints. Trailing hints make room when they
    would run into the index text, or leave the status less than its icon and ``least``; the
    first ``keep`` stay unless they don't fit at all. Hints that PyUI would drop itself go too,
    so the status starts where PyUI's hints really end.

    Args:
        text: Status text (may be empty).
        hints: Button hints, most important first.
        metrics: Available space.
        fit: Shortens text to a pixel width.
        keep: Leading hints that give way only to the index text: A and B (PyUI never drops
            those two, ``fit_hint_count``), and Start's, which goes with the status.

    Returns:
        The placement.
    """
    widths = [hint_width(hint, metrics.space) for hint in hints]
    gap = metrics.space * GAP_SPACES
    joint = metrics.space if metrics.icon and metrics.least else 0
    status = metrics.icon + joint + metrics.least
    kept = len(widths)
    while kept:
        end = metrics.left + sum(widths[:kept])  # the gap after the last hint included
        if kept > PYUI_KEEP and end > metrics.limit:  # PyUI would leave this one out
            kept -= 1
            continue
        fits = end + status <= metrics.right if status else end - gap <= metrics.right
        if fits or (kept <= keep and end - gap <= metrics.right):
            break
        kept -= 1
    x = metrics.left + sum(widths[:kept])
    icon_x = x if metrics.icon and x + metrics.icon <= metrics.right else None
    text_x = x + metrics.icon + metrics.space if icon_x is not None else x
    room = metrics.right - text_x
    shown = fit(text, room) if text and room > 0 else ""
    if not shown.rstrip(".…").strip():  # nothing left but an ellipsis
        shown = ""
    return Placement(kept, icon_x, shown, text_x)
