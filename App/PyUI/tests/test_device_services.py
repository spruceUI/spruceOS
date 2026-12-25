"""What DeviceCommon and its helpers make of the CFW's commands: Wi-Fi, Bluetooth, the time zone,
the emulator choice, watched files, and the messages and option lists shell scripts send."""
import json
import os
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

import option_select_ui
from controller.controller_inputs import ControllerInput
from devices import device_common
from devices.bluetooth.bluetooth_command import BluetoothCommand, BluetoothDevice
from devices.device_common import DeviceCommon
from devices.miyoo_trim_common import MiyooTrimCommon
from devices.utils.file_watcher import FileWatcher
from devices.utils.polling_file_watcher import PollingFileWatcher
from devices.wifi.wifi_scanner import WiFiNetwork, WiFiScanner
from devices.wifi.wifi_status import WifiStatus
from menus.language.language import Language
from menus.settings.set_time_menu import SetTimeMenu
from menus.settings.timezone_menu import TimezoneMenu
from option_select_ui import OptionSelectUI
from utils import realtime_message_network_listener
from utils.realtime_message_network_listener import RealtimeMessageNetworkListener
from views.view_type import ViewType


class DeviceServiceTestCase(unittest.TestCase):
    class Model(DeviceCommon):
        """DeviceCommon alone: what a device must supply is given per test."""

        def is_wifi_enabled(self):
            return self.wifi_on

        def get_device_name(self):
            return "TEST_DEVICE"

        def _wifi_status(self):  # without the cache, which every instance shares
            return DeviceCommon._wifi_status.__wrapped__(self)

        def _bluetooth_status(self):
            return DeviceCommon._bluetooth_status.__wrapped__(self)

    Model.__abstractmethods__ = frozenset()

    def setUp(self):
        self.device = object.__new__(self.Model)
        self.device.wifi_on = True
        self.replace(Language, "_data", {})

    def replace(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)


class WifiTest(DeviceServiceTestCase):
    def setUp(self):
        super().setUp()
        self.outputs = {}
        self.device._wifi_cmd = lambda *args, **kwargs: self.outputs.get(args[0])

    def status(self, **values):
        self.outputs["status"] = "junk\n" + "\n".join(f"{k} = {v}" for k, v in values.items())

    def test_signal_strength_steps(self):
        for signal, expected in ((-50, WifiStatus.GREAT), (-51, WifiStatus.GOOD), (-67, WifiStatus.GOOD), (-68, WifiStatus.OKAY),
                                 (-75, WifiStatus.OKAY), (-76, WifiStatus.BAD), ("", WifiStatus.OKAY)):
            with self.subTest(signal):
                self.status(link="connected", signal=signal)
                self.assertEqual(self.device.get_wifi_status(), expected)

    def test_off_unless_enabled_and_connected(self):
        self.status(link="connecting", signal=-40)
        self.assertEqual(self.device.get_wifi_status(), WifiStatus.OFF)
        self.status(link="connected", signal=-40)
        self.device.wifi_on = False
        self.assertEqual(self.device.get_wifi_status(), WifiStatus.OFF)

    def test_link_quality(self):
        for signal, quality in ((-100, 0), (-120, 0), (-75, 35), (-50, 70), (-10, 70)):
            self.status(link="connected", signal=signal)
            self.assertEqual(self.device.get_wifi_connection_quality_info().link_quality, quality)
        self.status(link="connecting", signal=-10)
        self.assertEqual(self.device.get_wifi_connection_quality_info().link_quality, 0)

    def test_ip_text_follows_the_link(self):
        for values, text in (({"link": "connected", "ip": "10.0.0.2"}, "10.0.0.2"), ({"link": "connected"}, "Connecting"),
                             ({"link": "no_radio"}, "Unsupported"), ({"link": "off"}, "Off"),
                             ({"link": "connecting", "ip": "10.0.0.2"}, "Connecting")):
            with self.subTest(values):
                self.status(**values)
                self.assertEqual(self.device.get_ip_addr_text(), text)

    def test_an_unknown_saved_count_counts_as_saved(self):
        for saved, expected in (("0", False), ("1", True), ("many", True)):
            self.status(saved=saved)
            self.assertIs(self.device.wifi_has_saved_network(), expected)
            self.assertEqual(self.device.wifi_pending_text(), "Connecting" if expected else "No network selected")
        self.status(link="off")
        self.assertTrue(self.device.wifi_has_saved_network())

    def test_scan_skips_lines_it_cannot_read(self):
        self.outputs["scan"] = "Home\t-40\t2412\t1\taa:bb\nOpen\t-60\t5180\t0\tcc:dd\nshort\t-1\nBad\tx\t2412\t1\tee:ff\n"
        found = self.device.wifi_scan()
        self.assertEqual([(n.ssid, n.signal_level, n.frequency, n.requires_password(), n.bssid) for n in found],
                         [("Home", -40, 2412, True, "aa:bb"), ("Open", -60, 5180, False, "cc:dd")])
        self.outputs.clear()
        self.assertEqual((self.device.wifi_scan(), self.device.get_wifi_saved_networks()), ([], []))

    def test_connected_network(self):
        self.status(ssid="Home=5G", freq=5180)
        self.assertEqual(self.device.wifi_connected_network(), ("Home=5G", 5180))
        self.status(ssid="", freq="x")
        self.assertEqual(self.device.wifi_connected_network(), (None, None))

    def test_the_password_goes_on_stdin_only(self):
        self.device._wifi_cmd = mock.Mock()
        self.device.wifi_connect("Home", "secret")
        self.device.wifi_connect("Open", None)
        self.assertEqual(self.device._wifi_cmd.call_args_list,
                         [mock.call("connect", stdin_text="Home\nsecret\n"), mock.call("connect", stdin_text="Open\n\n")])


