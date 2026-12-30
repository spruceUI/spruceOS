"""Every handheld PyUI knows, on a made-up filesystem (tests/device_support.py): that each one
starts and answers what the menus ask of it, that every button works, and what each reads from
and writes to its hardware."""
import contextlib
import functools
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

from tests.device_support import FakeHost

from controller import named_pad
from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from controller.key_state import KeyState
from controller.key_watcher_controller_dataclasses import KeyEvent
from devices.charge.charge_status import ChargeStatus
from devices.darkmoss import darkmoss_device, rg351p
from devices.device import Device
from devices import device_common
from devices.device_common import DeviceCommon
from devices.miyoo.flip.miyoo_flip_poller import MiyooFlipPoller
from devices.miyoo.mini import miyoo_mini_common
from devices.miyoo.mini.mi_disp_panel import MiDispPanel
from devices.miyoo.mini.miyoo_mini_common import MiyooMiniCommon
from devices.miyoo_trim_common import MiyooTrimCommon
from devices.trimui.trim_ui_smart_pro_s import TrimUISmartProS
from devices.utils.file_watcher import FileWatcher
from devices.wifi.wifi_connection_quality_info import WiFiConnectionQualityInfo
from display.display import Display
from themes.theme import Theme
from utils.cfw_system_config import CfwSystemConfig

MINIS = ("MIYOO_MINI", "MIYOO_MINI_V4", "MIYOO_MINI_PLUS", "MIYOO_MINI_FLIP")
SPRIG_MINIS = tuple("SPRIG_" + name for name in MINIS)
TRIMUIS = ("TRIMUI_BRICK", "TRIMUI_BRICK_PRO", "TRIMUI_SMART_PRO", "TRIMUI_SMART_PRO_S")
ANBERNICS = ("ANBERNIC_RGXX720480", "ANBERNIC_RG28XX", "ANBERNIC_RGCUBEXX", "ANBERNIC_RGXX640480")
TABLE_DARKMOSS = ("RG353M", "E5PLUS", "RGB30", "RGB20SX", "MINILOONG_POCKET1", "A10MINI", "A10MINIV4")
COMMAND_DARKMOSS = ("MAGICX_XU_MINI_M", "MAGICX_XU10", "G350", "POWKIDDY_V10", "ANBERNIC_RG351P",
                    "GKD_PIXEL2_DARKMOSS")
DARKMOSS = TABLE_DARKMOSS + COMMAND_DARKMOSS
ALL = (("MIYOO_FLIP", "MIYOO_A30") + MINIS + SPRIG_MINIS + TRIMUIS + ANBERNICS + DARKMOSS
       + ("ANBERNIC_MUOS", "ROCKNIX_RGDS", "AISLPC_POCKET_AIS", "GKD_PIXEL2", "ENV_VAR"))


class ShortLivedHost:
    """A FakeHost that ends before the test does."""

    def __init__(self):
        self.cleanups = []
        self.host = FakeHost(self)

    def addCleanup(self, function, *args, **kwargs):
        self.cleanups.append((function, args, kwargs))

    def end(self):
        while self.cleanups:
            function, args, kwargs = self.cleanups.pop()
            function(*args, **kwargs)

READS_FILES = [name for name in ALL if name not in MINIS + SPRIG_MINIS + ("ENV_VAR",)]  # the others ask a command


def on_each(names, main_ui_mode=True):
    """Runs a test, given the name and the device, on every one of these devices, each on a host of its own."""
    def decorate(test):
        @functools.wraps(test)
        def run(self):
            for name in names:
                with self.subTest(device=name):
                    life, first = ShortLivedHost(), self.host
                    self.host = life.host
                    del self.shown[:]
                    try:
                        test(self, name, self.host.build(name, main_ui_mode))
                    finally:
                        life.end()
                        self.host = first
        return run
    return decorate


class DeviceModelTestCase(unittest.TestCase):
    def setUp(self):
        self.host = FakeHost(self)
        self.shown = []
        for name in ("display_message", "display_message_multiline", "write_message_multiline", "volume_changed", "deinit_display",
                     "init", "clear", "present", "present_farewell", "render_text_centered", "clear_cache"):
            self.patch(Display, name, mock.Mock(side_effect=lambda *args, name=name, **kwargs: self.shown.append((name,) + args)))

    def patch(self, target, name, value, **kwargs):
        patcher = mock.patch.object(target, name, value, **kwargs)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def pyui_config(self, **overrides):
        TestSupport.use_pyui_config(self, overrides)

    def messages(self):
        return [args[1] for args in self.shown if args[0] == "display_message"]

    def volumes(self):
        return [args[1] for args in self.shown if args[0] == "volume_changed"]


class EveryDeviceTest(DeviceModelTestCase):
    """What the menus take for granted of any device."""

    @on_each(ALL)
    def test_it_starts(self, name, device):
        self.assertIs(Device.get_device(), device)
        self.assertEqual(type(device).__abstractmethods__, frozenset())

    @on_each(ALL, main_ui_mode=False)
    def test_it_starts_for_a_script_that_only_shows_a_message(self, name, device):
        # main_ui_mode is False for message writers and option pickers: no watchers of the config file.
        self.assertIs(Device.get_device(), device)

    @on_each(ALL)
    def test_sizes(self, name, device):
        if name == "ANBERNIC_MUOS":  # from muOS's own settings
            self.host.write("/opt/muos/device/config/screen/internal/width", "720\n")
            self.host.write("/opt/muos/device/config/screen/internal/height", "480\n")
        for size in ("screen_width", "screen_height", "output_screen_width", "output_screen_height",
                     "max_texture_width", "max_texture_height", "get_guaranteed_safe_max_text_char_count"):
            value = getattr(device, size)()
            self.assertIsInstance(value, int, size)
            self.assertGreater(value, 0, size)
        self.assertIn(device.screen_rotation(), (0, 90, 180, 270))
        self.assertGreaterEqual(device.screen_width(), device.screen_height())
        self.assertGreaterEqual(device.get_scale_factor(), 1)
        for size in ("small", "medium", "large"):
            width, height = getattr(device, f"get_boxart_{size}_resize_dimensions")()
            self.assertTrue(0 < width and 0 < height)

    @on_each(ALL)
    def test_the_backlight_level(self, name, device):
        device.system_config.set_backlight(4)
        self.assertEqual(device.lumination(), 4)  # as the settings menu asks

    @on_each(ALL)
    def test_yes_or_no_questions(self, name, device):
        for question in ("supports_wifi", "supports_volume", "supports_touch", "supports_qoi", "supports_popup_menu",
                         "supports_analog_calibration", "supports_image_resizing", "supports_brightness_calibration",
                         "supports_contrast_calibration", "supports_saturation_calibration", "supports_hue_calibration",
                         "supports_rgb_calibration", "supports_display_calibration", "supports_timezone_setting",
                         "supports_automatic_timezone", "supports_caching_rom_lists", "is_wifi_enabled", "is_bluetooth_enabled",
                         "is_hdmi_connected", "is_lid_closed", "are_headphones_plugged_in", "should_scale_screen",
                         "might_require_surface_format_conversion", "uses_deinit_v2", "double_init_sdl_display",
                         "keep_running_on_error", "wants_gles_context"):
            self.assertIsInstance(getattr(device, question)(), bool, question)

    @on_each(ALL)
    def test_its_names(self, name, device):
        if name != "ENV_VAR":
            self.assertEqual(device.get_device_names()[0], name)
            self.assertEqual(device.get_device_name(), name)

    @on_each(ALL)
    def test_its_files_are_on_the_card(self, name, device):
        paths = [getattr(device, path)() for path in ("get_favorites_path", "get_recents_path", "get_apps_config_path",
                                                      "get_collections_path", "get_state_path")]
        self.assertEqual(len(set(paths)), 5)
        for path in paths:
            root = device.parent_dir if name == "ANBERNIC_MUOS" else "/mnt/SDCARD"  # muOS keeps them beside PyUI
            self.assertTrue(path.replace("\\", "/").startswith(root.replace("\\", "/") + "/"), path)

    @on_each(ALL)
    def test_its_folders(self, name, device):
        self.assertTrue(device.get_roms_dir().endswith("/"))
        self.assertIn(device.get_roms_dir(), device.get_roms_dirs())
        self.assertIsInstance(device.get_box_art_catalogue_dirs(), list)
        self.assertIsNotNone(device.get_app_finder())
        self.assertIsNotNone(device.get_game_system_utils())
        self.assertIsNotNone(device.get_image_utils())
        self.assertIsNotNone(device.get_audio_system())

    @on_each(ALL)
    def test_the_battery(self, name, device):
        percent = self.host.read_fresh(device, "get_battery_percent")
        self.assertIsInstance(percent, int)
        self.assertIn(self.host.read_fresh(device, "get_charge_status"), (ChargeStatus.CHARGING, ChargeStatus.DISCONNECTED))

    @on_each(ALL)
    def test_every_display_level_can_be_changed(self, name, device):
        for level in ("lumination", "contrast", "saturation", "brightness", "hue"):
            for step in ("lower", "raise"):
                getattr(device, f"{step}_{level}")()
        device.set_display_profile("night")
        for colour in ("red", "green", "blue"):
            getattr(device, f"set_disp_{colour}")(100)
            self.assertEqual(getattr(device, f"get_disp_{colour}")(), 100)
        self.assertTrue(device.dim_backlight_for_screensaver())
        device.restore_backlight_after_screensaver()

    @on_each(ALL)
    def test_the_start_up_work(self, name, device):
        device.startup_init(include_wifi=True)
        device.perform_startup_tasks()
        device.post_present_operations()
        device.sync_hw_clock()
        device.perform_sdcard_ro_check()
        self.assertEqual(self.messages(), [])  # the card can be written to

    def test_no_display_setting_is_applied_at_launch(self):
        for name in ALL:
            applied, life, first = [], ShortLivedHost(), self.host
            self.host = life.host
            try:
                kind = type(self.host.build(name))
                setters = [setter for setter in dir(kind) if setter.startswith("_set_") and setter.endswith("_to_config")]
                with contextlib.ExitStack() as patches:
                    for setter in setters:
                        patches.enter_context(mock.patch.object(kind, setter, lambda device, setter=setter: applied.append(setter)))
                    self.host.build(name).startup_init(include_wifi=True)
            finally:
                life.end()
                self.host = first
            with self.subTest(device=name):
                # The Miyoo Mini's panel takes its colours only once PyUI has the display up.
                allowed = {"_set_screen_values_to_config"} if name in MINIS + SPRIG_MINIS else set()
                self.assertEqual(set(applied), allowed)

    @on_each(ALL)
    def test_the_framebuffer_is_kept_and_put_back(self, name, device):
        device.capture_framebuffer()
        device.clear_framebuffer()
        device.restore_framebuffer()

    @on_each(ALL)
    def test_a_wifi_switch_from_outside_pyui_is_noticed(self, name, device):
        # The TrimUI's physical switch runs a script that writes "wifi" to the same settings file.
        changed = getattr(device, "on_system_config_changed", None) or getattr(device, "on_sprig_config_change", None)
        if isinstance(device, TrimUISmartProS):
            changed = device.on_mainui_config_change
        if changed is None:
            return
        path = device.system_config.filepath
        was_on = device.is_wifi_enabled()  # some start with it on
        for wifi in (int(not was_on), int(was_on)):
            with open(path) as f:
                settings = json.load(f)
            with open(path, "w") as f:
                json.dump({**settings, "wifi": wifi}, f)
            with self.assertNoLogs(TestSupport.LOGGER_NAME, level="WARNING"), mock.patch.object(device, "note_wifi_change") as noted:
                changed()
                changed()
            self.assertEqual(device.is_wifi_enabled(), bool(wifi))
            if getattr(changed, "__func__", None) is device_common.DeviceCommon.on_system_config_changed:
                noted.assert_called_once_with()  # the status caches are dropped, once per switch

    @on_each(ALL)
    def test_the_way_out(self, name, device):
        if name != "ENV_VAR":
            self.assertIn(device.power_off_cmd(), ("poweroff", "reboot", "systemctl poweroff"))
            self.assertIn(device.reboot_cmd(), ("reboot", "systemctl reboot", None))


class EveryPadTest(DeviceModelTestCase):
    """Raw events from the kernel, as every device's mapping turns them into buttons."""

    ESSENTIAL = ("A", "B", "X", "Y", "L1", "R1", "L2", "R2", "START", "SELECT", "MENU",
                 "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT")
    AXIS_VALUES = (-1, 1, 255, -32768, 32767, 4096, -4096)

    def presses(self, device):
        """{button: codes that press it} for every key code and axis there is."""
        interface = device.get_controller_interface()

        def feed(event_type, code, value):
            # As read from the node: the format decides whether -1 comes back as -1.
            raw = struct.pack(interface.event_format[:-1] + "i", 0, 0, event_type, code, value)
            *_, value = struct.unpack(interface.event_format, raw)
            return interface.mapping_provider.get_mapped_events(KeyEvent(event_type, code, value)) or []

        found = {}
        events = [(1, code, 1) for code in range(800)] + [(3, code, value) for code in range(20) for value in self.AXIS_VALUES]
        for event_type, code, value in events:
            pressed = [r.controller_input.name for r in feed(event_type, code, value) if r.key_state == KeyState.PRESS]
            released = [r.controller_input.name for r in feed(event_type, code, 0) if r.key_state == KeyState.RELEASE]
            for button in pressed:
                self.assertIn(button, released, f"{button} is never let go")
                found.setdefault(button, set()).add((event_type, code))
        return found

    @on_each(ALL)
    def test_every_button_can_be_pressed_and_let_go(self, name, device):
        if name in ("POWKIDDY_V10", "ANBERNIC_RG351P"):  # MENU is START and SELECT together; see below
            return
        found = self.presses(device)
        self.assertEqual([button for button in self.ESSENTIAL if button not in found], [])

    @on_each(ALL)
    def test_no_event_presses_two_buttons(self, name, device):
        if name in ("POWKIDDY_V10", "ANBERNIC_RG351P"):
            return
        codes = [code for button, codes in self.presses(device).items() for code in codes if code[0] == 1]
        self.assertEqual(len(codes), len(set(codes)))

    def buttons(self, mapping, *events):
        return [[(r.controller_input.name, r.key_state.name) for r in mapping.get_mapped_events(KeyEvent(1, code, value)) or []]
                for code, value in events]

    @on_each(("POWKIDDY_V10", "ANBERNIC_RG351P"))
    def test_menu_by_start_and_select(self, name, device):
        select, start = device.SELECT_KEY, device.START_KEY
        mapping = device._mapping_provider(device._button_mappings())
        if name == "ANBERNIC_RG351P":
            mapping.SELECT_KEY, mapping.START_KEY = select, start
        self.assertEqual(self.buttons(mapping, (select, 1), (start, 1), (start, 2), (start, 0), (select, 0)),
                         [[("SELECT", "PRESS")], [("SELECT", "RELEASE"), ("MENU", "PRESS")], [], [("MENU", "RELEASE")], []])
        self.assertEqual(self.buttons(mapping, (select, 1), (select, 0), (start, 1), (start, 0)),
                         [[("SELECT", "PRESS")], [("SELECT", "RELEASE")], [("START", "PRESS")], [("START", "RELEASE")]])

    @on_each(("POWKIDDY_V10", "ANBERNIC_RG351P"))
    def test_start_can_be_the_first_button_pressed(self, name, device):
        mapping = device._mapping_provider(device._button_mappings())
        self.assertEqual(self.buttons(mapping, (device.START_KEY, 1), (device.START_KEY, 0)),
                         [[("START", "PRESS")], [("START", "RELEASE")]])

    @on_each(("RGB30", "POWKIDDY_V10"))
    def test_the_menu_button_is_the_stick_click_chosen_in_the_settings(self, name, device):
        mapping = device._mapping_provider(device._button_mappings())
        left, right = sorted(mapping.THUMB_FALLBACK)
        for option, menu, other in ((None, left, (right, "R3")), ({"selected": "R3"}, right, (left, "L3")),
                                    ({"selected": "L3"}, left, (right, "R3"))):
            with mock.patch.object(CfwSystemConfig, "get_menu_option", return_value=option):
                self.assertEqual(self.buttons(mapping, (menu, 1), (menu, 2), (menu, 0)),
                                 [[("MENU", "PRESS")], [], [("MENU", "RELEASE")]])
                self.assertEqual(self.buttons(mapping, (other[0], 1)), [[(other[1], "PRESS")]])
            # The setting changed while the button was down: it still lets go of what it pressed.
            self.assertEqual(self.buttons(mapping, (other[0], 0), (other[0], 0)), [[(other[1], "RELEASE")], []])
        with mock.patch.object(CfwSystemConfig, "get_menu_option", return_value={"devices": ["ANOTHER"]}):
            self.assertEqual(self.buttons(mapping, (left, 1), (left, 0)), [[("L3", "PRESS")], [("L3", "RELEASE")]])

    def stick(self, provider, code, value):
        pressed = [r.controller_input.name for r in provider.get_mapped_events(KeyEvent(3, code, value)) or []
                   if r.key_state == KeyState.PRESS]
        provider.get_mapped_events(KeyEvent(3, code, 0))
        return pressed

    def test_sticks_that_are_mounted_turned(self):
        device = self.host.build("MAGICX_XU_MINI_M")
        mapping = device._mapping_provider({})
        self.assertEqual(self.stick(mapping, 1, -1800), ["LEFT_STICK_LEFT"])
        self.assertEqual(self.stick(mapping, 1, 1800), ["LEFT_STICK_RIGHT"])
        self.assertEqual(self.stick(mapping, 0, 1800), ["LEFT_STICK_UP"])
        self.assertEqual(self.stick(mapping, 0, -1800), ["LEFT_STICK_DOWN"])
        self.assertEqual(self.stick(mapping, 3, 1800), ["RIGHT_STICK_UP"])
        self.assertEqual(self.stick(mapping, 0, 800), [])

    @on_each(("RGB30", "MINILOONG_POCKET1", "MIYOO_FLIP", "ANBERNIC_RGCUBEXX"))
    def test_sticks(self, name, device):
        mapping = device.get_controller_interface().mapping_provider
        x, y = (2, 3) if name == "ANBERNIC_RGCUBEXX" else (0, 1)
        far = 32000 if name == "MIYOO_FLIP" else 4000
        self.assertEqual(self.stick(mapping, x, -far), ["LEFT_STICK_LEFT"])
        self.assertEqual(self.stick(mapping, x, far), ["LEFT_STICK_RIGHT"])
        self.assertEqual(self.stick(mapping, y, -far), ["LEFT_STICK_UP"])
        self.assertEqual(self.stick(mapping, y, far), ["LEFT_STICK_DOWN"])
        self.assertEqual(self.stick(mapping, x, 5), [])
        self.assertEqual(self.stick(mapping, 40, far), [])

    @on_each(("TRIMUI_BRICK", "TRIMUI_BRICK_PRO", "TRIMUI_SMART_PRO"))
    def test_a_pad_that_moved_is_found_by_name(self, name, device):
        listing = ('I: Bus=0003\nN: Name="USB DAC"\nH: Handlers=event3 \n\n'
                   'I: Bus=0000\nN: Name="TRIMUI Player1"\nP: Phys=\nH: Handlers=js0 event4 \n')
        self.assertEqual(device.get_controller_interface().event_path, "/dev/input/event3")
        self.host.write("/proc/bus/input/devices", listing)
        self.assertEqual(device.get_controller_interface().event_path, "/dev/input/event4")

    @on_each(("MIYOO_FLIP",))
    def test_a_flip_pad_that_moved_is_found_by_name(self, name, device):
        self.assertEqual(device.get_controller_interface().event_path, "/dev/input/event5")
        self.host.write("/proc/bus/input/devices", 'N: Name="MIYOO Player1"\nH: Handlers=kbd event7 js0\n')
        self.assertEqual(device.get_controller_interface().event_path, "/dev/input/event7")


