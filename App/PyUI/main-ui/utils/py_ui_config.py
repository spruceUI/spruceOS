import json
import os
from pathlib import Path

from utils.logger import PyUiLogger

class PyUiConfig:
    _data = {}
    _config_path = None
    _current_dir = None

    @classmethod
    def init(cls, config_path, initial_data=None):
        cls._config_path = config_path
        cls._data = initial_data or {}
        cls.load()
        cls._current_dir = Path(__file__).resolve().parent

    @classmethod
    def save(cls):
        cls._write_to_file(cls._config_path)
        cls.load()

    @classmethod
    def load(cls):
        cls._read_from_file(cls._config_path)

    @classmethod
    def _write_to_file(cls, filepath):
        try:
            os.makedirs(os.path.dirname(filepath), exist_ok=True)
            # Stage beside the target and rename: a truncating in-place write
            # loses the whole config if power is cut mid-write, and this file
            # is rewritten on every settings change.
            tmp_path = f"{filepath}.tmp"
            with open(tmp_path, 'w') as f:
                json.dump(cls._data, f, indent=4)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, filepath)
            PyUiLogger.get_logger().info(f"Settings saved to {filepath}")
        except Exception as e:
            PyUiLogger.get_logger().error(f"Failed to write settings to {filepath}: {e}")

    @classmethod
    def _read_from_file(cls, filepath):
        try:
            with open(filepath, 'r') as f:
                cls._data = json.load(f)
                #PyUiLogger.get_logger().info(f"Settings loaded from {filepath}")
        except FileNotFoundError:
            PyUiLogger.get_logger().error(f"Settings file not found: {filepath}, using defaults.")
            cls._data = {}
        except json.JSONDecodeError:
            PyUiLogger.get_logger().error(f"Invalid JSON in settings file: {filepath}, using defaults.")
            cls._data = {}

    @classmethod
    def __contains__(cls, key):
        return key in cls._data

    @classmethod
    def get(cls, key, default=None):
        return cls._data.get(key, default)

    @classmethod
    def set(cls, key, value):
        cls._data[key] = value

    @classmethod
    def __getitem__(cls, key):
        return cls._data.get(key)

    @classmethod
    def __setitem__(cls, key, value):
        cls._data[key] = value

    @classmethod
    def to_dict(cls):
        return cls._data.copy()

    @classmethod
    def clear(cls):
        cls._data.clear()

    @classmethod
    def enable_button_watchers(cls):
        return cls._data.get("enableButtonWatchers", True)

    @classmethod
    def get_fallback_font(cls):
        return cls._data.get("fallbackFontPath", cls._current_dir / "promptfont.ttf")

    @classmethod
    def get_main_menu_title(cls):
        return cls._data.get("mainMenuTitle", "PyUI")

    @classmethod
    def get_cfw_name(cls):
        return cls._data.get("mainMenuTitle", "CFW")

    # The language belongs to whoever owns the card, and this file is replaced
    # on a full update, so when "sharedSystemConfig" names the card-wide file
    # (where the timezone lives too) the language is kept there. Shell scripts
    # read it from that file to follow the UI language.
    LANGUAGE_KEY = "language"

    @classmethod
    def get_shared_system_config_path(cls):
        return cls.get("sharedSystemConfig")

    @classmethod
    def _read_shared_config(cls):
        path = cls.get_shared_system_config_path()
        if not path:
            return None
        try:
            with open(path) as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    @classmethod
    def get_language(cls):
        shared = cls._read_shared_config()
        if shared and shared.get(cls.LANGUAGE_KEY):
            return shared[cls.LANGUAGE_KEY]
        language = cls.get(cls.LANGUAGE_KEY)
        if shared is not None and language:
            # Chosen before the language moved card-wide: adopt it.
            cls._write_shared_language(shared, language)
        return language or "English"

    @classmethod
    def set_language(cls, language):
        cls._data[cls.LANGUAGE_KEY] = language
        cls.save()
        shared = cls._read_shared_config()
        if shared is not None:
            cls._write_shared_language(shared, language)

    @classmethod
    def _write_shared_language(cls, shared, language):
        shared[cls.LANGUAGE_KEY] = language
        path = cls.get_shared_system_config_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp_path = f"{path}.tmp"
            with open(tmp_path, 'w') as f:
                json.dump(shared, f, indent=4)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)
        except OSError as e:
            PyUiLogger.get_logger().error(f"Could not write {path}: {e}")

    @classmethod
    def include_stock_os_launch_option(cls):
        return cls.get("includeStockOsLaunchOption",True)

    @classmethod
    def allow_pyui_game_switcher(cls):
        return cls.get("allowPyUiGameSwitcher",True)

    @classmethod
    def get_gameswitcher_path(cls):
        return cls.get("gameSwitcherPath",None)

    @classmethod
    def cfw_tasks_json(cls):
        return cls.get("cfwTasks",None)

    @classmethod
    def get_activity_log_path(cls):
        return cls.get("activityLogPath",None)

    @classmethod
    def get_cheevos_remove_cmd(cls):
        return cls.get("cheevosRemoveCmd",None)

    @classmethod
    def get_raproxy_cli_cmd(cls):
        return cls.get("raproxyCliCmd",None)
    
    @classmethod
    def get_about_entries(cls):
        return cls.get("aboutEntries",[])
    
    @classmethod
    def get_poweroff_cmd(cls):
        return cls.get("poweroffCmd",None)
    
    @classmethod
    def get_shutdown_image(cls):
        return cls.get("shutdownImage",None)

    @classmethod
    def get_reboot_cmd(cls):
        return cls.get("rebootCmd",None)

    @classmethod
    def get_long_task_cmd(cls):
        return cls.get("longTaskCmd",None)

    @classmethod
    def get_retroarch_log_args(cls):
        """RetroArch's --log-file arguments for the CFW's log ("retroarchLogFile"), or none."""
        path = cls.get("retroarchLogFile",None)
        return ["--log-file", path] if path else []

    @classmethod
    def get_cheevos_app_dir(cls):
        return cls.get("cheevosAppDir",None)

    @classmethod
    def get_cheevos_identify_work_dir(cls):
        return cls.get("cheevosIdentifyWorkDir",None)

    @classmethod
    def get_cheevos_identifications_file(cls):
        return cls.get("cheevosIdentificationsFile",None)

    @classmethod
    def get_cheats_dir(cls):
        return cls.get("cheatsDir",None)

    @classmethod
    def get_cheats_zip_path(cls):
        return cls.get("cheatsZipPath",None)

    @classmethod
    def get_sync_time_cmd(cls):
        return cls.get("syncTimeCmd",None)

    @classmethod
    def get_launch_in_pyui_cmd(cls):
        return cls.get("launchInPyUiCmd",None)

    @classmethod
    def get_verbose_logging_setting(cls):
        return cls.get("verboseLoggingSetting", None)

    @classmethod
    def get_realtime_message_port(cls):
        return cls.get("realtimeMessagePort",None)

    @classmethod
    def mimic_miyoo_mainui_mode(cls):
        return cls.get("mimicMiyooMainUiMode",False)

    @classmethod
    def ignore_menu_button_combination_presses(cls):
        return cls.get("ignoreMenuCombinationPresses",False)

    @classmethod
    def get_timezone_dir(cls):
        return cls.get("timezoneDir","")

    @classmethod
    def get_cpu_mode_cmd(cls):
        return cls.get("cpuModeCmd",None)

    @classmethod
    def get_first_frame_cmd(cls):
        """Run with no arguments after every first frame PyUI presents. None means off."""
        return cls.get("firstFrameCmd",None)

    @classmethod
    def get_backlight_cmd(cls):
        return cls.get("backlightCmd",None)

    @classmethod
    def get_pad_restarted_cmd(cls):
        return cls.get("padRestartedCmd",None)

    @classmethod
    def get_input_daemon_restart_cmd(cls):
        return cls.get("inputDaemonRestartCmd",None)

    @classmethod
    def get_volume_cmd(cls):
        return cls.get("volumeCmd",None)

    @classmethod
    def get_bt_audio_device_cmd(cls):
        return cls.get("btAudioDeviceCmd",None)

    @classmethod
    def get_usb_audio_supported_cmd(cls):
        return cls.get("usbAudioSupportedCmd",None)

    @classmethod
    def get_hostname_cmd(cls):
        """Prints the device's network name. None means the system hostname."""
        return cls.get("hostnameCmd",None)

    @classmethod
    def get_audio_option_cmd(cls):
        """Run with an option name; exit status 0 turns that audio option on. None means off."""
        return cls.get("audioOptionCmd",None)

    @classmethod
    def get_usb_audio_route_path(cls):
        return cls.get("usbAudioRoutePath",None)

    @classmethod
    def get_wifi_cmd(cls):
        return cls.get("wifiCmd",None)

    @classmethod
    def get_bluetooth_cmd(cls):
        return cls.get("bluetoothCmd",None)

    @classmethod
    def get_cache_cheevos_cmd(cls):
        return cls.get("cacheCheevosCmd",None)

    @classmethod
    def get_cfw_version_file(cls):
        return cls.get("cfwVersionFile","0.0.0")

    @classmethod
    def get_ss_dev_key(cls):
        return cls.get("ssDevKey","")

    @classmethod
    def get_ss_user_file(cls):
        return cls.get("ssUserFile","")
