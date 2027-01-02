"""What DeviceCommon and its helpers make of the CFW's commands: Wi-Fi, Bluetooth, the time zone,
the emulator choice, watched files, and the messages and option lists shell scripts send."""
import json
import os
import socket
import subprocess
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

import option_select_ui
from controller.controller import Controller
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
        self.device.supports_wifi = lambda: True
        self.device.is_bluetooth_enabled = lambda: False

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

    def test_the_first_frame_does_not_wait_for_the_first_read(self):
        self.status(link="connected", signal=-40)
        redraw = mock.Mock()
        self.replace(Controller, "request_redraw", redraw)
        read = self.device.begin_first_status_reads()
        with mock.patch.object(self.device, "_wifi_status", side_effect=AssertionError("waited")):
            self.assertEqual(self.device.get_wifi_status(), WifiStatus.OFF)
        redraw.assert_not_called()
        read()
        redraw.assert_called_once_with()
        self.assertEqual(self.device.get_wifi_status(), WifiStatus.GREAT)

    def test_a_first_read_that_fails_does_not_leave_it_off(self):
        self.status(link="connected", signal=-40)
        self.replace(Controller, "request_redraw", mock.Mock())
        read = self.device.begin_first_status_reads()
        with mock.patch.object(self.device, "_wifi_status", side_effect=OSError()), self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            read()
        self.assertEqual(self.device.get_wifi_status(), WifiStatus.GREAT)

    def test_bluetooth_is_not_waited_for_either(self):
        self.replace(Controller, "request_redraw", mock.Mock())
        self.device.refresh_audio_route = mock.Mock()
        self.device.is_bluetooth_enabled = lambda: True
        self.device._bluetooth_status = mock.Mock(return_value={"radio": "1", "connected_icon": "audio-card"})
        read = self.device.begin_first_status_reads()
        self.assertIsNone(self.device.get_bluetooth_status())
        self.device._bluetooth_status.assert_not_called()
        # One that fails does not keep the others from being read
        with mock.patch.object(self.device, "supports_wifi", side_effect=OSError()), self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            read()
        self.device._bluetooth_status.assert_called_once()
        self.assertEqual(self.device.get_bluetooth_status(), "audio")

    def test_bluetooth_that_is_off_is_not_read(self):
        self.replace(Controller, "request_redraw", mock.Mock())
        self.device._bluetooth_status = mock.Mock()
        self.device.begin_first_status_reads()()
        self.device._bluetooth_status.assert_not_called()

    def test_the_icon_needs_wifi_to_be_on_and_there(self):
        for on, there in ((True, True), (True, False), (False, True)):
            self.device.wifi_on = on
            self.device.supports_wifi = mock.Mock(return_value=there)
            self.assertIs(self.device.shows_wifi(), on and there)
            self.assertEqual(self.device.supports_wifi.call_count, int(on))  # it may run a command

    def test_the_battery_is_read_early(self):
        self.device.get_battery_percent = mock.Mock(side_effect=OSError())
        self.device.get_charge_status = mock.Mock()
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.device.read_first_battery_status()
        self.device.get_charge_status.assert_called_once_with()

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