class VolumeAndPowerKeyTest(DeviceModelTestCase):
    WITH_KEYS = [name for name in ALL if name not in ("ENV_VAR",)]

    @on_each(WITH_KEYS)
    def test_the_side_keys(self, name, device):
        if not hasattr(device, "map_key"):
            return
        timer = mock.patch.object(threading, "Timer")
        with timer:
            keys = [device.map_key(code) for code in (114, 115, 116, 999)]
        if keys[:3] == [None, None, None]:  # the shell handles them
            return
        self.assertEqual(keys, [ControllerInput.VOLUME_DOWN, ControllerInput.VOLUME_UP, ControllerInput.POWER_BUTTON, None])

    @on_each(ALL)
    def test_a_press_of_the_volume_keys_with_pyui_in_charge_of_them(self, name, device):
        self.pyui_config(enableButtonWatchers=True)
        if not device.supports_volume():
            return
        for step in (ControllerInput.VOLUME_UP, ControllerInput.VOLUME_DOWN):
            device.special_input(step, 0.1)

    @on_each(ANBERNICS)
    def test_the_volume_keys_are_left_to_the_system(self, name, device):
        # volume_up() and volume_down() send the system the same key, which PyUI would hear as another press.
        self.pyui_config(enableButtonWatchers=True)
        up, down = self.patch(device, "volume_up", mock.Mock()), self.patch(device, "volume_down", mock.Mock())
        for key in (ControllerInput.VOLUME_UP, ControllerInput.VOLUME_DOWN):
            device.special_input(key, 0.1)
        down.assert_not_called()
        up.assert_not_called()

    @on_each(ALL)
    def test_the_keys_are_the_shells_as_shipped(self, name, device):
        with mock.patch.object(type(device), "sleep") as sleep, mock.patch.object(type(device), "prompt_power_down") as prompt:
            for key in (ControllerInput.POWER_BUTTON, ControllerInput.VOLUME_UP, ControllerInput.VOLUME_DOWN):
                device.special_input(key, 5)
        sleep.assert_not_called()
        prompt.assert_not_called()

    @on_each(ALL)
    def test_the_power_key_sleeps_or_asks(self, name, device):
        self.pyui_config(enableButtonWatchers=True)
        if name == "ENV_VAR":  # leaves it to the launcher
            return
        with mock.patch.object(type(device), "sleep") as sleep, mock.patch.object(type(device), "prompt_power_down") as prompt:
            device.special_input(ControllerInput.POWER_BUTTON, 0.2)
            sleep.assert_called_once()
            prompt.assert_not_called()
            device.special_input(ControllerInput.POWER_BUTTON, 2)
            sleep.assert_called_once()
            prompt.assert_called_once()

    # These leave the volume to the firmware or shell, and only press its key.
    EVENT_NODES = {"MIYOO_FLIP": "event0", "MIYOO_A30": "event3", "TRIMUI_BRICK": "event3", "TRIMUI_BRICK_PRO": "event3",
             "TRIMUI_SMART_PRO": "event0", "TRIMUI_SMART_PRO_S": "event0", "ANBERNIC_RGXX720480": "event1",
             "GKD_PIXEL2": "by-path/platform-gpio-keys-event"}

    @on_each(EVENT_NODES)
    def test_volume_by_event(self, name, device):
        for step, code in ((device.volume_up, 115), (device.volume_down, 114)):
            del self.host.commands[:]
            step()
            self.assertEqual(self.host.commands, [["sendevent", "/dev/input/" + self.EVENT_NODES[name]]])
            self.assertEqual(self.host.stdin(), f"1 {code} 1\n1 {code} 0\n0 0 0\n")

    @on_each(MINIS + SPRIG_MINIS)
    def test_volume_by_event_on_the_minis(self, name, device):
        device.volume_up()
        device.volume_down()
        self.assertEqual(self.host.commands[-2:], [["send_event", "/dev/input/event0", "115:1"], ["send_event", "/dev/input/event0", "114:1"]])

    OWN_VOLUME = DARKMOSS[:-3] + ("ROCKNIX_RGDS", "ANBERNIC_MUOS", "AISLPC_POCKET_AIS", "POWKIDDY_V10", "GKD_PIXEL2_DARKMOSS")

    @on_each(OWN_VOLUME)
    def test_volume_kept_by_pyui(self, name, device):
        device.system_config.set_volume(90)
        device.system_config.save_config()
        for step, volume in ((device.volume_up, 95), (device.volume_up, 100), (device.volume_up, 100), (device.volume_down, 95)):
            step()
            self.assertEqual(device.get_volume(), volume)
            self.assertEqual(device.get_display_volume(), volume)
            self.assertEqual(self.volumes()[-1], volume)
        device.system_config.set_volume(5)
        device.system_config.save_config()
        device.volume_down()
        device.volume_down()
        self.assertEqual(device.get_volume(), 0)

    @on_each(DARKMOSS + ("ANBERNIC_MUOS", "AISLPC_POCKET_AIS"))
    def test_the_volume_reaches_the_sound_card(self, name, device):
        self.pyui_config(volumeCmd="/mnt/SDCARD/volume.sh")
        self.host.write("/mnt/SDCARD/volume.sh")
        self.host.write("/tmp/rg351p_bt_route")
        del self.host.commands[:]
        device._set_volume(50)
        expected = (["/opt/muos/script/device/audio.sh", "50"] if name == "ANBERNIC_MUOS"
                    else ["amixer", "-M", "-q", "sset", "Master", "50%"] if name in TABLE_DARKMOSS
                    else ["/mnt/SDCARD/volume.sh", "10"])
        self.assertEqual(self.host.commands, [expected])

    def test_the_rg351p_has_a_volume_only_over_bluetooth(self):
        # Its wheel is analogue: the card stays at full volume and the wheel does the rest.
        self.pyui_config(volumeCmd="/mnt/SDCARD/volume.sh")
        device = self.host.build("ANBERNIC_RG351P")
        self.host.write("/mnt/SDCARD/volume.sh")
        self.assertFalse(device.supports_volume())
        device.volume_down()
        self.assertEqual(self.host.commands, [["/mnt/SDCARD/volume.sh", "20"]])
        self.host.write("/tmp/rg351p_bt_route")
        self.assertTrue(device.supports_volume())
        device.system_config.set_volume(50)
        device.system_config.save_config()
        device.volume_down()
        self.assertEqual(self.host.commands[-1], ["/mnt/SDCARD/volume.sh", "9"])

    @on_each(ALL)
    def test_a_volume_change_from_outside_is_shown_once(self, name, device):
        changed = getattr(device, "on_system_config_changed", None)
        if changed is None:
            return
        path = device.system_config.filepath
        with open(path) as f:
            settings = json.load(f)
        with open(path, "w") as f:
            json.dump({**settings, "vol": 7}, f)
        changed()
        changed()
        self.assertEqual(self.volumes(), [] if name in MINIS + SPRIG_MINIS else [35])  # the Mini's is keymon's

    @on_each(ALL)
    def test_a_display_profile_from_outside_is_applied_once(self, name, device):
        changed = device.on_mainui_config_change if isinstance(device, TrimUISmartProS) else device.on_system_config_changed
        path = device.system_config.filepath
        with open(path) as f:
            settings = json.load(f)
        with open(path, "w") as f:
            json.dump({**settings, "display_profile": "night", "night_backlight": 3}, f)
        with mock.patch.object(device, "_apply_display_levels") as apply:
            changed()
            changed()
        apply.assert_called_once_with()
        self.assertEqual((device.display_profile(), device.lumination()), ("night", 3))


class StatusReadsTest(DeviceModelTestCase):
    CAPACITY_NODES = ("/sys/class/power_supply/battery/capacity", "/sys/class/power_supply/axp2202-battery/capacity")
    @on_each(READS_FILES)
    def test_the_battery_percentage(self, name, device):
        for node in self.CAPACITY_NODES:
            self.host.write(node, "73\n")
        self.assertEqual(self.host.read_fresh(device, "get_battery_percent"), 73)

    @on_each(READS_FILES)
    def test_charging(self, name, device):
        self.host.write("/opt/muos/device/config/battery/charger", "/sys/class/power_supply/ac/online")
        self.assertEqual(self.host.read_fresh(device, "get_charge_status"), ChargeStatus.DISCONNECTED)
        for node in ("ac", "usb", "charger", "axp2202-usb"):
            self.host.write(f"/sys/class/power_supply/{node}/online", "1\n")
        for node in ("battery", "axp2202-battery"):
            self.host.write(f"/sys/class/power_supply/{node}/status", "Charging\n")
        self.assertEqual(self.host.read_fresh(device, "get_charge_status"), ChargeStatus.CHARGING)

    @on_each(("MIYOO_FLIP", "MINILOONG_POCKET1"))
    def test_a_pc_port_and_a_charger_both_charge(self, name, device):
        for node, other in (("usb", "ac"), ("ac", "usb")):
            self.host.write(f"/sys/class/power_supply/{node}/online", "1\n")
            os.remove(f"/sys/class/power_supply/{other}/online")
            self.assertEqual(self.host.read_fresh(device, "get_charge_status"), ChargeStatus.CHARGING)
            self.host.write(f"/sys/class/power_supply/{node}/online", "?\n")
            self.assertEqual(self.host.read_fresh(device, "get_charge_status"), ChargeStatus.DISCONNECTED)

    @on_each(DARKMOSS)
    def test_batteryplus_is_believed_over_the_kernel_when_it_makes_sense(self, name, device):
        self.host.write("/sys/class/power_supply/battery/capacity", "40\n")
        for text, percent in (("88\n", 88), ("0", 0), ("101", 40), ("-1", 40), ("", 40)):
            self.host.write("/tmp/battery.percent", text)
            self.assertEqual(self.host.read_fresh(device, "get_battery_percent"), percent)

    @on_each(DARKMOSS + ANBERNICS + ("AISLPC_POCKET_AIS",))
    def test_a_battery_that_cannot_be_read_does_not_stop_pyui(self, name, device):
        for battery in ("battery", "axp2202-battery"):
            os.remove(f"/sys/class/power_supply/{battery}/status")
        for node in ("ac", "usb"):
            os.remove(f"/sys/class/power_supply/{node}/online")
        self.assertEqual(self.host.read_fresh(device, "get_charge_status"), ChargeStatus.DISCONNECTED)
        if name not in ANBERNICS:
            for node in self.CAPACITY_NODES:
                os.remove(node)
            self.assertEqual(self.host.read_fresh(device, "get_battery_percent"), 0)

    def test_the_first_minis_ask_read_battery_and_a_gpio(self):
        device = self.host.build("MIYOO_MINI")
        self.host.answers["read_battery"] = "64\n"
        self.assertEqual(self.host.read_fresh(device, "get_battery_percent"), 64)
        self.host.write("/sys/devices/gpiochip0/gpio/gpio59/value", "1\n")
        self.assertEqual(self.host.read_fresh(device, "get_charge_status"), ChargeStatus.CHARGING)
        self.host.write("/sys/devices/gpiochip0/gpio/gpio59/value", "0\n")
        self.assertEqual(self.host.read_fresh(device, "get_charge_status"), ChargeStatus.DISCONNECTED)
        self.host.answers["read_battery"] = OSError("not there")
        os.remove("/sys/devices/gpiochip0/gpio/gpio59/value")
        self.assertEqual(self.host.read_fresh(device, "get_battery_percent"), 0)
        self.assertEqual(self.host.read_fresh(device, "get_charge_status"), ChargeStatus.DISCONNECTED)

    def test_the_later_minis_ask_axp_test(self):
        device = self.host.build("MIYOO_MINI_PLUS")
        for answer, percent, status in (('{"battery":64, "voltage":3900, "charging":3}\n', 64, ChargeStatus.CHARGING),
                                        ('{"battery":12, "charging":0}', 12, ChargeStatus.DISCONNECTED),
                                        ("", 0, ChargeStatus.DISCONNECTED), (OSError("x"), 0, ChargeStatus.DISCONNECTED)):
            self.host.answers["/customer/app/axp_test"] = answer
            self.assertEqual(self.host.read_fresh(device, "get_battery_percent"), percent)
            self.assertEqual(self.host.read_fresh(device, "get_charge_status"), status)

    @on_each(("MIYOO_FLIP",) + ANBERNICS)
    def test_the_lid(self, name, device):
        node = "/sys/devices/platform/hall-mh248/hallvalue" if name == "MIYOO_FLIP" else "/sys/class/power_supply/axp2202-battery/hallkey"
        self.assertFalse(device.is_lid_closed())  # no lid
        self.host.write(node, "1\n")
        self.assertFalse(device.is_lid_closed())
        self.host.write(node, "0\n")
        self.assertTrue(device.is_lid_closed())

    @on_each(("MIYOO_FLIP", "MIYOO_A30", "MIYOO_MINI_PLUS"))
    def test_headphones(self, name, device):
        self.host.write("/sys/class/gpio/gpio150/value", "1\n")
        self.assertFalse(device.are_headphones_plugged_in())
        self.host.write("/sys/class/gpio/gpio150/value", "0\n")
        self.assertTrue(device.are_headphones_plugged_in())

    @on_each(DARKMOSS + ("MIYOO_FLIP",))
    def test_a_television(self, name, device):
        by_connector = name in ("MIYOO_FLIP", "MINILOONG_POCKET1")
        if by_connector:
            self.host.write("/sys/class/drm/card0-HDMI-A-1/status", "disconnected\n")
        self.assertFalse(self.host.read_fresh(device, "should_scale_screen"))
        self.host.write("/sys/class/drm/card0-HDMI-A-1/status", "connected\n")
        self.host.write("/sys/class/extcon/hdmi/cable.0/state", "1\n")
        self.assertTrue(self.host.read_fresh(device, "should_scale_screen"))
        self.assertEqual((device.output_screen_width(), device.output_screen_height()), (1920, 1080))
        self.assertGreater(device.get_scale_factor(), 1)

    def test_a_flip_without_hdmi_status(self):
        device = self.host.build("MIYOO_FLIP")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertFalse(self.host.read_fresh(device, "is_hdmi_connected"))

    FIRMWARE = {"MIYOO_FLIP": ("/usr/miyoo/version", "20250228\n", "20250228"), "MIYOO_A30": ("/usr/miyoo/version", "1.1\n", "1.1"),
                "TRIMUI_BRICK": ("/etc/version", "1.0.6\n", "1.0.6"), "GKD_PIXEL2": ("/etc/release", "Twig 4\n", "Twig 4"),
                "ANBERNIC_RG28XX": ("/etc/baseos-release", 'BASEOS_TARGET="rg28xx"\nBASEOS_VERSION="1.4"\n', "BaseOS 1.4"),
                "RGB30": ("/etc/os-release", 'OS_NAME="DARKMOSS"\nOS_VERSION="v2"\n', "dArkMoss v2"),
                "AISLPC_POCKET_AIS": ("/etc/os-release", 'OS_NAME="ROCKNIX"\nOS_VERSION="2025"\n', "AisOS 2025")}

    @on_each(FIRMWARE)
    def test_the_firmware_version(self, name, device):
        path, text, version = self.FIRMWARE[name]
        self.assertEqual(device.get_fw_version(), "Unknown")
        self.host.write(path, text)
        self.assertEqual(device.get_fw_version(), version)

    @on_each(MINIS)
    def test_the_minis_firmware_version(self, name, device):
        for answer, version in (("miyoo_version=202510011046\n", "202510011046"), ("odd\n", "odd"), ((1, ""), "Unknown")):
            self.host.answers["/etc/fw_printenv miyoo_version"] = answer
            self.assertEqual(device.get_fw_version(), version)