class WifiCommandTest(DeviceServiceTestCase):
    def setUp(self):
        super().setUp()
        self.command = TestSupport.temp_dir(self) / "wifi.sh"
        self.command.write_text("")
        TestSupport.use_pyui_config(self, {"wifiCmd": str(self.command)})
        self.run_command = mock.patch.object(device_common.subprocess, "run").start()
        self.addCleanup(mock.patch.stopall)

    def test_output_or_none(self):
        self.run_command.return_value = SimpleNamespace(returncode=0, stdout="ok")
        self.assertEqual(self.device._wifi_cmd("status"), "ok")
        self.assertEqual(self.run_command.call_args[0][0], [str(self.command), "status"])
        for result in ({"return_value": SimpleNamespace(returncode=1, stdout="ok")}, {"side_effect": OSError("x")}):
            self.run_command.configure_mock(**result)
            with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
                self.assertIsNone(self.device._wifi_cmd("status"))

    def test_no_command_on_this_card(self):
        self.command.unlink()
        self.assertIsNone(self.device._wifi_cmd("status"))
        self.run_command.assert_not_called()


class WiFiScannerTest(unittest.TestCase):
    def setUp(self):
        self.found = []
        self.scanner = WiFiScanner(lambda: self.found, lambda: ("Caf\\xc3\\xa9", 2412), delay=0.01)
        self.addCleanup(self.scanner.stop)

    def network(self, bssid, ssid="Home"):
        return WiFiNetwork(bssid, 2412, -40, "WPA", ssid)

    def test_networks_add_up_by_access_point(self):
        self.found = [self.network("a"), self.network("b")]
        self.scanner._scan_once_internal()
        self.found = [self.network("b"), self.network("c", "Caf\\xc3\\xa9")]
        self.scanner._scan_once_internal()
        self.assertEqual([(n.bssid, n.ssid) for n in self.scanner._networks], [("a", "Home"), ("b", "Home"), ("c", "Café")])

    def test_escaped_names(self):
        self.assertEqual(self.scanner._decode_ssid(r"\xe2\x9c\x93 ok \xff"), "✓ ok \ufffd")
        self.assertEqual(self.scanner.get_connected_ssid(), ("Café", 2412))

    def test_an_unknown_connection(self):
        self.scanner._connected_fn = mock.Mock(side_effect=OSError("x"))
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertEqual(self.scanner.get_connected_ssid(), (None, None))

    def test_the_worker_survives_a_failed_scan_and_stop_forgets_the_list(self):
        scanned = threading.Event()
        results = [OSError("busy"), [self.network("a")]]

        def scan():
            result = results.pop(0) if results else []
            if not results:
                scanned.set()
            if isinstance(result, Exception):
                raise result
            return result

        self.scanner._scan_fn = scan
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.scanner.scan_networks()
            self.assertTrue(scanned.wait(5))
        self.scanner.stop()
        self.assertEqual(self.scanner._networks, [])