class BluetoothSwitchCommandTest(DeviceServiceTestCase):
    def test_output_or_none(self):
        command = TestSupport.temp_dir(self) / "bluetooth.sh"
        TestSupport.use_pyui_config(self, {"bluetoothCmd": str(command)})
        with mock.patch.object(device_common.subprocess, "run") as run:
            self.assertIsNone(self.device._bluetooth_cmd("status"))
            run.assert_not_called()  # not on this card
            command.write_text("")
            run.return_value = SimpleNamespace(returncode=0, stdout="radio=1")
            self.assertEqual(self.device._bluetooth_cmd("pair", "AA", timeout=90), "radio=1")
            self.assertEqual((run.call_args[0][0], run.call_args[1]["timeout"]), ([str(command), "pair", "AA"], 90))
            for result in ({"return_value": SimpleNamespace(returncode=1, stdout="ok")}, {"side_effect": OSError("x")}):
                run.configure_mock(**result)
                with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
                    self.assertIsNone(self.device._bluetooth_cmd("status"))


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

    def test_startup_does_not_wait_to_know_whether_there_is_wifi(self):
        answer, watched = threading.Event(), threading.Event()
        self.addCleanup(answer.set)
        self.device.supports_automatic_timezone = lambda: answer.wait(10)
        self.device._watch_shared_timezone = watched.set
        self.device.restore_saved_timezone()
        self.tzset.assert_called_once()  # the saved zone is there already
        self.assertFalse(watched.is_set())
        answer.set()
        self.assertTrue(watched.wait(10))

    def test_a_zone_saved_before_the_watch_began_is_applied(self):
        self.device.supports_automatic_timezone = lambda: True
        self.device._watch_shared_timezone = mock.Mock()
        self.device._follow_automatic_timezone()
        self.device._watch_shared_timezone.assert_called_once_with()
        self.tzset.assert_called_once()

    def test_a_detected_zone_is_applied_once(self):
        self.device._on_shared_timezone_changed()
        self.device._on_shared_timezone_changed()
        self.tzset.assert_called_once()

    def test_the_menu_lists_every_depth_in_order(self):
        self.assertEqual([z.replace(os.sep, "/") for z in TimezoneMenu().list_timezone_files(str(self.zones), False)],
                         ["America/Argentina/Buenos_Aires", "America/New_York", "UTC"])

    def test_the_menu_saves_and_applies(self):
        self.device.apply_timezone = mock.Mock()
        config = SimpleNamespace(set_timezone=mock.Mock())
        self.device.get_system_config = lambda: config
        for choice, calls in ((None, 0), ("Asia/Tokyo", 1)):
            with mock.patch.object(TimezoneMenu, "ask_user_for_timezone", return_value=choice):
                self.device.prompt_timezone_update()
            self.assertEqual((config.set_timezone.call_count, self.device.apply_timezone.call_count), (calls, calls))
        self.device.supports_timezone_setting = lambda: False
        with mock.patch.object(TimezoneMenu, "ask_user_for_timezone") as ask:
            self.device.prompt_timezone_update()
        ask.assert_not_called()

    def test_the_file_a_detected_zone_comes_in_is_watched(self):
        path = TestSupport.temp_dir(self) / "shared.json"
        config = SimpleNamespace(shared_config_path=lambda: str(path), _read_shared=lambda: {"a": 1},
                                 _write_shared=lambda data: path.write_text(json.dumps(data)))
        self.device.get_system_config = lambda: config
        with mock.patch.object(FileWatcher, "start_file_watcher") as watch:
            self.device._watch_shared_timezone()
            self.assertEqual((path.read_text(), watch.call_args[0]), ('{"a": 1}', (str(path), self.device._on_shared_timezone_changed)))
            config.shared_config_path = lambda: None
            self.device._watch_shared_timezone()
            watch.assert_called_once()
            config.shared_config_path = mock.Mock(side_effect=OSError())
            with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
                self.device._watch_shared_timezone()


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

    def test_a_file_already_there_is_called_back_for_once(self):
        # A change between the caller's own read of it and the first look would be missed.
        path = TestSupport.temp_dir(self) / "watched"
        path.write_text("x")
        nothing = lambda: None
        self.assertEqual(self.watch(path, [nothing] * 3, repeat=True), [1, 1, 1])

    def test_a_change_within_the_same_file_time_is_noticed(self):
        path = TestSupport.temp_dir(self) / "watched"

        def write(text):
            path.write_text(text)
            os.utime(path, (1000, 1000))

        write("day")
        self.assertEqual(self.watch(path, [lambda: write("night"), lambda: None]), [1, 2])

    def test_a_failing_callback_does_not_end_the_watching(self):
        path = TestSupport.temp_dir(self) / "watched"
        path.write_text("x")
        callback = mock.Mock(side_effect=RuntimeError("half a file"))
        stop = mock.Mock()
        stop.is_set.side_effect = [False, False, True]
        stop.wait.side_effect = lambda _interval: path.write_text("longer")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            PollingFileWatcher().watch_file(str(path), callback, 1.0, False, stop)
        self.assertEqual(callback.call_count, 2)

    def test_repeats_for_two_seconds_when_asked(self):
        path = TestSupport.temp_dir(self) / "watched"
        path.write_text("x")
        os.utime(path, (1000, 1000))
        nothing = lambda: None
        self.assertEqual(self.watch(path, [lambda: os.utime(path, (2000, 2000))] + [nothing] * 5, repeat=True), [1, 2, 3, 4, 4, 4])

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

    def test_pictures(self):
        self.send("RENDER_IMAGE", "/a b.png")
        self.assertEqual(self.display.display_image.call_args[0], ("/a b.png",))
        self.send("IMAGE_AND_TEXT", "/a.png", "Wait", 50, "40", 80)
        self.assertEqual(self.display.render_image_and_text.call_args[1],
                         {"image_path": "/a.png", "text": "Wait", "height_percent": 50, "image_y_percent": 40, "text_y_percent": 80})
        self.display.present.assert_called_once()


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


class SharedDeviceTestCase(DeviceServiceTestCase):
    """DeviceCommon with settings of its own, commands that are only noted, and no screen."""

    def setUp(self):
        super().setUp()
        self.folder = TestSupport.temp_dir(self)
        self.settings = TestSupport.write_json(self.folder / "system.json", {"backlight": 5, "vol": 4})
        self.device._load_system_config(str(self.settings), self.settings)
        self.applied = []
        for level in ("lumination", "brightness", "contrast", "saturation", "hue"):
            setattr(self.device, f"_set_{level}_to_config", lambda level=level: self.applied.append(level))
        self.device.screen_width, self.device.screen_height = lambda: 640, lambda: 480
        self.commands, self.answers = [], {}
        self.replace(device_common.subprocess, "run", self.run_command)
        self.started = []
        self.replace(device_common.threading, "Thread", lambda target=None, **kwargs: SimpleNamespace(start=lambda: self.started.append(target)))

    def run_command(self, args, **kwargs):
        self.commands.append(list(args))
        answer = self.answers.get(args[-1], "")
        if isinstance(answer, Exception):
            raise answer
        code, out = answer if isinstance(answer, tuple) else (0, answer)
        return SimpleNamespace(returncode=code, stdout=out)

    def config(self, **values):
        TestSupport.use_pyui_config(self, values)

    def saved(self, key):
        return json.loads(self.settings.read_text())[key]


