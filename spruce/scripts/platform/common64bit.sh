#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"


get_python_path() {
    echo "$SPRUCE_ROOT/spruce/flip/bin/python3.10"
}

device_wifi_is_available() {
    return 0 # True
}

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

send_menu_button_to_retroarch() {
    if pgrep "ra64.universal" >/dev/null || pgrep "ra32.universal" >/dev/null; then
        echo "MENU_TOGGLE" | netcat -u -w0.1 127.0.0.1 55355
    elif pgrep -f "retroarch" >/dev/null; then
        echo "MENU_TOGGLE" | netcat -u -w0.1 127.0.0.1 55355
    elif pgrep -f "PPSSPPSDL" >/dev/null; then
        send_virtual_key_L3
    fi
    # PICO8 has no in-game menu and
    # NDS has 2 in-game menus that are activated by hotkeys with menu button short tap
}

get_sftp_service_name() {
    echo "sftpgo"
}

get_ssh_service_name() {
    echo "dropbearmulti"
}

turn_off_screen() {
    log_message "turn_off_screen() not implemented for $PLATFORM ." -v
}

work_led_off() {
    log_message "work_led_off() not implemented for $PLATFORM ." -v
}

work_led_on() {
    log_message "work_led_on() not implemented for $PLATFORM ." -v
}
