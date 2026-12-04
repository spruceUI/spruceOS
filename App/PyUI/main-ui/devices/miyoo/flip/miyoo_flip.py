from pathlib import Path
import shutil
import subprocess
import threading
from audio.audio_player_delegate_sdl2 import AudioPlayerDelegateSdl2
from controller.controller_inputs import ControllerInput
from controller.key_watcher import KeyWatcher
import os
from controller.key_watcher_controller import KeyWatcherController
from devices.charge.charge_status import ChargeStatus
from devices.miyoo.flip.miyoo_flip_poller import MiyooFlipPoller
from devices.miyoo.lcd_frequency import LcdFrequency
from devices.miyoo.miyoo_device import MiyooDevice
from devices.miyoo.miyoo_games_file_parser import MiyooGamesFileParser
from devices.miyoo_trim_common import MiyooTrimCommon
from devices.miyoo_trim_mapping_provider import MiyooTrimKeyMappingProvider
from devices.std_in_based_send_event_binary_helper import StdInBasedSendEventBinaryHelper
from devices.utils.file_watcher import FileWatcher
from devices.utils.process_runner import ProcessRunner
from display.display import Display
from menus.games.utils.rom_info import RomInfo
import sdl2
from utils import throttle
from utils.config_copier import ConfigCopier
from utils.ffmpeg_image_utils import FfmpegImageUtils
from utils.logger import PyUiLogger
from utils.py_ui_config import PyUiConfig
from menus.language.language import Language