class PowerTest(SharedDeviceTestCase):
    def setUp(self):
        super().setUp()
        self.device.power_off_cmd, self.device.reboot_cmd = lambda: "poweroff", lambda: "reboot"
        self.ran = []
        self.device.run_cmd = lambda args, dir=None, is_power_cmd=False: self.ran.append((args, is_power_cmd))
        self.farewell = mock.Mock()
        self.replace(device_common.Display, "present_farewell", self.farewell)

    def test_the_cfws_command_or_the_devices_own(self):
        self.config(poweroffCmd="/x/off.sh", rebootCmd="/x/again.sh")
        self.device.power_off()
        self.device.reboot()
        self.config(poweroffCmd=None, rebootCmd="")
        self.device.power_off()
        self.device.reboot()
        self.assertEqual(self.ran, [(["/x/off.sh"], True), (["/x/again.sh"], True), (["poweroff"], True), (["reboot"], True)])
        self.assertEqual(self.farewell.call_count, 2)  # only powering off says goodbye

    def ask(self, *presses):
        """What the power down question shows and does when these buttons are pressed."""
        from controller.controller import Controller
        from themes.theme import Theme
        texts, presses = [], list(presses)
        self.replace(Theme, "text_color", mock.Mock())
        for name in ("clear", "present"):
            self.replace(device_common.Display, name, mock.Mock())
        self.replace(device_common.Display, "render_text_centered", lambda text, *args, **kwargs: texts.append(text))
        self.replace(Controller, "get_input", lambda: True)
        self.replace(Controller, "last_input", lambda: presses[0])

        def present():
            if len(texts) > 2:
                presses.pop(0)
        self.replace(device_common.Display, "present", present)
        self.device.prompt_power_down()
        return texts[1]

    def test_the_question(self):
        self.device.power_off, self.device.reboot = mock.Mock(), mock.Mock()
        self.assertIn("X = Reboot", self.ask(ControllerInput.B))
        self.assertEqual((self.device.power_off.called, self.device.reboot.called), (False, False))
        self.ask(ControllerInput.A, ControllerInput.B)
        self.device.power_off.assert_called_once()
        self.ask(ControllerInput.X, ControllerInput.B)
        self.device.reboot.assert_called_once()

    def test_no_reboot_on_a_device_that_cannot(self):
        self.device.reboot_cmd, self.device.reboot = lambda: None, mock.Mock()
        self.assertNotIn("Reboot", self.ask(ControllerInput.X, ControllerInput.B))
        self.device.reboot.assert_not_called()

    def test_leaving_flushes_to_the_card(self):
        steps = []
        self.replace(device_common.Display, "deinit_display", lambda: steps.append("screen"))
        with mock.patch.object(os, "sync", lambda: steps.append("sync"), create=True), self.assertRaises(SystemExit):
            self.device.exit_pyui()
        self.assertEqual(steps, ["screen", "sync"])


class LevelsTest(SharedDeviceTestCase):
    def test_a_step_up_or_down_is_saved_and_applied_within_limits(self):
        for level, key, low, high in (("lumination", "backlight", 0, 10), ("brightness", "brightness", 0, 20), ("contrast", "contrast", 1, 20),
                                      ("saturation", "saturation", 0, 20), ("hue", "hue", 0, 20)):
            for step, start, expected in (("raise", high - 1, high), ("raise", high, high), ("lower", low + 1, low), ("lower", low, low)):
                with self.subTest(level=level, step=step, start=start):
                    getattr(self.device.system_config, f"set_{key}")(start)
                    self.device.system_config.save_config()
                    del self.applied[:]
                    getattr(self.device, f"{step}_{level}")()
                    self.assertEqual((self.saved(key), getattr(self.device, level)()), (expected, expected))
                    self.assertEqual(self.applied, [level] if start != expected else [])

    def test_the_hardware_scale(self):
        scale = [self.device.map_backlight_from_10_to_full_255(level) for level in range(11)]
        self.assertEqual(scale, sorted(set(scale)))  # every step is brighter than the last
        self.assertEqual((scale[0], scale[10]), (1, 255))
        self.assertEqual(self.device.map_backlight_from_10_to_full_255(0, min_level=9), 9)

    def test_another_display_profile_applies_every_level(self):
        for name in ("brightness", "contrast", "saturation", "hue"):
            setattr(self.device, f"supports_{name}_calibration", lambda: True)
        self.device.set_display_profile("night")
        self.assertEqual(sorted(self.applied), ["brightness", "contrast", "hue", "lumination", "saturation"])
        self.assertEqual((self.device.display_profile(), self.saved("display_profile")), ("night", "night"))

    def test_the_screensaver_dims_and_restores(self):
        self.assertTrue(self.device.dim_backlight_for_screensaver())
        self.assertEqual((self.device.lumination(), self.saved("backlight")), (1, 5))  # the user's level stays in the file
        self.device.restore_backlight_after_screensaver()
        self.assertEqual((self.device.lumination(), self.saved("backlight"), self.applied), (5, 5, ["lumination"] * 2))

    def test_the_screensaver_leaves_a_dim_screen(self):
        self.device.system_config.set_backlight(1)
        self.device.system_config.save_config()
        self.assertFalse(self.device.dim_backlight_for_screensaver())
        self.assertEqual(self.applied, [])
        del self.device._set_lumination_to_config
        self.assertFalse(self.device.dim_backlight_for_screensaver())  # a device with no backlight to set

    def test_the_colour_balance_is_saved(self):
        for colour in ("red", "green", "blue"):
            getattr(self.device, f"set_disp_{colour}")(77)
            self.assertEqual((getattr(self.device, f"get_disp_{colour}")(), self.saved(f"disp_{colour}")), (77, 77))


