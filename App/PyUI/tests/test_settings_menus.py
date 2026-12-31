"""The settings menus: what each row shows and what its buttons change."""
import json
import os
import shutil
import subprocess
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport
from tests.ui_support import HeadlessUi

from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.miyoo.user_config import UserConfig
from devices.wifi.wifi_scanner import WiFiNetwork
from display.display import Display
from display.resize_type import ResizeType
from display.screensaver import ScreenSaver
from menus.common.rgb_picker import RgbPicker
from menus.games.utils.cheevos_cache_manager import CheevosCacheManager
from menus.games.utils.collections_manager import CollectionsManager
from menus.games.utils.raproxy_cli import RaproxyCli
from menus.language.language import Language
from menus.settings.about_menu import AboutMenu
from menus.settings.animation_settings_menu import AnimationSettingsMenu
from menus.settings.basic_settings_menu import BasicSettingsMenu
from menus.settings.bluetooth_menu import BluetoothMenu
from menus.settings.button_remapper import ButtonRemapper
from menus.settings.cfw_system_settings_menu_for_category import CfwSystemSettingsMenuForCategory
from menus.settings.cheevos_cache_menu import CheevosCacheMenu
from menus.settings.controller_settings_menu import ControllerSettingsMenu
from menus.settings.display_settings_menu import DisplaySettingsMenu
from menus.settings.extra_settings_menu import ExtraSettingsMenu
from menus.settings.game_art_display_settings_menu import GameArtDisplaySettingsMenu
from menus.settings.game_select_settings_menu import GameSelectSettingsMenu
from menus.settings.game_switcher_settings_menu import GameSwitcherSettingsMenu
from menus.settings.game_system_select_settings_menu import GameSystemSelectSettingsMenu
from menus.settings.language_menu import LanguageMenu
from menus.settings.list_of_options_selection_menu import ListOfOptionsSelectionMenu
from menus.settings.modes_menu import KidModeListMenu, ModesMenu
from menus.settings.pending_awards_menu import PendingAwardsMenu
from menus.settings.screensaver_settings_menu import ScreenSaverSettingsMenu
from menus.settings.set_time_menu import SetTimeMenu
from menus.settings.sound_settings import SoundSettings
from menus.settings.tasks_menu import TasksMenu
from menus.settings.theme.theme_options_apply import ThemeOptionsApply
from menus.settings.theme.theme_options_colors_menu import ThemeOptionsColorsMenu
from menus.settings.theme.theme_selection_menu import ThemeSelectionMenu
from menus.settings.theme.theme_settings_fonts import ThemeSettingsFonts
from menus.settings.theme.theme_settings_game_select_menu import ThemeSettingsGameSelectMenu
from menus.settings.theme.theme_settings_grid_view import ThemeSettingsGridView
from menus.settings.theme.theme_settings_main_menu import ThemeSettingsMainMenu
from menus.settings.theme.theme_settings_menu import ThemeSettingsMenu
from menus.settings.theme.theme_settings_misc import ThemeSettingsMisc
from menus.settings.theme.theme_settings_system_select_menu import ThemeSettingsSystemSelectMenu
from menus.settings.theme.theme_settings_top_bar import ThemeSettingsTopAndBottomBar
from menus.settings.time_settings_menu import TimeSettingsMenu
from menus.settings.timezone_menu import TimezoneMenu
from menus.settings.wifi_menu import WifiMenu
from menus.settings.cfw_system_sub_menu import CfwSystemSubMenu
from themes.theme import Theme
from themes.theme_options import ThemeOptions
from themes.theme_reset import ThemeReset
from utils.consts import Consts
from utils.py_ui_config import PyUiConfig
from views.view_type import ViewType

A, B, X = ControllerInput.A, ControllerInput.B, ControllerInput.X
LEFT, RIGHT, L1, R1 = (ControllerInput.DPAD_LEFT, ControllerInput.DPAD_RIGHT, ControllerInput.L1, ControllerInput.R1)


class SettingsTestCase(unittest.TestCase):
    def start(self, **kwargs):
        self.ui = HeadlessUi(self, **kwargs)
        return self.ui

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def device(self, **values):
        """Have the device answer its methods with these values."""
        for name, value in values.items():
            self.patch(self.ui.device, name, mock.Mock(return_value=value))

    def labels(self, menu):
        return [option.get_primary_text() for option in menu.build_options_list()]

    def value(self, menu, label):
        text = self.ui.row(menu.build_options_list(), label).get_value_text()
        return text and text.strip("< >")

    def use(self, menu, label, *inputs):
        """Press buttons on a row, reading the list again each time as show_menu does. Returns its new value."""
        for pressed in inputs:
            self.ui.row(menu.build_options_list(), label).get_value()(pressed)
        return self.value(menu, label) if label in self.labels(menu) else None

    def opens(self, menu, label, target, method="show_menu"):
        """A on the row opens that menu; Right does nothing."""
        with mock.patch(f"{target}.{method}") as shown:
            self.use(menu, label, RIGHT)
            shown.assert_not_called()
            self.use(menu, label, A)
            shown.assert_called_once()


class ListOfOptionsTest(SettingsTestCase):
    def test_pick_or_cycle(self):
        self.start()
        cycle = ListOfOptionsSelectionMenu.pick_or_cycle
        options = ["a", "b", "c"]
        self.assertEqual([cycle(i, options, 0, "T") for i in (LEFT, RIGHT, L1)], [2, 1, None])
        self.assertEqual([cycle(i, options, None, "T") for i in (LEFT, RIGHT)], [2, 0])
        self.ui.press("down", "a")
        self.assertEqual(cycle(A, options, 1, "T", str.upper), 2)
        self.assertLessEqual({"T", "A", "B", "C"}, self.ui.seen_texts())
        self.ui.press("b")
        self.assertIsNone(cycle(A, options, None, "T"))

    def test_a_list_with_pictures(self):
        self.start()
        art = str(self.ui.theme_dir / "skin" / "icon-folder.png")
        self.ui.press("a")
        self.assertEqual(ListOfOptionsSelectionMenu().get_selected_option_index(["a"], "T", image_func=lambda o: art), 0)
        self.assertIn("icon-folder.png", self.ui.images())


class SharedHelpersTest(SettingsTestCase):
    """What SettingsMenu gives every settings menu."""

    def setUp(self):
        self.start()
        self.menu = AnimationSettingsMenu()
        self.saved = {"value": 5}

    def entry(self, build, *args, **kwargs):
        return build("Row", *args, lambda: self.saved["value"], lambda value: self.saved.update(value=value), **kwargs)

    def test_numbers(self):
        for pressed, expected in ((RIGHT, 6), (LEFT, 5), (R1, 15), (L1, 5), (L1, 5), (A, 5)):
            self.entry(self.menu.build_numeric_entry).get_value()(pressed)
            self.assertEqual(self.saved["value"], expected)
        self.saved["value"] = 0.2
        entry = self.entry(self.menu.build_numeric_entry, min=0.1, max=0.3, step=0.05)
        for expected in (0.25, 0.3, 0.3):
            entry.get_value()(RIGHT)
            self.assertEqual(self.saved["value"], expected)
        self.saved["value"] = None
        self.entry(self.menu.build_numeric_entry).get_value()(RIGHT)
        self.assertEqual(self.saved["value"], 1)

    def test_percent(self):
        self.saved["value"] = 95
        entry = self.entry(self.menu.build_percent_entry)
        self.assertEqual(entry.get_value_text(), "<    95%    >")
        entry.get_value()(R1)
        self.assertEqual(self.saved["value"], 95)
        entry.get_value()(RIGHT)
        self.assertEqual(self.saved["value"], 96)

    def test_on_and_off(self):
        self.saved["value"] = False
        for pressed, expected in ((RIGHT, True), (LEFT, False), (A, False)):
            self.entry(self.menu.build_enabled_disabled_entry).get_value()(pressed)
            self.assertIs(self.saved["value"], expected)

    def test_enums(self):
        self.saved["value"] = ResizeType.FIT
        for section in ("resizeTypes", None):
            entry = self.entry(self.menu.build_enum_entry, enum_section=section)
            self.assertIn("fit", entry.get_value_text().lower())
        for pressed, expected in ((RIGHT, ResizeType.ZOOM), (LEFT, ResizeType.FIT), (A, ResizeType.FIT)):
            entry.get_value()(pressed)
            self.assertIs(self.saved["value"], expected)
        self.saved["value"] = ViewType.GRID
        self.assertTrue(self.entry(self.menu.build_enum_entry, enum_section="viewTypes").get_value_text())
        self.assertIn("grid", self.entry(self.menu.build_enum_entry, enum_section="unknown").get_value_text().lower())
        for pressed, expected in ((RIGHT, ViewType.GRID.get_next(1)), (LEFT, ViewType.GRID), (A, ViewType.GRID)):
            self.entry(self.menu.build_view_type_entry).get_value()(pressed)
            self.assertIs(self.saved["value"], expected)

    def test_a_defined_list(self):
        entry = self.entry(self.menu.build_defined_list_entry, [4, 5, 6])
        entry.get_value()(RIGHT)
        self.assertEqual(self.saved["value"], 6)
        for pressed, expected in ((RIGHT, 4), (LEFT, 6)):
            self.entry(self.menu.build_defined_list_entry, [4, 5, 6]).get_value()(pressed)
            self.assertEqual(self.saved["value"], expected)
        self.ui.press("down", "a", "b")
        self.entry(self.menu.build_defined_list_entry, [4, 5, 6]).get_value()(A)
        self.assertEqual(self.saved["value"], 5)
        self.entry(self.menu.build_defined_list_entry, [4, 5, 6]).get_value()(A)
        self.assertEqual(self.saved["value"], 5)

    def test_a_value_not_in_the_list(self):
        self.saved["value"] = "gone"
        entry = self.entry(self.menu.build_defined_list_entry, ["a", "b"])
        with self.assertLogs("pyui-tests", "ERROR"):
            entry.get_value()(LEFT)
        self.assertEqual(self.saved["value"], "b")

    def test_next_entry(self):
        self.assertEqual([self.menu.get_next_entry(c, ["a", "b"], d) for c, d in (("a", 1), ("b", 1), ("a", -1), ("z", 1))],
                         ["b", "a", "b", "a"])

    def test_the_keyboard(self):
        update = mock.Mock()
        self.ui.press("start", "select")
        self.menu.onscreen_keyboard_option("C", "name", A, "old", update, "Name")
        update.assert_called_once_with("C", "name", "old")
        self.menu.onscreen_keyboard_option("C", "name", A, "old", update)
        self.menu.onscreen_keyboard_option("C", "name", RIGHT, "old", update)
        update.assert_called_once()

    def test_descriptions_can_show_the_address(self):
        self.device(get_ip_addr_text="1.2.3.4", get_hostname_text="spruce")
        self.menu._hostname_text = None
        self.assertEqual(self.menu.replace_dynamic_text_in_description("{ip_addr} {hostname}{hostname}"), "1.2.3.4 sprucespruce")
        self.ui.device.get_hostname_text.assert_called_once()
        self.assertIsNone(self.menu.replace_dynamic_text_in_description(None))

    def test_a_menu_is_shown_until_b(self):
        self.ui.press("right", "down", "b")
        self.assertFalse(self.menu.show_menu())
        self.assertFalse(self.ui.config.animations_enabled())
        self.assertEqual(self.ui.unplayed, [])
        self.assertIn(Language.settings(), self.ui.seen_texts())
        self.assertEqual([hint.button for hint in self.menu.get_bottom_bar_hints(None)], [A, B])


