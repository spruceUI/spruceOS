#!/bin/sh
# MagicX XU10 device functions. Everything the base OS decides is in
# dArkMossCommon.sh; this file holds what is particular to this unit.

. "/mnt/SDCARD/spruce/scripts/platform/darkmoss/dArkMossCommon.sh"

# No onboard radio, as on the RG351P: Wi-Fi is a USB dongle that may be absent,
# so a radio exists only while a dongle's driver has a wireless interface.
device_has_wifi_radio() {
    for _xu10_w in /sys/class/net/*/phy80211 /sys/class/net/*/wireless; do
        [ -e "$_xu10_w" ] && return 0
    done
    return 1
}

device_wifi_is_available() {
    device_has_wifi_radio
}

# The rk817 codec switches to the jack itself (codec-hp-det in the dts), and
# there is no jack state for spruce to read, so the base's path is left alone.
apply_playback_path() {
    :
}

# idlemon's default node is event3, which is the volume keys here. The js node,
# because emulators write rumble to the event node.
set_event_arg_for_idlemon() {
    EVENT_ARG="-e $(readlink -f /dev/input/by-path/platform-xu10-joypad-joystick)"
}

device_get_charging_status() {
    if grep -qs "^1$" /sys/class/power_supply/ac/online /sys/class/power_supply/usb/online; then
        if [ "$(cat "$BATTERY/capacity" 2>/dev/null)" = "100" ]; then
            echo "Full"
        else
            echo "Charging"
        fi
    else
        echo "Discharging"
    fi
}

# xu10-joypad's own raw codes: select 8, L3 10 (see XU10.cfg's sorted
# button-index map).
set_default_ra_hotkeys() {
    RA_FILE="$(platform_path "/mnt/SDCARD/Saves/ra-configs/retroarch-%s.cfg")"

    log_message "Resetting RetroArch hotkeys to Spruce defaults."

    update_ra_config_file_with_new_setting "$RA_FILE" \
        "input_enable_hotkey_btn = \"8\"" \
        "input_exit_emulator_btn = \"0\"" \
        "input_fps_toggle_btn = \"2\"" \
        "input_load_state_btn = \"4\"" \
        "input_save_state_btn = \"5\"" \
        "input_menu_toggle = \"f1\"" \
        "input_menu_toggle_btn = \"3\"" \
        "input_quit_gamepad_combo = \"0\"" \
        "input_toggle_fast_forward_btn = \"10\"" \
        "input_screenshot_btn = \"nul\"" \
        "input_shader_toggle_btn = \"nul\"" \
        "input_state_slot_decrease_btn = \"nul\"" \
        "input_state_slot_increase_btn = \"nul\"" \
        "input_toggle_slowmotion_btn = \"nul\""
}
