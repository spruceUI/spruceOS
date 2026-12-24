#!/bin/sh

# Intended to be sourced by helperFunctions.sh but NOT anywhere else
# It relies on functions inside helperFunctions.sh to operate properly
# (Not everything was cleanly broken apart since this is a refactor, in the future
#  we can try to make the file import chain cleaner)

. "/mnt/SDCARD/spruce/scripts/platform/common64bit.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/rumble.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/cpu_control_functions.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/watchdog_launcher.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/rk817_pmic.sh"
. "/mnt/SDCARD/spruce/scripts/retroarch_utils.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/sleep_functions.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/usb_wifi_dongle.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/miyoo/miyoo_lcd_frequency.sh"

get_config_path() {
    echo "/mnt/SDCARD/Saves/flip-system.json"
}

###############################################################################

# Vibrate the device
# Usage: vibrate [duration] [--intensity Strong|Medium|Weak]
#        vibrate [--intensity Strong|Medium|Weak] [duration]
# If no duration is provided, defaults to 50ms
# If no intensity is provided, gets value from settings
vibrate() {
    rumble_gpio "$@"
}


# ---------------------------------------------------------------------------
# rgb_led <zones> <effect> [color] [duration_ms] [cycles] [A30/Flip led trigger]
#
# Controls RGB LEDs on TrimUI Brick / Smart Pro.
#
# PARAMETERS:
#   <zones>        A string containing any combination of: l r m 1 2
#                  (order does not matter)
#                  Zones resolve to:
#                     l  → left LED
#                     r  → right LED
#                     m  → middle LED
#                     1  → front LED f1
#                     2  → front LED f2
#                  Example: "lrm12b", "m1", "r2", "l"
#
#   <effect>       One of the following keywords or numeric equivalents:
#                     0 | off | disable      → off
#                     1 | linear | rise      → linear rise
#                     2 | breath*            → breathing pattern
#                     3 | sniff              → "sniff" animation
#                     4 | static | on        → solid color
#                     5 | blink*1            → blink pattern 1
#                     6 | blink*2            → blink pattern 2
#                     7 | blink*3            → blink pattern 3
#
#   [color]        Hex RGB color (default: "FFFFFF")
#
#   [duration_ms]  Animation duration in milliseconds (default: 1000)
#
#   [cycles]       Number of animation cycles (default: 1)
#
#   [led trigger]  none battery-charging-or-full battery-charging battery-full 
#                  battery-charging-blink-full-solid usb-online ac-online 
#                  timer heartbeat gpio default-on mmc1 mmc0
#
#
# EXAMPLES:
#   rgb_led lrm breathe FF8800 2000 3 heartbeat
#   rgb_led m2 blink1 00FFAA
#   rgb_led 12 static
#   rgb_led r off
# ---------------------------------------------------------------------------

rgb_led() {
    [ -n "$6" ] && echo "$6" > "$LED_PATH/trigger"
    return 0
}


# used in principal.sh
enable_or_disable_rgb() {
    log_message "rgb led not supported on miyoo flip"
}


are_headphones_plugged_in() {
    gpio_path="/sys/class/gpio/gpio150/value"

    if [ ! -f "$gpio_path" ]; then
        return 1  # false (not plugged in)
    fi

    value=$(cat "$gpio_path" 2>/dev/null | tr -d '[:space:]')

    if [ "$value" = "0" ]; then
        return 0  # true (plugged in)
    else
        return 1  # false
    fi
}


# The stored level (.vol, 0..20), always a number: a missing key, damaged json
# or failing jq must not hand "null" to the arithmetic callers.
get_volume_level() {
    stored_level="$(jq -r '.vol // 0' "$SYSTEM_JSON" 2>/dev/null)"
    case "$stored_level" in
        ''|*[!0-9]*) stored_level=0 ;;
    esac
    printf '%s\n' "$stored_level"
}

# Route and gain for a non-zero level: $1 = Playback Path (2 SPK, 3 HP), $2 = SPK Volume.
# A route write lands on the driver's raw stored gain: open it from OFF, parked at the minimum.
flip_apply_route_and_gain() {
    wanted_route="$1"
    gain="$2"
    current_route=$(amixer cget numid=2 2>/dev/null | sed -n 's/.*: values=//p')
    if [ "$current_route" = "$wanted_route" ]; then
        amixer cset numid=5 "$gain" >/dev/null 2>&1
    else
        park=100
        [ "$gain" -eq 100 ] && park=95
        printf 'cset numid=2 0\ncset numid=5 %s\ncset numid=2 %s\ncset numid=5 %s\n' \
            "$park" "$wanted_route" "$gain" | amixer -s >/dev/null 2>&1
    fi
}