class SmallMenusTest(SettingsTestCase):
    def test_animation(self):
        self.start()
        menu = AnimationSettingsMenu()
        speed = Language.animation_speed()
        self.use(menu, speed, RIGHT)
        self.assertEqual(self.ui.config.animation_speed(1), self.ui.device.animation_divisor())
        before = self.ui.device.animation_divisor()
        self.use(menu, speed, RIGHT, LEFT)
        self.assertEqual(self.ui.device.animation_divisor(), before)

    def test_about(self):
        self.start(config={"aboutEntries": [
            {"display": "Version", "displayKey": "noSuchKey", "cmd": "version"}, {"display": "Plain"},
            {"display": "Other", "devices": ["NOT_THIS"]}]})
        done = subprocess.CompletedProcess("version", 0, stdout=" 4.2\n")
        with mock.patch("menus.settings.about_menu.subprocess.run", return_value=done):
            rows = self.ui.rows(AboutMenu().build_options_list())
        self.assertEqual((rows["Version"], rows["Plain"]), ("4.2", ""))
        self.assertNotIn("Other", rows)
        with mock.patch("menus.settings.about_menu.subprocess.run", side_effect=OSError("no")):
            self.assertEqual(AboutMenu().get_value_from_cmd("x"), "")
        self.assertFalse(AboutMenu().reload_options())
        self.ui.press("a", "b")
        with mock.patch("menus.settings.about_menu.subprocess.run", return_value=done):
            AboutMenu().show_menu()

    def test_game_art(self):
        self.start()
        menu = GameArtDisplaySettingsMenu()
        screens = [Consts.COLLECTIONS, Consts.FAVORITES, Consts.GAME_SELECT, Consts.RECENTS, Consts.GAME_SWITCHER]
        self.assertEqual(len(self.labels(menu)), len(screens))
        for index, screen in enumerate(screens):
            before = self.ui.config.use_savestate_screenshots(screen)
            row = menu.build_options_list()[index]
            row.get_value()(A)
            self.assertEqual(self.ui.config.use_savestate_screenshots(screen), before)
            row.get_value()(LEFT)
            self.assertNotEqual(self.ui.config.use_savestate_screenshots(screen), before)
            self.assertNotEqual(menu.build_options_list()[index].get_value_text(), row.get_value_text())

    def test_game_select(self):
        self.start()
        menu = GameSelectSettingsMenu()
        for label, getter in ((Language.l2_r2_skip_by_letter_for_daijisho_themes(), self.ui.config.get_skip_by_letter),
                              (Language.ignore_articles_when_sorting(), UserConfig.get_ignore_articles_when_sorting)):
            before = getter()
            self.use(menu, label, A)
            self.assertEqual(getter(), before)
            self.use(menu, label, RIGHT)
            self.assertEqual(getter(), not before)

    def test_sound(self):
        self.start()
        menu = SoundSettings()
        audio = self.ui.device.audio
        for label, getter in ((Language.play_button_press_sound(), self.ui.config.play_button_press_sound),
                              (Language.play_bgm(), self.ui.config.play_bgm)):
            for pressed in (A, LEFT, RIGHT):
                before = getter()
                self.use(menu, label, pressed)
                self.assertEqual(getter(), not before)
            self.use(menu, label, L1)
            self.assertEqual(getter(), not before)
        self.ui.config.set_bgm_volume(9)
        self.assertEqual(self.use(menu, Language.bgm_volume(), RIGHT, RIGHT), "10")
        self.assertEqual(audio.calls[-1], ("volume", 10))
        self.ui.config.set_bgm_volume(2)
        self.assertEqual(self.use(menu, Language.bgm_volume(), LEFT, LEFT), "1")
        menu.selection_made()

    def test_controller(self):
        self.start()
        menu = ControllerSettingsMenu()
        self.assertNotIn(Language.calibrate_analog_sticks(), self.labels(menu))
        self.device(supports_analog_calibration=True, supports_touch=True, calibrate_sticks=None, remap_buttons=None)
        for label, method in ((Language.calibrate_analog_sticks(), self.ui.device.calibrate_sticks),
                              (Language.remap_buttons(), self.ui.device.remap_buttons)):
            self.use(menu, label, RIGHT)
            method.assert_not_called()
            self.use(menu, label, A)
            method.assert_called_once_with()
        remapper = self.ui.device.get_button_remapper()
        self.assertEqual(self.value(menu, "Button Layout"), "Nintendo")
        self.assertEqual(self.use(menu, "Button Layout", RIGHT), "Xbox")
        self.assertEqual(self.ui.device.check_for_button_remap(ControllerInput.X), ControllerInput.Y)
        self.assertEqual(self.use(menu, "Button Layout", RIGHT), "Nintendo")
        remapper.update_mapping(ControllerInput.X, ControllerInput.Y)
        self.assertEqual(self.value(menu, "Button Layout"), "Custom")
        self.assertEqual(self.use(menu, "Button Layout", RIGHT), "Nintendo")
        self.assertEqual(self.ui.device.check_for_button_remap(ControllerInput.X), ControllerInput.X)
        before = self.ui.config.get_input_rate_limit_ms()
        self.use(menu, Language.input_rate_limit_ms(), RIGHT)
        self.assertEqual(self.ui.config.get_input_rate_limit_ms(), before + 1)
        for label, getter, step in (("Touch Long Press (s)", self.ui.config.get_touch_long_press_seconds, 0.1),
                                    ("Touch Double Tap (s)", self.ui.config.get_touch_double_tap_seconds, 0.05),
                                    ("Touch Edge Scroll Interval (s)", self.ui.config.get_touch_edge_scroll_interval_seconds, 0.05),
                                    ("Touch Edge Scroll Margin Ratio", self.ui.config.get_touch_edge_scroll_margin_ratio, 0.01)):
            before = getter()
            self.use(menu, label, LEFT)
            self.assertAlmostEqual(getter(), before - step)

    def test_display(self):
        self.start()
        device = self.ui.device
        menu = DisplaySettingsMenu()
        for label, getter in ((Language.backlight(), device.lumination), (Language.brightness(), device.brightness),
                              (Language.contrast(), device.contrast), (Language.saturation(), device.saturation),
                              (Language.hue(), device.hue)):
            before = getter()
            with self.subTest(label=label):
                self.assertEqual(self.use(menu, label, LEFT), str(getter()))
                self.assertLess(getter(), before)
                self.use(menu, label, R1)
                self.assertEqual(getter(), before)
                self.use(menu, label, A)
                self.assertEqual(getter(), before)
        self.assertNotIn(Language.red(), self.labels(menu))
        self.device(supports_rgb_calibration=True)
        for label, colour in ((Language.red(), "red"), (Language.green(), "green"), (Language.blue(), "blue")):
            stored = {"value": 0}
            self.patch(device, f"get_disp_{colour}", lambda stored=stored: stored["value"])
            self.patch(device, f"set_disp_{colour}", lambda value, stored=stored: stored.update(value=value))
            self.assertEqual([self.use(menu, label, pressed) for pressed in (LEFT, L1, RIGHT, R1, A)],
                             ["255", "245", "246", "0", "0"])

    def test_the_display_profile(self):
        self.start()
        menu = DisplaySettingsMenu()
        first = self.value(menu, "Profile")
        self.assertNotEqual(self.use(menu, "Profile", RIGHT), first)
        self.assertEqual(self.use(menu, "Profile", LEFT), first)

    def test_the_cfw_display_options_follow_the_profile(self):
        self.start(cfw_config={"menuOptions": {"Display Settings": {
            "schedule": {"display": "Schedule", "options": ["True", "False"], "selected": "False",
                         "subMenu": {"display": "Times", "showWhen": "True", "options": {}}}}}})
        menu = DisplaySettingsMenu()
        self.assertEqual(self.labels(menu)[:3], ["Profile", "Schedule", Language.backlight()])
        self.use(menu, "Schedule", RIGHT)
        self.assertEqual(self.labels(menu)[:3], ["Profile", "Schedule", "Times"])
        self.device(supports_display_calibration=False)
        self.assertNotIn("Schedule", self.labels(menu))

    def test_tasks(self):
        self.start(config={"cfwTasksJson": None})
        menu = TasksMenu()
        self.assertNotIn(Language.optimize_boxart(), self.labels(menu))
        self.device(supports_image_resizing=True)
        for label, target in ((Language.download_boxart(), "menus.settings.tasks_menu.BoxArtScraper"),
                              ("Download cheats", "menus.settings.tasks_menu.CheatDownloader"),
                              (Language.optimize_boxart(), "menus.settings.tasks_menu.BoxArtResizer")):
            with mock.patch(target) as task:
                self.use(menu, label, RIGHT)
                self.assertEqual(task.mock_calls, [])
                self.use(menu, label, A)
                self.assertTrue(task.mock_calls)
        with mock.patch.object(PyUiConfig, "cfw_tasks_json", return_value="tasks.json"), \
                mock.patch("menus.settings.tasks_menu.OptionSelectUI.get_top_level_options_from_json", return_value=["row"]):
            self.assertEqual(menu.build_options_list()[-1], "row")


