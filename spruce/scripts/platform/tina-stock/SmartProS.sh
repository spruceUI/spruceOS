#!/bin/sh


. "/mnt/SDCARD/spruce/scripts/platform/common64bit.sh"
. "/mnt/SDCARD/spruce/scripts/platform/tina-stock/trimui_delegate.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/cpu_control_functions.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/watchdog_launcher.sh"
. "/mnt/SDCARD/spruce/scripts/retroarch_utils.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/sleep_functions.sh"

get_config_path() {
    echo "/mnt/SDCARD/Saves/trim-ui-smart-pro-s-system.json"
}

###############################################################################

# Vibrate the device
# Usage: vibrate [duration] [--intensity Strong|Medium|Weak]
#        vibrate [--intensity Strong|Medium|Weak] [duration]
# If no duration is provided, defaults to 50ms
# If no intensity is provided, gets value from settings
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

    # "Off" is one of the four options the setting offers and it has to be
    # honoured here. Falling through leaves it to whatever follows, which on
    # some platforms drives the motor anyway and on others just makes noise.
    [ "$intensity" = "Off" ] && return 0

    case "$intensity" in
            "Weak")   echo  50 > /sys/class/motor/max_scale ;;
            "Medium") echo  75 > /sys/class/motor/max_scale ;;
            "Strong") echo 100 > /sys/class/motor/max_scale ;;
    esac
    timer=0
    echo -n 65535 > /sys/class/motor/level
    while [ $timer -lt $duration ]; do
        sleep 0.002
        timer=$(($timer + 2))
    done &
    wait
    echo -n 0 > /sys/class/motor/level
}


rgb_led() {
    rgb_led_trimui "$@"
}

# used in principal.sh
# The switch is "DIP Switch PL11" on this SoC - gpio363, not the a133p line's
# gpio243, which does not exist here. init_gpio_SmartProS leaves it commented out
# because trimui_inputd owns the pin, but that also means trimui_inputd has
# already exported it, so it can simply be read.
#
# Verified on hardware that the raw value is the same 1/0 trimui_scened hands
# scene.sh, by flipping the switch with the action set to "LED off": LEDs off
# reads 1, LEDs on reads 0.
device_get_switch_position() {
    cat /sys/class/gpio/gpio363/value 2>/dev/null
}

enable_or_disable_rgb() {
    enable_file="/sys/class/led_anim/enable"
    if ! rgb_leds_enabled; then
        chmod 777 "$enable_file" 2>/dev/null
        echo 0 > "$enable_file" 2>/dev/null
        chmod 000 "$enable_file" 2>/dev/null
    else
        chmod 777 "$enable_file" 2>/dev/null
        echo 1 > "$enable_file" 2>/dev/null
        # don't lock them back afterwards
    fi
}

# Toggle the RGB LEDs between the configured colour and off, through spruce's own
# LED system (not the stock ledc.sh, whose shmvar-based brightness is dead here).
# "Off" is a static 000000 since effect=0 only freezes the animation on its last
# colour. Reads the left LED's current colour to decide which way to flip.
toggle_led() {
    cur="$(cat /sys/class/led_anim/effect_rgb_hex_l 2>/dev/null | tr -d ' ')"
    hex="$(led_color_hex)"
    if [ "$cur" = "000000" ]; then
        rgb_led lrm12b static "$hex" &
    else
        rgb_led lrm12b static "000000" &
    fi
}

set_volume() {
    new_vol="${1:-0}" # default to mute if no value supplied
    SAVE_TO_CONFIG="${2:-true}"   # Optional 2nd arg, defaults to true

    mkdir -p /tmp/system 2>/dev/null
    echo "$new_vol" > /tmp/system/set_volume 2>/dev/null
    bt_headset_volume "$new_vol"

    if [ "$SAVE_TO_CONFIG" = true ]; then
        current_volume=$(jq -r '.vol' "$SYSTEM_JSON")

        if [ "$current_volume" -ne "$new_vol" ]; then
            save_volume_to_config_file "$new_vol"
            sed "s/\"vol\":[[:space:]]*[0-9]\+/\"vol\": $new_vol/" /mnt/UDISK/system.json > /mnt/UDISK/system.json.tmp && mv /mnt/UDISK/system.json.tmp /mnt/UDISK/system.json
        fi
    fi

}


