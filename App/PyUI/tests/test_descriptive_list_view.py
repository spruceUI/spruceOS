"""The value column of DescriptiveListView: arrows only on values a menu lets you cycle.

A menu wraps a value in "< >" when it has options to cycle through, and passes it bare when
it has none. The view keeps the arrows only when they were passed in, and never adds them.
"""

import time
import unittest
from unittest import mock

from tests.support import TestSupport
from views.descriptive_list_view import DescriptiveListView
from views.grid_or_list_entry import GridOrListEntry


class DescriptiveListValueTest(unittest.TestCase):
    VALUE_LIMIT = 12  # Theme.scale_with_width_multiplier(25): how long a value may be uncut
    TITLE = "Row"

    def setUp(self):
        theme = mock.MagicMock(**{
            "get_descriptive_list_icon_offset_x.return_value": 0,
            "get_descriptive_list_text_offset_y.return_value": 0,
            "get_descriptive_list_text_from_icon_offset.return_value": 10,
            "get_use_text_for_line_height.return_value": False,
            "scale_with_height_multiplier.return_value": 0,
            "scale_with_width_multiplier.side_effect": lambda n: self.VALUE_LIMIT if n == 25 else 70,
        })
        self.display = mock.MagicMock(**{
            "get_top_bar_height.return_value": 0,
            "render_image.return_value": (0, 0),
            "render_text.return_value": (10, 10),
            "render_scrolling_text.return_value": (10, 10),
            "get_text_dimensions.return_value": (50, 10),
            "get_text_width_from_glyphs.return_value": 5,  # every title fits
        })
        for name, fake in (("Theme", theme), ("Display", self.display)):
            patcher = mock.patch(f"views.descriptive_list_view.{name}", fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        TestSupport.use_device(self, mock.Mock(**{"screen_width.return_value": 640}))

    def view(self, value_text, selected=False, scrolling=False):
        """A one-row view, without the constructor (which measures the theme's images)."""
        view = object.__new__(DescriptiveListView)
        view.options = [GridOrListEntry(self.TITLE, value_text=value_text)]
        view.current_top, view.current_bottom = 0, 1
        view.selected = 0 if selected else -1
        view.icon_and_desc_use_image_in_place_of_icon = None
        view.contains_any_icons = False
        view.selected_bg = "selected.png"
        view.each_entry_width, view.each_entry_height = 640, 40
        view.cut_titles, view.value_widths = {}, {}
        view.scroll_value_text_amount = 0
        view.last_selected = -2  # a different row was drawn last: this frame starts fresh
        view.selected_same_entry_time = view.last_scroll_value_time = time.perf_counter()
        if scrolling:  # the row has been selected long enough for its value to scroll
            view.last_selected = view.selected
            view.selected_same_entry_time = view.last_scroll_value_time = time.perf_counter() - 5
        return view

    def drawn_value(self, value_text, selected=False):
        self.display.reset_mock()  # only this draw: keeps the return values set in setUp
        self.view(value_text, selected)._render()
        drawn = [c.args[0] for c in self.display.render_text.call_args_list if c.args[0] != self.TITLE]
        self.assertEqual(len(drawn), 1, drawn)
        return drawn[0]

    def scrolled_value(self, value_text):
        self.display.reset_mock()
        self.view(value_text, selected=True, scrolling=True)._render()
        scrolled = [c.args[0] for c in self.display.render_scrolling_text.call_args_list]
        self.assertEqual(len(scrolled), 1, scrolled)
        return scrolled[0]

    def test_a_short_value_with_options_keeps_its_arrows(self):
        self.assertEqual(self.drawn_value("<    On    >"), "<    On    >")
        self.assertEqual(self.drawn_value("<    On    >", selected=True), "<    On    >")

    def test_a_short_value_without_options_gets_no_arrows(self):
        self.assertEqual(self.drawn_value("Brick"), "Brick")
        self.assertEqual(self.drawn_value("Brick", selected=True), "Brick")
        self.assertEqual(self.drawn_value(""), "")

    def test_a_long_value_with_options_is_cut_inside_its_arrows(self):
        self.assertEqual(self.drawn_value("<    A very long choice    >"), "< A very lo... >")
        self.assertEqual(self.drawn_value("<    A very long choice    >", selected=True), "< A very long  >")
        self.assertEqual(self.scrolled_value("<    A very long choice    >"), "< A very long choice >")

    def test_a_long_value_without_options_is_cut_with_no_arrows(self):
        # Nothing is cut off either end: its first and last letters are part of the value.
        self.assertEqual(self.drawn_value("Read-only system info"), "Read-only...")
        self.assertEqual(self.drawn_value("Read-only system info", selected=True), "Read-only sy")
        self.assertEqual(self.scrolled_value("Read-only system info"), "Read-only system info")

    def test_no_value_draws_only_the_title(self):
        self.view(None)._render()
        self.assertEqual([c.args[0] for c in self.display.render_text.call_args_list], [self.TITLE])


if __name__ == "__main__":
    unittest.main()