class DisplayHardwareTest(DeviceModelTestCase):
    """What a level set in the menu becomes on its way to the panel."""

    def set_backlight(self, device, level):
        device.system_config.set_backlight(level)
        device._set_lumination_to_config()

    BACKLIGHT_FILES = {
        "MIYOO_FLIP": ("/sys/class/backlight/backlight/brightness", "1", "80", "220"),
        "MIYOO_A30": ("/sys/devices/virtual/disp/disp/attr/lcdbl", "2", "9", "255"),
        "TRIMUI_SMART_PRO_S": ("/sys/class/backlight/backlight0/brightness", "1", "125", "255"),
        "GKD_PIXEL2": ("/sys/class/backlight/backlight/brightness", "1", "125", "255"),
        "RGB30": ("/sys/class/backlight/backlight/brightness", "4", "48", "255"),
        "MINILOONG_POCKET1": ("/sys/class/backlight/backlight/brightness", "70", "103", "135"),
        "A10MINI": ("/sys/class/backlight/backlight/brightness", "3", "30", "160"),
        "SPRIG_MIYOO_MINI": ("/sys/class/pwm/pwmchip0/pwm0/duty_cycle", "3", "20", "100"),
        "MIYOO_MINI_V4": ("/sys/class/pwm/pwmchip0/pwm0/duty_cycle", "0", "50", "100"),
    }

    @on_each(BACKLIGHT_FILES)
    def test_the_backlight_file(self, name, device):
        path, *values = self.BACKLIGHT_FILES[name]
        self.host.write(path, "")
        for level, value in zip((0, 5, 10), values):
            self.set_backlight(device, level)
            self.assertEqual(self.host.read(path), value)

    @on_each(BACKLIGHT_FILES)
    def test_brighter_is_never_darker(self, name, device):
        path = self.BACKLIGHT_FILES[name][0]
        self.host.write(path, "")
        written = []
        for level in range(11):
            self.set_backlight(device, level)
            written.append(int(self.host.read(path)))
        self.assertEqual(written, sorted(set(written)))

    @on_each(TRIMUIS[:3] + ANBERNICS)
    def test_the_backlight_through_the_display_driver(self, name, device):
        del self.host.ioctls[:]
        for level in (10, 0):
            self.set_backlight(device, level)
        values = [list(args) if not isinstance(args, bytes) else list(struct.unpack("QQQQ", args)) for _, args in self.host.ioctls]
        self.assertEqual([request for request, _ in self.host.ioctls], [0x102, 0x102])
        lowest = {"ANBERNIC_RGXX720480": 1}.get(name, 5) if name in ANBERNICS else 1
        self.assertEqual(values, [[0, 127 if name in ANBERNICS else 255, 0, 0], [0, lowest, 0, 0]])

    @on_each(COMMAND_DARKMOSS + ("AISLPC_POCKET_AIS",))
    def test_the_backlight_command(self, name, device):
        self.pyui_config(backlightCmd="/mnt/SDCARD/backlight.sh")
        self.set_backlight(device, 5)
        self.assertEqual(self.host.commands, [])  # the script is not there
        self.host.write("/mnt/SDCARD/backlight.sh")
        self.set_backlight(device, 5)
        self.set_backlight(device, 99)
        self.assertEqual(self.host.commands, [["/mnt/SDCARD/backlight.sh", "5"], ["/mnt/SDCARD/backlight.sh", "10"]])
        self.host.answers["/mnt/SDCARD/backlight.sh"] = OSError("busy")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.set_backlight(device, 5)

    def test_the_backlight_on_muos(self):
        self.set_backlight(self.host.build("ANBERNIC_MUOS"), 8)
        self.assertEqual(self.host.commands[-1], ["/opt/muos/script/device/bright.sh", "200"])

    def test_a_backlight_that_cannot_be_written_only_logs(self):
        for name in ("MIYOO_A30", "TRIMUI_SMART_PRO_S", "RGB30", "MINILOONG_POCKET1"):
            with self.subTest(device=name):
                device = self.host.build(name)
                with mock.patch("builtins.open", side_effect=OSError("read-only")), \
                        self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
                    self.set_backlight(device, 5)

    def levels(self, device):
        config = device.system_config
        config.set_brightness(11)
        config.set_contrast(12)
        config.set_saturation(13)
        config.set_hue(14)
        for name in ("brightness", "contrast", "saturation", "hue"):
            getattr(device, f"_set_{name}_to_config")()

    @on_each(("MIYOO_FLIP", "GKD_PIXEL2"))
    def test_colours_by_modetest(self, name, device):
        self.levels(device)
        self.assertEqual(self.host.commands, [["modetest", "-M", "rockchip", "-a", "-w", f"179:{setting}"] for setting in
                                              ("brightness:55", "contrast:60", "saturation:65", "hue:70")])

    @on_each(TRIMUIS[:3])
    def test_colours_on_the_trimuis(self, name, device):
        self.levels(device)
        folder = "/sys/devices/virtual/disp/disp/attr/"
        self.assertEqual([self.host.read(folder + node) for node in ("enhance_bright", "enhance_contrast", "enhance_saturation", "color_temperature")],
                         ["55", "60", "65", "20"])

    # The rest have no control that takes blue out: a hue that rotates the colours, or none.
    WARM = {"MIYOO_FLIP", *TRIMUIS[:3], *MINIS, *SPRIG_MINIS}

    @on_each(ALL)
    def test_warm_is_offered_where_it_filters_blue(self, name, device):
        os.environ.pop("RGB_CMD", None)
        if name == "MIYOO_FLIP":
            self.assertNotIn("warm", device.display_profiles())
            os.environ["RGB_CMD"] = "/x/rgb.sh"
        expected = name in self.WARM or (name in DARKMOSS and device.PANEL_CALIBRATION)
        with mock.patch.object(darkmoss_device.shutil, "which", return_value="/usr/bin/gammastep"):
            self.assertEqual("warm" in device.display_profiles(), expected)

    def test_colour_balance_on_the_flip(self):
        device = self.host.build("MIYOO_FLIP")
        os.environ["RGB_CMD"] = "/x/display.sh rgb"
        device.set_disp_blue(77)
        self.assertEqual(self.host.commands, [["/x/display.sh", "rgb", "128", "128", "77"]])

    def test_colours_on_the_a30(self):
        self.levels(self.host.build("MIYOO_A30"))
        self.assertEqual(self.host.read("/sys/devices/virtual/disp/disp/attr/enhance"), "1,55,60,65,70")

    @on_each(SPRIG_MINIS)
    def test_colours_on_sprig(self, name, device):
        self.levels(device)
        device.system_config.save_config()
        device.set_disp_red(10)
        device.set_disp_green(200)
        device.set_disp_blue(128)
        self.assertEqual(self.host.commands[-1], ["/mnt/SDCARD/sprig/scripts/display_control.sh", "55", "65", "60", "70", "48", "200", "128"])
        device.system_config.set_brightness(0)
        device.system_config.set_contrast(0)
        device._set_brightness_to_config()
        self.assertEqual(self.host.commands[-1][1:4], ["25", "65", "25"])  # never a black screen

    @on_each(("RGB30",))
    def test_colours_on_darkmoss_where_the_panel_has_them(self, name, device):
        tool = "/usr/local/bin/panel_drm_tool"
        self.host.answers[tool + " list"] = ("Card /dev/dri/card0\nConnector: 130\n  mode 720x720\n  property (6): contrast = 50\n"
                                             "  property (7): hue = 50\n")
        with mock.patch.object(darkmoss_device.shutil, "which", return_value=None):
            self.assertFalse(device.supports_hue_calibration())
        with mock.patch.object(darkmoss_device.shutil, "which", return_value="/usr/bin/gammastep"):
            self.assertEqual([device.supports_brightness_calibration(), device.supports_contrast_calibration(),
                              device.supports_saturation_calibration(), device.supports_hue_calibration()], [False, True, False, True])
            del self.host.commands[:]
            self.levels(device)
            device.system_config.set_hue(10)
            device._set_hue_to_config()
        self.assertEqual(self.host.commands, [
            [tool, "set", "/dev/dri/card0", "130", "contrast", "60"],
            ["gammastep", "-m", "drm", "-O", "5100", "-P"],
            ["gammastep", "-m", "drm", "-x"],
        ])

    @on_each(("MIYOO_FLIP", "MIYOO_A30"))
    def test_levels_an_old_hotkey_saved_as_text(self, name, device):
        for saved, level in (("7", 7), ("bright", 5), ("99", 10)):
            device.system_config.set_backlight(saved)
            device._save_levels_as_numbers()
            self.assertEqual(device.system_config.backlight, level)
            device.system_config.reload_config()
            self.assertEqual(device.system_config.backlight, level)
        if name == "MIYOO_FLIP":
            for saved, level in (("12", 12), ("?", 10), ("0", 1)):
                device.system_config.set_contrast(saved)
                device._save_levels_as_numbers()
                self.assertEqual(device.system_config.contrast, level)


class LaunchTest(DeviceModelTestCase):
    """Starting games, apps and commands."""

    # These leave a command for the launcher script and exit.
    BY_FILE = [name for name in ALL if name not in ("ANBERNIC_MUOS", "ROCKNIX_RGDS")]
    # These run the game themselves.
    MENU_OPTIONS = {"Emulator": {"options": ["gambatte"], "selected": "gambatte"}}

    def setUp(self):
        super().setUp()
        self.patch(Theme, "check_and_create_ra_assets", mock.Mock())
        self.patch(Controller, "clear_input_queue", mock.Mock())
        config = mock.Mock(**{"get_emu_folder.return_value": "/mnt/SDCARD/Emu/GB", "get_launch.return_value": "launch.sh",
                              "get_menu_options.return_value": self.MENU_OPTIONS})
        self.rom = SimpleNamespace(rom_file_path='/mnt/SDCARD/Roms/GB/It\'s "$5".gb', game_system=SimpleNamespace(game_system_config=config))

    @on_each(BY_FILE)
    def test_a_game(self, name, device):
        with self.assertRaises(SystemExit):
            device.run_game(self.rom)
        command = self.host.read("/tmp/cmd_to_run.sh").replace("\\launch.sh", "/launch.sh")
        prefix = "LD_PRELOAD=/customer/lib/libpadsp.so " if name in MINIS + SPRIG_MINIS else ""
        self.assertEqual(command, f'chmod a+x "/mnt/SDCARD/Emu/GB/launch.sh";{prefix}"/mnt/SDCARD/Emu/GB/launch.sh" '
                                  '"/mnt/SDCARD/Roms/GB/It\'s \\"\\$5\\".gb"')
        self.assertIn(("deinit_display",), self.shown)

    @on_each(BY_FILE)
    def test_an_app(self, name, device):
        with self.assertRaises(SystemExit):
            device.run_app("/mnt/SDCARD/App/My App", "launch.sh")
        self.assertEqual(self.host.read("/tmp/cmd_to_run.sh"), 'cd "/mnt/SDCARD/App/My App"; chmod a+x "launch.sh"; "launch.sh"')
        with self.assertRaises(SystemExit):  # a command line with arguments of its own, from a game's options
            device.run_app("/mnt/SDCARD/Emu/GB", 'tool.sh "a.gb"')
        self.assertEqual(self.host.read("/tmp/cmd_to_run.sh"), 'cd "/mnt/SDCARD/Emu/GB"; tool.sh "a.gb"')

    @on_each(ALL)
    def test_a_command(self, name, device):
        self.host.typed.clear()
        device.run_cmd(["/mnt/SDCARD/x.sh", "1"], "/mnt/SDCARD")
        self.assertEqual((self.host.runs[-1].args, self.host.runs[-1].cwd), (["/mnt/SDCARD/x.sh", "1"], "/mnt/SDCARD"))

    def test_the_command_file_goes_away(self):
        self.host.write("/tmp/cmd_to_run.sh", "x")
        MiyooTrimCommon.delete_cmd_to_run()
        self.assertFalse(self.host.has("/tmp/cmd_to_run.sh"))
        MiyooTrimCommon.delete_cmd_to_run()  # and is not missed

    def test_a_mini_runs_retroarch_itself_outside_mainui_mode(self):
        self.pyui_config(mimicMiyooMainUiMode=False)
        device = self.host.build("MIYOO_MINI_PLUS")
        self.MENU_OPTIONS["Emulator"]["devices"] = ["MIYOO_MINI_PLUS"]
        device.panel._last_csc = (1, 2, 3, 4)
        os.environ["SDL_VIDEODRIVER"] = "mmiyoo"
        self.host.write("/mnt/SDCARD/miyoo/lib/libpadsp.so")
        with mock.patch.object(os, "sync", create=True):
            device.run_game(self.rom)
        run = self.host.runs[-1]
        self.assertEqual((run.args[0], run.args[-2:], run.cwd),
                         ("/mnt/SDCARD/RetroArch/retroarch",
                          ["/mnt/SDCARD/RetroArch/.retroarch/cores/gambatte_libretro.so", self.rom.rom_file_path], "/mnt/SDCARD/RetroArch"))
        self.assertEqual((run.env["LD_PRELOAD"], run.env["HOME"]), ("/mnt/SDCARD/miyoo/lib/libpadsp.so", "/mnt/SDCARD/RetroArch"))
        self.assertNotIn("SDL_VIDEODRIVER", run.env)
        self.assertEqual(os.environ["SDL_VIDEODRIVER"], "mmiyoo")
        self.assertEqual([args[0] for args in self.shown], ["deinit_display", "init"])
        self.assertIsNone(device.panel._last_csc)  # RetroArch changed the colours: they are written again

    def test_a_mini_with_no_core_for_the_game_says_so(self):
        self.pyui_config(mimicMiyooMainUiMode=False)
        device = self.host.build("MIYOO_MINI_PLUS")
        self.rom.game_system.game_system_config.get_menu_options.return_value = {}
        device.run_game(self.rom)
        self.assertEqual((self.messages(), self.host.runs), (["No core found"], []))

    def test_a_game_on_rocknix(self):
        device = self.host.build("ROCKNIX_RGDS")
        device.run_game(self.rom)
        run = self.host.runs[-1]
        self.assertEqual((run.args[0], run.args[-2:]), ("/mnt/SDCARD/RetroArch/ra64.rgds",
                         ["/mnt/SDCARD/RetroArch/.retroarch/cores64/gambatte_libretro.so", self.rom.rom_file_path]))
        self.assertEqual([args[0] for args in self.shown], ["deinit_display", "init"])
        self.rom.game_system.game_system_config.get_menu_options.return_value = {}
        device.run_game(self.rom)
        self.assertEqual((self.messages(), len(self.host.runs)), (["No core found"], 1))

    def test_an_app_on_rocknix_starts_in_its_own_folder(self):
        # The menu hands over the app's folder and the "launch" of its config.json, such as "launch.sh".
        self.host.build("ROCKNIX_RGDS").run_app("/mnt/SDCARD/App/Clock", "launch.sh")
        run = self.host.runs[-1]
        self.assertEqual(os.path.join(run.cwd, run.args[0]).replace("\\", "/"), "/mnt/SDCARD/App/Clock/launch.sh")
        # A game's launch option comes with the game's path
        Device.get_device().run_app("/mnt/SDCARD/Emu/GB", '/mnt/SDCARD/Emu/GB/cheats.sh "/mnt/SDCARD/Roms/GB/A B.gb"')
        run = self.host.runs[-1]
        self.assertEqual((run.args, run.cwd), ('/mnt/SDCARD/Emu/GB/cheats.sh "/mnt/SDCARD/Roms/GB/A B.gb"', "/mnt/SDCARD/Emu/GB"))

    def test_games_and_apps_on_muos(self):
        device = self.host.build("ANBERNIC_MUOS")
        self.assertIsNotNone(device.run_game(self.rom))  # the process, for the in-game menu
        self.assertEqual([part.replace("\\", "/") for part in self.host.commands[-1]], ["/mnt/SDCARD/Emu/GB/launch.sh", self.rom.rom_file_path])
        device.run_app("/mnt/mmc/MUOS/application/Clock", "/mnt/mmc/MUOS/application/Clock/mux_launch.sh")
        self.assertEqual((self.host.runs[-1].args, self.host.runs[-1].cwd),
                         (["/mnt/mmc/MUOS/application/Clock/mux_launch.sh"], "/mnt/mmc/MUOS/application/Clock"))

    def test_the_stock_menu_on_a_miyoo(self):
        self.host.build("MIYOO_FLIP").launch_stock_os_menu()
        self.assertEqual(self.host.commands, ["/usr/miyoo/bin/runmiyoo-original.sh"])


class MiyooFlipTest(DeviceModelTestCase):
    def test_sleep(self):
        self.host.build("MIYOO_FLIP").sleep()
        self.assertEqual((self.host.read("/sys/power/mem_sleep"), self.host.read("/sys/power/state")), ("deep", "mem"))

    @on_each(("MIYOO_FLIP", "MIYOO_A30"))
    def test_the_headphone_pin_is_exported_once(self, name, device):
        device.init_gpio()
        self.assertEqual(self.host.read("/sys/class/gpio/export"), "150")
        self.host.folder("/sys/class/gpio/gpio150")
        self.host.write("/sys/class/gpio/export", "")
        device.init_gpio()
        self.assertEqual(self.host.read("/sys/class/gpio/export"), "")  # already there: another write fails

    @on_each(("MIYOO_FLIP", "MIYOO_A30"))
    def test_waking_the_sound_leaves_the_volume_as_it_was(self, name, device):
        # The volume keys clamp at the ends: at the top, up then down is one step quieter.
        self.pyui_config(mimicMiyooMainUiMode=False)
        volume = []
        self.patch(device, "volume_up", lambda: volume.append(min(100, volume[-1] + 5)))
        self.patch(device, "volume_down", lambda: volume.append(max(0, volume[-1] - 5)))
        for level in (50, 0, 100):
            with self.subTest(volume=level):
                device.system_config.set_volume(level)
                volume[:] = [level]
                device.fix_sleep_sound_bug()
                self.assertEqual(len(volume), 3)
                self.assertEqual(volume[-1], level)

    @on_each(("MIYOO_FLIP", "MIYOO_A30"))
    def test_the_volume_is_left_alone_in_mainui_mode(self, name, device):
        self.pyui_config(mimicMiyooMainUiMode=True)
        device.fix_sleep_sound_bug()
        self.assertEqual(self.host.commands, [])

    STOCK_CONFIGS = {"MIYOO_FLIP": "/userdata/system.json", "MIYOO_A30": "/config/system.json",
                     **{name: "/mnt/UDISK/system.json" for name in TRIMUIS}}

    @on_each(STOCK_CONFIGS)
    def test_the_theme_is_told_to_the_stock_menu(self, name, device):
        path = self.STOCK_CONFIGS[name]
        self.assertTrue(json.loads(self.host.read(path)))  # put there when it is missing
        device.set_theme("/mnt/SDCARD/Themes/X/")
        self.assertEqual(json.loads(self.host.read(path))["theme"], "/mnt/SDCARD/Themes/X/")

    def test_a_zone_chosen_on_the_flip_is_kept_for_the_stock_system_too(self):
        self.pyui_config(timezoneDir="/usr/share/zoneinfo")
        device = self.host.build("MIYOO_FLIP")
        self.host.write("/usr/share/zoneinfo/Asia/Tokyo", "TZif2")
        self.host.write("/userdata/timezone", "old")
        self.host.folder("/userdata/localtime/odd")  # a folder in the way
        with mock.patch.object(device_common.PyUiConfig, "get_timezone_dir", return_value="/usr/share/zoneinfo"):
            self.assertTrue(device.apply_timezone("Asia/Tokyo"))
            self.assertEqual((self.host.read("/userdata/localtime"), self.host.read("/userdata/timezone")), ("TZif2", "TZif2"))
            self.assertEqual(self.messages(), ["Timezone updated"])
            self.assertFalse(device.apply_timezone("Asia/Atlantis"))
        self.assertEqual(self.shown[-1][0], "write_message_multiline")