class RadioSwitchTest(SharedDeviceTestCase):
    def test_wifi_is_saved_then_applied(self):
        self.device._wifi_cmd = mock.Mock()
        for switch, value in (("enable_wifi", 1), ("disable_wifi", 0)):
            getattr(self.device, switch)()
            self.assertEqual(self.saved("wifi"), value)
            self.assertEqual(self.device._wifi_cmd.call_args[0], ("apply",))

    def test_a_change_is_followed_closely(self):
        with mock.patch.object(DeviceCommon._wifi_status, "force_refresh") as refresh:
            self.device.note_wifi_change(settle_seconds=60)
        refresh.assert_called_once()
        self.assertAlmostEqual(self.device._wifi_settle_until, device_common.time.time() + 60, delta=5)

    def test_bluetooth_is_saved_and_the_last_switch_wins(self):
        done = []
        self.device._bluetooth_status = mock.Mock()
        self.device.refresh_audio_route = lambda: done.append("route")

        def command(*args, **kwargs):
            done.append(self.device.is_bluetooth_enabled())
            if len(done) == 1:
                self.device.disable_bluetooth()  # pressed again while the radio comes up

        self.device._bluetooth_cmd = command
        self.device.enable_bluetooth()
        self.assertEqual(self.saved("bluetooth"), 1)
        worker, = self.started
        worker()
        self.assertEqual((done, len(self.started)), ([True, "route", False, "route"], 1))
        self.device.enable_bluetooth()
        self.assertEqual(len(self.started), 2)  # the first worker has ended

    def test_the_scanner_needs_a_radio(self):
        for status, there in (("radio=1\n", True), ("radio=0\n", False), (None, False)):
            self.device.__dict__.pop("_bluetooth_scanner", None)
            self.device._bluetooth_cmd = lambda *args: status
            self.assertEqual(self.device.get_bluetooth_scanner() is not None, there)

    def test_wifi_without_a_wifi_command(self):
        from tests.device_support import FakeHost
        host = FakeHost(self)
        self.config(wifiCmd=None)
        self.device.wifi_on = False
        self.assertEqual(self.device._wifi_status(), {"radio": "1", "saved": "1", "link": "off"})
        self.device.wifi_on = True
        host.answers["ip"] = OSError()
        self.assertEqual(self.device._wifi_status()["link"], "error")
        host.answers["ip"] = "3: wlan0: <UP>\n"
        self.assertEqual(self.device.get_ip_addr_text(), "Connecting")
        host.answers["ip"] = "3: wlan0: <UP>\n    inet 10.0.0.7/24 brd 10.0.0.255\n"
        self.assertEqual((self.device.get_ip_addr_text(), self.device.get_wifi_status()), ("10.0.0.7", WifiStatus.OKAY))
        host.write("/proc/net/wireless", "Inter-| sta\n face |\n wlan0: 0000   58.  -52.  -256        0\n")
        self.assertEqual((self.device._wifi_signal_dbm(), self.device.get_wifi_status()), (-52, WifiStatus.GOOD))

    def test_the_wifi_scanner_asks_this_device(self):
        scanner = self.device.get_new_wifi_scanner()
        self.assertEqual((scanner._scan_fn, scanner._connected_fn), (self.device.wifi_scan, self.device.wifi_connected_network))


