"""What PyUI saves and reads back: its state, the settings files, play time, logs and translations."""
import contextlib
import json
import inspect
import io
import logging
import os
import re
import subprocess
import sys
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport
from tests.ui_support import HeadlessUi

TestSupport.use_pyui_config(unittest.TestCase())

from controller.controller_inputs import ControllerInput
from devices.miyoo.device_user_config import DeviceUserConfig
from devices.miyoo.user_config import UserConfig
from display.font_purpose import FontPurpose
from menus.app.apps_list_manager import AppListManager
from menus.app.hidden_apps_manager import AppsManager
from menus.language.language import Language
from menus.settings.game_system_select_settings_menu import GameSystemSelectSettingsMenu
from utils import cfw_system_config
from utils.activity import activity_log
from utils.activity.activity_log import ActivityLog
from utils.activity.activity_tracker import ActivityTracker
from utils.background_file_writer import BackgroundFileWriter
from utils.cached_exists import CachedExists
from utils.cfw_system_config import CfwSystemConfig
from utils.config_copier import ConfigCopier
from utils.etension_preserving_rotating_file_handler import ExtensionPreservingRotatingFileHandler
from utils.log_rotation import LogRotation
from utils.logger import PyUiLogger, StreamToLogger
from utils.py_ui_state import PyUiState
from utils.pyui_exit import PyUiExit


class PatchTestCase(unittest.TestCase):
    def replace(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)


class PyUiStateTest(PatchTestCase):
    def setUp(self):
        self.path = TestSupport.temp_dir(self) / "state" / "pyui-state.json"
        self.replace(PyUiState, "_data", {})
        self.replace(PyUiState, "_config_path", None)
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            PyUiState.init(str(self.path))

    def reload(self):
        PyUiState.init(str(self.path))

    def test_selections_survive_a_restart(self):
        PyUiState.set_last_system_selection("GB")
        PyUiState.set_last_app_selection("Store")
        PyUiState.set_last_main_menu_selection("Games")
        PyUiState.set_in_game_selection_screen(True)
        self.reload()
        self.assertEqual((PyUiState.get_last_system_selection(), PyUiState.get_last_app_selection(),
                          PyUiState.get_last_main_menu_selection(), PyUiState.get_in_game_selection_screen()),
                         ("GB", "Store", "Games", True))

    def test_defaults(self):
        self.assertIsNone(PyUiState.get_last_system_selection())
        self.assertFalse(PyUiState.get_in_game_selection_screen())
        self.assertEqual(PyUiState.get_last_game_selection("GB"), (None, None))
        self.assertEqual(PyUiState.get_last_game_selection("GB", "Hacks"), (None, None))

    def test_each_folder_of_a_page_keeps_its_own_game(self):
        PyUiState.set_last_game_selection("GB", "a.gb", None)
        PyUiState.set_last_game_selection("GB", "b.gb", "sub", folder="Hacks")
        self.reload()
        self.assertEqual(PyUiState.get_last_game_selection("GB"), ("a.gb", None))
        self.assertEqual(PyUiState.get_last_game_selection("GB", "Hacks"), ("b.gb", "sub"))

    def test_a_broken_file_reads_as_nothing_saved(self):
        self.path.parent.mkdir(exist_ok=True)
        self.path.write_text("{")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.reload()
        self.assertEqual(PyUiState._data, {})

    def test_clear(self):
        PyUiState.set_last_system_selection("GB")
        PyUiState.clear()
        PyUiState.writer.flush()
        self.assertEqual(json.loads(self.path.read_text()), {})

    def test_it_is_encoded_the_fast_way(self):
        # With an indent json uses its Python encoder, on the way to the next screen
        with mock.patch("json.encoder._make_iterencode", side_effect=AssertionError("the slow encoder")):
            PyUiState.set_last_system_selection("GB")

    def test_leaving_at_once_waits_for_what_is_being_saved(self):
        PyUiState.set_last_system_selection("GB")
        saved = []
        with mock.patch.object(os, "_exit", side_effect=lambda code: saved.append((code, json.loads(self.path.read_text())))):
            PyUiExit().exit_now()
        self.assertEqual(saved, [(0, {"lastSystemSelection": "GB"})])

    def test_only_pyui_exit_leaves_without_waiting(self):
        # The entry points end the process themselves, after waiting for the threads that save
        leaving = {path.name for path in TestSupport.MAIN_UI.rglob("*.py") if "os._exit(" in path.read_text(encoding="utf-8")}
        self.assertEqual(leaving, {"pyui_exit.py", "mainui.py", "desktop.py"})


