"""Device helpers: sysfs and DRM probing, pad tables, model presets and the device factory."""
import builtins
import json
import os
import struct
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import sdl2

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

from controller import key_watcher, key_watcher_controller, named_pad, touch_watcher
from controller.controller_inputs import ControllerInput
from controller.key_state import KeyState
from controller.key_watcher import KeyWatcher
from controller.key_watcher_controller_dataclasses import InputResult, KeyEvent
from devices import device_factory, miyoo_trim_mapping_provider
from devices.aislpc import aislpc_device
from devices.aislpc.aislpc_device import AislpcKeyMappingProvider, AislpcPanelCalibration, TriggerAxis
from devices.anbernic import anbernic_xx_common
from devices.anbernic.anbernic_xx_common import AnbernicXXCommon
from devices.darkmoss import darkmoss_common, rg351p
from devices.darkmoss.darkmoss_common import DarkmossPanelCalibration
from devices.desktop import desktop_capture, desktop_controller_interface
from devices.desktop.desktop_controller_interface import DesktopControllerInterface, DesktopQuit, ScriptFinished
from devices.desktop.desktop_script import Capture, Press, Wait
from devices.env import env_var_device
from devices.env.env_var_device import EnvVarDevice
from devices.miyoo.device_user_config import DeviceUserConfig
from devices.miyoo.mini import miyoo_mini_flip_specific_model_variables as presets
from devices.miyoo.mini.axp_test_methods import AxpTestMehthods
from devices.miyoo.mini.og_mini_methods import OgMiniMethods
from devices.miyoo_trim_mapping_provider import MiyooTrimKeyMappingProvider


class FakeSysfs:
    """Paths under /sys, /dev and /etc served from a folder, for code that probes the device."""

    PREFIXES = ("/sys/", "/etc/", "/home/")

    def __init__(self, test_case):
        self.root = TestSupport.temp_dir(test_case)
        self.test_case = test_case

    def path(self, device_path):
        return self.root / device_path.lstrip("/")

    def write(self, device_path, text):
        path = self.path(device_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def map(self, path):
        text = str(path).replace("\\", "/")
        if text.startswith(self.PREFIXES):
            return str(self.path(text))
        return path

    def patch(self, module):
        """Route module's open(), Path() and os.listdir() of device paths here."""
        real_open, real_path, real_listdir = builtins.open, Path, os.listdir
        patches = [
            mock.patch.object(module, "open", lambda p, *a, **k: real_open(self.map(p), *a, **k), create=True),
            mock.patch.object(os, "listdir", lambda p=".": real_listdir(self.map(p))),
        ]
        if hasattr(module, "Path"):
            patches.append(mock.patch.object(module, "Path", lambda p, *a: real_path(self.map(p), *a)))
        for patcher in patches:
            patcher.start()
            self.test_case.addCleanup(patcher.stop)


class AislpcProbeTest(unittest.TestCase):
    def setUp(self):
        self.sys = FakeSysfs(self)
        self.sys.patch(aislpc_device)

    def add_event(self, number, name, abs_bits="0", key_words=""):
        base = f"/sys/class/input/event{number}/device/"
        self.sys.write(base + "name", name + "\n")
        self.sys.write(base + "capabilities/abs", abs_bits + "\n")
        self.sys.write(base + "capabilities/key", key_words + "\n")

    def test_constants(self):
        self.assertEqual(aislpc_device.AislpcDevice.MODETEST, "modetest")
        self.assertEqual(aislpc_device.AislpcDevice.PANEL_PROPERTIES, ("brightness", "contrast", "saturation", "hue"))
        self.assertEqual(aislpc_device.AislpcDevice.BTN_SOUTH, 304)

    def test_has_key_reads_the_capability_bitmap(self):
        # BTN_SOUTH (304) is bit 48 of the second 64-bit word from the right.
        self.add_event(0, "pad", key_words=f"{1 << 48:x} 0 0 0 0")
        folder = self.sys.path("/sys/class/input/event0")
        self.assertTrue(aislpc_device.AislpcHardware().has_key(folder, 304))
        self.assertFalse(aislpc_device.AislpcHardware().has_key(folder, 305))
        self.assertFalse(aislpc_device.AislpcHardware().has_key(self.sys.path("/sys/class/input/event9"), 304))

    def test_find_pad_by_name_then_by_capabilities(self):
        self.add_event(2, "keys")
        self.add_event(10, "gamepad", abs_bits="3", key_words=f"{1 << 48:x} 0 0 0 0")
        self.add_event(3, "Named Pad")
        self.assertEqual(aislpc_device.AislpcHardware().find_pad(("Missing", "Named Pad")), "/dev/input/event3")
        self.assertEqual(aislpc_device.AislpcHardware().find_pad(("Missing",)), "/dev/input/event10")

    def test_find_pad_with_nothing_usable(self):
        self.add_event(0, "keys")
        self.assertIsNone(aislpc_device.AislpcHardware().find_pad(("Missing",)))

    def test_panel_mode_skips_hdmi_and_disconnected(self):
        self.sys.write("/sys/class/drm/card0-HDMI-A-1/status", "connected\n")
        self.sys.write("/sys/class/drm/card0-HDMI-A-1/modes", "1920x1080\n")
        self.sys.write("/sys/class/drm/card0-DSI-1/status", "connected\n")
        self.sys.write("/sys/class/drm/card0-DSI-1/modes", "1280x720p\n")
        self.sys.write("/sys/class/drm/card0-DSI-2/status", "disconnected\n")
        self.assertEqual(aislpc_device.AislpcHardware().panel_mode(), (1280, 720))

    def test_panel_mode_default(self):
        self.assertEqual(aislpc_device.AislpcHardware().panel_mode(), (640, 480))

    def test_battery_dir(self):
        self.sys.write("/sys/class/power_supply/ac/type", "Mains\n")
        self.sys.write("/sys/class/power_supply/bat0/type", "Battery\n")
        self.assertEqual(Path(aislpc_device.AislpcHardware().battery_dir()), self.sys.path("/sys/class/power_supply/bat0"))

    def test_battery_dir_default(self):
        self.assertEqual(str(aislpc_device.AislpcHardware().battery_dir()).replace("\\", "/"),
                         str(self.sys.path("/sys/class/power_supply/battery")).replace("\\", "/"))

    MODETEST_OUTPUT = (
        "Connectors:\n"
        "id\tencoder\tstatus\t\tname\t\tsize (mm)\tmodes\tencoders\n"
        "70\t0\tconnected\tHDMI-A-1\t0x0\t1\t69\n"
        "\t5 brightness:\n"
        "90\t89\tconnected\tDSI-1\t60x120\t1\t89\n"
        "\t12 brightness:\n"
        "\t13 contrast:\n"
        "\t14 other:\n"
        "100\t0\tconnected\tDSI-2\t0x0\t1\t99\n"
        "\t15 hue:\n")

    def test_read_panel_finds_the_panel_connector(self):
        with mock.patch.object(aislpc_device.subprocess, "run", return_value=SimpleNamespace(stdout=self.MODETEST_OUTPUT)) as run:
            self.assertEqual(aislpc_device.AislpcHardware().read_panel(), ("90", frozenset({"brightness", "contrast"})))
        self.assertEqual(run.call_args[0][0], ["modetest", "-c"])

    def test_read_panel_without_modetest(self):
        with mock.patch.object(aislpc_device.subprocess, "run", side_effect=OSError()):
            self.assertEqual(aislpc_device.AislpcHardware().read_panel(), (None, frozenset()))

    def test_calibration_writes_the_scaled_value(self):
        saved = AislpcPanelCalibration._panel
        self.addCleanup(setattr, AislpcPanelCalibration, "_panel", saved)
        AislpcPanelCalibration._panel = ("90", frozenset({"brightness"}))
        calibration = AislpcPanelCalibration(SimpleNamespace(brightness=10, contrast=7))
        self.assertTrue(calibration.supports("brightness"))
        self.assertFalse(calibration.supports("contrast"))
        with mock.patch.object(aislpc_device.subprocess, "run") as run:
            for name in ("brightness", "contrast"):
                calibration.apply(name)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args[0][0], ["modetest", "-w", "90:brightness:50"])