get_volume_level() {
    jq -r '.vol' "$SYSTEM_JSON"
}

volume_down() {
    VOLUME_LV=$(get_volume_level)
    if [ $VOLUME_LV -gt 0 ] ; then
        VOLUME_LV=$((VOLUME_LV-1))
        set_volume "$(( VOLUME_LV ))"
    fi
}

volume_up() {
    VOLUME_LV=$(get_volume_level)
    if [ $VOLUME_LV -lt 20 ] ; then
        VOLUME_LV=$((VOLUME_LV+1))
        set_volume "$(( VOLUME_LV ))"
    fi
}

# A listen test heard no pop when PyUI closed its audio device and opened it again.
device_idle_release_audio() {
    return 0
}

# PyUI's settings-file watchers wait on inotify instead of a 0.2 s timer.
device_pyui_file_events() {
    return 0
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

post_pyui_exit(){
    log_message "post_pyui_exit not needed for Trim UI Smart Pro S " -v
}

compare_current_version_to_version() {
    target_version="$1"
    current_version="$(cat /etc/version 2>/dev/null)"

    [ -z "$target_version" ] && target_version="1.0.0"
    [ -z "$current_version" ] && current_version="1.0.0"

    # Split versions into components
    C_1=$(echo "$current_version" | cut -d. -f1)
    C_2=$(echo "$current_version" | cut -d. -f2)
    C_3=$(echo "$current_version" | cut -d. -f3)
    C_2=${C_2:-0}
    C_3=${C_3:-0}

    T_1=$(echo "$target_version" | cut -d. -f1)
    T_2=$(echo "$target_version" | cut -d. -f2)
    T_3=$(echo "$target_version" | cut -d. -f3)
    T_2=${T_2:-0}
    T_3=${T_3:-0}

    i=1
    while [ $i -le 3 ]; do
        eval C=\$C_$i
        eval T=\$T_$i

        if [ "$C" -gt "$T" ]; then
            echo "newer"
            return 0
        elif [ "$C" -lt "$T" ]; then
            echo "older"
            return 2
        fi
        i=$((i + 1))
    done

    echo "same"
    return 1
}


# Should the above be merged into here?
check_if_fw_needs_update() {
    check_if_fw_needs_update_trimui
}

take_screenshot() {
    screenshot_path="$1"
    /mnt/SDCARD/spruce/bin64/kmsgrab "$screenshot_path"
}

init_gpio_SmartProS() {
    #5V enable
    # echo 335 > /sys/class/gpio/export
    # echo -n out > /sys/class/gpio/gpio335/direction
    # echo -n 1 > /sys/class/gpio/gpio335/value

    #fan off
    echo 0 > /sys/class/thermal/cooling_device0/cur_state 

    #rumble motor PH12
    echo 236 > /sys/class/gpio/export
    echo -n out > /sys/class/gpio/gpio236/direction
    echo -n 0 > /sys/class/gpio/gpio236/value

    #Left/Right Pad PK12/PK16 , run in trimui_inputd
    # echo 332 > /sys/class/gpio/export
    # echo -n out > /sys/class/gpio/gpio332/direction
    # echo -n 1 > /sys/class/gpio/gpio332/value

    # echo 336 > /sys/class/gpio/export
    # echo -n out > /sys/class/gpio/gpio336/direction
    # echo -n 1 > /sys/class/gpio/gpio336/value

    #DIP Switch PL11 , run in trimui_inputd
    # echo 363 > /sys/class/gpio/export
    # echo -n in > /sys/class/gpio/gpio363/direction

    #splash rumble
    # Not awaited: the sleep must not hold up device_init.
    (
        echo 32768 > /sys/class/motor/level
        sleep 0.2
        echo 0 > /sys/class/motor/level
    ) &
}

# ssh-keygen and sshd wait for the kernel's random numbers, and rcS for them, with the launcher
# last in line. Run both in the background. sshd may then start after our /etc/passwd is
# mounted, so that has to have its sshd user. Only the stock file is changed, never one we do not know.
STOCK_SSHD_INIT_MD5="f45438ac1821f46cba9d0a292ef0194f"

background_stock_sshd() {
    _sshd_init="${1:-/etc/init.d/S50sshd}"
    case "$(md5sum "$_sshd_init" 2>/dev/null)" in
        "$STOCK_SSHD_INIT_MD5"*) ;;
        *) return 0 ;;
    esac
    _sshd_tmp="/tmp/S50sshd.$$"
    sed '/^  start)$/{n;s/start$/start \&/;}' "$_sshd_init" > "$_sshd_tmp" \
        && grep -q '^[[:space:]]*start &$' "$_sshd_tmp" \
        && replace_firmware_script "$_sshd_tmp" "$_sshd_init"
    rm -f "$_sshd_tmp"
}

