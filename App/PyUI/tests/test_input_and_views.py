"""Buttons and sticks, the Controller's rules, button remapping, and moving around lists and grids."""
import contextlib
import ctypes
import errno
import io
import json
import os
import struct
import threading
import time
import unittest
from collections import OrderedDict, deque
from types import SimpleNamespace
from unittest import mock

import sdl2

from tests.support import TestSupport
from tests.ui_support import HeadlessUi

TestSupport.use_pyui_config(unittest.TestCase())

from controller import controller as controller_module
from controller import key_watcher_controller
from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from controller.controller_interface import ControllerInterface
from controller.key_state import KeyState
from controller.key_watcher_controller import (
    AxisKeyMappingProvider, DictKeyMappingProvider, HorizontalStickAxis, KeyMappingProvider, KeyWatcherController,
    VerticalStickAxis)
from controller.key_watcher_controller_dataclasses import InputResult, KeyEvent
from controller.sdl import sdl2_controller_interface
from controller.sdl.sdl2_controller_interface import Sdl2ControllerInterface
from devices.miyoo.device_user_config import DeviceUserConfig
from devices.miyoo.user_config import UserConfig
from display.display import Display
from menus.settings.button_remapper import ButtonRemapper
from themes.default_theme_patcher import DefaultThemePatcher
from utils.cached_exists import CachedExists
from views import text_utils
from views.carousel_view import CarouselView
from views.grid_or_list_entry import GridOrListEntry
from views.grid_view import GridView
from views.list_view import ListView
from views.rom_grid_or_list_entry import RomGridOrListEntry
from views.text_utils import TextUtils
from views.view import View

UP, DOWN, LEFT, RIGHT = (ControllerInput.DPAD_UP, ControllerInput.DPAD_DOWN, ControllerInput.DPAD_LEFT, ControllerInput.DPAD_RIGHT)


class StickMappingTest(unittest.TestCase):
    def test_a_push_releases_the_other_direction(self):
        for axis in (HorizontalStickAxis(LEFT, RIGHT), VerticalStickAxis(LEFT, RIGHT)):
            self.assertEqual(axis.get_mapped_events(-11, 10), [InputResult(RIGHT, KeyState.RELEASE), InputResult(LEFT, KeyState.PRESS)])
            self.assertEqual(axis.get_mapped_events(11, 10), [InputResult(LEFT, KeyState.RELEASE), InputResult(RIGHT, KeyState.PRESS)])
            for value in (-10, 0, 10):
                self.assertEqual({e.key_state for e in axis.get_mapped_events(value, 10)}, {KeyState.RELEASE})

    def test_buttons_come_from_the_table_and_sticks_from_their_axis(self):
        press = [InputResult(ControllerInput.A, KeyState.PRESS)]
        provider = AxisKeyMappingProvider({KeyEvent(1, 304, 1): press}, {0: HorizontalStickAxis(LEFT, RIGHT)}, 10)
        self.assertEqual(provider.get_mapped_events(KeyEvent(1, 304, 1)), press)
        self.assertEqual(provider.get_mapped_events(KeyEvent(3, 0, 50))[1], InputResult(RIGHT, KeyState.PRESS))
        self.assertIsNone(provider.get_mapped_events(KeyEvent(3, 9, 50)))
        self.assertIsNone(provider.get_mapped_events(KeyEvent(1, 0, 50)))


class KeyQueueTest(unittest.TestCase):
    def setUp(self):
        self.keys = object.__new__(KeyWatcherController)  # the constructor opens an input node and starts a thread
        self.keys.lock = threading.Lock()
        self.keys.input_ready = threading.Condition(self.keys.lock)
        self.keys.__dict__.update(held_controller_inputs=OrderedDict(), input_queue=deque(), last_held_input=None, woken=False)

    def test_queued_keys_then_the_held_one(self):
        self.keys.held_controller_inputs[UP] = 0
        self.keys.inject_input(ControllerInput.A)
        self.assertEqual(self.keys.get_input(0), ControllerInput.A)
        self.assertFalse(self.keys.still_held_down())
        self.assertEqual(self.keys.get_input(0), UP)
        self.assertTrue(self.keys.still_held_down())
        self.keys.clear_input_queue()
        self.assertIsNone(self.keys.get_input(0))
        self.assertIsNone(self.keys.last_input())

    def test_a_pending_key_can_be_seen_without_taking_it(self):
        self.assertFalse(self.keys.has_pending_input())
        self.keys.inject_input(ControllerInput.A)
        self.assertTrue(self.keys.has_pending_input())
        self.assertEqual(self.keys.get_input(0), ControllerInput.A)

    def test_clear_input_stops_although_a_key_is_held(self):
        self.keys.held_controller_inputs[UP] = 0
        self.keys.clear_input()
        self.assertEqual(self.keys.last_input(), UP)

    def test_a_wake_or_a_key_ends_the_wait(self):
        self.keys.wake()
        self.assertIsNone(self.keys.get_input(60000))
        timer = threading.Timer(0.02, self.keys.inject_input, [ControllerInput.B])
        timer.start()
        self.addCleanup(timer.join)
        self.assertEqual(self.keys.get_input(60000), ControllerInput.B)

    def test_a_touch_brings_its_point(self):
        self.addCleanup(Controller.take_touch_point)
        self.keys.inject_touch_input(ControllerInput.TOUCH_TAP, (3, 4))
        self.assertEqual(self.keys.get_input(0), ControllerInput.TOUCH_TAP)
        self.assertEqual(Controller.take_touch_point(), (3, 4))
        self.assertIsNone(Controller.take_touch_point())


class ControllerTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.interface = mock.Mock()
        self.device = TestSupport.use_device(self, mock.Mock())
        self.device.get_system_config.return_value.get_input_rate_limit_ms.return_value = 50
        for patcher in (mock.patch.object(controller_module.time, "monotonic", lambda: self.now),
                        mock.patch.object(UserConfig, "config", {"turboDelayMs": 300}),
                        mock.patch.multiple(Controller, controller_interface=self.interface, last_controller_input=None,
                                            _input_history=[], _watch_for_secret_code=False, _screensaver_holds=0,
                                            return_count_of_current_input=0, get_input_called_again=True, last_hold_return_time=0,
                                            hold_delay=0, last_press_time_map={}, non_sdl_input=None, is_check_for_hotkey=False,
                                            render_required_callback=None, _redraw_requested=False, _game_running=False,
                                            screensaver_input_tracking_time=0)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def poll(self):
        Controller.get_input_called_again = True
        return Controller.last_input()

    def test_sticks_act_as_the_dpad(self):
        for stick in ("LEFT", "RIGHT"):
            for direction in ("UP", "DOWN", "LEFT", "RIGHT"):
                Controller.set_last_input(ControllerInput[f"{stick}_STICK_{direction}"])
                self.assertEqual(Controller.last_controller_input, ControllerInput[f"DPAD_{direction}"])

    def test_a_held_button_repeats_after_the_turbo_delay(self):
        Controller.last_controller_input = DOWN
        self.assertEqual(self.poll(), DOWN)
        self.now += 0.29
        self.assertIsNone(self.poll())
        self.now += 0.02
        self.assertEqual(self.poll(), DOWN)
        self.now += 0.04
        self.assertIsNone(self.poll())
        self.now += 0.02
        self.assertEqual(self.poll(), DOWN)

    def test_asking_twice_about_one_press_gives_it_twice(self):
        Controller.last_controller_input = DOWN
        self.assertEqual((self.poll(), Controller.last_input(), Controller.last_input()), (DOWN, DOWN, DOWN))

    def test_menu_does_not_repeat(self):
        Controller.last_controller_input = ControllerInput.MENU
        self.assertEqual(self.poll(), ControllerInput.MENU)
        self.now += 10
        self.assertIsNone(self.poll())

    def test_the_secret_code_leaves_the_locked_modes(self):
        Controller._watch_for_secret_code = True
        for button in (LEFT, *Controller._SECRET_CODE[:-1]):
            Controller.set_last_input(button)
        self.device.exit_pyui.assert_not_called()
        Controller.set_last_input(Controller._SECRET_CODE[-1])
        self.device.exit_pyui.assert_called_once()
        self.device.get_system_config().set_kid_mode_enabled.assert_called_once_with(False)

    def test_the_codes_a_press_does_not_start_a_game(self):
        Controller._watch_for_secret_code = True
        for button in Controller._SECRET_CODE_PREFIX:
            Controller.set_last_input(button)
        self.assertIsNone(Controller.last_controller_input)

    def test_volume_acts_at_once_but_waits_during_a_menu_chord(self):
        Controller.non_sdl_input_event(ControllerInput.VOLUME_UP, True)
        self.device.special_input.assert_called_once_with(ControllerInput.VOLUME_UP, 0)
        Controller.is_check_for_hotkey = True
        Controller.non_sdl_input_event(ControllerInput.VOLUME_UP, True)
        self.device.special_input.assert_called_once()
        self.assertEqual(Controller.non_sdl_input, ControllerInput.VOLUME_UP)

    def test_power_acts_on_a_short_press_and_prompts_on_a_long_one(self):
        power = ControllerInput.POWER_BUTTON
        Controller.non_sdl_input_event(power, True)
        self.now += 0.5
        Controller.non_sdl_input_event(power, False)
        self.device.special_input.assert_called_once_with(power, 0)
        Controller.non_sdl_input_event(power, True)
        self.now += 2.5
        Controller.non_sdl_input_event(power, True)
        Controller.non_sdl_input_event(power, False)
        self.device.special_input.assert_called_once()
        Controller.render_required_callback()
        self.device.special_input.assert_called_with(power, 2.5)

    def test_menu_with_volume_changes_the_backlight(self):
        Controller.perform_hotkey(ControllerInput.VOLUME_UP)
        Controller.perform_hotkey(ControllerInput.VOLUME_DOWN)
        Controller.perform_hotkey(ControllerInput.A)
        self.device.raise_lumination.assert_called_once()
        self.device.lower_lumination.assert_called_once()

    def test_screensaver_holds_nest_and_the_idle_time_starts_over(self):
        Controller.hold_screensaver(True)
        Controller.hold_screensaver(True)
        Controller.hold_screensaver(False)
        self.assertFalse(Controller._screensaver_allowed())
        self.assertEqual(Controller.screensaver_input_tracking_time, 0)
        Controller.hold_screensaver(False)
        Controller.hold_screensaver(False)
        self.assertTrue(Controller._screensaver_allowed())
        self.assertEqual(Controller.screensaver_input_tracking_time, self.now)

    def test_how_long_a_screen_waits_before_it_is_drawn_again(self):
        # ms since the last change, frames that looked the same since -> seconds until the next one
        for since_change, unchanged, expected in ((10, 0, 0), (10, 1, 0.05), (70, 3, 0.05), (1400, 9, 0.04), (1600, 2, 0.02), (1600, 6, 0.99)):
            with self.subTest(since_change=since_change, unchanged=unchanged), \
                    mock.patch.multiple(Display, _last_change_time=self.now - since_change / 1000,
                                        _last_present_time=self.now - 0.01, _unchanged_frames=unchanged), \
                    mock.patch.multiple(Controller, _last_press_time=0, last_input_time=0):
                self.assertAlmostEqual(Controller._default_timeout(), expected)
                Controller._redraw_requested = True
                self.assertEqual(Controller._default_timeout(), 0)

    def test_a_press_is_followed_by_few_redraws_until_a_long_title_scrolls(self):
        # ms since the last change, ms from the press to it, frames that looked the same since -> seconds
        for since_change, after_press, unchanged, expected in (
                (10, 20, 0, 0),         # changed just now: look again at once
                (10, 20, 1, 0.24), (300, 20, 2, 0.2), (990, 20, 4, 0.01),   # a frame is due at 1 s
                (1030, 20, 5, 0.05),    # the title may scroll now
                (10, 1010, 1, 0.05),    # it scrolls: no button made this change
                (10, -5, 1, 0.24)):     # pressed again since
            with self.subTest(since_change=since_change, after_press=after_press), \
                    mock.patch.multiple(Display, _last_change_time=self.now - since_change / 1000,
                                        _last_present_time=self.now - 0.01, _unchanged_frames=unchanged), \
                    mock.patch.multiple(Controller, last_input_time=0,
                                        _last_press_time=self.now - (since_change + after_press) / 1000):
                self.assertAlmostEqual(Controller._default_timeout(), expected)

    def test_the_screensaver_starts_after_the_themes_timeout(self):
        display = mock.Mock()
        with mock.patch.object(controller_module.Theme, "get_screensaver_timeout_sec", return_value=60), \
                mock.patch.multiple(Controller, _screensaver_active=False, _screensaver_ignore_input_until=0):
            Controller.screensaver_input_tracking_time = self.now - 59
            self.assertFalse(Controller._try_start_screensaver(display))
            Controller.screensaver_input_tracking_time = self.now - 60
            self.assertTrue(Controller._try_start_screensaver(display))
            self.assertTrue(Controller._screensaver_active)
            Controller.screensaver_input_tracking_time = 0
            Controller._game_running = True
            self.assertFalse(Controller._try_start_screensaver(display))
        display.blank_screen.assert_called_once()

    def test_menu_hold_time_falls_back_to_two_seconds(self):
        for value, seconds in (("0.5", 0.5), (None, 2.0), ("long", 2.0)):
            with mock.patch("utils.cfw_system_config.CfwSystemConfig.get_selected_value", return_value=value):
                self.assertEqual(Controller.menu_hold_time_seconds(), seconds)


class ButtonRemapperTest(unittest.TestCase):
    A, B, X, Y = ControllerInput.A, ControllerInput.B, ControllerInput.X, ControllerInput.Y

    def setUp(self):
        path = TestSupport.write_json(TestSupport.temp_dir(self) / "device.json", {})
        self.path = str(path)
        self.config = DeviceUserConfig(self.path)
        self.remapper = ButtonRemapper(self.config)

    def assert_required_reachable(self):
        reachable = {self.remapper.get_mappping(button) for button in ControllerInput}
        self.assertEqual(ButtonRemapper.REQUIRED_BUTTONS - reachable, set())

    def test_an_optional_button_is_simply_mapped(self):
        self.remapper.update_mapping(self.X, self.A)
        self.assertEqual(self.config.get_button_mapping(), {self.X: self.A})

    def test_a_required_button_is_swapped(self):
        self.remapper.update_mapping(self.A, self.B)
        self.assertEqual(self.config.get_button_mapping(), {self.A: self.B, self.B: self.A})

    def test_mapping_a_button_to_itself_forgets_it(self):
        self.remapper.update_mapping(self.X, self.Y)
        self.remapper.update_mapping(self.X, self.X)
        self.assertEqual(self.config.get_button_mapping(), {})

    def test_required_buttons_stay_reachable_through_a_chain_of_swaps(self):
        for physical, wanted in ((self.A, self.B), (self.B, UP), (self.A, self.X), (UP, self.B), (self.A, self.A)):
            self.remapper.update_mapping(physical, wanted)
            self.assertEqual(self.remapper.get_mappping(physical), wanted)
            self.assert_required_reachable()

    def test_layouts_replace_the_whole_mapping_and_are_saved(self):
        swapped = {self.A: self.B, self.B: self.A, self.X: self.Y, self.Y: self.X}
        self.assertEqual(self.remapper.get_layout(), "Nintendo")
        self.remapper.update_mapping(ControllerInput.L1, ControllerInput.R1)
        for layout, mapping in (("Xbox", swapped), ("Nintendo", {})):
            self.remapper.set_layout(layout)
            self.assertEqual(self.remapper.get_layout_options(), ["Nintendo", "Xbox"])
            reloaded = ButtonRemapper(DeviceUserConfig(self.path))
            self.assertEqual((reloaded.get_layout(), reloaded.button_mapping), (layout, mapping))

    def test_any_other_mapping_is_the_custom_layout(self):
        self.remapper.set_layout("Xbox")
        self.remapper.update_mapping(self.X, self.X)
        mapping = dict(self.remapper.button_mapping)
        self.assertEqual(self.remapper.get_layout(), "Custom")
        self.assertEqual(self.remapper.get_layout_options(), ["Nintendo", "Xbox", "Custom"])
        self.remapper.set_layout("Custom")
        self.assertEqual(self.config.get_button_mapping(), mapping)

    def test_remapping_a_button_leaves_the_layouts_alone(self):
        for layout in ("Nintendo", "Xbox"):
            self.remapper.set_layout(layout)
            self.remapper.update_mapping(ControllerInput.L1, ControllerInput.R1)
            self.assertEqual(self.remapper.get_layout(), "Custom")
            self.remapper.set_layout(layout)
            self.assertEqual(self.remapper.get_layout(), layout)


class ViewTestCase(unittest.TestCase):
    def entries(self, *names):
        return [GridOrListEntry(primary_text=name) for name in names]


class LetterSkipTest(ViewTestCase):
    def move(self, selected, amount, skip=True):
        view = View()
        view.options = self.entries("Alpha", "apple", "Beta", "Cat", "cow")
        view.selected = selected
        return selected + view.calculate_amount_to_move_by(amount, skip)

    def test_jumps_to_the_next_letter_and_wraps(self):
        self.assertEqual([self.move(i, 5) for i in range(5)], [2, 2, 3, 0, 0])
        self.assertEqual([self.move(i, -5) for i in range(5)], [4, 4, 1, 2, 2])

    def test_single_steps_and_plain_pages_are_kept(self):
        self.assertEqual((self.move(0, 1), self.move(0, 3, skip=False)), (1, 3))

    def test_hints_may_depend_on_the_selection(self):
        view = View()
        self.assertIsNone(view.get_bottom_bar_hints())
        view.set_bottom_bar_hints_provider("fixed")
        self.assertEqual(view.get_bottom_bar_hints(), "fixed")
        view.get_selected_option = lambda: "game"
        view.set_bottom_bar_hints_provider(lambda selected: f"A: {selected}")
        self.assertEqual(view.get_bottom_bar_hints(), "A: game")


class ListViewTest(ViewTestCase):
    class Rows(ListView):
        def _render(self):
            pass

        def get_row_geometry(self):
            return 100, 20

    def view(self, count, visible, selected=0):
        view = self.Rows()
        view.options = self.entries(*[f"{i:02}" for i in range(count)])
        view.selected = selected
        view.current_bottom = visible
        view.adjust_selected_top_bottom_for_overflow()
        return view

    def window(self, view):
        return view.selected, view.current_top, view.current_bottom

    def move(self, view, amount):
        view.adjust_selected(amount, skip_by_letter=False)
        view.adjust_selected_top_bottom_for_overflow()
        return self.window(view)

    def test_the_window_follows_the_selection(self):
        view = self.view(10, 3)
        self.assertEqual([self.move(view, 1) for _ in range(3)], [(1, 0, 3), (2, 0, 3), (3, 1, 4)])

    def test_ends_wrap(self):
        view = self.view(10, 3)
        self.assertEqual(self.move(view, -1), (9, 7, 10))
        self.assertEqual(self.move(view, 1), (0, 0, 3))

    def test_a_page_stops_at_the_end(self):
        view = self.view(5, 3, selected=3)
        self.assertEqual(self.move(view, 3)[0], 4)
        self.assertEqual(self.move(self.view(5, 3, selected=1), -3), (0, 0, 3))

    def test_an_empty_list(self):
        view = self.Rows()
        view.options, view.selected = [], 0
        view.adjust_selected(1, skip_by_letter=True)
        self.assertIsNone(view.get_selected_option())
        self.assertIsNone(view.row_at_touch_point((0, 100)))

    def test_center_selection_stays_inside_the_list(self):
        for selected, window in ((5, (3, 8)), (1, (0, 5)), (9, (5, 10))):
            view = self.view(10, 5, selected)
            view.center_selection()
            self.assertEqual((view.current_top, view.current_bottom), window)

    def test_a_tap_finds_its_row(self):
        view = self.view(10, 3, selected=5)
        self.assertEqual([view.row_at_touch_point((0, y)) for y in (99, 100, 139, 159, 160)], [None, 3, 4, 5, None])
        self.assertIsNone(view.row_at_touch_point(None))

    def test_touch_scrolling_keeps_the_row_under_the_finger(self):
        view = self.view(10, 3, selected=1)
        view.scroll_touch_by(4)
        self.assertEqual(self.window(view), (5, 4, 7))
        self.assertTrue(view.touch_can_scroll(DOWN))
        view.scroll_touch_by(99)
        self.assertEqual(self.window(view), (8, 7, 10))
        self.assertFalse(view.touch_can_scroll(DOWN))
        self.assertTrue(view.touch_can_scroll(UP))


class GridViewTest(ViewTestCase):
    def grid(self, count, cols, rows, wrap=True):
        view = object.__new__(GridView)  # the constructor measures images on the display
        view.options = self.entries(*[str(i) for i in range(count)])
        view.__dict__.update(cols=cols, rows=rows, selected=0, current_left=0, current_right=min(cols * rows, count),
                             wrap_around_single_row=wrap, x_pad=10, usable_width=300, icon_width=300 / cols)
        return view

    def select(self, view, index):
        view.selected = index
        view.correct_selected_for_off_list()
        return view.selected, view.current_left, view.current_right

    def test_rows_scroll_whole_and_the_selection_wraps(self):
        view = self.grid(10, 3, 2)
        self.assertEqual(self.select(view, 6), (6, 3, 9))
        self.assertEqual(self.select(view, 1), (1, 0, 6))
        self.assertEqual(self.select(view, 10), (0, 0, 6))
        self.assertEqual(self.select(view, -1), (9, 6, 12))

    def test_a_single_row_wraps_round_the_nearest_way(self):
        view = self.grid(6, 3, 1)
        self.assertEqual(self.select(view, -1), (5, 5, 2))
        self.assertTrue(view.single_row_in_window())
        self.assertEqual(self.select(view, 2), (2, 0, 3))

    def test_a_single_row_without_wrapping_slides(self):
        view = self.grid(6, 3, 1, wrap=False)
        self.assertEqual(self.select(view, 3), (3, 1, 4))
        self.assertEqual(self.select(view, -1), (5, 3, 0 + 6))

    def test_a_tap_finds_its_cell(self):
        view = self.grid(5, 3, 2)
        with mock.patch("views.grid_view.Display") as display:
            display.get_top_bar_height.return_value = 40
            display.get_usable_screen_height.return_value = 200
            points = {(15, 50): 0, (305, 50): 2, (115, 150): 4, (305, 150): None, (5, 50): None, (315, 50): None, (15, 30): None, (15, 240): None}
            for point, index in points.items():
                self.assertEqual(view.cell_at_touch_point(point), index, point)

    def test_touch_scrolling_moves_by_rows_and_stops_at_the_last(self):
        view = self.grid(10, 3, 2)
        view.scroll_touch_by(1)
        self.assertEqual((view.selected, view.current_left, view.current_right), (3, 3, 9))
        view.scroll_touch_by(5)
        self.assertEqual((view.current_left, view.current_right), (6, 10))
        self.assertFalse(view.touch_can_scroll(DOWN))


class CarouselTest(ViewTestCase):
    def carousel(self, cols, **options):
        view = object.__new__(CarouselView)  # the constructor reads the theme
        view.options = self.entries("a", "b", "c", "d", "e", "f", "g")
        view.__dict__.update(dict(cols=cols, selected=0, selected_offset=0, selected_entry_width_percent=40,
                                  shrink_further_away=False, sides_hang_off_edge=False), **options)
        return view

    def test_the_selection_is_in_the_middle(self):
        visible, index = self.carousel(3).get_visible_options()
        self.assertEqual(([e.get_primary_text() for e in visible], index), (["g", "a", "b"], 1))
        visible, index = self.carousel(3, sides_hang_off_edge=True).get_visible_options()
        self.assertEqual(([e.get_primary_text() for e in visible], index), (["f", "g", "a", "b", "c"], 2))

    def test_widths_fill_the_screen_and_shrink_from_the_middle(self):
        for shrink in (False, True):
            widths = self.carousel(5, shrink_further_away=shrink).get_width_percentages()
            self.assertAlmostEqual(sum(widths), 100)
            self.assertEqual(widths, widths[::-1])
            self.assertEqual(max(widths), widths[2])
        self.assertLess(widths[0], widths[1])

    def test_with_sides_hanging_off_the_outer_halves_do_not_count(self):
        widths = self.carousel(5, sides_hang_off_edge=True).get_width_percentages()
        self.assertAlmostEqual(sum(widths) - (widths[0] + widths[-1]) / 2, 100)


class ScrollingTextTest(unittest.TestCase):
    def setUp(self):
        display = mock.patch.object(text_utils, "Display").start()
        self.addCleanup(mock.patch.stopall)
        display.get_space_dimensions.return_value = (10, 20)
        display.get_text_dimensions.side_effect = lambda purpose, text: (10 * len(text), 20)

    def test_by_width(self):
        self.assertEqual(TextUtils.scroll_string("abc", 0, 150), "abc" + " " * 12)
        self.assertEqual(TextUtils.scroll_string("abc", 1, 10), "bc" + " " * 8 + "a")
        self.assertEqual(TextUtils.scroll_string("abc", 11, 10), "abc" + " " * 8)
        self.assertEqual(TextUtils.scroll_string("", 1, 10), "")

    def test_centred(self):
        self.assertEqual(TextUtils.scroll_string_centered("abc", 0, 30), "    abc    ")
        self.assertEqual(TextUtils.scroll_string_centered("abc", 4, 30), "abc        ")
        self.assertEqual(TextUtils.scroll_string_centered("abc", 4, None), "abc")

    def test_by_characters(self):
        self.assertEqual(TextUtils.scroll_string_chars("abc", 2, 3), "abc")
        self.assertEqual(TextUtils.scroll_string_chars("abcdef", 0, 3), "abc")
        self.assertEqual(TextUtils.scroll_string_chars("abcdef", 5, 4, padding_spaces_count=2), "f  a")
        self.assertEqual(TextUtils.scroll_string_chars("abcdef", 8, 3, padding_spaces_count=2), "abc")


class ListEntryTest(unittest.TestCase):
    def setUp(self):
        CachedExists.clear()
        self.addCleanup(CachedExists.clear)
        self.folder = TestSupport.temp_dir(self)
        TestSupport.use_device(self, mock.Mock(**{"get_boxart_small_resize_dimensions.return_value": (200, 200),
                                                  "get_boxart_medium_resize_dimensions.return_value": (400, 300)}))

    def art(self, folder):
        path = self.folder / folder / "a.qoi"
        path.parent.mkdir(exist_ok=True)
        path.write_text("")
        CachedExists.clear()
        return str(path)

    def test_the_smallest_art_that_is_large_enough(self):
        full = self.art("Imgs")
        entries = (GridOrListEntry("a", image_path=full),
                   RomGridOrListEntry("a", None, "a.gb", "GB", None, False, lambda *args: full, None))
        for entry in entries:
            self.assertEqual(entry.get_image_path_ideal(100, 100), full)
        medium = self.art("Imgs_med")
        for entry in entries:
            self.assertEqual(entry.get_image_path_ideal(100, 100), medium)
        small = self.art("Imgs_small")
        for entry in entries:
            self.assertEqual([entry.get_image_path_ideal(*size) for size in ((200, 999), (400, 999), (999, 300), (999, 999), (None, None))],
                             [small, medium, medium, full, full])
            self.assertIsNone(entry.get_image_path_small(None))

    def test_images_and_descriptions_are_looked_up_once(self):
        search = mock.Mock(return_value="/x.png")
        describe = mock.Mock(return_value="About")
        entry = GridOrListEntry("a", image_path_searcher=search, description=describe, value="v")
        for _ in range(2):
            self.assertEqual((entry.get_image_path(), entry.get_description()), ("/x.png", "About"))
        search.assert_called_once_with("v")
        describe.assert_called_once_with()
        find = mock.Mock(return_value=None)
        rom = RomGridOrListEntry("a", None, "a.gb", "GB", None, False, find, None)
        rom.get_image_path(), rom.get_image_path_selected()
        find.assert_called_once()

    def test_a_rom_may_have_an_icon_only_with_something_to_find_it(self):
        def rom(get_favorite_icon):
            return RomGridOrListEntry("a", None, "a.gb", "GB", None, False, None, get_favorite_icon)
        find = mock.Mock(return_value=None)
        self.assertTrue(rom(find).contains_potential_icon())
        find.assert_not_called()
        self.assertFalse(rom(None).contains_potential_icon())

    def test_extra_data_is_optional(self):
        self.assertIsNone(RomGridOrListEntry("a", None, "a.gb", "GB", None, False, None, None).get_extra_data())
        self.assertIsNone(GridOrListEntry("a").get_extra_data())
        self.assertEqual(GridOrListEntry("a", extra_data="x").get_extra_data(), "x")

    def test_the_value_defaults_to_the_text(self):
        self.assertEqual(GridOrListEntry("a").get_value(), "a")
        self.assertEqual(GridOrListEntry("a", value=0).get_value(), 0)

    def test_sorting_may_ignore_articles(self):
        entry = GridOrListEntry(" The Game ")
        with mock.patch.object(UserConfig, "config", {}):
            self.assertEqual(entry.get_sort_key(), "the game")
        with mock.patch.object(UserConfig, "config", {"ignoreArticlesWhenSorting": True}):
            self.assertEqual(entry.get_sort_key(), "game, the")


class ThemePatcherTest(unittest.TestCase):
    def setUp(self):
        self.theme = TestSupport.temp_dir(self)

    def scale(self, config, scale=2, width=1.0, height=1.0, reset=False):
        TestSupport.write_json(self.theme / "config.json", config)
        out = self.theme / "config_out.json"
        DefaultThemePatcher.scale_config_json(str(self.theme / "config.json"), str(out), scale, width, height, reset)
        return json.loads(out.read_text())

    def test_sizes_scale_and_the_rest_does_not(self):
        self.assertEqual(self.scale({"list": {"size": 10, "FontSize": 11, "color": "#fff", "count": 4}, "a": [{"titleSize": 3}], "grid1x4": "x"}),
                         {"list": {"size": 20, "FontSize": 22, "color": "#fff", "count": 4}, "a": [{"titleSize": 6}], "grid1x4": "x"})

    def test_a_wider_or_taller_screen_gets_more_columns_or_rows(self):
        config = {"mainMenuColCount": 4, "gameSelectRowCount": 2, "recentsEnabled": False}
        self.assertEqual(self.scale(config, width=1.34, reset=True), {"mainMenuColCount": 5, "gameSelectRowCount": 2, "recentsEnabled": True})
        self.assertEqual(self.scale(config, height=1.5), {"mainMenuColCount": 4, "gameSelectRowCount": 3, "recentsEnabled": False})

    def test_the_screensaver_block_is_copied(self):
        self.assertEqual(self.scale({"screensaver": {"size": 5}, "size": 5}), {"size": 10, "screensaver": {"size": 5}})

    def test_loading_frame_prefixes(self):
        prefixes = lambda: DefaultThemePatcher.loading_frame_prefixes(str(self.theme), 640, 480)
        self.assertEqual(prefixes(), ("app_loading",))
        TestSupport.write_json(self.theme / "config.json", {"loadingScreens": {"loadingPrefix": "spin", "screens": {
            "a": {"loadingPrefix": "art"}, "b": {"loadingPrefix": ""}, "c": 5}}})
        self.assertEqual(prefixes(), ("app_loading", "art", "spin"))
        TestSupport.write_json(self.theme / "config_640x480.json", {"loadingScreens": []})
        self.assertEqual(prefixes(), ("app_loading",))

    def resized(self, size, name="a.png", folder="skin"):
        """(width, height, keeps aspect) an image of a 640x480 theme gets on a 1280x720 screen."""
        tool = mock.Mock(**{"get_image_dimensions.return_value": size})
        TestSupport.use_device(self, SimpleNamespace(get_image_utils=lambda: tool))
        source = self.theme / folder / name
        source.parent.mkdir(exist_ok=True)
        source.write_bytes(b"image")
        target = self.theme / ("out_" + name)
        DefaultThemePatcher.scale_image(str(source), str(target), 1.5, 640, 480, 1280, 720, ("app_loading",))
        self.assertEqual(target.read_bytes(), b"image")  # not written by the tool: copied
        target.unlink()
        return (*tool.resize_image.call_args.args[2:], tool.resize_image.call_args.kwargs["preserve_aspect_ratio"])

    def test_images_that_fill_the_screen_still_do(self):
        self.assertEqual(self.resized((100, 50)), (150, 75, True))
        self.assertEqual(self.resized((640, 480)), (1280, 720, False))
        self.assertEqual(self.resized((640, 60)), (1280, 90, False))
        self.assertEqual(self.resized((50, 480)), (75, 720, False))
        self.assertEqual(self.resized((640, 480), folder="icons"), (960, 720, True))
        self.assertEqual(self.resized((320, 240), name="app_loading_1.png"), (960, 720, False))


class Unplugged(BaseException):
    """Ends poll_keyboard, which otherwise runs for as long as PyUI does."""


class EvdevControllerTest(unittest.TestCase):
    """KeyWatcherController reading a /dev/input node."""
    A_DOWN, A_UP, HELD = (1, 304, 1), (1, 304, 0), (1, 304, 2)
    KEYS = {KeyEvent(1, 304, 1): [InputResult(ControllerInput.A, KeyState.PRESS)],
            KeyEvent(1, 304, 0): [InputResult(ControllerInput.A, KeyState.RELEASE)]}

    def setUp(self):
        TestSupport.logger()
        self.opened = mock.Mock(return_value=70)
        self.closed = mock.Mock()
        real_close = os.close
        for patcher in (mock.patch.object(key_watcher_controller.os, "open", self.opened),
                        mock.patch.object(key_watcher_controller.threading, "Thread"),
                        mock.patch.object(key_watcher_controller.time, "sleep")):
            patcher.start()
            self.addCleanup(patcher.stop)
        if not hasattr(os, "set_blocking"):  # Windows, before Python 3.12
            os.set_blocking = lambda fd, blocking: None
            self.addCleanup(delattr, os, "set_blocking")
        self.keys = KeyWatcherController("/dev/input/event3", DictKeyMappingProvider(self.KEYS))
        for fd in (self.keys._signal_read_fd, self.keys._signal_write_fd):
            self.addCleanup(real_close, fd)

    def poll(self, *steps):
        """Run the reading thread's loop over key events, raw data and errors."""
        steps = list(steps)

        def select(reading, *_):
            if not steps:
                raise Unplugged()
            return ([self.keys._signal_read_fd] if steps[0] == "signal" else [reading[0]]), [], []

        def read(fd, size):
            step = steps.pop(0)
            if isinstance(step, Exception):
                raise step
            return struct.pack("llHHI", 0, 0, *step) if isinstance(step, tuple) else b"x" if step == "signal" else step
        with mock.patch.object(key_watcher_controller.select, "select", select), \
                mock.patch.object(key_watcher_controller.os, "read", read), \
                mock.patch.object(key_watcher_controller.os, "close", self.closed), self.assertRaises(Unplugged):
            self.keys.poll_keyboard()

    def test_a_press_is_queued_once_and_held_until_released(self):
        self.poll(self.A_DOWN, self.A_DOWN, self.HELD)
        self.assertEqual(list(self.keys.input_queue), [ControllerInput.A])
        self.assertEqual(self.keys.get_input(0), ControllerInput.A)
        self.assertTrue(self.keys.still_held_down())
        self.poll(self.A_UP)
        self.assertFalse(self.keys.still_held_down())
        self.assertIsNone(self.keys.get_input(0))

    def test_a_signal_ends_a_wait(self):
        self.poll("signal")
        self.assertIsNone(self.keys.get_input(60000))
        self.assertEqual(self.keys.signal_wakeup_fd(), self.keys._signal_write_fd)

    def test_a_pad_that_comes_back_holds_nothing(self):
        self.opened.side_effect = [OSError("not yet"), 71]
        with self.assertLogs("pyui-tests", "ERROR"):
            self.poll(self.A_DOWN, OSError(errno.ENODEV, "gone"), OSError(errno.ENODEV, "gone"), OSError(errno.EINTR, "signal"))
        self.assertEqual((self.keys.fd, dict(self.keys.held_controller_inputs)), (71, {}))
        self.closed.assert_called_once_with(70)

    def test_an_unknown_error_ends_the_thread(self):
        with mock.patch.object(key_watcher_controller.select, "select", side_effect=OSError(errno.EINVAL, "no")), \
                self.assertLogs("pyui-tests", "ERROR"):
            self.keys.poll_keyboard()

    def test_half_an_event_and_a_failing_table_are_skipped(self):
        with self.assertLogs("pyui-tests", "ERROR") as logs:
            self.poll(b"xx", self.A_DOWN)
        self.assertIn("Short read", logs.output[0])
        self.assertEqual(self.keys.get_input(0), ControllerInput.A)
        self.keys.mapping_provider = KeyMappingProvider()
        with self.assertLogs("pyui-tests", "ERROR"):
            self.poll(self.A_UP)

    def test_key_changes_are_printed_when_asked(self):
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            self.poll(self.A_DOWN, self.A_UP)
            self.keys.print_key_state_changes()
            self.poll(self.A_DOWN, self.A_DOWN, self.A_UP, self.A_UP)
        self.assertEqual(printed.getvalue().splitlines(), [f"KEY,{ControllerInput.A},PRESS", f"KEY,{ControllerInput.A},RELEASE"])

    def test_the_last_event_can_be_put_back(self):
        self.poll(self.A_DOWN)
        self.keys.get_input(0)
        self.keys.held_controller_inputs.clear()
        self.keys.cache_last_event()
        self.assertIsNone(self.keys.last_input())
        self.keys.restore_cached_event()
        self.assertEqual(self.keys.last_input(), ControllerInput.A)

    def test_an_event_may_arrive_in_pieces(self):
        data = struct.pack("llHHI", 0, 0, *self.A_DOWN)
        with mock.patch.object(key_watcher_controller.os, "read", side_effect=[data[:3], BlockingIOError(), data[3:], b""]):
            self.assertEqual(self.keys.read_event(5)[2:], self.A_DOWN)
            self.assertIsNone(self.keys.read_event(5))

    def test_a_node_that_does_not_open(self):
        self.opened.side_effect = OSError("no such node")
        real_close = os.close
        with self.assertLogs("pyui-tests", "WARNING"):
            keys = KeyWatcherController("/dev/input/event9", DictKeyMappingProvider({}))
        self.addCleanup(real_close, keys._signal_read_fd)
        self.addCleanup(real_close, keys._signal_write_fd)
        self.assertIsNone(keys.signal_wakeup_fd())
        with self.assertLogs("pyui-tests", "ERROR"):
            keys.poll_keyboard()
        # What only SDL's interface has anything to do for.
        self.assertEqual([keys.init_controller(), keys.re_init_controller(), keys.close(), keys.force_refresh()], [None] * 4)


class ControllerInterfaceTest(unittest.TestCase):
    class Plain(ControllerInterface):
        def __init__(self):
            self.injected = []

        def inject_input(self, controller_input):
            self.injected.append(controller_input)

    Plain.__abstractmethods__ = frozenset()

    def test_a_touch_is_an_input_with_a_point(self):
        self.addCleanup(Controller.take_touch_point)
        interface = self.Plain()
        interface.inject_touch_input(ControllerInput.TOUCH_TAP, (3, 4))
        self.assertEqual((interface.injected, Controller.take_touch_point()), ([ControllerInput.TOUCH_TAP], (3, 4)))

    def test_what_an_interface_may_leave_out(self):
        interface = self.Plain()
        self.assertIsNone(interface.wake())
        self.assertIsNone(interface.signal_wakeup_fd())
        self.assertIsNone(ControllerInterface.inject_input(interface, ControllerInput.A))
        with self.assertRaises(TypeError):
            ControllerInterface()


class Sdl2ControllerTest(unittest.TestCase):
    """Sdl2ControllerInterface with SDL's own event queue."""
    MENU_BUTTON, X_BUTTON = 5, 2

    def setUp(self):
        TestSupport.logger()
        sdl2.SDL_Init(sdl2.SDL_INIT_EVENTS)
        self.device = TestSupport.use_device(self, mock.Mock())
        self.device.map_digital_input.side_effect = {self.MENU_BUTTON: ControllerInput.MENU, self.X_BUTTON: ControllerInput.X}.get
        self.device.map_analog_input.side_effect = lambda axis, value: (axis, value) if value else None
        patcher = mock.patch.object(sdl2_controller_interface.time, "sleep")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.pads = Sdl2ControllerInterface()

    def push(self, kind, **fields):
        event = sdl2.SDL_Event()
        event.type = kind
        for name, value in fields.items():
            setattr(event.caxis if name in ("axis", "value") else event.cbutton, name, value)
        sdl2.SDL_PushEvent(ctypes.byref(event))

    def test_buttons_and_sticks(self):
        self.push(sdl2.SDL_CONTROLLERBUTTONDOWN, button=self.X_BUTTON)
        self.assertEqual(self.pads.get_input(10), ControllerInput.X)
        self.push(sdl2.SDL_CONTROLLERAXISMOTION, axis=1, value=-20000)
        self.assertEqual(self.pads.get_input(10), (1, -20000))
        self.push(sdl2.SDL_CONTROLLERBUTTONUP, button=self.X_BUTTON)
        self.assertIsNone(self.pads.get_input(10))
        self.assertIsNone(self.pads.get_input(0))

    def test_a_pending_button_can_be_seen_without_taking_it(self):
        self.assertFalse(self.pads.has_pending_input())
        self.push(sdl2.SDL_CONTROLLERBUTTONDOWN, button=self.X_BUTTON)
        self.assertTrue(self.pads.has_pending_input())
        self.assertEqual(self.pads.get_input(10), ControllerInput.X)

    def test_a_wake_ends_the_wait_without_an_input(self):
        self.pads.wake()
        started = time.monotonic()
        self.assertIsNone(self.pads.get_input(20000))
        self.assertLess(time.monotonic() - started, 10)

    def test_clearing(self):
        for button in (self.MENU_BUTTON, self.X_BUTTON):
            self.push(sdl2.SDL_CONTROLLERBUTTONDOWN, button=button)
        self.pads.clear_input_queue()
        self.assertIsNone(self.pads.get_input(0))
        self.push(sdl2.SDL_CONTROLLERBUTTONDOWN, button=self.X_BUTTON)
        self.pads.get_input(10)
        self.pads.clear_input()
        self.assertIsNone(self.pads.last_input())

    def test_the_last_event_can_be_put_back(self):
        """Controller sets a Menu press aside to see whether another button follows, then asks if Menu is still held."""
        self.push(sdl2.SDL_CONTROLLERBUTTONDOWN, button=self.MENU_BUTTON)
        self.pads.get_input(10)
        self.pads.cache_last_event()
        self.assertIsNone(self.pads.get_input(1))
        self.pads.restore_cached_event()
        self.assertEqual(self.pads.last_input(), ControllerInput.MENU)
        with mock.patch.object(sdl2, "SDL_GameControllerGetButton", side_effect=lambda pad, button: button == self.MENU_BUTTON):
            self.assertTrue(self.pads.still_held_down())

    def test_key_changes_are_printed_when_asked(self):
        self.pads.print_key_state_changes()
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            for kind in (sdl2.SDL_CONTROLLERBUTTONDOWN, sdl2.SDL_CONTROLLERBUTTONUP):
                self.push(kind, button=self.X_BUTTON)
                self.push(kind, button=9)
            self.push(sdl2.SDL_CONTROLLERAXISMOTION, axis=1, value=5)
            self.push(sdl2.SDL_CONTROLLERAXISMOTION, axis=1, value=0)
            for _ in range(6):
                self.pads.get_input(10)
        self.assertEqual(printed.getvalue().splitlines(),
                         [f"KEY,{ControllerInput.X},PRESS", f"KEY,{ControllerInput.X},RELEASE", "ANALOG,(1, 5)"])

    def test_pads_are_opened_when_found_and_closed(self):
        with mock.patch.multiple(sdl2, SDL_NumJoysticks=lambda: 3, SDL_IsGameController=lambda index: index != 0,
                                 SDL_GameControllerOpen=lambda index: None if index == 1 else "pad",
                                 SDL_GameControllerName=lambda pad: b"Pad", SDL_GameControllerMapping=lambda pad: b"a:b0",
                                 SDL_GameControllerClose=mock.DEFAULT, SDL_GameControllerGetAxis=lambda pad, axis: (pad, axis)) as fakes:
            with self.assertLogs("pyui-tests", "INFO"):
                self.push(sdl2.SDL_CONTROLLERDEVICEADDED)
                self.assertIsNone(self.pads.get_input(10))
            self.assertEqual((self.pads.controller, self.pads.index, self.pads.name, self.pads.mapping), ("pad", 2, "Pad", "a:b0"))
            self.assertEqual([self.pads.get_left_analog_x(), self.pads.get_left_analog_y(), self.pads.get_right_analog_x(),
                              self.pads.get_right_analog_y()], [("pad", 0), ("pad", 1), ("pad", 2), ("pad", 3)])
            self.pads.close()
            self.pads.close()
            fakes["SDL_GameControllerClose"].assert_called_once_with("pad")
            self.pads.re_init_controller()
            self.assertEqual(self.pads.controller, "pad")
            self.pads.controller = None
        self.pads.force_refresh()


class ControllerInputLoopTest(unittest.TestCase):
    """Controller.get_input itself, with the buttons of a script."""

    def setUp(self):
        self.ui = HeadlessUi(self, cfw_config={"menuOptions": {"Button Settings": {
            "homeAction": {"selected": "Game Switcher"}, "holdMenuAction": {"selected": "Game Switcher"},
            "menuHoldTime": {"selected": "0.5"}}}})
        self.scripted = self.ui.device.scripted
        patcher = mock.patch("menus.games.recents_menu_gs.RecentsMenuGS.run_rom_selection")
        self.switcher = patcher.start()
        self.addCleanup(patcher.stop)

    def hold_menu(self, seconds):
        """Press Menu and keep it down for so long, by a clock that moves whenever it is read."""
        clock = [100.0]

        def now():
            clock[0] += 0.01
            return clock[0]
        self.ui.press("menu")
        self.scripted.still_held_down = lambda: not self.scripted.queue and clock[0] < 100 + seconds
        with mock.patch.object(controller_module.time, "monotonic", now), mock.patch.object(Controller, "_try_start_screensaver", return_value=False):
            Controller.get_input()

    def test_a_long_menu_press_opens_the_switcher(self):
        self.hold_menu(5)
        self.switcher.assert_called_once()
        self.assertFalse(Controller.gs_triggered)

    def test_a_menu_press_let_go_too_soon_does_not(self):
        self.hold_menu(0.5)
        self.switcher.assert_not_called()

    def test_the_switcher_may_be_off(self):
        self.ui.config.set_game_switcher_enabled(False)
        self.assertFalse(Controller.allow_pyui_game_switcher())
        self.hold_menu(5)
        self.switcher.assert_not_called()

    def test_home_opens_the_switcher_if_that_is_its_action(self):
        self.ui.press(ControllerInput.HOME, "a")
        self.assertEqual(Controller.wait_for_input([ControllerInput.A]), ControllerInput.A)
        self.switcher.assert_called_once()
        with mock.patch.object(Controller, "gs_triggered", True):
            Controller.home_button_pressed()
        with mock.patch("utils.cfw_system_config.CfwSystemConfig.get_selected_value", return_value="Screenshot"):
            Controller.home_button_pressed()
            self.assertFalse(Controller.game_switcher_uses_hold_action())
        self.switcher.assert_called_once()

    def test_volume_keys_on_the_pad_never_reach_a_menu(self):
        with mock.patch.object(self.ui.device, "special_input") as special:
            self.ui.press(ControllerInput.VOLUME_UP, "a")
            Controller.wait_for_input(list(ControllerInput))
        special.assert_called_once_with(ControllerInput.VOLUME_UP, 0)
        self.assertEqual(self.ui.unplayed, [])
        self.assertEqual(Controller.last_controller_input, ControllerInput.A)

    def test_a_waiting_redraw_is_run_on_the_ui_thread(self):
        asked = mock.Mock()
        Controller.render_required_callback = asked
        self.ui.press("a")
        Controller.get_input()
        Controller.get_input()
        asked.assert_called_once_with()

    def test_any_button_ends_the_screensaver_and_does_nothing_else(self):
        self.ui.press("b")
        with mock.patch.multiple(Controller, _screensaver_active=True, _screensaver_ignore_input_until=0), \
                mock.patch.object(controller_module.Shutdown.get_shutdown(), "checkpoint"), \
                mock.patch("display.screensaver.ScreenSaver.render_if_needed") as drawn, \
                mock.patch("display.screensaver.ScreenSaver.seconds_until_next_render", return_value=None), \
                mock.patch("display.display.Display.restore_from_blank") as restored:
            self.assertFalse(Controller.get_input())
            self.assertFalse(Controller._screensaver_active)
        drawn.assert_called_once()
        restored.assert_called_once()
        self.assertIsNone(Controller.last_input())

    def test_the_press_that_started_the_screensaver_does_not_end_it(self):
        self.ui.press("b", "a")
        times = [10.0]

        def later():
            times[0] += 0.05
            return times[0]
        with mock.patch.multiple(Controller, _screensaver_active=True, _screensaver_ignore_input_until=10.06), \
                mock.patch.object(controller_module.time, "monotonic", later), \
                mock.patch("display.screensaver.ScreenSaver.render_if_needed"), \
                mock.patch("display.screensaver.ScreenSaver.seconds_until_next_render", return_value=0), \
                mock.patch("display.display.Display.restore_from_blank"):
            Controller.get_input()
        self.assertEqual(self.ui.unplayed, [])

    def test_waiting_for_one_of_some_buttons(self):
        self.ui.press("a", "up", "b", "x")
        self.assertEqual(Controller.wait_for_input([ControllerInput.B, ControllerInput.X]), ControllerInput.B)
        self.assertEqual(self.ui.unplayed, [ControllerInput.X])

    def test_the_pads_are_opened_again_after_pairing(self):
        Controller.init_controller()
        Controller.new_bt_device_paired()
        Controller.close()
        self.assertEqual(self.scripted.calls[-3:], ["init", "re_init", "close"])

    def test_button_watchers_are_kept_for_main(self):
        with mock.patch.object(Controller, "additional_button_watchers", []):
            Controller.add_button_watcher(len)
            self.assertEqual(Controller.additional_button_watchers, [len])


class HotkeyTest(unittest.TestCase):
    """Menu held together with another button."""

    def setUp(self):
        self.ui = HeadlessUi(self)
        self.device = self.ui.device
        self.device.raise_lumination, self.device.lower_lumination = mock.Mock(), mock.Mock()

    def check(self, *pressed, non_sdl=None):
        """Whether these buttons after Menu made a combination."""
        pressed = list(pressed)
        Controller.set_last_input(ControllerInput.MENU)
        Controller.non_sdl_input = non_sdl
        now = [0.0]

        def get_input(timeout, called_from_check_for_hotkey):
            now[0] += 0.1
            Controller.last_controller_input = pressed.pop(0) if pressed else None
            Controller.get_input_called_again = False
            return Controller.last_controller_input is not None

        with mock.patch.object(Controller, "get_input", get_input), mock.patch.object(controller_module.time, "monotonic", lambda: now[0]):
            combined = Controller.check_for_hotkey()
        self.assertEqual((Controller.last_controller_input, Controller.non_sdl_input, Controller.is_check_for_hotkey),
                         (ControllerInput.MENU, None, False))
        return combined

    def test_menu_alone(self):
        self.assertFalse(self.check())

    def test_menu_and_volume_set_the_backlight(self):
        TestSupport.use_pyui_config(self, {"ignoreMenuCombinationPresses": False})
        self.assertTrue(self.check(ControllerInput.VOLUME_UP))
        self.assertTrue(self.check(non_sdl=ControllerInput.VOLUME_DOWN))
        self.assertTrue(self.check(ControllerInput.L1))
        self.assertEqual((self.device.raise_lumination.call_count, self.device.lower_lumination.call_count), (1, 1))

    def test_a_cfw_may_keep_the_combinations_for_itself(self):
        with mock.patch.object(controller_module.PyUiConfig, "ignore_menu_button_combination_presses", return_value=True):
            self.assertTrue(self.check(ControllerInput.VOLUME_UP))
            self.assertTrue(self.check(non_sdl=ControllerInput.VOLUME_UP))
        self.device.raise_lumination.assert_not_called()


if __name__ == "__main__":
    unittest.main()