class AislpcInputTest(unittest.TestCase):
    def test_trigger_axis_presses_and_releases_with_hysteresis(self):
        trigger = TriggerAxis(ControllerInput.L2, 100)
        self.assertIsNone(trigger.get_mapped_events(80))
        self.assertEqual(trigger.get_mapped_events(100), [InputResult(ControllerInput.L2, KeyState.PRESS)])
        self.assertIsNone(trigger.get_mapped_events(120))
        self.assertIsNone(trigger.get_mapped_events(60))
        self.assertEqual(trigger.get_mapped_events(50), [InputResult(ControllerInput.L2, KeyState.RELEASE)])

    def test_mapping_provider(self):
        press = [InputResult(ControllerInput.A, KeyState.PRESS)]
        provider = AislpcKeyMappingProvider({KeyEvent(1, 305, 1): press}, 900, {2: (ControllerInput.L2, 100)})
        self.assertEqual(provider.get_mapped_events(KeyEvent(1, 305, 1)), press)
        self.assertEqual(provider.get_mapped_events(KeyEvent(3, 2, 200)), [InputResult(ControllerInput.L2, KeyState.PRESS)])
        self.assertIsNone(provider.get_mapped_events(KeyEvent(3, 9, 5)))
        self.assertTrue(any(r.controller_input == ControllerInput.LEFT_STICK_RIGHT
                            for r in provider.get_mapped_events(KeyEvent(3, 0, 5000)) or []))


class DarkmossTest(unittest.TestCase):
    def setUp(self):
        self.sys = FakeSysfs(self)
        self.sys.patch(darkmoss_common)

    def test_fw_version_from_os_release(self):
        self.sys.write("/etc/os-release", 'OS_NAME="DARKMOSS"\nOS_VERSION="v1.2"\n')
        self.assertEqual(darkmoss_common.DarkmossCommon().darkmoss_fw_version(), "dArkMoss v1.2")

    def test_fw_version_falls_back_to_the_version_file(self):
        self.sys.write("/etc/os-release", 'OS_NAME="DARKMOSS"\n')
        self.sys.write("/home/ark/.config/.VERSION", "2024-05-01\n")
        self.assertEqual(darkmoss_common.DarkmossCommon().darkmoss_fw_version(), "dArkMoss 2024-05-01")
        os.remove(self.sys.path("/home/ark/.config/.VERSION"))
        self.assertEqual(darkmoss_common.DarkmossCommon().darkmoss_fw_version(), "dArkMoss")

    def test_fw_version_on_another_os(self):
        self.assertIsNone(darkmoss_common.DarkmossCommon().darkmoss_fw_version())
        self.sys.write("/etc/os-release", 'OS_NAME="ARKOS"\n')
        self.assertIsNone(darkmoss_common.DarkmossCommon().darkmoss_fw_version())

    PANEL_TOOL_OUTPUT = (
        "Card /dev/dri/card0\n"
        "Connector: 77\n"
        "  property (5): brightness = 50\n"
        "Connector: 130\n"
        "  mode 640x480\n"
        "  property (6): contrast = 50\n"
        "  property (7): hue = 50\n"
        "  property (8): other = 1\n")

    def test_read_panel(self):
        with mock.patch.object(darkmoss_common.subprocess, "run",
                               return_value=SimpleNamespace(stdout=self.PANEL_TOOL_OUTPUT)) as run:
            self.assertEqual(darkmoss_common.DarkmossCommon()._read_panel(), ("/dev/dri/card0", "130", frozenset({"contrast", "hue"})))
        self.assertEqual(run.call_args[0][0], [darkmoss_common.DarkmossCommon.PANEL_DRM_TOOL, "list"])
        with mock.patch.object(darkmoss_common.subprocess, "run", side_effect=OSError()):
            self.assertEqual(darkmoss_common.DarkmossCommon()._read_panel(), (None, None, frozenset()))

    def test_calibration(self):
        saved = DarkmossPanelCalibration._panel
        self.addCleanup(setattr, DarkmossPanelCalibration, "_panel", saved)
        DarkmossPanelCalibration._panel = ("card0", "130", frozenset({"hue"}))
        calibration = DarkmossPanelCalibration(SimpleNamespace(hue=4, contrast=9))
        self.assertTrue(calibration.supports("hue"))
        with mock.patch.object(darkmoss_common.subprocess, "run") as run:
            for name in ("contrast", "hue"):
                calibration.apply(name)
        self.assertEqual(run.call_args[0][0], [darkmoss_common.DarkmossCommon.PANEL_DRM_TOOL, "set", "card0", "130", "hue", "20"])
        self.assertEqual(darkmoss_common.DarkmossCommon.PANEL_DRM_TOOL, "/usr/local/bin/panel_drm_tool")


