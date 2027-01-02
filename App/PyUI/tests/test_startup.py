"""mainui.py: the order PyUI starts in, the one-shot modes shell scripts use, and how it ends."""
import gc
import io
import json
import logging
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

import mainui
from tests.ui_support import HeadlessUi

import option_select_ui
from devices.device import Device
from menus.games.utils.cheevos_cache_manager import CheevosCacheManager
from utils import button_listener, realtime_message_network_listener, ui_thread_priority
from utils.ui_thread_priority import UiThreadPriority

NO_MODE = dict(msgDisplay=None, msgDisplayTimeMs=None, msgDisplayRealtime=None, msgDisplayRealtimePort=None,
               optionListFile=None, optionListTitle=None, buttonListenerMode=None, startupInitOnly=None)


class MainuiTestCase(unittest.TestCase):
    def patch(self, target, name, value=None, **kwargs):
        value = mock.Mock() if value is None else value
        patcher = mock.patch.object(target, name, value, **kwargs)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def use_device(self):
        device = mock.Mock()
        TestSupport.use_device(self, device)
        return device

    def threads(self):
        """What is started on threads from now on, by name."""
        started = {}

        def thread(target=None, name=None, daemon=None):
            return SimpleNamespace(start=lambda: started.setdefault(name or getattr(target, "__name__", None) or "device", []).append(target))
        self.patch(mainui.threading, "Thread", thread)
        return started

    def args(self, **values):
        return SimpleNamespace(**{**NO_MODE, **values})


