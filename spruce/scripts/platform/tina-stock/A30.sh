#!/bin/sh

export EVENT_PATH_JOYPAD="/dev/input/event4"
export EVENT_PATH_KEYBOARD="/dev/input/event3"

. "/mnt/SDCARD/spruce/scripts/platform/common32bit.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/cpu_control_functions.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/watchdog_launcher.sh"
. "/mnt/SDCARD/spruce/scripts/retroarch_utils.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/sleep_functions.sh"

get_config_path() {
    # Return the full path
    echo "/mnt/SDCARD/Saves/a30-system.json"
}

set_overclock() {
    if ! flag_check "setting_cpu"; then
        oc_freq="$(get_config_value '.menuOptions."System Settings".overclockSpeedA30.selected' "1344")"

        flag_add "setting_cpu" --tmp
        cores_online "$DEVICE_MAX_CORES_ONLINE"
        unlock_governor 2>/dev/null
        /mnt/SDCARD/spruce/a30/setcpu/utils "performance" 4 $oc_freq 384 1080 1
        lock_governor 2>/dev/null
        log_message "CPU Mode now locked to OVERCLOCK" -v
        flag_remove "setting_cpu"
    fi
}

vibrate() {
    duration=50
    intensity="$(get_config_value '.menuOptions."System Settings".rumbleIntensity.selected' "Medium")"

    # Parse arguments in any order
    while [ $# -gt 0 ]; do
        case "$1" in
        --intensity)
            shift
            intensity="$1"
            ;;
        [0-9]*)
            duration="$1"
            ;;
        esac
        shift
    done
    if [ "$intensity" = "Strong" ]; then    # 100% duty cycle
        echo "$duration" >/sys/devices/virtual/timed_output/vibrator/enable
    elif [ "$intensity" = "Medium" ]; then  # 83% duty cycle
        timer=0
        while [ $timer -lt $duration ]; do
            echo 5 >/sys/devices/virtual/timed_output/vibrator/enable
            sleep 0.006
            timer=$(($timer + 6))
        done &
    elif [ "$intensity" = "Weak" ]; then    # 75% duty cycle
        timer=0
        while [ $timer -lt $duration ]; do
            echo 3 >/sys/devices/virtual/timed_output/vibrator/enable
            sleep 0.004
            timer=$(($timer + 4))
        done &
    else
        log_message "this is where I'd put my vibration... IF I HAD ONE"
    fi

    echo 0 >/sys/devices/virtual/timed_output/vibrator/enable

}


rgb_led() {
    [ -n "$6" ] && echo "$6" > "$LED_PATH/trigger"
    return 0
}

# used in principal.sh
enable_or_disable_rgb() {
    log_message "No RGB on A30" -v
}

enter_sleep() {
    log_message "Entering sleep."
    echo -n mem >/sys/power/state
}

trigger_device_sleep() {
    enter_sleep
}

get_current_volume() {
    amixer get 'Soft Volume Master' | sed -n 's/.*Front Left: *\([0-9]*\).*/\1/p' | tr -d '[]%'
}

set_volume() {
    VOLUME_LV="${1:-0}"
    SAVE_TO_CONFIG="${2:-true}"

    [ "$VOLUME_LV" -lt 0 ] && VOLUME_LV=0
    [ "$VOLUME_LV" -gt 20 ] && VOLUME_LV=20

    _set_volume "$VOLUME_LV" "$SAVE_TO_CONFIG"
}

new_execution_loop() {
    log_message "Not needed for A30: new_execution_loop" -v
}

setup_for_retroarch(){
    export CORE_DIR="$RA_DIR/.retroarch/cores"

	if [ -f "$EMU_DIR/${CORE}_libretro.so" ]; then
		export CORE_PATH="$EMU_DIR/${CORE}_libretro.so"
	else
		export CORE_PATH="$CORE_DIR/${CORE}_libretro.so"
	fi

    echo "$RA_BIN"
}


# TODO this is actually dependent on which emulator is being used
# and cannot be generically done
# Send L3 and R3 press event, this would toggle in-game and pause in RA
# or toggle in-game menu in PPSSPP
send_virtual_key_L3R3() {
    {
        echo $B_MENU 0 # MENU up
        echo $B_L3 1 # L3 down
        echo $B_R3 1 # R3 down
        sleep 0.1
        echo $B_R3 0 # R3 up
        echo $B_L3 0 # L3 up
        echo 0 0 0   # tell sendevent to exit
    } | sendevent $EVENT_PATH_SEND_TO_RA_AND_PPSSPP
}

