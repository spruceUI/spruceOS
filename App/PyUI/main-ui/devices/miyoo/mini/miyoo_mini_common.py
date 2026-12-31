import time
from pathlib import Path
import subprocess
import threading
import os
from audio.audio_player_oss import AudioPlayerOss
from controller.key_watcher_controller import DictKeyMappingProvider, KeyWatcherController
from display.display import Display
from utils.logger import PyUiLogger
from controller.controller_inputs import ControllerInput
from controller.key_state import KeyState
from controller.key_watcher import KeyWatcher
from controller.key_watcher_controller_dataclasses import InputResult, KeyEvent
from devices.miyoo.mini.mi_disp_panel import MiDispPanel
from devices.miyoo.mini.miyoo_mini_flip_shared_memory_writer import MiyooMiniFlipSharedMemoryWriter
from devices.miyoo.mini.miyoo_mini_flip_specific_model_variables import MiyooMiniSpecificModelVariables
from devices.miyoo.mini.shared_memory_level import SharedMemoryLevel
from devices.miyoo.mini.stock_settings import StockSettings
from devices.miyoo.miyoo_device import MiyooDevice
from devices.miyoo.miyoo_games_file_parser import MiyooGamesFileParser
from devices.miyoo_trim_common import MiyooTrimCommon
from devices.utils.file_watcher import FileWatcher
from devices.utils.process_wait import ProcessWait
from menus.games.utils.rom_info import RomInfo
from utils.throttle import Throttle
from utils.ffmpeg_image_utils import FfmpegImageUtils
from utils.py_ui_config import PyUiConfig
from menus.language.language import Language