class GameSystemSortTest(SettingsTestCase):
    def setUp(self):
        self.start()
        self.menu = GameSystemSelectSettingsMenu()

    def test_modes(self):
        UserConfig.set_game_system_sort_mode("Alphabetical")
        for pressed, expected in ((RIGHT, "SortOrderKey"), (RIGHT, "Custom"), (RIGHT, "Alphabetical"), (LEFT, "Custom")):
            self.use(self.menu, Language.game_system_sorting(), pressed)
            self.assertEqual(UserConfig.game_system_sort_mode(), expected)
        self.ui.press("a", "b")
        self.use(self.menu, Language.game_system_sorting(), A, A)
        self.assertEqual(UserConfig.game_system_sort_mode(), "Alphabetical")
        self.assertTrue(self.menu.theme_ever_changed)

    def test_priorities_trade_places(self):
        UserConfig.set_game_system_sort_mode("Custom")
        labels = [Language.system_type_priority(), Language.system_brand_priority(), Language.system_year_priority(),
                  Language.system_name_priority()]
        for number, setter in enumerate((UserConfig.set_game_system_sort_type_priority, UserConfig.set_game_system_sort_brand_priority,
                                         UserConfig.set_game_system_sort_year_priority,
                                         UserConfig.set_game_system_sort_name_priority), 1):
            setter(number)

        def order():
            return "".join(self.value(self.menu, label) for label in labels)
        self.assertEqual(order(), "1234")
        for label, pressed, expected in ((labels[0], RIGHT, "2134"), (labels[1], LEFT, "2431"), (labels[2], A, "2431"),
                                         (labels[1], RIGHT, "2134")):
            self.use(self.menu, label, pressed)
            self.assertEqual(order(), expected)

    def test_show_all(self):
        for pressed in (A, LEFT, RIGHT):
            before = UserConfig.show_all_game_systems()
            self.use(self.menu, Language.show_all_systems(), pressed)
            self.assertEqual(UserConfig.show_all_game_systems(), not before)


class GameSwitcherSettingsTest(SettingsTestCase):
    def setUp(self):
        self.start()
        self.menu = GameSwitcherSettingsMenu()

    def test_switches(self):
        config = self.ui.config
        for label, getter in ((Language.hold_menu_for_gameswitcher(), config.game_switcher_enabled),
                              (Language.prefer_savestate_screenshots(), lambda: config.use_savestate_screenshots(Consts.GAME_SWITCHER)),
                              (Language.use_recents_for_gameswitcher(), config.use_custom_gameswitcher_path)):
            before = getter()
            self.use(self.menu, label, A)
            self.assertEqual(getter(), before)
            shown = self.value(self.menu, label)
            self.assertNotEqual(self.use(self.menu, label, RIGHT), shown)
            self.assertEqual(getter(), not before)
        count = config.game_switcher_game_count()
        self.assertEqual(self.use(self.menu, Language.game_count(), RIGHT, RIGHT, LEFT), str(count + 1))

    def test_rows_follow_the_view(self):
        Theme.set_view_type_for_game_switcher(ViewType.FULLSCREEN_GRID)
        Theme.set_resize_type_for_game_switcher(ResizeType.FIT)
        self.assertIn(Language.full_screen_resize_type(), self.labels(self.menu))
        self.assertNotIn(Language.true_full_screen(), self.labels(self.menu))
        Theme.set_resize_type_for_game_switcher(ResizeType.ZOOM)
        before = Theme.true_full_screen_game_switcher()
        self.use(self.menu, Language.true_full_screen(), RIGHT)
        self.assertEqual(Theme.true_full_screen_game_switcher(), not before)
        Theme.set_view_type_for_game_switcher(ViewType.CAROUSEL)
        self.use(self.menu, "Vertical Carousel", RIGHT)
        self.assertTrue(Theme.get_game_switcher_use_vertical_carousel())

    def test_the_game_name_row_is_about_the_game_switcher(self):
        """It has a setting of its own (gameSwitcherSetTopBarTextToGameSelection), which RecentsMenuGS reads."""
        for view_type in (ViewType.FULLSCREEN_GRID, ViewType.CAROUSEL):
            with self.subTest(view_type=view_type):
                Theme.set_view_type_for_game_switcher(view_type)
                before = Theme.get_set_top_bar_text_to_game_selection_for_game_switcher()
                self.use(self.menu, Language.topbar_gamename(), RIGHT)
                self.assertEqual(Theme.get_set_top_bar_text_to_game_selection_for_game_switcher(), not before)


class ModesTest(SettingsTestCase):
    def test_each_mode_asks_first(self):
        self.start()
        config = self.ui.config
        for label, getter in ((Language.enter_game_selection_only_mode(), config.game_selection_only_mode_enabled),
                              (Language.enter_simple_mode(), config.simple_mode_enabled),
                              (Language.enter_kid_mode(), config.kid_mode_enabled)):
            with self.subTest(label=label):
                self.use(ModesMenu(), label, RIGHT)
                self.ui.press("b")
                self.use(ModesMenu(), label, A)
                self.assertFalse(getter())
                self.ui.press("a")
                with self.assertRaises(SystemExit):
                    self.use(ModesMenu(), label, A)
                self.assertTrue(getter())

    def test_kid_mode_for_one_list(self):
        self.start()
        CollectionsManager.add_game_to_collection("Best", SimpleNamespace(rom_file_path=str(self.ui.roms / "GBA" / "Alpha.gba"),
                                                                          game_system=SimpleNamespace(system_name="GBA")))
        self.opens(ModesMenu(), Language.enter_kid_list_mode(), "menus.settings.modes_menu.KidModeListMenu")
        self.assertEqual(self.labels(KidModeListMenu()), [Language.favorites(), Language.recents(), "Best"])
        self.ui.press("b")
        self.use(KidModeListMenu(), "Best", A, RIGHT)
        self.assertFalse(self.ui.config.kid_mode_enabled())
        self.ui.press("a")
        with self.assertRaises(SystemExit):
            self.use(KidModeListMenu(), "Best", A)
        self.assertEqual((self.ui.config.kid_mode_enabled(), self.ui.config.kid_mode_list()), (True, "Collection:Best"))


class LanguageMenuTest(SettingsTestCase):
    def test_choosing(self):
        self.start()
        languages = LanguageMenu().list_languages()
        self.assertIn("English", languages)
        self.assertEqual(languages, sorted(languages))
        self.ui.press("down", "a", "b")
        self.assertEqual(LanguageMenu().ask_user_for_language(), languages[1])
        self.assertIsNone(LanguageMenu().ask_user_for_language())

    def test_files_a_mac_adds_are_left_out(self):
        self.start()
        with mock.patch("menus.settings.language_menu.os.listdir", return_value=["B.json", "._B.json", "A.json", "x.txt"]):
            self.assertEqual(LanguageMenu().list_languages(), ["A", "B"])

    def test_a_language_that_does_not_load_is_left_out(self):
        self.start()
        with mock.patch.object(LanguageMenu, "list_languages", return_value=["Bad", "English"]), \
                mock.patch.object(Language, "get_display_name_for_file", side_effect=[ValueError, "English"]):
            self.ui.press("a")
            self.assertEqual(LanguageMenu().ask_user_for_language(), "English")


class TimeTest(SettingsTestCase):
    def test_setting_the_clock(self):
        self.start()
        self.device(sync_hw_clock=None)
        with mock.patch("menus.settings.set_time_menu.subprocess.check_output", return_value="Wed Jan 31 23:59:42 UTC 2024\n"):
            menu = SetTimeMenu()
        with mock.patch("menus.settings.set_time_menu.ProcessRunner.run") as run:
            for label, pressed, expected in (
                    (Language.month(), RIGHT, "2024-02-29 23:59"), (Language.year(), RIGHT, "2025-02-28 23:59"),
                    (Language.day(), RIGHT, "2025-02-01 23:59"), (Language.day(), LEFT, "2025-02-28 23:59"),
                    (Language.day(), LEFT, "2025-02-27 23:59"), (Language.hour24(), RIGHT, "2025-02-27 00:59"),
                    (Language.hour24(), LEFT, "2025-02-27 23:59"), (Language.minute(), RIGHT, "2025-02-27 23:00"),
                    (Language.minute(), LEFT, "2025-02-27 23:59"), (Language.year(), LEFT, "2024-02-27 23:59"),
                    (Language.month(), LEFT, "2024-01-27 23:59"), (Language.month(), LEFT, "2024-12-27 23:59"),
                    (Language.month(), RIGHT, "2024-01-27 23:59")):
                run.reset_mock()
                self.use(menu, label, pressed)
                self.assertEqual([call.args[0] for call in run.call_args_list],
                                 [["date", "-s", expected + ":00"], ["hwclock", "--systohc"]])
            run.reset_mock()
            for label in self.labels(menu):
                self.use(menu, label, A)
            run.assert_not_called()
        self.assertEqual(self.ui.device.sync_hw_clock.call_count, 13)

    def test_a_clock_that_cannot_be_read(self):
        self.start()
        with mock.patch("menus.settings.set_time_menu.subprocess.check_output", side_effect=OSError):
            self.assertAlmostEqual(SetTimeMenu().year, datetime.now().year, delta=1)

    def test_time_settings(self):
        self.start()
        self.device(supports_wifi=True, supports_timezone_setting=True, supports_automatic_timezone=True,
                    prompt_timezone_update=None)
        menu = TimeSettingsMenu()
        with mock.patch.object(menu, "launch_sync_time") as sync:
            for label, getter in ((Language.twenty_four_hour_clock(), UserConfig.use_24_hour_clock),
                                  (Language.show_am_pm(), UserConfig.show_am_pm),
                                  (Language.sync_time_via_network(), UserConfig.sync_time_via_network)):
                for pressed in (LEFT, RIGHT, A):
                    before = getter()
                    self.use(menu, label, pressed)
                    self.assertEqual(getter(), not before)
                self.use(menu, label, L1)
                self.assertEqual(getter(), not before)
            sync.reset_mock()
            self.ui.config.set_timezone_mode("manual")
            self.use(menu, "Timezone mode", RIGHT)
            self.assertEqual(menu.get_timezone_mode(), "auto")
            sync.assert_called_once_with("timezone detection")
            self.use(menu, "Timezone mode", RIGHT)
            self.assertEqual(menu.get_timezone_mode(), "manual")
        self.use(menu, Language.set_timezone(), RIGHT, A)
        self.ui.device.prompt_timezone_update.assert_called_once_with()
        self.opens(menu, Language.set_time_date(), "menus.settings.time_settings_menu.SetTimeMenu")

    def test_rows_a_device_may_lack(self):
        self.start()
        self.device(supports_wifi=False, supports_timezone_setting=False)
        labels = self.labels(TimeSettingsMenu())
        self.assertNotIn(Language.set_timezone(), labels)
        self.assertNotIn(Language.sync_time_via_network(), labels)
        old_config = SimpleNamespace(timezone="UTC")
        self.device(get_system_config=old_config)
        menu = TimeSettingsMenu()
        self.assertEqual((menu.get_current_timezone(), menu.get_timezone_mode()), ("UTC", "manual"))
        menu.change_timezone_mode_setting(A)

    def test_the_sync_runs_on_its_own(self):
        self.start(config={"syncTimeCmd": "sync.sh now"})
        with mock.patch("menus.settings.time_settings_menu.subprocess.Popen") as started:
            TimeSettingsMenu().launch_sync_time("time sync")
            started.assert_called_once_with(["sync.sh", "now"])
            started.side_effect = OSError("missing")
            with self.assertLogs("pyui-tests", "ERROR"):
                TimeSettingsMenu().launch_sync_time("time sync")
        with mock.patch.object(PyUiConfig, "get_sync_time_cmd", return_value=None), \
                mock.patch("menus.settings.time_settings_menu.subprocess.Popen") as started:
            TimeSettingsMenu().launch_sync_time("time sync")
        started.assert_not_called()

    def test_picking_a_timezone(self):
        self.start()
        self.ui.press("down", "a", "b")
        self.assertEqual(TimezoneMenu().ask_user_for_timezone(["Asia/Tokyo", "UTC"]), "UTC")
        self.assertIsNone(TimezoneMenu().ask_user_for_timezone(["UTC"]))