class BackgroundFileWriterTest(unittest.TestCase):
    def setUp(self):
        self.folder = TestSupport.temp_dir(self)
        self.path = self.folder / "new" / "a.json"
        self.threads_before = [thread.name for thread in threading.enumerate()].count("FileWriter")
        self.writer = BackgroundFileWriter()
        self.addCleanup(self.writer.flush)

    def hold_the_card(self):
        """The first write waits until the returned event is set."""
        started, go = threading.Event(), threading.Event()
        replace, texts = self.writer._replace, []

        def slow(path, text):
            texts.append(text)
            started.set()
            go.wait(10)
            replace(path, text)
        self.writer._replace = slow
        self.addCleanup(go.set)
        return started, go, texts

    def test_the_caller_does_not_wait_and_only_the_newest_is_written(self):
        started, go, texts = self.hold_the_card()
        self.writer.write(str(self.path), "one")
        self.assertTrue(started.wait(10))
        self.writer.write(str(self.path), "two")
        self.writer.write(str(self.path), "three")
        self.assertFalse(self.path.exists())
        go.set()
        self.writer.flush()
        self.assertEqual((self.path.read_text(), texts), ("three", ["one", "three"]))
        self.assertEqual([path.name for path in self.path.parent.iterdir()], ["a.json"])

    def test_ending_pyui_waits_until_all_is_written(self):
        script = ("import sys; from tests.support import TestSupport; "
                  "from utils.background_file_writer import BackgroundFileWriter; "
                  "BackgroundFileWriter().write(sys.argv[1], 'one'); sys.exit()")
        subprocess.run([sys.executable, "-c", script, str(self.path)], cwd=TestSupport.PYUI_DIR, check=True, timeout=60)
        self.assertEqual(self.path.read_text(), "one")

    def test_a_menu_that_opens_is_not_disturbed(self):
        _, go, texts = self.hold_the_card()
        go.set()
        with mock.patch.object(BackgroundFileWriter, "DELAY_SECONDS", 60):
            for text in ("one", "two", "three"):
                self.writer.write(str(self.path), text)
            time.sleep(0.05)
            self.assertEqual(texts, [])
            self.writer.flush()  # does not wait for the delay
        self.assertEqual(texts, ["three"])
        self.assertEqual([thread.name for thread in threading.enumerate()].count("FileWriter"), self.threads_before + 1)

    def test_a_failure_is_logged_and_the_next_write_still_works(self):
        (self.folder / "file").write_text("")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.writer.write(str(self.folder / "file" / "a.json"), "one")
            self.writer.flush()
        self.writer.write(str(self.path), "two")
        self.writer.flush()
        self.assertEqual(self.path.read_text(), "two")


class CachedExistsTest(unittest.TestCase):
    def setUp(self):
        CachedExists.clear()
        self.addCleanup(CachedExists.clear)
        self.folder = TestSupport.temp_dir(self)
        (self.folder / "Art.png").write_text("")

    def test_the_folder_is_listed_once(self):
        with mock.patch("utils.cached_exists.os.listdir", wraps=os.listdir) as listdir:
            self.assertTrue(CachedExists.exists(str(self.folder / "Art.png")))
            self.assertFalse(CachedExists.exists(str(self.folder / "other.png")))
        listdir.assert_called_once()

    def test_names_match_exactly_unless_asked_otherwise(self):
        self.assertFalse(CachedExists.exists(str(self.folder / "art.png")))
        self.assertEqual(CachedExists.matches_ignore_case(str(self.folder), "ART.PNG"), ["Art.png"])
        self.assertEqual(CachedExists.matches_ignore_case(str(self.folder), "x"), [])

    def test_a_new_file_shows_once_its_folder_is_dropped(self):
        new = self.folder / "new.png"
        self.assertFalse(CachedExists.exists(str(new)))
        new.write_text("")
        self.assertFalse(CachedExists.exists(str(new)))
        CachedExists.invalidate_dir(str(self.folder) + os.sep)
        self.assertTrue(CachedExists.exists(str(new)))

    def test_a_missing_folder(self):
        self.assertFalse(CachedExists.exists(str(self.folder / "gone" / "a.png")))


class ConfigCopierTest(unittest.TestCase):
    def setUp(self):
        self.folder = TestSupport.temp_dir(self)
        self.default = self.folder / "default.json"
        self.default.write_text("default")

    def test_a_missing_or_empty_file_gets_the_default(self):
        target = self.folder / "Saves" / "config.json"
        ConfigCopier.ensure_config(str(target), self.default)
        self.assertEqual(target.read_text(), "default")
        target.write_text("")
        ConfigCopier.ensure_config(str(target), self.default)
        self.assertEqual(target.read_text(), "default")

    def test_the_users_file_is_left_alone(self):
        target = self.folder / "config.json"
        target.write_text("mine")
        ConfigCopier.ensure_config(target, self.default)
        self.assertEqual(target.read_text(), "mine")

    def test_a_missing_default_is_logged(self):
        target = self.folder / "config.json"
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            ConfigCopier.ensure_config(target, self.folder / "gone.json")
        self.assertFalse(target.exists())