class RG351PTest(unittest.TestCase):
    def setUp(self):
        self.sys = FakeSysfs(self)
        self.sys.patch(named_pad)

    def add_event(self, number, name, phys=None):
        base = f"/sys/class/input/event{number}/device/"
        self.sys.write(base + "name", name + "\n")
        if phys is not None:
            self.sys.write(base + "phys", phys + "\n")

    def test_prefers_the_proxy_pad(self):
        self.add_event(1, rg351p.RG351P.PAD_NAME, "usb-1")
        self.add_event(2, "keyboard")
        self.assertEqual(rg351p.RG351PPad().find_pad_node(), "/dev/input/event1")
        self.add_event(5, rg351p.RG351P.PAD_NAME, rg351p.RG351P.PROXY_PHYS)
        self.assertEqual(rg351p.RG351PPad().find_pad_node(), "/dev/input/event5")
        self.assertTrue(rg351p.RG351PPad().is_proxy_node("/dev/input/event5"))
        self.assertFalse(rg351p.RG351PPad().is_proxy_node("/dev/input/event1"))
        self.assertFalse(rg351p.RG351PPad().is_proxy_node("/dev/input/event9"))

    def test_no_pad(self):
        self.assertIsNone(rg351p.RG351PPad().find_pad_node())
        self.add_event(2, "keyboard")
        self.assertIsNone(rg351p.RG351PPad().wait_for_pad_node(tries=2, interval=0))

    def test_wait_for_pad_node(self):
        self.add_event(1, rg351p.RG351P.PAD_NAME)
        self.assertEqual(rg351p.RG351PPad().wait_for_pad_node(tries=1, interval=0), "/dev/input/event1")

    def test_read_abs_range(self):
        def ioctl(fd, request, buf):
            self.assertEqual(request, named_pad.NamedPad.EVIOCGABS_BASE + 3)
            buf[:] = struct.pack(named_pad.NamedPad.ABSINFO_FORMAT, 0, -1800, 1800, 0, 0, 0)

        with mock.patch.object(os, "open", return_value=99), mock.patch.object(os, "close"), \
                mock.patch.object(named_pad.fcntl, "ioctl", ioctl, create=True):
            self.assertEqual(rg351p.RG351PPad().read_abs_range("/dev/input/event1", 3), (-1800, 1800))
        with mock.patch.object(os, "open", side_effect=OSError()):
            self.assertIsNone(rg351p.RG351PPad().read_abs_range("/dev/input/event1", 3))
        self.assertIsNone(rg351p.RG351PPad().read_abs_range(None, 3))

    def test_read_abs_range_empty_axis(self):
        def ioctl(fd, request, buf):
            buf[:] = struct.pack(named_pad.NamedPad.ABSINFO_FORMAT, 0, 0, 0, 0, 0, 0)

        with mock.patch.object(os, "open", return_value=99), mock.patch.object(os, "close"), \
                mock.patch.object(named_pad.fcntl, "ioctl", ioctl, create=True):
            self.assertIsNone(rg351p.RG351PPad().read_abs_range("/dev/input/event1", 0))

    def test_constants(self):
        self.assertEqual(rg351p.RG351P.PAD_NAME, "OpenSimHardware OSH PB Controller")
        self.assertEqual(rg351p.RG351P.PROXY_PHYS, "rg351p-padproxy")
        self.assertEqual(struct.calcsize(named_pad.NamedPad.ABSINFO_FORMAT), 24)
        self.assertTrue(hasattr(named_pad.NamedPadKeyWatcher._FD_SWAP_LOCK, "acquire"))

    def test_fd_swap_closes_the_old_fd_and_forgets_held_keys(self):
        watcher = object.__new__(named_pad.NamedPadKeyWatcher)
        import threading
        watcher.lock = threading.Lock()
        watcher.held_controller_inputs = {"A": 1}
        watcher.mapping_provider = mock.Mock()
        watcher.fd = 10  # first assignment: nothing to close
        with mock.patch.object(os, "close") as close:
            watcher.fd = 11
        close.assert_called_once_with(10)
        self.assertEqual(watcher.held_controller_inputs, {})
        watcher.mapping_provider.reset.assert_called_once()
        self.assertEqual(watcher.fd, 11)


class KeyWatcherTest(unittest.TestCase):
    def watcher(self, events):
        watcher = object.__new__(KeyWatcher)
        watcher.event_path, watcher.held_keys, watcher.repeat_interval, watcher.fd = "/dev/input/event0", {}, 0.2, 5
        data = [struct.pack(key_watcher.KeyWatcher.EVENT_FORMAT, 0, 0, *event) for event in events]
        patches = (mock.patch.object(key_watcher.select, "select", lambda r, w, x, t: (r, [], [])),
                   mock.patch.object(os, "read", lambda fd, n: data.pop(0)))
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        return watcher

    def test_constants(self):
        self.assertEqual(key_watcher.KeyWatcher.EVENT_FORMAT, "llHHI")
        self.assertEqual(key_watcher.KeyWatcher.EVENT_SIZE, struct.calcsize("llHHI"))
        self.assertEqual((key_watcher.KeyWatcher.EV_KEY, key_watcher.KeyWatcher.KEY_PRESS, key_watcher.KeyWatcher.KEY_RELEASE, key_watcher.KeyWatcher.KEY_REPEAT),
                         (1, 1, 0, 2))
        self.assertEqual((key_watcher_controller.KeyWatcherController.KEY_PRESS, key_watcher_controller.KeyWatcherController.KEY_RELEASE,
                          key_watcher_controller.KeyWatcherController.KEY_REPEAT), (1, 0, 2))

    def test_reads_presses_repeats_and_releases(self):
        watcher = self.watcher([(1, 115, 1), (1, 115, 2), (1, 115, 0), (3, 0, 5)])
        self.assertEqual(watcher.read_keyboard_input(0), (115, True))
        self.assertIn(115, watcher.held_keys)
        self.assertEqual(watcher.read_keyboard_input(0), (115, True))
        self.assertEqual(watcher.read_keyboard_input(0), (115, False))
        self.assertEqual(watcher.held_keys, {})
        self.assertEqual(watcher.read_keyboard_input(0), (None, None))

    def test_a_node_that_does_not_open(self):
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            watcher = KeyWatcher(str(TestSupport.temp_dir(self) / "missing-event"))
        self.assertIsNone(watcher.fd)
        self.assertIsNone(watcher.poll_keyboard())


class TouchWatcherTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual((touch_watcher.TouchWatcher.EV_SYN, touch_watcher.TouchWatcher.EV_KEY, touch_watcher.TouchWatcher.EV_ABS), (0, 1, 3))
        self.assertEqual((touch_watcher.TouchWatcher.BTN_TOUCH, touch_watcher.TouchWatcher.ABS_MT_SLOT, touch_watcher.TouchWatcher.ABS_MT_POSITION_X,
                          touch_watcher.TouchWatcher.ABS_MT_POSITION_Y, touch_watcher.TouchWatcher.ABS_MT_TRACKING_ID), (0x14a, 0x2f, 0x35, 0x36, 0x39))
        self.assertEqual((touch_watcher.TouchWatcher.ABS_X, touch_watcher.TouchWatcher.ABS_Y, touch_watcher.TouchWatcher.SYN_REPORT), (0, 1, 0))
        self.assertEqual((touch_watcher.TouchWatcher.TAP_MAX_MOVE_PX, touch_watcher.TouchWatcher.SWIPE_STEP_PX, touch_watcher.TouchWatcher.MENU_LONG_PRESS_MAX_MOVE_PX,
                          touch_watcher.TouchWatcher.DOUBLE_TAP_MAX_DISTANCE_PX, touch_watcher.TouchWatcher.EDGE_SCROLL_MIN_MARGIN_PX), (24, 90, 48, 48, 24))


class MappingProviderTest(unittest.TestCase):
    def test_miyoo_trim_sticks_use_the_deadzone(self):
        self.assertEqual(miyoo_trim_mapping_provider.MiyooTrimKeyMappingProvider.DEADZONE, 16000)
        provider = MiyooTrimKeyMappingProvider()
        self.assertEqual(provider.get_mapped_events(KeyEvent(1, 315, 1)), [InputResult(ControllerInput.START, KeyState.PRESS)])
        right = provider.get_mapped_events(KeyEvent(3, 3, 20000)) or []
        self.assertTrue(any(r.controller_input == ControllerInput.RIGHT_STICK_RIGHT and r.key_state == KeyState.PRESS
                            for r in right))
        provider.get_mapped_events(KeyEvent(3, 3, 0))
        self.assertFalse(any(r.key_state == KeyState.PRESS for r in provider.get_mapped_events(KeyEvent(3, 3, 15000)) or []))


class EnvVarDeviceTest(unittest.TestCase):
    def test_names_the_missing_variables(self):
        self.assertIn("ROMS_PATH", env_var_device.EnvVarDevice.REQUIRED_ENV_VARS)
        self.assertEqual(len(env_var_device.EnvVarDevice.REQUIRED_ENV_VARS), 16)
        with mock.patch.dict(os.environ, {name: "" for name in env_var_device.EnvVarDevice.REQUIRED_ENV_VARS}):
            with self.assertRaises(RuntimeError) as raised:
                EnvVarDevice(True)
        for name in env_var_device.EnvVarDevice.REQUIRED_ENV_VARS:
            self.assertIn(name, str(raised.exception))


class AnbernicTest(unittest.TestCase):
    class Model(AnbernicXXCommon):
        def screen_width(self):
            return 640

        def screen_height(self):
            return 480

    def device(self, rgb, lid):
        device = object.__new__(AnbernicTest.Model)
        device.device_name, device.has_rgb_rings, device.has_lid_wake = "ANBERNIC_RG40XXH", rgb, lid
        return device

    def test_device_names_carry_the_family_tokens(self):
        self.assertEqual(self.device(False, False).get_device_names(), ["ANBERNIC_RG40XXH", "ANBERNIC_RGXX"])
        self.assertEqual(self.device(True, True).get_device_names(),
                         ["ANBERNIC_RG40XXH", "ANBERNIC_RGXX", "ANBERNIC_RGXX_RGB", "ANBERNIC_RGXX_LID_WAKE"])

    def test_constants(self):
        self.assertEqual(anbernic_xx_common.AnbernicXXCommon.ANBERNIC_XX_RGB_TARGETS, ("rg40xx", "rgcubexx"))
        self.assertEqual(anbernic_xx_common.AnbernicXXCommon.ANBERNIC_XX_OS_SLEEP, "/sys/class/power_supply/axp2202-battery/os_sleep")

    def test_usable_config(self):
        folder = TestSupport.temp_dir(self)
        (folder / "empty.json").write_text("")
        (folder / "full.json").write_text("{}")
        self.assertFalse(AnbernicXXCommon._is_usable_config(folder / "empty.json"))
        self.assertFalse(AnbernicXXCommon._is_usable_config(folder / "none.json"))
        self.assertTrue(AnbernicXXCommon._is_usable_config(str(folder / "full.json")))