class AudioRouteTest(SharedDeviceTestCase):
    def setUp(self):
        super().setUp()
        self.config(btAudioDeviceCmd="/x/route.sh", audioOptionCmd="/x/option.sh", usbAudioSupportedCmd="/x/usb.sh",
                    usbAudioRoutePath=str(self.folder / "route"))
        self.audio = mock.Mock()
        self.device.get_audio_system = lambda: self.audio
        from themes.theme import Theme
        self.replace(Theme, "bgm_setting_changed", mock.Mock())
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        os.environ.pop("AUDIODEV", None)

    def route(self, answer, **kwargs):
        self.answers["/x/route.sh"] = answer
        self.audio.reset_mock()
        self.device._refresh_audio_route(**kwargs)
        return os.environ.get("AUDIODEV"), self.audio.audio_reopen.called

    def test_the_output_follows_the_headset(self):
        self.assertEqual(self.route("log line\nbluealsa:DEV=AA\n"), ("bluealsa:DEV=AA", True))
        self.assertEqual(self.route("bluealsa:DEV=AA\n"), ("bluealsa:DEV=AA", False))
        self.assertEqual(self.route("bluealsa:DEV=AA\n", reopen=True), ("bluealsa:DEV=AA", True))
        for failure in ((1, "junk"), OSError("gone")):
            self.assertEqual(self.route(failure), ("bluealsa:DEV=AA", False))
        self.assertEqual(self.route(""), (None, True))
        self.config(btAudioDeviceCmd=None)
        self.assertEqual(self.route("other"), (None, False))

    def test_it_is_asked_for_off_the_ui_thread(self):
        self.device.refresh_audio_route()
        self.assertEqual((self.started, self.commands), ([self.device._refresh_audio_route], []))

    def test_options_are_the_scripts_exit_status(self):
        for answer, expected in (((0, ""), True), ((1, ""), False), (OSError(), False)):
            self.answers["defer-startup"] = self.answers["idle-release"] = answer
            self.audio.reset_mock()
            self.assertEqual(self.device.defer_startup_audio(), expected)
            self.device.apply_audio_idle_release()
            self.assertEqual(self.audio.set_idle_release.called, expected)
        self.answers["idle-release"] = (0, "")
        self.audio = object()  # a back end that cannot
        self.device.apply_audio_idle_release()
        self.config(audioOptionCmd=None)
        self.assertFalse(self.device.defer_startup_audio())

    def test_usb_sound_cards_are_followed_where_supported(self):
        class Enough(Exception):
            pass

        def watch(*routes):
            """The reopens while the route file holds each of these in turn, one a second."""
            routes, reopened = list(routes), []

            def sleep(_seconds):
                if not routes:
                    raise Enough()
                text = routes.pop(0)
                path = self.folder / "route"
                path.unlink(missing_ok=True)
                if text is not None:
                    path.write_text(text)

            self.device._refresh_audio_route = lambda reopen: reopened.append(reopen)
            with mock.patch.object(device_common.time, "sleep", sleep):
                try:
                    self.device.watch_audio_route()
                except Enough:
                    return reopened
            return None

        self.assertEqual(watch(None, "card1 2", "card1 2", "card1 7", None, None), [True] * 3)
        for answer in ((1, ""), OSError()):
            self.answers["/x/usb.sh"] = answer
            self.assertIsNone(watch("card1 2"))
        self.config(usbAudioSupportedCmd=None)
        self.assertIsNone(watch("card1 2"))


class SharedAnswersTest(SharedDeviceTestCase):
    def test_a_damaged_settings_file_is_set_aside(self):
        default = TestSupport.write_json(self.folder / "default.json", {"vol": 9})
        for text, backup in (("{", True), ("", False)):  # an empty file is simply filled in
            self.settings.write_text(text)
            saved_aside = self.folder / "system.json.bak"
            saved_aside.unlink(missing_ok=True)
            self.device._load_system_config(str(self.settings), default)
            self.assertEqual((self.device.system_config.get_volume(), saved_aside.exists()), (45, backup))

    def test_a_read_only_card_is_reported(self):
        self.assertFalse(self.device.is_filesystem_read_only(str(self.folder)))
        self.assertEqual([p.name for p in self.folder.iterdir()], ["system.json"])
        self.assertTrue(self.device.is_filesystem_read_only(str(self.folder / "missing")))
        for read_only in (True, False):
            self.device.is_filesystem_read_only = lambda path: read_only
            with mock.patch.object(device_common.Display, "display_message") as message:
                self.device.perform_sdcard_ro_check()
            self.assertEqual(message.called, read_only)

    def test_the_clock(self):
        self.device.sync_hw_clock()
        self.assertEqual(self.commands, [["hwclock", "-w", "-u"]])
        self.answers["-u"] = OSError()
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.device.sync_hw_clock()

    def test_the_processor(self):
        script = self.folder / "cpu.sh"
        self.config(cpuModeCmd=str(script))
        self.device.set_cpu_low_power()
        self.assertEqual(self.commands, [])  # not on this card
        script.write_text("")
        self.device.set_cpu_low_power()
        self.device.set_cpu_normal()
        self.assertEqual(self.commands, [[str(script), "powersave"], [str(script), "smart"]])
        self.answers["smart"] = OSError()
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            self.device.set_cpu_normal()

    def test_the_input_node_by_name(self):
        from tests.device_support import FakeHost
        host = FakeHost(self)
        self.assertEqual(DeviceCommon.input_event_path("PAD", "/dev/input/event3"), "/dev/input/event3")
        host.write("/proc/bus/input/devices",
                   'I: Bus=3\nN: Name="PAD remote"\nH: Handlers=kbd event3\n\nI: Bus=0\nN: Name="PAD"\nH: Handlers=js0 event4\n\nN: Name="ODD"\nH: Handlers=kbd\n')
        self.assertEqual([DeviceCommon.input_event_path(name, "default") for name in ("PAD", "ODD", "NONE")], ["/dev/input/event4", "default", "default"])

    def test_about_this_device(self):
        from tests.device_support import FakeHost
        host = FakeHost(self)
        self.config(hostnameCmd="/x/name.sh")
        host.answers["/x/name.sh"] = "notice\nmy-handheld\n"
        host.write("/sys/class/net/wlan0/address", "aa:bb\n")
        self.device.wifi_on = False
        self.assertEqual(self.device.get_about_info_entries(),
                         [("IP Address", "Off"), ("Device name", "my-handheld"), ("Mac Address", "aa:bb"), ("FW Version", "Unknown")])
        os.remove("/sys/class/net/wlan0/address")
        self.assertEqual(self.device.get_mac_address(), "Unknown")
        for answer in ((1, "x"), "\n", OSError()):
            host.answers["/x/name.sh"] = answer
            self.assertEqual(self.device.get_hostname_text(), socket.gethostname())

    def test_free_memory(self):
        from tests.device_support import FakeHost
        FakeHost(self).write("/proc/meminfo", "MemFree: 2048 kB\nMemAvailable: 51200 kB\n")
        self.assertEqual([self.device.get_free_mem_mb(name) for name in ("MemFree", "MemAvailable", "Mem")], [2, 50, None])
        self.device.last_cache_clear = 0
        with mock.patch.object(device_common.Display, "clear_cache") as clear:
            for _ in range(23):
                self.device.clear_display_cache_if_memory_full("MemAvailable", 60)
            self.assertEqual(clear.call_count, 2)  # freed memory takes a while to show
            for _ in range(20):
                self.device.clear_display_cache_if_memory_full("MemAvailable", 50)
                self.device.clear_display_cache_if_memory_full("Unknown", 60)
            self.assertEqual(clear.call_count, 2)

    def test_core_folders(self):
        self.assertEqual(self.device.get_core_name_overrides("PCSX-ReARMed"), ["PCSX-ReARMed", "PCSX-ReARMed-64", "PCSX-ReARMed-32"])

    def test_the_window_fills_the_screen(self):
        backend = mock.Mock()
        self.replace(device_common.SdlBackend, "get_backend", lambda: backend)
        self.assertIs(self.device.create_window(640, 480), backend.Window.return_value)
        self.assertEqual(backend.Window.call_args[1], {"size": (640, 480), "flags": device_common.sdl2.SDL_WINDOW_FULLSCREEN})

    def test_what_a_device_does_not_do_unless_it_says_so(self):
        for name in ("supports_rgb_calibration", "might_require_surface_format_conversion", "are_headphones_plugged_in", "is_lid_closed",
                     "uses_deinit_v2", "wants_gles_context"):
            self.assertIs(getattr(self.device, name)(), False, name)
        self.assertEqual((self.device.map_key(1), self.device.map_digital_input(1), self.device.map_analog_input(1, 2),
                          self.device.get_image_for_activity("x"), self.device.get_extra_settings_options(), self.device.screen_rotation()),
                         (None, None, None, None, [], 0))
        for name in ("capture_framebuffer", "restore_framebuffer", "clear_framebuffer", "menu_sound_settings_changed", "fix_sleep_sound_bug",
                     "post_present_operations"):
            self.assertIsNone(getattr(self.device, name)())
        self.assertEqual((self.device.get_device_names(), self.device.fix_device_font_height_calc_issues(12)), (["TEST_DEVICE"], 12))