class BluetoothTest(DeviceServiceTestCase):
    HEADSET = "AA:BB\t1\t1\tMy\tHeadset"
    PAD = "CC:DD\t0\t0\tPad"

    def command(self, **answers):
        return BluetoothCommand(lambda name, *args, **kwargs: answers.get(name))

    def test_device_lines(self):
        command = self.command(devices=f"{self.HEADSET}\nbroken line\n{self.PAD}")
        command.refresh_devices()
        self.assertEqual(command.scan_devices(), [BluetoothDevice("AA:BB", "My\tHeadset", True), BluetoothDevice("CC:DD", "Pad", False)])
        command._run = lambda *args, **kwargs: None  # a failed command keeps the last list
        command.refresh_devices()
        self.assertEqual(len(command.scan_devices()), 2)

    def test_connect_reports_the_failed_step(self):
        device = BluetoothDevice("AA:BB", "x")
        for answer, expected in (("ok\n", (True, None, None)), ("failed trust timed out", (False, "trust", "timed out")),
                                 ("what", (False, "pair", "what")), (None, (False, "pair", ""))):
            self.assertEqual(self.command(pair=answer).connect(device), expected)

    def test_is_connected(self):
        command = self.command(devices=f"{self.HEADSET}\n{self.PAD}")
        self.assertTrue(command.is_connected(BluetoothDevice("AA:BB", "")))
        self.assertFalse(command.is_connected(BluetoothDevice("CC:DD", "")))
        self.assertFalse(command.is_connected(BluetoothDevice("EE:FF", "")))

    def test_disconnect_and_forget(self):
        command = self.command(disconnect="ok\n", forget="no such device")
        self.assertEqual(command.disconnect(BluetoothDevice("a", "")), (True, "ok"))
        self.assertEqual(command.forget(BluetoothDevice("a", "")), (False, "no such device"))

    def test_top_bar_icon(self):
        self.device.is_bluetooth_enabled = lambda: True
        self.device.refresh_audio_route = mock.Mock()
        for status, icon in (("radio=0", None), ("radio=1", None), ("radio=1\nconnected_icon=audio-headset,audio-card", "audio"),
                             ("radio=1\nconnected_icon=input-gaming", "gamepad"),
                             ("radio=1\nconnected_icon=input-gaming,audio-card", "on")):
            with self.subTest(status):
                self.device._bluetooth_cmd = lambda *args, **kwargs: status
                self.assertEqual(self.device.get_bluetooth_status(), icon)
        self.device.is_bluetooth_enabled = lambda: False
        self.assertIsNone(self.device.get_bluetooth_status())

    def test_the_audio_route_is_refreshed_once_per_change(self):
        self.device.is_bluetooth_enabled = lambda: True
        self.device.refresh_audio_route = mock.Mock()
        self.device._bluetooth_cmd = lambda *args, **kwargs: "radio=1\nconnected=AA\naudio=1"
        self.device.get_bluetooth_status()
        self.device.get_bluetooth_status()
        self.device.refresh_audio_route.assert_called_once()