class DisplayProfileTest(unittest.TestCase):
    DAY = {"backlight": 8, "brightness": 7, "contrast": 11, "saturation": 14, "hue": 9,
           "disp_red": 120, "disp_green": 130, "disp_blue": 140}

    def device(self, **saved):
        self.path = TestSupport.temp_dir(self) / "system.json"
        self.path.write_text(json.dumps({"vol": 3, **self.DAY, **saved}))
        device = object.__new__(AnbernicTest.Model)
        device.system_config = DeviceUserConfig(str(self.path))
        for name in ("lumination", "brightness", "contrast", "saturation", "hue", "disp_red", "disp_green", "disp_blue"):
            setattr(device, f"_set_{name}_to_config", mock.Mock())
        for name in ("brightness", "contrast", "saturation", "hue", "rgb"):
            setattr(device, f"supports_{name}_calibration", lambda name=name: name != "hue")
        return device

    def levels(self, device):
        return [device.lumination(), device.brightness(), device.contrast(), device.saturation(), device.hue(),
                device.get_disp_red(), device.get_disp_green(), device.get_disp_blue()]

    def saved(self):
        return json.loads(self.path.read_text())

    def test_existing_levels_are_the_day_profile(self):
        device = self.device()
        self.assertEqual(device.display_profile(), "day")
        device.lower_lumination()
        self.assertEqual(self.saved(), {"vol": 3, **self.DAY, "backlight": 7})

    def test_each_profile_keeps_its_own_levels(self):
        device = self.device()
        device.set_display_profile("night")
        self.assertEqual(self.saved(), {"vol": 3, **self.DAY, "display_profile": "night",
                                        **{f"night_{key}": value for key, value in self.DAY.items()}})
        device.lower_lumination()
        device.raise_brightness()
        device.lower_contrast()
        device.raise_saturation()
        device.lower_hue()
        device.set_disp_red(1)
        device.set_disp_green(2)
        device.set_disp_blue(3)
        night = {"night_backlight": 7, "night_brightness": 8, "night_contrast": 10, "night_saturation": 15, "night_hue": 8,
                 "night_disp_red": 1, "night_disp_green": 2, "night_disp_blue": 3}
        self.assertEqual(self.saved(), {"vol": 3, **self.DAY, "display_profile": "night", **night})
        device.set_display_profile("day")
        self.assertEqual(self.levels(device), list(self.DAY.values()))
        device.set_display_profile("night")
        self.assertEqual(self.levels(device), list(night.values()))

    def test_a_new_profile_starts_from_day_not_from_the_one_in_use(self):
        device = self.device(display_profile="night", night_backlight=1)
        device.set_display_profile("warm")
        self.assertEqual(device.lumination(), 8)

    def test_warm_starts_with_less_blue(self):
        device = self.device()
        device.set_display_profile("warm")
        self.assertEqual(self.levels(device), [8, 7, 11, 14, 9, 120, 109, 84])  # by red, green and blue
        device.set_disp_blue(50)
        device.set_display_profile("day")
        self.assertEqual(self.levels(device), list(self.DAY.values()))
        device.set_display_profile("warm")
        self.assertEqual(device.get_disp_blue(), 50)

    def test_warm_by_colour_temperature(self):
        for hue, warm_hue in ((10, 15), (18, 20)):
            device = self.device(hue=hue)
            device.supports_rgb_calibration = lambda: False
            device.supports_hue_calibration = lambda: True
            self.assertEqual(device.display_profiles(), ["day", "night"])  # a hue that rotates colours is no filter
            device.HUE_IS_COLOR_TEMPERATURE = True
            self.assertEqual(device.display_profiles(), ["day", "warm", "night"])
            device.set_display_profile("warm")
            self.assertEqual(device.hue(), warm_hue)
            self.assertEqual((device.get_disp_green(), device.get_disp_blue()), (130, 140))

    def test_the_blue_light_filter_by_gains(self):
        device = self.device(disp_red=128, disp_green=128, disp_blue=128)
        device.lower_blue_light_filter()
        self.assertEqual((device.blue_light_filter(), device.get_disp_blue()), (0, 128))
        for level in range(1, 11):
            device.raise_blue_light_filter()
            self.assertEqual(device.blue_light_filter(), level)
        self.assertEqual((device.get_disp_red(), device.get_disp_green(), device.get_disp_blue()), (128, 87, 26))
        device.raise_blue_light_filter()
        self.assertEqual(device.blue_light_filter(), 10)
        for level in range(9, -1, -1):
            device.lower_blue_light_filter()
            self.assertEqual(device.blue_light_filter(), level)
        self.assertEqual((device.get_disp_green(), device.get_disp_blue()), (128, 128))
        device.set_display_profile("warm")
        self.assertEqual(device.blue_light_filter(), 5)
        device.raise_blue_light_filter()
        self.assertEqual((self.saved()["disp_blue"], self.saved()["warm_disp_blue"]), (128, 67))

    def test_the_blue_light_filter_by_hue(self):
        device = self.device(hue=4)
        device.supports_rgb_calibration = lambda: False
        device.supports_hue_calibration = lambda: True
        self.assertFalse(device.supports_blue_light_filter())
        device.HUE_IS_COLOR_TEMPERATURE = True
        self.assertEqual(device.blue_light_filter(), 0)
        device.raise_blue_light_filter()
        self.assertEqual((device.blue_light_filter(), device.hue()), (1, 11))
        device._set_hue_to_config.assert_called_once_with()

    def test_the_blue_light_filter_row(self):
        from controller.controller_inputs import ControllerInput
        from menus.settings import display_settings_menu
        device = self.device(disp_blue=128)
        menu = object.__new__(display_settings_menu.DisplaySettingsMenu)
        def row():
            rows = [e for e in menu.build_options_list() if e.get_primary_text() == "Blue Light Filter"]
            return rows[0] if rows else None
        with mock.patch.object(display_settings_menu.Device, "get_device", return_value=device), \
                mock.patch.object(device, "get_system_config", return_value=device.system_config, create=True):
            row().get_value()(ControllerInput.DPAD_RIGHT)
            self.assertEqual(row().get_value_text(), "<    1    >")
            row().get_value()(ControllerInput.DPAD_LEFT)
            self.assertEqual(row().get_value_text(), "<    0    >")
            device.supports_rgb_calibration = lambda: False
            self.assertIsNone(row())

    def test_the_profile_night_mode_goes_back_to(self):
        device = self.device()
        for profile, daytime in (("night", None), ("warm", "warm"), ("night", "warm"), ("day", "day"), ("night", "day")):
            device.set_display_profile(profile)
            self.assertEqual(self.saved().get("daytime_display_profile"), daytime)

    def test_a_switch_applies_the_levels_the_device_supports(self):
        device = self.device()
        device.set_display_profile("night")
        for name in ("lumination", "brightness", "contrast", "saturation", "disp_red", "disp_green", "disp_blue"):
            getattr(device, f"_set_{name}_to_config").assert_called_once_with()
        device._set_hue_to_config.assert_not_called()

    def save_outside(self, **values):
        """What a CFW script does: it changes the file, not PyUI's copy."""
        self.path.write_text(json.dumps({**self.saved(), **values}))

    def reload(self, device):
        """The watcher's callback. Returns whether it asked for the screen to be drawn again."""
        from controller.controller import Controller
        with mock.patch.object(Controller, "request_redraw") as redraw:
            device.on_system_config_changed()
        return redraw.called

    def test_a_profile_switched_outside_is_applied_and_shown(self):
        device = self.device(night_backlight=2, night_contrast=5)
        self.save_outside(display_profile="night")
        self.assertTrue(self.reload(device))
        self.assertEqual((device.display_profile(), device.lumination(), device.contrast()), ("night", 2, 5))
        for name in ("lumination", "brightness", "contrast", "saturation", "disp_red", "disp_green", "disp_blue"):
            getattr(device, f"_set_{name}_to_config").assert_called_once_with()
        device._set_hue_to_config.assert_not_called()  # not supported by this one
        self.assertFalse(self.reload(device))

    def test_a_level_changed_outside_is_only_shown(self):
        device = self.device()
        for key in self.DAY:
            self.save_outside(**{key: 3})
            self.assertTrue(self.reload(device), key)
        self.assertEqual(self.levels(device), [3] * len(self.DAY))
        device._set_lumination_to_config.assert_not_called()
        device._set_contrast_to_config.assert_not_called()

    def test_other_changes_and_pyuis_own_are_not_display_changes(self):
        device = self.device()
        self.save_outside(wifi=1, night_backlight=2)  # the night's levels don't show by day
        self.assertFalse(self.reload(device))
        device.set_display_profile("night")
        device.lower_contrast()
        device._set_lumination_to_config.reset_mock()
        self.assertFalse(self.reload(device))
        device._set_lumination_to_config.assert_not_called()

    def test_a_failed_apply_does_not_reach_the_watcher(self):
        device = self.device()
        device._set_lumination_to_config.side_effect = OSError("no panel")
        self.save_outside(display_profile="night")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertTrue(self.reload(device))

    def test_a_profile_switched_while_the_screensaver_dims(self):
        for watcher_first in (True, False):
            with self.subTest(watcher_first=watcher_first):
                device = self.device(night_backlight=4)
                applied = []
                device._set_lumination_to_config.side_effect = lambda: applied.append(device.lumination())
                device.dim_backlight_for_screensaver()
                self.save_outside(wifi=1)
                self.assertFalse(self.reload(device))  # the dim itself is no change
                self.save_outside(display_profile="night")
                if watcher_first:
                    self.assertTrue(self.reload(device))
                    self.assertEqual(applied, [1, 1])  # still dim
                device.restore_backlight_after_screensaver()
                self.assertEqual(applied[-1], 4)
                self.assertEqual((self.saved()["backlight"], self.saved()["night_backlight"]), (8, 4))

    def test_unknown_or_unseeded_profile(self):
        self.assertEqual(self.device(display_profile="dusk", night_backlight=2).lumination(), 8)
        self.assertEqual(self.device(display_profile="night").lumination(), 8)

    def test_a_backlight_only_device_is_not_offered_profiles(self):
        from menus.settings import basic_settings_menu, display_settings_menu
        device = self.device()
        names = ("brightness", "contrast", "saturation", "hue", "rgb")
        for supported in (None,) + names:
            for name in names:
                setattr(device, f"supports_{name}_calibration", lambda name=name: name == supported)
            menu = object.__new__(display_settings_menu.DisplaySettingsMenu)
            with self.subTest(supported=supported), \
                    mock.patch.object(display_settings_menu.Device, "get_device", return_value=device):
                self.assertEqual(basic_settings_menu.BasicSettingsMenu.has_display_settings(), supported is not None)
                self.assertEqual("Profile" in [e.get_primary_text() for e in menu.build_options_list()], supported is not None)

    def test_menu_starts_with_the_profile_and_cycles_it(self):
        from controller.controller_inputs import ControllerInput
        from menus.settings import display_settings_menu
        device = self.device()
        menu = object.__new__(display_settings_menu.DisplaySettingsMenu)
        with mock.patch.object(display_settings_menu.Device, "get_device", return_value=device), \
                mock.patch.object(device, "get_system_config", return_value=device.system_config, create=True):
            entry = menu.build_options_list()[0]
            self.assertEqual((entry.get_primary_text(), entry.get_value_text()), ("Profile", "<    Day    >"))
            for expected in ("warm", "night", "day"):
                menu.build_options_list()[0].get_value()(ControllerInput.DPAD_RIGHT)  # the menu rebuilds its rows after each press
                self.assertEqual(device.display_profile(), expected)
            menu.build_options_list()[0].get_value()(ControllerInput.DPAD_LEFT)
            self.assertEqual(menu.build_options_list()[0].get_value_text(), "<    Night    >")