class BluetoothScanTest(unittest.TestCase):
    def test_known_devices_first_then_a_scan_a_second(self):
        lines = {"devices": "AA\t1\t0\tKnown\n", "scan": "AA\t1\t0\tKnown\nBB\t0\t0\tNew\n"}
        asked, seen = [], []
        command = BluetoothCommand(lambda *args, **kwargs: asked.append(args[0]) or lines[args[0]])
        stop = SimpleNamespace(is_set=lambda: len(seen) == 2, wait=lambda seconds: seen.append([d.name for d in command.scan_devices()]))
        command._scan_loop(stop)
        self.assertEqual((asked, seen), (["devices", "scan", "scan"], [["Known", "New"]] * 2))

    def test_a_failed_scan_keeps_the_list(self):
        command = BluetoothCommand(lambda *args, **kwargs: None)
        command._store("AA\t1\t0\tKnown\nshort\tline\n")
        command.refresh_devices()
        self.assertEqual([(d.address, d.name, d.paired) for d in command.scan_devices()], [("AA", "Known", True)])

    def test_starting_again_ends_the_first_scan(self):
        command = BluetoothCommand(mock.Mock())
        with mock.patch.object(threading, "Thread") as thread:
            command.start()
            first, = thread.call_args[1]["args"]
            command.start()
            second, = thread.call_args[1]["args"]
            self.assertEqual((first.is_set(), second.is_set()), (True, False))
            command.stop()
            command.stop()
            self.assertTrue(second.is_set())


