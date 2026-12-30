

import fcntl
import shlex
import subprocess
import json
import os
from pathlib import Path
import threading

from audio.audio_player_delegate_sdl2 import AudioPlayerDelegateSdl2
from audio.audio_player_none import AudioPlayerNone
from audio.audio_player_oss import AudioPlayerOss
from controller.controller_inputs import ControllerInput
from controller.key_state import KeyState
from controller.key_watcher import KeyWatcher
from controller.key_watcher_controller import AxisKeyMappingProvider, DictKeyMappingProvider, HorizontalStickAxis, KeyWatcherController, VerticalStickAxis
from controller.key_watcher_controller_dataclasses import InputResult, KeyEvent
from controller.named_pad import NamedPad, NamedPadKeyWatcher, PadStickRanges, RangedAxisKeyMappingProvider
from controller.trigger_axes import TriggerAxis, TriggerAxisProvider
from devices.charge.charge_status import ChargeStatus
from devices.device_common import DeviceCommon
from devices.env.firmware_volume import FirmwareVolume
from devices.env.menu_button_providers import MenuButtonChoiceProvider, MenuChordProvider
from devices.gkd.usb_wifi_menu import USBWifiMenu
from devices.miyoo.mini.mi_disp_panel import MiDispPanel
from devices.miyoo.mini.shared_memory_level import SharedMemoryLevel
from devices.miyoo.mini.stock_settings import StockSettings
from devices.utils.file_watcher import FileWatcher
from devices.utils.process_runner import ProcessRunner
from devices.utils.process_wait import ProcessWait
from menus.games.utils.rom_info import RomInfo
from menus.language.language import Language
from menus.settings.button_remapper import ButtonRemapper
from utils.throttle import Throttle
from utils.ffmpeg_image_utils import FfmpegImageUtils
from utils.logger import PyUiLogger
from games.utils.game_entry import GameEntry