device_patch_firmware_boot() {
    update_trimui_boot_launcher
    background_stock_sshd
}

GLIBC_PREPARE_PID=""

device_init_prepare() {
    /mnt/SDCARD/spruce/brick/glibc/bind.sh prepare >> /mnt/SDCARD/Saves/spruce/spruce.log 2>&1 &
    GLIBC_PREPARE_PID=$!
}

runtime_mounts_SmartProS() {

    [ -n "$GLIBC_PREPARE_PID" ] && wait "$GLIBC_PREPARE_PID"
    /mnt/SDCARD/spruce/brick/glibc/bind.sh >> /mnt/SDCARD/Saves/spruce/spruce.log 2>&1
    mount -o bind "${SPRUCE_ETC_DIR}/profile" /etc/profile &
    _mount_pids="$!"
    mount -o bind "${SPRUCE_ETC_DIR}/group" /etc/group &
    _mount_pids="$_mount_pids $!"
    mount -o bind "${SPRUCE_ETC_DIR}/passwd" /etc/passwd &
    _mount_pids="$_mount_pids $!"
    # By pid: a bare wait would also wait for the read-ahead of PyUI's files.
    wait $_mount_pids
    # Not awaited: the SDL libraries are needed only once the frontend starts.
    /mnt/SDCARD/spruce/brick/sdl2/bind.sh &
    touch /mnt/SDCARD/spruce/flip/bin/MainUI
    mount --bind /mnt/SDCARD/spruce/flip/bin/python3.10 /mnt/SDCARD/spruce/flip/bin/MainUI
}

# The kernel hard-codes timing that runs this panel at 62.94 Hz, and restores it whenever it
# enables the display. A longer vertical total gives 60.01 Hz; the back porch must not move.
set_panel_timing() {
    _dsi_vt="$(devmem 0x0550801C 32)"
    _tcon_vt="$(devmem 0x05502050 32)"
    [ "$_dsi_vt" = "0x055D0500" ] && [ "$_tcon_vt" = "0x0ABA000C" ] && return 0
    if grep -q 'lcd=er68576' /proc/cmdline && [ "$_dsi_vt" = "0x051D0500" ] && [ "$_tcon_vt" = "0x0A3A000C" ]; then
        devmem 0x0550801C 32 0x055D0500
        devmem 0x05502050 32 0x0ABA000C
        log_message "Panel timing set to 60 Hz"
        return 0
    fi
    # Everything needed to add this panel later.
    log_message "Panel timing skipped: $(grep -o 'lcd=[^ ]*' /proc/cmdline) dsi18=$(devmem 0x05508018 32) dsi1c=$_dsi_vt tcon44=$(devmem 0x05502044 32) tcon48=$(devmem 0x05502048 32) tcon4c=$(devmem 0x0550204C 32) tcon50=$_tcon_vt tcon54=$(devmem 0x05502054 32)"
}