class EmulatorChoiceTest(DeviceServiceTestCase):
    def options(self, build="64-bit", **ra_build):
        here = {"devices": ["TEST_DEVICE"]}
        return {"raBuild": {**here, "selected": build, **ra_build}, "Emulator_32": {**here, "selected": "core32"},
                "Emulator_64": {**here, "selected": "core64"}, "Emulator": {"selected": "plain"}}

    def test_the_build_picks_the_emulator_list(self):
        self.assertEqual(self.device.get_selected_emulator(self.options("32-bit")), "core32")
        self.assertEqual(self.device.get_selected_emulator(self.options("64-bit")), "core64")

    def test_a_games_own_build_wins(self):
        options = self.options("64-bit", overrides={"a.gb": "32-bit"})
        self.assertEqual(self.device.get_emulator_arch(options, "a.gb"), "Emulator_32")
        self.assertEqual(self.device.get_emulator_arch(options, "b.gb"), "Emulator_64")
        config = mock.Mock(**{"get_menu_options.return_value": options})
        self.device.get_core_for_game(config, "a.gb")
        config.get_effective_menu_selection.assert_called_once_with("Emulator_32", "a.gb")

    def test_no_build_without_the_option_for_this_device(self):
        self.assertIsNone(self.device.get_emulator_arch({}))
        self.assertIsNone(self.device.get_emulator_arch(self.options(devices=["OTHER"])))
        self.assertIsNone(self.device.get_emulator_arch({**self.options(), "Emulator_64": {"devices": ["OTHER"]}}))

    def test_fallbacks(self):
        self.assertEqual(self.device.get_selected_emulator({"Emulator_1": {"devices": ["OTHER"], "selected": "x"},
                                                            "Emulator": {"selected": "plain"}}), "plain")
        self.assertIsNone(self.device.get_selected_emulator({}))
        config = mock.Mock(**{"get_menu_options.return_value": {}, "get_default_emulator.return_value": "default"})
        self.assertEqual(self.device.get_core_for_game(config, "a.gb"), "default")


class TimezoneTest(DeviceServiceTestCase):
    def setUp(self):
        super().setUp()
        self.zones = TestSupport.temp_dir(self)
        for name in ("UTC", "America/New_York", "America/Argentina/Buenos_Aires"):
            (self.zones / name).parent.mkdir(parents=True, exist_ok=True)
            (self.zones / name).write_bytes(b"TZif")
        self.device.get_zoneinfo_dir = lambda: str(self.zones)
        self.device.supports_automatic_timezone = lambda: False
        self.device.system_config = mock.Mock(**{"has_timezone.return_value": True, "get_timezone.return_value": "UTC"})
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        self.tzset = mock.patch.object(device_common.time, "tzset", create=True).start()
        self.addCleanup(mock.patch.stopall)

    def test_apply_points_tz_at_the_file(self):
        self.assertTrue(self.device.apply_timezone("UTC"))
        self.assertEqual(os.environ["TZ"], ":" + os.path.join(str(self.zones), "UTC"))
        self.tzset.assert_called_once()

    def test_an_unknown_zone_changes_nothing(self):
        os.environ["TZ"] = "before"
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertFalse(self.device.apply_timezone("Mars/Base"))
        self.assertEqual(os.environ["TZ"], "before")

    def test_only_a_chosen_zone_is_restored(self):
        self.device.system_config.has_timezone.return_value = False
        self.device.restore_saved_timezone()
        self.tzset.assert_not_called()
        self.device.system_config.has_timezone.return_value = True
        self.device.restore_saved_timezone()
        self.tzset.assert_called_once()

    def test_a_detected_zone_is_applied_once(self):
        self.device._on_shared_timezone_changed()
        self.device._on_shared_timezone_changed()
        self.tzset.assert_called_once()

    def test_the_menu_lists_every_depth_in_order(self):
        self.assertEqual([z.replace(os.sep, "/") for z in TimezoneMenu().list_timezone_files(str(self.zones), False)],
                         ["America/Argentina/Buenos_Aires", "America/New_York", "UTC"])


