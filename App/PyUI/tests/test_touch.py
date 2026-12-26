"""TouchWatcher: what a finger on the screen does, from the touchscreen's events to the inputs a view gets."""
import errno
import struct
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

from controller import touch_watcher
from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from controller.touch_watcher import TouchWatcher
from display.display import Display
from menus.common.top_bar import TopBar
from themes.theme import Theme
from utils.py_ui_state import PyUiState

UP, DOWN, LEFT, RIGHT = (ControllerInput.DPAD_UP, ControllerInput.DPAD_DOWN, ControllerInput.DPAD_LEFT, ControllerInput.DPAD_RIGHT)
TAP, A, B, X, MENU = (ControllerInput.TOUCH_TAP, ControllerInput.A, ControllerInput.B, ControllerInput.X, ControllerInput.MENU)
SCROLL_UP, SCROLL_DOWN, SCROLL_LEFT, SCROLL_RIGHT = (
    ControllerInput.TOUCH_SCROLL_UP, ControllerInput.TOUCH_SCROLL_DOWN, ControllerInput.TOUCH_SCROLL_LEFT, ControllerInput.TOUCH_SCROLL_RIGHT)
DRAG = ControllerInput.TOUCH_DRAG


class Unplugged(BaseException):
    """Ends poll(), which otherwise runs for as long as PyUI does."""


class PlainView:
    """Rows of 40 pixels below a top bar of 40, the first one selected. No opinion about anything else."""

    def __init__(self, **answers):
        self.selected = 0
        for name, answer in answers.items():
            setattr(self, name, answer if name in ("touch_tap_activates_item",) else lambda *args, answer=answer: answer)

    def touch_index_at(self, point):
        return (point[1] - 40) // 40 if point is not None and 40 <= point[1] < 440 else None