class HardwarePollerTest(DeviceModelTestCase):
    """The loop that follows the headphone socket and the lid."""

    def poller(self, name="MIYOO_FLIP"):
        self.device = self.host.build(name)
        return MiyooFlipPoller(self.device)

    def test_the_sound_follows_the_headphones(self):
        poller = self.poller()
        for value, path in (("1", "SPK"), ("0", "HP"), ("1", "SPK")):
            self.host.write("/sys/class/gpio/gpio150/value", value)
            poller.check_audio()
            poller.check_audio()  # once per change
            self.assertEqual(self.host.commands, [["amixer", "sset", "Playback Path", path]])
            del self.host.commands[:]

    def test_closing_the_lid_sleeps(self):
        poller = self.poller()
        self.host.write("/sys/devices/platform/hall-mh248/hallvalue", "1")
        poller.check_lid()
        self.assertEqual(self.host.read("/sys/power/state"), "")
        self.host.write("/sys/devices/platform/hall-mh248/hallvalue", "0")
        poller.check_lid()
        self.assertEqual(self.host.read("/sys/power/state"), "mem")

    def test_it_looks_once_a_second(self):
        poller = self.poller()

        class Stop(BaseException):
            pass

        # As shipped, the CFW's own scripts follow the socket and the lid
        for in_charge, looks in ((True, 3), (False, 0)):
            self.pyui_config(enableButtonWatchers=in_charge)
            with self.subTest(in_charge=in_charge), mock.patch.object(poller, "check_audio") as audio, \
                    mock.patch.object(poller, "check_lid") as lid, \
                    mock.patch("time.sleep", side_effect=[None, None, Stop]) as sleep, self.assertRaises(Stop):
                poller.continuously_monitor()
            self.assertEqual((audio.call_count, lid.call_count, sleep.call_args[0]), (looks, looks, (1,)))


class TrimUITest(DeviceModelTestCase):
    @on_each(TRIMUIS)
    def test_sleep(self, name, device):
        device.sleep()
        self.assertEqual(self.host.read("/sys/power/state"), "mem")

    def test_the_brick_pro_amplifier_is_on_only_while_the_menu_has_sounds(self):
        device = self.host.build("TRIMUI_BRICK_PRO")
        switch = ["amixer", "-q", "-c", "0", "cset", "name=HpSpeaker Switch"]
        config = device.system_config
        for click, music, expected in ((True, False, ["on"]), (False, True, ["on"]), (False, False, ["on", "off"])):
            with mock.patch.object(config, "play_button_press_sound", lambda: click), mock.patch.object(config, "play_bgm", lambda: music):
                del self.host.commands[:]
                device.menu_sound_settings_changed()
                self.assertEqual(self.host.commands, [switch + [state] for state in expected])
        self.host.answers["amixer"] = OSError("none")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            device.sync_speaker_amp()

    def test_the_brick_pro_amplifier_is_on_for_games_and_apps(self):
        device = self.host.build("TRIMUI_BRICK_PRO")
        for start in ("run_game", "run_app", "run_cmd"):
            with mock.patch.object(MiyooTrimCommon, start) as run:
                del self.host.commands[:]
                getattr(device, start)(*{"run_game": ["rom"], "run_app": ["folder", "launch"], "run_cmd": [["x"]]}[start])
                self.assertEqual([command[-1] for command in self.host.commands], ["on"])
                run.assert_called_once()

    def test_the_brick_pro_volume_keys_do_not_leave_the_amplifier_on(self):
        device = self.host.build("TRIMUI_BRICK_PRO")
        for sounds, timers in ((True, 0), (False, 1)):
            with mock.patch.object(device, "_menu_sounds_enabled", return_value=sounds), mock.patch.object(threading, "Timer") as timer:
                self.assertEqual(device.map_key(115), ControllerInput.VOLUME_UP)
                self.assertEqual(device.map_key(116), ControllerInput.POWER_BUTTON)
                self.assertEqual(timer.call_count, timers)

    def test_a_zone_is_linked_for_the_rest_of_the_system(self):
        device = self.host.build("TRIMUI_BRICK")
        self.host.write("/usr/share/zoneinfo/Asia/Tokyo", "TZif2")
        with mock.patch.object(device_common.PyUiConfig, "get_timezone_dir", return_value="/usr/share/zoneinfo"):
            self.assertTrue(device.apply_timezone("Asia/Tokyo"))
            self.assertEqual([[part.replace("\\", "/") for part in command] for command in self.host.commands],
                             [["ln", "-sf", "/usr/share/zoneinfo/Asia/Tokyo", "/etc/localtime"], ["hwclock", "-w", "-u"]])
            del self.host.commands[:]
            self.assertFalse(device.apply_timezone("Asia/Atlantis"))
            self.assertEqual(self.host.commands, [])
            self.host.answers.update({"ln": (1, ""), "hwclock": (1, "")})
            self.assertTrue(device.apply_timezone("Asia/Tokyo"))  # the process has the zone all the same

    def test_turning_off_and_restarting_wait_for_the_system(self):
        self.pyui_config(poweroffCmd="", rebootCmd="")
        device = self.host.build("TRIMUI_BRICK")
        device.power_off()
        self.assertEqual((self.host.commands[-1], self.host.sleeps[-1]), (["poweroff"], 10))
        device.reboot()
        self.assertEqual((self.host.commands[-1], self.host.sleeps[-1]), (["reboot"], 10))
        self.assertEqual(self.messages(), ["Rebooting..."])

    def test_the_smart_pro_restarts_its_input_daemon_after_calibration(self):
        device = self.host.build("TRIMUI_SMART_PRO")
        self.pyui_config(inputDaemonRestartCmd="/mnt/SDCARD/restart.sh")
        with self.assertRaises(RuntimeError):
            device.apply_stick_calibration()
        self.host.write("/mnt/SDCARD/restart.sh")
        self.host.write("/dev/input/event3")
        before = device.volume_key_watcher.fd = os.open("/dev/input/event3", os.O_RDONLY)
        with mock.patch.object(os, "close") as close:
            device.apply_stick_calibration()
        self.assertEqual(self.host.commands, [["/mnt/SDCARD/restart.sh"]])
        self.assertNotEqual(device.volume_key_watcher.fd, before)  # the pad came back as a new node
        close.assert_called_once_with(before)
        os.close(before)

    def test_the_smart_pro_s_waits_for_the_boot_screen(self):
        self.host.build("TRIMUI_SMART_PRO_S")  # no lock: no wait
        self.host.write(TrimUISmartProS.EARLY_MODESET_LOCK)
        with mock.patch("fcntl.flock", create=True) as flock:
            self.host.build("TRIMUI_SMART_PRO_S")
        flock.assert_called_once()

    def test_the_smart_pro_s_volume(self):
        device = self.host.build("TRIMUI_SMART_PRO_S")
        settings = json.loads(self.host.read(TrimUISmartProS.VOLUME_FILE))
        for text, volume, shown in ((json.dumps({**settings, "vol": 12}), 60, [60]), ("{", 60, []), (json.dumps({**settings, "vol": 0}), 0, [0])):
            del self.shown[:]
            self.host.write(TrimUISmartProS.VOLUME_FILE, text)
            device.on_mainui_config_change()
            self.assertEqual((device.get_volume(), self.volumes()), (volume, shown))
        os.remove(TrimUISmartProS.VOLUME_FILE)
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            device.on_mainui_config_change()

    def test_input_from_sdl(self):
        device = self.host.build("TRIMUI_BRICK")
        device.sdl_button_to_input = {0: ControllerInput.B}
        self.assertEqual(device.map_digital_input(0), ControllerInput.B)
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertEqual(device.map_digital_input(1), ControllerInput.UNKNOWN)
            self.assertIsNone(device.map_analog_input(0, 500))


class AnbernicModelTest(DeviceModelTestCase):
    def test_settings_from_before_the_rename_are_kept(self):
        self.host.write("/mnt/SDCARD/Saves/anbernic-rg34xxsp-system.json", '{"vol": 9, "backlight": 4}')
        self.assertEqual(self.host.build("ANBERNIC_RG28XX").get_volume(), 45)
        self.assertEqual(json.loads(self.host.read("/mnt/SDCARD/Saves/anbernic-rg-xx-system.json"))["vol"], 9)
        self.host.write("/mnt/SDCARD/Saves/anbernic-rg34xxsp-system.json", '{"vol": 1}')
        self.assertEqual(self.host.build("ANBERNIC_RG28XX").get_volume(), 45)  # only the first time

    def test_names_from_the_base_system(self):
        for target, writable, names in (("rg40xx-h", False, ["ANBERNIC_RGXX_RGB"]), ("rg34xx-sp", True, ["ANBERNIC_RGXX_LID_WAKE"]),
                                        ("rg35xx-plus", True, []), ("rg35xx-sp", False, [])):
            with self.subTest(target):
                self.host.write("/etc/baseos-release", f'BASEOS_VERSION="1"\nBASEOS_TARGET="{target}"\n')
                with mock.patch.object(os, "access", return_value=writable):
                    device = self.host.build("ANBERNIC_RGXX640480")
                self.assertEqual(device.get_device_names()[2:], names)

    @on_each(("ANBERNIC_RG28XX",))
    def test_wifi_by_a_dongle(self, name, device):
        for status, supported in (({"radio": "1"}, True), ({"radio": "0"}, False), ({}, True)):
            with mock.patch.object(device, "_wifi_status", return_value=status):
                self.assertEqual(device.supports_wifi(), supported)

    @on_each(ANBERNICS)
    def test_the_picture_is_kept_while_another_program_draws(self, name, device):
        device.capture_framebuffer()
        device.restore_framebuffer()
        device.clear_framebuffer()
        self.assertEqual([command[1:3] for command in self.host.commands],
                         [["if=/dev/fb0", "of=/tmp/fb_backup.raw"], ["if=/tmp/fb_backup.raw", "of=/dev/fb0"], ["if=/dev/zero", "of=/dev/fb0"]])


class DarkmossModelTest(DeviceModelTestCase):
    def test_the_rg353m_touchscreen_is_found_by_what_it_reports(self):
        self.assertFalse(self.host.build("RG353M").supports_touch())
        for event, bits in (("event0", "3"), ("event1", "junk"), ("event2", ""), ("event4", "260800000000000 3")):
            self.host.write(f"/sys/class/input/{event}/device/capabilities/abs", bits + "\n")
        self.assertFalse(self.host.build("RG353M").supports_touch())  # event4's X position bit is in the higher word
        self.host.write("/sys/class/input/event7/device/capabilities/abs", "260800000000003\n")
        with mock.patch("controller.touch_watcher.TouchWatcher") as watcher:
            device = self.host.build("RG353M")
        self.assertTrue(device.supports_touch())
        watcher.assert_called_once_with("/dev/input/event7", device)

    @on_each(("MAGICX_XU10", "ANBERNIC_RG351P"))
    def test_wifi_needs_an_adapter(self, name, device):
        self.assertFalse(device.supports_wifi())
        self.host.folder("/sys/class/net/wlan0/phy80211")
        device.system_config.set_wifi(0)
        self.assertTrue(device.supports_wifi())  # so that it can be switched on
        device.system_config.set_wifi(1)
        for radio, supported in (("1", True), ("0", False)):
            with mock.patch.object(device, "_wifi_status", return_value={"radio": radio}):
                self.assertEqual(device.supports_wifi(), supported)

    @on_each(("RGB30",))
    def test_a_missing_pad_is_logged(self, name, device):
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR") as logged:
            device.get_controller_interface()
        self.assertIn("controls will not respond", logged.output[0])

    def test_a_volume_that_cannot_be_set_only_logs(self):
        for name in ("RGB30", "G350"):
            self.pyui_config(volumeCmd="/mnt/SDCARD/volume.sh")
            device = self.host.build(name)
            self.host.write("/mnt/SDCARD/volume.sh")
            self.host.answers.update({"amixer": OSError("none"), "/mnt/SDCARD/volume.sh": OSError("none")})
            with self.subTest(name), self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
                device.volume_up()


class RG351PPadTest(DeviceModelTestCase):
    """The RG351P's pad is a USB device that leaves and comes back, under another number."""

    class Stop(BaseException):
        """Ends a loop that would go on for ever."""

    def setUp(self):
        super().setUp()
        self.device = self.host.build("ANBERNIC_RG351P")

    def add_pad(self, number, phys="usb-1"):
        self.host.write(f"/sys/class/input/event{number}/device/name", rg351p.RG351P.PAD_NAME + "\n")
        self.host.write(f"/sys/class/input/event{number}/device/phys", phys + "\n")
        self.host.write(f"/dev/input/event{number}", "")

    def ranges(self, low, high):
        return mock.patch.object(rg351p.RG351PPad, "read_abs_range", return_value=(low, high))

    def test_the_pad_that_is_there(self):
        self.add_pad(4)
        with self.ranges(0, 4095):
            watcher = self.device.get_controller_interface()
        self.assertIsNotNone(watcher.fd)
        self.assertEqual(watcher.event_path, "/dev/input/event4")
        stick = watcher.mapping_provider.get_mapped_events(KeyEvent(3, min(watcher.mapping_provider.STICK_AXES), 0))
        self.assertTrue(any(r.key_state == KeyState.PRESS for r in stick))  # 0 is all the way over, not the middle

    def test_an_axis_without_a_range_is_not_read(self):
        provider = rg351p.RG351PKeyMappingProvider({})
        with mock.patch.object(rg351p.RG351PPad, "read_abs_range", return_value=None), \
                self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            provider.load_stick_ranges("/dev/input/event4")
        self.assertIsNone(provider.get_mapped_events(KeyEvent(3, min(provider.STICK_AXES), 4000)))

    def test_a_pad_that_comes_late_is_waited_for(self):
        watcher = self.device.get_controller_interface()
        self.assertIsNone(watcher.fd)
        watcher.held_controller_inputs["A"] = 1
        waits = []

        def wait(seconds):
            waits.append(seconds)
            if len(waits) == 2:
                self.add_pad(6)

        with mock.patch("time.sleep", wait), self.ranges(0, 4095), \
                mock.patch.object(named_pad.KeyWatcherController, "poll_keyboard") as poll:
            watcher.poll_keyboard()
        self.assertIsNotNone(watcher.fd)
        self.assertEqual((waits, watcher.held_controller_inputs), ([1.0, 1.0], {}))
        self.assertTrue(watcher.mapping_provider.stick_ranges.ranges)
        poll.assert_called_once()

    def test_a_proxy_that_takes_the_pad_over_is_followed(self):
        self.add_pad(4)
        with self.ranges(0, 4095):
            watcher = self.device.get_controller_interface()
        first = watcher.fd
        steps = iter([lambda: None, lambda: self.add_pad(9, rg351p.RG351P.PROXY_PHYS), lambda: None])

        def wait(seconds):
            step = next(steps, None)
            if step is None:
                raise self.Stop
            step()

        # Nodes are told apart by device number, which the made-up ones do not have.
        real_stat = os.stat
        device_of = lambda path, **kwargs: (SimpleNamespace(st_rdev=path) if str(path).startswith("/dev/input/") else real_stat(path, **kwargs))
        fds = {first: "/dev/input/event4"}
        real_open = os.open

        def open_node(path, flags):
            fd = real_open(path, flags)
            fds[fd] = path
            return fd

        with mock.patch("time.sleep", wait), mock.patch.object(os, "stat", device_of), mock.patch.object(os, "open", open_node), \
                mock.patch.object(os, "fstat", lambda fd: SimpleNamespace(st_rdev=fds[fd])), \
                mock.patch.object(rg351p.RG351PPad, "find_pad_node", side_effect=["/dev/input/event4", "/dev/input/event9", "/dev/input/event9"]), \
                self.assertRaises(self.Stop):
            watcher._follow_proxy()
        self.assertEqual(fds[watcher.fd], "/dev/input/event9")
        self.assertEqual(os.read(watcher._signal_read_fd, 10), b"\0")  # woken once, and not reopened after

    def test_a_pad_that_went_away_holds_nothing(self):
        provider = rg351p.RG351PKeyMappingProvider(self.device._button_mappings())
        for code in (rg351p.RG351P.SELECT_KEY, rg351p.RG351P.START_KEY, provider.R3_KEY):
            provider.get_mapped_events(KeyEvent(1, code, 1))
        provider.reset()
        self.assertEqual((provider.select_down, provider.menu_down, provider.select_released_by_chord, provider.thumb_pressed_as),
                         (False, False, False, {}))

    def test_a_signal_can_wake_the_reader(self):
        watcher = self.device.get_controller_interface()
        self.assertEqual(watcher.signal_wakeup_fd(), watcher._signal_write_fd)