# The stock daemons, and what must follow them. Awaited by runtime.sh before the frontend.
start_stock_services_SmartProS() {
    device_run_tsps_blobs

    # Not awaited: nothing before the first menu frame needs it.
    device_run_boot_thermal_process &

    # Install the configured switch action into /usr/trimui/scene so the physical
    # switch follows Settings -> Button Settings -> Switch action. --now also
    # adopts, once, whatever action was already installed - on the Brick line that
    # is whatever the old fn_editor app last wrote, and it outlives the SD card.
    # Its boot LED scene must land before the menu LEDs are set.
    /mnt/SDCARD/spruce/scripts/FN_Button/apply-switch-action --now &
    _switch_action_pid=$!

    echo 1 > /sys/class/speaker/mute

    tinymix set 23 1
    tinymix set 18 23
    tinymix set 26 1
    tinymix set 27 1
    tinymix set 28 1
    tinymix set 29 1
    amixer set DAC 255 # reset this to max so we're not double attenuating vol with two different mixer controls

    wait "$_switch_action_pid"
}

device_init() {
    runtime_mounts_SmartProS
    sh /mnt/SDCARD/spruce/scripts/platform/tina-stock/ensure_bash.sh

    export LD_LIBRARY_PATH="/usr/trimui/lib:/usr/lib:/lib"
    chmod a+x /usr/bin/notify

    seed_stock_system_json

    echo 1 > /sys/class/drm/card0-DSI-1/rotate
    echo 1 > /sys/class/drm/card0-DSI-1/force_rotate
    # The first userspace modeset after boot re-runs the whole panel init;
    # do it here, off the frontend's first frame.
    (
        "$(get_python_path)" /mnt/SDCARD/spruce/scripts/platform/utils/smartpros/early_panel_modeset.py >/dev/null 2>&1
        set_panel_timing
        restore_display
    ) &
    # DRM master while it runs: no other display client may start before it exits.
    DEVICE_INIT_DISPLAY_PIDS="$DEVICE_INIT_DISPLAY_PIDS $!"

    init_gpio_SmartProS


    #syslogd -S

    # PyUI reads .asoundrc once; the bluetooth.sh boot below writes it too late.
    /mnt/SDCARD/spruce/scripts/asound-setup.sh "$HOME" >/dev/null 2>&1 &
    DEVICE_INIT_WAIT_PIDS="$DEVICE_INIT_WAIT_PIDS $!"

    # load wifi and low power bluetooth modules
    (
        hwclock -s -u
        modprobe aic8800_fdrv.ko
        modprobe aic8800_btlpm.ko

        /mnt/SDCARD/spruce/scripts/bluetooth.sh boot
    ) &


    start_stock_services_SmartProS &
    DEVICE_INIT_WAIT_PIDS="$DEVICE_INIT_WAIT_PIDS $!"

    (
        # Set volume on startup by simulating button presses
        # Alternative is shared memory to keymon
        # Delay is to prevent audio pop
        sleep 3
        {
            echo 1 115 1 # Vol up pressed
            echo 1 115 0 # Vol up released
            echo 1 114 1 # Vol down pressed
            echo 1 114 0 # Vol down released
            echo 0 0 0   # tell sendevent to exit
        } | sendevent $EVENT_PATH_VOLUME 
        sleep 3
        unmute_speaker_in_stream
    ) &
}

# Writing 0 to the mute file turns the amp on at once; with no stream open, the next
# stream to close pops. Unmuting while a silent stream plays is quiet.
unmute_speaker_in_stream() {
    aplay -q -D Playback -t raw -f S16_LE -r 48000 -c 2 -s 144000 /dev/zero >/dev/null 2>&1 &
    sleep 0.3
    echo 0 > /sys/class/speaker/mute
    wait $!
}

set_event_arg_for_idlemon() {
    set_idlemon_to_pad
}

set_default_ra_hotkeys() {
        
    RA_FILE="$(platform_path "/mnt/SDCARD/Saves/ra-configs/retroarch-%s.cfg")"

    log_message "Resetting RetroArch hotkeys to Spruce defaults."

    # Update RetroArch config with default values

    update_ra_config_file_with_new_setting "$RA_FILE" \
        "input_enable_hotkey_btn = \"4\"" \
        "input_exit_emulator_btn = \"0\"" \
        "input_fps_toggle_btn = \"2\"" \
        "input_load_state_btn = \"9\"" \
        "input_menu_toggle = \"escape\"" \
        "input_menu_toggle_btn = \"3\"" \
        "input_quit_gamepad_combo = \"0\"" \
        "input_save_state_btn = \"10\"" \
        "input_screenshot_btn = \"1\"" \
        "input_shader_toggle_btn = \"11\"" \
        "input_state_slot_decrease_btn = \"13\"" \
        "input_state_slot_increase_btn = \"14\"" \
        "input_toggle_slowmotion_axis = \"+4\"" \
        "input_toggle_fast_forward_axis = \"+5\""
    

}

