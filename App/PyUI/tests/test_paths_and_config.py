"""Where PyUI finds the CFW's commands and files, and the ROM, emulator and app folders."""
import contextlib
import inspect
import io
import json
import os
import re
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

import mainui
from apps.miyoo.miyoo_app_config import MiyooAppConfig
from apps.miyoo.miyoo_app_finder import MiyooAppFinder
from apps.muos.muos_app_config import MuosAppConfig
from apps.pyui_app import PyUiAppConfig
from controller.controller_inputs import ControllerInput
from devices.miyoo.device_user_config import DeviceUserConfig
from games.utils.device_specific.miyoo_trim_game_system_utils import MiyooTrimGameSystemUtils
from games.utils.device_specific.muos_game_system_utils import MuosGameSystemUtils
from menus.games.file_based_game_system_config import FileBasedGameSystemConfig
from menus.settings import time_settings_menu
from menus.settings.time_settings_menu import TimeSettingsMenu
from utils.py_ui_config import PyUiConfig
from utils.scrapers.boxart_library import BoxArtLibrary


class TimeSyncTest(unittest.TestCase):
    """Turning on network time, or automatic time zones, runs the CFW's time sync at once."""

    def setUp(self):
        TestSupport.use_pyui_config(self, {"syncTimeCmd": "sync-time --now"})
        self.menu = object.__new__(TimeSettingsMenu)
        self.popen = mock.patch.object(time_settings_menu.subprocess, "Popen").start()
        self.addCleanup(mock.patch.stopall)

    def expected_sync_command(self):
        return ["sync-time", "--now"]

    def test_enabling_network_time_runs_the_sync(self):
        with mock.patch.object(time_settings_menu.UserConfig, "sync_time_via_network", return_value=False), \
                mock.patch.object(time_settings_menu.UserConfig, "set_sync_time_via_network") as set_sync:
            self.menu.change_sync_time_via_network_setting(ControllerInput.A)
        set_sync.assert_called_once_with(True)
        self.assertEqual(self.popen.call_args[0][0], self.expected_sync_command())

    def test_disabling_network_time_runs_nothing(self):
        with mock.patch.object(time_settings_menu.UserConfig, "sync_time_via_network", return_value=True), \
                mock.patch.object(time_settings_menu.UserConfig, "set_sync_time_via_network"):
            self.menu.change_sync_time_via_network_setting(ControllerInput.A)
            self.menu.change_sync_time_via_network_setting(ControllerInput.B)
        self.popen.assert_not_called()

    def test_automatic_time_zone_runs_the_sync(self):
        config = mock.Mock(**{"get_timezone_mode.return_value": "manual"})
        TestSupport.use_device(self, mock.Mock(**{"get_system_config.return_value": config}))
        self.menu.change_timezone_mode_setting(ControllerInput.DPAD_RIGHT)
        config.set_timezone_mode.assert_called_once_with("auto")
        self.assertEqual(self.popen.call_args[0][0], self.expected_sync_command())

    def test_without_a_sync_command_nothing_runs(self):
        TestSupport.use_pyui_config(self, {"syncTimeCmd": None})
        with mock.patch.object(time_settings_menu.UserConfig, "sync_time_via_network", return_value=False), \
                mock.patch.object(time_settings_menu.UserConfig, "set_sync_time_via_network"):
            self.menu.change_sync_time_via_network_setting(ControllerInput.A)
        self.popen.assert_not_called()

    def test_a_sync_that_will_not_start_is_logged(self):
        self.popen.side_effect = OSError("missing")
        with mock.patch.object(time_settings_menu.UserConfig, "sync_time_via_network", return_value=False), \
                mock.patch.object(time_settings_menu.UserConfig, "set_sync_time_via_network"), \
                self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.menu.change_sync_time_via_network_setting(ControllerInput.A)