class MainMenuDisplayProfileTest(unittest.TestCase):
    def rows(self, supported, simple_mode=False):
        from menus.settings import basic_settings_menu
        config = SimpleNamespace(simple_mode_enabled=lambda: simple_mode, get_theme=lambda: "SPRUCE")
        self.device = mock.MagicMock()
        self.device.supports_display_calibration.return_value = supported
        self.device.display_profile.return_value = "day"
        self.device.display_profiles.return_value = ["day", "warm", "night"]
        self.device.get_volume.return_value = 50
        self.device.get_system_config.return_value = config
        for patcher in (mock.patch.object(basic_settings_menu.Device, "get_device", return_value=self.device),
                        mock.patch.object(basic_settings_menu.BasicSettingsMenu, "has_network_settings", return_value=False),
                        mock.patch.object(basic_settings_menu, "DisplaySettingsMenu")):
            self.display_settings = patcher.start()
            self.addCleanup(patcher.stop)
        self.menu = object.__new__(basic_settings_menu.BasicSettingsMenu)
        self.menu.wifi_menu = self.menu.bt_menu = None
        with mock.patch.object(basic_settings_menu, "Theme"), mock.patch.object(basic_settings_menu, "CfwSystemConfig"):
            return self.menu.build_options_list()

    def test_row_sits_under_backlight(self):
        rows = self.rows(True)
        self.assertEqual([row.get_primary_text() for row in rows[1:3]], ["Backlight", "Display Profile"])
        self.assertEqual(rows[2].get_value_text(), "<    Day    >")
        self.assertIn(ControllerInput.X, [hint.button for hint in self.menu.get_bottom_bar_hints(rows[2])])
        rows[2].get_value()(ControllerInput.X)
        self.display_settings.return_value.show_menu.assert_called_once_with()
        self.device.set_display_profile.assert_not_called()
        rows[2].get_value()(ControllerInput.DPAD_RIGHT)
        self.device.set_display_profile.assert_called_once_with("warm")

    def test_a_picks_from_a_list(self):
        row = self.rows(True)[2]
        for picked, calls in ((None, []), (2, [mock.call("night")])):
            with mock.patch.object(self.menu, "get_selected_index", return_value=picked) as picker:
                row.get_value()(ControllerInput.A)
            self.assertEqual(picker.call_args.args[1], ["Day", "Warm", "Night"])
            self.assertEqual(self.device.set_display_profile.call_args_list, calls)

    def test_hidden_in_simple_mode(self):
        self.assertNotIn("Display Profile", [row.get_primary_text() for row in self.rows(True, simple_mode=True)])

    def test_hidden_with_only_a_backlight(self):
        self.assertNotIn("Display Profile", [row.get_primary_text() for row in self.rows(False)])


class MiyooMiniPresetTest(unittest.TestCase):
    def test_presets(self):
        cases = {
            "MIYOO_MINI_V1_V2_V3_VARIABLES": (640, 480, False, "reboot", None, OgMiniMethods, False, False),
            "MIYOO_MINI_V4_VARIABLES": (752, 560, False, "reboot", None, OgMiniMethods, False, False),
            "MIYOO_MINI_PLUS": (640, 480, True, "poweroff", "reboot", AxpTestMehthods, True, False),
            "MIYOO_MINI_FLIP_VARIABLES": (752, 560, True, "poweroff", "reboot", AxpTestMehthods, True, True),
        }
        for name, (width, height, wifi, poweroff, reboot, methods, volume, keymon) in cases.items():
            preset = getattr(presets.MiyooMiniModels, name)
            with self.subTest(preset=name):
                self.assertIsInstance(preset, presets.MiyooMiniSpecificModelVariables)
                self.assertEqual((preset.width, preset.height, preset.supports_wifi, preset.poweroff_cmd,
                                  preset.reboot_cmd, preset.supports_volume, preset.uses_keymon_volume),
                                 (width, height, wifi, poweroff, reboot, volume, keymon))
                self.assertIs(preset.get_charge_status, methods.get_charge_status)
                self.assertIs(preset.get_battery_percent, methods.get_battery_percent)