class MiyooMiniTest(DeviceModelTestCase):
    STOCK = "/appconfigs/system.json"

    def mini(self, name="MIYOO_MINI_PLUS"):
        device = self.host.build(name)
        del self.host.commands[:]
        return device

    def test_the_sound_library_is_not_passed_on(self):
        os.environ["LD_PRELOAD"] = "/customer/lib/libpadsp.so"
        self.mini()
        self.assertNotIn("LD_PRELOAD", os.environ)

    def test_start_up_waits_for_the_memory_cleaner(self):
        self.host.write("/proc/77/stat", "77 (free mma) S 1 1")
        os.environ["PYUI_MMA_CLEANUP_PID"] = "77"
        steps = []

        def sleep(seconds):
            steps.append(seconds)
            if len(steps) == 3:
                self.host.write("/proc/77/stat", "77 (free mma) Z 1 1")  # ended, not collected yet

        with mock.patch("time.sleep", sleep):
            self.mini()
        self.assertEqual(steps, [0.01] * 3)
        self.assertNotIn("PYUI_MMA_CLEANUP_PID", os.environ)

    def test_start_up_does_not_wait_for_ever(self):
        self.host.write("/proc/77/stat", "77 (freemma) R 1 1")
        for pid, warnings in (("77", 1), ("78", 0), ("nonsense", 0)):
            os.environ["PYUI_MMA_CLEANUP_PID"] = pid
            clock = iter(range(0, 1000, 5))
            with self.subTest(pid), mock.patch.object(miyoo_mini_common.time, "monotonic", lambda: next(clock)), \
                    mock.patch.object(miyoo_mini_common.PyUiLogger, "get_logger") as logger:
                MiyooMiniCommon._wait_for_mma_cleanup()
            self.assertEqual(logger.return_value.warning.call_count, warnings)

    def test_the_volume_is_the_firmwares(self):
        device = self.mini()
        self.assertEqual(device.get_volume(), 0)  # not known yet
        for text, volume, shown in (('{"vol": 7, "x": 1}', 35, [35]), ('{"vol":7}', 35, []), ('{"vol":\t12}garbage"}', 60, [60]),
                                    ('{"x": 1}', 60, []), ("", 60, [])):
            with self.subTest(text):
                del self.shown[:]
                self.host.write(self.STOCK, text)
                device.on_mainui_config_change()
                self.assertEqual((device.get_volume(), self.volumes()), (volume, shown))

    def test_a_volume_key_reads_the_volume_at_once(self):
        self.pyui_config(enableButtonWatchers=True)
        device = self.mini()
        self.host.write(self.STOCK, '{"vol": 3}')
        device.special_input(ControllerInput.VOLUME_UP, 0.1)
        self.assertEqual(self.volumes(), [15])

    @on_each(("MIYOO_MINI_FLIP", "SPRIG_MIYOO_MINI_FLIP"))
    def test_the_mini_flip_volume_is_in_shared_memory(self, name, device):
        self.host.keymon_volume[6] = 11
        device.on_mainui_config_change()
        self.assertEqual(self.volumes(), [55])
        self.assertIn(device._watch_keymon_volume, [thread.target for thread in self.host.threads])

    def test_the_mini_flip_without_its_volume_daemon(self):
        libc = self.host.libraries[None]
        for shmget, shmat in ((-1, 0), (1, None), (1, 2 ** (8 * struct.calcsize("P")) - 1)):
            libc.shmget.return_value, libc.shmat.return_value = shmget, shmat
            device = self.mini("MIYOO_MINI_FLIP")
            self.assertIsNone(device.keymon_volume)
            self.assertTrue(hasattr(device, "mainui_config_thread"))  # the file is watched instead

    def test_settings_shared_with_the_firmware(self):
        device = self.mini()
        self.host.write(self.STOCK, '{"brightness": 1, "keep": "me"}')
        device.system_config.set_backlight(8)
        device._set_lumination_to_config()
        self.assertEqual(json.loads(self.host.read(self.STOCK)), {"brightness": 8, "keep": "me"})
        self.assertEqual(os.listdir("/appconfigs"), ["system.json"])

    def test_settings_the_firmware_left_garbled_are_edited_in_place(self):
        device = self.mini()
        self.host.write(self.STOCK, '{"brightness": 1}}}')
        device._update_stock_config("brightness", 8)
        command = self.host.commands[-1]
        self.assertEqual((command[:3], command[-1]), (["sed", "-i", "-r"], self.STOCK))
        self.assertEqual(self.host.read(self.STOCK), '{"brightness": 1}}}')  # sed's to change
        del self.host.commands[:]
        for text in ("", "[1]"):
            self.host.write(self.STOCK, text)
            device._update_stock_config("brightness", 8)
        os.remove(self.STOCK)
        device._update_stock_config("brightness", 8)
        self.assertEqual(self.host.commands, [])

    def test_the_backlight_does_not_press_start(self):
        # keymon is told through a helper that also sends KEY_ENTER, which is START on a Mini.
        device = self.mini()
        device.system_config.set_backlight(6)
        self.host.write(device.BACKLIGHT_PWM_DUTY_CYCLE, "")
        device._set_lumination_to_config()
        self.assertEqual([command[1:] for command in self.host.commands], [["1", "6", "--no-ui-refresh"]])
        del self.host.commands[:]
        os.remove(device.BACKLIGHT_PWM_DUTY_CYCLE)
        device._set_lumination_to_config()
        self.assertEqual([command[1:] for command in self.host.commands], [["1", "6"]])

    def test_the_shared_memory_helper(self):
        writer = self.mini().miyoo_mini_flip_shared_memory_writer
        names = ("volume", "brightness", "keymap", "mute", "volume_changed", "bgm_volume", "hibernate_delay", "adc_value", "lumination",
                 "hue", "saturation", "contrast", "unused", "audiofix")
        for key, name in enumerate(names):
            getattr(writer, f"set_{name}")(3)
            self.assertEqual(self.host.commands[-1][1:], [str(key), "3"], name)
        self.host.answers[str(writer.shared_memory_executable)] = subprocess.CalledProcessError(1, "x")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            writer.set_volume(1)

    def panel(self, *readable, disable_keeps=True):
        """The firmware's display library: GetLcdParam answers with these codes, then the last one again."""
        codes = list(readable)
        self.written = []

        def get(_, reference):
            code = codes.pop(0) if len(codes) > 1 else codes[0]
            if code == 0:
                params = reference._obj
                params.stCsc.eCscMatrix, params.u32Sharpness = 2, 9
            return code

        def write(_, reference):
            params, csc = reference._obj, reference._obj.stCsc
            self.written.append((csc.eCscMatrix, csc.u32Luma, csc.u32Contrast, csc.u32Hue, csc.u32Saturation, params.u32Sharpness))
            return 0

        library = mock.Mock(**{"MI_DISP_Enable.return_value": 0, "MI_DISP_Disable.return_value": 0, "MI_DISP_GetPubAttr.return_value": 0,
                               "MI_DISP_SetPubAttr.return_value": 0})
        library.MI_DISP_GetLcdParam.side_effect, library.MI_DISP_SetLcdParam.side_effect = get, write
        self.host.libraries["/config/lib/libmi_disp.so"] = library
        return library

    def colours(self, device, brightness=11, contrast=12, saturation=13):
        device.system_config.set_brightness(brightness)
        device.system_config.set_contrast(contrast)
        device.system_config.set_saturation(saturation)
        device.system_config.set_hue(10)
        device._set_contrast_to_config()

    def test_colours_go_to_the_panel(self):
        device, library = self.mini(), self.panel(0)
        self.colours(device)
        self.assertEqual(self.written, [(2, 55, 60, 50, 65, 9)])
        library.MI_DISP_Enable.assert_not_called()  # it answered as it was
        self.colours(device)
        self.assertEqual(len(self.written), 1)  # nothing changed
        self.colours(device, brightness=0, contrast=1, saturation=0)
        self.assertEqual(self.written[-1], (2, 10, 10, 50, 0, 9))  # never a black screen

    def test_the_display_system_is_started_when_that_is_enough(self):
        system = self.host.libraries["libmi_sys.so"] = mock.Mock()
        device, library = self.mini(), self.panel(31, 0)
        self.colours(device)
        system.MI_SYS_Init.assert_called_once()
        library.MI_DISP_Enable.assert_not_called()
        self.assertEqual(len(self.written), 1)

    def test_the_display_is_enabled_only_as_a_last_resort_and_handed_back(self):
        device, library = self.mini(), self.panel(31, 31, 0)
        self.colours(device)
        self.assertEqual((library.MI_DISP_Enable.call_count, library.MI_DISP_SetPubAttr.call_count, library.MI_DISP_Disable.call_count),
                         (2, 1, 1))
        self.assertEqual(self.written[-1], (2, 55, 60, 50, 65, 9))
        attributes = library.MI_DISP_SetPubAttr.call_args[0][1]._obj
        self.assertEqual((attributes.eIntfType, attributes.eIntfSync), (6, 32))

    def test_the_display_stays_enabled_when_the_panel_needs_it(self):
        device, library = self.mini(), self.panel(31, 31, 0, 31, 0)  # not readable once disabled
        self.colours(device)
        self.assertEqual((library.MI_DISP_Enable.call_count, library.MI_DISP_Disable.call_count), (3, 1))
        self.assertEqual(self.written[-1], (2, 55, 60, 50, 65, 9))

    def test_a_panel_that_never_answers_is_left_alone(self):
        device, library = self.mini(), self.panel(31)
        self.colours(device)
        self.colours(device, brightness=3)
        self.assertEqual((self.written, library.MI_DISP_SetPubAttr.call_count), ([], 1))  # tried once

    def test_no_display_library(self):
        self.assertFalse(self.mini().panel._apply_lcd_csc(50, 50, 50, 50))

    def test_a_read_that_fails_later_does_not_clear_the_matrix(self):
        device, library = self.mini(), self.panel(0, 31)
        self.colours(device)
        self.assertEqual(self.written, [(device.panel.DEFAULT_CSC_MATRIX, 55, 60, 50, 65, device.panel.DEFAULT_SHARPNESS)])

    def test_the_colour_balance(self):
        device = self.mini()
        self.host.write("/dev/mi_disp")
        self.host.write("/proc/mi_modules/mi_disp/mi_disp0")
        device.set_disp_red(1)
        device.set_disp_green(300)
        device.set_disp_blue(128)
        self.assertEqual(self.host.read("/proc/mi_modules/mi_disp/mi_disp0"), "colortemp 0 0 0 0 128 255 24\n")
        self.assertIsNotNone(device.panel._display_fd)  # held open: closing it undoes the colours

    def test_a_display_device_that_does_not_come_up_is_closed(self):
        device = self.mini()
        self.host.write("/dev/mi_disp")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            self.assertFalse(device.panel._ensure_display_device_open())
        self.assertEqual((device.panel._display_fd, self.host.open_fds), (None, set()))

    @on_each(SPRIG_MINIS)
    def test_sprig_follows_its_own_settings_file(self, name, device):
        path = "/mnt/SDCARD/Saves/miyoo-mini-system.json"
        settings = json.loads(self.host.read(path))
        self.host.write(path, json.dumps({**settings, "vol": 5, "backlight": 2}))
        device.on_sprig_config_change()
        device.on_sprig_config_change()
        self.assertEqual((device.get_volume(), self.volumes(), device.last_backlight), (25, [25], 2))
        self.host.write(path, "{")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            device.on_sprig_config_change()

    def test_sprig_volume_and_backlight(self):
        device = self.mini("SPRIG_MIYOO_MINI_PLUS")
        node = "/proc/mi_modules/mi_ao/mi_ao0"
        self.host.write(node)
        for volume, kept, lines in ((25, 25, ["set_ao_volume 0 -17dB", "set_ao_volume 1 -17dB", "set_ao_mute 0"]),
                                    (99, 50, ["set_ao_volume 0 -6dB", "set_ao_volume 1 -6dB", "set_ao_mute 0"]),
                                    (-5, 0, ["set_ao_volume 0 -60dB", "set_ao_volume 1 -60dB", "set_ao_mute 1"])):
            self.assertEqual(device._set_volume(volume), kept)
            self.assertEqual(self.host.read(node).splitlines(), lines)
            self.assertEqual(device.get_volume(), kept)
        shutil.rmtree(self.host.root + "/proc/mi_modules")
        device._set_volume(25)
        self.assertIn("set_volume 10", self.host.commands[-1][-1])  # the shell's way
        device._set_lumination_to_config()
        self.assertIn("set_backlight", self.host.commands[-1][-1])


class MuosTest(DeviceModelTestCase):
    def test_sleep(self):
        self.host.build("ANBERNIC_MUOS").sleep()
        self.assertEqual(self.host.commands, [["/opt/muos/script/system/suspend.sh"]])

    def test_its_systems(self):
        self.host.write("/opt/muos/share/info/assign/assign.json", '{"gb": "Game Boy.json"}')
        device = self.host.build("ANBERNIC_MUOS")
        self.assertEqual(device.muos_systems, {"GB": "Game Boy.json"})
        self.assertEqual(device.load_assign_json(uppercase_keys=False), {"gb": "Game Boy.json"})
        self.host.write("/opt/muos/share/info/assign/assign.json", "{")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertEqual(device.load_assign_json(), {})

    def test_starting_with_pyui(self):
        device = self.host.build("ANBERNIC_MUOS")
        option, = device.get_extra_settings_options()
        option.get_value()(ControllerInput.DPAD_RIGHT)
        self.assertEqual(self.messages(), [])
        self.host.folder("/opt/muos/script/mux")
        self.host.folder("/opt/muos/config/settings/general")
        option.get_value()(ControllerInput.A)
        self.assertEqual(self.host.read("/opt/muos/config/settings/general/startup"), "lastapp\n")
        self.assertTrue(self.host.read("/opt/muos/script/mux/frontend.sh"))
        self.assertEqual(self.messages(), ["Last muOS launched App will launch on startup"])

    def test_starting_with_pyui_on_a_card_that_cannot_be_written(self):
        device = self.host.build("ANBERNIC_MUOS")
        device.add_app_launch_as_startup(ControllerInput.A)
        self.assertEqual(self.messages(), ["Error updating startup script"])

    def test_settings_it_does_not_have(self):
        device = self.host.build("ANBERNIC_MUOS")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertEqual((device.screen_rotation(), self.host.read_fresh(device, "get_charge_status")), (0, ChargeStatus.DISCONNECTED))

    @on_each(("ANBERNIC_MUOS", "ROCKNIX_RGDS"))
    def test_the_radios_belong_to_the_system(self, name, device):
        device.enable_wifi()
        device.enable_bluetooth()
        self.assertFalse(device.is_bluetooth_enabled())
        self.assertIsNone(device.get_bluetooth_scanner())
        self.assertEqual(device.get_wifi_connection_quality_info().link_quality, 0)
        self.assertEqual(self.host.commands, [])


class GkdTest(DeviceModelTestCase):
    def setUp(self):
        super().setUp()
        self.device = self.host.build("GKD_PIXEL2")

    def addresses(self, **interfaces):
        import socket
        address = lambda text: SimpleNamespace(family=socket.AF_INET if "." in text else 17, address=text)
        psutil = SimpleNamespace(net_if_addrs=lambda: {name: [address(text) for text in texts] for name, texts in interfaces.items()})
        return mock.patch.dict(sys.modules, psutil=psutil)

    def test_the_address(self):
        with self.addresses(wlan0=["aa:bb", "10.0.0.5"]):
            self.device.system_config.set_wifi(0)
            self.assertEqual(self.device.get_ip_addr_text(), "Off")
            self.device.system_config.set_wifi(1)
            self.assertEqual(self.device.get_ip_addr_text(), "No USB adapter")
            self.host.folder("/sys/class/net/wlan0")
            self.assertEqual(self.device.get_ip_addr_text(), "10.0.0.5")
        for interfaces, text in (({"eth0": ["10.0.0.6"]}, "10.0.0.6"), ({"wlan0": ["aa:bb"]}, "Connecting"), ({}, "Connecting")):
            with self.addresses(**interfaces):
                self.assertEqual(self.device.get_ip_addr_text(), text)
        with mock.patch.dict(sys.modules, psutil=mock.Mock(**{"net_if_addrs.side_effect": OSError()})):
            self.assertEqual(self.device.get_ip_addr_text(), "Error")

    def test_the_signal(self):
        header = "Inter-| sta-|   Quality        |\n face | tus | link level noise |\n"
        quality = lambda: self.device.get_wifi_connection_quality_info()
        self.assertEqual(quality(), WiFiConnectionQualityInfo(noise_level=0, signal_level=-200, link_quality=0))  # no such file
        self.host.write("/proc/net/wireless", header)
        self.assertEqual(quality(), WiFiConnectionQualityInfo(noise_level=0, signal_level=-200, link_quality=0))
        self.host.write("/proc/net/wireless", header + " wlan0: 0000   58.  -52.  -256        0\n")
        self.assertEqual(quality(), WiFiConnectionQualityInfo(noise_level=-256, signal_level=-52, link_quality=58))

    def test_the_wifi_menu_needs_an_adapter(self):
        menu = self.device.get_wifi_menu()
        self.host.folder("/sys/class/net/lo")
        with mock.patch("menus.settings.wifi_menu.WifiMenu.show_wifi_menu") as show:
            menu.show_wifi_menu()
            show.assert_not_called()
            self.assertIn("USB adapter not connected", self.messages()[0])
            self.host.folder("/sys/class/net/eth0")
            menu.show_wifi_menu()
            show.assert_called_once()

    def test_the_zone_is_the_systems(self):
        self.assertTrue(self.device.supports_timezone_setting())
        self.assertFalse(self.device.supports_automatic_timezone())
        with mock.patch.object(os, "system") as system, \
                mock.patch("devices.gkd.gkd_pixel2.TimezoneMenu") as menu:
            menu.return_value.ask_user_for_timezone.return_value = "Asia/Tokyo"
            self.device.prompt_timezone_update()
            system.assert_called_once_with("systemctl restart tz-data.service")
            self.assertEqual((self.host.read("/storage/.cache/system_timezone"), self.host.read("/storage/.cache/timezone")),
                             ("Asia/Tokyo\n", "TIMEZONE=Asia/Tokyo\n"))
            menu.return_value.ask_user_for_timezone.return_value = None
            self.device.prompt_timezone_update()
            system.assert_called_once()


