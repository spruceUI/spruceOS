"""Buttons and sticks, the Controller's rules, button remapping, and moving around lists and grids."""
import json
import threading
import unittest
from collections import OrderedDict, deque
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

from controller import controller as controller_module
from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from controller.key_state import KeyState
from controller.key_watcher_controller import (
    AxisKeyMappingProvider, HorizontalStickAxis, KeyWatcherController, VerticalStickAxis)
from controller.key_watcher_controller_dataclasses import InputResult, KeyEvent
from devices.miyoo.device_user_config import DeviceUserConfig
from devices.miyoo.user_config import UserConfig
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
        self.config = DeviceUserConfig(str(path))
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


if __name__ == "__main__":
    unittest.main()