class WifiMenuTest(SettingsTestCase):
    def setUp(self):
        self.start()
        self.networks = [self.network("Home", 2412, "[WPA2-PSK]"), self.network("Home", 5180, "[WPA2-PSK]"),
                         self.network("Home", 2437, "[WPA2-PSK]"), self.network("Cafe", 2412, "[ESS]")]
        self.scanner = mock.Mock()
        self.scanner.scan_networks.side_effect = lambda: self.networks
        self.scanner.get_connected_ssid.return_value = ("Home", 5180)
        self.device(get_new_wifi_scanner=self.scanner, is_wifi_enabled=True, wifi_connect=None, note_wifi_change=None,
                    enable_wifi=None, disable_wifi=None)

    def network(self, name, frequency, flags):
        return WiFiNetwork(bssid="aa", frequency=frequency, signal_level=-50, flags=flags, ssid=name)

    def test_networks(self):
        self.ui.press("down", "down", "down", "a", "b")
        WifiMenu().show_wifi_menu()
        self.assertLessEqual({"WiFi Configuration", "Home", "Home (5Ghz)", "Cafe", "✓"}, self.ui.seen_texts())
        self.ui.device.wifi_connect.assert_called_once_with("Cafe", None)
        self.ui.device.note_wifi_change.assert_called_once_with()
        self.scanner.stop.assert_called_once_with()

    def test_only_the_band_in_use_is_ticked(self):
        rows = WifiMenu()._build_options(True, self.networks, "Home", True)
        self.assertEqual([(r.get_primary_text(), r.get_value_text()) for r in rows[1:]],
                         [("Home", None), ("Home (5Ghz)", "✓"), ("Cafe", None)])
        self.assertEqual(len(WifiMenu()._build_options(False, self.networks, None, False)), 1)
        waiting = WifiMenu()._build_options(True, [], None, False)
        self.assertEqual(waiting[1].get_primary_text(), "Scanning for networks...")
        waiting[1].get_value()()

    def test_a_password(self):
        with mock.patch.object(WifiMenu, "__init__", lambda menu: setattr(menu, "on_screen_keyboard", mock.Mock())):
            menu = WifiMenu()
        for password, joined in (("12345678", True), ("1234567", False), ("x" * 64, False), (None, False)):
            menu.on_screen_keyboard.get_input.return_value = password
            self.ui.device.wifi_connect.reset_mock()
            menu.switch_network(self.networks[0])
            self.assertEqual(self.ui.device.wifi_connect.called, joined, password)

    def test_a_password_of_a_wrong_length_is_explained(self):
        with mock.patch.object(WifiMenu, "__init__", lambda menu: setattr(menu, "on_screen_keyboard", mock.Mock())):
            menu = WifiMenu()
        for password in ("", "1234567", "x" * 64):
            with self.subTest(length=len(password)), mock.patch.object(Display, "display_message") as message:
                menu.on_screen_keyboard.get_input.return_value = password
                menu.switch_network(self.networks[0])
                self.assertTrue(message.called, "nothing says why the network was not joined")

    def test_switching_it_off_and_on(self):
        WifiMenu().wifi_adjust()
        self.ui.device.disable_wifi.assert_called_once_with()
        self.device(is_wifi_enabled=False)
        WifiMenu().wifi_adjust()
        self.ui.device.enable_wifi.assert_called_once_with()
        self.assertEqual(self.ui.device.note_wifi_change.call_count, 2)


class BluetoothMenuTest(SettingsTestCase):
    def setUp(self):
        self.start()
        self.pad = SimpleNamespace(name="Pad", address="AA", paired=True)
        self.buds = SimpleNamespace(name="Buds", address="BB", paired=False)
        self.scanner = mock.Mock()
        self.scanner.scan_devices.return_value = [self.pad, self.buds]
        self.scanner.is_connected.side_effect = lambda device: device is self.pad
        self.scanner.connect.return_value = (True, "done", "")
        self.scanner.disconnect.return_value = self.scanner.forget.return_value = (True, "")
        self.enabled = True
        self.device(get_bluetooth_scanner=self.scanner, refresh_audio_route=None)
        self.patch(self.ui.device, "is_bluetooth_enabled", lambda: self.enabled)
        self.patch(self.ui.device, "enable_bluetooth", lambda: setattr(self, "enabled", True))
        self.patch(self.ui.device, "disable_bluetooth", lambda: setattr(self, "enabled", False))

    def show(self, *buttons):
        self.ui.press(*buttons, "b")
        BluetoothMenu().show_bluetooth_menu()

    def test_devices(self):
        self.enabled = False
        self.show()
        self.assertTrue(self.enabled)
        self.assertLessEqual({"Bluetooth Configuration", "✓ Pad", "Buds", "AA"}, self.ui.seen_texts())
        self.scanner.start.assert_called_once_with()
        self.scanner.stop.assert_called_once_with()

    def test_connecting_and_disconnecting(self):
        with mock.patch.object(Controller, "new_bt_device_paired") as paired:
            self.show("down", "a", "down", "a")
        self.scanner.disconnect.assert_called_once_with(self.pad)
        self.scanner.connect.assert_called_once_with(self.buds)
        paired.assert_called_once_with()
        self.assertIn("Bluetooth device Buds connected successfully", self.ui.seen_texts())
        self.assertIn("Bluetooth device Pad disconnected", self.ui.seen_texts())
        self.assertEqual(self.ui.device.refresh_audio_route.call_count, 2)

    def test_forgetting(self):
        self.show("x", "down", "x")
        self.scanner.forget.assert_called_once_with(self.pad)
        self.assertIn("Bluetooth device Pad forgotten", self.ui.seen_texts())
        rows = ["status", "pad"]
        self.assertEqual([hint.button for hint in BluetoothMenu()._get_bottom_bar_hints("pad", rows)], [A, B, X])
        self.assertEqual([hint.button for hint in BluetoothMenu()._get_bottom_bar_hints(rows[0], rows)], [A, B])

    def test_failures_are_shown(self):
        self.scanner.connect.return_value = (False, "pair", "why")
        self.scanner.disconnect.return_value = self.scanner.forget.return_value = (False, "why")
        with mock.patch.object(Display, "display_message") as message, mock.patch.object(Controller, "new_bt_device_paired"):
            menu = BluetoothMenu()
            self.assertFalse(menu.connect_device(self.buds))
            menu.disconnect_device(self.pad)
            menu.forget_device(self.pad)
        for call in message.call_args_list:
            self.assertIn("why", call.args[0])
        self.assertEqual(message.call_count, 3)

    def test_switching_off(self):
        self.show("a")
        self.assertFalse(self.enabled)


class RetroAchievementsTest(SettingsTestCase):
    CATEGORY = CfwSystemSettingsMenuForCategory.RETROACHIEVEMENTS

    def test_rows_only_with_the_proxy(self):
        self.start(cfw_config={"menuOptions": {self.CATEGORY: {}}})
        with mock.patch.object(RaproxyCli, "enabled", return_value=False):
            self.assertEqual(self.labels(CfwSystemSettingsMenuForCategory(self.CATEGORY)), [])
        with mock.patch.object(RaproxyCli, "enabled", return_value=True), \
                mock.patch.object(RaproxyCli, "is_watched", return_value=False), \
                mock.patch.object(RaproxyCli, "toggle_watch") as toggle, \
                mock.patch.object(RaproxyCli, "run_smart_cache", return_value="Cached 3") as cache, \
                mock.patch.object(CheevosCacheManager, "refresh") as refresh:
            menu = CfwSystemSettingsMenuForCategory(self.CATEGORY)
            self.assertEqual(self.labels(CfwSystemSettingsMenuForCategory("Other")), [])
            path = "menus.settings.cfw_system_settings_menu_for_category."
            self.opens(menu, "Cached Games", path + "CheevosCacheMenu")
            refresh.assert_called_once_with()
            with mock.patch.object(PendingAwardsMenu, "load_awards", return_value=[]):
                self.opens(menu, "Pending Awards", path + "PendingAwardsMenu")
            self.use(menu, "Keep library offline", L1)
            toggle.assert_not_called()
            self.use(menu, "Keep library offline", RIGHT)
            self.assertEqual(toggle.call_args.args[0], self.ui.device.get_roms_dir())
            self.use(menu, "Cache recently played games", RIGHT)
            cache.assert_not_called()
            self.use(menu, "Cache recently played games", A)
            self.assertIn("Cached 3", self.ui.seen_texts())

    def test_pending_awards(self):
        self.start()
        output = "1. Mario | First coin | 5 points\n2. Zelda | Sword\nnothing\n"
        with mock.patch.object(RaproxyCli, "run", return_value=output):
            menu = PendingAwardsMenu()
        rows = menu.build_options_list()
        self.assertEqual([(r.get_primary_text(), r.get_description()) for r in rows],
                         [("First coin", "Mario | 5 points"), ("Sword", "Zelda")])
        self.assertFalse(menu.reload_options())
        rows[0].get_value()(A)
        with mock.patch.object(RaproxyCli, "run", return_value=None):
            empty = PendingAwardsMenu().build_options_list()
        self.assertEqual(empty[0].get_primary_text(), "No pending awards")
        empty[0].get_value()(A)

    def test_cached_games(self):
        self.start(config={"cheevosRemoveCmd": "remove.sh"})
        games = [SimpleNamespace(title="Zelda", game_id=2, rom_path="/z.gba"), SimpleNamespace(title="Alpha", game_id=1, rom_path=None)]
        run = self.patch(subprocess, "run", mock.Mock())
        with mock.patch.object(CheevosCacheManager, "get_cached", return_value=games), \
                mock.patch.object(CheevosCacheManager, "refresh") as refresh, \
                mock.patch.object(PyUiConfig, "get_cheevos_remove_cmd", return_value="remove.sh"):
            menu = CheevosCacheMenu()
            self.assertEqual([(r.get_primary_text(), r.get_description()) for r in menu.build_options_list()],
                             [("Alpha", "Cached from online play"), ("Zelda", "/z.gba")])
            self.use(menu, "Zelda", RIGHT)
            self.ui.press("b")
            self.use(menu, "Zelda", A)
            run.assert_not_called()
            for result, message in ((subprocess.CompletedProcess([], 0, "", ""), "Removed"),
                                    (subprocess.CompletedProcess([], 1, "one\ntwo\n", ""), "two"),
                                    (subprocess.CompletedProcess([], 1, "", ""), "Remove failed")):
                run.return_value = result
                self.ui.press("a")
                self.use(menu, "Zelda", A)
                self.assertIn(message, self.ui.texts())
            self.assertEqual(run.call_args.args[0], ["remove.sh", "2"])
            refresh.assert_called_once_with()
            run.side_effect = OSError("missing")
            menu.remove(games[0])
            self.assertIn("Remove failed", self.ui.texts())
        with mock.patch.object(CheevosCacheManager, "get_cached", return_value=[]):
            rows = CheevosCacheMenu().build_options_list()
        self.assertEqual(rows[0].get_primary_text(), "No cached games")
        rows[0].get_value()(A)