new_execution_loop() {
    log_message "new_execution_loop Uneeded on this device" -v
}

# 'Discharging', 'Charging', or 'Full' are possible values. Mind the capitalization.
device_get_charging_status() {
	cat "$BATTERY/status"
}

device_get_battery_percent() {
	cat "$BATTERY/capacity"
}

device_lid_open(){
    # device has no lid so it's always open
    return 1
}

device_prepare_for_ports_run() {
    log_message "device_prepare_for_ports_run uneeded on this device" -v
}

device_cleanup_after_ports_run() {
    device_delay_then_check_trimui_blobs
}

WAKE_ALARM_PATH="/sys/class/rtc/rtc0/wakealarm"

device_exit_sleep(){
    set_panel_timing
    restore_cores_online
    # Sleep turned the radio off without changing the setting, so the setting says whether WiFi was on
    if [ "$(jq -r '.wifi // 0' "$SYSTEM_JSON" 2>/dev/null)" = 1 ]; then
        for _ in 1 2 3 4 5; do
            ip link show wlan0 >/dev/null 2>&1 && break
            sleep 1
        done
    fi
    wifi_request apply --wait
    ( ( /mnt/SDCARD/spruce/scripts/bluetooth.sh apply ) & ) </dev/null >/dev/null 2>&1
    device_run_tsps_blobs
    device_run_thermal_process
    (
        # Core 0 won't offline immediately, wait a bit to get rid of it
        sleep 10
        restore_cores_online
    ) &
    clear_wake_alarm $WAKE_ALARM_PATH
}

trigger_device_sleep() {
    echo -n mem >/sys/power/state
}

device_enter_sleep() {    
    IDLE_TIMEOUT="$1"
    log_message "Entering sleep w/ IDLE_TIMEOUT of $IDLE_TIMEOUT"
    wifi_request suspend --wait
    /mnt/SDCARD/spruce/scripts/bluetooth.sh sleep

    save_cores_online
    cores_online 0
    save_sleep_info "$IDLE_TIMEOUT" || return 1
    set_wake_alarm "$IDLE_TIMEOUT" "$WAKE_ALARM_PATH" || return 1
    device_stop_thermal_process
    trigger_device_sleep
}

device_delay_then_check_trimui_blobs() {
    (
        # They seem to die ~5s after ports close
        sleep 5
        device_run_tsps_blobs
    ) &

}

# fw 1.0.2+ pwm-fan silently drops cur_state writes above user_max_state, and
# hardwareservice can lower that cap from stock settings: keep the fan range whole.
release_trimui_fan_cap() {
    max_state="$(cat /sys/class/thermal/cooling_device0/max_state 2>/dev/null)"
    [ -n "$max_state" ] || return 0
    for cap in /sys/devices/platform/soc@3000000/soc@3000000:pwm_fan/hwmon/hwmon*/user_max_state; do
        if [ -w "$cap" ]; then echo "$max_state" > "$cap"; fi
    done
}

device_run_tsps_blobs() {
    # Together, as the stock runtrimui.sh starts them, then a moment to come up.
    run_trimui_blobs "trimui_inputd trimui_scened trimui_btmanager hardwareservice" 0
    sleep 0.05
    release_trimui_fan_cap
    # again once a freshly started hardwareservice has applied its settings
    ( sleep 3; release_trimui_fan_cap ) &
}

device_prepare_for_poweroff() {
    wifi_request suspend --wait
}