class DeviceFactoryTest(unittest.TestCase):
    # device name -> (module, class, constructor arguments after the device name, or None if it
    # takes only main_ui_mode / only the name)
    CASES = [
        ("MIYOO_FLIP", "devices.miyoo.flip.miyoo_flip", "MiyooFlip", "name+mode"),
        ("SPRUCE_MIYOO_FLIP", "devices.miyoo.flip.miyoo_flip", "MiyooFlip", "name+mode"),
        ("MIYOO_MINI", "devices.miyoo.mini.miyoo_mini_common", "MiyooMiniCommon", "MIYOO_MINI_V1_V2_V3_VARIABLES"),
        ("MIYOO_MINI_V4", "devices.miyoo.mini.miyoo_mini_common", "MiyooMiniCommon", "MIYOO_MINI_V4_VARIABLES"),
        ("MIYOO_MINI_PLUS", "devices.miyoo.mini.miyoo_mini_common", "MiyooMiniCommon", "MIYOO_MINI_PLUS"),
        ("MIYOO_MINI_FLIP", "devices.miyoo.mini.miyoo_mini_common", "MiyooMiniCommon", "MIYOO_MINI_FLIP_VARIABLES"),
        ("SPRIG_MIYOO_MINI", "devices.miyoo.mini.sprig_miyoo_mini_common", "SprigMiyooMiniCommon", "MIYOO_MINI_V1_V2_V3_VARIABLES"),
        ("SPRIG_MIYOO_MINI_V4", "devices.miyoo.mini.sprig_miyoo_mini_common", "SprigMiyooMiniCommon", "MIYOO_MINI_V4_VARIABLES"),
        ("SPRIG_MIYOO_MINI_PLUS", "devices.miyoo.mini.sprig_miyoo_mini_common", "SprigMiyooMiniCommon", "MIYOO_MINI_PLUS"),
        ("SPRIG_MIYOO_MINI_FLIP", "devices.miyoo.mini.sprig_miyoo_mini_common", "SprigMiyooMiniCommon", "MIYOO_MINI_FLIP_VARIABLES"),
        ("TRIMUI_BRICK", "devices.trimui.trim_ui_brick", "TrimUIBrick", "name+mode"),
        ("SPRUCE_TRIMUI_BRICK_PRO", "devices.trimui.trim_ui_brick_pro", "TrimUIBrickPro", "name+mode"),
        ("TRIMUI_SMART_PRO", "devices.trimui.trim_ui_smart_pro", "TrimUISmartPro", "name+mode"),
        ("TRIMUI_SMART_PRO_S", "devices.trimui.trim_ui_smart_pro_s", "TrimUISmartProS", "name+mode"),
        ("MIYOO_A30", "devices.miyoo.a30.miyoo_a30", "MiyooA30", "name+mode"),
        ("ANBERNIC_RGXX720480", "devices.anbernic.anbernic_xx_720_x_480", "Anbernic720x480", "mode"),
        ("ANBERNIC_RG28XX", "devices.anbernic.anbernic_rg28xx", "AnbernicRG28xx", "mode"),
        ("MINILOONG_POCKET1", "devices.darkmoss.miniloong_pocket1", "MiniloongPocket1", "name+mode"),
        ("ANBERNIC_RGCUBEXX", "devices.anbernic.anbernic_rgcubexx", "AnbernicRGCubeXX", "mode"),
        ("ANBERNIC_RGXX640480", "devices.anbernic.anbernic_xx_640_x_480", "Anbernic640x480", "mode"),
        ("ANBERNIC_MUOS", "devices.muos.muos_anbernic_rgxx", "MuosAnbernicRGXX", "name"),
        ("ROCKNIX_RGDS", "devices.rocknix.rocknix_rgds", "RocknixRgds", "name"),
        ("RG353M", "devices.darkmoss.rg353m", "Rg353m", "name"),
        ("E5PLUS", "devices.darkmoss.e5plus", "E5Plus", "name"),
        ("RGB30", "devices.darkmoss.rgb30", "Rgb30", "name"),
        ("RGB20SX", "devices.darkmoss.rgb20sx", "Rgb20sx", "name"),
        ("A10MINI", "devices.darkmoss.a10mini", "A10Mini", "name"),
        ("A10MINIV4", "devices.darkmoss.a10miniv4", "A10MiniV4", "name"),
        ("MAGICX_XU_MINI_M", "devices.darkmoss.xumini", "XuMiniM", "name"),
        ("MAGICX_XU10", "devices.darkmoss.xu10", "Xu10", "name"),
        ("G350", "devices.darkmoss.g350", "G350", "name"),
        ("POWKIDDY_V10", "devices.darkmoss.v10", "V10", "name"),
        ("ANBERNIC_RG351P", "devices.darkmoss.rg351p", "RG351P", "name"),
        ("AISLPC_POCKET_AIS", "devices.aislpc.pocket_ais", "PocketAIS", "name"),
        ("GKD_PIXEL2_DARKMOSS", "devices.darkmoss.pixel2", "Pixel2DarkMoss", "name"),
        ("GKD_PIXEL2", "devices.gkd.gkd_pixel2", "GKDPixel2", "name+mode"),
        ("ENV_VAR", "devices.env.env_var_device", "EnvVarDevice", "mode"),
        ("DESKTOP", "devices.desktop.desktop_device", "DesktopDevice", "mode"),
    ]

    def initialize(self, name, mode=True):
        device_factory.DeviceFactory().initialize_device(name, mode)

    def test_the_alias_outside_apps_import_still_works(self):
        # App/AccentColor and App/Netplay call devices.device_factory.initialize_device.
        self.assertEqual(device_factory.initialize_device.__func__, device_factory.DeviceFactory.initialize_device)

    def test_each_device_name_builds_its_class(self):
        import importlib
        from devices.device import Device
        saved = Device._impl
        self.addCleanup(Device.init, saved)
        for name, module_name, class_name, arguments in self.CASES:
            with self.subTest(device=name):
                module = importlib.import_module(module_name)
                with mock.patch.object(module, class_name) as device_class:
                    self.initialize(name, False)
                self.assertIs(Device.get_device(), device_class.return_value)
                args = device_class.call_args[0]
                if arguments == "name+mode":
                    self.assertEqual(args, (name, False))
                elif arguments == "mode":
                    self.assertEqual(args, (False,))
                elif arguments == "name":
                    self.assertEqual(args, (name,))
                else:
                    self.assertEqual(args, (name, False, getattr(presets.MiyooMiniModels, arguments)))

    def test_unknown_device(self):
        with self.assertRaises(RuntimeError):
            self.initialize("TOASTER", True)


class DesktopControllerTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(DesktopControllerInterface, "init_controller", lambda self: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_tables(self):
        module = desktop_controller_interface.DesktopControllerInterface
        self.assertEqual(module.KEYBOARD[sdl2.SDL_SCANCODE_X], ControllerInput.A)
        self.assertEqual(module.GAMEPAD[sdl2.SDL_CONTROLLER_BUTTON_B], ControllerInput.A)
        self.assertEqual((module.QUIT_KEY, module.SCREENSHOT_KEY), (sdl2.SDL_SCANCODE_ESCAPE, sdl2.SDL_SCANCODE_F8))
        self.assertEqual(module.WAIT_TICK_MS, 83)
        self.assertEqual(module._INPUT_EVENTS, (sdl2.SDL_KEYDOWN, sdl2.SDL_KEYUP, sdl2.SDL_CONTROLLERBUTTONDOWN))

    @staticmethod
    def key_event(scancode, repeat=0):
        event = sdl2.SDL_Event()
        event.type = sdl2.SDL_KEYDOWN
        event.key.repeat = repeat
        event.key.keysym.scancode = scancode
        return event

    def test_translate(self):
        shots = []
        interface = DesktopControllerInterface(on_capture=shots.append)
        self.assertEqual(interface._translate(self.key_event(sdl2.SDL_SCANCODE_Z)), ControllerInput.B)
        self.assertIsNone(interface._translate(self.key_event(sdl2.SDL_SCANCODE_Z, repeat=1)))
        self.assertIsNone(interface._translate(self.key_event(sdl2.SDL_SCANCODE_F8)))
        self.assertEqual(len(shots), 1)
        with self.assertRaises(DesktopQuit):
            interface._translate(self.key_event(sdl2.SDL_SCANCODE_ESCAPE))
        quit_event = sdl2.SDL_Event()
        quit_event.type = sdl2.SDL_QUIT
        with self.assertRaises(DesktopQuit):
            interface._translate(quit_event)

    def test_script_steps(self):
        shots, progress = [], []
        interface = DesktopControllerInterface(script=[Capture("a"), Press("B"), Wait(2)], on_capture=shots.append,
                                               exit_when_script_ends=True, on_script_progress=progress.append)
        with mock.patch("controller.controller.Controller.request_redraw"), mock.patch("time.sleep"):
            self.assertEqual(interface._next_scripted(0), ControllerInput.B)
            self.assertIsNone(interface._next_scripted(0))
            self.assertIsNone(interface._next_scripted(0))
            with self.assertRaises(ScriptFinished):
                interface._next_scripted(0)
        self.assertEqual(shots, ["a"])
        self.assertEqual(progress[0], [Press("B"), Wait(2)])
        self.assertEqual(progress[2], [Wait(1)])


class DesktopCaptureTest(unittest.TestCase):
    def test_needs_the_display(self):
        from display.display import Display
        with mock.patch.object(Display, "renderer", None), self.assertRaises(desktop_capture.CaptureError):
            desktop_capture.DesktopCapture().capture_frame(str(TestSupport.temp_dir(self) / "x.png"))

    def test_captures_the_render_target(self):
        from display.display import Display
        sdl2.SDL_Init(sdl2.SDL_INIT_VIDEO)
        self.addCleanup(sdl2.SDL_Quit)
        window = sdl2.SDL_CreateWindow(b"t", 0, 0, 32, 24, sdl2.SDL_WINDOW_HIDDEN)
        renderer = sdl2.SDL_CreateRenderer(window, -1, sdl2.SDL_RENDERER_SOFTWARE)
        self.addCleanup(sdl2.SDL_DestroyWindow, window)
        self.addCleanup(sdl2.SDL_DestroyRenderer, renderer)
        self.assertEqual(desktop_capture.DesktopCapture()._target_size(renderer), (32, 24))
        path = TestSupport.temp_dir(self) / "shots" / "frame.png"
        with mock.patch.object(Display, "renderer", SimpleNamespace(sdlrenderer=renderer)):
            desktop_capture.DesktopCapture().capture_frame(str(path))
        self.assertEqual(path.read_bytes()[:4], b"\x89PNG")


class KeyWatcherPollTest(unittest.TestCase):
    """What the volume and power key thread passes on to Controller."""

    def passed_on(self, *events):
        """The (button, down) pairs passed on for these (time, key code, is down) events."""
        class Enough(Exception):
            pass

        events, now, passed = list(events), [0.0], []

        def read():
            if not events:
                raise Enough()
            now[0], code, down = events.pop(0)
            return code, down

        watcher = object.__new__(KeyWatcher)
        watcher.fd, watcher.read_keyboard_input = 5, read
        TestSupport.use_device(self, SimpleNamespace(map_key=lambda code: {115: "VOLUME_UP", 116: "POWER"}.get(code)))
        with mock.patch.object(key_watcher.time, "time", lambda: now[0]), self.assertRaises(Enough), \
                mock.patch("controller.controller.Controller.non_sdl_input_event", lambda button, down: passed.append((button, down))):
            watcher.poll_keyboard()
        return passed

    def test_presses_and_releases(self):
        self.assertEqual(self.passed_on((1, 116, True), (1.5, None, None), (2, 116, False)), [("POWER", True), ("POWER", False)])

    def test_repeats_are_limited_to_ten_a_second(self):
        presses = [(1 + step / 100, 115, True) for step in range(50)]
        self.assertLessEqual(len(self.passed_on(*presses)), 5)

    def test_a_quick_tap_is_let_go_again(self):
        # Controller acts on a short press of the power key when it is let go. A release that is
        # dropped also makes the next tap look like a press held since this one.
        self.assertEqual(self.passed_on((1, 116, True), (1.08, 116, False)), [("POWER", True), ("POWER", False)])

    def test_a_release_with_no_press_is_not_passed_on(self):
        # The press was before PyUI started. Controller has no time to count its length from.
        self.assertEqual(self.passed_on((1, 116, False), (2, 116, True), (3, 116, False)), [("POWER", True), ("POWER", False)])


class MuosPollerTest(unittest.TestCase):
    def test_it_checks_every_second(self):
        from devices.muos import anbernic_poller
        poller = anbernic_poller.AnbernicPoller(mock.Mock())
        self.assertIsNone(poller.headphone_status)
        poller.check_audio, poller.check_lid = mock.Mock(), mock.Mock()
        with mock.patch.object(anbernic_poller.time, "sleep", side_effect=[None, KeyboardInterrupt()]) as sleep, self.assertRaises(KeyboardInterrupt):
            poller.continuously_monitor()
        self.assertEqual((poller.check_audio.call_count, poller.check_lid.call_count, sleep.call_args[0]), (2, 2, (1,)))


if __name__ == "__main__":
    unittest.main()