class MainTest(MainuiTestCase):
    """main() with every part of PyUI replaced: which are called, and in which order."""

    PARTS = ("verify_config_exists", "PyUiLogger", "PyUiConfig", "UserConfig", "CfwSystemConfig", "Language", "DeviceFactory", "Device",
             "PyUiState", "Theme", "Display", "Controller", "Shutdown", "MainMenu", "start_first_status_reads", "start_background_threads",
             "check_for_button_listener_mode", "check_for_startup_init_only", "check_for_msg_display", "check_for_msg_display_realtime",
             "check_for_msg_display_socket_based", "check_for_option_list_file", "UiThreadPriority")

    SCAN = "Device.get_device().get_game_system_utils().prefetch_active_systems"

    def start(self, *argv, defer_audio=False, opens_on_games=True):
        """Runs main() until the main menu ends PyUI; returns the calls it made."""
        parts = mock.MagicMock()
        for name in self.PARTS:
            self.patch(mainui, name, getattr(parts, name))
        self.device = parts.Device.get_device.return_value
        self.device.defer_startup_audio.return_value = defer_audio
        self.device.screen_width.return_value, self.device.screen_height.return_value = 640, 480
        self.device.get_system_config.return_value.get_theme.return_value = "SPRUCE"
        parts.PyUiConfig.get.return_value = "/themes"
        parts.CfwSystemConfig.get_log_level.return_value = None
        parts.MainMenu.return_value.run_main_menu_selection.side_effect = [None, SystemExit()]
        parts.MainMenu.return_value.opens_on_games.return_value = opens_on_games
        self.patch(sys, "argv", ["mainui.py", "-logDir", "/logs", "-pyUiConfig", "/cfg.json", *argv])
        with self.assertRaises(SystemExit):
            mainui.main()
        self.parts = parts
        return [name for name, _, _ in parts.mock_calls]

    def assertOrder(self, calls, *names):
        places = [calls.index(name) for name in names]
        self.assertEqual(places, sorted(places), dict(zip(names, places)))

    def test_the_menu(self):
        calls = self.start("-device", "TRIMUI_BRICK", "-cfwConfig", "/cfw.json")
        self.assertOrder(calls, "verify_config_exists", "PyUiConfig.init", "UserConfig.reload_config", "CfwSystemConfig.init", "Language.init",
                         "Shutdown.get_shutdown().listen", "DeviceFactory().initialize_device", "Device.get_device().restore_saved_timezone",
                         "PyUiState.init", "start_first_status_reads", "Theme.init", "Display.init", "Display.present", "Theme.convert_theme_if_needed",
                         "Controller.init", "Shutdown.get_shutdown().arm", "Device.get_device().perform_sdcard_ro_check",
                         "MainMenu().build_startup_menu", "start_background_threads", "Display.after_next_present", "Display.next_frame.start",
                         "UiThreadPriority().raise_current_thread",
                         "MainMenu().run_main_menu_selection")
        self.parts.DeviceFactory.return_value.initialize_device.assert_called_once_with("TRIMUI_BRICK", True)
        self.parts.CfwSystemConfig.init.assert_called_once_with("/cfw.json")
        self.parts.Theme.init.assert_called_once_with(os.path.join("/themes", "SPRUCE"), 640, 480, setup_audio=True)
        self.parts.Display.after_next_present.assert_called_once_with(mainui.finish_startup)
        self.assertNotIn("Theme.init_audio", calls)

    def test_the_games_are_scanned_early_only_for_a_first_screen_that_shows_them(self):
        self.assertOrder(self.start(), "Theme.init", self.SCAN, "Display.init")
        self.assertNotIn(self.SCAN, self.start(opens_on_games=False))

    def test_sound_may_wait_for_the_picture(self):
        calls = self.start(defer_audio=True)
        self.assertFalse(self.parts.Theme.init.call_args[1]["setup_audio"])
        self.assertOrder(calls, "Display.init", "Theme.init_audio", "Display.present")

    def test_a_one_shot_mode_starts_only_what_it_shows(self):
        for option in ("-msgDisplay", "-msgDisplayRealtime", "-msgDisplayRealtimePort", "-optionListFile", "-buttonListenerMode"):
            with self.subTest(option):
                gc.disable()
                self.addCleanup(gc.enable)
                calls = self.start(option, "1", defer_audio=True)
                self.assertFalse(self.parts.DeviceFactory.return_value.initialize_device.call_args[0][1])
                self.assertTrue(gc.isenabled())  # these never reach finish_startup
                self.assertFalse({"Shutdown.get_shutdown().listen", "Shutdown.get_shutdown().arm", "start_first_status_reads", "Theme.init_audio", self.SCAN} & set(calls))
                self.assertFalse(self.parts.Theme.convert_theme_if_needed.call_args[1]["apply_options"])

    def test_a_crash_in_a_menu_forgets_the_place_and_ends(self):
        for name in self.PARTS:
            self.patch(mainui, name, mock.MagicMock())
        self.patch(sys, "argv", ["mainui.py", "-logDir", "/logs", "-pyUiConfig", "/cfg.json"])
        mainui.PyUiConfig.get.return_value = mainui.Device.get_device.return_value.get_system_config.return_value.get_theme.return_value = "x"
        mainui.MainMenu.return_value.run_main_menu_selection.side_effect = ValueError("broken menu")
        with self.assertRaises(SystemExit):
            mainui.main()
        mainui.PyUiState.clear.assert_called_once()  # so the next start does not go back into it