send_virtual_key_L3() {
    {
        echo $B_MENU 0 # MENU up
        echo $B_L3 1 # L3 down
        sleep 0.1
        echo $B_L3 0 # L3 up
        echo 0 0 0   # tell sendevent to exit
    } | sendevent $EVENT_PATH_SEND_TO_RA_AND_PPSSPP
}

send_menu_button_to_retroarch() {
    if pgrep -f "PPSSPPSDL" >/dev/null; then
        send_virtual_key_L3
    fi
    # ra32.a30 handles menu toggle via its own input system
    # PICO8 has no in-game menu and
    # NDS has 2 in-game menus that are activated by hotkeys with menu button short tap
}

prepare_for_pyui_launch(){
    killall -q -USR2 joystickinput  # this allows joystick to be used as DPAD in MainUI
}

post_pyui_exit(){
    killall -q -USR1 joystickinput   # return the stick to being a stick
}

# Apply a jq filter to $SYSTEM_JSON. Each call writes to a temp file of its own,
# made beside the JSON so the mv stays a rename on the same card. A shared
# "$SYSTEM_JSON.tmp" let two writers at once (a held hotkey's background loop
# and the next key press, say) truncate or move each other's half-written
# file, which left a30-system.json empty or broken (#2198). An empty result
# is never moved over the file.
_update_system_json() {
    _sys_json_tmp=$(mktemp "$SYSTEM_JSON.XXXXXX") || return 1
    if jq "$1" "$SYSTEM_JSON" > "$_sys_json_tmp" && [ -s "$_sys_json_tmp" ]; then
        mv "$_sys_json_tmp" "$SYSTEM_JSON"
    else
        rm -f "$_sys_json_tmp"
        return 1
    fi
}

A30_notify_about_FW_update_if_needed(){
    FW_ICON="/mnt/SDCARD/Themes/SPRUCE/icons/app/firmwareupdate.png"

    # A30's firmware check
    VERSION=$(cat /usr/miyoo/version)
    if [ "$VERSION" -lt 20240713100458 ]; then
        log_message "Detected firmware version $VERSION, turning off wifi and suggesting update"
        _update_system_json '.wifi = 0'
        display_image_and_text "$FW_ICON" 35 25 "Visit the App section from the main menu to update your firmware to the latest version. It fixes the A30's Wi-Fi issues!" 75
        sleep 5
    fi
}


# Should the above be merged into here?
check_if_fw_needs_update() {
    VERSION="$(cat /usr/miyoo/version)"
    [ "$VERSION" -ge "$TARGET_FW_VERSION" ] && echo "false" || echo "true"
}

take_screenshot() {
    screenshot_path="$1"
    /mnt/SDCARD/spruce/a30/screenshot.sh "$screenshot_path"
}

WAKE_ALARM_PATH="/sys/class/rtc/rtc0/wakealarm"
DISPLAY_ENHANCE_PATH="/sys/devices/virtual/disp/disp/attr/enhance"
EMULATORS="ra32.a30 retroarch drastic32 PPSSPPSDL_A30 MainUI scummvm.a30 OpenBOR_mod OpenBOR_new mupen64plus"
pause_emulators() {
    for EMU in $EMULATORS; do
        if killall -q -19 "$EMU" 2>/dev/null; then
            log_message "$EMU was paused"
            break
        fi
    done
}

unpause_emulators() {
    for EMU in $EMULATORS; do
        if killall -q -18 "$EMU" 2>/dev/null; then
            log_message "$EMU was unpaused"
            break
        fi
    done
}

device_enter_sleep() {
    pause_emulators
    sleep 0.5
    # Kill exclusive getevent to prevent buffered wake button events
    # from causing a re-sleep loop. The power watchdog's outer loop
    # will restart getevent fresh after sleep_helper exits.
    if [ "$(device_uses_pseudo_sleep)" != "true" ]; then
        kill $(pgrep -f "getevent.*-exclusive") 2>/dev/null
        sleep 0.3
    fi

    IDLE_TIMEOUT="$1"
    log_message "Entering sleep w/ IDLE_TIMEOUT of $IDLE_TIMEOUT"

    save_sleep_info "$IDLE_TIMEOUT" || return 1
    set_wake_alarm "$IDLE_TIMEOUT" "$WAKE_ALARM_PATH" || return 1
    sync
    trigger_device_sleep
}