class SetTimeMenuTest(unittest.TestCase):
    def setUp(self):
        self.menu = object.__new__(SetTimeMenu)  # the constructor reads the clock
        self.menu.__dict__.update(year=2024, month=2, day=29, hour=23, minute=59, second=0)
        self.menu.update_datetime = mock.Mock()

    def test_each_field_wraps(self):
        for field, up, back in (("month", 3, 2), ("day", 1, 29), ("hour", 0, 23), ("minute", 0, 59)):
            with self.subTest(field):
                update = getattr(self.menu, f"update_{field}")
                update(ControllerInput.DPAD_RIGHT)
                self.assertEqual(getattr(self.menu, field), up)
                update(ControllerInput.DPAD_LEFT)
                self.assertEqual(getattr(self.menu, field), back)
        self.menu.month = 12
        self.menu.update_month(ControllerInput.DPAD_RIGHT)
        self.assertEqual(self.menu.month, 1)

    def test_a_shorter_month_keeps_the_date_valid(self):
        for start, field, button, expected in (
                ((2026, 1, 31), "month", ControllerInput.DPAD_RIGHT, (2026, 2, 28)),
                ((2026, 5, 31), "month", ControllerInput.DPAD_LEFT, (2026, 4, 30)),
                ((2024, 2, 29), "year", ControllerInput.DPAD_RIGHT, (2025, 2, 28)),
                ((2024, 2, 29), "year", ControllerInput.DPAD_LEFT, (2023, 2, 28))):
            with self.subTest(start=start, field=field):
                self.menu.year, self.menu.month, self.menu.day = start
                set_dates = []
                self.menu.update_datetime = lambda: set_dates.append((self.menu.year, self.menu.month, self.menu.day))
                getattr(self.menu, f"update_{field}")(button)
                self.assertEqual(set_dates, [expected])

    def test_other_buttons_do_not_set_the_clock(self):
        self.menu.update_year(ControllerInput.A)
        self.menu.update_datetime.assert_not_called()


class LaunchPathTest(unittest.TestCase):
    @mock.patch.object(os, "sep", "/")  # the paths are the device's
    def test_miyoo_path_goes_through_the_emulator_folder(self):
        convert = MiyooTrimCommon.convert_game_path_to_miyoo_path
        path = "/mnt/SDCARD/Roms/GB/Hacks/a.gb"
        self.assertEqual(convert(path, False), "/mnt/SDCARD/Emu/GB/../../Roms/GB/Hacks/a.gb")
        self.assertEqual(convert(path, True), "/media/sdcard0/Emu/GB/../../Roms/GB/Hacks/a.gb")

    def test_a_path_off_the_card_is_unchanged(self):
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertEqual(MiyooTrimCommon.convert_game_path_to_miyoo_path("/other/a.gb", True), "/other/a.gb")

    def test_the_stock_theme_is_replaced_in_place(self):
        path = TestSupport.temp_dir(self) / "system.json"
        path.write_text('{\n\t"vol": 3,\n\t"theme": "/old/",\n\t"x": {"y": 1}\n}')
        MiyooTrimCommon.set_theme(str(path), "/new/theme/")
        self.assertEqual(path.read_text(), '{\n\t"vol": 3,\n\t"theme": "/new/theme/",\n\t"x": {"y": 1}\n}')

    def test_a_missing_stock_theme_is_added(self):
        path = TestSupport.temp_dir(self) / "system.json"
        for config in ({}, {"vol": 3}, {"x": {"y": 1}, "vol": 3}):
            with self.subTest(config):
                path.write_text(json.dumps(config, indent=2))
                MiyooTrimCommon.set_theme(str(path), "/new/theme/")
                self.assertEqual(json.loads(path.read_text()), {**config, "theme": "/new/theme/"})


