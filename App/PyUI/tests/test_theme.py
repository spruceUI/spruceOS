"""Theme settings, assets, colours and fonts, and resizing a theme for another screen."""
import json
import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

from tests.support import TestSupport
from tests.ui_support import HeadlessUi

from controller.controller_inputs import ControllerInput
from devices.charge.charge_status import ChargeStatus
from devices.wifi.wifi_status import WifiStatus
from display.display import Display
from display.font_purpose import FontPurpose
from display.resize_type import ResizeType
from themes.default_theme_patcher import DefaultThemePatcher
from themes.theme import Theme
from themes.theme_options import ThemeOptions
from themes.theme_patcher import ThemePatcher
from themes.theme_reset import ThemeReset
from utils.py_ui_config import PyUiConfig
from views.view_type import ViewType


class ImageUtilsStub:
    """Stands in for ffmpeg: "resizes" by copying, and keeps what it was asked for."""

    def __init__(self, size=(100, 50)):
        self.size = size
        self.resized = {}
        self.solid = []
        self.converted = []

    def get_image_dimensions(self, path):
        return self.size[os.path.basename(path)] if isinstance(self.size, dict) else self.size

    def resize_image(self, source, target, width, height, preserve_aspect_ratio=True, target_alpha_channel=None):
        self.resized[os.path.basename(target)] = (width, height, preserve_aspect_ratio, target_alpha_channel)
        shutil.copyfile(source, target)

    def create_solid_color_image(self, target, r, g, b, width, height):
        self.solid.append((r, g, b))

    def convert_from_png_to_qoi(self, path, qoi_path=None):
        self.converted.append(os.path.basename(path))


class ThemeTestCase(unittest.TestCase):
    def start(self, **kwargs):
        self.ui = HeadlessUi(self, **kwargs)
        self.images = ImageUtilsStub()
        patcher = mock.patch.object(self.ui.device, "get_image_utils", return_value=self.images)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = str(self.ui.theme_dir)
        return self.ui

    def saved(self):
        return json.loads((self.ui.theme_dir / "config.json").read_text(encoding="utf-8"))

    def add_image(self, name):
        """A new image in the theme's skin folder, removed again after the test."""
        path = self.ui.theme_dir / "skin" / name
        shutil.copy(self.ui.theme_dir / "skin" / "icon-folder.png", path)
        self.addCleanup(path.unlink, missing_ok=True)
        return str(path)

    def without_image(self, name):
        """Hide one of the theme's images for this test."""
        path = self.ui.theme_dir / "skin" / name
        kept = path.with_suffix(".kept")
        path.rename(kept)
        self.addCleanup(kept.replace, path)


