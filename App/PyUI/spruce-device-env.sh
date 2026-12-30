#!/bin/sh
# The spruce side of PyUI's env-driven ENV_VAR device (main-ui/devices/env/env_var_device.py).
# launch.sh sources this when the platform cfg sets PYUI_ENV_DEVICE=true. Every variable
# EnvVarDevice reads that the cfg has not set itself is filled in from spruce's own exports:
#   SCREEN_WIDTH/HEIGHT/ROTATION      DISPLAY_WIDTH/HEIGHT/ROTATION
#   SYSTEM_CFG_PATH                   SYSTEM_JSON (DEFAULT_CFG_PATH, the seed, is the cfg's)
#   PYUI_DEVICE_NAMES                 device_names, all lines
#   CONTROLLER_EVENT_PATH             EVENT_PATH_READ_INPUTS_SPRUCE
#   CONTROLLER_KEY_MAPPINGS           the B_* button codes
#   LEFT/RIGHT_STICK_X/Y_AXIS         STICK_LEFT/UP and STICK_LEFT_2/UP_2, per DEVICE_NUM_ANALOG_STICKS
#   STICK_INVERT_X/Y                  true when STICK_LEFT/UP's value is positive
#   TOUCH_EVENT_PATH                  EVENT_PATH_TOUCH
#   POWER_KEY_WATCHER_PATH            EVENT_PATH_POWER
#   VOL_KEY_WATCHER_PATH              EVENT_PATH_VOLUME, else the pad
#   POWER_BUTTON/VOLUME_UP/DOWN_KEYCODE  B_POWER, B_VOLUP, B_VOLDOWN
#   BATTERY_PERCENT_PATH              $BATTERY/capacity, unless the cfg sets BATTERY_PERCENT_CMD
#   CHARGE_STATUS_PATH                $BATTERY/status, unless the cfg sets CHARGE_STATUS_CMD
#   SUPPORTS_WIFI                     wifi_available_on_device, unless the cfg sets CHECK_WIFI_SUPPORT_CMD
#   BACKLIGHT_CMD                     set-backlight.sh, if the device defines apply_backlight
#   APPLY_STICK_CALIBRATION           apply-stick-calibration.sh, if it defines apply_stick_calibration
#   APPLY_TIMEZONE_CMD                apply-timezone.sh, if it defines apply_system_timezone
#   VOL_UP/DOWN_CMD                   spruce/scripts/step-volume.sh up/down (volume_up/volume_down)
#   CONTRAST/SATURATION/BRIGHTNESS/HUE_CMD  set-display.sh, if it defines apply_display_<setting>
#                                     (and device_has_display_setting, when defined, agrees)
#   RGB_CMD                           the same for apply_display_rgb, given red, green and blue
#   HUE_IS_COLOR_TEMPERATURE          true where apply_display_hue sets the colour temperature
#                                     (its platform file exports it): PyUI then offers Warm
#   FW_VERSION                        device_get_fw_version, if defined
#   HAS_FFMPEG                        ffmpeg on PATH, which PyUI's image resizing runs
#   ROMS/FAVORITES/RECENTS/APPS_CONFIG/COLLECTIONS/STATE_PATH  spruce's fixed paths
# PyUI has no default for these, so the cfg sets them: POWER_OFF_CMD, REBOOT_CMD (unset: no
# reboot), CONTROLLER_EVENT_FORMAT, and STICK_DEADZONE when it has sticks (else PyUI ignores them).
# Optional, for hardware that needs it, and also the cfg's:
#   SPEAKER_AMP_CMD      given on or off: a speaker amp to switch off while the menu is silent
#   DISPLAY_LOCK_PATH    a file flocked while the boot sets up the display: PyUI waits for it
#   FREE_MEMORY_FIELD    the /proc/meminfo field CLEAR_DISPLAY_CACHE_BELOW_MB goes by (MemAvailable)
#   FONT_HEIGHT_ADJUSTMENT  pixels to add to the font heights SDL gives
#   RIGHT_STICK_INVERT_X/Y  true or false, for a right stick that runs unlike the left
#   CONTROLLER_NAME      a USB pad's evdev name: PyUI finds it by that wherever it reconnects,
#                        and reads its stick ranges from it instead of using STICK_DEADZONE
#   CONTROLLER_PROXY_PHYS  the phys of a virtual pad that stands in for it
#   VOLUME_SETTING_PATH  the volume setting is offered only while this file exists
#   TRIGGER_AXES         "L2:2:5 R2:5:5": analog triggers, each the button, its axis and the
#                        value that presses it (half of that lets it go); B_L2/B_R2 are not used
#   EXTRA_BUTTONS        "B:464": keys that are a button besides its own B_* one
#   MENU_BUTTON_CHOICES  "L3:317 R3:318": buttons that can be MENU, the default first, and
#   MENU_BUTTON_OPTION   "Section/option", the spruce-config.json setting that picks one
#   MENU_CHORD           "SELECT START": the second is MENU while the first is held
#   USB_WIFI_ADAPTER     true: Wi-Fi needs a USB adapter, and PyUI asks for one
#   AUTOMATIC_TIMEZONE   false: never take the time zone the network suggests
#   REQUIRES_SURFACE_FORMAT_CONVERSION  true if images do not load without it
#   WANTS_GLES_CONTEXT   true for a GPU driver without desktop GL
#   DOUBLE_INIT_SDL_DISPLAY  true for a display driver whose first set-up is not good
#   MAX_TEXTURE_WIDTH/HEIGHT  the largest image the display driver takes
#   BOXART_LARGE_SIZE    "400x300": the full-size box art PyUI makes, when 640x480 is too much
#   SUPPORTS_POPUP_MENU  false: no menu over the running screen
#   SUPPORTS_VOLUME      false: no volume setting or indicator
#   STOCK_SETTINGS_PATH  a Miyoo Mini firmware's settings: its keymon owns the volume, and PyUI's
#                        backlight and colours are saved there too
#   VOLUME_LEVEL_SHM     "key:index": the shared memory int where that keymon has the volume
#   PANEL_COLORS         MI_DISP: PyUI sets the colours itself, through SigmaStar's display library
#   GAME_PRELOAD         a library games are started with (LD_PRELOAD)
#   UNSET_FOR_CHILDREN   variables launch.sh sets for PyUI alone, not for what PyUI starts
#   WAIT_FOR_PID         launch.sh's: a process that must be gone before PyUI uses the display
#   CLEAR_DISPLAY_CACHE_BELOW_MB  0: keep PyUI's image cache however little memory is free