class StartupPartsTest(MainuiTestCase):
    def test_a_missing_config_is_the_default_one(self):
        path = TestSupport.temp_dir(self) / "Saves" / "py-ui-config.json"
        mainui.verify_config_exists(str(path))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), json.loads((TestSupport.MAIN_UI / "config.json").read_text(encoding="utf-8")))
        path.write_text('{"mine": 1}')
        mainui.verify_config_exists(str(path))
        self.assertEqual(path.read_text(), '{"mine": 1}')

    def test_the_lists_are_read_from_the_devices_paths(self):
        device = self.use_device()
        for manager, path in (("FavoritesManager", device.get_favorites_path), ("RecentsManager", device.get_recents_path),
                              ("CollectionsManager", device.get_collections_path), ("AppsManager", device.get_apps_config_path)):
            initialize = self.patch(getattr(mainui, manager), "initialize")
            self.addCleanup(lambda initialize=initialize, path=path: initialize.assert_called_once_with(path.return_value))
        switcher = self.patch(mainui.CustomGameSwitcherListManager, "initialize")
        mainui.background_startup()
        switcher.assert_called_once()

    def test_background_work(self):
        device, started = self.use_device(), self.threads()
        listen = self.patch(mainui.AudioReopenSignal, "listen")
        mainui.start_background_threads()
        targets = [target for group in started.values() for target in group]
        self.assertCountEqual(targets, [device.perform_startup_tasks, mainui.background_startup, device.watch_audio_route, device.apply_audio_idle_release])
        listen.assert_called_once_with(device.get_audio_system.return_value.audio_reopen)

    def test_after_the_first_frame(self):
        device, started = self.use_device(), self.threads()
        cheevos = self.patch(CheevosCacheManager, "initialize")
        opens_on_games = self.patch(mainui.MainMenu, "opens_on_games", mock.Mock(return_value=True))
        scan = device.get_game_system_utils.return_value.prefetch_active_systems
        gc.disable()
        self.addCleanup(gc.enable)
        mainui.finish_startup()
        self.assertCountEqual([target for group in started.values() for target in group],
                              [device.set_cpu_normal, mainui.run_first_frame_cmd, mainui.save_startup_files_and_preload_menus])
        cheevos.assert_called_once()
        self.assertTrue(gc.isenabled())
        scan.assert_not_called()  # done before the frame
        opens_on_games.return_value = False
        mainui.finish_startup()
        scan.assert_called_once_with()

    def test_the_startup_list_is_saved_before_the_menus_are_preloaded(self):
        calls = mock.Mock()
        self.patch(mainui, "StartupFiles", calls.files)
        self.patch(mainui, "MenuPreloader", calls.menus)
        mainui.save_startup_files_and_preload_menus()
        self.assertEqual(calls.mock_calls, [mock.call.files(), mock.call.files().save(), mock.call.menus(), mock.call.menus().preload()])

    def test_importing_mainui_leaves_garbage_collection_on(self):
        # Apps import it for initialize_device and have no first frame to turn it back on.
        self.assertTrue(gc.isenabled())

    def test_the_first_status_reads_are_off_the_ui_thread(self):
        device, started = self.use_device(), self.threads()
        mainui.start_first_status_reads()
        self.assertEqual(started, {"RadioStatus": [device.begin_first_status_reads.return_value],
                                   "BatteryStatus": [device.read_first_battery_status]})
        device.begin_first_status_reads.return_value.assert_not_called()
        device.read_first_battery_status.assert_not_called()

    def test_the_cfws_held_back_work(self):
        script = TestSupport.temp_dir(self) / "after.sh"
        popen = self.patch(mainui.subprocess, "Popen")
        for command in (None, str(script)):  # none set, and not on this card
            TestSupport.use_pyui_config(self, {"firstFrameCmd": command})
            mainui.run_first_frame_cmd()
        popen.assert_not_called()
        script.write_text("")
        mainui.run_first_frame_cmd()
        self.assertEqual((popen.call_args[0][0], popen.call_args[1]["start_new_session"]), ([str(script)], True))
        popen.side_effect = OSError()
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            mainui.run_first_frame_cmd()

    def test_the_drivers_are_listed(self):
        HeadlessUi(self)
        with self.assertLogs(TestSupport.LOGGER_NAME, level="INFO") as logged:
            mainui.log_renderer_info()
        self.assertTrue(any("software" in line for line in logged.output))