set_volume() {
    VOLUME_LV="$1"
    SAVE_TO_CONFIG="${2:-true}"   # Optional 2nd arg, defaults to true
    VOLUME_RAW=$(( VOLUME_LV * 5 ))
    log_message "Setting volume to ${VOLUME_RAW}"


    if [ "$VOLUME_RAW" -eq 0 ]; then
        amixer sset "Playback Path" "OFF" >/dev/null 2>&1
    else
        if are_headphones_plugged_in; then
            flip_apply_route_and_gain 3 "$VOLUME_RAW"
        else
            flip_apply_route_and_gain 2 "$VOLUME_RAW"
        fi
    fi
    bt_headset_volume "$VOLUME_LV"
    usb_audio_follow_volume "$VOLUME_LV"

    # Call save_volume_to_config_file only if SAVE_TO_CONFIG is true
    if [ "$SAVE_TO_CONFIG" = true ]; then
        save_volume_to_config_file "$VOLUME_LV"
    fi
}

# Codec reset after suspend: OFF forces the power-up the driver skips on resume,
# then set_volume re-applies the stored level and opens the route safely.
fix_sleep_sound_bug() {
    config_volume=$(get_volume_level)

    log_message "Restoring volume to ${config_volume}"
    amixer cset numid=2 0
    amixer cset numid=5 0
    set_volume "$(( config_volume ))"
}

# Jack-edge handler behind spruce/flip/mixer_watchdog.sh: the mute must hold while
# sleep_helper's marker exists, but the edge is the only one, so wait it out, then apply.
SLEEP_HELPER_MARKER="${SLEEP_HELPER_MARKER:-/tmp/sleep_helper_started}"

