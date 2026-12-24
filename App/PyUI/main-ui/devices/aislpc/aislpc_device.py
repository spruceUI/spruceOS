import os
import re
import subprocess
from pathlib import Path

from apps.miyoo.miyoo_app_finder import MiyooAppFinder
from audio.audio_player_delegate_sdl2 import AudioPlayerDelegateSdl2
from controller.controller_inputs import ControllerInput
from controller.key_state import KeyState
from controller.key_watcher_controller import HorizontalStickAxis, KeyWatcherController, VerticalStickAxis
from controller.key_watcher_controller_dataclasses import InputResult, KeyEvent
from devices.charge.charge_status import ChargeStatus
from devices.device_common import DeviceCommon
from devices.miyoo.miyoo_games_file_parser import MiyooGamesFileParser
from devices.miyoo_trim_common import MiyooTrimCommon
from display.display import Display
from games.utils.game_entry import GameEntry
from menus.games.utils.rom_info import RomInfo
from menus.settings.button_remapper import ButtonRemapper
from utils.throttle import Throttle
from utils.logger import PyUiLogger
from utils.py_ui_config import PyUiConfig


class AislpcHardware:
    """What AisOS's kernel and tools report about the panel, pad and battery."""

    def has_key(self, event_dir, code):
        try:
            words = (event_dir / "device" / "capabilities" / "key").read_text().split()
        except OSError:
            return False
        bits = 0
        for word in words:
            bits = (bits << 64) | int(word, 16)
        return bool(bits >> code & 1)

    def find_pad(self, pad_names):
        """The first event node named in pad_names, else the first with axes and BTN_SOUTH."""
        events = sorted(Path("/sys/class/input").glob("event*"), key=lambda p: int(p.name[5:]))
        names = {}
        for event_dir in events:
            try:
                names[event_dir.name] = (event_dir / "device" / "name").read_text().strip()
            except OSError:
                pass
        for wanted in pad_names:
            for event, name in names.items():
                if name == wanted:
                    return f"/dev/input/{event}"
        for event_dir in events:
            try:
                has_axes = (event_dir / "device" / "capabilities" / "abs").read_text().strip() != "0"
            except OSError:
                continue
            if has_axes and self.has_key(event_dir, AislpcDevice.BTN_SOUTH):
                return f"/dev/input/{event_dir.name}"
        return None

    def panel_mode(self):
        """(width, height) of the first connected connector that is not HDMI, else 640x480."""
        for connector in sorted(Path("/sys/class/drm").glob("card*-*")):
            if "HDMI" in connector.name or "Writeback" in connector.name:
                continue
            try:
                if (connector / "status").read_text().strip() != "connected":
                    continue
                mode = (connector / "modes").read_text().split()[0]
                width, height = mode.split("x", 1)
                return int(width), int("".join(c for c in height if c.isdigit()))
            except (OSError, ValueError, IndexError):
                continue
        return 640, 480

    def battery_dir(self):
        for supply in sorted(Path("/sys/class/power_supply").glob("*")):
            try:
                if (supply / "type").read_text().strip() == "Battery":
                    return supply
            except OSError:
                continue
        return Path("/sys/class/power_supply/battery")

    def read_panel(self):
        """(connector id, colour properties) of the panel's connector from AisOS's modetest, or
        (None, empty set) when there is no modetest or the panel exposes none of them."""
        try:
            out = subprocess.run([AislpcDevice.MODETEST, "-c"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return None, frozenset()
        connector, props = None, set()
        for line in out.splitlines():
            head = re.match(r"^(\d+)\t\d+\t(\S+)\s+(\S+)", line)
            if head:
                if connector and props:
                    break
                name = head.group(3)
                panel = head.group(2) == "connected" and "HDMI" not in name and "Writeback" not in name
                connector, props = (head.group(1) if panel else None), set()
                continue
            prop = re.match(r"^\t\d+ (\S+):$", line)
            if connector and prop and prop.group(1) in AislpcDevice.PANEL_PROPERTIES:
                props.add(prop.group(1))
        if not connector or not props:
            return None, frozenset()
        return connector, frozenset(props)


class AislpcPanelCalibration:
    """Display Settings brightness/contrast/saturation/hue, offered where the panel's DRM connector exposes
    the property. PyUI stores 0-20; the Rockchip BSP properties run 0-100 with 50 neutral, hence the x5."""

    PANEL_SCALE = 5
    _panel = None

    def __init__(self, system_config):
        self.system_config = system_config

    def _panel_info(self):
        if AislpcPanelCalibration._panel is None:
            AislpcPanelCalibration._panel = AislpcHardware().read_panel()
        return AislpcPanelCalibration._panel

    def supports(self, name):
        return name in self._panel_info()[1]

    def apply(self, name):
        connector, props = self._panel_info()
        if name not in props:
            return
        value = getattr(self.system_config, name) * self.PANEL_SCALE
        try:
            subprocess.run([AislpcDevice.MODETEST, "-w", f"{connector}:{name}:{value}"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        except (OSError, subprocess.SubprocessError) as e:
            PyUiLogger.get_logger().error(f"AISLPC: setting panel {name} failed: {e}")

    def apply_all(self):
        for name in AislpcDevice.PANEL_PROPERTIES:
            self.apply(name)


class TriggerAxis:
    """An analog trigger as a button: PRESS once it is pulled to the threshold, RELEASE once it falls to half
    of it, so a trigger held near the threshold does not flutter."""

    def __init__(self, control, threshold):
        self.control = control
        self.threshold = threshold
        self.pressed = False

    def get_mapped_events(self, value):
        if value >= self.threshold and not self.pressed:
            self.pressed = True
            return [InputResult(self.control, KeyState.PRESS)]
        if value <= self.threshold // 2 and self.pressed:
            self.pressed = False
            return [InputResult(self.control, KeyState.RELEASE)]
        return None


class AislpcKeyMappingProvider:
    """Buttons from a plain dict, plus both analog sticks as d-pad input and any analog triggers as L2/R2."""

    ABS_X = 0
    ABS_Y = 1
    ABS_RX = 3
    ABS_RY = 4
    EV_ABS = 3

    def __init__(self, key_mappings, deadzone, trigger_axes):
        self.key_mappings = key_mappings
        self.deadzone = deadzone
        self.trigger_axes = {code: TriggerAxis(control, threshold)
                             for code, (control, threshold) in trigger_axes.items()}
        self.stick_axes = {
            self.ABS_X: HorizontalStickAxis(ControllerInput.LEFT_STICK_LEFT, ControllerInput.LEFT_STICK_RIGHT),
            self.ABS_Y: VerticalStickAxis(ControllerInput.LEFT_STICK_UP, ControllerInput.LEFT_STICK_DOWN),
            self.ABS_RX: HorizontalStickAxis(ControllerInput.RIGHT_STICK_LEFT, ControllerInput.RIGHT_STICK_RIGHT),
            self.ABS_RY: VerticalStickAxis(ControllerInput.RIGHT_STICK_UP, ControllerInput.RIGHT_STICK_DOWN),
        }

    def get_mapped_events(self, key_event):
        if key_event.event_type != self.EV_ABS:
            return self.key_mappings.get(key_event)
        trigger = self.trigger_axes.get(key_event.code)
        if trigger is not None:
            return trigger.get_mapped_events(key_event.value)
        axis = self.stick_axes.get(key_event.code)
        if axis is None:
            return None
        return axis.get_mapped_events(key_event.value, self.deadzone)


class AislpcDevice(DeviceCommon):
    """Base for AISLPC handhelds on their stock AisOS (a ROCKNIX fork), where spruce runs in a chroot off the
    card. The shell owns volume and backlight (the py-ui-config scripts); the panel mode, pad node and battery
    are read off the unit."""

    SYSTEM_JSON_NAME = None
    DEFAULT_JSON_DIR = Path(__file__).resolve().parent / "json"
    # The evdev names tried for the pad, in order (PAD_NAME_CANDIDATES in the platform cfg).
    PAD_NAMES = ()
    SELECT_KEY = 314
    START_KEY = 315
    MENU_KEY = None
    L2_KEY = 312
    R2_KEY = 313
    # Analog triggers: abs code -> (ControllerInput, value that counts as pressed). A board that sets these
    # clears L2_KEY/R2_KEY, or one pull would press twice.
    TRIGGER_AXES = {}
    # Keys beyond the standard pad: key code -> ControllerInput.
    EXTRA_KEYS = {}
    STICK_DEADZONE = 900

    def __init__(self, device_name):
        self.device_name = device_name
        self._width, self._height = AislpcHardware().panel_mode()
        self._battery = AislpcHardware().battery_dir()
        self.audio_player = AudioPlayerDelegateSdl2()
        self.system_json = os.path.join(self.get_saves_dir(), self.SYSTEM_JSON_NAME)
        self._load_system_config(self.system_json, self.DEFAULT_JSON_DIR / self.SYSTEM_JSON_NAME)
        self.panel_calibration = AislpcPanelCalibration(self.system_config)
        self.button_remapper = ButtonRemapper(self.system_config)
        self.game_utils = self.create_game_system_utils()
        self.miyoo_games_file_parser = MiyooGamesFileParser()
        DeviceCommon.__init__(self)
        self._start_volume_watcher()

    def wants_gles_context(self):
        # The Mali blob offers no desktop GL config.
        return True

    # The shell owns the volume keys; PyUI reflects the config it writes.
    def _start_volume_watcher(self):
        from devices.utils.file_watcher import FileWatcher
        self.config_watcher_thread, self.config_watcher_thread_stop_event = FileWatcher().start_file_watcher(
            self.system_json, self.on_system_config_changed,
            interval=0.2, repeat_trigger_for_mtime_granularity_issues=True)

    def on_system_config_changed(self):
        old_volume = self.system_config.get_volume()
        self.system_config.reload_config()
        new_volume = self.system_config.get_volume()
        if old_volume != new_volume:
            Display.volume_changed(new_volume)

    def _run_setting_cmd(self, cmd, level, what):
        if not cmd or not os.path.exists(cmd):
            return
        try:
            subprocess.run([cmd, str(level)],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=10, check=False)
        except Exception as e:
            PyUiLogger.get_logger().error(f"{self.device_name}: {what} command failed: {e}")

    def _set_volume(self, volume):
        # volumeCmd takes the 0-20 level PyUI has saved.
        self._run_setting_cmd(PyUiConfig.get_volume_cmd(), max(0, min(20, int(volume) // 5)), "volume")
        return volume

    def _set_lumination_to_config(self):
        # Panel only: PyUI saves the level itself, and the screensaver dim must not be saved.
        level = max(0, min(10, int(self.system_config.backlight)))
        self._run_setting_cmd(PyUiConfig.get_backlight_cmd(), level, "backlight")

    def _resolve_joypad(self):
        node = os.environ.get("EVENT_PATH_READ_INPUTS_SPRUCE")
        if not node or not os.path.exists(node):
            node = AislpcHardware().find_pad(self.PAD_NAMES)
        if node:
            PyUiLogger.get_logger().info(f"{self.device_name}: joypad at {node}")
        else:
            PyUiLogger.get_logger().error(f"{self.device_name}: no joypad found, controls will not respond")
            node = "/dev/input/event0"
        return node

    def _button_mappings(self):
        key_mappings = {}

        def bind(code, control):
            key_mappings[KeyEvent(1, code, 1)] = [InputResult(control, KeyState.PRESS)]
            key_mappings[KeyEvent(1, code, 0)] = [InputResult(control, KeyState.RELEASE)]

        bind(305, ControllerInput.A)          # BTN_EAST
        bind(304, ControllerInput.B)          # BTN_SOUTH
        bind(307, ControllerInput.X)          # BTN_NORTH
        bind(308, ControllerInput.Y)          # BTN_WEST

        bind(310, ControllerInput.L1)
        bind(311, ControllerInput.R1)
        if self.L2_KEY is not None:
            bind(self.L2_KEY, ControllerInput.L2)
        if self.R2_KEY is not None:
            bind(self.R2_KEY, ControllerInput.R2)
        bind(317, ControllerInput.L3)
        bind(318, ControllerInput.R3)

        bind(self.START_KEY, ControllerInput.START)
        bind(self.SELECT_KEY, ControllerInput.SELECT)
        if self.MENU_KEY is not None:
            bind(self.MENU_KEY, ControllerInput.MENU)

        for code, control in self.EXTRA_KEYS.items():
            bind(code, control)

        bind(544, ControllerInput.DPAD_UP)
        bind(545, ControllerInput.DPAD_DOWN)
        bind(546, ControllerInput.DPAD_LEFT)
        bind(547, ControllerInput.DPAD_RIGHT)

        return key_mappings

    def get_controller_interface(self):
        return KeyWatcherController(
            # Signed: the default unsigned format reads negative axis values as huge positives.
            event_format="llHHi",
            event_path=self._resolve_joypad(),
            mapping_provider=AislpcKeyMappingProvider(self._button_mappings(), self.STICK_DEADZONE, self.TRIGGER_AXES),
        )

    def run_game(self, rom_info: RomInfo) -> subprocess.Popen:
        return MiyooTrimCommon.run_game(self, rom_info)

    def run_app(self, folder, launch):
        return MiyooTrimCommon.run_app(self, folder, launch)

    def run_cmd(self, args, dir = None, is_power_cmd = False):
        PyUiLogger.get_logger().debug(f"About to launch app {args} from dir {dir}")
        subprocess.run(args, cwd = dir)

    def supports_wifi(self):
        return True

    def is_wifi_enabled(self):
        return self.system_config.is_wifi_enabled()

    def get_device_name(self):
        return self.device_name

    def get_device_names(self):
        return [self.device_name, "AISLPC"]

    def screen_width(self):
        return self._width

    def screen_height(self):
        return self._height

    def screen_rotation(self):
        return 0

    def output_screen_width(self):
        return self.screen_width()

    def output_screen_height(self):
        return self.screen_height()

    def get_scale_factor(self):
        return 1

    def should_scale_screen(self):
        return False

    def is_hdmi_connected(self):
        return False

    @Throttle.limit_refresh(15)
    def get_battery_percent(self):
        try:
            return int((self._battery / "capacity").read_text().strip())
        except (OSError, ValueError):
            return 0

    @Throttle.limit_refresh(5)
    def get_charge_status(self):
        try:
            status = (self._battery / "status").read_text().strip()
        except OSError:
            return ChargeStatus.DISCONNECTED
        return ChargeStatus.CHARGING if status == "Charging" else ChargeStatus.DISCONNECTED

    def sleep(self):
        pass

    def get_fw_version(self):
        values = {}
        try:
            with open("/etc/os-release") as f:
                for line in f:
                    if "=" in line:
                        key, value = line.rstrip("\n").split("=", 1)
                        values[key] = value.strip('"')
        except OSError:
            return "Unknown"
        version = values.get("OS_VERSION", "")
        return f"AisOS {version}".strip()

    # Through systemd so the card is unmounted cleanly.
    def power_off_cmd(self):
        return "systemctl poweroff"

    def reboot_cmd(self):
        return "systemctl reboot"

    def _set_brightness_to_config(self):
        self.panel_calibration.apply("brightness")

    def _set_contrast_to_config(self):
        self.panel_calibration.apply("contrast")

    def _set_saturation_to_config(self):
        self.panel_calibration.apply("saturation")

    def _set_hue_to_config(self):
        self.panel_calibration.apply("hue")

    def supports_brightness_calibration(self):
        return self.panel_calibration.supports("brightness")

    def supports_contrast_calibration(self):
        return self.panel_calibration.supports("contrast")

    def supports_saturation_calibration(self):
        return self.panel_calibration.supports("saturation")

    def supports_hue_calibration(self):
        return self.panel_calibration.supports("hue")

    def startup_init(self, include_wifi=True):
        self.panel_calibration.apply_all()

    def get_volume(self):
        return self.system_config.get_volume()

    def map_digital_input(self, sdl_input):
        return None

    def map_analog_input(self, sdl_axis, sdl_value):
        return None

    def prompt_power_down(self):
        DeviceCommon.prompt_power_down(self)

    def change_volume(self, amount):
        self.system_config.reload_config()
        volume = max(0, min(100, self.get_volume() + amount))
        self._set_volume(volume)
        self.system_config.set_volume(volume)
        self.system_config.save_config()
        Display.volume_changed(self.get_volume())

    def volume_up(self):
        self.change_volume(+5)

    def volume_down(self):
        self.change_volume(-5)

    def special_input(self, controller_input, length_in_seconds):
        if(PyUiConfig.enable_button_watchers()):
            if(ControllerInput.POWER_BUTTON == controller_input):
                if(length_in_seconds < 1):
                    self.sleep()
                else:
                    self.prompt_power_down()
            elif(ControllerInput.VOLUME_UP == controller_input):
                self.change_volume(5)
            elif(ControllerInput.VOLUME_DOWN == controller_input):
                self.change_volume(-5)

    def get_app_finder(self):
        return MiyooAppFinder(self.get_app_dir())

    def parse_favorites(self) -> list[GameEntry]:
        return self.miyoo_games_file_parser.parse_favorites()

    def parse_recents(self) -> list[GameEntry]:
        return self.miyoo_games_file_parser.parse_recents()

    def perform_startup_tasks(self):
        pass

    def get_audio_system(self):
        return self.audio_player

    def get_favorites_path(self):
        return "/mnt/SDCARD/Saves/pyui-favorites.json"

    def get_recents_path(self):
        return "/mnt/SDCARD/Saves/pyui-recents.json"

    def get_apps_config_path(self):
        return "/mnt/SDCARD/Saves/pyui-apps.json"

    def get_collections_path(self):
        return "/mnt/SDCARD/Collections/"

    def launch_stock_os_menu(self):
        os._exit(0)

    def get_state_path(self):
        return "/mnt/SDCARD/pyui/config/pyui-state.json"

    def calibrate_sticks(self):
        pass

    def supports_analog_calibration(self):
        return False

    def supports_image_resizing(self):
        return True

    def remap_buttons(self):
        self.button_remapper.remap_buttons()

    def get_roms_dir(self):
        return "/mnt/SDCARD/Roms/"

    def get_game_system_utils(self):
        return self.game_utils

    def get_extra_settings_options(self):
        return []

    def take_snapshot(self, path):
        return None

    def get_save_state_image(self, rom_info: RomInfo):
        return self.get_game_system_utils().get_save_state_image(rom_info)

    def keep_running_on_error(self):
        return False

    def perform_sdcard_ro_check(self):
        PyUiLogger.get_logger().info(f"{self.device_name}: not checking read-only SD card status.")

    MODETEST = "modetest"

    PANEL_PROPERTIES = ("brightness", "contrast", "saturation", "hue")

    BTN_SOUTH = 304