class AislpcModelTest(DeviceModelTestCase):
    def test_the_pad_named_by_the_launcher_wins(self):
        for node, there, expected in (("/dev/input/event6", True, "/dev/input/event6"), ("/dev/input/event8", False, "/dev/input/event0")):
            os.environ["EVENT_PATH_READ_INPUTS_SPRUCE"] = node
            if there:
                self.host.write(node)
            self.assertEqual(self.host.build("AISLPC_POCKET_AIS").get_controller_interface().event_path, expected)

    def test_the_panel_colours(self):
        device = self.host.build("AISLPC_POCKET_AIS")
        self.host.answers["modetest -c"] = "id\tencoder\tstatus\n90\t89\tconnected\tDSI-1\t1x1\t1\t89\n\t12 brightness:\n\t13 hue:\n"
        self.assertEqual([device.supports_brightness_calibration(), device.supports_contrast_calibration(),
                          device.supports_saturation_calibration(), device.supports_hue_calibration()], [True, False, False, True])
        del self.host.commands[:]
        device.system_config.set_hue(20)
        device._set_hue_to_config()
        self.assertEqual(self.host.commands, [["modetest", "-w", "90:hue:100"]])


class EnvVarDeviceModelTest(DeviceModelTestCase):
    """The device a launcher script describes in environment variables."""

    def build(self, **variables):
        os.environ.update(variables)
        return self.host.build("ENV_VAR")

    def test_what_is_missing_is_named(self):
        os.environ.pop("ROMS_PATH")
        os.environ["ROM_SETUP"] = ""
        with self.assertRaisesRegex(RuntimeError, "ROMS_PATH, ROM_SETUP"):
            self.host.build("ENV_VAR")

    def test_a_rom_setup_it_does_not_know(self):
        with self.assertRaisesRegex(ValueError, "ARKOS"):
            self.build(ROM_SETUP="ARKOS")

    def test_the_audio_player(self):
        for value, player in (("SDL2", "AudioPlayerDelegateSdl2"), ("OSS", "AudioPlayerOss"), ("", "AudioPlayerNone")):
            self.assertEqual(type(self.build(AUDIO_PLAYER=value).get_audio_system()).__name__, player)

    def test_it_waits_for_what_sets_up_the_display(self):
        with mock.patch("fcntl.flock", create=True) as flock:
            self.build()
            self.build(DISPLAY_LOCK_PATH="/tmp/display.lock")  # no such file: no wait
            flock.assert_not_called()
            self.host.write("/tmp/display.lock")
            self.build()
        flock.assert_called_once()

    def test_an_older_settings_file_is_taken_over_once(self):
        self.host.write("/mnt/SDCARD/Saves/old.json", '{"vol": 9}')
        for old, volume in (('{"vol": 9}', 45), ('{"vol": 1}', 45)):
            self.host.write("/mnt/SDCARD/Saves/old.json", old)
            self.assertEqual(self.build(LEGACY_CFG_PATH="/mnt/SDCARD/Saves/old.json").get_volume(), volume)

    def test_levels_an_old_hotkey_saved_as_text_are_numbers_from_the_start(self):
        config = self.build().system_config
        config.set_backlight("7")
        config.set_contrast("0")
        config.save_config()
        saved = self.build().system_config
        self.assertEqual((saved.backlight, saved.contrast), (7, 1))

    def test_levels_run_the_launchers_commands(self):
        device = self.build(BRIGHTNESS_CMD="/x/set.sh brightness", CONTRAST_CMD="/x/set.sh 'the contrast'", BACKLIGHT_CMD="/x/light.sh")
        self.assertEqual([device.supports_brightness_calibration(), device.supports_contrast_calibration(),
                          device.supports_saturation_calibration(), device.supports_hue_calibration()], [True, True, False, False])
        for name in ("brightness", "contrast", "saturation", "hue"):
            getattr(device.system_config, f"set_{name}")(9)
            getattr(device, f"_set_{name}_to_config")()
        device._set_lumination_to_config()
        self.assertEqual(self.host.commands, [["/x/set.sh", "brightness", "9"], ["/x/set.sh", "the contrast", "9"], ["/x/light.sh", "10"]])
        self.host.answers["/x/light.sh"] = OSError("gone")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            device._set_lumination_to_config()

    def pad_buttons(self, provider, *events):
        return [[(r.controller_input.name, r.key_state.name) for r in provider.get_mapped_events(KeyEvent(1, code, value)) or []]
                for code, value in events]

    def test_a_setting_picks_the_menu_button(self):
        provider = self.build(MENU_BUTTON_CHOICES="L3:317 R3:318", MENU_BUTTON_OPTION="Buttons/menu").get_controller_interface().mapping_provider
        for option, menu, other, name in ((None, 317, 318, "R3"), ({"selected": "R3"}, 318, 317, "L3"), ({"selected": "gone"}, 317, 318, "R3")):
            with mock.patch.object(CfwSystemConfig, "get_menu_option", return_value=option) as read:
                self.assertEqual(self.pad_buttons(provider, (menu, 1), (menu, 2), (menu, 0), (other, 1)),
                                 [[("MENU", "PRESS")], [], [("MENU", "RELEASE")], [(name, "PRESS")]])
            read.assert_called_with("Buttons", "menu")
            # The setting changed while the button was down: it still lets go of what it pressed.
            with mock.patch.object(CfwSystemConfig, "get_menu_option", return_value={"selected": name}):
                self.assertEqual(self.pad_buttons(provider, (other, 0), (other, 0)), [[(name, "RELEASE")], []])
        with mock.patch.object(CfwSystemConfig, "get_menu_option", return_value={"devices": ["ANOTHER"]}):
            self.assertEqual(self.pad_buttons(provider, (317, 1), (317, 0)), [[("L3", "PRESS")], [("L3", "RELEASE")]])

    def test_two_buttons_together_are_menu(self):
        key = lambda code, value, name, state: {"type": 1, "code": code, "value": value, "results": [{"input": name, "state": state}]}
        mappings = json.dumps([key(code, value, name, state) for code, name in ((5, "SELECT"), (6, "START"), (7, "A"))
                               for value, state in ((1, "PRESS"), (0, "RELEASE"))])
        provider = self.build(MENU_CHORD="SELECT START", CONTROLLER_KEY_MAPPINGS=mappings).get_controller_interface().mapping_provider
        select, start, a = 5, 6, 7
        self.assertEqual(self.pad_buttons(provider, (select, 1), (start, 1), (start, 2), (a, 1), (start, 0), (select, 0)),
                         [[("SELECT", "PRESS")], [("SELECT", "RELEASE"), ("MENU", "PRESS")], [], [("A", "PRESS")],
                          [("MENU", "RELEASE")], []])
        # SELECT let go first, and then either one alone.
        self.assertEqual(self.pad_buttons(provider, (select, 1), (start, 1), (select, 0), (start, 0)),
                         [[("SELECT", "PRESS")], [("SELECT", "RELEASE"), ("MENU", "PRESS")], [], [("MENU", "RELEASE")]])
        self.assertEqual(self.pad_buttons(provider, (select, 1), (select, 0), (start, 1), (select, 1), (start, 0), (select, 0)),
                         [[("SELECT", "PRESS")], [("SELECT", "RELEASE")], [("START", "PRESS")], [("SELECT", "PRESS")],
                          [("START", "RELEASE")], [("SELECT", "RELEASE")]])
        # Without the releases, a pad that comes back starts afresh.
        self.pad_buttons(provider, (select, 1), (start, 1))
        provider.reset()
        self.assertEqual(self.pad_buttons(provider, (start, 1), (start, 0)), [[("START", "PRESS")], [("START", "RELEASE")]])

    def test_a_usb_pad_is_found_by_name(self):
        for number, name, phys in ((3, "Some keyboard", "usb-1"), (5, "The Pad", "usb-2")):
            self.host.write(f"/sys/class/input/event{number}/device/name", name + "\n")
            self.host.write(f"/sys/class/input/event{number}/device/phys", phys + "\n")
            self.host.write(f"/dev/input/event{number}")
        variables = dict(CONTROLLER_NAME="The Pad", CONTROLLER_PROXY_PHYS="stand-in", MENU_BUTTON_CHOICES="L3:317 R3:318",
                         MENU_CHORD="SELECT START", LEFT_STICK_X_AXIS="0", STICK_INVERT_X="true",
                         RIGHT_STICK_X_AXIS="3", RIGHT_STICK_INVERT_X="false")
        with mock.patch.object(named_pad.NamedPad, "read_abs_range", return_value=(0, 4000)):
            controller = self.build(**variables).get_controller_interface()
        self.assertEqual(controller.event_path, "/dev/input/event5")
        provider = controller.mapping_provider
        pressed = lambda code, value: [r.controller_input.name for r in provider.get_mapped_events(KeyEvent(3, code, value)) or []
                                       if r.key_state == KeyState.PRESS]
        # Around the middle of the pad's own range, a quarter of it either way.
        self.assertEqual([pressed(0, value) for value in (0, 1100, 2000, 2900, 4000)],
                         [["LEFT_STICK_RIGHT"], [], [], [], ["LEFT_STICK_LEFT"]])
        self.assertEqual([pressed(3, value) for value in (0, 4000)], [["RIGHT_STICK_LEFT"], ["RIGHT_STICK_RIGHT"]])
        # A reconnected pad has nothing held, all the way down the chain.
        provider.first_held = True
        provider.provider.pressed_as[317] = ControllerInput.MENU
        provider.reset()
        self.assertEqual((provider.first_held, provider.provider.pressed_as), (False, {}))
        self.host.write("/sys/class/input/event7/device/name", "The Pad\n")
        self.host.write("/sys/class/input/event7/device/phys", "stand-in\n")
        self.assertEqual(controller.event_path, "/dev/input/event7")

    def test_a_usb_pad_that_is_not_there_yet(self):
        with mock.patch("time.sleep"), self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR") as logged:
            controller = self.build(CONTROLLER_NAME="The Pad").get_controller_interface()
        self.assertIn("waiting for it", logged.output[0])
        self.assertIsNone(controller.fd)

    def test_wifi_by_a_usb_adapter(self):
        self.assertEqual(type(self.build().get_wifi_menu()).__name__, "WifiMenu")
        device = self.build(USB_WIFI_ADAPTER="true")
        self.assertEqual(type(device.get_wifi_menu()).__name__, "USBWifiMenu")
        self.host.folder("/sys/class/net/lo")
        address = SimpleNamespace(family=socket.AF_INET, address="10.0.0.6")
        psutil = SimpleNamespace(net_if_addrs=lambda: {"eth0": [SimpleNamespace(family=17, address="aa:bb"), address]})
        status = {"link": "no_network"}
        with mock.patch.dict(sys.modules, psutil=psutil), mock.patch.object(device, "_wifi_status", lambda: status):
            device.system_config.set_wifi(0)
            self.assertEqual(device.get_ip_addr_text(), "Off")
            device.system_config.set_wifi(1)
            self.assertEqual(device.get_ip_addr_text(), "No USB adapter")
            self.host.folder("/sys/class/net/eth0")
            self.assertEqual(device.get_ip_addr_text(), "10.0.0.6")
            status = {"link": "connected", "ip": "10.0.0.5"}
            self.assertEqual(device.get_ip_addr_text(), "10.0.0.5")
            status = {"link": "no_network"}
            psutil.net_if_addrs = lambda: {}
            self.assertEqual(device.get_ip_addr_text(), "No network selected")
            psutil.net_if_addrs = mock.Mock(side_effect=OSError("none"))
            with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
                self.assertEqual(device.get_ip_addr_text(), "No network selected")

    def test_the_zone_can_be_the_users_alone(self):
        for value, automatic in (("true", True), ("false", False)):
            device = self.build(AUTOMATIC_TIMEZONE=value, SUPPORTS_WIFI="true")
            with mock.patch.object(device, "supports_timezone_setting", return_value=True):
                self.assertEqual(device.supports_automatic_timezone(), automatic)

    def test_the_volume_setting_can_come_and_go(self):
        self.assertTrue(self.build().supports_volume())
        device = self.build(VOLUME_SETTING_PATH="/tmp/headset")
        self.assertFalse(device.supports_volume())
        self.host.write("/tmp/headset")
        self.assertTrue(device.supports_volume())

    def test_analog_triggers(self):
        provider = self.build(TRIGGER_AXES="L2:2:5 R2:5:6", STICK_DEADZONE="4", LEFT_STICK_X_AXIS="0").get_controller_interface().mapping_provider
        feed = lambda code, *values: [[(r.controller_input.name, r.key_state.name) for r in provider.get_mapped_events(KeyEvent(3, code, value)) or []]
                                      for value in values]
        self.assertEqual(feed(2, 4, 5, 9, 3, 2, 0), [[], [("L2", "PRESS")], [], [], [("L2", "RELEASE")], []])
        self.assertEqual(feed(5, 5, 6), [[], [("R2", "PRESS")]])
        self.assertIn(("LEFT_STICK_RIGHT", "PRESS"), feed(0, 9)[0])
        provider.reset()
        self.assertEqual(feed(5, 9), [[("R2", "PRESS")]])

    def test_a_menu_button_choice_leaves_the_rest_of_the_pad(self):
        plain = self.build().get_controller_interface().mapping_provider
        chosen = self.build(MENU_BUTTON_CHOICES="L3:317 R3:318").get_controller_interface().mapping_provider
        events = [KeyEvent(kind, code, value) for kind, code, value in [(1, code, 1) for code in range(317)] + [(3, 0, 317), (3, 1, -900)]]
        self.assertTrue(any(plain.get_mapped_events(event) for event in events))
        for event in events:
            self.assertEqual(chosen.get_mapped_events(event), plain.get_mapped_events(event))

    def test_a_gpu_without_desktop_gl(self):
        self.assertFalse(self.build().wants_gles_context())
        self.assertTrue(self.build(WANTS_GLES_CONTEXT="true").wants_gles_context())

    def test_volume_commands(self):
        device = self.build(VOL_UP_CMD="/x/vol.sh up", VOL_DOWN_CMD="/x/vol.sh down")
        device.volume_up()
        device.volume_down()
        self.assertEqual(self.host.commands, [["/x/vol.sh", "up"], ["/x/vol.sh", "down"]])

    STOCK = "/appconfigs/system.json"

    def watched_files(self):
        return [call.args[0] for call in self.file_watchers.call_args_list]

    def firmware_mini(self, **variables):
        with mock.patch.object(FileWatcher, "start_file_watcher", return_value=(None, None)) as self.file_watchers:
            device = self.build(STOCK_SETTINGS_PATH=self.STOCK, **variables)
        del self.host.commands[:]
        return device

    def test_the_volume_can_be_the_firmwares(self):
        device = self.firmware_mini()
        self.assertIn(self.STOCK, self.watched_files())
        self.assertEqual(device.get_volume(), 0)  # not known yet
        for text, volume, shown in (('{"vol": 7, "x": 1}', 35, [35]), ('{"vol":7}', 35, []), ('{"vol":\t12}garbage"}', 60, [60]),
                                    ('{"x": 1}', 60, []), ("", 60, [])):
            with self.subTest(text):
                del self.shown[:]
                self.host.write(self.STOCK, text)
                device.firmware_volume.refresh()
                self.assertEqual((device.get_volume(), self.volumes()), (volume, shown))
        del self.shown[:]
        path = os.environ["SYSTEM_CFG_PATH"]
        self.host.write(path, json.dumps({**json.loads(self.host.read(path)), "vol": 1, "backlight": 3}))
        device.on_system_config_changed()
        self.assertEqual((self.volumes(), device.get_volume(), device.lumination()), ([], 60, 3))  # not the settings file's

    def test_the_firmware_can_keep_the_volume_in_shared_memory(self):
        device = self.firmware_mini(VOLUME_LEVEL_SHM="0x4e4f4d4b:6")
        self.host.libraries[None].shmget.assert_called_once_with(0x4e4f4d4b, 0, 0)
        self.assertNotIn(self.STOCK, self.watched_files())
        self.assertIn(device.firmware_volume._poll, [thread.target for thread in self.host.threads])
        self.host.keymon_volume[6] = 11
        device.firmware_volume.refresh()
        self.assertEqual((self.volumes(), device.get_volume()), ([55], 55))
        self.host.libraries[None].shmget.return_value = -1
        self.firmware_mini()
        self.assertIn(self.STOCK, self.watched_files())  # without its daemon, the file

    def test_levels_are_saved_for_the_firmware_too(self):
        device = self.firmware_mini(BACKLIGHT_CMD="/x/light.sh", CONTRAST_CMD="/x/contrast.sh")
        self.host.write(self.STOCK, '{"brightness": 1, "keep": "me"}')
        for name in ("backlight", "brightness", "contrast", "saturation", "hue"):
            getattr(device.system_config, f"set_{name}")(8)
        for name in ("lumination", "brightness", "contrast", "saturation", "hue"):
            getattr(device, f"_set_{name}_to_config")()
        self.assertEqual(json.loads(self.host.read(self.STOCK)),
                         {"brightness": 8, "lumination": 8, "contrast": 8, "saturation": 8, "keep": "me"})
        self.assertEqual(self.host.commands, [["/x/light.sh", "8"], ["/x/contrast.sh", "8"]])

    def test_colour_gains_go_to_one_command(self):
        device = self.build(RGB_CMD="/x/display.sh rgb")
        device.set_display_profile("warm")
        self.assertEqual(self.host.commands, [["/x/display.sh", "rgb", "128", "108", "77"]])

    def test_warm_needs_a_hue_that_is_the_colour_temperature(self):
        self.assertNotIn("warm", self.build(HUE_IS_COLOR_TEMPERATURE="true").display_profiles())
        self.assertIn("warm", self.build(HUE_CMD="/x/hue.sh").display_profiles())  # adds to the one above
        self.assertNotIn("warm", self.build(HUE_IS_COLOR_TEMPERATURE="false").display_profiles())

    def test_pyui_can_set_the_panels_colours_itself(self):
        with mock.patch.object(MiDispPanel, "apply") as apply:
            device = self.build(PANEL_COLORS="MI_DISP", CONTRAST_CMD="/x/contrast.sh")
            self.assertEqual([device.supports_brightness_calibration(), device.supports_contrast_calibration(), device.supports_saturation_calibration(),
                              device.supports_hue_calibration()], [True, True, True, False])
            apply.assert_not_called()
            starter, = [thread.target for thread in self.host.threads if thread.target == device._show_firmware_state]
            starter()
            apply.assert_called_once_with(device.system_config)
            self.assertIn("warm", device.display_profiles())
            for name in ("contrast", "saturation", "brightness", "hue", "disp_red", "disp_green", "disp_blue"):
                apply.reset_mock()
                getattr(device, f"_set_{name}_to_config")()
                apply.assert_called_once_with(device.system_config)
        self.assertNotIn(["/x/contrast.sh", "10"], self.host.commands)

    def test_what_the_launcher_set_for_pyui_alone(self):
        os.environ.update(LD_PRELOAD="/x/sound.so", OTHER="1")
        self.host.write("/proc/77/stat", "77 (free mma) S 1 1")
        steps = []

        def sleep(seconds):
            steps.append(seconds)
            self.host.write("/proc/77/stat", "77 (free mma) Z 1 1")  # ended, not collected yet

        with mock.patch("time.sleep", sleep):
            self.build(UNSET_FOR_CHILDREN="LD_PRELOAD MISSING", WAIT_FOR_PID="77")
        self.assertEqual((steps, os.environ["OTHER"]), ([0.01], "1"))
        self.assertFalse({"LD_PRELOAD", "WAIT_FOR_PID"} & set(os.environ))

    def test_the_limits_of_a_display_driver(self):
        def limits(device):
            return (device.max_texture_width(), device.max_texture_height(), device.get_boxart_large_resize_dimensions(),
                    device.double_init_sdl_display(), device.supports_popup_menu(), device.supports_volume())

        self.assertEqual(limits(self.build()), (sys.maxsize, sys.maxsize, (640, 480), False, True, True))
        self.assertEqual(limits(self.build(MAX_TEXTURE_WIDTH="800", MAX_TEXTURE_HEIGHT="600", BOXART_LARGE_SIZE="400x300",
                                           DOUBLE_INIT_SDL_DISPLAY="true", SUPPORTS_POPUP_MENU="false", SUPPORTS_VOLUME="false")),
                         (800, 600, (400, 300), True, False, False))

    def test_games_can_be_started_with_a_library(self):
        with mock.patch.object(MiyooTrimCommon, "run_game") as run_game:
            for variables, prefix in (({}, ""), ({"GAME_PRELOAD": "/x/sound.so"}, "LD_PRELOAD=/x/sound.so ")):
                device = self.build(**variables)
                device.run_game("rom")
                run_game.assert_called_with(device, "rom", run_prefix=prefix)

    def test_one_watcher_for_two_kinds_of_keys_on_one_node(self):
        self.host.write("/dev/input/event0")
        self.host.write("/dev/input/event1")
        device = self.build(VOL_KEY_WATCHER_PATH="/dev/input/event0", POWER_KEY_WATCHER_PATH="/dev/input/event0")
        self.assertIsNone(device.power_key_watcher)
        device = self.build(POWER_KEY_WATCHER_PATH="/dev/input/event1")
        self.assertEqual(device.power_key_watcher.event_path, "/dev/input/event1")
        device = self.build(VOL_KEY_WATCHER_PATH="")
        self.assertIsNotNone(device.power_key_watcher)

    def test_other_keys_of_a_watched_pad_are_logged_once(self):
        device = self.build()
        with self.assertLogs(TestSupport.LOGGER_NAME, level="DEBUG") as logs:
            for code in (57, 57, 29, 57):
                self.assertIsNone(device.map_key(code))
        self.assertEqual(len([line for line in logs.output if "Unrecognized" in line]), 2)

    def test_the_speaker_amplifier_is_on_only_while_the_menu_has_sounds(self):
        device = self.build(SPEAKER_AMP_CMD="/x/amp.sh speaker")
        self.assertIn(device.sync_speaker_amp, [thread.target for thread in self.host.threads])
        config = device.system_config
        for click, music, expected in ((True, False, "on"), (False, True, "on"), (False, False, "off")):
            with mock.patch.object(config, "play_button_press_sound", lambda: click), mock.patch.object(config, "play_bgm", lambda: music):
                del self.host.commands[:]
                device.menu_sound_settings_changed()
                self.assertEqual(self.host.commands, [["/x/amp.sh", "speaker", expected]])

    def test_the_speaker_amplifier_is_on_for_games_and_apps(self):
        for variables, expected in (({}, []), ({"SPEAKER_AMP_CMD": "/x/amp.sh"}, [["/x/amp.sh", "on"]])):
            device = self.build(**variables)
            for start in ("run_game", "run_app", "run_cmd"):
                with mock.patch.object(MiyooTrimCommon, start) as run:
                    del self.host.commands[:]
                    getattr(device, start)(*{"run_game": ["rom"], "run_app": ["folder", "launch"], "run_cmd": [["x"]]}[start])
                    self.assertEqual(self.host.commands, expected)
                    run.assert_called_once()

    def test_a_volume_change_does_not_leave_the_speaker_amplifier_on(self):
        codes = {"VOLUME_UP_KEYCODE": "115", "VOLUME_DOWN_KEYCODE": "114", "POWER_BUTTON_KEYCODE": "116"}
        for command, sounds, timers in (("", False, 0), ("/x/amp.sh", True, 0), ("/x/amp.sh", False, 4)):
            device = self.build(SPEAKER_AMP_CMD=command, **codes)
            with mock.patch.object(device, "_menu_sounds_enabled", return_value=sounds), mock.patch.object(threading, "Timer") as timer:
                self.assertEqual([device.map_key(code) for code in (114, 115, 116)],
                                 [ControllerInput.VOLUME_DOWN, ControllerInput.VOLUME_UP, ControllerInput.POWER_BUTTON])
                device.volume_up()
                device.volume_down()
                self.assertEqual(timer.call_count, timers)

    def test_the_battery(self):
        device = self.build(BATTERY_PERCENT_PATH="/sys/class/power_supply/battery/capacity",
                            CHARGE_STATUS_PATH="/sys/class/power_supply/battery/status")
        for percent, text, status in (("81\n", "Charging\n", ChargeStatus.CHARGING), ("82", "Full", ChargeStatus.CHARGING),
                                      ("83", "1", ChargeStatus.CHARGING), ("84", "0", ChargeStatus.DISCONNECTED)):
            self.host.write("/sys/class/power_supply/battery/capacity", percent)
            self.host.write("/sys/class/power_supply/battery/status", text)
            self.assertEqual(self.host.read_fresh(device, "get_battery_percent"), int(percent))
            self.assertEqual(self.host.read_fresh(device, "get_charge_status"), status)
        os.remove("/sys/class/power_supply/battery/capacity")
        os.remove("/sys/class/power_supply/battery/status")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING") as logged:
            for _ in range(2):
                self.assertEqual(self.host.read_fresh(device, "get_battery_percent"), 84)  # the last good one
                self.assertEqual(self.host.read_fresh(device, "get_charge_status"), ChargeStatus.DISCONNECTED)
        self.assertEqual(len(logged.output), 2)  # each said once

    def test_the_battery_by_command(self):
        device = self.build(BATTERY_PERCENT_CMD="/x/battery.sh percent", CHARGE_STATUS_CMD="/x/battery.sh status")
        self.host.answers.update({"/x/battery.sh percent": "55\n", "/x/battery.sh status": "charging\n"})
        self.assertEqual(self.host.read_fresh(device, "get_battery_percent"), 55)
        self.assertEqual(self.host.read_fresh(device, "get_charge_status"), ChargeStatus.CHARGING)

    def test_the_keys_it_watches(self):
        self.host.write("/dev/input/event1")
        device = self.build(VOL_KEY_WATCHER_PATH="/dev/input/event1", POWER_KEY_WATCHER_PATH="/dev/input/event9",
                            VOLUME_UP_KEYCODE="115", VOLUME_DOWN_KEYCODE="114", POWER_BUTTON_KEYCODE="116")
        self.assertEqual([device.map_key(code) for code in (114, 115, 116, 117)],
                         [ControllerInput.VOLUME_DOWN, ControllerInput.VOLUME_UP, ControllerInput.POWER_BUTTON, None])
        self.assertIsNone(device.power_key_watcher)  # no such node
        self.assertIsNone(device.controller_watcher)  # not asked for
        self.assertEqual(Controller.additional_button_watchers, [device.volume_key_watcher.poll_keyboard])

    def test_the_touchscreen(self):
        for path, there, watched in (("", False, False), ("/dev/input/event3", False, False), ("/dev/input/event2", True, True)):
            if there:
                self.host.write(path)
            with self.subTest(path), mock.patch("controller.touch_watcher.TouchWatcher") as watcher:
                device = self.build(TOUCH_EVENT_PATH=path)
                self.assertEqual((device.supports_touch(), watcher.called), (bool(path), watched))
        del os.environ["TOUCH_EVENT_PATH"]
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            device._start_touch_watcher()

    def test_the_sticks(self):
        axes = {"LEFT_STICK_X_AXIS": "0", "LEFT_STICK_Y_AXIS": "1", "RIGHT_STICK_X_AXIS": "3", "RIGHT_STICK_Y_AXIS": "4"}
        names = [["LEFT_STICK_RIGHT"], ["LEFT_STICK_DOWN"], ["RIGHT_STICK_RIGHT"], ["RIGHT_STICK_DOWN"]]
        opposite = [["LEFT_STICK_LEFT"], ["LEFT_STICK_UP"], ["RIGHT_STICK_LEFT"], ["RIGHT_STICK_UP"]]
        for inverted, expected in (("false", names), ("true", opposite)):
            device = self.build(STICK_DEADZONE="500", STICK_INVERT_X=inverted, STICK_INVERT_Y=inverted, **axes)
            mapping = device.get_controller_interface().mapping_provider
            self.assertEqual([[r.controller_input.name for r in mapping.get_mapped_events(KeyEvent(3, code, 900)) or []
                               if r.key_state == KeyState.PRESS] for code in (0, 1, 3, 4)], expected)

    def test_headphones_lid_and_television(self):
        device = self.build()
        self.assertEqual((device.are_headphones_plugged_in(), device.is_lid_closed(), self.host.read_fresh(device, "is_hdmi_connected")),
                         (False, False, False))
        self.host.write("/sys/lid", "closed\n")
        device = self.build(HEADPHONES_STATUS_CMD="/x/hp.sh", LID_STATUS_PATH="/sys/lid", LID_CLOSED_VALUE="closed",
                            HDMI_STATUS_CMD="/x/hdmi.sh now", OUTPUT_SCREEN_WIDTH="1920", OUTPUT_SCREEN_HEIGHT="1080", HDMI_SCALE_FACTOR="2.25")
        self.assertEqual((device.are_headphones_plugged_in(), device.is_lid_closed(), self.host.read_fresh(device, "is_hdmi_connected")),
                         (True, True, True))
        self.assertEqual((device.output_screen_width(), device.output_screen_height(), device.get_scale_factor()), (1920, 1080, 2.25))
        self.host.answers.update({"/x/hp.sh": (1, ""), "/x/hdmi.sh now": (1, "")})
        os.remove("/sys/lid")
        self.assertEqual((device.are_headphones_plugged_in(), device.is_lid_closed(), self.host.read_fresh(device, "is_hdmi_connected")),
                         (False, False, False))
        self.host.answers.update({"/x/hp.sh": OSError(), "/x/hdmi.sh now": OSError()})
        self.assertEqual((device.are_headphones_plugged_in(), self.host.read_fresh(device, "is_hdmi_connected")), (False, False))

    def test_wifi(self):
        device = self.build()
        self.assertFalse(self.host.read_fresh(device, "supports_wifi"))
        for variables, answer, supported in (({"SUPPORTS_WIFI": "True"}, 0, True), ({"SUPPORTS_WIFI": "false"}, 0, False),
                                             ({"SUPPORTS_WIFI": "", "CHECK_WIFI_SUPPORT_CMD": "/x/wifi.sh"}, 0, True),
                                             ({}, 1, False)):
            self.host.answers["/x/wifi.sh"] = (answer, "")
            os.environ.update(variables)
            self.assertEqual(self.host.read_fresh(device, "supports_wifi"), supported)
        self.host.answers["/x/wifi.sh"] = OSError()
        self.assertFalse(self.host.read_fresh(device, "supports_wifi"))

    def test_the_framebuffer(self):
        device = self.build(FRAMEBUFFER_DEVICE="/dev/fb0", FRAMEBUFFER_BACKUP_PATH="/tmp/fb.raw", FRAMEBUFFER_BLOCK_SIZE="4096")
        device.capture_framebuffer()
        device.restore_framebuffer()
        device.clear_framebuffer()
        self.assertEqual(self.host.commands, [["dd", "if=/dev/fb0", "of=/tmp/fb.raw", "bs=4096"], ["dd", "if=/tmp/fb.raw", "of=/dev/fb0", "bs=4096"],
                                              ["dd", "if=/dev/zero", "of=/dev/fb0", "bs=4096"]])

    def test_the_image_cache_is_dropped_when_memory_is_short(self):
        device = self.build(CLEAR_DISPLAY_CACHE_BELOW_MB="100")
        self.host.write("/proc/meminfo", "MemAvailable: 1024 kB\n")
        for _ in range(11):
            self.host.read_fresh(device, "post_present_operations")
        self.assertEqual([args[0] for args in self.shown], ["clear_cache"])
        device = self.build(CLEAR_DISPLAY_CACHE_BELOW_MB="0")
        with mock.patch.object(device, "get_free_mem_mb") as free:
            self.host.read_fresh(device, "post_present_operations")
        free.assert_not_called()

    def test_an_old_kernel_has_only_its_free_memory(self):
        device = self.build(CLEAR_DISPLAY_CACHE_BELOW_MB="100", FREE_MEMORY_FIELD="MemFree")
        self.host.write("/proc/meminfo", "MemFree: 1024 kB\nMemAvailable: 2048000 kB\n")
        for _ in range(11):
            self.host.read_fresh(device, "post_present_operations")
        self.assertEqual([args[0] for args in self.shown], ["clear_cache"])

    def test_the_fonts_height(self):
        for adjustment, height in (("", 20), ("-1", 19)):
            self.assertEqual(self.build(FONT_HEIGHT_ADJUSTMENT=adjustment).fix_device_font_height_calc_issues(20), height)

    def test_simple_answers(self):
        device = self.build(POWER_OFF_CMD="off", REBOOT_CMD="again", FW_VERSION="7", HAS_FFMPEG="TRUE", SCREEN_ROTATION="90",
                            REQUIRES_SURFACE_FORMAT_CONVERSION="true")
        self.assertEqual((device.power_off_cmd(), device.reboot_cmd(), device.get_fw_version(), device.supports_image_resizing(),
                          device.screen_rotation(), device.might_require_surface_format_conversion(), device.get_device_names()),
                         ("off", "again", "7", True, 90, True, ["MODEL", "FAMILY"]))

    def test_stick_calibration(self):
        self.assertFalse(self.build().supports_analog_calibration())
        device = self.build(STICK_CALIBRATION_TYPE="MIYOO")
        self.assertTrue(device.supports_analog_calibration())
        with mock.patch.object(MiyooTrimCommon, "run_analog_stick_calibration_all_sticks_miyoo") as run:
            device.calibrate_sticks()
        run.assert_called_once_with(device)
        os.environ["STICK_CALIBRATION_TYPE"] = "TRIMUI"
        Controller.controller_interface = SimpleNamespace(event_path="/dev/input/event3")
        with mock.patch("devices.trimui.trim_ui_stick_calibrator.TrimUIStickCalibrator") as calibrator:
            device.calibrate_sticks()
        calibrator.assert_called_once_with("/dev/input/event3", device.apply_stick_calibration)
        calibrator.return_value.run.assert_called_once()

    def test_a_chosen_zone_is_given_to_the_launchers_command(self):
        self.host.write("/usr/share/zoneinfo/Asia/Tokyo", "TZif2")
        device = self.build()
        with mock.patch.object(device_common.PyUiConfig, "get_timezone_dir", return_value="/usr/share/zoneinfo"):
            self.assertTrue(device.apply_timezone("Asia/Tokyo"))
            self.assertEqual(self.host.commands, [])  # no command: PyUI's own clock only
            os.environ["APPLY_TIMEZONE_CMD"] = "/x/zone.sh set"
            self.assertFalse(device.apply_timezone("Asia/Atlantis"))
            self.assertEqual(self.host.commands, [])
            self.assertTrue(device.apply_timezone("Asia/Tokyo"))
        self.assertEqual([[part.replace("\\", "/") for part in command] for command in self.host.commands],
                         [["/x/zone.sh", "set", "/usr/share/zoneinfo/Asia/Tokyo"]])

    def test_a_calibration_that_is_not_applied_is_an_error(self):
        # The calibrator puts the previous calibration back on one.
        device = self.build(APPLY_STICK_CALIBRATION="")
        with self.assertRaises(RuntimeError):
            device.apply_stick_calibration()
        os.environ["APPLY_STICK_CALIBRATION"] = "/x/restart.sh"
        self.host.answers["/x/restart.sh"] = (1, "")
        with self.assertRaises(subprocess.CalledProcessError):
            device.apply_stick_calibration()

    def test_the_volume_keys_are_reopened_after_a_calibration(self):
        self.host.write("/dev/input/event1")
        device = self.build(VOL_KEY_WATCHER_PATH="/dev/input/event1", APPLY_STICK_CALIBRATION="/x/restart.sh")
        before = device.volume_key_watcher.fd
        device.apply_stick_calibration()
        self.assertEqual((self.host.commands, device.volume_key_watcher.fd), ([["/x/restart.sh"]], before))
        os.environ["REOPEN_VOLUME_WATCHER_AFTER_CALIBRATION"] = "true"
        blocker = os.open("/dev/input/event1", os.O_RDONLY)
        device.apply_stick_calibration()
        self.assertIn(device.volume_key_watcher.fd, self.host.open_fds)
        os.close(blocker)