# Exports $1 with the value $2 unless the cfg already set it; an empty value stays unset.
spruce_env_default() {
    if eval "[ -n \"\${$1}\" ]"; then
        # shellcheck disable=SC2163 # exports the variable named in $1
        export "$1"
    elif [ -n "$2" ]; then
        export "$1=$2"
    fi
}

# The code in a "type code [value]" definition, when it is of type $1.
spruce_env_code() {
    case "$2" in
        "$1 "*) _rest="${2#"$1 "}"; echo "${_rest%% *}" ;;
    esac
}

# "true" when a stick definition's value is positive: its left (or up) is the positive end.
spruce_env_inverted() {
    case "$1" in
        "3 "*" "[0-9]*) echo true ;;
        "3 "*) echo false ;;
    esac
}

# The B_* codes as CONTROLLER_KEY_MAPPINGS JSON. L3 and R3 are stick clicks, so a device
# without sticks maps neither: the Brick's two codes are its Fn keys.
spruce_env_key_mappings() {
    _buttons="A:A B:B X:X Y:Y L1:L1 L2:L2 R1:R1 R2:R2 START:START SELECT:SELECT MENU:MENU HOME:HOME"
    _buttons="$_buttons UP:DPAD_UP DOWN:DPAD_DOWN LEFT:DPAD_LEFT RIGHT:DPAD_RIGHT"
    [ "${DEVICE_NUM_ANALOG_STICKS:-0}" -gt 0 ] && _buttons="$_buttons L3:L3 R3:R3"
    {
        for _button in $_buttons; do
            eval "echo \"${_button#*:} \$B_${_button%%:*}\""
        done
        for _button in $EXTRA_BUTTONS; do
            echo "${_button%%:*} 1 ${_button#*:}"
        done
    } | awk '
        function add(type, code, value, results) {
            json = json sep "{\"type\":" type ",\"code\":" code ",\"value\":" value ",\"results\":[" results "]}"
            sep = ","
        }
        function result(input, state) { return "{\"input\":\"" input "\",\"state\":\"" state "\"}" }
        # A key presses at 1 and releases at 0.
        $2 == 1 && $3 ~ /^[0-9]+$/ { add(1, $3, 1, result($1, "PRESS")); add(1, $3, 0, result($1, "RELEASE")) }
        # An axis button presses at its value; 0 releases every button on that axis. So does a
        # press the others, since a hat can go from one end to the other without a 0 in between.
        $2 == 3 && $3 ~ /^[0-9]+$/ && $4 ~ /^-?[0-9]+$/ && $4 != 0 {
            n++; name[n] = $1; axis[n] = $3; at[n] = $4
            prefix = ($3 in released) ? released[$3] "," : ""
            released[$3] = prefix result($1, "RELEASE")
        }
        END {
            for (i = 1; i <= n; i++) {
                results = ""
                for (j = 1; j <= n; j++)
                    if (axis[j] == axis[i] && at[j] != at[i]) results = results result(name[j], "RELEASE") ","
                add(3, axis[i], at[i], results result(name[i], "PRESS"))
            }
            for (code in released) add(3, code, 0, released[code])
            print "[" json "]"
        }'
}

spruce_env_default SCREEN_WIDTH "$DISPLAY_WIDTH"
spruce_env_default SCREEN_HEIGHT "$DISPLAY_HEIGHT"
spruce_env_default SCREEN_ROTATION "$DISPLAY_ROTATION"
spruce_env_default SYSTEM_CFG_PATH "$SYSTEM_JSON"
spruce_env_default AUDIO_PLAYER "SDL2"
spruce_env_default PYUI_DEVICE_NAMES "$(device_names | tr '\n' ',' | sed 's/,$//')"