device_exit_sleep() {
    if [ "$(device_woke_via_timer)" != "true" ] && [ -e "$DISPLAY_ENHANCE_PATH" ]; then
        ENHANCE_SETTINGS=$(cat "$DISPLAY_ENHANCE_PATH" 2>/dev/null)
        [ -n "$ENHANCE_SETTINGS" ] && echo "$ENHANCE_SETTINGS" > "$DISPLAY_ENHANCE_PATH" 2>/dev/null
    fi

    pyui_audio_reopen
    clear_wake_alarm "$WAKE_ALARM_PATH"
    # Suspend switches the codec DAC mixer inputs off; nothing turns them back on.
    amixer cset name='DACL Mixer AIF1DA0L Switch' on >/dev/null 2>&1
    amixer cset name='DACR Mixer AIF1DA0R Switch' on >/dev/null 2>&1
    unpause_emulators
}

device_lid_open() {
    return 1
}

device_wifi_is_available() {
    return 0 # True
}

device_uses_pseudo_sleep() {
    echo "false"
}

device_specific_wake_from_sleep() {
    log_message "nothing to do" -v
}


runtime_mounts_A30() {
    mkdir -p /var/lib/alsa
    mount -o bind "/mnt/SDCARD/miyoo/var/lib" /var/lib &
    mount -o bind /mnt/SDCARD/miyoo/lib /usr/miyoo/lib &
    mount -o bind "${SPRUCE_ETC_DIR}/profile" /etc/profile &
    mount -o bind "${SPRUCE_ETC_DIR}/group" /etc/group &
    mount -o bind "${SPRUCE_ETC_DIR}/passwd" /etc/passwd &
    /mnt/SDCARD/spruce/a30/sdl2/bind.sh &
    wait
    touch /mnt/SDCARD/spruce/bin/python/bin/MainUI
    mount --bind /mnt/SDCARD/spruce/bin/python/bin/python3.10 /mnt/SDCARD/spruce/bin/python/bin/MainUI
}

device_init() {
    runtime_mounts_A30

    echo L,L2,R,R2,X,A,B,Y > /sys/module/gpio_keys_polled/parameters/button_config
    nice -n -18 sh -c '/etc/init.d/sysntpd stop && /etc/init.d/ntpd stop' > /dev/null 2>&1  # Stop NTPD
    killall MtpDaemon 2>/dev/null
    killall -9 main ### SUPER important in preventing .tmp_update suicide
    alsactl nrestore &

    # Restore the saved backlight level (level 5 before the json exists)
    _system_backlight_level=$(_map_backlight_to_system_value "$(get_pyui_config_value '.backlight' 5 2>/dev/null)")
    echo "${_system_backlight_level:-$SYSTEM_BACKLIGHT_LEVEL_5}" > "$DEVICE_BACKLIGHT_PATH"

    # rename ttyS0 to ttyS2 so that PPSSPP cannot read the joystick raw data
    mv /dev/ttyS0 /dev/ttyS2

    # create virtual joypad from keyboard input, it should create /dev/input/event4 system file
    cd "/mnt/SDCARD/spruce/bin"
    ./joypad $EVENT_PATH_KEYBOARD &
    /mnt/SDCARD/spruce/scripts/platform/utils/a30/autoReloadCalibration.sh &
}

launch_startup_watchdogs(){
    launch_common_startup_watchdogs_v2 "false"
}

set_event_arg_for_idlemon() {
    log_message "nothing to do" -v
}

set_default_ra_hotkeys() {
        
    RA_FILE="$(platform_path "/mnt/SDCARD/Saves/ra-configs/retroarch-%s.cfg")"

    log_message "Resetting RetroArch hotkeys to Spruce defaults."

    # Update RetroArch config with default values

    update_ra_config_file_with_new_setting "$RA_FILE" \
        "input_enable_hotkey = \"rctrl\"" \
        "input_exit_emulator = \"ctrl\"" \
        "input_fps_toggle = \"alt\"" \
        "input_load_state = \"tab\"" \
        "input_menu_toggle = \"shift\"" \
        "input_menu_toggle_btn = \"nul\"" \
        "input_quit_gamepad_combo = \"0\"" \
        "input_save_state = \"backspace\"" \
        "input_screenshot = \"space\"" \
        "input_shader_toggle = \"up\"" \
        "input_state_slot_decrease = \"left\"" \
        "input_state_slot_increase = \"right\"" \
        "input_toggle_slowmotion = \"e\"" \
        "input_toggle_fast_forward = \"t\""
}