class LogRotationTest(unittest.TestCase):
    def setUp(self):
        self.folder = TestSupport.temp_dir(self)

    def logs(self):
        return {p.name: p.read_text() for p in self.folder.iterdir()}

    def test_each_start_keeps_the_last_five_logs(self):
        for name, text in (("pyui.log", "0"), ("pyui.1.log", "1"), ("pyui.4.log", "4"), ("pyui.5.log", "5")):
            (self.folder / name).write_text(text)
        PyUiLogger.rotate_logs(str(self.folder)).join()
        self.assertEqual(self.logs(), {"pyui.1.log": "0", "pyui.2.log": "1", "pyui.5.log": "4"})

    def test_the_first_start_has_no_logs_to_move(self):
        PyUiLogger.rotate_logs(str(self.folder)).join()
        self.assertEqual(self.logs(), {})

    def test_the_log_is_free_before_the_old_ones_are_numbered(self):
        (self.folder / "pyui.log").write_text("0")
        with mock.patch.object(LogRotation, "_number_old_logs", side_effect=OSError("read-only")), \
                contextlib.redirect_stdout(io.StringIO()) as printed:
            PyUiLogger.rotate_logs(str(self.folder)).join()
        self.assertFalse((self.folder / "pyui.log").exists())
        self.assertIn("read-only", printed.getvalue())

    def test_a_full_log_moves_aside_and_keeps_its_extension(self):
        handler = ExtensionPreservingRotatingFileHandler(str(self.folder / "pyui.log"), maxBytes=12, backupCount=2)
        self.addCleanup(handler.close)
        for text in ("first", "second", "third", "fourth"):
            handler.emit(logging.LogRecord("x", logging.INFO, "", 0, text.ljust(10), None, None))
        handler.flush()
        self.assertEqual({name: text.strip() for name, text in self.logs().items()},
                         {"pyui.log": "fourth", "pyui.1.log": "third", "pyui.2.log": "second"})

    def test_print_goes_to_the_log_without_blank_lines(self):
        logger = mock.Mock()
        stream = StreamToLogger(logger, logging.INFO)
        stream.write("hello\n")
        stream.write("\n")
        logger.log.assert_called_once_with(logging.INFO, "hello")


class CfwSystemConfigTest(PatchTestCase):
    def setUp(self):
        TestSupport.use_pyui_config(self)
        self.replace(CfwSystemConfig, "_data", {})
        self.replace(CfwSystemConfig, "_config_path", None)
        self.replace(CfwSystemConfig, "get_log_level", lambda: None)
        self.run_command = mock.patch.object(cfw_system_config.subprocess, "run").start()
        self.addCleanup(mock.patch.stopall)
        nested = {"signIn": {"selected": "no"}}
        self.path = TestSupport.write_json(TestSupport.temp_dir(self) / "cfw.json", {"menuOptions": {"Net": {
            "service": {"selected": "False", "changeCmd": "set-service --now 'a b'", "subMenu": {"options": nested}},
            "plain": {"selected": "1"}, "odd": {"subMenu": "not a menu"}}}})
        CfwSystemConfig.init(str(self.path))

    def test_lookup_by_key_and_by_path(self):
        self.assertEqual(CfwSystemConfig.get_categories(), ["Net"])
        self.assertEqual(CfwSystemConfig.get_selected_value("Net", "plain"), "1")
        self.assertEqual(CfwSystemConfig.get_selected_value("Net", ("service", "signIn")), "no")
        for path in ("gone", ("service", "gone"), ("odd", "x"), ("gone", "x")):
            self.assertIsNone(CfwSystemConfig.get_selected_value("Net", path))
        self.assertIsNone(CfwSystemConfig.get_selected_value("Gone", "plain"))
        self.assertEqual(CfwSystemConfig.get_menu_options("Gone"), {})

    def test_a_change_is_saved_before_its_command_runs(self):
        saved = []
        self.run_command.side_effect = lambda *a, **k: saved.append(json.loads(self.path.read_text()))
        CfwSystemConfig.set_menu_option("Net", "service", True)
        self.assertEqual(self.run_command.call_args[0][0], ["set-service", "--now", "a b", "True"])
        self.assertIs(saved[0]["menuOptions"]["Net"]["service"]["selected"], True)

    def test_a_failing_command_keeps_the_change(self):
        self.run_command.side_effect = OSError("missing")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            CfwSystemConfig.set_menu_option("Net", "service", "True")
        self.assertEqual(CfwSystemConfig.get_selected_value("Net", "service"), "True")

    def test_an_unknown_option_is_not_added(self):
        before = self.path.read_text()
        CfwSystemConfig.set_menu_option("Net", "gone", "x")
        self.assertEqual(self.path.read_text(), before)
        self.run_command.assert_not_called()

    def test_a_broken_file_reads_as_no_options(self):
        self.path.write_text("{")
        CfwSystemConfig.reload_config()
        self.assertEqual(CfwSystemConfig.get_categories(), [])