class PollingFileWatcherTest(unittest.TestCase):
    """The stop event stands in for the clock: each wait runs the next step."""

    def watch(self, path, steps, repeat=False, interval=1.0):
        calls = []
        steps = list(steps)
        stop = mock.Mock()
        stop.is_set.side_effect = lambda: not steps

        def wait(_interval):
            calls.append(callback.call_count)
            steps.pop(0)()

        callback = mock.Mock()
        stop.wait.side_effect = wait
        PollingFileWatcher().watch_file(str(path), callback, interval, repeat, stop)
        return calls

    def test_calls_back_when_the_file_changes_or_appears(self):
        path = TestSupport.temp_dir(self) / "watched"

        def write(mtime):
            path.write_text("x")
            os.utime(path, (mtime, mtime))

        nothing = lambda: None
        self.assertEqual(self.watch(path, [nothing, lambda: write(1000), nothing, lambda: write(2000), path.unlink, nothing, nothing]),
                         [0, 0, 1, 1, 2, 2, 2])

    def test_repeats_for_two_seconds_when_asked(self):
        path = TestSupport.temp_dir(self) / "watched"
        path.write_text("x")
        os.utime(path, (1000, 1000))
        nothing = lambda: None
        self.assertEqual(self.watch(path, [lambda: os.utime(path, (2000, 2000))] + [nothing] * 5, repeat=True), [0, 1, 2, 3, 3, 3])

    def test_the_environment_chooses_the_watcher(self):
        for value, used in (("INOTIFY", "INotifyFileWatcher"), ("POLL", "PollingFileWatcher")):
            with mock.patch.dict(os.environ, {"FILE_WATCH_EVENT_TYPE": value}), \
                    mock.patch(f"devices.utils.file_watcher.{used}") as watcher:
                FileWatcher().start_file_watcher("/x", print)
            watcher.return_value.start_file_watcher.assert_called_once()


class ShellMessageTest(unittest.TestCase):
    def setUp(self):
        self.display = mock.patch.object(realtime_message_network_listener, "Display").start()
        self.progress = mock.patch.object(realtime_message_network_listener.Progress, "get_renderer").start().return_value
        self.progress.percent_from_counts.side_effect = lambda current, total: 100 * int(current) // int(total)
        self.addCleanup(mock.patch.stopall)
        self.listener = RealtimeMessageNetworkListener(50980)

    def send(self, cmd, *args):
        self.listener._handle_ui_message(json.dumps({"cmd": cmd, "args": list(args)}))

    def shown(self):
        return [c.args[0] for c in self.display.display_message.call_args_list]

    def test_messages_and_unknown_commands_are_shown(self):
        self.send("message", "Hello", 5)
        self.send("whatever")
        self.send("whatever", "text")
        self.listener._handle_ui_message('{"cmd": "MESSAGE", "args": "alone"}')
        self.assertEqual(self.shown(), ["Hello 5", "WHATEVER", "text", "alone"])

    def test_plain_text_is_shown_as_it_is(self):
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.listener._handle_ui_message("not json")
        self.assertEqual(self.shown(), ["not json"])

    def test_missing_arguments_are_logged(self):
        for cmd in ("RENDER_IMAGE", "IMAGE_AND_TEXT", "TEXT_WITH_COUNTS", "TEXT_WITH_PERCENTAGE_BAR", "OPTION_LIST", "MESSAGE"):
            with self.subTest(cmd), self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
                self.send(cmd)
        self.assertEqual(self.shown(), [])

    def test_counts_are_drawn_only_when_the_percent_changes(self):
        for current in (1, 1, 2, 200, 200):
            self.send("TEXT_WITH_COUNTS", "Copying", current, 200)
        drawn = [c.args[0].percent for c in self.progress.render_progress.call_args_list]
        self.assertEqual(drawn, [0, 1, 100, 100])

    def test_percentage_bar(self):
        self.send("TEXT_WITH_PERCENTAGE_BAR", "Copying", "42.9", "file.zip")
        self.send("TEXT_WITH_PERCENTAGE_BAR", "Copying", "lots")
        first, second = (c.args[0] for c in self.progress.render_progress.call_args_list)
        self.assertEqual((first.text, first.percent, first.bottom_text), ("Copying", 42, "file.zip"))
        self.assertEqual(second.percent, 0)

    def test_exit_is_ignored_inside_the_menu(self):
        self.listener.hosted = True
        self.send("EXIT_APP")
        self.assertFalse(self.listener.stop_event.is_set())
        self.listener.hosted = False
        self.send("EXIT_APP")
        self.assertTrue(self.listener.stop_event.is_set())

    def test_a_client_may_split_and_join_lines(self):
        connection = mock.MagicMock()
        connection.recv.side_effect = [b"one\ntw", b"o\nthree\n", b"unfinished", b""]
        self.listener._handle_client(connection, "test")
        self.assertEqual([self.listener.message_queue.get_nowait() for _ in range(3)], ["one", "two", "three"])
        self.assertTrue(self.listener.message_queue.empty())