spruce_env_default CONTROLLER_EVENT_PATH "$EVENT_PATH_READ_INPUTS_SPRUCE"
spruce_env_default CONTROLLER_KEY_MAPPINGS "$(spruce_env_key_mappings)"
if [ "${DEVICE_NUM_ANALOG_STICKS:-0}" -ge 1 ]; then
    spruce_env_default LEFT_STICK_X_AXIS "$(spruce_env_code 3 "$STICK_LEFT")"
    spruce_env_default LEFT_STICK_Y_AXIS "$(spruce_env_code 3 "$STICK_UP")"
    spruce_env_default STICK_INVERT_X "$(spruce_env_inverted "$STICK_LEFT")"
    spruce_env_default STICK_INVERT_Y "$(spruce_env_inverted "$STICK_UP")"
fi
if [ "${DEVICE_NUM_ANALOG_STICKS:-0}" -ge 2 ]; then
    spruce_env_default RIGHT_STICK_X_AXIS "$(spruce_env_code 3 "$STICK_LEFT_2")"
    spruce_env_default RIGHT_STICK_Y_AXIS "$(spruce_env_code 3 "$STICK_UP_2")"
fi
spruce_env_default POWER_KEY_WATCHER_PATH "$EVENT_PATH_POWER"
spruce_env_default TOUCH_EVENT_PATH "$EVENT_PATH_TOUCH"
spruce_env_default VOL_KEY_WATCHER_PATH "${EVENT_PATH_VOLUME:-$EVENT_PATH_READ_INPUTS_SPRUCE}"
spruce_env_default POWER_BUTTON_KEYCODE "$(spruce_env_code 1 "$B_POWER")"
spruce_env_default VOLUME_UP_KEYCODE "$(spruce_env_code 1 "$B_VOLUP")"
spruce_env_default VOLUME_DOWN_KEYCODE "$(spruce_env_code 1 "$B_VOLDOWN")"

# A cfg command (get-device-status.sh) replaces the file read or the answer fixed at launch.
if [ -n "$BATTERY" ]; then
    [ -n "$BATTERY_PERCENT_CMD" ] || spruce_env_default BATTERY_PERCENT_PATH "$BATTERY/capacity"
    [ -n "$CHARGE_STATUS_CMD" ] || spruce_env_default CHARGE_STATUS_PATH "$BATTERY/status"
fi
if [ -n "$CHECK_WIFI_SUPPORT_CMD" ]; then
    :
elif wifi_available_on_device; then
    spruce_env_default SUPPORTS_WIFI "true"
else
    spruce_env_default SUPPORTS_WIFI "false"
fi

# The Volume row steps through the device's own volume_up/volume_down, which every platform defines.
spruce_env_default VOL_UP_CMD "/mnt/SDCARD/spruce/scripts/step-volume.sh up"
spruce_env_default VOL_DOWN_CMD "/mnt/SDCARD/spruce/scripts/step-volume.sh down"

# Hardware goes through PyUI's action scripts, for the hooks this device's functions define.
command -v apply_backlight >/dev/null 2>&1 &&
    spruce_env_default BACKLIGHT_CMD "/mnt/SDCARD/App/PyUI/set-backlight.sh"
for _setting in contrast saturation brightness hue rgb; do
    command -v "apply_display_$_setting" >/dev/null 2>&1 || continue
    # A device may define this hook, for a panel that has only some of them.
    ! command -v device_has_display_setting >/dev/null 2>&1 || device_has_display_setting "$_setting" &&
        spruce_env_default "$(echo "$_setting" | tr a-z A-Z)_CMD" "/mnt/SDCARD/App/PyUI/set-display.sh $_setting"
done
command -v apply_stick_calibration >/dev/null 2>&1 &&
    spruce_env_default APPLY_STICK_CALIBRATION "/mnt/SDCARD/App/PyUI/apply-stick-calibration.sh"
command -v apply_system_timezone >/dev/null 2>&1 &&
    spruce_env_default APPLY_TIMEZONE_CMD "/mnt/SDCARD/App/PyUI/apply-timezone.sh"
command -v device_get_fw_version >/dev/null 2>&1 &&
    spruce_env_default FW_VERSION "$(device_get_fw_version)"

command -v ffmpeg >/dev/null 2>&1 && spruce_env_default HAS_FFMPEG "true"
spruce_env_default CLEAR_DISPLAY_CACHE_BELOW_MB "100"
spruce_env_default ROMS_PATH "/mnt/SDCARD/Roms/"
spruce_env_default FAVORITES_PATH "/mnt/SDCARD/Saves/pyui-favorites.json"
spruce_env_default RECENTS_PATH "/mnt/SDCARD/Saves/pyui-recents.json"
spruce_env_default APPS_CONFIG_PATH "/mnt/SDCARD/Saves/pyui-apps.json"
spruce_env_default COLLECTIONS_PATH "/mnt/SDCARD/Collections/"
spruce_env_default STATE_PATH "/mnt/SDCARD/Saves/pyui-state.json"

unset _button _buttons _rest _setting

spruce_env_default ROM_SETUP "MIYOO"