class ButtonRemapperMenuTest(SettingsTestCase):
    def test_choosing_a_button(self):
        self.start()
        remapper = ButtonRemapper(self.ui.config)
        inputs = list(ControllerInput)
        row = inputs.index(ControllerInput.X)
        self.ui.press(*["down"] * row, "a", *["down"] * inputs.index(ControllerInput.Y), "a", "a", "b", "b")
        remapper.remap_buttons()
        self.assertEqual(self.ui.config.get_button_mapping(), {ControllerInput.X: ControllerInput.Y})
        self.assertLessEqual({"Button Remapper", "Remapping " + Language.controller_input_label(ControllerInput.X)},
                             self.ui.seen_texts())


class RgbPickerTest(SettingsTestCase):
    def pick(self, *buttons, current="#102030"):
        self.ui.press(*buttons)
        return RgbPicker.show_rgb_picker(current, "Colour")

    def test_picking(self):
        self.start()
        self.assertEqual(self.pick("right", "down", "left", "down", "r1", "a"), "#111F3A")
        self.assertEqual(self.pick("up", "l1", "down", "l1", "l1", "a"), "#002026")
        self.assertEqual(self.pick("x", "left", "a"), "#000000")
        self.assertEqual(self.pick("right", "a", current="rubbish"), "#010000")
        self.assertIsNone(self.pick("right", "b"))
        self.assertIn("Colour", self.ui.seen_texts())

    def test_the_help_names_the_buttons_unless_the_bar_does(self):
        self.start(theme={"showBottomBarButtons": "On"})
        self.pick("a")
        self.assertTrue(any("A save" in text for text in self.ui.texts()))
        Theme.set_show_bottom_bar_buttons("Contextual")
        self.pick("a")
        self.assertFalse(any("A save" in text for text in self.ui.texts()))

    def test_hex(self):
        self.assertEqual([RgbPicker.normalize_hex_color(c) for c in (" a0b1c2 ", "#A0B1C2", "#12")], ["#A0B1C2", "#A0B1C2", None])


class ScreenSaverMenuTest(SettingsTestCase):
    def setUp(self):
        self.start(theme={"screensaver": {}})
        self.addCleanup(ScreenSaver.clear_cache)
        self.menu = ScreenSaverSettingsMenu()

    def saved(self, key):
        return json.loads((self.ui.theme_dir / "config.json").read_text(encoding="utf-8"))["screensaver"].get(key)

    def test_steps(self):
        cases = ((self.menu.change_timeout, "screensaverTimeoutSec", ((RIGHT, 65), (L1, 60), (A, 0), (LEFT, 0), (A, 120), (B, 120))),
                 (self.menu.change_overlay_opacity, "overlayOpacity",
                  ((RIGHT, 0.4), (L1, 0.3), (A, 0.0), (LEFT, 0.0), (A, 0.5), (B, 0.5))),
                 (self.menu.change_blur, "blur", ((RIGHT, 2), (R1, 4), (L1, 2), (A, 0), (LEFT, 0), (A, 10), (B, 10))))
        for change, key, steps in cases:
            for pressed, expected in steps:
                with self.subTest(key=key, pressed=pressed):
                    change(pressed)
                    self.assertEqual(self.saved(key), expected)

    def test_switches(self):
        for toggle, key in ((self.menu.toggle_show_clock, "showClock"), (self.menu.toggle_show_date, "showDate"),
                            (self.menu.toggle_show_battery, "showBattery"), (self.menu.toggle_low_power, "lowPowerWhileIdle"),
                            (self.menu.toggle_dim_backlight, "dimBacklight")):
            toggle(ControllerInput.Y)
            self.assertIsNone(self.saved(key))
            for expected in (False, True):
                toggle(A)
                self.assertIs(self.saved(key), expected)
        self.menu.launch_screen_saver(A)

    def test_blur_is_set_right_below_the_background_image(self):
        labels = [option.get_primary_text() for option in self.menu.build_options_list()]
        self.assertEqual(labels.index("Background blur"), labels.index("Background image") + 1)
        self.assertEqual(self.value(self.menu, "Background blur"), "Off")
        self.assertEqual(self.use(self.menu, "Background blur", RIGHT), "2")
        self.assertEqual(self.saved("blur"), 2)
        self.assertEqual(self.use(self.menu, "Background blur", LEFT), "Off")

    def test_each_clock_style_keeps_its_layout(self):
        label = "Clock style"
        self.assertEqual(self.value(self.menu, label), "Digital")
        before = [dict(w) for w in Theme.get_screensaver_widgets()]
        self.assertEqual(self.use(self.menu, label, RIGHT), "Analog")
        clock = Theme.get_screensaver_widgets()[0]
        self.assertEqual((clock["style"], clock["y"], clock["fontSize"]), ("analog", 0.4, 144))
        clock["x"] = 0.2
        self.assertEqual(self.use(self.menu, label, RIGHT), "Digital")
        self.assertEqual([w["y"] for w in Theme.get_screensaver_widgets()], [w["y"] for w in before])
        self.use(self.menu, label, RIGHT)
        self.assertEqual(Theme.get_screensaver_widgets()[0]["x"], 0.2)
        self.use(self.menu, label, L1)
        self.assertEqual(self.value(self.menu, label), "Analog")
        with mock.patch.object(Theme, "get_screensaver_widgets", return_value=[]):
            self.assertEqual(self.menu._get_clock_style(), "digital")

    def test_background_colour(self):
        label = "Background color"
        self.assertEqual(self.value(self.menu, label), "Black")
        self.use(self.menu, label, LEFT)
        self.assertEqual(self.saved("bgColor"), "#AAAAAA")
        self.use(self.menu, label, RIGHT)
        self.assertEqual(self.saved("bgColor"), "#000000")
        self.ui.press("right", "a", "b")
        self.use(self.menu, label, A, A, L1)
        self.assertEqual(self.value(self.menu, label), "#010000")
        self.use(self.menu, label, RIGHT)
        self.assertEqual(self.saved("bgColor"), "#66F7FF")
        self.menu._set_screensaver_prop("bgColor", "#010000")
        self.use(self.menu, label, LEFT)
        self.assertEqual(self.saved("bgColor"), "#000000")

    def test_background_image(self):
        art = str(self.ui.theme_dir / "skin" / "icon-folder.png")
        with mock.patch.object(self.menu, "_find_bg_images", return_value=[art]):
            self.ui.press("up", "a")
            self.assertEqual(self.use(self.menu, "Background image", A, ControllerInput.Y), "Random boxart")
            self.assertEqual(self.saved("bgImage"), ScreenSaver.BOXART_SENTINEL)
            self.ui.press("down", "down", "a")
            self.assertEqual(self.use(self.menu, "Background image", A), "icon-folder.png")
            self.ui.press("b")
            self.assertEqual(self.use(self.menu, "Background image", A), "icon-folder.png")

    def test_picking_the_current_screen_blurs_it(self):
        self.ui.press("up", "up", "a")
        self.assertEqual(self.use(self.menu, "Background image", A), "Current screen")
        self.assertEqual(self.saved("bgImage"), ScreenSaver.SCREEN_SENTINEL)
        self.assertEqual(self.value(self.menu, "Background blur"), "10")
        self.assertEqual(self.use(self.menu, "Background blur", A), "Off")

    def test_left_and_right_cycle_the_background_image(self):
        art = str(self.ui.theme_dir / "skin" / "icon-folder.png")
        label = "Background image"
        with mock.patch.object(self.menu, "_find_bg_images", return_value=[art]):
            for pressed, expected in ((RIGHT, "icon-folder.png"), (RIGHT, "Current screen"), (RIGHT, "Random boxart"),
                                      (LEFT, "Current screen"), (LEFT, "icon-folder.png"), (L1, "Default"), (R1, "icon-folder.png")):
                self.assertEqual(self.use(self.menu, label, pressed), expected)
            self.assertEqual(self.saved("bgImage"), art)
            self.assertEqual(self.value(self.menu, "Background blur"), "Off")
            self.menu._set_screensaver_prop("bgImage", "gone.png")
            self.assertEqual(self.use(self.menu, label, RIGHT), "icon-folder.png")

    def test_the_layout_editor_does_not_copy_a_screensaver_that_came_on(self):
        self.menu._set_screensaver_prop("bgImage", ScreenSaver.SCREEN_SENTINEL)
        drawn = []

        def clear(*args, **kwargs):
            drawn.append("menu")

        def render():
            drawn.append("preview")
        with mock.patch("display.display.Display.clear", clear), mock.patch.object(ScreenSaver, "render", render):
            self.edit("left", "b")
        self.assertEqual(drawn[:3], ["preview", "menu", "preview"])

    def test_the_layout_editor_frees_its_copy_of_the_screen(self):
        self.menu._set_screensaver_prop("bgImage", ScreenSaver.SCREEN_SENTINEL)
        for leave in ("a", "b"):
            with self.subTest(leave=leave), mock.patch("display.screen_capture.ScreenCapture.free", autospec=True) as free:
                self.edit("left", leave)
                free.assert_called_once()
                self.assertIsNone(ScreenSaver._screen_capture)

    def test_images_that_can_be_picked(self):
        shipped = self.menu._find_bg_images()
        self.assertTrue(any(path.endswith("screensaver.png") for path in shipped))
        extra = self.ui.theme_dir / "screensaver_mine.jpg"
        extra.write_text("")
        self.addCleanup(extra.unlink)
        self.assertEqual(set(self.menu._find_bg_images()) - set(shipped), {str(extra)})

    def edit(self, *buttons):
        self.ui.press(*buttons)
        self.use(self.menu, "Edit layout", A)

    def test_editing_the_layout(self):
        self.edit("left", "up", "r1", "r2", "x", "select", "right", "down", "l1", "l2", "a")
        clock, date, _ = self.saved("widgets")
        self.assertEqual(clock, {"type": "clock", "x": 0.48, "y": 0.33, "fontSize": 66, "color": "#66F7FF", "enabled": False})
        self.assertEqual(date, {"type": "date", "x": 0.52, "y": 0.57, "fontSize": 22, "color": "#FF4040"})

    def test_fonts_styles_and_colours(self):
        self.edit("y", "start", "right", "a", "start", "b", "select", "select", "y", "a")
        clock, _, battery = self.saved("widgets")
        self.assertEqual((clock["font"], clock["color"]), ("nunwen.ttf", "#FFFFFF"))
        self.assertEqual(battery["style"], "blocks")

    def test_leaving_without_saving(self):
        before = [dict(w) for w in Theme.get_screensaver_widgets()]
        self.edit("left", "x", "b")
        self.assertEqual(Theme.get_screensaver_widgets(), before)
        self.menu.edit_layout(RIGHT)

    def test_the_selected_widget_is_highlighted_only_while_drawn(self):
        widgets = [{"type": "text", "color": "#010101"}, {"type": "text", "color": "#020202", "value": "Hi"}]
        for index, expected in ((0, "TEXT"), (1, "Hi")):
            seen = []
            self.menu._render_layout_preview(SimpleNamespace(render=lambda: seen.append(dict(widgets[index]))), widgets, index)
            self.assertEqual((seen[0]["color"], seen[0]["value"]), ("#FFE66D", expected))
        self.assertEqual(widgets, [{"type": "text", "color": "#010101"}, {"type": "text", "color": "#020202", "value": "Hi"}])

    def test_going_round(self):
        self.assertEqual(self.menu._next_battery_style("segments"), "percent")
        self.assertEqual(self.menu._next_battery_style("gone"), "blocks")
        self.assertEqual(self.menu._next_palette_color("#nothex", 1), "#66F7FF")
        with mock.patch.object(self.menu, "_find_fonts", return_value=[]):
            self.assertEqual(self.menu._next_font("x"), "x")
        with mock.patch.object(Theme, "get_theme_path", return_value="gone"):
            self.assertEqual(self.menu._find_fonts(), [])
        self.assertEqual(self.menu._format_image_label(""), "Default")