reapply_volume_on_jack_edge() {
    sleep 0.3    # the jack contacts bounce for a few ms: read them once settled
    waited=0
    while [ -e "$SLEEP_HELPER_MARKER" ]; do
        if [ "$waited" -ge 30 ]; then
            log_message "mixer watchdog: jack changed while sleep_helper owns the volume; leaving the mute alone" -v
            return 0
        fi
        sleep 0.2
        waited=$((waited + 1))
    done
    set_volume "$(( $(get_volume_level) ))"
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


WAKE_ALARM_PATH="/sys/class/rtc/rtc0/wakealarm"
SLEEP_CHARGER_SETTLE_SECONDS=3

trigger_device_sleep() {
    echo deep >/sys/power/mem_sleep
    echo -n mem >/sys/power/state
}

device_enter_sleep() {
    IDLE_TIMEOUT="$1"
    log_message "Entering sleep w/ IDLE_TIMEOUT of $IDLE_TIMEOUT"

    # The onboard radio rides through the suspend as it always has. A USB
    # dongle's driver does not: remember it, drop the clients bound to its
    # wlan0 and unload it; enable_wifi reloads it on the way back once the
    # dongle has re-enumerated (usb_wifi_wait_after_resume).
    if usb_wifi_dongle_active; then
        usb_wifi_note_sleep
        usb_wifi_stop_clients
        usb_wifi_tear_down
    fi
    save_sleep_info "$IDLE_TIMEOUT" || return 1
    set_wake_alarm "$IDLE_TIMEOUT" "$WAKE_ALARM_PATH" || return 1
    trigger_device_sleep
}

device_exit_sleep() {
    fix_sleep_sound_bug
    flip_apply_lcd_frequency
    echo 0 >"$WAKE_ALARM_PATH" 2>/dev/null
    # A dongle that was the radio gets a bounded wait to re-enumerate, then the
    # system json decides whether WiFi comes back (the boot path's rule).
    if usb_wifi_wait_after_resume; then
        wifi_request apply --wait
    fi
}

device_lid_sensor_ready() {
    [ -e "/sys/devices/platform/hall-mh248/hallvalue" ]
}

device_lid_open(){
    head -c 1 "/sys/devices/platform/hall-mh248/hallvalue" 2>/dev/null
}

get_current_volume() {
    amixer get 'SPK' | sed -n 's/.*Mono: *\([0-9]*\).*/\1/p' | tr -d '[]%'
}

setup_for_retroarch(){
			
    if [ "$CORE" = "easyrpg" ]; then
		export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:$EMU_DIR/lib-Flip
	elif [ "$CORE" = "yabasanshiro" ]; then
		export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:$EMU_DIR/lib64
	fi
	if [ "$RA_BIN" = "ra32.universal" ]; then
		export CORE_DIR="$RA_DIR/.retroarch/cores"
		export LD_LIBRARY_PATH="/usr/lib32:$LD_LIBRARY_PATH"
	else
		export CORE_DIR="$RA_DIR/.retroarch/cores64"
	fi

	if [ -f "$EMU_DIR/${CORE}_libretro.so" ]; then
		export CORE_PATH="$EMU_DIR/${CORE}_libretro.so"
	else
		export CORE_PATH="$CORE_DIR/${CORE}_libretro.so"
	fi

    echo "$RA_BIN"
}


send_virtual_key_L3() {
    {
        echo $B_MENU 0 # MENU up
        echo $B_L3 1 # L3 down
        sleep 0.1
        echo $B_L3 0 # L3 up
        echo 0 0 0   # tell sendevent to exit
    } | sendevent $EVENT_PATH_READ_INPUTS_SPRUCE
}

launch_startup_watchdogs(){
    launch_common_startup_watchdogs_v2 "true"

    # Why do we need this on flip? What exactly does it do?
    # The name is kinda confusing. I think it monitors for headphones?
    stop_running_watchdog /mnt/SDCARD/spruce/flip/mixer_watchdog.sh
    /mnt/SDCARD/spruce/flip/mixer_watchdog.sh &

    # USB WiFi dongle hot-plug (utils/usb_wifi_dongle.sh); Flip.cfg opts in.
    stop_running_watchdog /mnt/SDCARD/spruce/scripts/usb_wifi_watchdog.sh
    if [ -n "$WIFI_USB_MODULES_DIR" ]; then
        /mnt/SDCARD/spruce/scripts/usb_wifi_watchdog.sh &
    fi

    # USB sound card hot-plug, for the devices whose volume path follows one.
    stop_running_watchdog /mnt/SDCARD/spruce/scripts/usb_audio_watchdog.sh
    if device_usb_audio_supported; then
        /mnt/SDCARD/spruce/scripts/usb_audio_watchdog.sh &
    fi
}

# Should the above be merged into here?
check_if_fw_needs_update() {
    VERSION="$(cat /usr/miyoo/version)"
    [ "$VERSION" -ge "$TARGET_FW_VERSION" ] && echo "false" || echo "true"
}

take_screenshot() {
    screenshot_path="$1"
    /mnt/SDCARD/spruce/flip/screenshot.sh "$screenshot_path"
}

init_gpio_Flip() {
    # Initialize rumble motor
    echo 20 > /sys/class/gpio/export
    echo -n out > /sys/class/gpio/gpio20/direction
    echo -n 0 > /sys/class/gpio/gpio20/value

    # Initialize headphone jack
    if [ ! -d /sys/class/gpio/gpio150 ]; then
        echo 150 > /sys/class/gpio/export
        sleep 0.1
    fi
    echo in > /sys/class/gpio/gpio150/direction
    # gpiowait (mixer_watchdog.sh) sleeps in poll() on the value file, and the
    # kernel only wakes it on an edge the GPIO is set to report. Nothing set
    # this since PyUI replaced the stock MainUI, which used to, so plugging or
    # unplugging the headphones in a game never switched the output (#809).
    echo both > /sys/class/gpio/gpio150/edge
}

runtime_mounts_Flip() {

    mount -o bind "${SPRUCE_ETC_DIR}/profile" /etc/profile &
    mount -o bind "${SPRUCE_ETC_DIR}/group" /etc/group &
    mount -o bind "${SPRUCE_ETC_DIR}/passwd" /etc/passwd &

    if [ ! -d /mnt/sdcard/Saves/userdata-flip ]; then
        log_message "Saves/userdata-flip does not exist. Populating surrogate /userdata directory"
        mkdir /mnt/sdcard/Saves/userdata-flip
        cp -R /userdata/* /mnt/sdcard/Saves/userdata-flip
        mkdir -p /mnt/sdcard/Saves/userdata-flip/bin
        mkdir -p /mnt/sdcard/Saves/userdata-flip/bluetooth
        mkdir -p /mnt/sdcard/Saves/userdata-flip/cfg
        mkdir -p /mnt/sdcard/Saves/userdata-flip/localtime
        mkdir -p /mnt/sdcard/Saves/userdata-flip/timezone
        mkdir -p /mnt/sdcard/Saves/userdata-flip/lib
        mkdir -p /mnt/sdcard/Saves/userdata-flip/lib/bluetooth
    fi

	if [ ! -f /mnt/SDCARD/Saves/userdata-flip/system.json ]; then
		cp /mnt/SDCARD/spruce/flip/miyoo_system.json /mnt/SDCARD/Saves/userdata-flip/system.json
	fi

    # Pairings can't live on the card (FAT has no colons in names), so keep
    # the internal ext4 copy reachable under the card's /userdata.
    log_message "Mounting surrogate /userdata and /userdata/bluetooth folders"
    mkdir -p /userdata/bluetooth /run/bluetooth_fix
    mount --bind /userdata/bluetooth /run/bluetooth_fix
    mount --bind /mnt/sdcard/Saves/userdata-flip/ /userdata
    mount --bind /run/bluetooth_fix /userdata/bluetooth
    touch /mnt/SDCARD/spruce/flip/bin/MainUI
    mount --bind /mnt/SDCARD/spruce/flip/bin/python3.10 /mnt/SDCARD/spruce/flip/bin/MainUI

    /mnt/sdcard/spruce/flip/recombine_large_files.sh >> /mnt/sdcard/Saves/spruce/spruce.log 2>&1
    /mnt/sdcard/spruce/flip/setup_32bit_chroot.sh >> /mnt/sdcard/Saves/spruce/spruce.log 2>&1
    /mnt/sdcard/spruce/flip/mount_muOS.sh >> /mnt/sdcard/Saves/spruce/spruce.log 2>&1
    /mnt/sdcard/spruce/flip/setup_32bit_libs.sh >> /mnt/sdcard/Saves/spruce/spruce.log 2>&1
    /mnt/sdcard/spruce/flip/bind_glibc.sh >> /mnt/sdcard/Saves/spruce/spruce.log 2>&1

	
	# Treat /spruce/flip/ as the 'root' for any application that needs it.
	# (i.e. PortMaster looks here for config information which is device specific)
    mount --bind /mnt/sdcard/spruce/flip/ /root 

    # Bind the correct version of retroarch so it can be accessed by PM
    mount --bind /mnt/sdcard/RetroArch/retroarch.Flip /mnt/sdcard/RetroArch/retroarch
}


perform_fw_update_Flip() {
    miyoo_fw_update=0
    miyoo_fw_dir=/media/sdcard0
    if [ -f /media/sdcard0/miyoo355_fw.img ] ; then
        miyoo_fw_update=1
        miyoo_fw_dir=/media/sdcard0
    elif [ -f /media/sdcard1/miyoo355_fw.img ] ; then
        miyoo_fw_update=1
        miyoo_fw_dir=/media/sdcard1
    fi

    if [ ${miyoo_fw_update} -eq 1 ] ; then
        cd $miyoo_fw_dir
        /usr/miyoo/apps/fw_update/miyoo_fw_update
        rm "${miyoo_fw_dir}/miyoo355_fw.img"
    fi
}


# Hooks baseos-my355/my355.sh replaces: the stock firmware has no respawned session to
# shield, and starts all three vendor services.
flip_shield_session() {
    :
}

# XDG_CONFIG_DIRS, not XDG_CONFIG_HOME: PPSSPP keeps its own config under XDG_CONFIG_HOME
device_vulkan_env() {
    _vk=/mnt/SDCARD/spruce/flip/vulkan
    [ -f "$_vk/lib/libMaliVulkan.so.1" ] || return 1
    export VK_ICD_FILENAMES="$_vk/vulkan/icd.d/mali.json"
    export XDG_CONFIG_DIRS="$_vk/xdg${XDG_CONFIG_DIRS:+:$XDG_CONFIG_DIRS}"
    export LD_LIBRARY_PATH="$_vk/loader:$_vk/lib:${LD_LIBRARY_PATH:-/usr/lib:/lib}"
    export SDL_VIDEODRIVER=KMSDRM
    export SDL_AUDIODRIVER=alsa
    unset DISPLAY WAYLAND_DISPLAY
}

flip_start_vendor_services() {
    /usr/miyoo/bin/btmanager &
    /usr/miyoo/bin/hardwareservice &
    /usr/miyoo/bin/miyoo_inputd &
}

device_init() {
    flip_shield_session
    runtime_mounts_Flip
    flip_shield_session

    echo 3 > /proc/sys/kernel/printk
    [ -e /usr/bin/notify ] && chmod a+x /usr/bin/notify

    export LD_LIBRARY_PATH=/usr/miyoo/lib:/usr/lib:/lib

    init_gpio_Flip
    clear_stale_pmic_power_en &

    insmod /lib/modules/rtk_btusb.ko
    /mnt/SDCARD/spruce/scripts/bluetooth.sh boot &
    flip_start_vendor_services
    sleep 0.2   # leave this here or else buttons_watchdog.sh fails to start

    #joypad
    echo -1 > /sys/class/miyooio_chr_dev/joy_type
    #keyboard
    #echo 0 > /sys/class/miyooio_chr_dev/joy_type

    # Unlike on other devices, our .tmp_update hook on the Flip enters us before the vendor firmware update.
    perform_fw_update_Flip

    # runmiyoo.sh is this process's ancestor when the boot session supervisor
    # is in use (SPR-MED-168): killing it would kill the fall-through to stock.
    # Without the supervisor the old behaviour stays.
    [ -n "$SPRUCE_BOOT_SESSION" ] || killall runmiyoo.sh
    /mnt/SDCARD/spruce/flip/bind-new-libmali.sh

    flip_apply_lcd_frequency
}

set_event_arg_for_idlemon() {
    EVENT_ARG="-e $EVENT_PATH_READ_INPUTS_SPRUCE"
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

device_prepare_for_ports_run() {
    log_message "device_prepare_for_ports_run uneeded" -v
}

device_cleanup_after_ports_run() {
    log_message "device_cleanup_after_ports_run uneeded" -v
}


# --- WiFi radio -------------------------------------------------------------
# The onboard RTL8733BU is a USB chip whose driver is built into the kernel, so
# it cannot be unloaded; its power rail can be. utils/usb_wifi_dongle.sh calls
# these two when a supported USB dongle on the USB-C port takes over (the rail
# goes off, the chip and its wlan0 vanish, the dongle's interface becomes
# wlan0) and when the dongle is gone again (rail on, wlan0 returns). Flip.cfg
# opts in with WIFI_USB_MODULES_DIR. Without a dongle every function below
# does exactly what it did before: the rail.
device_usb_wifi_onboard_release() {
    echo 0 > /sys/class/rkwifi/wifi_power
}

device_usb_wifi_onboard_restore() {
    echo 1 > /sys/class/rkwifi/wifi_power
    sleep 1
}

device_wifi_power_on() {
    if usb_wifi_bring_up; then
        return 0
    fi
    if ! usb_wifi_dongle_present >/dev/null 2>&1; then
        usb_wifi_tear_down
    fi
    usb_wifi_onboard_restore
}

device_wifi_power_off() {
    # A dongle's driver stays loaded with its interface down (cheap to turn
    # back on; the watchdog unloads it when the dongle is pulled). The rail is
    # written 0 either way: with a dongle it already is. The rail also powers
    # the chip's Bluetooth, so without a dongle it stays on while that is on.
    bluetooth_setting_wanted && ! usb_wifi_dongle_active && return 0
    echo 0 > /sys/class/rkwifi/wifi_power
}

device_ensure_wifi_interface() {
    [ -d /sys/class/net/wlan0 ] && return 0
    if usb_wifi_dongle_active; then
        _left=5
        while [ "$_left" -gt 0 ]; do
            [ -d /sys/class/net/wlan0 ] && return 0
            sleep 1
            _left=$((_left - 1))
        done
        log_message "USB WiFi: dongle active but wlan0 missing"
        return 1
    fi
    usb_wifi_onboard_restore
}

device_system_handles_sdcard_unmount() {
    # return 0 = true
    # return non-zero = false
    return 1 # Flip leaves dirty bit set?
}

# The upper USB-C port is the host port; set_volume follows the card.
device_usb_audio_supported() {
    [ "$ASOUND_SPRUCE_PCMS" = 1 ]
}

# The speaker is pcm.spruce_speaker; asound-setup.sh adds the default.
ASOUND_SPRUCE_PCMS=1
device_write_default_asound_rc() {
    hp_multiplier="$(get_config_value '.menuOptions."Audio Settings".headphoneMultiplier.selected' "1.0")"
    use_hp_scaling=0
    are_headphones_plugged_in && [ "$hp_multiplier" != "1.0" ] && use_hp_scaling=1

    if [ "$use_hp_scaling" -eq 1 ]; then
        cat > "$ASOUND_CONF" <<EOF
pcm.dmixer {
    type dmix
    ipc_key 1024
    slave {
        pcm "hw:0"
        period_time 0
        period_size 1024
        buffer_size 8192
    }
}

pcm.atten {
    type route
    slave.pcm "dmixer"

    ttable.0.0 $hp_multiplier
    ttable.1.1 $hp_multiplier
}

pcm.spruce_speaker {
    type plug
    slave.pcm "atten"
}

ctl.!default {
    type hw
    card 0
}
EOF
    else
        cat > "$ASOUND_CONF" <<EOF
pcm.spruce_speaker {
    type plug
    slave.pcm "dmix"
}

ctl.!default {
    type hw
    card 0
}
EOF
    fi
}

# The boot session hands a failed boot to the vendor UI through this. The
# stock launcher script is re-entrant and still present after our hook install
# (my355/init.sh renames it rather than replacing it).
device_stock_ui_command() {
    printf '%s' "/usr/miyoo/bin/runmiyoo-original.sh"
}

# USB radio: device_init loads rtk_btusb and hci0 follows. The stock init
# script owns bluetoothd.
device_bluetooth_supported() {
    return 0
}

BT_HCI_WAIT=10

# hci0 lives on the WiFi rail: power it if WiFi left it off. A dongle keeps it off.
device_bluetooth_radio_up() {
    usb_wifi_dongle_active && return 1
    [ -d /sys/class/net/wlan0 ] || device_usb_wifi_onboard_restore
}

device_bluetooth_radio_down() {
    hciconfig hci0 down 2>/dev/null
    wifi_setting_wanted || usb_wifi_dongle_active || echo 0 > /sys/class/rkwifi/wifi_power
}

device_bluetoothd_start() {
    /etc/init.d/S40bluetooth start
}

device_bluetoothd_stop() {
    /etc/init.d/S40bluetooth stop >/dev/null 2>&1 || killall bluetoothd 2>/dev/null
}

# Strict unmount: btmanager, hardwareservice, miyoo_inputd and gpiowait hold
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

# BaseOS-my355 (flagged by Flip.cfg) replaces some of the functions above.
if [ -n "$SPRUCE_FLIP_BASEOS" ]; then
    . "/mnt/SDCARD/spruce/scripts/platform/baseos-my355/my355.sh"
fi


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

device_lcd_frequency_options() {
    lcd_freq_options MIYOO_FLIP
}

# apply_lcd_frequency <hz> <level 0-10>, run by PyUI's set-lcd-frequency.sh. A non-default
# frequency writes period, brightness re-ranged for it, period again (the order stock firmware
# uses); 0 (or one not in the table) writes the default period and the normal brightness.
apply_lcd_frequency() {
    _alf_hz="$1"
    _alf_raw=$(lcd_freq_raw MIYOO_FLIP "$_alf_hz" "$2")
    [ -n "$_alf_raw" ] || _alf_hz=0
    lcd_freq_write_period MIYOO_FLIP "$_alf_hz"
    if [ -n "$_alf_raw" ]; then
        echo "$_alf_raw" > "$DEVICE_BACKLIGHT_PATH"
        lcd_freq_write_period MIYOO_FLIP "$_alf_hz"
    else
        _map_backlight_to_system_value "$2" > "$DEVICE_BACKLIGHT_PATH"
    fi
}

# Boot and wake: reapply a non-default LCD frequency. Default: does nothing.
flip_apply_lcd_frequency() {
    _lcd_hz=$(lcd_freq_hz MIYOO_FLIP)
    [ -n "$_lcd_hz" ] || return 0
    apply_lcd_frequency "$_lcd_hz" "$(get_pyui_config_value '.backlight' 5)"
}

# dim_screen hook: below the active frequency's floor the panel is dark, so fade from
# level 4 to just under level 0 at that frequency, over the default fade's ~3 s (59 x 50 ms).
# Echoes nothing at Default, which keeps the generic fade.
device_dim_screen_range() {
    _dim_hz=$(lcd_freq_hz MIYOO_FLIP)
    [ -n "$_dim_hz" ] || return 0
    _dim_start=$(lcd_freq_raw MIYOO_FLIP "$_dim_hz" 4)
    _dim_end=$(($(lcd_freq_raw MIYOO_FLIP "$_dim_hz" 0) - 1))
    echo "$_dim_start $_dim_end 0.$(printf '%03d' $((2950 / (_dim_start - _dim_end))))"
}

device_contrast_down() {
    _contrast_level=$(get_pyui_config_value ".contrast" 10)
    if [ "$_contrast_level" -ge 2 ]; then
        _contrast_level=$((_contrast_level - 1))
        jq ".contrast = $_contrast_level" "$SYSTEM_JSON" > "$SYSTEM_JSON.tmp" &&
            mv "$SYSTEM_JSON.tmp" "$SYSTEM_JSON" || return 1
        INTERNAL_CONTRAST=$((_contrast_level * 5))
        modetest -M rockchip -a -w 179:contrast:$INTERNAL_CONTRAST
    fi
}

device_contrast_up() {
    _contrast_level=$(get_pyui_config_value ".contrast" 10)
    if [ "$_contrast_level" -le 9 ]; then
        _contrast_level=$((_contrast_level + 1))
        jq ".contrast = $_contrast_level" "$SYSTEM_JSON" > "$SYSTEM_JSON.tmp" &&
            mv "$SYSTEM_JSON.tmp" "$SYSTEM_JSON" || return 1
        INTERNAL_CONTRAST=$((_contrast_level * 5))
        modetest -M rockchip -a -w 179:contrast:$INTERNAL_CONTRAST
    fi
}

device_backlight_down() {
    extended_brightness="$(get_config_value '.menuOptions."System Settings".extendedBrightness.selected' "False")"
    _backlight_level=$(get_pyui_config_value '.backlight' 5)

    if [ "$_backlight_level" -gt 0 ] ; then
        _backlight_level=$((_backlight_level-1))
        _lcd_hz=$(lcd_freq_hz MIYOO_FLIP)
        if [ -n "$_lcd_hz" ]; then
            _system_backlight_level=$(lcd_freq_raw MIYOO_FLIP "$_lcd_hz" "$_backlight_level")
        else
            _system_backlight_level=$(_map_backlight_to_system_value "$_backlight_level")
        fi
        echo "$_system_backlight_level" > "$DEVICE_BACKLIGHT_PATH"
        # stock firmware writes the period again after the brightness
        [ -n "$_lcd_hz" ] && lcd_freq_write_period MIYOO_FLIP "$_lcd_hz"
        jq ".backlight = $_backlight_level" "$SYSTEM_JSON" > "$SYSTEM_JSON.tmp" && mv "$SYSTEM_JSON.tmp" "$SYSTEM_JSON"

    elif [ "$extended_brightness" = "True" ]; then   ### also, brightness is <= 0 from failing previous condition
        # if brightness is already at minimum, start tweaking contrast
        device_contrast_down
    fi
}

device_backlight_up() {
    extended_brightness="$(get_config_value '.menuOptions."System Settings".extendedBrightness.selected' "False")"
    _backlight_level=$(get_pyui_config_value '.backlight' 5)
    _contrast_level=$(get_pyui_config_value ".contrast" 10)

    if [ "$_backlight_level" -eq 0 ] && [ "$extended_brightness" = "True" ] && [ "$_contrast_level" -le 9 ]; then
        device_contrast_up
        return $?
    fi

    if [ "$_backlight_level" -lt 10 ] ; then
        _backlight_level=$((_backlight_level+1))
        _lcd_hz=$(lcd_freq_hz MIYOO_FLIP)
        if [ -n "$_lcd_hz" ]; then
            _system_backlight_level=$(lcd_freq_raw MIYOO_FLIP "$_lcd_hz" "$_backlight_level")
        else
            _system_backlight_level=$(_map_backlight_to_system_value "$_backlight_level")
        fi
        echo "$_system_backlight_level" > "$DEVICE_BACKLIGHT_PATH"
        # stock firmware writes the period again after the brightness
        [ -n "$_lcd_hz" ] && lcd_freq_write_period MIYOO_FLIP "$_lcd_hz"
        jq ".backlight = $_backlight_level" "$SYSTEM_JSON" > "$SYSTEM_JSON.tmp" && mv "$SYSTEM_JSON.tmp" "$SYSTEM_JSON"
    fi
}

turn_off_screen() {
    echo 0 > "$DEVICE_BACKLIGHT_PATH"
}