device_home_button_pressed() {
    # The Smart Pro S has no Fn keys, only the top Home button (KEY_HOMEPAGE) and
    # the switch. Run the action the user picked in Settings -> Button Settings ->
    # Home button action, through the shared perform_action dispatch
    # (button_actions.sh, sourced by buttons_watchdog.sh) that the Menu button also uses.
    action="$(get_config_value '.menuOptions."Button Settings".homeAction.selected' "Game Switcher")"
    perform_action "$action"

    # perform_action leaves game-state cleanup to the caller (as the hold-home
    # path in menubutton_watchdog.sh does). Clear it only for actions that
    # actually end the game; menu/LED/screenshot leave the game running.
    case "$action" in
        "Game Switcher"|"Exit game")
            rm -f /tmp/cmd_to_run.sh
            rm -f /mnt/SDCARD/spruce/flags/lastgame.lock
            ;;
    esac
}

device_stop_thermal_process(){
    killall thermal-watchdog 2>/dev/null
    pid=$(ps -eo pid,args | grep '[a]daptive_fan.py' | awk '{print $1}')
    [ -n "$pid" ] && kill "$pid"
    echo 0 > /sys/class/thermal/cooling_device0/cur_state
}

# Checks whether Fan boost is the configured switch action; returns 0 if it is.
fan_boost_is_switch_action() {
    [ "$(get_config_value '.menuOptions."Button Settings".switchAction.selected' "")" = "Fan boost" ]
}

# Checks whether the switch reads as one of its two positions; returns 0 if it does.
switch_position_is_readable() {
    case "$(device_get_switch_position)" in
        0|1) return 0 ;;
        *) return 1 ;;
    esac
}

# Starts the thermal process at boot, unless the Fan boost switch action starts it
# for the switch's current position.
device_run_boot_thermal_process() {
    if fan_boost_is_switch_action && switch_position_is_readable; then
        return 0
    fi
    device_run_thermal_process
}

device_run_thermal_process(){
    if fan_boost_is_switch_action && [ "$(device_get_switch_position)" = "1" ]; then
        /mnt/SDCARD/spruce/scripts/FN_Button/scene-fan.sh 1
    else
        /mnt/SDCARD/spruce/smartpros/bin/update-thermal-watchdog-to-setting
    fi
}

apply_backlight() {
    eval "raw=\$SYSTEM_BACKLIGHT_LEVEL_$1"
    echo "$raw" > "$DEVICE_BACKLIGHT_PATH"
}


device_system_handles_sdcard_unmount() {
    # return 0 = true
    # return non-zero = false
    return 1 # SmartProS leaves dirty bit set?
}

device_bluetooth_supported() {
    return 0
}

# The stock bt_init.sh attaches on ttyS1, which is not this board's port.
BT_HCI_WAIT=7
device_bluetooth_radio_up() {
    [ -d /sys/class/bluetooth/hci0 ] && return 0
    echo 1 > /proc/bluetooth/sleep/btwrite
    bt_rfkill_pulse /sys/class/rfkill/rfkill0/state
    bt_spawn hciattach -n ttyAS1 aic
}

device_bluetooth_radio_down() {
    hciconfig hci0 down 2>/dev/null
    killall hciattach 2>/dev/null
    echo 0 > /proc/bluetooth/sleep/btwrite
    echo 0 > /sys/class/rfkill/rfkill0/state
}

# Named outputs as on TrimUI, so PyUI can return to the speaker: spruce_speaker is the
# stock asym by name, keeping its "Soft Volume Master" and dmix.
ASOUND_SPRUCE_PCMS=1
device_write_default_asound_rc() {
    cat > "$ASOUND_CONF" <<EOF
pcm.spruce_speaker {
    type asym
    playback.pcm "Playback"
    capture.pcm "CaptureMIC"
}
ctl.!default {
    type hw
    card audiocodec
}
EOF
}

# Strict unmount by default (SPR-MED-199). Measured 2026-09-06: the original
# single umount fails here on the fan script's python (exe on the card) and on
# hciattach/bluetoothd (cwd on the card), holders the fd-only sweep never
# sees, and falls back to a lazy detach. The strict path took the card off
# cleanly in every run of 2026-09-05/06 (USB Storage Mode session, T5-3 to
# T5-7) at a cost of a few seconds.
device_needs_strict_unmount() {
    return 0
}