class EnvVarDevice(DeviceCommon):
    def __init__(self, main_ui_mode):
        missing = [name for name in EnvVarDevice.REQUIRED_ENV_VARS if not os.environ.get(name)]
        if missing:
            raise RuntimeError(f"EnvVarDevice needs these environment variables: {', '.join(missing)}")

        self._drop_launch_only_variables()
        self._wait_for_display()

        audio_player_env_var = os.environ.get("AUDIO_PLAYER", "")

        if audio_player_env_var == "SDL2":
            self.audio_player = AudioPlayerDelegateSdl2()
        elif audio_player_env_var == "OSS":
            self.audio_player = AudioPlayerOss()
        else:
            self.audio_player = AudioPlayerNone()

        default_cfg_path = Path(os.environ["DEFAULT_CFG_PATH"])
        system_cfg_path = os.environ["SYSTEM_CFG_PATH"]
        legacy_cfg_path = os.environ.get("LEGACY_CFG_PATH")
        if legacy_cfg_path and not self._is_usable_config(system_cfg_path) and self._is_usable_config(legacy_cfg_path):
            default_cfg_path = Path(legacy_cfg_path)

        self._load_system_config(system_cfg_path, default_cfg_path)
        self.battery_percent = 0
        self.panel = MiDispPanel() if os.environ.get("PANEL_COLORS") == "MI_DISP" else None
        stock_settings_path = os.environ.get("STOCK_SETTINGS_PATH")
        self.stock_settings = StockSettings(stock_settings_path) if stock_settings_path else None
        self.firmware_volume = self._create_firmware_volume()
        self.status_errors_logged = set()

        # The watched key codes, read from the environment once.
        self.watched_key_codes = {}
        self.unrecognized_key_codes = set()
        for name, controller_input in (("VOLUME_DOWN_KEYCODE", ControllerInput.VOLUME_DOWN),
                                       ("VOLUME_UP_KEYCODE", ControllerInput.VOLUME_UP),
                                       ("POWER_BUTTON_KEYCODE", ControllerInput.POWER_BUTTON)):
            if os.environ.get(name):
                self.watched_key_codes[int(os.environ[name])] = controller_input

        # A watcher per path variable that is set; an unset one means no watcher.
        self.volume_key_watcher = self._start_key_watcher("VOL_KEY_WATCHER_PATH", add_to_controller=True)
        # One watcher sees every key of its node: a second would report each press twice.
        self.power_key_watcher = None
        if self.volume_key_watcher is None or os.environ.get("POWER_KEY_WATCHER_PATH") != os.environ["VOL_KEY_WATCHER_PATH"]:
            self.power_key_watcher = self._start_key_watcher("POWER_KEY_WATCHER_PATH", add_to_controller=False)
        self.controller_watcher = self._start_key_watcher("CONTROLLER_KEY_WATCHER_PATH", add_to_controller=True)

        self.button_remapper = ButtonRemapper(self.system_config)


        self.rom_setup = os.environ["ROM_SETUP"]

        if "MIYOO" == self.rom_setup: 
            from devices.miyoo.miyoo_games_file_parser import MiyooGamesFileParser
            from devices.miyoo_trim_rom_app_setup import MiyooTrimRomAppSetup
            self.games_file_parser = MiyooGamesFileParser()   
            self.game_utils = self.create_game_system_utils()
            self.rom_app_setup = MiyooTrimRomAppSetup()
        else:
            raise ValueError(f"Unsupported ROM setup: {self.rom_setup}")
            
        if(main_ui_mode):
            self._save_levels_as_numbers()
            # Done to try to account for external systems editting the config file
            self.config_watcher_thread, self.config_watcher_thread_stop_event = FileWatcher().start_file_watcher(
                system_cfg_path, self.on_system_config_changed, interval=0.2, repeat_trigger_for_mtime_granularity_issues=True)
            if os.environ.get("SPEAKER_AMP_CMD"):
                threading.Thread(target=self.sync_speaker_amp, daemon=True).start()
            if self.firmware_volume is not None:
                self.firmware_volume.watch()
            if self.firmware_volume is not None or self.panel is not None:
                threading.Thread(target=self._show_firmware_state, daemon=True).start()

        super().__init__()

        if(main_ui_mode and self.supports_touch()):
            self._start_touch_watcher()

    @staticmethod
    def _is_usable_config(path):
        # Same test ConfigCopier.ensure_config applies before deciding a config
        # needs seeding, so the two agree about what counts as "already there".
        try:
            path = Path(path)
            return path.exists() and path.stat().st_size > 0
        except OSError:
            return False

    # Variables the launcher sets for PyUI alone, not for what PyUI starts: those UNSET_FOR_CHILDREN
    # names (a preloaded library has been loaded by now), and WAIT_FOR_PID, a process of the
    # launcher's that has to be gone before PyUI touches the display.
    def _drop_launch_only_variables(self):
        for name in os.environ.get("UNSET_FOR_CHILDREN", "").split():
            os.environ.pop(name, None)
        ProcessWait(os.environ.pop("WAIT_FOR_PID", ""), "the launcher's process").wait(EnvVarDevice.WAIT_FOR_PID_TIMEOUT_S)

    WAIT_FOR_PID_TIMEOUT_S = 15

    # STOCK_SETTINGS_PATH: the firmware's key daemon owns the volume. VOLUME_LEVEL_SHM ("key:index")
    # is where it keeps the level when that is not the settings file.
    def _create_firmware_volume(self):
        if self.stock_settings is None:
            return None
        shared_level = None
        if os.environ.get("VOLUME_LEVEL_SHM"):
            key, index = os.environ["VOLUME_LEVEL_SHM"].split(":")
            shared_level = SharedMemoryLevel(int(key, 0), int(index))
        return FirmwareVolume(self.stock_settings, shared_level)

    # The one display setting PyUI applies at launch: the panel takes its colours only from a
    # process that has the display up, so no boot script can.
    def _show_firmware_state(self):
        if self.firmware_volume is not None:
            self.firmware_volume.refresh()
        if self.panel is not None:
            self.panel.apply(self.system_config)

    # Whatever sets up the display at boot can hold DISPLAY_LOCK_PATH's flock while it does.
    # Returns at once when nothing holds it, or there is no such file.
    def _wait_for_display(self):
        path = os.environ.get("DISPLAY_LOCK_PATH")
        if not path:
            return
        try:
            fd = os.open(path, os.O_RDONLY)
        except FileNotFoundError:
            return
        try:
            fcntl.flock(fd, fcntl.LOCK_SH)
        finally:
            os.close(fd)

    def _start_touch_watcher(self):
        path = os.environ.get("TOUCH_EVENT_PATH")
        if not path:
            PyUiLogger.get_logger().warning("No touchscreen event path configured; touch off")
            return
        if not os.path.exists(path):
            PyUiLogger.get_logger().warning(f"No touchscreen node at {path}; touch off")
            return
        from controller.touch_watcher import TouchWatcher
        self.touch_watcher = TouchWatcher(path, self)
        threading.Thread(target=self.touch_watcher.poll, daemon=True).start()

    def _start_key_watcher(self, path_var, add_to_controller):
        path = os.environ.get(path_var)
        if not path:
            return None
        from controller.controller import Controller
        watcher = KeyWatcher(path)
        # The node would not open (KeyWatcher logs why), so no thread polls it.
        if watcher.fd is None:
            return None
        if add_to_controller:
            Controller.add_button_watcher(watcher.poll_keyboard)
        threading.Thread(target=watcher.poll_keyboard, daemon=True).start()
        return watcher

    # A *_CMD is split like a shell command line, so one script can serve several settings.
    def _cmd(self, cmd_var):
        cmd = os.environ.get(cmd_var)
        return shlex.split(cmd) if cmd else None

    def _run_setting_cmd(self, cmd_var, *args):
        cmd = self._cmd(cmd_var)
        if not cmd:
            return
        try:
            subprocess.run(cmd + [str(arg) for arg in args],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=10, check=False)
        except Exception as e:
            PyUiLogger.get_logger().error(f"{cmd_var} failed: {e}")

    # A status comes from the file named in path_var when it is set, else from cmd_var's output.
    def _read_status(self, path_var, cmd_var):
        path = os.environ.get(path_var)
        if path:
            return Path(path).read_text().strip()
        cmd = self._cmd(cmd_var)
        if not cmd:
            return None
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              text=True, timeout=5, check=False).stdout.strip()

    # Each kind of status failure is logged once.
    def _log_status_error(self, status, error):
        if status not in self.status_errors_logged:
            self.status_errors_logged.add(status)
            PyUiLogger.get_logger().warning(f"Could not read {status}: {error}")

    def sleep(self):
        pass 

    def should_scale_screen(self):
        return self.is_hdmi_connected()

    def power_off_cmd(self):
        return os.environ.get("POWER_OFF_CMD") or None

    # Unset or empty: no reboot command (None).
    def reboot_cmd(self):
        return os.environ.get("REBOOT_CMD") or None

    def get_fw_version(self):
        return os.environ.get("FW_VERSION", "UNKNOWN")

    # A colour goes to the panel or to the setting's command, and into the firmware's own
    # settings under its name there.
    def _apply_colour(self, cmd_var, value, stock_name=None):
        self._save_stock_setting(stock_name, value)
        if self.panel is not None:
            self.panel.apply(self.system_config)
        else:
            self._run_setting_cmd(cmd_var, value)

    def _save_stock_setting(self, name, value):
        if self.stock_settings is not None and name is not None:
            self.stock_settings.set(name, value)

    def _set_brightness_to_config(self):
        self._apply_colour("BRIGHTNESS_CMD", self.system_config.brightness, "lumination")

    def _set_lumination_to_config(self):
        self._save_stock_setting("brightness", self.system_config.backlight)
        self._run_setting_cmd("BACKLIGHT_CMD", self.system_config.backlight)

    def _set_contrast_to_config(self):
        self._apply_colour("CONTRAST_CMD", self.system_config.contrast, "contrast")

    def _set_saturation_to_config(self):
        self._apply_colour("SATURATION_CMD", self.system_config.saturation, "saturation")

    def _set_hue_to_config(self):
        self._apply_colour("HUE_CMD", self.system_config.hue)

    # RGB_CMD is given all three gains, 0-255, where 128 changes nothing.
    def _set_disp_rgb_to_config(self):
        if self.panel is not None:
            self.panel.apply(self.system_config)
        else:
            self._run_setting_cmd("RGB_CMD", self.get_disp_red(), self.get_disp_green(), self.get_disp_blue())

    def _set_disp_red_to_config(self):
        self._set_disp_rgb_to_config()

    def _set_disp_green_to_config(self):
        self._set_disp_rgb_to_config()

    def _set_disp_blue_to_config(self):
        self._set_disp_rgb_to_config()

    # The volume in the settings file is not the real one when it is the firmware's.
    def on_system_config_changed(self):
        if self.firmware_volume is not None:
            self.reload_display_settings()
        else:
            super().on_system_config_changed()

    def get_volume(self):
        if self.firmware_volume is not None:
            return self.firmware_volume.get_volume()
        return self.system_config.get_volume()
    
    def prompt_power_down(self):
        DeviceCommon.prompt_power_down(self)
        
    def volume_up(self):
        self._run_setting_cmd("VOL_UP_CMD")
        self._sync_speaker_amp_after_volume_change()

    def volume_down(self):
        self._run_setting_cmd("VOL_DOWN_CMD")
        self._sync_speaker_amp_after_volume_change()

    # SUPPORTS_VOLUME=false: PyUI can't set it. VOLUME_SETTING_PATH: a file that is there only
    # while it can.
    def supports_volume(self):
        if os.environ.get("SUPPORTS_VOLUME", "true").lower() == "false":
            return False
        path = os.environ.get("VOLUME_SETTING_PATH")
        return super().supports_volume() and (not path or os.path.exists(path))

    # SPEAKER_AMP_CMD (given on or off) is for a speaker that hisses while nothing plays: off
    # while the menu has no sounds of its own, on again for a game, app or command.
    def _menu_sounds_enabled(self):
        return self.system_config.play_button_press_sound() or self.system_config.play_bgm()

    def sync_speaker_amp(self):
        self._run_setting_cmd("SPEAKER_AMP_CMD", "on" if self._menu_sounds_enabled() else "off")

    def menu_sound_settings_changed(self):
        self.sync_speaker_amp()

    # Changing the volume can power the amp back on, a moment later.
    def _sync_speaker_amp_after_volume_change(self):
        if os.environ.get("SPEAKER_AMP_CMD") and not self._menu_sounds_enabled():
            timer = threading.Timer(0.5, self.sync_speaker_amp)
            timer.daemon = True
            timer.start()

    def special_input(self, controller_input, length_in_seconds):
        pass # do not do for env based devicess

    def is_wifi_enabled(self):
        return self.system_config.is_wifi_enabled()

    # "1" (a USB online node), Charging or Full counts as charging.
    @Throttle(5, background=True)
    def get_charge_status(self):
        try:
            status = self._read_status("CHARGE_STATUS_PATH", "CHARGE_STATUS_CMD")
        except Exception as e:
            self._log_status_error("the charge status", e)
            return ChargeStatus.DISCONNECTED
        if status and status.lower() in ("1", "charging", "full"):
            return ChargeStatus.CHARGING
        return ChargeStatus.DISCONNECTED

    # A failed read keeps the last good percentage.
    @Throttle(15, background=True)
    def get_battery_percent(self):
        try:
            percent = self._read_status("BATTERY_PERCENT_PATH", "BATTERY_PERCENT_CMD")
            if percent is not None:
                self.battery_percent = int(percent)
        except Exception as e:
            self._log_status_error("the battery percentage", e)
        return self.battery_percent

    def perform_startup_tasks(self):
        pass

    def get_audio_system(self):
        return self.audio_player
    
    def launch_stock_os_menu(self):
        os._exit(0)

    def get_favorites_path(self):
        return os.environ["FAVORITES_PATH"]

    def get_recents_path(self):
        return os.environ["RECENTS_PATH"]

    def get_apps_config_path(self):
        return os.environ["APPS_CONFIG_PATH"]

    def get_collections_path(self):
        return os.environ["COLLECTIONS_PATH"]

    def get_state_path(self):
        return os.environ["STATE_PATH"]

    def supports_touch(self):
        return bool(os.environ.get("TOUCH_EVENT_PATH"))

    def remap_buttons(self):
        self.button_remapper.remap_buttons()

    def supports_wifi(self):
        if os.environ.get("SUPPORTS_WIFI"):
            return os.environ["SUPPORTS_WIFI"].lower() == "true"
        return self._check_wifi_support()

    # The command's answer is cached for 30 s.
    @Throttle(30, background=True)
    def _check_wifi_support(self):
        cmd = self._cmd("CHECK_WIFI_SUPPORT_CMD")
        if not cmd:
            return False
        try:
            return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=10, check=False).returncode == 0
        except Exception as e:
            self._log_status_error("WiFi support", e)
            return False

    # USB_WIFI_ADAPTER: the radio is an adapter the user plugs in, and the menu asks for it.
    def _needs_usb_wifi_adapter(self):
        return os.environ.get("USB_WIFI_ADAPTER", "false").lower() == "true"

    def get_wifi_menu(self):
        return USBWifiMenu() if self._needs_usb_wifi_adapter() else super().get_wifi_menu()

    def get_ip_addr_text(self):
        if not self._needs_usb_wifi_adapter() or not self.is_wifi_enabled():
            return super().get_ip_addr_text()
        if not USBWifiMenu().adapter_is_connected():
            return Language.label("noUsbAdapter", "No USB adapter")
        # The adapter can be a wired one, which the Wi-Fi status knows nothing of.
        wired = None if self._wifi_status().get("link") == "connected" else USBWifiMenu().wired_address()
        return wired or super().get_ip_addr_text()

    # AUTOMATIC_TIMEZONE=false: the user's zone is not replaced by the one the network suggests.
    def supports_automatic_timezone(self):
        return os.environ.get("AUTOMATIC_TIMEZONE", "true").lower() == "true" and super().supports_automatic_timezone()

    def get_roms_dir(self):
        return os.environ["ROMS_PATH"]

    def output_screen_width(self):
        if self.should_scale_screen():
            return int(os.environ.get("OUTPUT_SCREEN_WIDTH", self.screen_width()))
        else:
            return self.screen_width()

    def output_screen_height(self):
        if self.should_scale_screen():
            return int(os.environ.get("OUTPUT_SCREEN_HEIGHT", self.screen_height()))
        else:
            return self.screen_height()

    def get_scale_factor(self):
        if self.is_hdmi_connected():
            return float(os.environ.get("HDMI_SCALE_FACTOR", 1.0))
        else:
            return 1.0
        
    def get_game_system_utils(self):
        return self.game_utils
    
    def take_snapshot(self, path):
        return None
    
    def get_save_state_image(self, rom_info: RomInfo):
        return self.get_game_system_utils().get_save_state_image(rom_info)

    def supports_brightness_calibration(self):
        return self.panel is not None or bool(os.environ.get("BRIGHTNESS_CMD"))

    def supports_contrast_calibration(self):
        return self.panel is not None or bool(os.environ.get("CONTRAST_CMD"))

    def supports_saturation_calibration(self):
        return self.panel is not None or bool(os.environ.get("SATURATION_CMD"))

    def supports_hue_calibration(self):
        return bool(os.environ.get("HUE_CMD"))

    def supports_rgb_calibration(self):
        return self.panel is not None or bool(os.environ.get("RGB_CMD"))

    @property
    def HUE_IS_COLOR_TEMPERATURE(self):
        return os.environ.get("HUE_IS_COLOR_TEMPERATURE") == "true"

    # Why is this in device?
    def keep_running_on_error(self):
        return False

    def get_controller_interface(self):
        mappings = json.loads(os.environ["CONTROLLER_KEY_MAPPINGS"])

        key_mappings = {
            KeyEvent(mapping["type"], mapping["code"], mapping["value"]): [
                InputResult(
                    ControllerInput[result["input"]],
                    KeyState[result["state"]],
                )
                for result in mapping["results"]
            ]
            for mapping in mappings
        }

        # STICK_INVERT_X/Y flip the directions, for sticks whose axes run the other way;
        # RIGHT_STICK_INVERT_X/Y are for a right stick that differs from the left.
        invert_x = os.environ.get("STICK_INVERT_X") or "false"
        invert_y = os.environ.get("STICK_INVERT_Y") or "false"
        right_invert_x = os.environ.get("RIGHT_STICK_INVERT_X") or invert_x
        right_invert_y = os.environ.get("RIGHT_STICK_INVERT_Y") or invert_y

        def horizontal(left, right, invert):
            return HorizontalStickAxis(right, left) if invert.lower() == "true" else HorizontalStickAxis(left, right)

        def vertical(up, down, invert):
            return VerticalStickAxis(down, up) if invert.lower() == "true" else VerticalStickAxis(up, down)

        stick_axes = {}

        if "LEFT_STICK_X_AXIS" in os.environ:
            stick_axes[int(os.environ["LEFT_STICK_X_AXIS"])] = horizontal(
                ControllerInput.LEFT_STICK_LEFT,
                ControllerInput.LEFT_STICK_RIGHT,
                invert_x,
            )

        if "LEFT_STICK_Y_AXIS" in os.environ:
            stick_axes[int(os.environ["LEFT_STICK_Y_AXIS"])] = vertical(
                ControllerInput.LEFT_STICK_UP,
                ControllerInput.LEFT_STICK_DOWN,
                invert_y,
            )

        if "RIGHT_STICK_X_AXIS" in os.environ:
            stick_axes[int(os.environ["RIGHT_STICK_X_AXIS"])] = horizontal(
                ControllerInput.RIGHT_STICK_LEFT,
                ControllerInput.RIGHT_STICK_RIGHT,
                right_invert_x,
            )

        if "RIGHT_STICK_Y_AXIS" in os.environ:
            stick_axes[int(os.environ["RIGHT_STICK_Y_AXIS"])] = vertical(
                ControllerInput.RIGHT_STICK_UP,
                ControllerInput.RIGHT_STICK_DOWN,
                right_invert_y,
            )

        if os.environ.get("CONTROLLER_NAME"):
            return self._named_controller_interface(key_mappings, stick_axes)

        if "STICK_DEADZONE" in os.environ:
            mapping_provider = AxisKeyMappingProvider(key_mappings, stick_axes, int(os.environ.get("STICK_DEADZONE")))
        else:
            mapping_provider = DictKeyMappingProvider(key_mappings)

        return KeyWatcherController(
            event_path=os.environ["CONTROLLER_EVENT_PATH"],
            mapping_provider=self._with_special_buttons(mapping_provider),
            event_format=os.environ.get("CONTROLLER_EVENT_FORMAT"),
        )

    # For a USB pad, whose event number changes when it reconnects: it is found by its name
    # CONTROLLER_NAME, a virtual pad with the phys CONTROLLER_PROXY_PHYS first. Its stick
    # ranges come from the pad, so STICK_DEADZONE is not used.
    def _named_controller_interface(self, key_mappings, stick_axes):
        pad = NamedPad(os.environ["CONTROLLER_NAME"], os.environ.get("CONTROLLER_PROXY_PHYS") or None)
        node = pad.wait_for_pad_node()
        if node is None:
            PyUiLogger.get_logger().error(f"No '{pad.name}' input device yet, waiting for it")
        ranges = PadStickRanges(pad, stick_axes)
        ranges.load(node)
        return NamedPadKeyWatcher(
            pad,
            # Never a numbered node: it may belong to another input device by now.
            event_path=node or "",
            mapping_provider=self._with_special_buttons(RangedAxisKeyMappingProvider(key_mappings, ranges)),
            event_format=os.environ.get("CONTROLLER_EVENT_FORMAT"),
        )

    # For a pad without a menu button. MENU_BUTTON_CHOICES ("L3:317 R3:318") are the buttons
    # that can be it, the default first; MENU_BUTTON_OPTION ("Section/option") is the setting
    # that says which one is. MENU_CHORD ("SELECT START") makes the second button MENU while
    # the first is held. TRIGGER_AXES ("L2:2:5 R2:5:5") are analog triggers: the button, its
    # axis and the value that presses it (half of that lets it go).
    def _with_special_buttons(self, provider):
        triggers = [trigger.split(":") for trigger in os.environ.get("TRIGGER_AXES", "").split()]
        if triggers:
            provider = TriggerAxisProvider(
                provider, {int(axis): TriggerAxis(ControllerInput[name], int(threshold)) for name, axis, threshold in triggers})
        choices = os.environ.get("MENU_BUTTON_CHOICES")
        if choices:
            buttons = dict(choice.split(":") for choice in choices.split())
            category, _, option = os.environ.get("MENU_BUTTON_OPTION", "").partition("/")
            provider = MenuButtonChoiceProvider(
                provider, {int(code): ControllerInput[name] for name, code in buttons.items()}, category, option)
        chord = os.environ.get("MENU_CHORD")
        if chord:
            provider = MenuChordProvider(provider, *(ControllerInput[name] for name in chord.split()))
        return provider

    def are_headphones_plugged_in(self):
        cmd = os.environ.get("HEADPHONES_STATUS_CMD")
        if not cmd:
            return False

        try:
            result = subprocess.run(
                [cmd],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
            return result.returncode == 0
        except:
            return False        
        
    def is_lid_closed(self):
        path = os.environ.get("LID_STATUS_PATH")
        if not path:
            return False

        try:
            value = Path(path).read_text().strip()
            return value == os.environ["LID_CLOSED_VALUE"]
        except:
            return False

    @Throttle(5, background=True)
    def is_hdmi_connected(self):
        cmd = self._cmd("HDMI_STATUS_CMD")
        if not cmd:
            return False

        try:
            result = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
            return result.returncode == 0
        except Exception as e:
            self._log_status_error("the HDMI status", e)
            return False

    def map_key(self, key_code):
        if key_code in self.watched_key_codes:
            controller_input = self.watched_key_codes[key_code]
            if controller_input in (ControllerInput.VOLUME_UP, ControllerInput.VOLUME_DOWN):
                self._sync_speaker_amp_after_volume_change()
            return controller_input

        # The watched node can be the whole pad: each other key is logged once, not at every press.
        if key_code not in self.unrecognized_key_codes:
            self.unrecognized_key_codes.add(key_code)
            PyUiLogger.get_logger().debug(f"Unrecognized keycode {key_code}")
        return None

    # Without all three variables the framebuffer calls do nothing.
    def _framebuffer(self):
        names = ("FRAMEBUFFER_DEVICE", "FRAMEBUFFER_BACKUP_PATH", "FRAMEBUFFER_BLOCK_SIZE")
        values = [os.environ.get(name) for name in names]
        return values if all(values) else None

    def capture_framebuffer(self):
        framebuffer = self._framebuffer()
        if framebuffer:
            device, backup_path, block_size = framebuffer
            ProcessRunner.run(["dd", f"if={device}", f"of={backup_path}", f"bs={block_size}"])

    def restore_framebuffer(self):
        framebuffer = self._framebuffer()
        if framebuffer:
            device, backup_path, block_size = framebuffer
            ProcessRunner.run(["dd", f"if={backup_path}", f"of={device}", f"bs={block_size}"])

    def clear_framebuffer(self):
        framebuffer = self._framebuffer()
        if framebuffer:
            device, _, block_size = framebuffer
            ProcessRunner.run(["dd", "if=/dev/zero", f"of={device}", f"bs={block_size}"])

    def get_image_utils(self):
        return FfmpegImageUtils()

    def get_device_name(self):
        return "ignored" # Needs to be refactored out

    def get_device_names(self):
        return [
            name.strip()
            for name in os.environ["PYUI_DEVICE_NAMES"].split(",")
            if name.strip()
        ]

    def check_for_button_remap(self, input):
        return self.button_remapper.get_mappping(input)

    def uses_deinit_v2(self):
        return True

    def might_require_surface_format_conversion(self):
        return os.environ.get("REQUIRES_SURFACE_FORMAT_CONVERSION", "false").lower() == "true"

    # Frees the image cache once available memory drops below this many MB. An old kernel's
    # /proc/meminfo has no MemAvailable: FREE_MEMORY_FIELD names the one to go by.
    @Throttle(1)
    def post_present_operations(self):
        threshold_mb = os.environ.get("CLEAR_DISPLAY_CACHE_BELOW_MB")
        if threshold_mb and int(threshold_mb) > 0:
            self.clear_display_cache_if_memory_full(os.environ.get("FREE_MEMORY_FIELD") or "MemAvailable", int(threshold_mb))

    # The largest image the display driver takes; unset: no known limit.
    def max_texture_width(self):
        return int(os.environ.get("MAX_TEXTURE_WIDTH") or super().max_texture_width())

    def max_texture_height(self):
        return int(os.environ.get("MAX_TEXTURE_HEIGHT") or super().max_texture_height())

    # "WIDTHxHEIGHT" of the full-size box art PyUI makes.
    def get_boxart_large_resize_dimensions(self):
        size = os.environ.get("BOXART_LARGE_SIZE")
        return tuple(int(side) for side in size.split("x")) if size else super().get_boxart_large_resize_dimensions()

    # For a driver whose first set-up of the display is not good.
    def double_init_sdl_display(self):
        return os.environ.get("DOUBLE_INIT_SDL_DISPLAY", "false").lower() == "true"

    def supports_popup_menu(self):
        return os.environ.get("SUPPORTS_POPUP_MENU", "true").lower() != "false"

    # For a GPU whose driver has no desktop GL.
    def wants_gles_context(self):
        return os.environ.get("WANTS_GLES_CONTEXT", "false").lower() == "true"

    def screen_width(self):
        return int(os.environ["SCREEN_WIDTH"])
    
    def screen_height(self):
        return int(os.environ["SCREEN_HEIGHT"])
        
    def screen_rotation(self):
        return int(os.environ["SCREEN_ROTATION"])

    # Pixels to add to every font height, for an SDL that measures them wrong.
    def fix_device_font_height_calc_issues(self, height):
        return height + int(os.environ.get("FONT_HEIGHT_ADJUSTMENT") or 0)

    def supports_image_resizing(self):
        return os.environ.get("HAS_FFMPEG", "false").lower() == "true"

    def calibrate_sticks(self):
        STICK_CALIBRATION_TYPE = os.environ["STICK_CALIBRATION_TYPE"]
        if "MIYOO" == STICK_CALIBRATION_TYPE:
            from devices.miyoo_trim_common import MiyooTrimCommon
            MiyooTrimCommon.run_analog_stick_calibration_all_sticks_miyoo(self)
        elif "TRIMUI" == STICK_CALIBRATION_TYPE:
            from controller.controller import Controller
            from devices.trimui.trim_ui_stick_calibrator import TrimUIStickCalibrator
            TrimUIStickCalibrator(Controller.controller_interface.event_path, self.apply_stick_calibration).run()

    # Raises when it fails, and the calibrator puts the previous calibration back.
    def apply_stick_calibration(self):
        cmd = self._cmd("APPLY_STICK_CALIBRATION")
        if not cmd:
            raise RuntimeError("APPLY_STICK_CALIBRATION is not set")
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=30, check=True)
        if os.environ.get("REOPEN_VOLUME_WATCHER_AFTER_CALIBRATION", "false").lower() != "true":
            return
        watcher = self.volume_key_watcher
        if watcher is not None:
            old_fd = watcher.fd
            try:
                watcher.fd = os.open(watcher.event_path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError as e:
                PyUiLogger.get_logger().warning(f"Could not reopen {watcher.event_path}: {e}")
                return
            try:
                os.close(old_fd)
            except OSError:
                pass

    # The shared behaviour sets the zone for PyUI; the command, given the tz file, for the rest of the system.
    def apply_timezone(self, timezone):
        if not super().apply_timezone(timezone):
            return False
        self._run_setting_cmd("APPLY_TIMEZONE_CMD", os.path.join(self.get_zoneinfo_dir(), timezone))
        return True

    def supports_analog_calibration(self):
        return os.environ.get("STICK_CALIBRATION_TYPE", None) is not None

    def get_app_finder(self):
        return self.rom_app_setup.get_app_finder()
    
    def parse_favorites(self) -> list[GameEntry]:
        return self.games_file_parser.parse_favorites()
    
    def parse_recents(self) -> list[GameEntry]:
        return self.games_file_parser.parse_recents()

    def run_game(self, rom_info: RomInfo):
        self._run_setting_cmd("SPEAKER_AMP_CMD", "on")
        # GAME_PRELOAD: a library games are started with, for sound through the firmware's server.
        preload = os.environ.get("GAME_PRELOAD")
        return self.rom_app_setup.run_game(self, rom_info, run_prefix=f"LD_PRELOAD={preload} " if preload else "")

    def run_cmd(self, args, dir = None, is_power_cmd = False):
        self._run_setting_cmd("SPEAKER_AMP_CMD", "on")
        return self.rom_app_setup.run_cmd(self, args, dir, is_power_cmd)
            
    def run_app(self, folder,launch):
        self._run_setting_cmd("SPEAKER_AMP_CMD", "on")
        return self.rom_app_setup.run_app(self, folder,launch)

    def get_image_for_activity(self, activity):
        return self.rom_app_setup.get_image_for_activity(activity)

    # The launcher cannot start without these; every other variable is optional.
    REQUIRED_ENV_VARS = (
        # Configs
        "DEFAULT_CFG_PATH", "SYSTEM_CFG_PATH", "PYUI_DEVICE_NAMES", 
        # Paths
        "ROMS_PATH", "FAVORITES_PATH", "RECENTS_PATH", "APPS_CONFIG_PATH", "COLLECTIONS_PATH", "STATE_PATH",
        # Screen
        "SCREEN_WIDTH", "SCREEN_HEIGHT", "SCREEN_ROTATION",
        # Controller
        "CONTROLLER_EVENT_PATH", "CONTROLLER_KEY_MAPPINGS", "CONTROLLER_EVENT_FORMAT",
        # MISC SETUPS
        "ROM_SETUP"
    )