class ThemeSettingsTest(SettingsTestCase):
    MENUS = (ThemeSettingsFonts, ThemeSettingsGridView, ThemeSettingsMisc, ThemeSettingsTopAndBottomBar)

    def check_rows(self, menu):
        """Right changes what every row shows, and Left changes it back."""
        for label in self.labels(menu):
            if label == "Main Menu Title" or label not in self.labels(menu):
                continue
            with self.subTest(menu=type(menu).__name__, label=label):
                before = dict(Theme._data)
                shown = self.value(menu, label)
                self.assertNotEqual(self.use(menu, label, RIGHT), shown)
                if label in self.labels(menu):
                    self.assertEqual(self.use(menu, label, LEFT), shown)
                Theme._data.clear()
                Theme._data.update(before)

    def test_every_row_changes_what_it_shows(self):
        self.start()
        for menu in self.MENUS:
            self.check_rows(menu())
        Theme.set_text_and_image_list_view_mode("TEXT_BELOW_IMAGE")
        self.assertIn(Language.image_top_bottom_percent(), self.labels(ThemeSettingsMisc()))
        self.check_rows(ThemeSettingsMisc())

    def test_every_game_select_and_system_select_row(self):
        self.start()
        for view_type in ViewType:
            if view_type is ViewType.POPUP:
                continue
            Theme.set_game_selection_view_type(view_type)
            self.check_rows(ThemeSettingsGameSelectMenu())
            Theme.set_view_type_for_system_select_menu(view_type)
            self.check_rows(ThemeSettingsSystemSelectMenu())
        Theme.set_view_type_for_system_select_menu(ViewType.CAROUSEL)
        Theme.set_game_system_select_carousel_col_count(5)
        self.check_rows(ThemeSettingsSystemSelectMenu())
        Theme.set_carousel_system_use_percentage_mode(False)
        for vertical, label in ((False, "Selected Width"), (True, "Selected Height")):
            Theme.set_system_select_use_vertical_carousel(vertical)
            self.assertIn(label, self.labels(ThemeSettingsSystemSelectMenu()))
        self.check_rows(ThemeSettingsSystemSelectMenu())
        Theme.set_view_type_for_system_select_menu(ViewType.GRID)
        Theme.set_game_system_select_row_count(1)
        self.assertIn("Wrap-Around", self.labels(ThemeSettingsSystemSelectMenu()))
        Theme.set_game_selection_view_type(ViewType.CAROUSEL)
        Theme.set_game_select_carousel_col_count(5)
        self.check_rows(ThemeSettingsGameSelectMenu())

    def test_every_main_menu_row(self):
        self.start()
        menu = ThemeSettingsMainMenu()
        for view_type in (ViewType.GRID, ViewType.CAROUSEL, ViewType.ICON_AND_DESC):
            Theme.set_view_type_for_main_menu(view_type)
            self.check_rows(menu)
        Theme.set_skip_main_menu(True)
        self.assertNotIn(Language.show_apps(), self.labels(menu))
        Theme.set_show_extras_in_system_select_menu(True)
        self.check_rows(menu)

    def test_a_vertical_game_carousel_has_rows(self):
        """The label follows the system select menu's setting instead of the game select one."""
        self.start()
        Theme.set_game_selection_view_type(ViewType.CAROUSEL)
        Theme.set_game_select_use_vertical_carousel(True)
        labels = self.labels(ThemeSettingsGameSelectMenu())
        self.assertIn(Language.rows(), labels)
        self.assertIn(Language.prim_img_height(), labels)

    def test_the_grid_image_size_is_the_grid_s(self):
        """RomsMenuCommon draws the grid with get_grid_game_select_img_width/height."""
        self.start()
        Theme.set_game_selection_view_type(ViewType.GRID)
        menu = ThemeSettingsGameSelectMenu()
        for label, getter in ((Language.img_width(), Theme.get_grid_game_select_img_width),
                              (Language.img_height(), Theme.get_grid_game_select_img_height)):
            with self.subTest(label=label):
                before = getter()
                self.use(menu, label, RIGHT)
                self.assertNotEqual(getter(), before)

    def test_the_main_menu_title(self):
        self.start(theme={"mainMenuTitle": "Hi"})
        self.ui.press("down", "down", "a", "start", "select")
        menu = ThemeSettingsMainMenu()
        self.assertEqual(self.use(menu, "Main Menu Title", A, A, RIGHT), "Hiq")

    def test_menus_are_shown_until_b(self):
        self.start()
        for menu in self.MENUS + (ThemeSettingsMainMenu, ThemeSettingsGameSelectMenu, ThemeSettingsSystemSelectMenu):
            self.ui.press("down", "right", "b")
            menu().show_theme_options_menu()
            self.assertEqual(self.ui.unplayed, [])

    def test_the_menu_opens_the_others(self):
        self.start()
        menu = ThemeSettingsMenu()
        path = "menus.settings.theme.theme_settings_menu."
        for label, target, method in (
                (Language.main_menu_theme_options(), "ThemeSettingsMainMenu", "show_theme_options_menu"),
                (Language.system_select_theme_options(), "ThemeSettingsSystemSelectMenu", "show_theme_options_menu"),
                (Language.game_select_menu_theme_options(), "ThemeSettingsGameSelectMenu", "show_theme_options_menu"),
                (Language.fonts(), "ThemeSettingsFonts", "show_theme_options_menu"),
                (Language.misc(), "ThemeSettingsMisc", "show_theme_options_menu"),
                (Language.grid_view_theme_options(), "ThemeSettingsGridView", "show_theme_options_menu"),
                (Language.top_and_bottom_bar_options(), "ThemeSettingsTopAndBottomBar", "show_theme_options_menu"),
                (Language.get("screensaver", "Screensaver"), "ScreenSaverSettingsMenu", "show_menu")):
            with self.subTest(label=label):
                self.opens(menu, label, path + target, method)
        self.ui.press("down", "right", "b")
        menu.show_theme_options_menu()

    def test_opening_the_menu_keeps_the_original(self):
        self.start()
        config = self.ui.theme_dir / "config.json"
        original = self.ui.theme_dir / "config.json.orig"
        original.unlink(missing_ok=True)
        self.addCleanup(original.unlink, missing_ok=True)
        Theme.save_changes()
        self.assertFalse(original.exists())
        shipped = config.read_bytes()
        self.ui.press("b")
        ThemeSettingsMenu().show_theme_options_menu()
        self.assertEqual(original.read_bytes(), shipped)

    def test_saving_the_default(self):
        self.start()
        menu = ThemeSettingsMenu()
        with mock.patch.object(ThemeReset, "save_default") as save:
            self.use(menu, "Save Current as Default", RIGHT)
            self.ui.press("b")
            self.use(menu, "Save Current as Default", A)
            save.assert_not_called()
            self.ui.press("a")
            self.use(menu, "Save Current as Default", A)
            save.assert_called_once()
            self.assertIn("Saved as default", self.ui.seen_texts())
            save.side_effect = OSError("full")
            self.ui.press("a")
            with self.assertLogs("pyui-tests", "ERROR"):
                self.use(menu, "Save Current as Default", A)
        self.assertIn("Could not save the default settings", self.ui.seen_texts())

    def test_resetting_the_settings(self):
        self.start()
        menu = ThemeSettingsMenu()
        self.assertEqual(self.labels(menu)[-2:], ["Save Current as Default", "Reset Theme Settings"])
        with mock.patch.object(ThemeReset, "reset", return_value=False) as reset:
            self.use(menu, "Reset Theme Settings", RIGHT)
            self.ui.press("b")
            self.use(menu, "Reset Theme Settings", A)
            reset.assert_not_called()
            self.ui.press("a")
            self.use(menu, "Reset Theme Settings", A)
            self.assertIn("No changes to reset", self.ui.seen_texts())
            self.assertNotIn("The variant and colors stay as they are", self.ui.seen_texts())
            reset.side_effect = OSError("full")
            self.ui.press("a")
            with self.assertLogs("pyui-tests", "ERROR"):
                self.use(menu, "Reset Theme Settings", A)
            self.assertIn("Could not reset the theme settings", self.ui.seen_texts())
            reset.side_effect, reset.return_value = None, True
            self.ui.press("a")
            with self.assertRaises(SystemExit):
                self.use(menu, "Reset Theme Settings", A)

    def test_choosing_a_theme(self):
        self.start()
        themes = self.ui.theme_dir.parent
        other = themes / "Other"
        TestSupport.write_json(other / "config.json", {})
        self.addCleanup(shutil.rmtree, other)
        self.ui.press("down", "a", "b")
        self.assertEqual(ThemeSelectionMenu().get_selected_option_index(["Other", "SPRUCE"], "Theme"), 0)
        self.assertIsNone(ThemeSelectionMenu().get_selected_option_index(["Other", "SPRUCE"], "Theme"))