class MiyooStickTest(DeviceModelTestCase):
    """The Flip's sticks: read straight from their serial port while the input daemon is stopped."""

    FRAMES = [[0xFF, 10, 20, 30, 40, 0xFE], [0xFF, 210, 220, 230, 240, 0xFE], [0xFF, 1, 1, 1, 1, 0x00], [0xFF, 1, 1]]

    def joystick(self, frames=FRAMES):
        from devices.miyoo.trim_ui_joystick import TrimUIJoystick
        port, frames = mock.Mock(is_open=True), list(frames)
        self.serial = mock.Mock(**{"Serial.return_value": port})
        self.patch(sys, "modules", {**sys.modules, "serial": self.serial})
        joystick = TrimUIJoystick()

        def read(_size):
            if len(frames) == 1:
                joystick.running = False
            return bytes(frames.pop(0))
        port.read.side_effect = read
        return joystick, port

    def test_frames(self):
        joystick, port = self.joystick()
        joystick.open()
        self.assertEqual((self.serial.Serial.call_args[0], joystick.running), (("/dev/ttyS1", 9600), True))
        joystick._poll_thread()
        self.assertEqual(joystick.get_axes(), {"axisYL": 210, "axisXL": 220, "axisYR": 230, "axisXR": 240})  # half frames are dropped
        joystick.thread.is_alive.return_value = True
        joystick.close()
        joystick.thread.join.assert_called_once()
        port.close.assert_called_once()

    def test_nothing_is_read_while_going_to_sleep(self):
        self.host.write("/tmp/system_suspend")
        joystick, _ = self.joystick(self.FRAMES[:2])
        joystick.open()
        joystick._poll_thread()
        self.assertEqual(set(joystick.get_axes().values()), {0})

    def test_statistics(self):
        joystick, _ = self.joystick()
        now, readings = [0.0], iter([5, 10, 30, 20])
        self.patch(sys.modules["devices.miyoo.trim_ui_joystick"].time, "time", lambda: now[0])
        self.patch(sys.modules["devices.miyoo.trim_ui_joystick"].time, "sleep", lambda seconds: now.__setitem__(0, now[0] + 1))

        def axes():
            value = next(readings)
            if value == 5:  # the first stretch is not counted
                now[0] += 2
            return dict.fromkeys(("axisYL", "axisXL", "axisYR", "axisXR"), value)
        joystick.get_axes = axes
        self.assertEqual(joystick.sample_axes_stats(2.0)["axisXL"], {"min": 10, "max": 30, "avg": 20})
        joystick.get_axes = lambda: {}
        self.assertEqual(joystick.sample_axes_stats(0)["axisXL"], {"min": None, "max": None, "avg": None})

    def calibrate(self, run):
        """Calibrates with a made-up joystick; returns it."""
        rotated = {f"axis{axis}": {"min": low, "max": low + 200, "avg": 0} for axis, low in (("XL", 10.4), ("YL", 20), ("XR", 30), ("YR", 40))}
        centred = {f"axis{axis}": {"min": 0, "max": 0, "avg": avg} for axis, avg in (("XL", 110.6), ("YL", 120), ("XR", 130), ("YR", 140))}
        joystick = mock.Mock(**{"sample_axes_stats.side_effect": [rotated, centred] * 2})
        for module in ("devices.miyoo.miyoo_device", "devices.miyoo.trim_ui_joystick"):
            self.patch(sys.modules[module], "TrimUIJoystick", lambda: joystick)
        self.patch(Controller, "re_init_controller", mock.Mock())
        del self.host.commands[:]
        run()
        return joystick

    def ways(self):
        flip = self.host.build("MIYOO_FLIP")
        return (("the Flip", flip.calibrate_sticks), ("a device from variables", lambda: MiyooTrimCommon.run_analog_stick_calibration_all_sticks_miyoo(flip)))

    def test_calibration_is_saved_for_the_input_daemon(self):
        self.pyui_config(padRestartedCmd="/mnt/SDCARD/pad.sh")
        self.host.write("/mnt/SDCARD/pad.sh")
        for way, run in self.ways():
            with self.subTest(way):
                joystick = self.calibrate(run)
                joystick.open.assert_called_once()
                self.assertEqual(self.host.read("/userdata/joypad.config").split(),
                                 ["x_min=10", "x_max=210", "y_min=20", "y_max=220", "x_zero=111", "y_zero=120"])
                self.assertEqual(self.host.read("/userdata/joypad_right.config").split(),
                                 ["x_min=30", "x_max=230", "y_min=40", "y_max=240", "x_zero=130", "y_zero=140"])
                self.assertEqual(self.host.commands, [["killall", "-9", "miyoo_inputd"], ["/usr/miyoo/bin/miyoo_inputd"], ["/mnt/SDCARD/pad.sh"]])
                Controller.re_init_controller.assert_called_once()

    def test_the_sticks_are_named_in_the_users_language(self):
        from menus.language.language import Language
        words = {"calibrationLeftStick": "Palanca izquierda", "calibrationRightStick": "Palanca derecha"}
        for way, run in self.ways():
            with self.subTest(way), mock.patch.object(Language, "label", side_effect=lambda key, default: words.get(key, default)):
                del self.shown[:]
                self.calibrate(run)
                self.assertEqual(self.messages(), ["Rotate Palanca izquierda", "Leave Palanca izquierda Still",
                                                   "Rotate Palanca derecha", "Leave Palanca derecha Still"])

    def test_the_port_is_given_back_after_a_calibration(self):
        # The restarted input daemon reads the same serial port: a second reader takes frames from it.
        for way, run in self.ways():
            with self.subTest(way):
                self.calibrate(run).close.assert_called_once()

    def test_sdl_sticks(self):
        import sdl2
        device = self.host.build("MIYOO_FLIP")
        for axis, low, high in ((sdl2.SDL_CONTROLLER_AXIS_LEFTX, "LEFT_STICK_LEFT", "LEFT_STICK_RIGHT"),
                                (sdl2.SDL_CONTROLLER_AXIS_LEFTY, "LEFT_STICK_UP", "LEFT_STICK_DOWN"),
                                (sdl2.SDL_CONTROLLER_AXIS_RIGHTX, "RIGHT_STICK_LEFT", "RIGHT_STICK_RIGHT"),
                                (sdl2.SDL_CONTROLLER_AXIS_RIGHTY, "RIGHT_STICK_UP", "RIGHT_STICK_DOWN")):
            self.assertEqual([device.map_analog_axis(axis, value) for value in (-20000, -16000, 0, 16000, 20000)],
                             [ControllerInput[low], None, None, None, ControllerInput[high]])
        self.assertIsNone(device.map_analog_axis(9, 20000))

    def test_sdl_triggers(self):
        device = self.host.build("MIYOO_FLIP")
        self.assertEqual([device.map_analog_input(*reading) for reading in ((5, 32767), (4, 32767), (4, 5), (0, -3), (0, 9))],
                         [ControllerInput.R2, ControllerInput.L2, None, None, None])
        self.assertEqual((device.unknown_axis_ranges[0], device.unknown_axis_stats[0]), ((-3, 9), (6, 2)))

    def test_sdl_buttons(self):
        device = self.host.build("MIYOO_FLIP")
        button, expected = next(iter(device.sdl_button_to_input.items()))
        self.assertEqual(device.map_digital_input(button), expected)
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertEqual(device.map_digital_input(999), ControllerInput.UNKNOWN)