class MiyooFlip(MiyooDevice):
    OUTPUT_MIXER = 2
    SOUND_DISABLED = 0
    MIYOO_STOCK_CONFIG_LOCATION = "/userdata/system.json"
    # Same levels as the shell hotkeys (Flip.cfg SYSTEM_BACKLIGHT_LEVEL_0..10)
    BACKLIGHT_TABLE = [1, 20, 35, 45, 60, 80, 100, 120, 150, 180, 220]
    # device_name may be SPRUCE_MIYOO_FLIP, so the LCD frequency table key is fixed
    LCD_FREQUENCY_MODEL = "MIYOO_FLIP"

    def __init__(self, device_name, main_ui_mode):
        self.device_name = device_name
        self.unknown_axis_ranges = {}  # axis -> (min, max)
        self.unknown_axis_stats = {}   # axis -> (sum, count)

        self.sdl_axis_names = {
            0: "SDL_CONTROLLER_AXIS_LEFTX",
            1: "SDL_CONTROLLER_AXIS_LEFTY",
            2: "SDL_CONTROLLER_AXIS_RIGHTX",
            3: "SDL_CONTROLLER_AXIS_RIGHTY",
            4: "SDL_CONTROLLER_AXIS_TRIGGERLEFT",
            5: "SDL_CONTROLLER_AXIS_TRIGGERRIGHT"
        }
        self.audio_player = AudioPlayerDelegateSdl2()

        self.sdl_button_to_input = {
            sdl2.SDL_CONTROLLER_BUTTON_A: ControllerInput.B,
            sdl2.SDL_CONTROLLER_BUTTON_B: ControllerInput.A,
            sdl2.SDL_CONTROLLER_BUTTON_X: ControllerInput.Y,
            sdl2.SDL_CONTROLLER_BUTTON_Y: ControllerInput.X,
            sdl2.SDL_CONTROLLER_BUTTON_GUIDE: ControllerInput.MENU,
            sdl2.SDL_CONTROLLER_BUTTON_DPAD_UP: ControllerInput.DPAD_UP,
            sdl2.SDL_CONTROLLER_BUTTON_DPAD_DOWN: ControllerInput.DPAD_DOWN,
            sdl2.SDL_CONTROLLER_BUTTON_DPAD_LEFT: ControllerInput.DPAD_LEFT,
            sdl2.SDL_CONTROLLER_BUTTON_DPAD_RIGHT: ControllerInput.DPAD_RIGHT,
            sdl2.SDL_CONTROLLER_BUTTON_LEFTSHOULDER: ControllerInput.L1,
            sdl2.SDL_CONTROLLER_BUTTON_RIGHTSHOULDER: ControllerInput.R1,
            sdl2.SDL_CONTROLLER_BUTTON_LEFTSTICK: ControllerInput.L3,
            sdl2.SDL_CONTROLLER_BUTTON_RIGHTSTICK: ControllerInput.R3,
            sdl2.SDL_CONTROLLER_BUTTON_START: ControllerInput.START,
            sdl2.SDL_CONTROLLER_BUTTON_BACK: ControllerInput.SELECT,
        }
        
        os.environ["SDL_VIDEODRIVER"] = "KMSDRM"
        os.environ["SDL_RENDER_DRIVER"] = "opengles2"
        os.environ["KMSDRM_DEVICE"] = "/dev/dri/card0"
        sdl2.SDL_SetHint(sdl2.SDL_HINT_RENDER_DRIVER, b"opengles2")
        sdl2.SDL_SetHint(sdl2.SDL_HINT_RENDER_OPENGL_SHADERS, b"1")
        sdl2.SDL_SetHint(sdl2.SDL_HINT_FRAMEBUFFER_ACCELERATION, b"1")
        
        script_dir = Path(__file__).resolve().parent
        source = script_dir / 'flip-system.json'
        self._load_system_config("/mnt/SDCARD/Saves/flip-system.json", source)

        if(main_ui_mode):
            self.miyoo_games_file_parser = MiyooGamesFileParser()        
            miyoo_stock_json_file = script_dir.parent / 'stock/flip.json'
            ConfigCopier.ensure_config(MiyooFlip.MIYOO_STOCK_CONFIG_LOCATION, miyoo_stock_json_file)
            self.hardware_poller = MiyooFlipPoller(self)
            threading.Thread(target=self.startup_init, daemon=True).start()
            threading.Thread(target=self.hardware_poller.continuously_monitor, daemon=True).start()
            from controller.controller import Controller
            self.volume_key_watcher = KeyWatcher("/dev/input/event0")
            Controller.add_button_watcher(self.volume_key_watcher.poll_keyboard)
            volume_key_polling_thread = threading.Thread(target=self.volume_key_watcher.poll_keyboard, daemon=True)
            volume_key_polling_thread.start()
            self.power_key_watcher = KeyWatcher("/dev/input/event2")
            power_key_polling_thread = threading.Thread(target=self.power_key_watcher.poll_keyboard, daemon=True)
            power_key_polling_thread.start()
          
            # Done to try to account for external systems editting the config file
            self.config_watcher_thread, self.config_watcher_thread_stop_event = FileWatcher().start_file_watcher(
                "/mnt/SDCARD/Saves/flip-system.json", self.on_system_config_changed, interval=0.2, repeat_trigger_for_mtime_granularity_issues=True)

        super().__init__()


    def power_off_cmd(self):
        return "poweroff"

    def get_controller_interface(self):
        # The pad is miyoo_inputd's "MIYOO Player1"; see Flip.cfg.
        pad = self.input_event_path("MIYOO Player1", "/dev/input/event5")
        return KeyWatcherController(event_path=pad, mapping_provider=MiyooTrimKeyMappingProvider(), event_format='llHHi')
        
    def on_system_config_changed(self):
        old_volume = self.system_config.get_volume()
        self.system_config.reload_config()
        new_volume = self.system_config.get_volume()
        if(old_volume != new_volume):
            Display.volume_changed(new_volume)

    def startup_init(self, include_wifi=True):
        self._save_levels_as_numbers()
        self._set_lumination_to_config()
        self._set_contrast_to_config()
        self._set_saturation_to_config()
        self._set_brightness_to_config()
        self._set_hue_to_config()
        self.init_gpio()

    def init_gpio(self):
        try:
            if not os.path.exists("/sys/class/gpio150"):
                with open("/sys/class/gpio/export", "w") as f:
                    f.write("150")
        except Exception as e:
            PyUiLogger.get_logger().warning(f"Unable to export gpio150, probably already exported? {e}")

    def are_headphones_plugged_in(self):
        try:
            with open("/sys/class/gpio/gpio150/value", "r") as f:
                value = f.read().strip()
                return "0" == value 
        except (FileNotFoundError, IOError) as e:
            return False
        
    def is_lid_closed(self):
        try:
            with open("/sys/devices/platform/hall-mh248/hallvalue", "r") as f:
                value = f.read().strip()
                return "0" == value 
        except (FileNotFoundError, IOError) as e:
            return False

    @throttle.limit_refresh(5)
    def is_hdmi_connected(self):
        try:
            # Read the HDMI status from the file
            with open('/sys/class/drm/card0-HDMI-A-1/status', 'r') as f:
                status = f.read().strip()

            # Check if the status is 'disconnected'
            if status.lower() == 'disconnected':
                return False
            else:
                PyUiLogger.get_logger().info(f"HDMI Connected")
                return True
        except FileNotFoundError:
            PyUiLogger.get_logger().error("Error: The file '/sys/class/drm/card0-HDMI-A-1/status' does not exist.")
            return False
        except Exception as e:
            PyUiLogger.get_logger().error(f"An error occurred: {e}")
            return False


    def screen_width(self):
        return 640


    def screen_height(self):
        return 480
    
    

    def output_screen_width(self):
        if(self.should_scale_screen()):
            return 1920
        else:
            return 640
        

    def output_screen_height(self):
        if(self.should_scale_screen()):
            return 1080
        else:
            return 480

    def get_scale_factor(self):
        if(self.is_hdmi_connected()):
            return 2.25
        else:
            return 1
    
    # Hotkeys from fd492bb83 saved these as JSON strings; PyUI's +/- and dim need ints
    def _save_levels_as_numbers(self):
        cfg = self.system_config
        backlight, contrast = cfg.backlight, cfg.contrast
        if isinstance(backlight, str):
            cfg.set_backlight(max(0, min(10, int(backlight) if backlight.isdigit() else 5)))
        if isinstance(contrast, str):
            cfg.set_contrast(max(1, min(20, int(contrast) if contrast.isdigit() else 10)))
        if isinstance(backlight, str) or isinstance(contrast, str):
            cfg.save_config()

    def _set_lumination_to_config(self):
        level = max(0, min(10, int(self.system_config.backlight)))
        hz = LcdFrequency.active_hz(self.LCD_FREQUENCY_MODEL, self.system_config.lcd_frequency)
        raw = LcdFrequency.raw_level(self.LCD_FREQUENCY_MODEL, hz, level)
        if raw is not None:
            # Stock order: period, brightness, period
            LcdFrequency.write_period(self.LCD_FREQUENCY_MODEL, hz)
        with open("/sys/class/backlight/backlight/brightness", "w") as f:
            f.write(str(self.BACKLIGHT_TABLE[level] if raw is None else raw))
        if raw is not None:
            LcdFrequency.write_period(self.LCD_FREQUENCY_MODEL, hz)

    def supports_lcd_frequency(self):
        return LcdFrequency.is_supported(self.LCD_FREQUENCY_MODEL)

    def lcd_frequency_options(self):
        return LcdFrequency.options(self.LCD_FREQUENCY_MODEL)

    def set_lcd_frequency(self, hz):
        self.system_config.reload_config()
        self.system_config.set_lcd_frequency(hz)
        self.system_config.save_config()
        LcdFrequency.write_period(self.LCD_FREQUENCY_MODEL, hz)
        self._set_lumination_to_config()
    
    def _set_contrast_to_config(self):
        ProcessRunner.run(["modetest", "-M", "rockchip", "-a", "-w", 
                                     "179:contrast:"+str(int(self.system_config.contrast) * 5)])
    
    def _set_saturation_to_config(self):
        ProcessRunner.run(["modetest", "-M", "rockchip", "-a", "-w", 
                                     "179:saturation:"+str(self.system_config.saturation * 5)])

    def _set_brightness_to_config(self):
        ProcessRunner.run(["modetest", "-M", "rockchip", "-a", "-w", 
                                     "179:brightness:"+str(self.system_config.brightness * 5)])

    def _set_hue_to_config(self):
        ProcessRunner.run(["modetest", "-M", "rockchip", "-a", "-w", 
                                     "179:hue:"+str(self.system_config.hue * 5)])
        
            
    def take_snapshot(self, path):
        return None
        
    @throttle.limit_refresh(5)
    def get_charge_status(self):
        # The charger reports a PC port under usb, so either node counts.
        for node in ("/sys/class/power_supply/usb/online", "/sys/class/power_supply/ac/online"):
            try:
                with open(node, "r") as f:
                    if int(f.read().strip()):
                        return ChargeStatus.CHARGING
            except (OSError, ValueError):
                continue
        return ChargeStatus.DISCONNECTED
    
    @throttle.limit_refresh(15)
    def get_battery_percent(self):
        with open("/sys/class/power_supply/battery/capacity", "r") as f:
            return int(f.read().strip()) 
        return 0
    
    def reboot_cmd(self):
        return "reboot"

    def get_volume(self):
        return self.system_config.get_volume()

    def fix_sleep_sound_bug(self):
        if(not PyUiConfig.mimic_miyoo_mainui_mode()):
            config_volume = self.system_config.get_volume()
            if(config_volume == 20):
                self.volume_down()
                self.volume_up()
            else:
                self.volume_up()
                self.volume_down()

    def run_game(self, rom_info: RomInfo) -> subprocess.Popen:
        return MiyooTrimCommon.run_game(self,rom_info)

    def supports_analog_calibration(self):
        return True

    def supports_image_resizing(self):
        return True

    def supports_brightness_calibration(self):
        return True

    def supports_contrast_calibration(self):
        return True

    def supports_saturation_calibration(self):
        return True

    def supports_hue_calibration(self):
        return True

    def get_image_utils(self):
        return FfmpegImageUtils()

    def get_device_name(self):
        return self.device_name
    
    # supports_timezone_setting and prompt_timezone_update come from
    # DeviceCommon now, so the Flip offers the same zone list as every other
    # device instead of whatever its firmware happens to carry.

    def apply_timezone(self, timezone):
        """
        Take the shared behaviour, which sets TZ and makes the clock correct
        straight away, then keep writing the two files the stock layer reads so
        it agrees with us after the next boot.
        """
        if not super().apply_timezone(timezone):
            Display.write_message_multiline([f"Error getting timezone file",
                                             f"Does not appear to be a file",f"{timezone}"
                                             ],3_000)
            return False

        zoneinfo_path = os.path.join(self.get_zoneinfo_dir(), timezone)
        localtime_path = "/userdata/localtime"
        timezone_path = "/userdata/timezone"

        def safe_delete(path):
            if os.path.lexists(path):
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)

        safe_delete(localtime_path)
        safe_delete(timezone_path)

        shutil.copyfile(zoneinfo_path, localtime_path)
        shutil.copyfile(localtime_path, timezone_path)

        Display.display_message(Language.label("timezoneUpdated", "Timezone updated"),2_000)
        return True

    def set_theme(self, theme_path: str):
        MiyooTrimCommon.set_theme(MiyooFlip.MIYOO_STOCK_CONFIG_LOCATION, theme_path)

    def get_audio_system(self):
        return self.audio_player
    
    def get_fw_version(self):
        try:
            with open(f"/usr/miyoo/version") as f:
                return f.read().strip()
        except Exception as e:
            PyUiLogger.get_logger().error(f"Could not read FW version : {e}")
            return "Unknown"

    def get_core_name_overrides(self, core_name):
        return [core_name, core_name+"-64"]

    def get_core_for_game(self, game_system_config, rom_file_path):
        core = game_system_config.get_effective_menu_selection("Emulator", rom_file_path)
        if(core is None):
            core = game_system_config.get_effective_menu_selection("Emulator_64", rom_file_path)
        return core
    

    @throttle.limit_refresh(1)
    def post_present_operations(self):
        self.clear_display_cache_if_memory_full("MemAvailable", 100)

    def volume_up(self):
        StdInBasedSendEventBinaryHelper.send_key_down_and_up("/dev/input/event0",115)

    def volume_down(self):
        StdInBasedSendEventBinaryHelper.send_key_down_and_up("/dev/input/event0",114)