class MiyooMiniCommon(MiyooDevice):
    OUTPUT_MIXER = 2
    SOUND_DISABLED = 0
    SYSTEM_CONFIG_PATH = "/mnt/SDCARD/Saves/miyoo-mini-system.json"


    def __init__(self, device_name, main_ui_mode, miyoo_mini_specific_model_variables: MiyooMiniSpecificModelVariables):

        # launch.sh preloads libpadsp for PyUI's own sounds; children must not inherit it.
        os.environ.pop("LD_PRELOAD", None)
        MiyooMiniCommon._wait_for_mma_cleanup()
        self.device_name = device_name
        self.panel = MiDispPanel()
        self.stock_settings = StockSettings()
        self.miyoo_mini_specific_model_variables = miyoo_mini_specific_model_variables
        self.controller_interface = self.build_controller_interface()

        self._load_system_config(self.SYSTEM_CONFIG_PATH, Path(__file__).resolve().parent  / 'miyoo-mini-system.json')
        
        if(main_ui_mode):
            self.miyoo_mini_flip_shared_memory_writer = MiyooMiniFlipSharedMemoryWriter()
            self.miyoo_games_file_parser = MiyooGamesFileParser()        
            self.mainui_volume = None
            self.keymon_volume = self._attach_keymon_volume() if miyoo_mini_specific_model_variables.uses_keymon_volume else None
            if self.keymon_volume is not None:
                threading.Thread(target=self._watch_keymon_volume, daemon=True).start()
            # keymon owns the volume keys and writes /appconfigs/system.json on every
            # press; this watcher is how the PyUI indicator learns the new level.
            # /appconfigs is jffs2 with ONE-SECOND mtime granularity, so presses
            # inside the same second do not change the mtime and were collapsed
            # into one detection - the indicator lagged a step and could stay
            # stale until the next unrelated write (Mini Plus/Flip, 2026-09-04).
            # The granularity repeat keeps re-reading the file for two seconds
            # after any change, which catches every same-second write.
            # The Mini Flip reads keymon's shared memory above instead, so it needs no file watcher.
            if self.keymon_volume is None:
                self.mainui_config_thread, self.mainui_config_thread_stop_event = FileWatcher().start_file_watcher(
                    "/appconfigs/system.json", self.on_mainui_config_change, interval=0.2,
                    repeat_trigger_for_mtime_granularity_issues=True)
            self.config_watcher_thread, self.config_watcher_thread_stop_event = FileWatcher().start_file_watcher(
                self.SYSTEM_CONFIG_PATH, self.on_system_config_changed, interval=0.2,
                repeat_trigger_for_mtime_granularity_issues=True)
            threading.Thread(target=self.startup_init, daemon=True).start()

        super().__init__()

    # launch.sh runs freemma in the background and passes its PID here. freemma frees
    # graphics allocations it does not recognise, so nothing may touch MI or SDL until
    # it has exited. It normally takes 0.1-2.3 s; past the timeout, startup goes on.
    MMA_CLEANUP_PID_ENV = "PYUI_MMA_CLEANUP_PID"
    MMA_CLEANUP_TIMEOUT_S = 15

    @staticmethod
    def _wait_for_mma_cleanup():
        """Blocks until launch.sh's freemma has exited; returns at once if there is none."""
        # Popped so that nothing PyUI starts waits on a stale PID.
        ProcessWait(os.environ.pop(MiyooMiniCommon.MMA_CLEANUP_PID_ENV, ""), "freemma").wait(MiyooMiniCommon.MMA_CLEANUP_TIMEOUT_S)

    # The Flip's keymon keeps the volume (0-20) in its shared memory and never
    # updates "vol" in /appconfigs/system.json.
    KEYMON_SHM_KEY = 0x4e4f4d4b
    KEYMON_SHM_VOLUME_INDEX = 6
    keymon_volume = None

    def _attach_keymon_volume(self):
        level = SharedMemoryLevel(self.KEYMON_SHM_KEY, self.KEYMON_SHM_VOLUME_INDEX)
        return level if level.attach() else None

    def _watch_keymon_volume(self):
        while True:
            self.on_mainui_config_change()
            time.sleep(0.1)

    def on_system_config_changed(self):
        # The volume is keymon's, not this file's: see on_mainui_config_change.
        self.reload_display_settings()

    def on_mainui_config_change(self):
        if self.keymon_volume is not None:
            self._set_mainui_volume(self.keymon_volume.read())
            return

        volume = self.stock_settings.volume()
        if volume is not None:
            self._set_mainui_volume(volume)

    def _set_mainui_volume(self, volume):
        old_volume = self.mainui_volume
        self.mainui_volume = volume

        if old_volume != self.mainui_volume:
            from display.display import Display
            Display.volume_changed(self.mainui_volume * 5)

    def special_input(self, controller_input, length_in_seconds):
        if(PyUiConfig.enable_button_watchers()):
            # The volume keys are keymon's; PyUI only mirrors the level it writes.
            # A press reaches us through the event0 watcher before the file watcher's
            # next tick, so re-read at once - if keymon has not written yet, the
            # watcher's granularity repeat picks the change up within 200 ms.
            if controller_input in (ControllerInput.VOLUME_UP, ControllerInput.VOLUME_DOWN):
                self.on_mainui_config_change()
                return
            super().special_input(controller_input, length_in_seconds)

    def startup_init(self, include_wifi=True):
        self.on_mainui_config_change()
        # The one display setting PyUI applies at launch: the panel takes its colours only after
        # _prepare_lcd_output, which hung the shutdown when it ran before SDL had the display.
        # So a boot script can't do this one.
        self._set_screen_values_to_config()
        self.init_gpio()
        from controller.controller import Controller
        self.volume_key_watcher = KeyWatcher("/dev/input/event0")
        Controller.add_button_watcher(self.volume_key_watcher.poll_keyboard)
        volume_key_polling_thread = threading.Thread(target=self.volume_key_watcher.poll_keyboard, daemon=True)
        volume_key_polling_thread.start()

    def build_controller_interface(self):
        key_mappings = {}  
        key_mappings[KeyEvent(1, 57, 0)] = [InputResult(ControllerInput.A, KeyState.RELEASE)]
        key_mappings[KeyEvent(1, 57, 1)] = [InputResult(ControllerInput.A, KeyState.PRESS)]
        key_mappings[KeyEvent(1, 29, 0)] = [InputResult(ControllerInput.B, KeyState.RELEASE)]  
        key_mappings[KeyEvent(1, 29, 1)] = [InputResult(ControllerInput.B, KeyState.PRESS)]   
        key_mappings[KeyEvent(1, 56, 0)] = [InputResult(ControllerInput.Y, KeyState.RELEASE)]  
        key_mappings[KeyEvent(1, 56, 1)] = [InputResult(ControllerInput.Y, KeyState.PRESS)]  
        key_mappings[KeyEvent(1, 42, 0)] = [InputResult(ControllerInput.X, KeyState.RELEASE)]  
        key_mappings[KeyEvent(1, 42, 1)] = [InputResult(ControllerInput.X, KeyState.PRESS)]  

        key_mappings[KeyEvent(1, 28, 0)] = [InputResult(ControllerInput.START, KeyState.RELEASE)]
        key_mappings[KeyEvent(1, 28, 1)] = [InputResult(ControllerInput.START, KeyState.PRESS)]  
        key_mappings[KeyEvent(1, 97, 0)] = [InputResult(ControllerInput.SELECT, KeyState.RELEASE)]   
        key_mappings[KeyEvent(1, 97, 1)] = [InputResult(ControllerInput.SELECT, KeyState.PRESS)]   

        key_mappings[KeyEvent(1, 1, 0)] = [InputResult(ControllerInput.MENU, KeyState.RELEASE)]
        key_mappings[KeyEvent(1, 1, 1)] = [InputResult(ControllerInput.MENU, KeyState.PRESS)]  

        key_mappings[KeyEvent(1, 15, 0)] = [InputResult(ControllerInput.L2, KeyState.RELEASE)]  
        key_mappings[KeyEvent(1, 15, 1)] = [InputResult(ControllerInput.L2, KeyState.PRESS)]  
        key_mappings[KeyEvent(1, 20, 0)] = [InputResult(ControllerInput.R1, KeyState.RELEASE)]  
        key_mappings[KeyEvent(1, 20, 1)] = [InputResult(ControllerInput.R1, KeyState.PRESS)]  
        key_mappings[KeyEvent(1, 14, 0)] = [InputResult(ControllerInput.R2, KeyState.RELEASE)]
        key_mappings[KeyEvent(1, 14, 1)] = [InputResult(ControllerInput.R2, KeyState.PRESS)]  
        key_mappings[KeyEvent(1, 18, 0)] = [InputResult(ControllerInput.L1, KeyState.RELEASE)]  
        key_mappings[KeyEvent(1, 18, 1)] = [InputResult(ControllerInput.L1, KeyState.PRESS)]  

        key_mappings[KeyEvent(1, 103, 1)] = [InputResult(ControllerInput.DPAD_UP, KeyState.PRESS)]
        key_mappings[KeyEvent(1, 103, 0)] = [InputResult(ControllerInput.DPAD_UP, KeyState.RELEASE)]
        key_mappings[KeyEvent(1, 108, 1)] = [InputResult(ControllerInput.DPAD_DOWN, KeyState.PRESS)]
        key_mappings[KeyEvent(1, 108, 0)] = [InputResult(ControllerInput.DPAD_DOWN, KeyState.RELEASE)]
        key_mappings[KeyEvent(1, 105, 1)] = [InputResult(ControllerInput.DPAD_LEFT, KeyState.PRESS)]
        key_mappings[KeyEvent(1, 105, 0)] = [InputResult(ControllerInput.DPAD_LEFT, KeyState.RELEASE)]
        key_mappings[KeyEvent(1, 106, 1)] = [InputResult(ControllerInput.DPAD_RIGHT, KeyState.PRESS)]
        key_mappings[KeyEvent(1, 106, 0)] = [InputResult(ControllerInput.DPAD_RIGHT, KeyState.RELEASE)]

        
        return KeyWatcherController(event_path="/dev/input/event0", mapping_provider=DictKeyMappingProvider(key_mappings))

    def power_off_cmd(self):
        return self.miyoo_mini_specific_model_variables.poweroff_cmd

    def get_controller_interface(self):
        return self.controller_interface

    def init_gpio(self):
        #self.init_sleep_gpio()
        pass

    def init_sleep_gpio(self):
        try:
            if not os.path.exists("/sys/class/export"):
                with open("/sys/class/gpio/export", "w") as f:
                    f.write("4")
        except Exception as e:
            PyUiLogger.get_logger().error(f"Error exporting gpio 4 {e}")


    def are_headphones_plugged_in(self):
        try:
            with open("/sys/class/gpio/gpio150/value", "r") as f:
                value = f.read().strip()
                return "0" == value 
        except (FileNotFoundError, IOError) as e:
            return False
        
    def is_lid_closed(self):
        return False

    @Throttle(5)
    def is_hdmi_connected(self):
        return False

    def screen_width(self):
        return self.miyoo_mini_specific_model_variables.width

    def screen_height(self):
        return self.miyoo_mini_specific_model_variables.height
        
    def screen_rotation(self):
        return 0
    
    def output_screen_width(self):
        if(self.should_scale_screen()):
            return 1920
        else:
            return self.screen_height()
        
    def output_screen_height(self):
        if(self.should_scale_screen()):
            return 1080
        else:
            return self.screen_width()

    def get_scale_factor(self):
        if(self.is_hdmi_connected()):
            return 2.25
        else:
            return 1
    
    def _update_stock_config(self, key, value):
        self.stock_settings.set(key, value)

    BACKLIGHT_PWM_DUTY_CYCLE = "/sys/class/pwm/pwmchip0/pwm0/duty_cycle"

    def _set_lumination_to_config(self):
        # Miyoo internally has lumination but it does not work
        backlight = self.system_config.backlight
        self._update_stock_config("brightness", backlight)
        # The shared memory helper follows its write with a fake KEY_ENTER to wake
        # keymon. That is START on the Mini, and apps act on it (#1860). When we
        # drive the pwm ourselves keymon only needs the value, not the key. Hand it over first:
        # keymon re-applies that value when it handles a key, so a press between
        # the two writes would otherwise bring the old level back.
        writer = self.miyoo_mini_flip_shared_memory_writer
        if os.path.exists(self.BACKLIGHT_PWM_DUTY_CYCLE):
            writer.set_brightness(backlight, refresh_ui=False)
            if self._write_backlight_pwm(backlight):
                return
        writer.set_brightness(backlight)

    def _write_backlight_pwm(self, backlight):
        """
        Drive the backlight ourselves. Returns True once the level is written.

        keymon is running and does pick up the shared memory write above, but on
        the OG Mini and the V4 that never reached the panel, so the backlight
        setting did nothing at all. Writing the pwm channel is what the sprig
        build does on this same hardware. Duty cycle matches what device_init
        sets at boot, against the same period of 1000.
        """
        if not os.path.exists(self.BACKLIGHT_PWM_DUTY_CYCLE):
            return False

        try:
            duty_cycle = max(0, min(10, int(backlight))) * 10
            with open(self.BACKLIGHT_PWM_DUTY_CYCLE, "w") as f:
                f.write(str(duty_cycle))
            return True
        except Exception as e:
            PyUiLogger.get_logger().warning(f"Could not set backlight pwm: {e}")
            return False

    def _set_screen_values_to_config(self):
        self.panel.apply(self.system_config)

    def _set_contrast_to_config(self):
        self._update_stock_config("contrast", self.system_config.contrast)
        self._set_screen_values_to_config()

    def _set_saturation_to_config(self):
        self._update_stock_config("saturation", self.system_config.saturation)
        self._set_screen_values_to_config()

    def _set_brightness_to_config(self):
        self._update_stock_config("lumination", self.system_config.brightness)
        self._set_screen_values_to_config()

    def _set_hue_to_config(self):
        self._set_screen_values_to_config()

    def _set_disp_red_to_config(self):
        self._set_screen_values_to_config()

    def _set_disp_green_to_config(self):
        self._set_screen_values_to_config()

    def _set_disp_blue_to_config(self):
        self._set_screen_values_to_config()
    
    def take_snapshot(self, path):
        return None
    

    def supports_wifi(self):
        return self.miyoo_mini_specific_model_variables.supports_wifi

    def get_charge_status(self):
        return self.miyoo_mini_specific_model_variables.get_charge_status()

    def get_battery_percent(self):
        return self.miyoo_mini_specific_model_variables.get_battery_percent()
    

    def get_bluetooth_scanner(self):
        return None
        
    def reboot_cmd(self):
        return self.miyoo_mini_specific_model_variables.reboot_cmd

    def get_volume(self):
        try:
            return self.mainui_volume * 5
        except:
            return 0

    def volume_up(self):
        try:
            subprocess.run(
                ["send_event", "/dev/input/event0", "115:1"],
                check=False
            )
        except Exception as e:
            PyUiLogger.get_logger().exception(f"Failed to set volume via input events: {e}")

    def volume_down(self):
        try:
            subprocess.run(
                ["send_event", "/dev/input/event0", "114:1"],
                check=False
            )
        except Exception as e:
            PyUiLogger.get_logger().exception(f"Failed to set volume via input events: {e}")

    def run_game(self, rom_info: RomInfo) -> subprocess.Popen:
        preload_path = "/mnt/SDCARD/miyoo/lib/libpadsp.so"
        if os.path.exists(preload_path):
            run_prefix = f"LD_PRELOAD={preload_path} "
        else:
            run_prefix = "LD_PRELOAD=/customer/lib/libpadsp.so "
            preload_path="/customer/lib/libpadsp.so"

        if(PyUiConfig.mimic_miyoo_mainui_mode()):
            MiyooTrimCommon.run_game(self, rom_info, run_prefix=run_prefix)
        else:
            from controller.controller import Controller
            menu_options = rom_info.game_system.game_system_config.get_menu_options()
            selected_core = self.get_selected_emulator(menu_options)
            if(selected_core is None):
                Display.display_message(Language.label("noCoreFound", "No core found"), 2_000)
                return

            selected_core = "/mnt/SDCARD/RetroArch/.retroarch/cores/" + selected_core + "_libretro.so"

            cmds = ["/mnt/SDCARD/RetroArch/retroarch",
                    "-v",
                    *PyUiConfig.get_retroarch_log_args(),
                    "-L",selected_core,
                    rom_info.rom_file_path]

            directory = "/mnt/SDCARD/RetroArch"
            
            PyUiLogger.get_logger().debug(f"About to launch {cmds} from dir {directory}")
            Display.deinit_display()
            os.sync()

            env = os.environ.copy()
            env["LD_PRELOAD"] = preload_path
            env["HOME"] = directory

            for v in [
                "SDL_VIDEODRIVER",
                "SDL_FBDEV",
                "SDL_AUDIODRIVER",
                "SDL_NOMOUSE",
                "DISPLAY"
            ]:
                env.pop(v, None)
            subprocess.run(cmds, cwd = directory, env=env)
            Display.init()

            # RetroArch brings the display up itself, so whatever csc it left
            # behind is not what we last wrote. Forget it so the next apply
            # actually reaches the panel rather than matching a stale cache.
            self.panel.forget_colours()

            Controller.clear_input_queue()

    def uses_render_canvas(self):
        # The next frame can only be drawn ahead (NextFrame) without one, which saves more time.
        # And an SDL older than spruce's garbles what is drawn on a texture.
        return False

    def keeps_back_buffer(self):
        # The Mini's SDL then draws in a buffer of its own and copies it to the screen
        return os.environ.get("SDL_MMIYOO_DOUBLE_BUFFER") == "1"
            
    def max_texture_width(self):
        return 800
                    
    def max_texture_height(self):
        return 600

    def get_guaranteed_safe_max_text_char_count(self):
        return 35

    def get_audio_system(self):
        if not hasattr(self, "audio_player"):
            self.audio_player = AudioPlayerOss()
        return self.audio_player

    def supports_volume(self):
        return self.miyoo_mini_specific_model_variables.supports_volume

    def supports_analog_calibration(self):
        return False

    def supports_image_resizing(self):
        return True

    def supports_brightness_calibration(self):
        return True

    def supports_contrast_calibration(self):
        return True

    def supports_saturation_calibration(self):
        return True

    def supports_hue_calibration(self):
        return False
    
    def supports_popup_menu(self):
        return False
    
    def get_image_utils(self):
        return FfmpegImageUtils()

    def get_boxart_small_resize_dimensions(self):
        return 200, 200

    def get_boxart_medium_resize_dimensions(self):
        return 400,300

    def get_boxart_large_resize_dimensions(self):
        return 400,300
    
    def get_device_name(self):
        return self.device_name

    def get_device_names(self):
        names = [self.device_name, "MIYOO_MINI_FAMILY"]
        return names
    
    # Timezone support is inherited from DeviceCommon. The Mini has no tz
    # database of its own and a read-only root, so it relies entirely on the
    # copy spruce ships and on TZ pointing at it. What used to be here was a
    # prompt that did nothing and a symlink into /mnt/SDCARD/miyoo285, a path
    # left over from Sprig that no spruce install has ever had.


    def get_fw_version(self):
        try:
            # Run fw_printenv and capture output
            result = subprocess.run(
                ["/etc/fw_printenv", "miyoo_version"],
                capture_output=True,
                text=True,
                check=True
            )
            
            output = result.stdout.strip()

            # Expected format: "miyoo_version=202510011046"
            if "=" in output:
                return output.split("=", 1)[1].strip()

            return output
        except Exception as e:
            PyUiLogger.get_logger().error(f"Could not read FW version : {e}")
            return "Unknown"


    def animation_divisor(self):
        return self.get_system_config().animation_speed(1) 

    MAX_VOLUME = 20

    MIN_RAW_VALUE = -60

    MAX_RAW_VALUE = 30

    MI_AO_SETVOLUME = 0x4008690b

    MI_AO_GETVOLUME = 0xc008690c

    MI_AO_SETMUTE   = 0x4008690d