class TrimUIStickCalibratorTest(DeviceModelTestCase):
    """The input daemon is told to report raw readings, the user moves the stick, and its settings are kept."""

    LEFT, RIGHT = "/mnt/UDISK/joypad.config", "/mnt/UDISK/joypad_right.config"

    def setUp(self):
        super().setUp()
        from devices.trimui import trim_ui_stick_calibrator as module
        self.host.build("TRIMUI_BRICK")
        self.module, self.now = module, [0.0]
        self.host.write("/dev/input/event3")
        self.reading = lambda axis, seconds: 16380 if seconds > 10 else (-32760 if int(seconds) % 2 else 3276)
        self.patch(module.time, "monotonic", lambda: self.now[0])
        self.patch(module.time, "sleep", lambda seconds: self.now.__setitem__(0, self.now[0] + max(seconds, 0.05)))
        self.started = 0.0
        self.patch(module.fcntl, "ioctl", self.ioctl)
        self.patch(Controller, "wait_for_input", mock.Mock(return_value=ControllerInput.A))
        self.patch(Controller, "clear_input_queue", mock.Mock())
        self.applied = []
        self.calibrator = module.TrimUIStickCalibrator("/dev/input/event3", self.apply)

    def apply(self):
        self.applied.append((self.host.read(self.LEFT) if self.host.has(self.LEFT) else None,
                             self.host.read(self.RIGHT) if self.host.has(self.RIGHT) else None))

    def ioctl(self, fd, request, buffer):
        axis = request - self.calibrator.EVIOCGABS
        struct.pack_into("i", buffer, 0, self.reading(axis, self.now[0] % 15))

    def test_the_readings_become_the_daemons_settings(self):
        self.host.write(self.LEFT, "x_min=5\n\nother = kept\n")
        self.calibrator.run()
        measuring, saved = self.applied
        self.assertEqual(measuring[0].split("\n"), ["x_min=0", "other = kept", "x_max=4095", "y_min=0", "y_max=4095", "x_zero=1", "y_zero=1",
                                                    "deadzone=0.01", ""])
        self.assertEqual(saved[0].split("\n")[:2], ["x_min=410", "other = kept"])
        self.assertEqual(sorted(saved[1].split()), ["x_max=4095", "x_min=410", "x_zero=2048", "y_max=4095", "y_min=410", "y_zero=2048"])
        self.assertEqual(self.messages(), ["Stick calibration saved"])
        self.assertEqual(self.host.open_fds, set())

    def test_cancelling_changes_nothing(self):
        Controller.wait_for_input.return_value = ControllerInput.B
        self.calibrator.run()
        self.assertEqual((self.applied, self.host.has(self.LEFT)), ([], False))

    def test_a_stick_that_was_not_moved_keeps_the_old_settings(self):
        self.host.write(self.LEFT, "x_min=5\n")
        self.reading = lambda axis, seconds: 16380
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.calibrator.run()
        self.assertEqual(self.applied[-1], ("x_min=5\n", None))
        self.assertIn("failed", self.messages()[0])
        self.assertEqual(self.host.open_fds, set())

    def test_a_centre_at_the_edge_is_not_believed(self):
        self.reading = lambda axis, seconds: 32760 if seconds > 10 or int(seconds) % 2 else 0
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.calibrator.run()
        self.assertEqual(self.applied[-1], (None, None))

    def test_the_pad_may_take_a_moment_to_come_back(self):
        os.remove("/dev/input/event3")
        with self.assertRaises(OSError):
            self.calibrator._open_pad()
        self.assertGreater(self.now[0], 5)
        real_sleep = self.module.time.sleep

        def sleep(seconds):
            real_sleep(seconds)
            self.host.write("/dev/input/event3")
        self.patch(self.module.time, "sleep", sleep)
        os.close(self.calibrator._open_pad())

    def test_restoring_that_fails_is_logged(self):
        self.calibrator.apply_config = mock.Mock(side_effect=OSError())
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.calibrator._restore({self.LEFT: None})

    def test_the_daemon_is_told_by_a_flag_it_removes(self):
        flag = self.calibrator.CAL_UPDATE_FLAG
        with self.assertRaises(TimeoutError):
            self.calibrator.reload_via_cal_update()
        real_sleep = self.module.time.sleep

        def sleep(seconds):
            real_sleep(seconds)
            if self.host.has(flag):
                os.remove(flag)
        self.patch(self.module.time, "sleep", sleep)
        self.calibrator.reload_via_cal_update()
        self.assertFalse(self.host.has(flag))

    @on_each(TRIMUIS)
    def test_each_trimui_calibrates_with_its_own_pad(self, name, device):
        with mock.patch("devices.trimui.trim_ui_stick_calibrator.TrimUIStickCalibrator") as calibrator:
            Controller.controller_interface = device.get_controller_interface()
            device.calibrate_sticks()
        path, apply = calibrator.call_args[0]
        self.assertTrue(path.startswith("/dev/input/event"))
        calibrator.return_value.run.assert_called_once()


class ActivityPictureTest(DeviceModelTestCase):
    """The activity tracker's pictures, from what spruce logged: a game, an app or a system."""

    def setUp(self):
        super().setUp()
        self.host.build("MIYOO_FLIP")
        self.patch(Theme, "get_app_icon", lambda name: "/theme/" + name)
        self.patch(Theme, "get_cfw_default_icon", lambda name: None)

    def picture(self, activity):
        found = Device.get_device().get_image_for_activity(activity)
        return found and found.replace("\\", "/")

    def test_an_app(self):
        self.host.write("/mnt/SDCARD/App/Files/config.json", '{"label": "Files", "icon": "files.png", "launch": "launch.sh"}')
        self.host.write("/mnt/SDCARD/App/Files/files.png")
        self.assertEqual(self.picture("App/Files/launch.sh"), "/mnt/SDCARD/App/Files/files.png")

    def test_a_game(self):
        self.host.write("/mnt/SDCARD/Roms/GBA/Imgs/Alpha.qoi")
        self.assertEqual(self.picture("Roms/GBA/Alpha.gba"), "/mnt/SDCARD/Roms/GBA/Imgs/Alpha.qoi")

    def test_a_game_with_no_picture(self):
        # An exception here takes the game off the activity tracker's list.
        self.assertIsNone(self.picture("Roms/GBA/Alpha.gba"))

    def test_a_game_on_the_second_card(self):
        from menus.games.utils.rom_select_options_builder import RomSelectOptionsBuilder
        self.host.write("/media/sdcard1/Roms/GBA/Imgs/Beta.qoi")
        self.assertIn("/media/sdcard1/Roms/", Device.get_device().get_secondary_roms_dirs())
        with mock.patch.object(RomSelectOptionsBuilder, "get_image_path", side_effect=lambda rom: None) as look:
            self.picture("Roms/GBA/Beta.gba")
        self.assertIn("/media/sdcard1/Roms/GBA/Beta.gba", [call[0][0].rom_file_path for call in look.call_args_list])

    def test_a_system(self):
        from menus.games.game_system_select_menu import GameSystemSelectMenu
        self.host.write("/mnt/SDCARD/Emu/GBA/config.json", '{"label": "Game Boy Advance", "launch": "launch.sh"}')
        with mock.patch.object(GameSystemSelectMenu, "get_images", side_effect=lambda system: (None, system.display_name)):
            self.assertEqual(self.picture("GBA"), "Game Boy Advance")
        self.assertIsNone(self.picture("No such system"))

    def test_every_way_there(self):
        from devices.miyoo_trim_rom_app_setup import MiyooTrimRomAppSetup
        for find in [self.host.build(name).get_image_for_activity for name in ("TRIMUI_BRICK", "GKD_PIXEL2", "ENV_VAR", "MIYOO_MINI_PLUS")] \
                + [MiyooTrimRomAppSetup().get_image_for_activity]:
            with mock.patch.object(MiyooTrimCommon, "get_image_for_activity", return_value="picture") as shared:
                self.assertEqual(find("x"), "picture")
                shared.assert_called_once_with("x")


class SmallAnswersTest(DeviceModelTestCase):
    @on_each(ALL)
    def test_questions_with_no_side_effects(self, name, device):
        self.assertIsInstance(device.get_device_name(), str)
        self.assertIsNone(device.take_snapshot("/tmp/x.png"))
        self.assertIsNone(device.check_for_button_remap(None))
        self.assertIn(device.screen_rotation(), (0, 90, 180, 270))
        for question in ("supports_brightness_calibration", "supports_contrast_calibration", "supports_saturation_calibration",
                         "supports_hue_calibration", "supports_rgb_calibration", "supports_analog_calibration", "should_scale_screen"):
            self.assertIn(getattr(device, question)(), (True, False), question)

    @on_each(ALL)
    def test_the_power_question_is_the_shared_one(self, name, device):
        with mock.patch.object(DeviceCommon, "prompt_power_down") as prompt:
            device.prompt_power_down()
        prompt.assert_called_once()

    def test_the_minis_sleep_pin(self):
        device = self.host.build("MIYOO_MINI_PLUS")
        device.init_sleep_gpio()
        self.assertEqual(self.host.read("/sys/class/gpio/export"), "4")
        os.remove("/sys/class/gpio/export")
        shutil.rmtree(self.host.root + "/sys/class/gpio")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            device.init_sleep_gpio()

    def test_the_a30s_turned_screen(self):
        device = self.host.build("MIYOO_A30")
        self.assertEqual((device.screen_rotation(), device.get_scale_factor()), (270, 1))


class HandedOnTest(DeviceModelTestCase):
    """What every device leaves to a part it holds."""

    @on_each([name for name in ALL if name != "ROCKNIX_RGDS"])
    def test_a_games_save_state_picture(self, name, device):
        utils = mock.Mock()
        device.get_game_system_utils = lambda: utils
        expected = None if name == "ANBERNIC_MUOS" else utils.get_save_state_image.return_value
        self.assertEqual(device.get_save_state_image("rom"), expected)

    @on_each(ALL)
    def test_button_remapping(self, name, device):
        with mock.patch.object(type(device.button_remapper), "remap_buttons") as remap:
            device.remap_buttons()
        remap.assert_called_once()

    @on_each(ALL)
    def test_the_stock_firmwares_lists(self, name, device):
        self.assertEqual((list(device.parse_favorites()), list(device.parse_recents())), ([], []))  # no such files here

    @on_each(ALL)
    def test_back_to_the_stock_menu(self, name, device):
        with mock.patch.object(os, "_exit") as leave:
            device.launch_stock_os_menu()
        self.assertTrue(leave.called or name.startswith(("MIYOO", "SPRIG", "TRIMUI", "GKD")), name)

    @on_each(ALL)
    def test_the_volume_is_a_percentage(self, name, device):
        self.assertIn(device.get_volume(), range(0, 101))

    def test_only_the_a30_corrects_its_fonts(self):
        self.assertEqual([self.host.build(name).fix_device_font_height_calc_issues(20) for name in ("MIYOO_A30", "MIYOO_FLIP")], [19, 20])

    @on_each(TRIMUIS)
    def test_trimui_calibration_is_applied(self, name, device):
        self.host.write("/mnt/SDCARD/App/PyUI/restart-input-daemon.sh")
        self.host.write("/dev/input/event3")
        if hasattr(device, "volume_key_watcher"):
            device.volume_key_watcher.fd = os.open("/dev/input/event3", os.O_RDONLY)
        with mock.patch("devices.trimui.trim_ui_stick_calibrator.TrimUIStickCalibrator.reload_via_cal_update") as reload:
            del self.host.commands[:]
            device.apply_stick_calibration()
        self.assertTrue(reload.called or self.host.commands)


if __name__ == "__main__":
    unittest.main()