class ActivityLogTest(unittest.TestCase):
    NOW = datetime(2025, 3, 13, 15, 0)  # a Thursday

    def setUp(self):
        clock = mock.Mock(wraps=datetime, side_effect=datetime)
        clock.now.return_value = self.NOW
        patcher = mock.patch.object(activity_log, "datetime", clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.lines = []

    def event(self, app, event, when):
        self.lines.append(json.dumps({"app": app, "event": event, "ts": int(when.timestamp())}))

    def played(self, app, when, seconds):
        self.event(app, "START", when)
        self.lines.append(json.dumps({"app": app, "event": "STOP", "ts": int(when.timestamp()) + seconds}))

    def log(self):
        path = TestSupport.temp_dir(self) / "activity.log"
        path.write_text("\n".join(self.lines))
        return ActivityLog(str(path))

    def test_only_a_start_followed_by_a_stop_counts(self):
        noon = datetime(2025, 3, 13, 12, 0)
        self.event("App/x", "STOP", noon.replace(hour=9))
        self.event("App/x", "START", noon.replace(hour=10))  # never stopped: a crash
        self.played("App/x", noon, 60)
        self.event("App/x", "STOP", noon.replace(hour=13))
        self.event("App/x", "START", noon.replace(hour=14))
        self.assertEqual(self.log().total_runtime("App/x"), 60)

    def test_apps_may_overlap_and_lines_may_be_out_of_order_or_broken(self):
        noon = datetime(2025, 3, 13, 12, 0)
        self.played("Roms/GB/a.gb", noon, 100)
        self.played("PyUI", noon.replace(hour=11), 7200)
        self.lines += ["", "garbage", "[1]", '{"app": "x", "event": "START"}', '{"app": "x", "event": "STOP", "ts": "1"}']
        self.assertEqual(self.log().all_apps_all_time(), {"PyUI": 7200, "Roms/GB/a.gb": 100})

    def test_calendar_ranges(self):
        app = "Roms/GB/a.gb"
        self.played(app, datetime(2025, 3, 13, 0, 0), 1)       # today, from midnight
        self.played(app, datetime(2025, 3, 12, 23, 0), 10)     # yesterday
        self.played(app, datetime(2025, 3, 10, 0, 0), 100)     # Monday
        self.played(app, datetime(2025, 3, 9, 12, 0), 1000)    # last week
        self.played(app, datetime(2025, 2, 28, 12, 0), 10000)  # last month
        self.played(app, datetime(2024, 12, 31, 12, 0), 20000)  # last year
        log = self.log()
        totals = {"today": 1, "this_week": 111, "this_month": 1111, "this_year": 11111, "all_time": 31111}
        for period, seconds in totals.items():
            with self.subTest(period):
                self.assertEqual(getattr(log, f"all_apps_{period}")(), {app: seconds})
                self.assertEqual(getattr(log, f"systems_{period}")(), {"GB": seconds})
        self.assertEqual((log.total_this_week(app), log.total_this_month(app), log.total_this_year(app), log.total_all_time(app)),
                         (111, 1111, 11111, 31111))
        self.assertEqual(log.total_runtime_last_days(app, 2), 11)

    def test_systems_add_up_their_games_most_played_first(self):
        noon = datetime(2025, 3, 13, 12, 0)
        self.played("Roms/GB/a.gb", noon, 10)
        self.played("Roms/PS/b.cue", noon, 25)
        self.played("Roms/GB/c.gb", noon, 20)
        self.played("App/Store/launch.sh", noon, 99)
        self.assertEqual(list(self.log().systems_today().items()), [("GB", 30), ("PS", 25)])


class UserConfigTest(PatchTestCase):
    def setUp(self):
        self.path = TestSupport.temp_dir(self) / "pyui-common.json"
        self.replace(UserConfig, "FILEPATH", str(self.path))
        self.replace(UserConfig, "config", {})

    def test_settings_survive_a_reload(self):
        UserConfig.set_turbo_delay_ms(400)
        UserConfig.set_use_24_hour_clock(True)
        UserConfig.config = {}
        UserConfig.reload_config()
        self.assertEqual(UserConfig.get_turbo_delay_ms(), 0.4)
        self.assertTrue(UserConfig.use_24_hour_clock())

    def test_a_missing_or_broken_file_gives_the_defaults(self):
        UserConfig.reload_config()
        self.assertEqual(UserConfig.get_turbo_delay_ms(), 0.25)
        self.path.write_text("{")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            UserConfig.reload_config()
        self.assertTrue(UserConfig.sync_time_via_network())

    def test_sort_priorities_swap_and_wrap_and_stay_one_to_four(self):
        menu = object.__new__(GameSystemSelectSettingsMenu)

        def order():
            return {"Type": UserConfig.game_system_sort_type_priority(), "Brand": UserConfig.game_system_sort_brand_priority(),
                    "Year": UserConfig.game_system_sort_year_priority(), "Name": UserConfig.game_system_sort_name_priority()}

        menu.change_priority("Type", ControllerInput.DPAD_RIGHT)
        self.assertEqual(order(), {"Type": 2, "Brand": 1, "Year": 3, "Name": 4})
        menu.change_priority("Brand", ControllerInput.DPAD_LEFT)
        self.assertEqual(order(), {"Type": 2, "Brand": 4, "Year": 3, "Name": 1})
        menu.change_priority("Brand", ControllerInput.A)
        self.assertEqual(order(), {"Type": 2, "Brand": 4, "Year": 3, "Name": 1})


class DeviceUserConfigTest(unittest.TestCase):
    def setUp(self):
        TestSupport.use_pyui_config(self)
        self.path = TestSupport.write_json(TestSupport.temp_dir(self) / "device.json", {"vol": 10})
        self.config = DeviceUserConfig(str(self.path))

    def saved(self):
        return json.loads(self.path.read_text())

    def test_volume_is_stored_in_steps_and_zero_mutes(self):
        self.config.set_volume(55)
        self.assertEqual((self.config.config["vol"], self.config.is_muted()), (11, False))
        self.config.set_volume(0)
        self.assertEqual((self.config.config["vol"], self.config.is_muted()), (0, True))

    def test_a_broken_file_is_an_error(self):
        self.path.write_text("{")
        with self.assertRaises(RuntimeError):
            self.config.reload_config()

    def test_a_failed_save_leaves_the_file_and_no_temp_file(self):
        before = self.path.read_text()
        self.config.config["bad"] = object()
        with self.assertRaises(RuntimeError):
            self.config.save_config()
        self.assertEqual(self.path.read_text(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_button_mapping_round_trips(self):
        mapping = {ControllerInput.A: ControllerInput.B, ControllerInput.B: ControllerInput.A}
        self.config.set_button_mapping(mapping)
        self.config.save_config()
        self.assertEqual(DeviceUserConfig(str(self.path)).get_button_mapping(), mapping)

    def test_button_mapping_rejects_bad_input_and_skips_bad_entries(self):
        for bad in ([], {"A": ControllerInput.A}, {ControllerInput.A: 1}):
            with self.assertRaises(ValueError):
                self.config.set_button_mapping(bad)
        self.config.config["button_mapping"] = {"1": 2, "x": 1, "2": 9999}
        self.assertEqual(self.config.get_button_mapping(), {ControllerInput(1): ControllerInput(2)})

    def test_theme_comes_from_the_pyui_config_until_one_is_set(self):
        TestSupport.use_pyui_config(self, {"theme": "Default", "themeDir": "themes"})
        device = TestSupport.use_device(self, mock.Mock())
        self.assertEqual(self.config.get_theme(), "Default")
        device.set_theme.assert_called_once_with(os.path.join("themes", "Default"))
        self.assertEqual(self.saved()["theme"], "Default")
        self.config.set_theme("Mine")
        self.assertEqual(self.config.get_theme(), "Mine")
        self.config.delete_theme_entry()
        self.assertNotIn("theme", self.saved())

    def test_screenshots_are_on_by_default_only_for_recents_and_the_switcher(self):
        self.assertEqual([self.config.use_savestate_screenshots(s) for s in ("Recents", "GameSwitcher", "GameSelect")],
                         [True, True, False])
        self.config.set_use_savestate_screenshots("Recents", False)
        self.assertFalse(self.config.use_savestate_screenshots("Recents"))

    def test_kid_mode_implies_game_selection_only(self):
        self.assertFalse(self.config.game_selection_only_mode_enabled())
        self.config.set_kid_mode_enabled(True, ["a.gb"])
        self.assertTrue(self.config.game_selection_only_mode_enabled())
        self.assertEqual(self.config.kid_mode_list(), ["a.gb"])

    def test_the_game_switcher_shows_at_least_one_game(self):
        self.config.set_game_switcher_game_count(0)
        self.assertEqual(self.config.game_switcher_game_count(), 1)

    def test_timezone_modes(self):
        with mock.patch.object(DeviceUserConfig, "SHARED_CONFIG_PATH", str(self.path.parent / "shared.json")):
            self.assertEqual((self.config.get_timezone_mode(), self.config.has_timezone()), ("auto", False))
            self.assertEqual(self.config.get_timezone(), "America/New_York")
            self.config._write_shared({"timezone": "Europe/Paris"})  # saved before modes existed
            self.assertEqual(self.config.get_timezone_mode(), "manual")
            self.config.set_timezone("UTC", mode="auto")
            self.assertEqual((self.config.get_timezone(), self.config.get_timezone_mode()), ("UTC", "auto"))


class HiddenAppsTest(PatchTestCase):
    def setUp(self):
        self.path = TestSupport.temp_dir(self) / "apps.json"
        self.replace(AppsManager, "_appsManager", None)
        AppsManager.initialize(str(self.path))
        self.app = SimpleNamespace(get_launch=lambda: "/App/X/launch.sh", get_folder=lambda: "/App/X")

    def test_hide_and_show(self):
        self.assertFalse(AppsManager.is_hidden(self.app))
        AppsManager.hide_app(self.app)
        AppsManager.initialize(str(self.path))
        self.assertTrue(AppsManager.is_hidden(self.app))
        AppsManager.show_app(self.app)
        self.assertFalse(AppsManager.is_hidden(self.app))
        self.assertEqual(json.loads(self.path.read_text()), [{"launch": "/App/X/launch.sh", "hidden": False}])

    def test_an_app_without_a_launch_script_is_known_by_its_folder(self):
        app = SimpleNamespace(get_launch=lambda: None, get_folder=lambda: "/App/Y")
        manager = AppListManager(str(self.path))
        manager.ensure_app_exists(app)
        manager.ensure_app_exists(app)
        self.assertEqual([e.launch for e in manager.get_apps()], ["/App/Y"])

    def test_a_broken_file(self):
        self.path.write_text("{")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertEqual(AppListManager(str(self.path)).get_apps(), [])


class TranslationTest(PatchTestCase):
    def translate(self, entries, text):
        self.replace(Language, "_data", {"shellMessages": entries})
        self.replace(Language, "_template_cache", {})
        return Language.shell_message(text)

    def test_unknown_text_is_unchanged(self):
        for text in ("Hi", "", None, 5):
            self.assertEqual(self.translate({"Other": "Autre"}, text), text)
        self.assertEqual(self.translate("not a section", "Hi"), "Hi")

    def test_an_exact_match_wins_over_a_template(self):
        self.assertEqual(self.translate({"Get {name}": "Prendre {name}", "Get out": "Dehors"}, "Get out"), "Dehors")

    def test_placeholders_are_filled_and_translated_themselves(self):
        entries = {"Now {what}: {name}!": "{name} ! ({what})", "saving": "sauvegarde"}
        self.assertEqual(self.translate(entries, "Now saving: a.b\nc!"), "a.b\nc ! (sauvegarde)")

    def test_a_repeated_placeholder_must_repeat(self):
        entries = {"{a} to {a}": "{a} x2"}
        self.assertEqual(self.translate(entries, "1 to 1"), "1 x2")
        self.assertEqual(self.translate(entries, "1 to 2"), "1 to 2")

    def test_a_template_of_only_placeholders_is_ignored(self):
        self.assertEqual(self.translate({"{a} {b}": "{b} {a}"}, "x y"), "x y")

    def test_labels_fall_back(self):
        self.replace(Language, "_data", {"booleans": {"true": "Vrai"}, "menuOptionValues": {"slow": "lent"},
                                         "viewTypes": {"GRID": "Grille"}})
        self.assertEqual(Language.boolean_label(True), "Vrai")
        self.assertEqual(Language.boolean_label(False), "False")
        self.assertEqual([Language.menu_option_value(v) for v in (None, "True", "slow", 5)], ["", "Vrai", "lent", "5"])
        self.assertEqual(Language.enum_label("viewTypes", "GRID"), "Grille")
        self.assertEqual(Language.enum_label("viewTypes", "TEXT_ONLY"), "Text Only")

    def test_every_shipped_translation_file_is_readable(self):
        files = sorted((TestSupport.PYUI_DIR / "lang").glob("*.json"))
        self.assertTrue(files)
        for path in files:
            with self.subTest(path.name):
                self.assertIsInstance(json.loads(Path(path).read_text(encoding="utf-8")), dict)


class ActivityTrackerTest(unittest.TestCase):
    """The Activity Tracker app."""

    def start(self, *events):
        self.ui = HeadlessUi(self)
        path = self.ui.data / "Saves" / "activity.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        now = int(datetime.now().replace(hour=12, minute=0, second=0).timestamp())
        path.write_text("".join(json.dumps({"app": app, "event": event, "ts": now + after}) + "\n"
                                for app, length in events for event, after in (("START", 0), ("STOP", length))))

    def test_time_played(self):
        self.start(("Roms/GB/Mario (USA).gb", 3720), ("App/Files/launch.sh", 120), ("PyUI", 9999))
        for steps in range(5):
            self.ui.press("a", *["down"] * steps, "a", "b", "b", "b")
            ActivityTracker().run_activity_tracking_app()
            self.assertEqual(self.ui.unplayed, [])
        self.assertLessEqual({"Game Tracking", "System Tracking", "Today", "This Week", "This Month", "This Year", "All Time",
                              "Mario (USA)", "1h 2m", "Files", "2m"}, self.ui.seen_texts())
        self.assertNotIn("PyUI", self.ui.seen_texts())

    def test_time_by_system(self):
        self.start(("Roms/GB/Mario.gb", 60), ("Roms/GB/Zelda.gb", 60), ("App/Files/launch.sh", 60))
        for steps in range(5):
            self.ui.press("down", "a", *["down"] * steps, "a", "b", "b", "b")
            ActivityTracker().run_activity_tracking_app()
        self.assertLessEqual({"GB", "2m"}, self.ui.seen_texts())
        self.assertNotIn("Files", self.ui.seen_texts())

    def test_an_entry_that_cannot_be_shown_is_left_out(self):
        self.start()
        self.ui.press("b")
        with self.assertLogs("pyui-tests", "ERROR"):
            ActivityTracker().display_activity_details({"launch.sh": 60, "Good": 60})
        self.assertIn("Good", self.ui.texts())


class LoggerInitTest(PatchTestCase):
    def setUp(self):
        self.folder = TestSupport.temp_dir(self)
        self.replace(PyUiLogger, "_logger", None)
        for name in ("stdout", "stderr"):
            self.addCleanup(setattr, sys, name, getattr(sys, name))
        self.addCleanup(self.close)

    def close(self):
        for name in ("pyui-init-test", "pyui-init-test_fallback"):
            logger = logging.getLogger(name)
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
                handler.close()

    def test_everything_goes_to_the_file(self):
        with mock.patch.object(sys, "__stdout__", io.StringIO()), mock.patch.object(sys, "__stderr__", io.StringIO()):
            logger = PyUiLogger.init(str(self.folder), "pyui-init-test")
            self.assertIs(PyUiLogger.init(str(self.folder), "other"), logger)
            print("printed")
            sys.stdout.flush()
            PyUiLogger.set_level(logging.ERROR)
            logger.info("quiet")
        text = (self.folder / "pyui.log").read_text()
        self.assertIn("printed", text)
        self.assertNotIn("quiet", text)

    def test_a_folder_that_cannot_be_written(self):
        errors = io.StringIO()
        with mock.patch.object(sys, "__stdout__", io.StringIO()), mock.patch.object(sys, "__stderr__", errors):
            logger = PyUiLogger.init(str(self.folder / "gone"), "pyui-init-test")
        self.assertEqual(logger.name, "pyui-init-test_fallback")
        self.assertIn("using fallback logger", errors.getvalue())


class LanguageFileTest(PatchTestCase):
    def setUp(self):
        self.replace(Language, "_data", {})
        self.replace(Language, "_config_path", None)

    def test_the_words_are_a_mapping(self):
        language = Language()
        language["a"] = "x"
        Language.set("b", "y")
        self.assertEqual((language["a"], language["c"], "b" in language, "c" in language), ("x", None, True, False))
        copy = Language.to_dict()
        Language.clear()
        self.assertEqual((copy, Language.to_dict()), ({"a": "x", "b": "y"}, {}))

    def test_saving(self):
        path = TestSupport.temp_dir(self) / "lang" / "Mine.json"
        Language.set("Games", "Jeux")
        Language._write_to_file(str(path))
        Language.clear()
        Language._read_from_file(str(path))
        self.assertEqual(Language.games(), "Jeux")
        with self.assertLogs("pyui-tests", "ERROR"):
            Language._write_to_file(str(path / "under-a-file.json"))
        Language._config_path = str(path)
        with mock.patch.object(Language, "load") as load:
            Language.save()
        load.assert_called_once_with()

    def test_a_missing_or_broken_file_means_english(self):
        broken = TestSupport.temp_dir(self) / "x.json"
        broken.write_text("{")
        for path in (None, "gone.json", str(broken)):
            Language.set("Games", "Jeux")
            with self.assertLogs("pyui-tests", "ERROR"):
                Language._read_from_file(path)
            self.assertEqual(Language.to_dict(), {})

    def test_every_word_has_an_english_default_and_can_be_translated(self):
        """Each getter that takes nothing returns text, and the text from the file once there is one."""
        source = inspect.getsource(Language)
        getters = re.findall(r'def (\w+)\(cls\)[^\n]*\n\s+return cls\._data\.get\("(\w+)", ?"([^"]+)"\)', source)
        self.assertGreater(len(getters), 150)
        for name, key, default in getters:
            with self.subTest(name=name):
                Language._data = {}
                self.assertEqual(getattr(Language, name)(), default)
                Language._data = {key: "translated"}
                self.assertEqual(getattr(Language, name)(), "translated")

    def test_the_english_file_has_every_word(self):
        english = json.loads((TestSupport.PYUI_DIR / "lang" / "English.json").read_text(encoding="utf-8"))
        source = inspect.getsource(Language)
        keys = {key for _, key in re.findall(r'def (\w+)\(cls\)[^\n]*\n\s+return cls\._data\.get\("(\w+)", ?"[^"]+"\)', source)}
        self.assertEqual(sorted(keys - set(english)), [])

    def test_looked_up_names(self):
        Language._data = {"menuOptionDescriptions": {"Fast": "Vite"}, "governorOptions": {"performance": "Rapide"},
                          "runningTask": "Go {name}", "finishedRunningTask": "Done {name}"}
        self.assertEqual([Language.menu_option_description(text) for text in ("Fast", "Slow", "", None)], ["Vite", "Slow", "", None])
        self.assertEqual([Language.governor_option_label(value) for value in ("performance", "x")], ["Rapide", "x"])
        self.assertEqual((Language.running_task("a"), Language.finished_running_task("a")), ("Go a", "Done a"))
        for purpose, key in ((FontPurpose.GRID_ONE_ROW, "grid"), (FontPurpose.SHADOWED_SMALL, "shadowed"), (FontPurpose.LIST, "list")):
            self.assertEqual(Language._font_config_key_for_purpose(purpose), key)
        self.assertEqual(os.path.basename(Language.get_fonts_dir()), "fonts")


class EverySettingTest(PatchTestCase):
    """Each settings file's setters and getters, by name: what one saves, the other reads back."""

    # Set together with others, given in other units, or not a plain value: tested on their own above.
    ELSEWHERE = {"set_button_mapping", "set_use_savestate_screenshots", "set_turbo_delay_ms", "set_volume", "set_theme",
                 "set_kid_mode_list", "set_display_profile", "set_timezone", "set_timezone_mode"}

    def round_trip(self, owner, reload):
        tested = 0
        for name in dir(owner):
            if not name.startswith("set_") or name in self.ELSEWHERE:
                continue
            getter = next((getattr(owner, prefix + name[4:]) for prefix in ("", "get_", "is_") if hasattr(owner, prefix + name[4:])), None)
            if getter is None:
                continue
            try:
                before = getter()
            except TypeError:
                continue
            value = {bool: not before, int: before + 1 if isinstance(before, int) else 1, float: 0.5}.get(type(before), "text")
            with self.subTest(setting=name):
                getattr(owner, name)(value)
                self.assertEqual(getter(), value)
                reload()
                self.assertEqual(getter(), value)
            tested += 1
        return tested

    def test_user_config(self):
        self.replace(UserConfig, "FILEPATH", str(TestSupport.temp_dir(self) / "pyui-common.json"))
        self.replace(UserConfig, "config", {})
        self.assertGreater(self.round_trip(UserConfig, UserConfig.reload_config), 8)

    def test_device_user_config(self):
        TestSupport.use_pyui_config(self, {"sharedSystemConfig": None})
        path = TestSupport.write_json(TestSupport.temp_dir(self) / "system.json", {})
        config = DeviceUserConfig(str(path))

        def restart():
            config.save_config()  # the display levels are saved by the caller
            config.reload_config()

        self.assertGreater(self.round_trip(config, restart), 15)


class StoredValuesTest(unittest.TestCase):
    def test_state_values(self):
        self.addCleanup(setattr, PyUiState, "_data", PyUiState._data)
        PyUiState._data = {}
        PyUiState.set("a", 1)
        self.assertEqual((PyUiState.get("a"), PyUiState.get("b", 2), "a" in PyUiState(), "b" in PyUiState()), (1, 2, True, False))

    def test_device_settings_read_as_switches(self):
        path = TestSupport.write_json(TestSupport.temp_dir(self) / "system.json", {})
        config = DeviceUserConfig(str(path))
        for letter in ("A", "B", "X", "Y", "L", "R", "L2", "R2"):
            is_on = getattr(config, f"is_turbo{letter}_enabled")
            self.assertFalse(is_on())
            config.set(f"turbo{letter}", 1)
            self.assertTrue(is_on(), letter)
        config.set({"keymap": "k", "hibernate": 5, "fontsize": 24, "audiofix": 1, "runee": 1}, None)
        self.assertEqual((config.get("hibernate"), config.get_keymap(), config.get_hibernate(), config.get_fontsize(), config.is_audiofix_enabled(),
                          config.is_runee_enabled()), (5, "k", 5, 24, True, True))
        config.set_bluetooth(1)
        self.assertTrue(DeviceUserConfig(str(path)).is_bluetooth_enabled())


class LanguageFontTest(PatchTestCase):
    def test_the_font_a_language_brings(self):
        folder = TestSupport.temp_dir(self)
        (folder / "cjk.ttf").write_text("")
        self.replace(Language, "get_fonts_dir", lambda: str(folder))
        for fonts, expected in ((None, None), ({"list": "cjk.ttf"}, "cjk.ttf"), ({"default": "cjk.ttf"}, "cjk.ttf"), ({"other": "x"}, None),
                                ({"list": "missing.ttf"}, None)):
            self.replace(Language, "_data", {"fonts": fonts} if fonts else {})
            found = Language.get_font_for_purpose(FontPurpose.LIST)
            self.assertEqual(found and os.path.basename(found), expected)

    def test_size_labels(self):
        self.replace(Language, "_data", {"fontPurposeSizes": {"LIST": "Tamaño de lista"}, "size": "Tamaño"})
        self.assertEqual((Language.font_purpose_size_label(FontPurpose.LIST), Language.font_purpose_size_label(FontPurpose.BATTERY_PERCENT)),
                         ("Tamaño de lista", "BATTERY_PERCENT Tamaño"))

    def test_a_shared_settings_file_that_cannot_be_written_leaves_nothing_behind(self):
        folder = TestSupport.temp_dir(self)
        config = DeviceUserConfig(str(TestSupport.write_json(folder / "system.json", {})))
        config.shared_config_path = lambda: str(folder / "shared" / "shared.json")
        config._write_shared({"a": 1})
        self.assertEqual(json.loads((folder / "shared" / "shared.json").read_text()), {"a": 1})
        with mock.patch.object(os, "replace", side_effect=OSError("full")), self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            config._write_shared({"a": 2})
        with mock.patch.object(os, "replace", side_effect=OSError("full")), self.assertRaises(RuntimeError):
            config.save_config()
        self.assertEqual(sorted(p.name for p in folder.rglob("*") if p.is_file()), ["shared.json", "system.json"])


if __name__ == "__main__":
    unittest.main()