class TouchTestCase(unittest.TestCase):
    """A 640x480 touchscreen with top and bottom bars of 40 pixels; a clock moved by the tests."""

    def setUp(self):
        TestSupport.logger()
        self.now = 100.0
        self.got = []
        interface = SimpleNamespace(inject_input=lambda button: self.got.append(button),
                                    inject_touch_input=lambda button, point: self.got.append((button, point)))
        self.config = SimpleNamespace(get_touch_long_press_seconds=lambda: 0.5, get_touch_double_tap_seconds=lambda: 0.35,
                                      get_touch_edge_scroll_margin_ratio=lambda: 0.15, get_touch_edge_scroll_interval_seconds=lambda: 0.3)
        for patcher in (mock.patch.object(touch_watcher.time, "monotonic", lambda: self.now),
                        mock.patch.multiple(Controller, controller_interface=interface, touch_navigation_view=None,
                                            ignore_vertical_touch_swipes=False),
                        mock.patch.object(Display, "top_bar", mock.Mock(selected_tab="Game", **{"get_top_bar_height.return_value": 40})),
                        mock.patch.object(Display, "bottom_bar", mock.Mock(**{"get_bottom_bar_height.return_value": 40})),
                        mock.patch.object(PyUiState, "get_in_game_selection_screen", return_value=False),
                        mock.patch.object(Theme, "skip_main_menu", return_value=False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.touch = self.watcher()

    def watcher(self, rotation=0, width=640, height=480):
        device = SimpleNamespace(get_system_config=lambda: self.config, screen_width=lambda: width, screen_height=lambda: height,
                                 screen_rotation=lambda: rotation)
        with self.assertLogs("pyui-tests"), mock.patch.object(touch_watcher.os, "open", side_effect=OSError("no screen here")):
            return TouchWatcher("/dev/input/event1", device)

    def view(self, **answers):
        Controller.touch_navigation_view = PlainView(**answers)
        return Controller.touch_navigation_view

    # ---- A finger ----

    def at(self, x, y):
        self.touch._handle(TouchWatcher.EV_ABS, TouchWatcher.ABS_MT_POSITION_X, x)
        self.touch._handle(TouchWatcher.EV_ABS, TouchWatcher.ABS_MT_POSITION_Y, y)
        self.touch._handle(TouchWatcher.EV_SYN, TouchWatcher.SYN_REPORT, 0)

    def put_down(self, x, y):
        self.touch._handle(TouchWatcher.EV_ABS, TouchWatcher.ABS_MT_TRACKING_ID, 7)
        self.at(x, y)

    def lift(self):
        self.touch._handle(TouchWatcher.EV_ABS, TouchWatcher.ABS_MT_TRACKING_ID, -1)
        self.touch._handle(TouchWatcher.EV_SYN, TouchWatcher.SYN_REPORT, 0)

    def tap(self, x, y, after=0.0):
        self.now += after
        self.put_down(x, y)
        self.lift()

    def drag(self, *points):
        self.put_down(*points[0])
        for point in points[1:]:
            self.at(*point)
        self.lift()

    def wait(self, seconds):
        """The finger stays where it is: only poll()'s timeout runs."""
        self.now += seconds
        self.touch._maybe_trigger_long_press()
        self.touch._maybe_scroll_at_touch_edge()
        self.touch._flush_expired_game_selection_tap()


class TouchPointTest(TouchTestCase):
    def test_points_follow_the_rotation_of_the_picture(self):
        """The picture's top left corner is another corner of a rotated panel."""
        for rotation, size, corner in ((0, (640, 480), (0, 0)), (90, (640, 480), (479, 0)), (180, (640, 480), (639, 479)), (270, (640, 480), (0, 639))):
            with self.subTest(rotation=rotation):
                touch = self.watcher(rotation, *size)
                self.assertEqual(touch._to_logical(*corner), (0, 0))
                self.assertEqual(touch._panel_size(), (480, 640) if rotation in (90, 270) else (640, 480))

    def test_a_finer_screen_is_scaled_and_the_edges_are_inside(self):
        self.touch.x_range, self.touch.y_range = (0, 6399), (100, 4899)
        self.assertEqual(self.touch._to_logical(3200, 2500), (320, 240))
        self.assertEqual(self.touch._to_logical(9999, 0), (639, 0))

    def test_the_range_the_screen_reports(self):
        def ioctl(fd, request, buffer):
            axis = request - 0x80184540
            if axis == TouchWatcher.ABS_MT_POSITION_X:
                raise OSError("no such axis")
            limits = {TouchWatcher.ABS_X: (10, 1010), TouchWatcher.ABS_MT_POSITION_Y: (5, 5), TouchWatcher.ABS_Y: (0, 700)}[axis]
            buffer[:] = struct.pack("6i", 0, *limits, 0, 0, 0)
        device = self.touch.device
        with mock.patch.object(touch_watcher.os, "open", return_value=9), \
                mock.patch.object(touch_watcher.fcntl, "ioctl", ioctl, create=True):
            touch = TouchWatcher("/dev/input/event1", device)
        self.assertEqual((touch.fd, touch.x_range, touch.y_range), (9, (10, 1010), (0, 700)))


class TapTest(TouchTestCase):
    def test_a_tap_brings_its_point(self):
        self.view()
        self.tap(100, 200)
        self.assertEqual(self.got, [(TAP, (100, 200))])

    def test_a_screen_that_only_reports_a_touch_button(self):
        self.touch._handle(TouchWatcher.EV_KEY, TouchWatcher.BTN_TOUCH, 1)
        self.at(5, 100)
        self.touch._handle(TouchWatcher.EV_KEY, TouchWatcher.BTN_TOUCH, 0)
        self.touch._handle(TouchWatcher.EV_SYN, TouchWatcher.SYN_REPORT, 0)
        self.assertEqual(self.got, [(TAP, (5, 100))])

    def test_a_shaky_finger_still_taps(self):
        self.drag((100, 200), (110, 210))
        self.assertEqual(self.got, [(TAP, (110, 210))])

    def test_a_double_tap_in_a_bar_confirms(self):
        for y in (10, 470):
            self.got.clear()
            self.tap(600, y, after=1)
            self.tap(610, y, after=0.3)
            self.assertEqual(self.got, [(TAP, (600, y)), A])

    def test_two_taps_too_slow_or_too_far_apart_are_two_taps(self):
        self.tap(600, 10)
        self.tap(600, 10, after=0.4)
        self.tap(540, 10, after=0.1)
        self.tap(540, 470, after=0.1)
        self.tap(540, 200, after=0.1)
        self.assertEqual([button for button, point in self.got], [TAP] * 5)

    def test_a_double_tap_starts_the_chosen_game(self):
        self.view()
        PyUiState.get_in_game_selection_screen.return_value = True
        self.tap(100, 200)
        self.wait(0.4)
        self.assertEqual(self.got, [])
        self.tap(100, 200)
        self.tap(110, 200, after=0.2)
        self.assertEqual(self.got, [A])
        self.assertIsNone(self.touch.pending_game_selection_tap)

    def test_a_keyboard_key_is_pressed_by_every_tap(self):
        self.view(touch_tap_activates_item=True)
        self.tap(100, 10)
        self.tap(100, 10, after=0.1)
        self.assertEqual(self.got, [(TAP, (100, 10))] * 2)
        self.got.clear()
        self.view(touch_tap_activates_item=True, touch_tap_input=ControllerInput.START)
        self.tap(100, 200)
        self.view(touch_tap_activates_item=True, touch_tap_input=None)
        self.tap(100, 200)
        self.assertEqual(self.got, [ControllerInput.START, (TAP, (100, 200))])

    def test_a_popup_takes_taps_inside_and_a_double_tap_outside(self):
        view = self.view(touch_point_is_inside_popup=True)
        self.tap(100, 200)
        self.assertEqual(self.got, [(TAP, (100, 200))])
        self.got.clear()
        view.touch_point_is_inside_popup = lambda point: False
        self.tap(5, 200)
        self.tap(5, 200, after=0.5)
        self.assertEqual(self.got, [])
        self.tap(600, 300, after=0.2)
        self.assertEqual(self.got, [A])

    def test_the_tabs_of_a_theme_without_a_main_menu(self):
        Theme.skip_main_menu.return_value = True
        order = ("App", "Game", "Setting")
        for here in order:
            for there in order:
                self.got.clear()
                Display.top_bar.selected_tab = here
                Display.top_bar.touch_tab_at.return_value = there
                self.tap(300, 10, after=1)
                with self.subTest(here=here, there=there):
                    self.assertEqual(len(self.got), 0 if here == there else 1)
                    self.assertLessEqual(set(self.got), {ControllerInput.L1, ControllerInput.R1})
        Display.top_bar.touch_tab_at.return_value = None
        self.got.clear()
        self.tap(300, 10, after=1)
        self.assertEqual(self.got, [(TAP, (300, 10))])

    def test_without_a_controller_nothing_happens(self):
        Controller.controller_interface = None
        self.tap(100, 200)
        self.assertEqual(self.got, [])


class LongPressTest(TouchTestCase):
    def test_a_long_press_goes_back_and_keeps_going_back(self):
        self.put_down(100, 200)
        self.wait(0.4)
        self.assertEqual(self.got, [])
        self.wait(0.2)
        self.wait(0.6)
        self.assertEqual(self.got, [B, B])
        self.lift()
        self.assertEqual(self.got, [B, B])

    def test_the_top_bar_has_menu_options_and_back(self):
        for x, button, count in ((10, MENU, 1), (300, X, 1), (600, B, 2)):
            self.got.clear()
            self.put_down(x, 10)
            self.wait(0.6)
            self.wait(0.6)
            self.lift()
            self.assertEqual(self.got, [button] * count)

    def test_a_long_press_seen_only_when_the_finger_is_lifted(self):
        self.put_down(100, 200)
        self.now += 0.6
        self.lift()
        self.assertEqual(self.got, [B])

    def test_a_moving_finger_is_no_long_press(self):
        self.view()
        self.put_down(100, 200)
        self.at(100, 230)
        self.got.clear()
        self.wait(5)
        self.assertEqual(self.got, [])

    def test_the_menu_press_allows_more_movement(self):
        self.put_down(10, 10)
        self.at(45, 10)
        self.wait(0.6)
        self.assertEqual(self.got, [MENU])
        self.lift()
        self.got.clear()
        self.put_down(10, 10)
        self.at(70, 10)
        self.wait(0.6)
        self.assertNotIn(MENU, self.got)


class SwipeTest(TouchTestCase):
    def test_the_content_follows_the_finger(self):
        for move, button in (((30, 0), LEFT), ((-30, 0), RIGHT), ((0, 30), UP), ((0, -30), DOWN)):
            self.got.clear()
            self.drag((300, 200), (300 + move[0], 200 + move[1]))
            self.assertEqual(self.got, [button])

    def test_a_longer_swipe_moves_further(self):
        """The first step after 24 pixels, the second after 180, then one each 90."""
        for length, steps in ((23, 0), (24, 1), (179, 1), (180, 2), (270, 3)):
            self.got.clear()
            self.drag((100, 100), (100, 100 + length))
            self.assertEqual(self.got.count(UP), steps, length)

    def test_turning_back_starts_again(self):
        self.drag((100, 200), (100, 230), (100, 230), (100, 210), (100, 200))
        self.assertEqual(self.got, [UP, DOWN])

    def test_a_view_may_choose_the_direction_and_the_speed(self):
        self.view(touch_uses_dpad_swipe=True, touch_swipe_direction=RIGHT, touch_swipe_sensitivity=2)
        self.drag((300, 60), (300, 72))
        self.assertEqual(self.got, [RIGHT])
        self.got.clear()
        self.view(touch_uses_dpad_swipe=True, touch_swipe_direction=None)
        self.drag((300, 60), (300, 160))
        self.assertEqual(self.got, [])

    def test_vertical_swipes_can_be_ignored(self):
        Controller.ignore_vertical_touch_swipes = True
        self.view(touch_uses_dpad_swipe=True, touch_ignores_vertical_swipes=True)
        self.drag((300, 60), (300, 160))
        self.assertEqual(self.got, [])
        self.drag((300, 60), (400, 60))
        self.assertEqual(self.got, [LEFT])


class DragTest(TouchTestCase):
    def test_dragging_the_selection_moves_it(self):
        self.view()
        self.drag((100, 50), (100, 60), (100, 90), (100, 95), (100, 130))
        self.assertEqual(self.got, [(DRAG, (100, 90)), (DRAG, (100, 130))])

    def test_a_view_that_fits_on_the_screen_is_dragged_from_anywhere(self):
        self.view(touch_follows_finger_from_anywhere=True, touch_drag_index_at=4)
        self.drag((100, 300), (100, 330))
        self.assertEqual(self.got, [(DRAG, (100, 330))])

    def test_dragging_another_row_scrolls_the_list(self):
        self.view(touch_scroll_step_size=40)
        self.drag((100, 300), (100, 210))
        self.assertEqual(self.got, [SCROLL_UP] * 2)
        self.got.clear()
        self.drag((100, 300), (100, 330), (100, 350))
        self.assertEqual(self.got, [SCROLL_DOWN])

    def test_a_single_row_scrolls_sideways(self):
        self.view(touch_starts_scroll=True, touch_scroll_step_size=40, touch_scroll_axis="horizontal")
        self.drag((300, 300), (250, 300), (300, 300), (340, 300))
        self.assertEqual(self.got, [SCROLL_LEFT, SCROLL_RIGHT, SCROLL_RIGHT])

    def test_moving_across_the_scrolling_direction(self):
        for axis, points in (("vertical", ((300, 90), (350, 95), (355, 140))), ("horizontal", ((300, 90), (305, 135), (310, 180)))):
            for follows in (False, True):
                self.got.clear()
                self.view(touch_starts_scroll=True, touch_scroll_step_size=400, touch_scroll_axis=axis,
                          touch_scroll_other_axis_follows_finger=follows)
                self.drag(*points)
                self.assertEqual({button for button, point in self.got}, {DRAG} if follows else set(), (axis, follows))

    def test_holding_a_dragged_row_at_the_edge_scrolls_on(self):
        view = self.view(touch_edge_scroll_axis="vertical")
        self.put_down(100, 50)
        for y, scrolls in ((440, SCROLL_UP), (45, SCROLL_DOWN)):
            self.at(100, y)
            self.got.clear()
            self.wait(0.31)
            self.wait(0.1)
            self.wait(0.21)
            self.assertEqual(self.got, [scrolls] * 2)
        self.at(100, 240)
        self.got.clear()
        self.wait(1)
        self.assertEqual(self.got, [])
        view.touch_can_scroll = lambda direction: False
        self.at(100, 440)
        self.got.clear()
        self.wait(1)
        self.assertEqual(self.got, [])

    def test_the_edges_of_a_single_row(self):
        self.view(touch_edge_scroll_axis="horizontal", touch_follows_finger_from_anywhere=True)
        self.put_down(300, 50)
        for x, scrolls in ((630, SCROLL_LEFT), (10, SCROLL_RIGHT)):
            self.at(x, 50)
            self.got.clear()
            self.wait(0.31)
            self.assertEqual(self.got, [scrolls])

    def test_a_view_may_say_where_its_edges_are(self):
        self.view(touch_edge_scroll_axis="vertical", touch_edge_scroll_bounds=(100, 200))
        self.put_down(100, 50)
        for y, direction in ((210, DOWN), (150, None), (90, UP)):
            self.at(100, y)
            self.assertEqual(self.touch.touch_edge_direction, direction)


class TouchPollTest(TouchTestCase):
    @staticmethod
    def events(*events):
        return b"".join(struct.pack("llHHi", 0, 0, *event) for event in events)

    def poll(self, *steps):
        """Run the thread's loop over what each select() finds: events, an error, or nothing for so many seconds."""
        steps, self.timeouts = list(steps), []

        def select(reading, *_):
            if not steps:
                raise Unplugged()
            self.timeouts.append(round(_[-1], 2))
            if isinstance(steps[0], float):
                self.now += steps.pop(0)
                return [], [], []
            return reading, [], []

        def read(fd, size):
            step = steps.pop(0)
            if isinstance(step, Exception):
                raise step
            return step
        with mock.patch.object(touch_watcher.select, "select", select), mock.patch.object(touch_watcher.os, "read", read), \
                mock.patch.object(touch_watcher.os, "close") as self.closed, mock.patch.object(touch_watcher.time, "sleep"), \
                self.assertRaises(Unplugged):
            self.touch.poll()

    def test_a_tap_and_a_long_press(self):
        self.touch.fd = 9
        down = self.events((3, 0x39, 1), (3, 0x35, 100), (3, 0x36, 200), (0, 0, 0))
        up = self.events((3, 0x39, -1), (0, 0, 0))
        self.poll(down, up, down, 0.5, up)
        self.assertEqual(self.got, [(TAP, (100, 200)), B])
        self.assertEqual(self.timeouts, [1.0, 0.5, 1.0, 0.5, 0.5])

    def test_it_wakes_in_time_for_a_second_tap_and_for_the_edge(self):
        self.touch.fd = 9
        self.touch.pending_game_selection_tap = (None, (1, 1), self.now)
        self.poll(0.36)
        self.assertEqual(self.timeouts, [0.35])
        self.assertIsNone(self.touch.pending_game_selection_tap)
        self.touch.next_touch_edge_scroll_time = self.now + 0.2
        self.poll(0.1)
        self.assertEqual(self.timeouts, [0.2])

    def test_a_screen_that_goes_away_is_opened_again(self):
        self.touch.fd = 9
        with mock.patch.object(touch_watcher.os, "open", return_value=11), self.assertLogs("pyui-tests", "WARNING"):
            self.poll(OSError(errno.EAGAIN, "later"), OSError(errno.ENODEV, "gone"), 0.1)
        self.closed.assert_called_once_with(9)
        self.assertEqual(self.touch.fd, 11)

    def test_an_error_in_a_view_does_not_end_the_thread(self):
        self.touch.fd = 9
        Controller.touch_navigation_view = SimpleNamespace(selected=0)
        with self.assertLogs("pyui-tests", "ERROR"):
            self.poll(self.events((3, 0x39, 1), (3, 0x35, 100), (3, 0x36, 200), (0, 0, 0)))


class TopBarTabTest(unittest.TestCase):
    def test_the_tab_under_a_finger(self):
        bar = TopBar.__new__(TopBar)
        bar.top_bar_h, bar.tab_touch_bounds = 40, [("Game", 10, 60), ("App", 60, 90)]
        self.assertEqual([bar.touch_tab_at(point) for point in (None, (10, 0), (59, 39), (60, 5), (90, 5), (9, 5), (10, 40), (10, -1))],
                         [None, "Game", "Game", "App", None, None, None, None])


if __name__ == "__main__":
    unittest.main()