class INotifyFileWatcherTest(unittest.TestCase):
    """The kernel's part is played by the test: which folder is watched, and the events read."""

    def setUp(self):
        from devices.utils import inotify_file_watcher
        self.module, self.watcher = inotify_file_watcher, inotify_file_watcher.INotifyFileWatcher
        self.folder = TestSupport.temp_dir(self)
        self.path = self.folder / "settings.json"
        self.path.write_text("1")
        self.libc = mock.Mock(**{"inotify_init1.return_value": 40})
        self.watched = []
        self.libc.inotify_add_watch = mock.Mock(side_effect=lambda fd, folder, mask: self.watched.append(os.fsdecode(folder)) or len(self.watched))
        for name, value in (("_fd", None), ("_add_watch", None), ("_thread", None), ("_folders", {}), ("_watches", [])):
            self.patch(self.watcher, name, value)
        self.patch(inotify_file_watcher.ctypes, "CDLL", lambda *args, **kwargs: self.libc)
        self.patch(inotify_file_watcher.threading, "Thread", mock.Mock())
        if not hasattr(os, "O_CLOEXEC"):
            self.patch(os, "O_CLOEXEC", 0, create=True)
        self.calls = []

    def patch(self, target, name, value, **kwargs):
        patcher = mock.patch.object(target, name, value, **kwargs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def watch(self, path=None, name="one"):
        return self.watcher.watch(str(path or self.path), lambda: self.calls.append(name))

    def events(self, *events):
        """Reads these (watch, mask, name) as the kernel packs them, and passes them on."""
        data = b"".join(self.watcher._EVENT.pack(wd, mask, 0, 16) + name.encode().ljust(16, b"\0") for wd, mask, name in events)
        with mock.patch.object(self.module.os, "read", lambda fd, size: data):
            self.watcher._dispatch(self.watcher._read_events())
        calls, self.calls = self.calls, []
        return calls

    def test_a_change_calls_the_files_own_watchers(self):
        self.assertTrue(self.watch())
        self.assertTrue(self.watch(name="two"))
        self.assertTrue(self.watch(self.folder / "other.json", "other"))
        self.assertEqual(self.watched, [str(self.folder)])  # one watch for the folder
        self.assertEqual(self.events((1, 8, "settings.json")), ["one", "two"])
        self.assertEqual(self.events((1, 8, "settings.json"), (1, 0x80, "settings.json"), (1, 8, "other.json")), ["one", "two", "other"])
        self.assertEqual(self.events((1, 8, "unrelated"), (7, 8, "settings.json")), [])

    def test_the_backstop_calls_only_for_files_that_changed(self):
        self.watch()
        self.watch(self.folder / "other.json", "other")
        self.watcher._dispatch(None)
        self.assertEqual(self.calls, ["one", "other"])  # once each: they may have changed before the watch
        self.watcher._dispatch(None)
        self.path.write_text("22")
        self.watcher._dispatch(None)
        self.watcher._dispatch(None)
        self.assertEqual(self.calls, ["one", "other", "one"])

    def test_too_many_events_check_every_file(self):
        self.watch()
        self.path.write_text("22")
        self.assertEqual(self.events((-1, self.watcher._Q_OVERFLOW, "")), ["one"])

    def test_a_folder_that_went_away_is_watched_again(self):
        self.watch()
        self.events((1, self.watcher._IGNORED, ""))
        self.assertEqual(self.watcher._folders, {})
        self.watcher._dispatch(None)
        self.assertEqual(self.watcher._folders, {str(self.folder): 2})
        self.calls.clear()
        self.path.write_text("333")
        self.assertEqual(self.events((2, 8, "settings.json")), ["one"])

    def test_a_stopped_watcher_is_forgotten(self):
        _, stop = self.watcher().start_file_watcher(str(self.path), lambda: self.calls.append("one"))
        self.assertEqual(self.events((1, 8, "settings.json")), ["one"])
        stop.set()
        self.assertEqual((self.events((1, 8, "settings.json")), self.watcher._watches), ([], []))

    def test_one_bad_callback_does_not_stop_the_rest(self):
        self.watcher.watch(str(self.path), mock.Mock(side_effect=RuntimeError("x")))
        self.watch()
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            self.assertEqual(self.events((1, 8, "settings.json")), ["one"])

    def test_polling_takes_over_without_inotify(self):
        def no_library(*args, **kwargs):
            raise OSError("no libc")
        for failure in ("library", "init", "folder"):
            self.watcher._fd, self.watcher._folders = None, {}
            self.libc.inotify_init1.return_value = -1 if failure == "init" else 40
            self.libc.inotify_add_watch = mock.Mock(return_value=-1)
            with self.subTest(failure), mock.patch.object(self.module.PollingFileWatcher, "start_file_watcher", return_value="polled") as poll, \
                    mock.patch.object(self.module.ctypes, "CDLL", no_library if failure == "library" else lambda *a, **k: self.libc), \
                    self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
                self.assertEqual(self.watcher().start_file_watcher(str(self.path), None, 2.0, True), "polled")
                poll.assert_called_once_with(str(self.path), None, 2.0, True)
                self.assertEqual(self.watcher._watches, [])

    def test_an_older_c_library(self):
        del self.libc.inotify_init1
        self.libc.inotify_init.return_value = 41
        self.assertTrue(self.watch())
        self.assertEqual(self.watcher._fd, 41)

    def test_the_thread_reads_events_and_checks_every_five_seconds(self):
        class Enough(BaseException):
            pass

        now, waits, passed_on = [100.0], [], []
        ready = [[40], [], [40], []]

        def select(read, write, error, wait):
            waits.append(wait)
            if len(waits) > 4:
                raise Enough()
            answer = ready[len(waits) - 1]
            now[0] += 1 if answer else wait
            return answer, [], []

        self.watcher._fd = 40
        reads = iter([{"first"}, ValueError("bad read")])

        def read_events():
            value = next(reads)
            if isinstance(value, Exception):
                raise value
            return value

        with mock.patch.object(self.module.select, "select", select), mock.patch.object(self.module.time, "monotonic", lambda: now[0]), \
                mock.patch.object(self.module.time, "sleep"), mock.patch.object(self.watcher, "_read_events", read_events), \
                mock.patch.object(self.watcher, "_dispatch", passed_on.append), self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"), \
                self.assertRaises(Enough):
            self.watcher._run()
        self.assertEqual((waits, passed_on), ([5.0, 4.0, 5.0, 4.0, 5.0], [{"first"}, None, None]))


class ProcessRunnerTest(unittest.TestCase):
    PYTHON = [sys.executable, "-c"]

    def test_run(self):
        from devices.utils.process_runner import ProcessRunner
        with self.assertLogs(TestSupport.LOGGER_NAME, level="DEBUG") as logged:
            result = ProcessRunner.run(self.PYTHON + ["import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"], print=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (3, "out\n", "err\n"))
        self.assertIn("test_device_services.py", logged.output[0])  # who asked
        self.assertEqual([line.split(":")[0] for line in logged.output], ["DEBUG", "INFO", "WARNING"])
        with self.assertRaises(Exception):
            ProcessRunner.run(self.PYTHON + ["raise SystemExit(1)"], check=True)

    def test_run_cmd_never_raises(self):
        from devices.utils import process_runner
        run = process_runner.ProcessRunner.run_cmd
        self.assertEqual(run("me", self.PYTHON + ["import sys; print('a', flush=True); print('b', file=sys.stderr)"]), "a\nb\n")
        self.assertEqual(run("me", ["/no/such/program"]), "")
        with mock.patch.object(process_runner.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 10)):
            self.assertEqual(run("me", ["slow"], log_stdout=False), "")