class SharedSystemConfigTest(unittest.TestCase):
    """The card-wide settings file the devices share (the time zone)."""

    def setUp(self):
        self.path = TestSupport.temp_dir(self) / "Saves" / "shared" / "shared-system.json"
        self.use_shared_path(str(self.path))
        # The shared file needs no device file: skip the constructor, which reads one.
        self.config = object.__new__(DeviceUserConfig)

    def use_shared_path(self, path):
        patcher = mock.patch.object(DeviceUserConfig, "SHARED_CONFIG_PATH", path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_write_then_read(self):
        self.config._write_shared({"timezone": "Europe/Paris"})
        self.assertEqual(json.loads(self.path.read_text()), {"timezone": "Europe/Paris"})
        self.assertEqual(self.config._read_shared(), {"timezone": "Europe/Paris"})

    def test_the_path_comes_from_sharedSystemConfig(self):
        other = TestSupport.temp_dir(self) / "card-wide.json"
        self.use_shared_path(None)
        TestSupport.use_pyui_config(self, {"sharedSystemConfig": str(other)})
        self.config._write_shared({"timezone": "UTC"})
        self.assertEqual(json.loads(other.read_text()), {"timezone": "UTC"})
        self.assertFalse(self.path.exists())

    def test_missing_or_broken_file_reads_as_empty(self):
        self.assertEqual(self.config._read_shared(), {})
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{broken")
        self.assertEqual(self.config._read_shared(), {})

    def test_time_zone_is_adopted_from_the_device_file(self):
        config = object.__new__(DeviceUserConfig)
        config.config, config.filepath = {"timezone": "Asia/Tokyo"}, "device.json"
        with mock.patch.object(DeviceUserConfig, "save_config", create=True):
            self.assertEqual(config.get_timezone(), "Asia/Tokyo")
        self.assertEqual(self.config._read_shared().get("timezone"), "Asia/Tokyo")
        self.assertTrue(config.has_timezone())


class GameSystemFoldersTest(unittest.TestCase):
    """The Device supplies the ROM and emulator folders; the game system utilities use them."""

    @staticmethod
    def device(cls=None):
        from devices.device_common import DeviceCommon
        concrete = type("ConcreteDevice", (cls or DeviceCommon,), {})
        concrete.__abstractmethods__ = frozenset()
        return object.__new__(concrete)

    def exists(self, *present):
        return lambda path: path in present

    def test_emulator_folder_is_emu_then_emus(self):
        device = self.device()
        with mock.patch("devices.device_common.os.path.exists", self.exists("/mnt/SDCARD/Emu/")):
            self.assertEqual(device.get_emu_dir(), "/mnt/SDCARD/Emu/")
        with mock.patch("devices.device_common.os.path.exists", self.exists()):
            self.assertEqual(device.get_emu_dir(), "/mnt/SDCARD/Emus/")

    def test_a_systems_emulator_folder(self):
        device = self.device()
        emu_gb = os.path.join("/mnt/SDCARD/Emu/", "GB")
        emus_gb = os.path.join("/mnt/SDCARD/Emus/", "GB")
        with mock.patch("devices.device_common.os.path.exists", self.exists(emu_gb)):
            self.assertEqual(device.get_emu_folder_for("GB"), emu_gb)
        with mock.patch("devices.device_common.os.path.exists", self.exists()):
            self.assertEqual(device.get_emu_folder_for("GB"), emus_gb)

    def test_card_and_second_card_roms(self):
        device = self.device()
        with mock.patch("devices.device_common.os.path.isdir", lambda p: p == "/media/sdcard1/Roms/"), \
                mock.patch("devices.device_common.os.path.exists", self.exists("/mnt/SDCARD/Emu/")):
            utils = device.create_game_system_utils()
        self.assertEqual((utils.roms_paths, utils.emu_path),
                         (["/mnt/SDCARD/Roms/", "/media/sdcard1/Roms/"], "/mnt/SDCARD/Emu/"))
        with mock.patch("devices.device_common.os.path.isdir", lambda p: False), \
                mock.patch("devices.device_common.os.path.exists", self.exists()):
            utils = device.create_game_system_utils()
        self.assertEqual((utils.roms_paths, utils.emu_path), (["/mnt/SDCARD/Roms/"], "/mnt/SDCARD/Emus/"))

    def test_utilities_use_the_folders_given(self):
        utils = MiyooTrimGameSystemUtils(("/a/Roms/", "/b/Roms/"), "/a/Emu/")
        self.assertEqual((utils.roms_paths, utils.emu_path), (["/a/Roms/", "/b/Roms/"], "/a/Emu/"))
        utils = MuosGameSystemUtils(["GB"], "/r/", "/e/")
        self.assertEqual((utils.roms_path, utils.emu_path, utils.muos_systems), ("/r/", "/e/", ["GB"]))

    def test_muos_folders(self):
        from devices.muos.muos_device import MuosDevice
        device = self.device(MuosDevice)
        self.assertEqual(device.get_roms_dir(), "/mnt/union/ROMS/")
        self.assertEqual(device.EMU_DIRS[0], "/mnt/SDCARD/Emu/")

    def test_file_based_config_reads_the_given_folder(self):
        folder = TestSupport.temp_dir(self) / "GB"
        TestSupport.write_json(folder / "config.json", {"label": "Game Boy", "icon": "gb.png"})
        config = FileBasedGameSystemConfig("GB", str(folder))
        self.assertEqual((config.get_emu_folder(), config.get_icon()), (str(folder), "gb.png"))

    def test_file_based_config_asks_the_device_otherwise(self):
        TestSupport.use_device(self, mock.Mock(**{"get_emu_folder_for.return_value": "/card/Emu/GB"}))
        with mock.patch.object(FileBasedGameSystemConfig, "reload_config"):
            self.assertEqual(FileBasedGameSystemConfig("GB").get_emu_folder(), "/card/Emu/GB")
            self.assertEqual(FileBasedGameSystemConfig("GB", "/missing/GB").get_emu_folder(), "/card/Emu/GB")


class BoxArtFoldersTest(unittest.TestCase):
    def use_card_device(self, roms_dir="/mnt/SDCARD/Roms/"):
        device = GameSystemFoldersTest.device()
        device.get_roms_dir = lambda: roms_dir
        return TestSupport.use_device(self, device)

    def roms_dirs(self, roms_dir, secondary_exists):
        self.use_card_device(roms_dir)
        with mock.patch("devices.device_common.os.path.isdir", lambda path: secondary_exists):
            return BoxArtLibrary._get_roms_dirs()

    def test_the_device_lists_its_roms_folders_once(self):
        device = self.use_card_device("/media/sdcard1/Roms/")
        with mock.patch("devices.device_common.os.path.isdir", lambda path: True):
            self.assertEqual(device.get_roms_dirs(), ["/media/sdcard1/Roms/"])

    def test_library_scans_the_device_roms_and_the_second_card(self):
        self.assertEqual(self.roms_dirs("/mnt/SDCARD/Roms/", True), ["/mnt/SDCARD/Roms/", "/media/sdcard1/Roms/"])
        self.assertEqual(self.roms_dirs("/mnt/SDCARD/Roms/", False), ["/mnt/SDCARD/Roms/"])

    def test_library_when_the_device_fails(self):
        TestSupport.use_device(self, mock.Mock(**{"get_roms_dirs.side_effect": RuntimeError("no")}))
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertEqual(BoxArtLibrary._get_roms_dirs(), [])

    def test_resizer_scans_both_cards(self):
        from games.utils.box_art_resizer import BoxArtResizer
        scanned = []
        with mock.patch.object(BoxArtResizer, "_candidate_images_in", side_effect=lambda p: scanned.append(p) or 0), \
                mock.patch("games.utils.box_art_resizer.Display.display_message"), \
                mock.patch("utils.progress_renderer.ProgressRenderer.begin_progress_run"), \
                mock.patch.object(BoxArtResizer, "monitor_for_input"), \
                mock.patch("games.utils.box_art_resizer.os.path.exists", return_value=False), \
                mock.patch("controller.controller.Controller.hold_screensaver"):
            TestSupport.use_pyui_config(self, {"longTaskCmd": ""})
            self.use_resizer_device()
            BoxArtResizer.process_rom_folders()
        self.assertEqual(scanned, self.expected_resizer_folders())

    def use_resizer_device(self):
        self.use_card_device()
        patcher = mock.patch("devices.device_common.os.path.isdir", lambda path: True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def expected_resizer_folders(self):
        return ["/mnt/SDCARD/Roms/", "/media/sdcard1/Roms/"]


class AppFoldersTest(unittest.TestCase):
    def make_app(self, folder, name, config=True, launch=None):
        app = folder / name
        app.mkdir(parents=True)
        if config:
            TestSupport.write_json(app / "config.json", {"label": name, "launch": "launch.sh"})
        if launch is not None:
            (app / "mux_launch.sh").write_text(launch, encoding="utf-8")
        return app

    def test_miyoo_finder_lists_folders_with_a_config(self):
        folder = TestSupport.temp_dir(self)
        self.make_app(folder, "One")
        self.make_app(folder, "NoConfig", config=False)
        (folder / "file.txt").write_text("")
        apps = MiyooAppFinder(str(folder) + os.sep).get_apps()
        self.assertEqual([a.get_label() for a in apps], ["One"])

    def test_miyoo_finder_reads_a_config_again_only_when_it_changed(self):
        folder = TestSupport.temp_dir(self)
        one, two = (self.make_app(folder, name) / "config.json" for name in ("One", "Two"))
        finder = MiyooAppFinder(str(folder))
        labels = lambda: sorted(app.get_label() for app in finder.get_apps())
        with mock.patch("apps.miyoo.miyoo_app_finder.MiyooAppConfig", side_effect=MiyooAppConfig) as read:
            for _ in range(2):
                self.assertEqual(labels(), ["One", "Two"])
            self.assertEqual(read.call_count, 2)
            TestSupport.write_json(one, {"label": "Renamed", "launch": "launch.sh"})
            self.assertEqual(labels(), ["Renamed", "Two"])
            self.assertEqual(read.call_count, 3)
        two.write_text("{damaged")
        self.make_app(folder, "Three")
        self.assertEqual(labels(), ["Renamed", "Three"])
        one.unlink()
        self.assertEqual(labels(), ["Three"])

    def test_the_device_app_folder_falls_back_to_apps(self):
        device = GameSystemFoldersTest.device()
        with mock.patch("utils.cached_exists.CachedExists.exists", return_value=False):
            self.assertEqual(device.get_app_dir(), "/mnt/SDCARD/Apps/")
        with mock.patch("utils.cached_exists.CachedExists.exists", return_value=True):
            self.assertEqual(device.get_app_dir(), "/mnt/SDCARD/App/")

    def test_muos_finder_and_config(self):
        folder = TestSupport.temp_dir(self)
        self.make_app(folder, "Tool", config=False, launch="#!/bin/sh\n# HELP: Does things\n# ICON: tool\n")
        self.make_app(folder, "Bare", config=False, launch="#!/bin/sh\n")
        self.make_app(folder, "NotAnApp", config=False)
        from devices.muos.muos_device import MuosDevice
        finder = GameSystemFoldersTest.device(MuosDevice).get_app_finder()
        glyphs = "/opt/muos/default/MUOS/theme/active/1280x720/glyph/muxapp/"
        self.assertEqual((finder.app_dir, finder.glyph_dir), ("/mnt/mmc/MUOS/application/", glyphs))
        finder.app_dir = str(folder)
        apps = sorted(finder.get_apps(), key=lambda a: a.get_label())
        self.assertEqual([a.get_label() for a in apps], ["Bare", "Tool"])
        self.assertEqual(apps[1].get_icon(), os.path.join(glyphs, "tool.png"))
        self.assertEqual(apps[1].get_description(), "Does things")
        self.assertEqual(apps[0].get_icon(), os.path.join(glyphs, "app.png"))


class CatalogueBoxArtTest(unittest.TestCase):
    MUOS_CATALOGUES = ["/mnt/sdcard/MUOS/info/catalogue/", "/mnt/mmc/MUOS/info/catalogue/"]

    def tried_paths(self, catalogue_dirs):
        from menus.games.utils.rom_select_options_builder import RomSelectOptionsBuilder
        builder = object.__new__(RomSelectOptionsBuilder)
        tried = []
        builder.first_existing = lambda base: tried.append(base.replace("\\", "/")) and None
        TestSupport.use_device(self, mock.Mock(**{"get_game_images_folder_name.return_value": "Imgs",
                                                   "get_roms_dir.return_value": "/mnt/SDCARD/Roms/",
                                                   "get_box_art_catalogue_dirs.return_value": catalogue_dirs}))
        rom_info = SimpleNamespace(rom_file_path="/mnt/SDCARD/Roms/GB/Game.gb",
                                   game_system=SimpleNamespace(game_system_config=SimpleNamespace(system_name="Nintendo Game Boy")))
        with mock.patch("menus.games.utils.rom_select_options_builder.RomFileNameUtils.get_rom_name_without_extensions",
                        return_value="Game"), \
                mock.patch("menus.games.utils.rom_select_options_builder.CachedExists.exists", return_value=False):
            self.assertIsNone(builder.get_image_path(rom_info))
        return [p for p in tried if "catalogue" in p]

    def test_muos_catalogue_folders_are_tried_in_order(self):
        from devices.muos.muos_device import MuosDevice
        dirs = GameSystemFoldersTest.device(MuosDevice).get_box_art_catalogue_dirs()
        self.assertEqual(dirs, self.MUOS_CATALOGUES)
        self.assertEqual(self.tried_paths(dirs), [f"{d}Nintendo Game Boy/box/Game" for d in self.MUOS_CATALOGUES])

    def test_other_devices_have_no_catalogue(self):
        self.assertEqual(GameSystemFoldersTest.device().get_box_art_catalogue_dirs(), [])
        self.assertEqual(self.tried_paths([]), [])


class LaunchOptionTest(unittest.TestCase):
    """A launch option runs from the system's emulator folder, given the ROM the Miyoo way."""

    def run_option(self, launch_option):
        from menus.games.game_config_menu import GameConfigMenu
        game_system = SimpleNamespace(folder_name="PORTS", game_system_config=mock.Mock())
        menu = GameConfigMenu(game_system, SimpleNamespace(rom_file_path="/mnt/SDCARD/Roms/PORTS/Game.sh"), None)
        device = TestSupport.use_device(self, mock.Mock())
        self.use_emu_folder(device)
        with mock.patch("menus.games.game_config_menu.Display"), \
                mock.patch("menus.games.game_config_menu.os.path.isfile", return_value=False):
            menu.run_launch_option(ControllerInput.A, launch_option)
        return device

    def use_emu_folder(self, device):
        device.get_emu_dir.return_value = "/mnt/SDCARD/Emu/"

    def test_runs_the_app_from_the_emulator_folder(self):
        device = self.run_option({"launch": "fix.sh"})
        folder = os.path.join("/mnt/SDCARD/Emu/", "PORTS")
        rom = os.path.join(folder, "../../Roms", "PORTS", "Game.sh")
        device.run_app.assert_called_once_with(folder, os.path.join(folder, "fix.sh") + f' "{rom}"')

    def test_only_a_press_of_a_runs_it(self):
        from menus.games.game_config_menu import GameConfigMenu
        menu = GameConfigMenu(SimpleNamespace(folder_name="GB", game_system_config=mock.Mock()),
                              SimpleNamespace(rom_file_path="/r/GB/a.gb"), None)
        device = TestSupport.use_device(self, mock.Mock())
        menu.run_launch_option(ControllerInput.B, {"launch": "x.sh"})
        device.run_app.assert_not_called()


class ScreensaverImagesTest(unittest.TestCase):
    def test_looks_in_the_user_folder_the_theme_and_pyui_s_own_themes(self):
        from menus.settings.screensaver_settings_menu import ScreenSaverSettingsMenu
        menu = object.__new__(ScreenSaverSettingsMenu)
        looked = []
        with mock.patch("menus.settings.screensaver_settings_menu.Theme.get_theme_path", return_value="/theme"), \
                mock.patch("menus.settings.screensaver_settings_menu.os.makedirs"), \
                mock.patch("menus.settings.screensaver_settings_menu.os.path.exists",
                           side_effect=lambda p: looked.append(str(p).replace("\\", "/")) and False):
            self.assertEqual(menu._find_bg_images(), [])
        self.assertEqual(looked[1:], ["/theme", self.expected_bundled_themes()])

    def expected_bundled_themes(self):
        # PyUI's own main-ui/themes: /mnt/SDCARD/App/PyUI/main-ui/themes on a card.
        return str(TestSupport.MAIN_UI / "themes").replace("\\", "/")


class MainArgumentsTest(unittest.TestCase):
    def parse(self, argv):
        with mock.patch.object(sys, "argv", ["mainui.py", *argv]):
            return mainui.parse_arguments()

    def test_paths_and_device(self):
        args = self.parse(["-logDir", "/logs", "-pyUiConfig", "/cfg.json", "-device", "TRIMUI_BRICK"])
        self.assertEqual((args.logDir, args.pyUiConfig, args.device), ("/logs", "/cfg.json", "TRIMUI_BRICK"))

    def test_log_dir_and_config_are_required(self):
        for argv in ([], ["-logDir", "/logs"], ["-pyUiConfig", "/cfg.json"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.parse(argv)

    def test_plain_pairs_do_not_need_argparse(self):
        plain = ["-logDir", "/l", "-pyUiConfig", "/c", "-msgDisplay", "Hello there"]
        with mock.patch.dict(sys.modules, argparse=None):  # importing it would raise
            args = self.parse(plain)
        self.assertEqual((args.msgDisplay, args.cfwConfig, args.optionListFile), ("Hello there", None, None))

    def test_other_forms_still_reach_argparse(self):
        required = ["-logDir", "/l", "-pyUiConfig", "/c"]
        for extra in (["-device=TRIMUI_BRICK"], ["-dev", "TRIMUI_BRICK"]):
            with self.subTest(extra=extra):
                self.assertIsNone(mainui.parse_plain_arguments(required + extra))
                self.assertEqual(self.parse(required + extra).device, "TRIMUI_BRICK")
        for extra in (["-unknown", "1"], ["-msgDisplay"], ["-msgDisplay", "-device"]):
            with self.subTest(extra=extra), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                self.parse(required + extra)

    def test_both_parsers_agree(self):
        argv = ["-logDir", "/l", "-pyUiConfig", "/c", "-cfwConfig", "/w"]
        plain = self.parse(argv)
        with mock.patch.object(mainui, "parse_plain_arguments", return_value=None):
            self.assertEqual(vars(plain), vars(self.parse(argv)))

    def test_default_device(self):
        self.assertEqual(self.parse(["-logDir", "/l", "-pyUiConfig", "/c"]).device, "MIYOO_FLIP")


class PyUiConfigTest(unittest.TestCase):
    def test_cfw_file_and_command_getters(self):
        TestSupport.use_pyui_config(self, {
            "syncTimeCmd": "sync", "cheatsDir": "/c", "cheatsZipPath": "/c.zip", "cheevosAppDir": "/app",
            "cheevosIdentifyWorkDir": "/w", "cheevosIdentificationsFile": "/i.json",
            "sharedSystemConfig": "/shared.json", "retroarchLogFile": "/ra.log"})
        self.assertEqual((PyUiConfig.get_sync_time_cmd(), PyUiConfig.get_cheats_dir(), PyUiConfig.get_cheats_zip_path()),
                         ("sync", "/c", "/c.zip"))
        self.assertEqual((PyUiConfig.get_cheevos_app_dir(), PyUiConfig.get_cheevos_identify_work_dir(),
                          PyUiConfig.get_cheevos_identifications_file()), ("/app", "/w", "/i.json"))
        self.assertEqual(PyUiConfig.get_shared_system_config_path(), "/shared.json")
        self.assertEqual(PyUiConfig.get_retroarch_log_args(), ["--log-file", "/ra.log"])

    def test_unset_getters(self):
        TestSupport.use_pyui_config(self, {"retroarchLogFile": None, "syncTimeCmd": None})
        self.assertEqual(PyUiConfig.get_retroarch_log_args(), [])
        self.assertIsNone(PyUiConfig.get_sync_time_cmd())

    def test_reads_the_shipped_config(self):
        TestSupport.use_pyui_config(self, {"realtimeMessagePort": 1234})
        self.assertEqual(PyUiConfig.get_realtime_message_port(), 1234)


class PyUiConfigGettersTest(unittest.TestCase):
    def test_every_getter_reads_its_key(self):
        TestSupport.use_pyui_config(self, {})
        getters = re.findall(r'def (\w+)\(cls\):\n(?:\s+"""[^"]*"""\n)?\s+return cls\.(?:_data\.)?get\("(\w+)", ?([^\n]*)\)\n', inspect.getsource(PyUiConfig))
        self.assertGreater(len(getters), 35)
        for name, key, _ in getters:
            with self.subTest(name=name), mock.patch.object(PyUiConfig, "_data", {key: "value"}):
                self.assertEqual(getattr(PyUiConfig, name)(), "value")
                PyUiConfig._data.clear()
                getattr(PyUiConfig, name)()

    def test_it_is_a_mapping(self):
        config = PyUiConfig()
        with mock.patch.object(PyUiConfig, "_data", {}):
            config["a"] = 1
            PyUiConfig.set("b", 2)
            self.assertEqual((config["a"], config["c"], "b" in config, "c" in config), (1, None, True, False))
            copy = PyUiConfig.to_dict()
            PyUiConfig.clear()
            self.assertEqual((copy, PyUiConfig.to_dict()), ({"a": 1, "b": 2}, {}))


class AppConfigTest(unittest.TestCase):
    def test_a_stock_app(self):
        folder = TestSupport.temp_dir(self)
        path = TestSupport.write_json(folder / "config.json", {
            "label": "Tool", "icontop": "top.png", "icon": "icon.png", "launch": "launch.sh", "description": "About", "hide": True,
            "devices": ["X"], "hideInSimpleMode": True, "pyuiEntry": "tool:main", "launchInPyUI": True})
        app = MiyooAppConfig(str(path))
        self.assertEqual([app.get_label(), app.get_icontop(), app.get_icon(), app.get_description(), app.is_hidden(), app.get_devices(),
                          app.get_hide_in_simple_mode(), app.get_pyui_entry(), app.get_launch_in_pyui(), app.get_folder()],
                         ["Tool", "top.png", "icon.png", "About", True, ["X"], True, "tool:main", True, str(folder)])
        self.assertEqual(app.get_launch(), os.path.join(str(folder), "launch.sh"))
        with self.assertRaises(FileNotFoundError):
            MiyooAppConfig(str(folder / "gone.json"))

    def test_a_muos_app(self):
        folder = TestSupport.temp_dir(self) / "Tool"
        with self.assertLogs("pyui-tests", "WARNING"):  # nothing to read
            app = MuosAppConfig(str(folder), "/glyphs")
        self.assertEqual((app.get_label(), app.get_launch(), app.get_folder(), app.get_description()),
                         ("Tool", os.path.join(str(folder), "mux_launch.sh"), str(folder), ""))
        self.assertEqual((app.get_icontop(), app._get_icon_from_name(), app.is_hidden(), app.get_devices(), app.get_hide_in_simple_mode(),
                          app.get_pyui_entry(), app.get_launch_in_pyui()), (None, None, False, [], False, None, False))

    def test_an_app_of_pyuis_own(self):
        app = PyUiAppConfig("Tracker")
        self.assertEqual((app.get_label(), app.get_launch(), app.is_hidden(), app.get_devices(), app.get_icon(), app.get_icontop(),
                          app.get_folder(), app.get_description(), app.get_hide_in_simple_mode()),
                         ("Tracker", "Tracker", False, [], None, None, None, None, None))

if __name__ == "__main__":
    unittest.main()