class ThemeOptionsMenuTest(SettingsTestCase):
    MANIFEST = {
        "formatVersion": 1,
        "variants": {"default": "round", "list": [{"id": "round", "name": "Round"}, {"id": "square"}]},
        "colors": {
            "defaultPalette": "Dark", "roles": [{"id": "text", "name": "Text"}, {"id": "back"}],
            "palettes": [{"name": "Dark", "colors": {"text": "#FFFFFF", "back": "#000000"}},
                         {"name": "Amber", "colors": {"text": "#FFAA00", "back": "#110000"}}],
            "configKeys": {"list.color": "text"},
        },
    }

    def setUp(self):
        self.start()
        self.path = self.ui.theme_dir
        TestSupport.write_json(self.path / "options" / "manifest.json", self.MANIFEST)
        self.addCleanup(shutil.rmtree, self.path / "options")
        self.manifest = ThemeOptions.load_manifest(str(self.path))
        self.patch(ThemeOptionsColorsMenu, "_last_palettes", {})
        self.patch(ThemeOptionsColorsMenu, "_swatch_failed", False)
        self.patch(ThemeOptionsColorsMenu, "_SWATCH_DIR", str(self.ui.root / "swatches"))

    def selected(self):
        return ThemeOptions.read_selected(str(self.path), self.manifest)

    def colors_menu(self):
        return ThemeOptionsColorsMenu(str(self.path), self.manifest)

    def test_variants(self):
        menu = ThemeSettingsMenu()
        self.assertEqual(self.value(menu, "Variant"), "Round")
        self.use(menu, "Variant", RIGHT)
        self.assertEqual(self.selected()["variant"], "square")
        self.assertTrue(self.ui.row(menu.build_options_list(), "Variant").get_value_text().endswith("square    > *"))
        self.ui.press("up", "a")
        self.use(menu, "Variant", A, L1)
        self.assertEqual(self.selected()["variant"], "round")
        self.opens(menu, "Colors", "menus.settings.theme.theme_settings_menu.ThemeOptionsColorsMenu")

    def test_palettes(self):
        menu = self.colors_menu()
        self.assertEqual(self.labels(menu), ["Palette", "Text", "back", "Apply"])
        self.assertEqual(self.use(menu, "Palette", RIGHT), "Amber")
        self.assertEqual(self.selected()["colors"], {"text": "#FFAA00", "back": "#110000"})
        self.ui.press("down", "a")
        self.assertEqual(self.use(menu, "Palette", A), "Dark")
        self.assertEqual(len(list((self.ui.root / "swatches").iterdir())), 2)

    def test_a_colour_of_your_own(self):
        menu = self.colors_menu()
        self.use(menu, "Palette", RIGHT)
        self.ui.press("left", "a")
        self.assertEqual(self.use(menu, "Text", A), "#FEAA00")
        self.assertEqual(self.value(menu, "Palette"), "Custom")
        self.assertEqual(self.value(self.colors_menu(), "Revert to palette"), "Amber")
        self.use(menu, "Revert to palette", RIGHT, A)
        self.assertEqual(self.value(menu, "Text"), "#FFAA00")
        self.assertNotIn("Revert to palette", self.labels(menu))
        self.ui.press("b", "a")
        self.use(menu, "Text", A, A, RIGHT)
        self.assertEqual(self.value(menu, "Palette"), "Amber")

    def test_a_typed_colour(self):
        menu = self.colors_menu()
        for typed, expected in (("12ab34", "#12AB34"), ("nothex", "#12AB34"), (None, "#12AB34")):
            with mock.patch("menus.settings.theme.theme_options_colors_menu.OnScreenKeyboard") as keyboard:
                keyboard.return_value.get_input.return_value = typed
                self.assertEqual(self.use(menu, "Text", X), expected)
        self.assertIn("Invalid hex color", self.ui.seen_texts())

    def test_no_previews_where_they_cannot_be_written(self):
        menu = self.colors_menu()
        with mock.patch.object(ThemeOptions, "swatch_file", side_effect=OSError("full")) as swatch:
            with self.assertLogs("pyui-tests", "ERROR"):
                self.assertIsNone(menu._swatch("Dark"))
            self.assertIsNone(menu._swatch("Dark"))
        swatch.assert_called_once()

    def test_the_menu(self):
        self.ui.press("right", "down", "x", "select", "b")
        menu = self.colors_menu()
        menu.show_menu()
        self.assertEqual(self.ui.unplayed, [])
        rows = menu.build_options_list()
        self.assertEqual([len(menu.get_bottom_bar_hints(row)) for row in rows], [2, 3, 3, 2])

    def test_applying_restarts(self):
        menu = self.colors_menu()
        self.use(menu, "Apply", A)
        self.assertIn("Already applied", self.ui.seen_texts())
        self.use(menu, "Palette", RIGHT)
        with self.assertRaises(SystemExit):
            self.use(menu, "Apply", RIGHT, A)
        config = json.loads((self.path / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["list"]["color"], "#FFAA00")
        self.assertIn("Applying theme...", self.ui.seen_texts())
        self.assertFalse(ThemeOptionsApply.apply_with_progress(str(self.path)))

    def test_a_failed_apply_goes_on(self):
        self.use(self.colors_menu(), "Palette", RIGHT)
        with mock.patch.object(ThemeOptions, "apply", side_effect=OSError("full")), self.assertLogs("pyui-tests", "ERROR"):
            self.assertFalse(ThemeOptionsApply.apply_with_progress(str(self.path)))
        self.assertIn("Could not apply the theme options", self.ui.seen_texts())

    def test_leaving_with_changes_pending(self):
        ThemeOptionsApply.prompt_pending_changes(None)
        ThemeOptionsApply.prompt_pending_changes(str(self.path))
        self.ui.press("right", "b", "b")
        ThemeSettingsMenu().show_theme_options_menu()
        self.assertIn("Apply theme changes now?", self.ui.seen_texts())
        self.assertEqual(self.selected()["variant"], "round")
        self.ui.press("right", "b", "a")
        with self.assertRaises(SystemExit):
            ThemeSettingsMenu().show_theme_options_menu()

    def test_a_reset_drops_a_pending_choice(self):
        menu = ThemeSettingsMenu()
        self.use(menu, "Variant", RIGHT)
        self.ui.press("a")
        with mock.patch.object(ThemeReset, "reset", return_value=True), self.assertRaises(SystemExit):
            self.use(menu, "Reset Theme Settings", A)
        self.assertIn("The variant and colors stay as they are", self.ui.seen_texts())
        self.assertEqual(self.selected()["variant"], "round")


class ExtraSettingsTest(SettingsTestCase):
    def test_rows_open_their_menus(self):
        self.start(cfw_config={"menuOptions": {
            "Network Settings": {"a": {"display": "A", "options": ["True"], "selected": "True"}},
            "Elsewhere": {"a": {"display": "A", "devices": ["NOT_THIS"], "options": ["True"], "selected": "True"}},
            "Button Settings": {"a": {"display": "A", "options": ["True"], "selected": "True"}},
            "Display Settings": {"a": {"display": "A", "options": ["True"], "selected": "True"}}}})
        menu = ExtraSettingsMenu()
        path = "menus.settings.extra_settings_menu."
        for label, target, method in (
                (Language.sound_settings(), "SoundSettings", "show_menu"),
                (Language.theme_settings(), "ThemeSettingsMenu", "show_theme_options_menu"),
                (Language.display_settings(), "DisplaySettingsMenu", "show_menu"),
                (Language.animation_settings(), "AnimationSettingsMenu", "show_menu"),
                (Language.time_settings(), "TimeSettingsMenu", "show_menu"),
                (Language.game_system_select_settings(), "GameSystemSelectSettingsMenu", "show_menu"),
                (Language.game_select_settings(), "GameSelectSettingsMenu", "show_menu"),
                (Language.game_art_display_settings(), "GameArtDisplaySettingsMenu", "show_menu"),
                (Language.controller_settings(), "ControllerSettingsMenu", "show_menu"),
                (Language.locked_down_modes(), "ModesMenu", "show_menu"),
                (Language.settings_category("Network Settings"), "CfwSystemSettingsMenuForCategory", "show_menu")):
            with self.subTest(label=label):
                self.opens(menu, label, path + target, method)
        labels = self.labels(menu)
        self.assertNotIn("Elsewhere", labels)
        self.assertNotIn("Button Settings", labels)
        self.assertEqual(labels.count(Language.display_settings()), 1)

    def test_rows_the_cfw_asks_for(self):
        self.start()
        menu = ExtraSettingsMenu()
        with mock.patch.object(PyUiConfig, "allow_pyui_game_switcher", return_value=True), \
                mock.patch.object(PyUiConfig, "include_stock_os_launch_option", return_value=True), \
                mock.patch.object(self.ui.device, "launch_stock_os_menu") as stock:
            self.opens(menu, Language.game_switcher_settings(), "menus.settings.extra_settings_menu.GameSwitcherSettingsMenu")
            self.use(menu, Language.stock_os_menu(), RIGHT)
            stock.assert_not_called()
            self.use(menu, Language.stock_os_menu(), A)
            stock.assert_called_once_with()
        with mock.patch.object(PyUiConfig, "allow_pyui_game_switcher", return_value=False), \
                mock.patch.object(PyUiConfig, "include_stock_os_launch_option", return_value=False):
            self.assertFalse({Language.game_switcher_settings(), Language.stock_os_menu()} & set(self.labels(menu)))
        with mock.patch("menus.settings.extra_settings_menu.BoxArtResizer.patch_boxart") as resize:
            menu.resize_boxart(RIGHT)
            menu.resize_boxart(A)
        resize.assert_called_once_with()

    def test_changing_the_language(self):
        self.start()
        menu = ExtraSettingsMenu()
        with mock.patch.object(LanguageMenu, "ask_user_for_language", return_value=None):
            menu.change_language_setting(A)
        self.assertFalse(getattr(menu, "theme_changed", False))
        with mock.patch.object(LanguageMenu, "ask_user_for_language", return_value="French"):
            menu.change_language_setting(A)
        self.assertTrue(menu.theme_changed)
        self.assertEqual(json.loads(Path(self.ui.config_path).read_text(encoding="utf-8"))["language"], "French")

    def test_a_menu_that_changed_the_theme(self):
        self.start()
        menu = ExtraSettingsMenu()
        for launch, target in ((menu.launch_game_system_select_settings, "GameSystemSelectSettingsMenu"),
                               (menu.launch_game_select_settings, "GameSelectSettingsMenu")):
            menu.theme_changed = False
            with mock.patch(f"menus.settings.extra_settings_menu.{target}.show_menu", return_value=True):
                launch(A)
            self.assertTrue(menu.theme_changed)


class BasicSettingsTest(SettingsTestCase):
    def test_rows(self):
        self.start()
        labels = self.labels(BasicSettingsMenu())
        self.assertEqual(labels, [Language.power_off(), Language.backlight(), "Display Profile", Language.volume(),
                                  Language.theme(), Language.additional_settings(), Language.tasks(),
                                  Language.aboutThisDevice(), Language.exit_py_ui()])
        self.ui.config.set_simple_mode_enabled(True)
        self.assertEqual(self.labels(BasicSettingsMenu()),
                         [Language.power_off(), Language.backlight(), Language.volume(), Language.theme()])

    def test_rows_open_their_menus(self):
        self.start()
        menu = BasicSettingsMenu()
        path = "menus.settings.basic_settings_menu."
        for label, target in ((Language.additional_settings(), "ExtraSettingsMenu"), (Language.tasks(), "TasksMenu"),
                              (Language.aboutThisDevice(), "AboutMenu")):
            self.opens(menu, label, path + target)
        self.device(prompt_power_down=None)
        self.use(menu, Language.power_off(), RIGHT)
        self.ui.device.prompt_power_down.assert_not_called()
        self.use(menu, Language.power_off(), A)
        self.ui.device.prompt_power_down.assert_called_once_with()
        self.use(menu, Language.exit_py_ui(), RIGHT)
        with self.assertRaises(SystemExit):
            self.use(menu, Language.exit_py_ui(), A)

    def test_backlight_and_volume(self):
        self.start()
        menu = BasicSettingsMenu()
        device = self.ui.device
        light = device.lumination()
        for pressed in (LEFT, R1, L1, RIGHT):
            self.use(menu, Language.backlight(), pressed)
        self.assertEqual(device.lumination(), light)
        device.change_volume(50)
        volume = device.get_volume()
        for pressed, change in ((LEFT, -5), (RIGHT, 0), (L1, -5), (R1, 0)):
            self.use(menu, Language.volume(), pressed)
            self.assertEqual(device.get_volume(), volume + change)
        for label, target in ((Language.volume(), "SoundSettings"), (Language.backlight(), "DisplaySettingsMenu"),
                              ("Display Profile", "DisplaySettingsMenu")):
            with mock.patch(f"menus.settings.basic_settings_menu.{target}.show_menu") as shown:
                self.use(menu, label, X)
            shown.assert_called_once_with()
        first = self.value(menu, "Display Profile")
        self.assertNotEqual(self.use(menu, "Display Profile", RIGHT), first)

    def test_wifi_and_bluetooth(self):
        self.start(cfw_config={"menuOptions": {"Network Settings": {"a": {"display": "A", "options": ["1"], "selected": "1"}}}})
        self.device(supports_wifi=True, get_wifi_menu=mock.Mock(), get_bluetooth_scanner=mock.Mock(), get_ip_addr_text="1.2.3.4",
                    is_wifi_enabled=True, is_bluetooth_enabled=True, disable_wifi=None, enable_wifi=None, note_wifi_change=None,
                    disable_bluetooth=None, enable_bluetooth=None)
        menu = BasicSettingsMenu()
        device = self.ui.device
        self.assertEqual(self.value(menu, Language.wifi()), "1.2.3.4")
        self.use(menu, Language.wifi(), LEFT)
        self.use(menu, Language.bluetooth(), LEFT)
        device.disable_wifi.assert_called_once_with()
        device.disable_bluetooth.assert_called_once_with()
        device.is_wifi_enabled.return_value = device.is_bluetooth_enabled.return_value = False
        self.use(menu, Language.wifi(), RIGHT)
        self.use(menu, Language.bluetooth(), RIGHT)
        device.enable_wifi.assert_called_once_with()
        device.enable_bluetooth.assert_called_once_with()
        self.use(menu, Language.wifi(), A)
        menu.wifi_menu.show_wifi_menu.assert_called_once_with()
        with mock.patch.object(menu.bt_menu, "show_bluetooth_menu") as shown:
            self.use(menu, Language.bluetooth(), A)
        shown.assert_called_once_with()
        with mock.patch("menus.settings.basic_settings_menu.CfwSystemSettingsMenuForCategory") as network:
            self.use(menu, Language.wifi(), X)
        network.assert_called_once_with("Network Settings")

    def test_hints_name_what_x_does(self):
        self.start()
        menu = BasicSettingsMenu()
        rows = {row.get_primary_text(): row for row in menu.build_options_list()}
        with_x = [label for label, row in rows.items() if X in [hint.button for hint in menu.get_bottom_bar_hints(row)]]
        self.assertEqual(with_x, [Language.backlight(), "Display Profile", Language.volume(), Language.theme()])

    def test_choosing_a_theme_restarts(self):
        self.start()
        other = self.ui.theme_dir.parent / "Zebra"
        shutil.copytree(self.ui.theme_dir / "skin", other / "skin")
        TestSupport.write_json(other / "config.json", dict(Theme._data))
        TestSupport.write_json(self.ui.theme_dir.parent / "NoConfig" / "other.json", {})
        self.addCleanup(shutil.rmtree, other)
        self.addCleanup(shutil.rmtree, self.ui.theme_dir.parent / "NoConfig")
        menu = BasicSettingsMenu()
        self.assertEqual(menu.get_theme_folders(), ["SPRUCE", "Zebra"])
        self.use(menu, Language.theme(), RIGHT)
        self.ui.press("b", "a")
        self.use(menu, Language.theme(), A, A)
        self.assertEqual(self.ui.config.get_theme(), "SPRUCE")
        self.ui.press("down", "a")
        with self.assertRaises(SystemExit):
            self.use(menu, Language.theme(), A)
        self.assertEqual((self.ui.config.get_theme(), Theme.get_theme_path()), ("Zebra", str(other)))
        with mock.patch("menus.settings.basic_settings_menu.ThemeSettingsMenu.show_theme_options_menu") as shown:
            self.use(menu, Language.theme(), X)
        shown.assert_called_once_with()

    def test_shown_until_b(self):
        self.start()
        self.ui.press("down", "left", "b")
        self.assertFalse(BasicSettingsMenu().show_menu())
        self.assertEqual(self.ui.unplayed, [])

    def test_fonts_are_reloaded_only_after_a_change(self):
        self.start()
        menu = BasicSettingsMenu()
        with mock.patch.object(Display, "clear_text_cache") as clear:
            for _ in range(2):
                self.ui.press("down", "b")
                menu.show_menu()
            clear.assert_not_called()

            def changed():
                menu.theme_changed = True
            self.ui.press(changed, "down", "left", "b")
            menu.show_menu()
        clear.assert_called_once_with()

    def test_without_a_main_menu_the_shoulders_move_on(self):
        self.start(theme={"skipMainMenu": True})
        for button, expected in (("l1", L1), ("r1", R1), ("b", B)):
            self.ui.press(button)
            self.assertIs(BasicSettingsMenu().show_menu(), expected)
        menu = BasicSettingsMenu()
        menu.theme_ever_changed = True
        self.ui.press("l1", "r1")
        with mock.patch("menus.settings.basic_settings_menu.os._exit", side_effect=SystemExit) as leave:
            for _ in range(2):
                with self.assertRaises(SystemExit):
                    menu.show_menu()
        self.assertEqual(leave.call_count, 2)


class SharedPromptTest(SettingsTestCase):
    def test_confirm_prompt(self):
        ui = self.start()
        menu = CfwSystemSubMenu("Extras", [], "Extras")
        for button, expected in (("a", True), ("b", False)):
            ui.press(button)
            self.assertEqual(menu.confirm_prompt("Sure?", ["First line", "Second line"]), expected)
            self.assertLessEqual({"First line", "Second line"}, ui.seen_texts())
        ui.press("b")
        menu.confirm_prompt("Sure?", "One line")
        self.assertIn("One line", ui.seen_texts())

    def test_the_button_that_opened_it_is_let_go_first(self):
        ui = self.start()
        held = [True, True, False]
        with mock.patch.object(Controller, "still_held_down", lambda: held.pop(0) if held else False):
            ui.press("b")
            CfwSystemSubMenu("Extras", [], "Extras").confirm_prompt("Sure?", "Line")
        self.assertEqual((held, ui.sleeps.count(0.01)), ([], 2))

    def test_open_sub_menu(self):
        self.start()
        menu = CfwSystemSubMenu("Extras", [], "Extras")
        menu.clear_option_cmd_cache = mock.Mock()
        with mock.patch.object(CfwSystemSubMenu, "show_menu") as show:
            menu.open_sub_menu(ControllerInput.B, "Extras", ["More"], "More")
            show.assert_not_called()
            menu.open_sub_menu(ControllerInput.A, "Extras", ["More"], "More")
            show.assert_called_once()
        menu.clear_option_cmd_cache.assert_called_once()


if __name__ == "__main__":
    unittest.main()