class OptionPickerTest(unittest.TestCase):
    """A shell script's option list from start to finish, with buttons pressed."""

    OPTIONS = {"Plain": "plain.sh", "Tools/Clean": "clean.sh", "Tools/More/Deep": "deep.sh",
               "descriptions": {"Plain": "The plain one"}, "icons": {}}

    def setUp(self):
        from tests.ui_support import HeadlessUi
        self.ui = HeadlessUi(self)
        self.list = TestSupport.write_json(TestSupport.temp_dir(self) / "list.json", self.OPTIONS)
        self.written = []
        patcher = mock.patch.object(OptionSelectUI, "_write_result_to_file", self.written.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def pick(self, *buttons, exit_after_running=False):
        self.ui.press(*buttons)
        return OptionSelectUI.display_option_list("Pick one", str(self.list), exit_after_running)

    def test_the_choice_is_written_for_the_script(self):
        self.assertEqual((self.pick("a"), self.written), ("plain.sh", ["plain.sh"]))
        self.assertIn("Pick one", self.ui.seen_texts())

    def test_submenus(self):
        self.assertEqual(self.pick("down", "a", "down", "a", "a"), "deep.sh")
        self.assertEqual(self.pick("down", "a", "down", "a", "b", "b", "up", "a"), "plain.sh")

    def test_leaving_says_so(self):
        self.assertEqual((self.pick("b"), self.written), ("EXIT", ["EXIT"]))

    def run_choice(self, *buttons, **kwargs):
        with mock.patch.object(option_select_ui.subprocess, "run") as run, mock.patch.object(os, "sync", create=True), \
                mock.patch.object(option_select_ui.Display, "deinit_display") as deinit:
            try:
                result = self.pick(*buttons, **kwargs)
            except SystemExit:
                result = "ended"
        return result, [call[0][0] for call in run.call_args_list], deinit.called

    def test_running_the_choice_instead(self):
        self.assertEqual(self.run_choice("down", "a", "a", exit_after_running=True), ("ended", ["clean.sh"], True))
        self.assertEqual(self.written, [])

    def test_running_a_choice_from_a_menu_that_stays(self):
        options = OptionSelectUI.get_top_level_options_from_json(self.list, ViewType.TEXT_ONLY, execute_immediately=True)
        with mock.patch.object(option_select_ui.subprocess, "run") as run, mock.patch.object(option_select_ui.Display, "reinitialize"):
            options[0].get_value()(ControllerInput.A)
            options[1].get_value()(ControllerInput.B)
            self.ui.press("a", "b")
            self.assertIsNone(options[1].get_value()(ControllerInput.A))
        self.assertEqual([call[0][0] for call in run.call_args_list], ["plain.sh", "clean.sh"])

    def test_running_a_top_level_choice_and_ending(self):
        options = OptionSelectUI.get_top_level_options_from_json(self.list, ViewType.TEXT_ONLY, exit_after_running=True)
        with mock.patch.object(option_select_ui.subprocess, "run") as run, mock.patch.object(os, "sync", create=True), \
                mock.patch.object(option_select_ui.Display, "deinit_display"), self.assertRaises(SystemExit):
            options[0].get_value()(ControllerInput.A)
        run.assert_called_once_with("plain.sh", shell=True)

    def test_a_single_command_makes_a_list_of_one(self):
        entry, = OptionSelectUI.navigate_menu("only.sh", "t", "/x", False, ViewType.TEXT_ONLY)
        self.assertEqual((entry.get_value()(ControllerInput.A), self.written), ("only.sh", ["only.sh"]))


class OptionResultFileTest(unittest.TestCase):
    def test_the_file_is_beside_pyuis_code(self):
        folder = TestSupport.temp_dir(self)
        with mock.patch.object(option_select_ui, "__file__", str(folder / "PyUI" / "option_select_ui.py")):
            OptionSelectUI._write_result_to_file("choice.sh")
            self.assertEqual((folder / "selection.txt").read_text(), "choice.sh")
        with mock.patch.object(option_select_ui, "__file__", str(folder / "no" / "such" / "x.py")), \
                self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            OptionSelectUI._write_result_to_file("choice.sh")


if __name__ == "__main__":
    unittest.main()