class OneShotModeTest(MainuiTestCase):
    def ends(self, function, **args):
        with self.assertRaises(SystemExit) as ended:
            function(self.args(**args))
        self.assertIn(ended.exception.code, (None, 0))

    def test_nothing_asked_for(self):
        self.use_device()
        for function in (mainui.check_for_msg_display, mainui.check_for_msg_display_realtime, mainui.check_for_msg_display_socket_based,
                         mainui.check_for_option_list_file, mainui.check_for_button_listener_mode, mainui.check_for_startup_init_only):
            self.assertIsNone(function(self.args()))
        Device.get_device().startup_init.assert_not_called()

    def test_a_message(self):
        show = self.patch(mainui.Display, "display_message")
        for time_ms, expected in ((None, 2000), ("500", 500)):
            self.ends(mainui.check_for_msg_display, msgDisplay="Hello", msgDisplayTimeMs=time_ms)
            show.assert_called_with("Hello", expected)
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.ends(mainui.check_for_msg_display, msgDisplay="Hello", msgDisplayTimeMs="soon")
        show.assert_called_with("Hello", 2000)
        show.side_effect = OSError()
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.ends(mainui.check_for_msg_display, msgDisplay="Hello")

    def test_messages_from_a_pipe(self):
        message, image = self.patch(mainui.Display, "display_message"), self.patch(mainui.Display, "display_image")
        pick = self.patch(option_select_ui.OptionSelectUI, "display_option_list")
        self.patch(sys, "stdin", io.StringIO("Copying\nRENDER_IMAGE: /a b.png\nOPTION_LIST: /list.json\nEXIT_APP\nNever shown\n"))
        self.ends(mainui.check_for_msg_display_realtime, msgDisplayRealtime="1")
        message.assert_called_once_with("Copying")
        image.assert_called_once_with("/a b.png")
        pick.assert_called_once_with("", "/list.json", False)
        self.patch(sys, "stdin", io.StringIO("Copying\n"))
        message.side_effect = OSError()
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.ends(mainui.check_for_msg_display_realtime, msgDisplayRealtime="1")

    def test_messages_from_a_port(self):
        listener = self.patch(realtime_message_network_listener, "RealtimeMessageNetworkListener")
        mainui.check_for_msg_display_socket_based(self.args(msgDisplayRealtimePort="50980"))
        listener.assert_called_once_with("50980")
        listener.return_value.start.assert_called_once()

    def test_an_option_list(self):
        pick = self.patch(option_select_ui.OptionSelectUI, "display_option_list")
        mainui.check_for_option_list_file(self.args(optionListFile="/list.json", optionListTitle="Pick"))
        pick.assert_called_once_with("Pick", "/list.json", True)

    def test_buttons(self):
        listener = self.patch(button_listener, "ButtonListener")
        with mock.patch.object(sys, "stdout", io.StringIO()):
            mainui.check_for_button_listener_mode(self.args(buttonListenerMode="1"))
        listener.return_value.start.assert_called_once()

    def test_start_up_only(self):
        device = self.use_device()
        with mock.patch.object(sys, "stdout", io.StringIO()):
            self.ends(mainui.check_for_startup_init_only, startupInitOnly="1")
        device.startup_init.assert_called_once_with(include_wifi=False)


class EndTest(MainuiTestCase):
    def test_sigterm_ends_it(self):
        with self.assertRaises(SystemExit):
            mainui.sigterm_handler(15, None)

    def test_ending_waits_for_threads_that_save(self):
        ended = []
        main = object()
        saving = SimpleNamespace(daemon=False, join=lambda: ended.append("saving"))
        watching = SimpleNamespace(daemon=True, join=lambda: ended.append("watching"))
        self.patch(mainui.threading, "main_thread", lambda: main)
        self.patch(mainui.threading, "enumerate", lambda: [main, saving, watching])
        self.patch(logging, "shutdown", lambda: ended.append("log"))
        self.patch(os, "_exit", lambda code: ended.append(code))
        self.patch(mainui.PyUiState.writer, "flush", lambda: ended.append("state"))
        mainui.exit_without_teardown()
        self.assertEqual(ended, ["saving", "state", "log", 0])


class UiThreadPriorityTest(MainuiTestCase):
    def raise_it(self, **overrides):
        """What it asks of the system, which need not be Linux here."""
        calls = []
        system = dict(SCHED_RESET_ON_FORK=0x40000000, SCHED_OTHER=0, PRIO_PROCESS=0, sched_param=lambda value: value,
                      sched_setscheduler=lambda *args: calls.append(("scheduler", *args)),
                      setpriority=lambda *args: calls.append(("priority", *args)))
        system.update(overrides)
        with mock.patch.object(ui_thread_priority, "os", SimpleNamespace(**system)):
            UiThreadPriority().raise_current_thread()
        return calls

    def test_what_it_starts_keeps_the_normal_priority(self):
        self.assertEqual(self.raise_it(), [("scheduler", 0, 0x40000000, 0), ("priority", 0, 0, UiThreadPriority.NICE)])

    def test_it_is_not_raised_if_that_would_be_passed_on(self):
        self.assertEqual(self.raise_it(sched_setscheduler=mock.Mock(side_effect=PermissionError)), [])

    def test_other_systems(self):
        with mock.patch.object(ui_thread_priority, "os", SimpleNamespace()):
            UiThreadPriority().raise_current_thread()


if __name__ == "__main__":
    unittest.main()