class OptionListTest(unittest.TestCase):
    def setUp(self):
        self.folder = TestSupport.temp_dir(self)
        self.version = self.folder / "version"
        self.version.write_text("4.1.0\n")
        TestSupport.use_pyui_config(self)
        patcher = mock.patch.object(option_select_ui.PyUiConfig, "get_cfw_version_file", return_value=str(self.version))
        patcher.start()
        self.addCleanup(patcher.stop)
        TestSupport.use_device(self, mock.Mock(**{"get_device_names.return_value": ["TEST_DEVICE"]}))

    def test_versions_compare_as_numbers(self):
        meets = OptionSelectUI._version_meets_minimum
        for current, minimum, expected in (("4.10", "4.9", True), ("4.1", "4.1.0", True), ("v4.0.9", "4.1", False),
                                           (None, "1", False), ("4", "", True)):
            self.assertIs(meets(current, minimum), expected, (current, minimum))

    def test_entries_for_other_devices_or_newer_versions_are_dropped(self):
        data = {"a": "1", "b": "2", "c": "3", "devices": {"a": ["TEST_DEVICE"], "b": ["OTHER"]},
                "min_cfw_version": {"a": "4.1", "c": "5"}}
        self.assertEqual({k for k in OptionSelectUI._filter_compatible_entries(data)}, {"a", "devices", "min_cfw_version"})
        self.version.unlink()
        self.assertNotIn("a", OptionSelectUI._filter_compatible_entries(data))

    def options(self, data):
        path = TestSupport.write_json(self.folder / "list.json", data)
        return OptionSelectUI.get_top_level_options_from_json(path, ViewType.TEXT_ONLY)

    def test_slashes_make_submenus(self):
        entries = self.options({"Top": "top.sh", "Sub/One": "one.sh", "Sub/Deep/Two": "two.sh",
                                "descriptions": {"Top": "About top"}, "icons": {"Top": "top.png"}})
        self.assertEqual([(e.get_primary_text(), e.get_description(), e.get_icon()) for e in entries],
                         [("Top", "About top", "top.png"), ("Sub", None, None)])
        with mock.patch.object(OptionSelectUI, "navigate_menu") as navigate:
            entries[1].get_value()(ControllerInput.A)
        self.assertEqual(navigate.call_args.kwargs["menu_dict"], {"One": "one.sh", "Deep": {"Two": "two.sh"}})

    def test_only_a_runs_an_entry(self):
        entry, = self.options({"Top": "top.sh"})
        with mock.patch.object(OptionSelectUI, "_write_result_to_file") as write:
            self.assertIsNone(entry.get_value()(ControllerInput.B))
            write.assert_not_called()
            self.assertEqual(entry.get_value()(ControllerInput.A), "top.sh")
        write.assert_called_once_with("top.sh")

    def test_navigation_returns_the_choice_from_a_submenu(self):
        choice = lambda value, button: SimpleNamespace(get_input=lambda: button, get_selection=lambda: SimpleNamespace(get_value=lambda: value))
        views = [mock.Mock(**{"get_selection.side_effect": picks}) for picks in (
            [choice("Sub", ControllerInput.A), choice("Sub", ControllerInput.A)],
            [choice("One", ControllerInput.B)], [None, choice("One", ControllerInput.A)])]
        with mock.patch.object(option_select_ui.ViewCreator, "create_view", side_effect=views), \
                mock.patch.object(OptionSelectUI, "_write_result_to_file"):
            self.assertEqual(OptionSelectUI.display_menu_ui("t", {"Sub": {"One": "one.sh"}}, "/x", False, ViewType.TEXT_ONLY), "one.sh")


if __name__ == "__main__":
    unittest.main()