class SavedSettingsTest(ThemeTestCase):
    # Getters not named get_x or x for their setter set_x
    GETTERS = {"set_grid_multi_row_img_y_offset": "get_grid_multi_row_img_y_offset_raw",
               "set_show_bottom_bar_buttons": "bottom_bar_buttons_mode"}
    ENUMS = {"view_type": (ViewType.CAROUSEL, ViewType.TEXT_ONLY), "resize_type": (ResizeType.FIT, ResizeType.ZOOM)}
    NOT_SETTINGS = {"set_theme_path", "set_font_size"}

    @classmethod
    def setters(cls):
        return [name for name in dir(Theme) if name.startswith("set_") and name not in cls.NOT_SETTINGS
                and not name.startswith("set_top_bar_text")]

    def getter(self, setter):
        names = (self.GETTERS.get(setter), "get_" + setter[4:], setter[4:])
        for name in names:
            if name and hasattr(Theme, name):
                return getattr(Theme, name)
        raise AssertionError(f"no getter for {setter}")

    def values(self, setter):
        if setter == "set_show_bottom_bar_buttons":
            return "Off", "On"
        for kind, values in self.ENUMS.items():
            if kind in setter:
                return values
        if setter == "set_text_and_image_list_view_mode":
            return "TEXT_BELOW_IMAGE", "TEXT_ABOVE_IMAGE"
        return (True, False) if isinstance(self.getter(setter)(), bool) else (37, 41)

    def test_what_is_set_is_what_is_read_now_and_after_a_restart(self):
        self.start()
        setters = self.setters()
        self.assertGreater(len(setters), 80)
        for setter in setters:
            for value in self.values(setter):
                with self.subTest(setter=setter, value=value):
                    getattr(Theme, setter)(value)
                    self.assertEqual(self.getter(setter)(), value)
                    Theme.set_theme_path(self.path, 640, 480, setup_audio=False)
                    self.assertEqual(self.getter(setter)(), value)

    def test_each_setting_has_its_own_place_in_the_file(self):
        """Two settings written to one key overwrite each other."""
        self.start()
        keys = {}
        for setter in self.setters():
            Theme._data.clear()
            getattr(Theme, setter)(self.values(setter)[0])
            keys.setdefault(tuple(sorted(Theme._data)), []).append(setter)
        shared = {key: setters for key, setters in keys.items() if len(setters) > 1}
        self.assertEqual(shared, {})

    def test_internal_values_are_not_saved(self):
        self.start()
        Theme._data["_private"] = 1
        Theme.save_changes()
        self.assertNotIn("_private", self.saved())

    def test_a_carousel_width_defaults_to_the_other(self):
        self.start(theme={"carouselSystemFixedWidth": 77, "gameSelectColCount": 6, "gameSystemSelectColCount": 3})
        self.assertEqual(Theme.get_carousel_system_fixed_selected_width(), 77)
        self.assertEqual(Theme.get_game_select_carousel_col_count(), 6)
        self.assertEqual(Theme.get_game_system_select_carousel_col_count(), 3)

    def test_defaults_scale_with_the_screen(self):
        self.start(width=1280, height=960)
        self.assertEqual((Theme.get_game_select_img_width(), Theme.get_game_select_img_height()), (640, 600))
        self.assertEqual((Theme.get_descriptive_list_icon_offset_x(), Theme.get_descriptive_list_icon_offset_y(),
                          Theme.get_descriptive_list_text_from_icon_offset(), Theme.pop_menu_text_padding()),
                         (20, 20, 20, 40))
        self.assertEqual(Theme.get_grid_multirow_text_offset_y_percent(), -30)

    def test_a_wide_screen_has_more_columns_and_a_tall_one_more_rows(self):
        self.start(width=1280, height=720)
        self.assertEqual((Theme.get_game_select_col_count(), Theme.get_game_select_row_count()), (5, 2))
        self.assertEqual((Theme.scale_with_width_multiplier(30), Theme.scale_with_height_multiplier(30)), (40, 30))
        Theme.set_theme_path(self.path)
        with mock.patch.object(self.ui.device, "screen_width", return_value=480), \
                mock.patch.object(self.ui.device, "screen_height", return_value=720):
            Theme.set_theme_path(self.path, setup_audio=False)
        self.assertEqual((Theme.get_game_system_select_col_count(), Theme.get_game_system_select_row_count()), (4, 4))

    def test_plain_reads(self):
        self.start(theme={"popupMenuXOffsetPercent": 25, "popupMenuYOffsetPercent": 50, "useTextForLineHeight": False,
                          "showIndexText": False})
        self.assertEqual((Theme.pop_menu_x_offset(), Theme.pop_menu_y_offset()), (0.25, 0.5))
        self.assertEqual((Theme.popup_menu_cols(), Theme.popup_menu_rows()), (4, 1))
        self.assertTrue(Theme.pop_menu_add_top_bar_height_to_y_offset())
        self.assertEqual(Theme.get_descriptive_list_text_offset_y(), 15)
        self.assertFalse(Theme.show_index_text())
        self.assertTrue(Theme.include_index_text())
        self.assertEqual((Theme.confirm_text(), Theme.back_text()), ("Okay", "Back"))
        self.assertEqual(Theme.get_main_menu_option_ordering()[0], "Recent")
        self.assertIs(Theme.get_view_type_for_app_menu(), ViewType.ICON_AND_DESC)
        self.assertEqual(Theme.get_theme_path(), self.path)

    def test_the_grid_image_offset_makes_room_for_text(self):
        self.start(theme={"gridMultiRowImageYOffset": 5})
        self.assertEqual((Theme.get_grid_multi_row_img_y_offset(0), Theme.get_grid_multi_row_img_y_offset(30)), (-20, -25))

    def test_the_top_bottom_image_height_is_a_share_of_the_screen(self):
        self.start(theme={"imgPercentTopBottomView": 50})
        self.assertEqual(Theme.get_img_height_for_top_bottom_view(), Display.get_usable_screen_height() // 2)

    def test_kid_mode_picks_games_from_a_carousel(self):
        self.start()
        self.assertIs(Theme.get_game_selection_view_type(), ViewType.TEXT_AND_IMAGE)
        with mock.patch.object(self.ui.config, "kid_mode_enabled", return_value=True):
            self.assertIs(Theme.get_game_selection_view_type(), ViewType.CAROUSEL)

    def test_an_unknown_view_type_is_the_default(self):
        self.start(theme={"mainMenuViewType": "SPIRAL", "gameSwitcherResizeType": "STRETCH"})
        self.assertIs(Theme.get_view_type_for_main_menu(), ViewType.GRID)
        self.assertIs(Theme.get_resize_type_for_game_switcher(), ResizeType.FIT)

    def test_screensaver_settings(self):
        self.start(theme={"screensaver": {}})
        self.assertEqual([w["type"] for w in Theme.get_screensaver_widgets()], ["clock", "date", "battery"])
        self.assertEqual((Theme.get_screensaver_bg_color(), Theme.get_screensaver_bg_image(),
                          Theme.get_screensaver_overlay_opacity(), Theme.get_screensaver_overlay_color(),
                          Theme.get_screensaver_blur(), Theme.get_screensaver_timeout_sec(),
                          Theme.get_screensaver_boxart_interval_sec(), Theme.get_screensaver_low_power(),
                          Theme.get_screensaver_dim_backlight()),
                         ("#000000", "", 0.3, "#000000", 0, 60, 15, True, True))
        Theme._data["screensaver"] = {"boxartIntervalSec": 0, "bgImage": "x.png"}
        self.assertEqual((Theme.get_screensaver_boxart_interval_sec(), Theme.get_screensaver_bg_image()), (1, "x.png"))


class BottomBarModeTest(ThemeTestCase):
    def test_older_and_newer_values(self):
        self.start()
        for value, hint, expected in ((False, None, "Off"), (True, None, "On"), ("contextual", None, "Contextual"),
                                      ("OFF", None, "Off"), (True, {"contextbuttons": True}, "Contextual"),
                                      ("rubbish", {"contextbuttons": "yes"}, "On")):
            with self.subTest(value=value, hint=hint):
                Theme._data.update(showBottomBarButtons=value, hint=hint)
                self.assertEqual(Theme.bottom_bar_buttons_mode(), expected)
                self.assertEqual(Theme.show_bottom_bar_buttons(), expected != "Off")
                self.assertEqual(Theme.context_buttons_enabled(), expected == "Contextual")

    def test_context_icons(self):
        self.start()
        self.assertEqual(os.path.basename(Theme.context_icon(ControllerInput.A)), "context-a.png")
        self.assertIsNone(Theme.context_icon("volume"))
        Theme._data["showBottomBarButtons"] = "On"
        self.assertIsNone(Theme.context_icon(ControllerInput.A))


class AssetTest(ThemeTestCase):
    def name(self, path):
        return path and os.path.basename(path)

    def test_every_icon_the_shipped_theme_has(self):
        self.start()
        expected = {
            Theme.favorite: "ic-favorite-n", Theme.favorite_selected: "ic-favorite-f", Theme.recent: "ic-recent-n",
            Theme.recent_selected: "ic-recent-f", Theme.collection: "ic-collection-n",
            Theme.collection_selected: "ic-collection-f", Theme.game: "ic-game-n", Theme.game_selected: "ic-game-f",
            Theme.app: "ic-app-n", Theme.app_selected: "ic-app-f", Theme.settings: "ic-setting-n",
            Theme.settings_selected: "ic-setting-f", Theme.get_title_bar_bg: "bg-title",
            Theme.confirm_icon: "icon-A-54", Theme.back_icon: "icon-B-54", Theme.start_icon: "icon-START",
            Theme.favorite_icon: "ic-favorite-mark", Theme.cheevos_icon: "ic-cheevos-mark",
            Theme.get_list_large_selected_bg: "bg-list-l", Theme.get_list_small_selected_bg: "bg-list-s",
            Theme.menu_popup_bg_large: "bg-pop-menu-4", Theme.keyboard_bg: "bg-grid-s",
            Theme.keyboard_entry_bg: "bg-keyboard-entry", Theme.key_bg: "bg-btn-01-n",
            Theme.key_selected_bg: "bg-btn-01-f", Theme.get_popup_menu_selected_bg: "bg-list-s2",
            Theme.get_missing_image_path: "missing_image", Theme.get_grid_game_selected_bg: "grid-game-selected",
        }
        for getter, name in expected.items():
            with self.subTest(name=name):
                self.assertEqual(self.name(getter()), name + ".png")

    def test_qoi_wins_over_png(self):
        self.start()
        self.add_image("ic-app-n.qoi")
        self.assertEqual(self.name(Theme.app()), "ic-app-n.qoi")

    def test_a_missing_file_is_only_looked_for_once_unless_told(self):
        self.start()
        self.assertIsNone(Theme._asset("new.qoi", cache_missing=False))
        path = self.add_image("new.png")
        self.assertEqual(Theme._asset("new.qoi"), path)
        self.assertIsNone(Theme._asset("later.qoi"))
        self.add_image("later.png")
        self.assertIsNone(Theme._asset("later.qoi"))

    def test_battery(self):
        self.start()
        on, off = ChargeStatus.CHARGING, ChargeStatus.DISCONNECTED
        for charging, percent, expected in ((on, 98, "100"), (on, 97, "75"), (on, 74, "50"), (on, 25, "25"), (on, 24, "0")):
            self.assertEqual(self.name(Theme.get_battery_icon(charging, percent)), f"ic-power-charge-{expected}%.png")
        for percent, expected in ((81, "power-full-icon"), (80, "power-80%-icon"), (50, "power-50%-icon"),
                                  (20, "power-20%-icon"), (9, "power-0%-icon")):
            self.assertEqual(self.name(Theme.get_battery_icon(off, percent)), expected + ".png")

    def test_wifi_bluetooth_and_volume(self):
        self.start()
        for status, expected in ((WifiStatus.OFF, "locked"), (WifiStatus.BAD, "signal-01"), (WifiStatus.OKAY, "signal-02"),
                                 (WifiStatus.GOOD, "signal-03"), (WifiStatus.GREAT, "signal-04"), (None, "locked")):
            self.assertEqual(self.name(Theme.get_wifi_icon(status)), f"icon-wifi-{expected}.png")
        self.assertEqual([self.name(Theme.get_bluetooth_icon(s)) for s in ("audio", "gamepad", "on", "off")],
                         ["icon-bluetooth-headphone.png", "icon-bluetooth-gamepad.png", "icon-bluetooth-default.png", None])
        self.assertEqual([self.name(Theme.get_volume_indicator(v)) for v in (0, 7, 20)],
                         ["icon-volume-00.png", "icon-volume-07.png", "icon-volume-20.png"])

    def test_backgrounds(self):
        self.start()
        self.assertEqual(self.name(Theme.background()), "background.png")
        self.assertIsNone(Theme.background("Games"))
        folder = self.ui.theme_dir / "bg"
        folder.mkdir()
        self.addCleanup(shutil.rmtree, folder)
        shutil.copy(self.ui.theme_dir / "skin" / "background.png", folder / "apps.png")
        self.assertEqual(Theme.background("Apps"), str(folder / "apps.png"))

    def test_grid_backgrounds(self):
        self.start()
        self.assertEqual(self.name(Theme.get_grid_bg(2, 2)), "bg-game-item-f.png")
        self.assertEqual(self.name(Theme.get_grid_bg_unselected(2, 2)), "bg-game-item-n.png")
        self.assertIsNone(Theme.get_grid_bg_unselected(1, 2))
        self.add_image("bg-game-item-single-f.png")
        Theme._asset_cache.clear()
        self.assertEqual(self.name(Theme.get_grid_bg(1, 2)), "bg-game-item-single-f.png")
        with mock.patch.object(Theme, "_grid_single_row_selected_bg", return_value=None):
            self.assertIsNone(Theme.get_grid_bg(1, 2))
            self.assertEqual(self.name(Theme.get_grid_bg(1, 2, True)), "bg-game-item-f.png")

    def test_missing_parts_are_made_from_others(self):
        self.start()
        for getter, name, expected in ((Theme.menu_popup_bg_large, "bg-pop-menu-4.png", (320, 240, False, None)),
                                       (Theme.get_popup_menu_selected_bg, "bg-list-s2.png", (320, 60, False, None))):
            with self.subTest(name=name):
                self.without_image(name)
                self.assertEqual(self.name(getter()), name)
                self.assertEqual(self.images.resized[name], expected)

    def test_a_missing_key_highlight_contrasts_with_its_text(self):
        self.start()
        self.without_image("bg-btn-01-f.png")
        Theme.key_selected_bg()
        Theme.key_selected_bg()
        self.assertEqual(self.images.solid, [(0, 0, 0)])  # light text; made once even though that failed
        Theme._generated_assets.clear()
        Theme._data["grid"]["selectedcolor"] = "#101010"
        Theme.create_key_selected_bg()
        self.assertEqual(self.images.solid[-1], (255, 255, 255))

    def test_retroarch_backgrounds_are_made_once(self):
        self.start()
        self.without_image("menu-6line-bg.png")
        self.without_image("list-item-select-bg-short.png")
        Theme.check_and_create_ra_assets()
        self.assertEqual(self.images.resized, {"menu-6line-bg.png": (320, 420, False, 0.75),
                                               "list-item-select-bg-short.png": (320, 60, False, 1.0)})
        self.images.resized.clear()
        Theme.check_and_create_ra_assets()
        self.assertEqual(self.images.resized, {})

    def test_the_shutdown_image_falls_back_to_the_config(self):
        self.start(config={"shutdownImage": "/fallback.png"})
        self.assertEqual(Theme.get_shutdown_image(), PyUiConfig.get_shutdown_image())
        self.add_image("shutdown.png")
        Theme._asset_cache.clear()
        self.assertEqual(self.name(Theme.get_shutdown_image()), "shutdown.png")

    def test_stock_assets(self):
        self.start()
        self.assertEqual(self.name(Theme._stock_asset("ic-cheevos-mark.png")), "ic-cheevos-mark.png")
        self.assertIsNone(Theme._stock_asset("nothing.png"))

    def test_system_and_app_icons(self):
        self.start()
        icons = self.ui.theme_dir / "icons"
        for folder in ("", "sel", "app"):
            (icons / folder).mkdir(exist_ok=True)
            path = icons / folder / "test-thing.png"
            shutil.copy(self.ui.theme_dir / "skin" / "icon-folder.png", path)
            self.addCleanup(path.unlink)
        self.assertEqual(Theme.get_system_icon("test-thing"), str(icons / "test-thing.png"))
        self.assertEqual(Theme.get_system_icon_selected("test-thing"), str(icons / "sel" / "test-thing.png"))
        self.assertEqual(Theme.get_app_icon("test-thing.sh"), str(icons / "app" / "test-thing.png"))
        self.assertEqual(Theme.get_cfw_default_icon("test-thing.qoi"), str(icons / "app" / "test-thing.png"))
        self.assertEqual(Theme.get_cfw_default_icon("test-thing.png"), str(icons / "app" / "test-thing.png"))
        self.assertIsNone(Theme.get_cfw_default_icon("nothing.qoi"))
        self.assertIsNone(Theme.get_default_system_icon())
        with mock.patch.object(PyUiConfig, "get", return_value=None):
            self.assertIsNone(Theme.get_cfw_default_icon("test-thing.png"))

    def test_a_daijisho_theme_names_its_own_icons(self):
        self.start()
        index = mock.Mock()
        index.get_file_name_for_system.side_effect = lambda system: f"{system}.jpg"
        index.get_default_filename.return_value = "default.jpg"
        with mock.patch.object(Theme, "_daijisho_theme_index", index):
            self.assertEqual((Theme.get_system_icon("GBA"), Theme.get_system_icon_selected("GBA"),
                              Theme.get_default_system_icon()), ("GBA.jpg", "GBA.jpg", "default.jpg"))

    def test_images_beside_an_image(self):
        self.start()
        folder = self.ui.root / "art"
        (folder / "bg").mkdir(parents=True)
        for path in (folder / "a.png", folder / "bg" / "a.png"):
            path.write_text("")
        self.assertEqual(Theme.get_bg_for_img(str(folder / "a.png")), str(folder / "bg" / "a.png"))
        self.assertIsNone(Theme.get_overlay_for_img(str(folder / "a.png")))
        self.assertIsNone(Theme.get_bg_for_img(str(folder / "missing.png")))
        self.assertIsNone(Theme.get_bg_for_img(None))

    def test_a_file_for_the_screen_size_wins(self):
        self.start()
        sized = self.ui.root / "Sized"
        for name in ("skin", "skin_640x480"):
            (sized / name).mkdir(parents=True)
        TestSupport.write_json(sized / "config.json", {"description": "any"})
        TestSupport.write_json(sized / "config_640x480.json", {"description": "sized"})
        Theme.set_theme_path(str(sized), 640, 480)
        self.assertEqual((Theme._data["description"], Theme._skin_folder), ("sized", "skin_640x480"))
        Theme.set_theme_path(str(sized), 720, 480)
        self.assertEqual((Theme._data["description"], Theme._skin_folder), ("any", "skin"))
        Theme.load_defaults_so_user_can_see_at_least(str(sized))
        self.assertEqual((Theme._data["description"], Theme._skin_folder), ("any", "skin"))

    def test_an_unreadable_theme_is_dropped_from_the_settings(self):
        self.start()
        broken = self.ui.root / "Broken"
        broken.mkdir()
        (broken / "config.json").write_text("{")
        with mock.patch.object(self.ui.config, "delete_theme_entry") as delete, \
                mock.patch.object(self.ui.device, "get_system_config", return_value=self.ui.config), \
                self.assertRaises(ValueError):
            Theme.set_theme_path(str(broken))
        delete.assert_called_once_with()

    def test_an_unreadable_daijisho_index_is_ignored(self):
        self.start()
        theme = self.ui.root / "Daijisho"
        TestSupport.write_json(theme / "config.json", {})
        (theme / "icons").mkdir()
        (theme / "icons" / "index.json").write_text("{")
        Theme.set_theme_path(str(theme))
        self.assertIsNone(Theme._daijisho_theme_index)


class ColourAndFontTest(ThemeTestCase):
    DATA = {"title": {"color": "#010000"}, "batteryPercentage": {"color": "#020000"},
            "grid": {"color": "#030000", "selectedcolor": "#040000", "font": "nunwen.ttf", "size": 11},
            "list": {"color": "#050000", "selectedcolor": "#060000", "font": "nunwen.ttf", "size": 12},
            "currentpage": {"color": "#070000"}, "total": {"color": "#080000"}, "hint": {"color": "#090000"},
            "shadowed": {"font": "nunwen.ttf", "shadowedFontColor": "#0A0000", "shadowedFontBackdropColor": "#0B0000",
                         "shadowedFontSmallColor": "#0C0000", "shadowedFontBackdropSmallColor": "#0D0000",
                         "shadowedFontSize": 31, "shadowedFontBackdropSize": 32, "shadowedFontSmallSize": 33,
                         "shadowedFontBackdropSmallSize": 34}}

    def test_colours(self):
        self.start(theme=self.DATA)
        P = FontPurpose
        expected = {P.TOP_BAR_TEXT: 1, P.BATTERY_PERCENT: 2, P.ON_SCREEN_KEYBOARD: 3, P.BOTTOM_BAR_HINT: 9,
                    P.GRID_ONE_ROW: 3, P.GRID_MULTI_ROW: 3, P.LIST: 5, P.DESCRIPTIVE_LIST_TITLE: 5,
                    P.DESCRIPTIVE_LIST_DESCRIPTION: 5, P.MESSAGE: 3, P.LIST_INDEX: 7, P.LIST_TOTAL: 8, P.SHADOWED: 10,
                    P.SHADOWED_BACKDROP: 11, P.SHADOWED_SMALL: 12, P.SHADOWED_BACKDROP_SMALL: 13}
        self.assertEqual({purpose: Theme.text_color(purpose)[0] for purpose in P}, expected)

    def test_selected_colours(self):
        self.start(theme=self.DATA)
        P = FontPurpose
        expected = {P.TOP_BAR_TEXT: 4, P.BATTERY_PERCENT: 4, P.ON_SCREEN_KEYBOARD: 4, P.BOTTOM_BAR_HINT: 4,
                    P.GRID_ONE_ROW: 4, P.GRID_MULTI_ROW: 4, P.LIST: 6, P.DESCRIPTIVE_LIST_TITLE: 6,
                    P.DESCRIPTIVE_LIST_DESCRIPTION: 6, P.MESSAGE: 4, P.LIST_INDEX: 7, P.LIST_TOTAL: 8, P.SHADOWED: 10,
                    P.SHADOWED_BACKDROP: 11, P.SHADOWED_SMALL: 12, P.SHADOWED_BACKDROP_SMALL: 13}
        for purpose, red in expected.items():
            with self.subTest(purpose=purpose):
                self.assertEqual(Theme.text_color_selected(purpose), (red, 0, 0))

    def test_colours_a_theme_leaves_out(self):
        self.start(theme=self.DATA)
        for key in ("title", "batteryPercentage", "hint", "shadowed"):
            Theme._data.pop(key)
        Theme._data["list"] = {}
        P = FontPurpose
        self.assertEqual([Theme.text_color(p)[0] for p in (P.TOP_BAR_TEXT, P.BATTERY_PERCENT, P.BOTTOM_BAR_HINT, P.LIST)],
                         [4, 4, 3, 3])
        self.assertEqual([Theme.text_color(p) for p in (P.SHADOWED, P.SHADOWED_BACKDROP, P.SHADOWED_SMALL,
                                                        P.SHADOWED_BACKDROP_SMALL)],
                         [(255,) * 3, (0,) * 3, (255,) * 3, (0,) * 3])
        self.assertEqual(Theme.text_color_selected(P.LIST), (4, 0, 0))
        self.assertEqual(Theme.text_color_selected(P.SHADOWED), (255,) * 3)
        Theme._data.pop("grid")
        self.assertEqual(Theme.text_color(P.MESSAGE), (128,) * 3)

    def test_hex(self):
        self.assertEqual(Theme.hex_to_color("#0102fF"), (1, 2, 255))
        with self.assertRaises(ValueError):
            Theme.hex_to_color("#FFF")

    def test_font_sizes(self):
        self.start(theme=self.DATA)
        Theme._data.pop("hint")
        P = FontPurpose
        listed = {P.TOP_BAR_TEXT, P.BATTERY_PERCENT, P.ON_SCREEN_KEYBOARD, P.BOTTOM_BAR_HINT, P.LIST,
                  P.DESCRIPTIVE_LIST_TITLE, P.MESSAGE, P.LIST_INDEX, P.LIST_TOTAL}
        gridded = {P.GRID_ONE_ROW, P.GRID_MULTI_ROW, P.DESCRIPTIVE_LIST_DESCRIPTION}
        self.assertEqual({p for p in P if Theme.get_font_size(p) == 12}, listed)
        self.assertEqual({p for p in P if Theme.get_font_size(p) == 11}, gridded)
        self.assertEqual([Theme.get_font_size(p) for p in (P.SHADOWED, P.SHADOWED_BACKDROP, P.SHADOWED_SMALL,
                                                           P.SHADOWED_BACKDROP_SMALL)], [31, 32, 33, 34])
        Theme._data.pop("shadowed")
        self.assertEqual([Theme.get_font_size(p) for p in (P.SHADOWED, P.SHADOWED_BACKDROP, P.SHADOWED_SMALL,
                                                           P.SHADOWED_BACKDROP_SMALL)], [40, 40, 26, 26])
        Theme._data.pop("list")
        self.assertEqual(Theme.get_font_size(P.LIST), 20)

    def test_set_font_sizes(self):
        self.start(theme=self.DATA)
        for purpose in FontPurpose:
            if purpose is FontPurpose.ON_SCREEN_KEYBOARD:  # always the list's size
                continue
            with self.subTest(purpose=purpose):
                Theme.set_font_size(purpose, 50 + purpose.value)
                Theme.set_theme_path(self.path, setup_audio=False)
                self.assertEqual(Theme.get_font_size(purpose), 50 + purpose.value)
        size = Theme.get_font_size(FontPurpose.ON_SCREEN_KEYBOARD)
        Theme.set_font_size(FontPurpose.ON_SCREEN_KEYBOARD, 99)
        self.assertEqual(Theme.get_font_size(FontPurpose.ON_SCREEN_KEYBOARD), size)

    def test_fonts(self):
        self.start(theme=self.DATA)
        for purpose in FontPurpose:
            self.assertEqual(os.path.basename(Theme.get_font(purpose)), "nunwen.ttf")
        Theme._data["list"]["font"] = "missing.ttf"
        self.assertEqual(Theme.get_font(FontPurpose.LIST), Theme.get_fallback_font())
        Theme._data.pop("list")
        self.assertEqual(Theme.get_font(FontPurpose.LIST), Theme.get_fallback_font())

    def test_a_language_may_need_its_own_font(self):
        self.start()
        with mock.patch("themes.theme.Language.get_font_for_purpose", return_value="cjk.ttf"):
            self.assertEqual((Theme.get_font(FontPurpose.LIST), Theme.get_fallback_font()), ("cjk.ttf", "cjk.ttf"))


class SoundTest(ThemeTestCase):
    def sounds(self, *names):
        folder = self.ui.theme_dir / "sound"
        folder.mkdir()
        self.addCleanup(shutil.rmtree, folder)
        for name in names:
            (folder / name).write_text("x")

    def test_button_press(self):
        self.start()
        self.sounds("change.wav")
        Theme._button_press_wav = None
        with mock.patch.object(self.ui.config, "play_button_press_sound", return_value=True):
            Theme.button_press_sounds_changed()
        Theme.controller_button_pressed(ControllerInput.A)
        self.assertEqual(self.ui.device.audio.calls[-2:], [("load", "change.wav"), ("play", "change.wav")])
        with mock.patch.object(self.ui.config, "play_button_press_sound", return_value=False):
            Theme.button_press_sounds_changed()
        self.ui.device.audio.calls.clear()
        Theme.controller_button_pressed(ControllerInput.A)
        self.assertEqual(self.ui.device.audio.calls, [])

    def test_background_music(self):
        self.start()
        self.sounds("bgm.mp3")
        audio = self.ui.device.audio
        with mock.patch.object(self.ui.config, "play_bgm", return_value=True), \
                mock.patch.object(self.ui.config, "bgm_volume", return_value=7):
            audio.calls.clear()
            Theme.bgm_setting_changed()
            self.assertEqual(audio.calls, [("stop",), ("volume", 7), ("loop_mp3", "bgm.mp3")])
            (self.ui.theme_dir / "sound" / "bgm.wav").write_text("x")
            Theme.init_audio()
            self.assertEqual(audio.calls[-1], ("loop_wav", "bgm.wav"))
        with mock.patch.object(self.ui.config, "play_bgm", return_value=False):
            audio.calls.clear()
            Theme.bgm_setting_changed()
        self.assertEqual(audio.calls, [("stop",)])


class ThemeResetTest(ThemeTestCase):
    def setUp(self):
        self.start()
        self.theme = self.ui.root / "Reset"
        TestSupport.write_json(self.theme / "config.json", {"FontSize": 10, "color": "#111111"})
        self.load()
        self.addCleanup(Theme.set_theme_path, self.path, 640, 480, setup_audio=False)

    def load(self, width=640, height=480):
        Theme.set_theme_path(str(self.theme), width, height, setup_audio=False)

    def kept(self):
        return ThemeReset(Theme._loaded_file_path)

    def change(self, value):
        """A change made in Theme Settings, which keeps the original when it opens."""
        self.kept().keep_original()
        Theme._data["FontSize"] = value
        Theme.save_changes()

    def config(self, name="config.json"):
        return json.loads((self.theme / name).read_text(encoding="utf-8"))

    def test_back_to_the_original(self):
        self.assertFalse(self.kept().reset(str(self.theme)))
        shipped = (self.theme / "config.json").read_bytes()
        for _ in range(2):
            self.change(11)
            self.change(12)
            self.assertTrue(self.kept().reset(str(self.theme)))
            self.assertEqual((self.theme / "config.json").read_bytes(), shipped)
            self.load()

    def test_back_to_the_saved_default(self):
        self.change(11)
        self.kept().save_default()
        self.change(12)
        self.assertTrue(self.kept().reset(str(self.theme)))
        self.assertEqual(self.config()["FontSize"], 11)
        self.assertEqual(self.config("config.json.orig")["FontSize"], 10)

    def test_a_damaged_default_falls_back_to_the_original(self):
        self.change(11)
        (self.theme / "config.json.default").write_text("{")
        self.assertTrue(self.kept().reset(str(self.theme)))
        self.assertEqual(self.config()["FontSize"], 10)

    def test_a_scaled_config_has_its_own_original(self):
        TestSupport.write_json(self.theme / "config_720x720.json", {"FontSize": 15})
        self.load(720, 720)
        self.change(16)
        self.assertTrue(self.kept().reset(str(self.theme)))
        self.assertEqual([self.config("config_720x720.json")["FontSize"], self.config()["FontSize"]], [15, 10])

    def test_an_empty_original_has_the_config_scaled_again(self):
        TestSupport.write_json(self.theme / "config_720x720.json", {"FontSize": 16})
        (self.theme / "config_720x720.json.orig").write_text("")
        self.load(720, 720)
        self.assertTrue(self.kept().reset(str(self.theme)))
        self.assertEqual([path.name for path in self.theme.iterdir()], ["config.json"])
        self.load()
        (self.theme / "config.json.orig").write_text("")
        self.assertFalse(self.kept().reset(str(self.theme)))
        self.assertTrue((self.theme / "config.json").exists())

    def test_settings_can_be_changed_when_the_original_cannot_be_kept(self):
        with mock.patch("themes.theme_reset.shutil.copyfile", side_effect=OSError("full")), \
                self.assertLogs("pyui-tests", "ERROR"):
            self.change(11)
        self.assertEqual(self.config()["FontSize"], 11)

    def test_theme_options(self):
        TestSupport.write_json(self.theme / "options" / "manifest.json", {
            "formatVersion": 1, "variants": {"default": "a", "list": [{"id": "a"}, {"id": "b"}]},
            "colors": {"roles": [{"id": "text"}], "configKeys": {"color": "text"}}})
        TestSupport.write_json(self.theme / "options" / "variants" / "b" / "config.json", {"FontSize": 20, "color": "#111111"})
        manifest = ThemeOptions.load_manifest(str(self.theme))
        self.change(11)
        self.kept().save_default()
        # Colors chosen later are kept by a reset
        ThemeOptions.write_selected(str(self.theme), manifest, {"variant": "a", "colors": {"text": "#222222"}})
        ThemeOptions.apply(str(self.theme))
        self.assertTrue(self.kept().reset(str(self.theme)))
        self.assertEqual([self.config()["FontSize"], self.config()["color"]], [11, "#222222"])
        # A variant with its own config replaces the theme's settings, and these with them
        ThemeOptions.write_selected(str(self.theme), manifest, {"variant": "b", "colors": {"text": "#222222"}})
        ThemeOptions.apply(str(self.theme))
        self.assertEqual(sorted(path.name for path in self.theme.iterdir()), ["config.json", "options"])
        self.assertFalse(self.kept().reset(str(self.theme)))


class ConvertThemeTest(ThemeTestCase):
    def theme(self, *folders, options=False):
        path = self.ui.root / "Other"
        for folder in ("skin", *folders):
            (path / folder).mkdir(parents=True, exist_ok=True)
        TestSupport.write_json(path / "config.json", {"FontSize": 10})
        if options:
            TestSupport.write_json(path / "options" / "manifest.json", {"formatVersion": 1})
        return path

    def test_patching_a_theme_restarts_pyui(self):
        self.start()
        path = self.theme()

        def patch_theme(path, width, height, images_only=False):
            TestSupport.write_json(Path(path) / f"config_{width}x{height}.json", {})
            return True
        with mock.patch.object(ThemePatcher, "patch_theme", side_effect=patch_theme) as patched, \
                self.assertRaises(SystemExit):
            Theme.convert_theme_if_needed(str(path), 720, 720)
        patched.assert_called_once()
        with mock.patch.object(ThemePatcher, "patch_theme") as patched:
            Theme.convert_theme_if_needed(str(path), 720, 720)
        patched.assert_not_called()

    def test_a_theme_that_already_fits_starts(self):
        self.start()
        with mock.patch.object(ThemePatcher, "patch_theme", return_value=True):
            Theme.convert_theme_if_needed(str(self.theme()), 640, 480)

    def test_only_the_resized_images_an_apply_removed_are_remade(self):
        self.start()
        path = self.theme(options=True)
        TestSupport.write_json(path / "config_720x720.json", {})

        def patch_theme(path, width, height, images_only=False):
            (Path(path) / f"skin_{width}x{height}").mkdir()
            return images_only
        with mock.patch.object(ThemePatcher, "patch_theme", side_effect=patch_theme), self.assertRaises(SystemExit):
            Theme.convert_theme_if_needed(str(path), 720, 720)

    def test_sizes_a_theme_ships_are_left_alone(self):
        self.start()
        path = self.theme("options/variants/dark/skin_720x720", options=True)
        TestSupport.write_json(path / "config_720x720.json", {})
        self.assertFalse(Theme._needs_image_rescale(str(path), 720, 720))
        self.assertTrue(Theme._needs_image_rescale(str(path), 720, 480))

    def test_theme_options_are_applied_first(self):
        self.start()
        path = self.theme(options=True)
        target = "menus.settings.theme.theme_options_apply.ThemeOptionsApply.apply_with_progress"
        with mock.patch(target, return_value=True), self.assertRaises(SystemExit):
            Theme.convert_theme_if_needed(str(path), 640, 480, apply_options=True)
        with mock.patch(target, side_effect=OSError("full")), mock.patch.object(ThemePatcher, "patch_theme") as patched:
            patched.return_value = False
            Theme.convert_theme_if_needed(str(path), 640, 480, apply_options=True)
        patched.assert_called_once()


class ThemePatcherTest(ThemeTestCase):
    def setUp(self):
        self.start()
        self.theme = self.ui.root / "Other"
        for name in ("skin/background.png", "skin/bg-title.png", "skin/side.png", "skin/icon.png",
                     "skin/app_loading_01.png", "icons/gba.png", "icons/app/a.png"):
            path = self.theme / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(self.ui.theme_dir / "skin" / "background.png", path)
        self.images.size = {"background.png": (640, 480), "bg-title.png": (640, 40), "side.png": (20, 480),
                            "icon.png": (30, 30), "app_loading_01.png": (100, 100), "gba.png": (640, 480),
                            "a.png": (60, 60)}
        TestSupport.write_json(self.theme / "config.json", {
            "list": {"size": 24}, "gameSelectColCount": 4, "gameSelectRowCount": 2, "recentsEnabled": False,
            "gameSelectImgWidth": 100, "mainMenuTitle": "T", "tall": [{"fontSize": 10}], "screensaver": {"fontSize": 9}})

    def config(self, size):
        return json.loads((self.theme / f"config_{size}.json").read_text())

    def test_a_wider_screen(self):
        self.assertTrue(ThemePatcher.patch_theme(str(self.theme), 1280, 720))
        self.assertEqual(self.images.resized, {
            "background.png": (1280, 720, False, None), "bg-title.png": (1280, 60, False, None),
            "side.png": (30, 720, False, None), "icon.png": (45, 45, True, None),
            "app_loading_01.png": (720, 720, False, None), "gba.png": (960, 720, True, None),
            "a.png": (90, 90, True, None)})
        self.assertTrue((self.theme / "icons_1280x720" / "app" / "a.png").exists())
        self.assertEqual(self.config("1280x720"), {
            "list": {"size": 36}, "gameSelectColCount": 5, "gameSelectRowCount": 2, "recentsEnabled": True,
            "gameSelectImgWidth": 150, "mainMenuTitle": "T", "tall": [{"fontSize": 15}], "screensaver": {"fontSize": 9}})

    def test_a_taller_screen_gets_rows(self):
        ThemePatcher.patch_theme(str(self.theme), 720, 720)
        self.assertEqual([self.config("720x720")[key] for key in ("gameSelectColCount", "gameSelectRowCount",
                                                                  "recentsEnabled")], [4, 2, False])
        self.assertEqual(self.config("720x720")["list"], {"size": 27})

    def test_images_only(self):
        ThemePatcher.patch_theme(str(self.theme), 720, 720, images_only=True)
        self.assertTrue((self.theme / "skin_720x720").is_dir())
        self.assertFalse((self.theme / "config_720x720.json").exists())

    def test_a_theme_made_for_the_screen_is_left(self):
        self.assertTrue(ThemePatcher.patch_theme(str(self.theme), 640, 480))
        self.assertFalse((self.theme / "skin_640x480").exists())

    def test_an_image_that_cannot_be_resized_is_copied(self):
        source, target = self.theme / "skin" / "icon.png", self.theme / "out.png"
        with mock.patch.object(self.images, "resize_image", side_effect=OSError("no")):
            DefaultThemePatcher.scale_image(str(source), str(target), 2, 640, 480, 1280, 960)
        self.assertEqual(target.read_bytes(), source.read_bytes())

    def test_failures_are_reported(self):
        with mock.patch.object(DefaultThemePatcher, "scale_theme", side_effect=OSError("full")), \
                self.assertLogs("pyui-tests", "ERROR"):
            self.assertFalse(ThemePatcher.patch_theme(str(self.theme), 720, 720))
        (self.theme / "config.json").write_text("{")
        with self.assertLogs("pyui-tests", "ERROR"):
            ThemePatcher.patch_theme(str(self.theme), 720, 720)

    def test_loading_frames_may_have_other_names(self):
        TestSupport.write_json(self.theme / "config.json", {"loadingScreens": {
            "loadingPrefix": "spin", "screens": {"a": {"loadingPrefix": "turn"}, "b": 1}}})
        self.assertEqual(DefaultThemePatcher.loading_frame_prefixes(str(self.theme), 1, 1), ("app_loading", "spin", "turn"))
        (self.theme / "config.json").write_text("{")
        self.assertEqual(DefaultThemePatcher.loading_frame_prefixes(str(self.theme), 1, 1), ("app_loading",))

    def test_qoi(self):
        self.assertFalse(DefaultThemePatcher.contains_qoi(str(self.theme)))
        self.assertTrue(DefaultThemePatcher.convert_to_qoi(str(self.theme)))
        self.assertEqual(len(self.images.converted), 7)
        (self.theme / "icons" / "app" / "b.QOI").write_text("")
        self.assertTrue(DefaultThemePatcher.contains_qoi(str(self.theme)))
        self.assertFalse(DefaultThemePatcher.convert_to_qoi(str(self.theme)))


if __name__ == "__main__":
    unittest.main()
