import json
import os
import threading

from controller.controller_inputs import ControllerInput
from utils.consts import Consts
from utils.logger import PyUiLogger
from utils.py_ui_config import PyUiConfig

class DeviceUserConfig:
    TOUCH_LONG_PRESS_SECONDS_DEFAULT = 0.5
    TOUCH_DOUBLE_TAP_SECONDS_DEFAULT = 0.35
    TOUCH_EDGE_SCROLL_INTERVAL_SECONDS_DEFAULT = 0.30
    TOUCH_EDGE_SCROLL_MARGIN_RATIO_DEFAULT = 0.15

    def __init__(self, filepath):
        self._lock = threading.Lock()
        self.filepath = filepath
        self.reload_config()
        

    def reload_config(self):
        with self._lock:
            try:
                with open(self.filepath, 'r') as f:
                    self.config = json.load(f)
            except (json.JSONDecodeError) as e:
                raise RuntimeError(f"Failed to load config: {e}")

    def save_config(self):
        import tempfile
        with self._lock:
            try:
                dirpath = os.path.dirname(self.filepath)

                tempname = None
                try:
                    with tempfile.NamedTemporaryFile(
                        'w',
                        dir=dirpath,
                        delete=False
                    ) as tmp:
                        tempname = tmp.name
                        json.dump(self.config, tmp, indent=8)
                        tmp.flush()
                        os.fsync(tmp.fileno())

                    os.replace(tempname, self.filepath)
                except BaseException:
                    # A failed dump or replace must not leave the delete=False
                    # staging file beside the config it never replaced.
                    if tempname is not None:
                        try:
                            os.unlink(tempname)
                        except OSError:
                            pass
                    raise

            except Exception as e:
                raise RuntimeError(f"Failed to save config: {e}")
        
    def get_volume(self):
        return self.config.get("vol", 0) * 5

    def get_keymap(self):
        return self.config.get("keymap")

    def is_muted(self):
        return self.config.get("mute", 0) == 1

    def get_bgm_volume(self):
        return self.config.get("bgmvol", 0)

    # Each display profile keeps its own level for these. Day uses the plain keys, any other
    # profile the same keys prefixed with its name ("night_backlight"). The CFW's scripts read
    # and write the same keys, so the names must not change on one side only.
    DISPLAY_PROFILE_KEY = "display_profile"
    DEFAULT_DISPLAY_PROFILE = "day"
    WARM_DISPLAY_PROFILE = "warm"
    NIGHT_DISPLAY_PROFILE = "night"
    DISPLAY_PROFILES = (DEFAULT_DISPLAY_PROFILE, WARM_DISPLAY_PROFILE, NIGHT_DISPLAY_PROFILE)
    # The last profile picked that isn't night: what the CFW's night mode schedule goes back to.
    DAYTIME_PROFILE_KEY = "daytime_display_profile"
    DISPLAY_LEVEL_DEFAULTS = {
        "backlight": 10, "brightness": 10, "contrast": 10, "saturation": 10, "hue": 10,
        "disp_red": 128, "disp_green": 128, "disp_blue": 128,
    }

    def get_display_profile(self):
        profile = self.config.get(self.DISPLAY_PROFILE_KEY)
        return profile if profile in self.DISPLAY_PROFILES else self.DEFAULT_DISPLAY_PROFILE

    def set_display_profile(self, profile, first_levels=None):
        """first_levels: what a profile used for the first time has different from day's levels."""
        if profile not in self.DISPLAY_PROFILES:
            raise ValueError(f"Unknown display profile: {profile}")
        self.config[self.DISPLAY_PROFILE_KEY] = profile
        if profile != self.NIGHT_DISPLAY_PROFILE:
            self.config[self.DAYTIME_PROFILE_KEY] = profile
        for key, value in {**self.get_day_levels(), **(first_levels or {})}.items():
            self.config.setdefault(self._display_level_key(key), value)

    def get_day_levels(self):
        return {key: self.config.get(key, default) for key, default in self.DISPLAY_LEVEL_DEFAULTS.items()}

    def get_display_levels(self):
        """The current profile's level for each of DISPLAY_LEVEL_DEFAULTS."""
        return {key: self._get_display_level(key) for key in self.DISPLAY_LEVEL_DEFAULTS}

    def _display_level_key(self, key):
        profile = self.get_display_profile()
        return key if profile == self.DEFAULT_DISPLAY_PROFILE else f"{profile}_{key}"

    def _get_display_level(self, key):
        day_level = self.config.get(key, self.DISPLAY_LEVEL_DEFAULTS[key])
        return self.config.get(self._display_level_key(key), day_level)

    def _set_display_level(self, key, value):
        self.config[self._display_level_key(key)] = value

    @property
    def brightness(self):
        return self._get_display_level("brightness")

    def get_brightness(self):
        return self._get_display_level("brightness")

    def set_brightness(self, value):
        self._set_display_level("brightness", value)

    @property
    def backlight(self):
        return self._get_display_level("backlight")
    
    def set_backlight(self, value):
        self._set_display_level("backlight", value)
    
    def get_backlight(self):
        return self._get_display_level("backlight")

    def set_contrast(self, value):
        self._set_display_level("contrast", value)
    
    def set_saturation(self, value):
        self._set_display_level("saturation", value)

    @property
    def hue(self):
        return self._get_display_level("hue")

    def get_hue(self):
        return self._get_display_level("hue")

    def set_hue(self, value):
        self._set_display_level("hue", value)

    @property
    def disp_red(self):
        return self._get_display_level("disp_red")

    def get_disp_red(self):
        return self._get_display_level("disp_red")

    def set_disp_red(self, value):
        self._set_display_level("disp_red", value)
        
    @property
    def disp_blue(self):
        return self._get_display_level("disp_blue")

    def get_disp_blue(self):
        return self._get_display_level("disp_blue")

    def set_disp_blue(self, value):
        self._set_display_level("disp_blue", value)

    @property
    def disp_green(self):
        return self._get_display_level("disp_green")

    def get_disp_green(self):
        return self._get_display_level("disp_green")

    def set_disp_green(self, value):
        self._set_display_level("disp_green", value)
    
    def set_volume(self, value):
        if(value == 0):
            self.config["mute"] = 1
        else:
            self.config["mute"] = 0
        self.config["vol"] = value //5

    def set_wifi(self, value):
        self.config["wifi"] = value
        self.save_config()

    def set_bluetooth(self, value):
        self.config["bluetooth"] = value
        self.save_config()

    def get_language(self):
        return self.config.get("language")

    def get_hibernate(self):
        return self.config.get("hibernate")

    @property
    def saturation(self):
        return self._get_display_level("saturation")

    def get_saturation(self):
        return self._get_display_level("saturation")

    @property
    def contrast(self):
        return self._get_display_level("contrast")

    def get_contrast(self):
        return self._get_display_level("contrast")

    def get_fontsize(self):
        return self.config.get("fontsize")

    def is_audiofix_enabled(self):
        return self.config.get("audiofix") == 1

    def is_wifi_enabled(self):
        return self.config.get("wifi") == 1

    def is_runee_enabled(self):
        return self.config.get("runee") == 1

    def is_turboA_enabled(self):
        return self.config.get("turboA") == 1

    def is_turboB_enabled(self):
        return self.config.get("turboB") == 1

    def is_turboX_enabled(self):
        return self.config.get("turboX") == 1

    def is_turboY_enabled(self):
        return self.config.get("turboY") == 1

    def is_turboL_enabled(self):
        return self.config.get("turboL") == 1

    def is_turboR_enabled(self):
        return self.config.get("turboR") == 1

    def is_turboL2_enabled(self):
        return self.config.get("turboL2") == 1

    def is_turboR2_enabled(self):
        return self.config.get("turboR2") == 1

    def is_bluetooth_enabled(self):
        return self.config.get("bluetooth") == 1

    def get_skip_by_letter(self):
        return self.config.get("skipByLetter", False)

    def set_skip_by_letter(self,value):
        self.config["skipByLetter"] = value
        self.save_config()

    def game_switcher_enabled(self):
        return self.config.get("gameSwitcherEnabled", True)

    def set_game_switcher_enabled(self,value):
        self.config["gameSwitcherEnabled"] = value
        self.save_config()

    def game_switcher_game_count(self):
        return self.config.get("gameSwitcherGameCount", 8)

    def never_prompt_boxart_resize(self):
        return self.config.get("neverPromptBoxartResize", False)

    def set_never_prompt_boxart_resize(self,value):
        self.config["neverPromptBoxartResize"] = value
        self.save_config()

    def set_game_switcher_game_count(self, value):
        if(value < 1):
            value = 1
        self.config["gameSwitcherGameCount"] = value
        self.save_config()

    def get(self, property):
        return self.config.get(property)
    
    def set(self, property, value):
        if isinstance(property, dict):
            for k, v in property.items():
                self.config[k] = v
        else:
            self.config[property] = value
    
    def set_button_mapping(self, mapping):
        if not isinstance(mapping, dict):
            raise ValueError("Mapping must be a dictionary.")
        for k, v in mapping.items():
            if not isinstance(k, ControllerInput) or not isinstance(v, ControllerInput):
                raise ValueError("Keys and values must be ControllerInput enums")

        serialized = {str(k.value): v.value for k, v in mapping.items()}
        self.config["button_mapping"] = serialized        
        
    def get_button_mapping(self):
        raw_map = self.config.get("button_mapping", {})
        mapping = {}

        for k, v in raw_map.items():
            try:
                key_enum = ControllerInput(int(k))
                val_enum = ControllerInput(v)
                mapping[key_enum] = val_enum
            except ValueError:
                PyUiLogger.get_logger().info(f"Skipping invalid enum mapping: {k} -> {v}")
                continue

        return mapping
    
    def get_theme(self):
        theme = self.config.get("theme", None)
        if(theme is None):
            theme = PyUiConfig.get("theme")
            PyUiLogger.get_logger().info(f"Current user config does not have theme set, so loading from PyUIConfig as {theme}")
            self.set_theme(theme)
            from devices.device import Device
            Device.get_device().set_theme(os.path.join(PyUiConfig.get("themeDir"), theme))
        return theme

    def set_theme(self, theme):
        self.config["theme"] = theme
        self.save_config()

    def delete_theme_entry(self):
        if "theme" in self.config:
            del self.config["theme"]
            PyUiLogger.get_logger().info("Deleted 'theme' entry from user config")
            self.save_config()
        else:
            PyUiLogger.get_logger().info("'theme' entry not found in user config; nothing to delete")

    def use_savestate_screenshots(self, screen):
        default_value_if_missing = False
        if(Consts.RECENTS == screen or Consts.GAME_SWITCHER == screen):
            default_value_if_missing = True
            
        return self.config.get("preferSaveStateScreenshots"+screen, default_value_if_missing)

    def set_use_savestate_screenshots(self,screen, value):
        self.config["preferSaveStateScreenshots"+screen] = value
        self.save_config()


    # The timezone is shared by every device on the card, not stored per device.
    #
    # Everything else in this file is genuinely a property of the handheld -
    # volume, brightness, the button map. A timezone is a property of whoever
    # owns the card: the same card in another device is the same person in the
    # same place. There are fifteen of these per-device files, so a zone set on
    # one device was invisible to the next and moving the card meant setting it
    # again.
    #
    # It has to live in a file the update does NOT ship. The per-device configs
    # survive updates only because they are untracked, so the archive never
    # overwrites them; App/PyUI/py-ui-config.json is tracked and would be
    # replaced by the shipped default on a full update, losing the zone every
    # time. Hence a sibling of the per-device files rather than a shared key in
    # an existing config.
    TIMEZONE_KEY = "timezone"
    # The file is the CFW's ("sharedSystemConfig" in py-ui-config.json); a subclass may set
    # this to use another.
    SHARED_CONFIG_PATH = None

    def shared_config_path(self):
        return self.SHARED_CONFIG_PATH or PyUiConfig.get_shared_system_config_path()

    def _read_shared(self):
        path = self.shared_config_path()
        if not path:
            return {}
        try:
            with open(path) as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return {}

    def _write_shared(self, data):
        # Same care save_config takes: these devices get switched off mid-write,
        # and a half-written file would read back as no setting at all.
        import tempfile
        path = self.shared_config_path()
        if not path:
            return
        try:
            dirpath = os.path.dirname(path)
            os.makedirs(dirpath, exist_ok=True)
            tempname = None
            try:
                with tempfile.NamedTemporaryFile('w', dir=dirpath, delete=False) as tmp:
                    tempname = tmp.name
                    json.dump(data, tmp, indent=4)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                os.replace(tempname, path)
            except BaseException:
                if tempname is not None:
                    try:
                        os.unlink(tempname)
                    except OSError:
                        pass
                raise
        except OSError as e:
            PyUiLogger.get_logger().error(f"Could not write {path}: {e}")

    def _read_timezone(self):
        timezone = self._read_shared().get(self.TIMEZONE_KEY)
        if timezone:
            return timezone

        # A zone chosen before this moved card-global is still sitting in this
        # device's own file. Adopt it rather than making the user pick again,
        # which would look exactly like the bug this fixes. If two devices
        # disagree, whichever boots first wins - the owner cannot have been in
        # two places at once.
        legacy = self.config.get(self.TIMEZONE_KEY)
        if legacy:
            PyUiLogger.get_logger().info(
                f"Adopting timezone {legacy} from {self.filepath} into {self.shared_config_path()}")
            self.set_timezone(legacy)
        return legacy

    def get_timezone(self):
        return self._read_timezone() or 'America/New_York'

    def has_timezone(self):
        """
        Whether the user has actually picked a zone. get_timezone falls back to
        America/New_York, which is fine for showing something in the menu but
        must not be mistaken for a choice: applying it to a device that has
        never set one would move a clock the user had already set correctly.
        """
        return bool(self._read_timezone())

    # "auto": picked from the network location by timeFunctions.sh once the
    # network is up. "manual": the user chose it in Time Settings and it is
    # never overwritten. A zone saved before modes existed was chosen by hand.
    TIMEZONE_MODE_KEY = "timezoneMode"

    def get_timezone_mode(self):
        shared = self._read_shared()
        mode = shared.get(self.TIMEZONE_MODE_KEY)
        if mode in ("auto", "manual"):
            return mode
        return "manual" if shared.get(self.TIMEZONE_KEY) else "auto"

    def set_timezone_mode(self, mode):
        shared = self._read_shared()
        shared[self.TIMEZONE_MODE_KEY] = mode
        self._write_shared(shared)

    def set_timezone(self, value, mode="manual"):
        shared = self._read_shared()
        shared[self.TIMEZONE_KEY] = value
        shared[self.TIMEZONE_MODE_KEY] = mode
        self._write_shared(shared)

    def play_button_press_sound(self):
        return self.config.get("playButtonPressSound", True)

    def set_play_button_press_sound(self,value):
        self.config["playButtonPressSound"] = value
        self.save_config()

    def play_bgm(self):
        return self.config.get("playBgm", True)

    def set_play_bgm(self,value):
        self.config["playBgm"] = value
        self.save_config()

    def bgm_volume(self):
        return self.config.get("bgmVolume", 10)

    def set_bgm_volume(self,value):
        self.config["bgmVolume"] = value
        self.save_config()

    def use_custom_gameswitcher_path(self):
        return self.config.get("useCustomGameSwitcherPath", True)

    def set_use_custom_gameswitcher_path(self,value):
        self.config["useCustomGameSwitcherPath"] = value
        self.save_config()

    def game_selection_only_mode_enabled(self):
        return self.config.get("gameSelectionOnlyMode", False) or self.kid_mode_enabled()

    def set_game_selection_only_mode_enabled(self,value):
        self.config["gameSelectionOnlyMode"] = value
        self.save_config()

    def simple_mode_enabled(self):
        return self.config.get("simpleMode", False)

    def set_simple_mode_enabled(self,value):
        self.config["simpleMode"] = value
        self.save_config()

    def kid_mode_enabled(self):
        return self.config.get("kidMode", False)

    def set_kid_mode_enabled(self,value,game_list=None):
        self.config["kidMode"] = value
        self.config["kidModeList"] = game_list
        self.save_config()

    def kid_mode_list(self):
        return self.config.get("kidModeList")

    def get_preferred_region(self):
        return self.config.get("preferredRegion", "USA")

    def set_preferred_region(self,value):
        self.config["preferredRegion"] = value
        self.save_config()

    def animations_enabled(self):
        return self.config.get("animationsEnabled", True)

    def set_animations_enabled(self, value):
        self.config["animationsEnabled"] = value
        self.save_config()

    def animation_speed(self, default_value):
        return self.config.get("animationSpeed", default_value)

    def set_animation_speed(self, value):
        self.config["animationSpeed"] = value
        self.save_config()

    def get_input_rate_limit_ms(self):
        return self.config.get("inputRateLimitMs", 16)

    def set_input_rate_limit_ms(self, value):
        self.config["inputRateLimitMs"] = value
        self.save_config()

    def get_touch_long_press_seconds(self):
        return self.config.get("touchLongPressSeconds", self.TOUCH_LONG_PRESS_SECONDS_DEFAULT)

    def set_touch_long_press_seconds(self, value):
        self.config["touchLongPressSeconds"] = value
        self.save_config()

    def get_touch_double_tap_seconds(self):
        return self.config.get("touchDoubleTapSeconds", self.TOUCH_DOUBLE_TAP_SECONDS_DEFAULT)

    def set_touch_double_tap_seconds(self, value):
        self.config["touchDoubleTapSeconds"] = value
        self.save_config()

    def get_touch_edge_scroll_interval_seconds(self):
        return self.config.get(
            "touchEdgeScrollIntervalSeconds",
            self.TOUCH_EDGE_SCROLL_INTERVAL_SECONDS_DEFAULT
        )

    def set_touch_edge_scroll_interval_seconds(self, value):
        self.config["touchEdgeScrollIntervalSeconds"] = value
        self.save_config()

    def get_touch_edge_scroll_margin_ratio(self):
        return self.config.get(
            "touchEdgeScrollMarginRatio",
            self.TOUCH_EDGE_SCROLL_MARGIN_RATIO_DEFAULT
        )

    def set_touch_edge_scroll_margin_ratio(self, value):
        self.config["touchEdgeScrollMarginRatio"] = value
        self.save_config()