save_volume_to_config_file() {
    VOLUME_LV=$1
    _update_system_json ".vol = $VOLUME_LV"
}

_set_volume() {
    VOLUME_LV="$1"
    SAVE_TO_CONFIG="${2:-true}"
    VOLUME_RAW=$(( (VOLUME_LV * 255 + 10) / 20 ))
    log_message "Setting volume to ${VOLUME_RAW}"
    amixer set 'Soft Volume Master' "$VOLUME_RAW" > /dev/null

    if [ "$SAVE_TO_CONFIG" = true ]; then
        save_volume_to_config_file "$VOLUME_LV"
    fi
}

volume_down() {
    VOLUME_LV=$(get_volume_level)
    # if value greater than zero
    if [ $VOLUME_LV -gt 0 ] ; then
        VOLUME_LV=$((VOLUME_LV-1))
        set_volume "$VOLUME_LV"
    fi
}

volume_up() {
    VOLUME_LV=$(get_volume_level)
    # if value less than 20
    if [ $VOLUME_LV -lt 20 ] ; then
        VOLUME_LV=$((VOLUME_LV+1))
        set_volume "$VOLUME_LV"
    fi
}

get_volume_level() {
    jq -r '.vol' "$SYSTEM_JSON"
}


# 'Discharging', 'Charging', or 'Full' are possible values. Mind the capitalization.
device_get_charging_status() {
	cat "$BATTERY/status"
}

device_get_battery_percent() {
	cat "$BATTERY/capacity"
}

device_system_handles_sdcard_unmount() {
    # return 0 = true
    # return non-zero = false
    return 1 # A30 leaves dirty bit set?
}

# Strict unmount: udhcpc, joypad, joystickinput, getevent and inotifywait hold
# the card by cwd/exe, so the fd-only sweep left every umount to the lazy path.
device_needs_strict_unmount() {
    return 0
}

work_led_off() {
    echo 0 >${LED_PATH}/brightness
}

work_led_on() {
    echo 1 >${LED_PATH}/brightness
}

_map_backlight_to_system_value() {
    case $1 in
        0) echo $SYSTEM_BACKLIGHT_LEVEL_0 ;;
        1) echo $SYSTEM_BACKLIGHT_LEVEL_1 ;;
        2) echo $SYSTEM_BACKLIGHT_LEVEL_2 ;;
        3) echo $SYSTEM_BACKLIGHT_LEVEL_3 ;;
        4) echo $SYSTEM_BACKLIGHT_LEVEL_4 ;;
        5) echo $SYSTEM_BACKLIGHT_LEVEL_5 ;;
        6) echo $SYSTEM_BACKLIGHT_LEVEL_6 ;;
        7) echo $SYSTEM_BACKLIGHT_LEVEL_7 ;;
        8) echo $SYSTEM_BACKLIGHT_LEVEL_8 ;;
        9) echo $SYSTEM_BACKLIGHT_LEVEL_9 ;;
        10) echo $SYSTEM_BACKLIGHT_LEVEL_10 ;;
        *) ;;
    esac
}

device_backlight_down() {
    _backlight_level=$(get_pyui_config_value '.backlight' 5)
    if [ "$_backlight_level" -gt 0 ] ; then
        _backlight_level=$((_backlight_level-1))
        _system_backlight_level=$(_map_backlight_to_system_value "$_backlight_level")
        echo "$_system_backlight_level" > "$DEVICE_BACKLIGHT_PATH"
        _update_system_json ".backlight = $_backlight_level"
    fi
}

device_backlight_up() {
    _backlight_level=$(get_pyui_config_value '.backlight' 5)
    if [ "$_backlight_level" -lt 10 ] ; then
        _backlight_level=$((_backlight_level+1))
        _system_backlight_level=$(_map_backlight_to_system_value "$_backlight_level")
        echo "$_system_backlight_level" > "$DEVICE_BACKLIGHT_PATH"
        _update_system_json ".backlight = $_backlight_level"
    fi
}

turn_off_screen() {
    echo 0 > "$DEVICE_BACKLIGHT_PATH"
}