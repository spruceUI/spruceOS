#!/bin/sh

# TrimUI's A133P boards: Brick, Brick Pro and Smart Pro. The SoC-level functions
# come from a133p.sh; this file adds what needs TrimUI's userland - the daemons
# (trimui_inputd, trimui_scened, ...), the OSD, the RGB LEDs and the stock SDL2
# bind. Sourced by Brick.sh, BrickPro.sh and SmartPro.sh.

. "/mnt/SDCARD/spruce/scripts/platform/a133p.sh"
. "/mnt/SDCARD/spruce/scripts/platform/tina-stock/trimui_delegate.sh"

# The stock BusyBox 1.27.2 has no timeout applet, so bounded bluetoothctl calls never
# ran and audio never reached a headset; spruce's own BusyBox has one.
BTCTL_TIMEOUT="/mnt/SDCARD/spruce/bin64/busybox timeout 2"


###############################################################################

rgb_led() {
    rgb_led_trimui "$@"
}

# used in principal.sh
enable_or_disable_rgb() {
    enable_or_disable_rgb_trimui "$@"
}

set_volume() {
    new_vol="${1:-0}" # default to mute if no value supplied
    SAVE_TO_CONFIG="${2:-true}"   # Optional 2nd arg, defaults to true
    SHOW_OSD="${3:-true}"   # Optional 3rd arg, defaults to true
    mkdir -p /tmp/system 2>/dev/null
    echo "$new_vol" > /tmp/system/set_volume 2>/dev/null
    if [ "$SAVE_TO_CONFIG" = true ]; then
        current_volume=$(jq -r '.vol' "$SYSTEM_JSON")

        if [ "$current_volume" -ne "$new_vol" ]; then
            save_volume_to_config_file "$new_vol"
            sed "s/\"vol\":[[:space:]]*[0-9]\+/\"vol\": $new_vol/" /mnt/UDISK/system.json > /mnt/UDISK/system.json.tmp && mv /mnt/UDISK/system.json.tmp /mnt/UDISK/system.json
            if ! pgrep MainUI >/dev/null && [ "$SHOW_OSD" = true ]; then
                /usr/trimui/osd/show_volume_msg.sh "$new_vol" &
            fi
        fi
    fi

}

# hardwareservice applies the volume keys to the control named in
# /tmp/bt_alsa_volume_dev; the stock keymon wrote it, and spruce does not run keymon.
device_on_bt_audio_route() {
    if [ -z "$1" ]; then
        rm -f /tmp/bt_alsa_volume_dev
        return 0
    fi
    control=$(bt_headset_volume_controls | head -n 1)
    [ -n "$control" ] || return 0
    printf '%s' "$control" > /tmp/bt_alsa_volume_dev
}

# The speaker is the stock default under its own names, so hardwareservice keeps
# driving its "Soft Volume Master"; asound-setup.sh adds spruce_bt and the default.
ASOUND_SPRUCE_PCMS=1
device_write_default_asound_rc() {
    cat > "$ASOUND_CONF" <<EOF
pcm.spruce_speaker {
    type asym
    playback.pcm "Playback"
    capture.pcm "Capture"
}
ctl.!default {
    type hw
    card audiocodec
}
EOF
}

# The firmware's volume keys write /tmp/system/set_volume; volume_sync_watchdog.sh
# applies it to the card.
device_usb_audio_supported() {
    [ "$ASOUND_SPRUCE_PCMS" = 1 ]
}

# The firmware attaches hci0 and runs bluetoothd, so the default bring-up is all
# it needs: it fills in what is missing and never restarts bluetoothd.
device_bluetooth_supported() {
    return 0
}

# Attach again only after sleep powered the XR829's Bluetooth off.
device_bluetooth_radio_up() {
    [ -d /sys/class/bluetooth/hci0 ] && return 0
    echo 1 > /sys/class/rfkill/rfkill0/state
    echo 1 > /proc/bluetooth/sleep/btwrite
    bt_spawn /usr/bin/hciattach -n ttyS1 xradio
}

device_bluetooth_power_off() {
    killall hciattach 2>/dev/null
    echo 0 > /proc/bluetooth/sleep/btwrite
    echo 0 > /sys/class/rfkill/rfkill0/state
}

prepare_for_pyui_launch(){
    rm -f /tmp/trimui_inputd/input_no_dpad
    rm -f /tmp/trimui_inputd/input_dpad_to_joystick
}

# Should the above be merged into here?
check_if_fw_needs_update() {
    check_if_fw_needs_update_trimui
}

# Starting ten scripts at once takes the CPU from PyUI's own start, so let the menu draw first.
# At once on boots that show no menu first; after 6 s at most, so they run even if PyUI never draws.
device_before_watchdogs() {
    _frame_waits=0
    while [ ! -d /tmp/spruce_boot_jobs_started ] && [ "$_frame_waits" -lt 60 ]; do
        sleep 0.1
        _frame_waits=$((_frame_waits + 1))
    done
}

GLIBC_PREPARE_PID=""

device_init_prepare() {
    /mnt/SDCARD/spruce/brick/glibc/bind.sh prepare >> /mnt/SDCARD/Saves/spruce/spruce.log 2>&1 &
    GLIBC_PREPARE_PID=$!
    # Too large for PyUI's own list of files to read ahead, but its start waits for this one.
    if ! flag_check "save_active"; then
        cat "$DEVICE_PYTHON3_PATH" >/dev/null 2>&1 &
    fi
}

# PyUI can start early, but not before the C library, SDL and MainUI are mounted:
# device_init_a133p sets this once they are, then starts it.
A133P_PYUI_CAN_START=0
device_prestarts_pyui() {
    [ "$A133P_PYUI_CAN_START" = 1 ]
}

runtime_mounts_a133p() {

    [ -n "$GLIBC_PREPARE_PID" ] && wait "$GLIBC_PREPARE_PID"
    /mnt/SDCARD/spruce/brick/glibc/bind.sh >> /mnt/SDCARD/Saves/spruce/spruce.log 2>&1
    mount -o bind "${SPRUCE_ETC_DIR}/profile" /etc/profile &
    _mount_pids="$!"
    mount -o bind "${SPRUCE_ETC_DIR}/group" /etc/group &
    _mount_pids="$_mount_pids $!"
    mount -o bind "${SPRUCE_ETC_DIR}/passwd" /etc/passwd &
    _mount_pids="$_mount_pids $!"
    # Bound from /tmp so the mount does not hold the card. See bluetooth-main.conf.
    { cp "${SPRUCE_ETC_DIR}/bluetooth-main.conf" /tmp/bluetooth-main.conf &&
        mount -o bind /tmp/bluetooth-main.conf /etc/bluetooth/main.conf; } &
    _mount_pids="$_mount_pids $!"
    /mnt/SDCARD/spruce/brick/sdl2/bind.sh &
    _mount_pids="$_mount_pids $!"
    # By pid: a bare wait would also wait for the read-ahead of PyUI's files.
    wait $_mount_pids
    [ -e /mnt/SDCARD/spruce/flip/bin/MainUI ] || touch /mnt/SDCARD/spruce/flip/bin/MainUI
    mount --bind /mnt/SDCARD/spruce/flip/bin/python3.10 /mnt/SDCARD/spruce/flip/bin/MainUI
}

# DHCP must not hold the WiFi lock while waiting for a lease.
# Use a separate session to survive launcher exit.
device_start_dhcp_client() {
    pgrep -f "udhcpc.*wlan0" >/dev/null && return 0
    if [ -n "${SPRUCE_HOSTNAME:-}" ]; then
        # -f never returns on success, so a function can't do the retry; exit 1 means -x was rejected
        setsid sh -c '
            name=$1; shift
            udhcpc "$@" -x "hostname:$name"
            rc=$?
            if [ "$rc" -eq 1 ]; then
                echo "udhcpc rejected -x hostname:$name; retrying without it"
                udhcpc "$@"
                rc=$?
            fi
            exit "$rc"
        ' sh "$SPRUCE_HOSTNAME" -i wlan0 -f -t 5 -T 3 </dev/null >/tmp/spruce-dhcp.log 2>&1 &
    else
        setsid udhcpc -i wlan0 -f -t 5 -T 3 </dev/null >/tmp/spruce-dhcp.log 2>&1 &
    fi
    return 0
}

# Stock runs its own wpa_supplicant (procd S96), which procd spawns just after
# enable_wifi has looked for one - so both end up on wlan0, deauthenticating each
# other for ~80 s. Import its networks, stop the service, then watch for 30 s
# because at device_init time procd has not registered it yet. Runtime only: the
# service stays enabled. Double-forked - runtime.sh waits for device_init's children.
stop_stock_wpa_supplicant_a133p() {
    [ -x /etc/init.d/wpa_supplicant ] || return 0
    import_wpa_networks_from /etc/wifi/wpa_supplicant.conf
    /etc/init.d/wpa_supplicant stop >/dev/null 2>&1
    (
        (
            _i=0
            while [ "$_i" -lt 60 ]; do
                for _pid in $(pgrep -f "wpa_supplicant.*-c/etc/wifi/"); do
                    kill -9 "$_pid" 2>/dev/null
                    /etc/init.d/wpa_supplicant stop >/dev/null 2>&1
                    log_message "Stopped the stock wpa_supplicant ($_pid) so spruce's is the only one"
                    # The stock stop runs "killall wpa_supplicant" and downs wlan0,
                    # taking ours with it. restart is a no-op while WiFi is off.
                    log_message "Restarting spruce's WiFi after the stock stop"
                    wifi_request restart
                done
                usleep 500000
                _i=$((_i + 1))
            done
        ) &
    ) </dev/null >/dev/null 2>&1
}

# Stock keeps its own saved networks in /etc/wifi/wpa_supplicant.conf and
# stop_stock_wpa_supplicant_a133p imports them every boot, so clearing only
# spruce's lists let "Forget all WiFi networks" undo itself on the next boot.
# Drop the network blocks there too; the rest of the file is left alone.
device_wifi_forget_all() {
    wpa_forget_all_networks
    _stock_conf=/etc/wifi/wpa_supplicant.conf
    grep -q 'network={' "$_stock_conf" 2>/dev/null || return 0
    awk '/^[[:space:]]*network=\{/ { skip = 1 } !skip { print } skip && /^[[:space:]]*\}/ { skip = 0 }' \
        "$_stock_conf" > "$_stock_conf.tmp" &&
        mv "$_stock_conf.tmp" "$_stock_conf" &&
        log_message "Wifi: cleared saved networks from $_stock_conf"
    rm -f "$_stock_conf.tmp"
}

# The Brick Pro's stock fstab mounts the card "rw,sync" (the Smart Pro's says
# "async"), so every write waits for the card: 100 MB took 51 s instead of 7 s,
# and first-boot setup, saves and logs all crawl. Remount async, as the Smart
# Pro runs. save_poweroff.sh still syncs and remounts read-only before power
# off, and the kernel syncs before suspend. No-op when already async.
remount_sd_async_a133p() {
    _sd_opts=$(awk '$2 == "/mnt/SDCARD" { print $4; exit }' /proc/mounts)
    case ",$_sd_opts," in
        *,sync,*)
            mount -o remount,async /mnt/SDCARD &&
                log_message "Remounted /mnt/SDCARD async (stock mounts it sync)"
            ;;
    esac
}

# The mixer reset and the stock daemons, for the boards' device_init to run in the background,
# with what must follow them, and add to DEVICE_INIT_WAIT_PIDS.
start_stock_services_a133p() {
    amixer set 'Soft Volume Master' 255 # reset this to max so we're not double attenuating vol with two different mixer controls
    # Together, as the stock runtrimui.sh starts them
    run_trimui_blobs "trimui_inputd trimui_scened trimui_btmanager hardwareservice" 0
    # The frontend looks the pad up by name, so it has to be there first.
    _pad_waits=0
    until grep -q 'Name="TRIMUI Player1"' /proc/bus/input/devices || [ "$_pad_waits" -ge 50 ]; do
        sleep 0.02
        _pad_waits=$((_pad_waits + 1))
    done
}

device_init_a133p() {
    # Stock is "8 7 1 7": a long burst on ttyS0 at 115200 holds CPU0 long enough for
    # an i2c transfer to time out, and the stock handler panics on the late IRQ.
    # dmesg and pstore still record every level.
    echo "3 4 1 7" > /proc/sys/kernel/printk
    remount_sd_async_a133p
    runtime_mounts_a133p

    export LD_LIBRARY_PATH="/usr/trimui/lib:/usr/lib:/lib"
    A133P_PYUI_CAN_START=1
    prestart_pyui

    # After the mounts: it runs programs, and none may start with a half-swapped C library.
    stop_stock_wpa_supplicant_a133p &
    DEVICE_INIT_WAIT_PIDS="$DEVICE_INIT_WAIT_PIDS $!"

    chmod a+x /usr/bin/notify

    seed_stock_system_json

    init_gpio_a133p
    restore_display >/dev/null 2>&1 &
    DEVICE_INIT_WAIT_PIDS="$DEVICE_INIT_WAIT_PIDS $!"

    (
        syslogd -S
        hwclock -s -u
        # The firmware left the radio up; WiFi goes first (bluetooth.sh boot).
        hciconfig hci0 down
        # Restart, not start: the stock runtrimui.sh already started it with the
        # stock main.conf, before runtime_mounts_a133p bound ours over it.
        /etc/bluetooth/bluetoothd restart
        /mnt/SDCARD/spruce/scripts/bluetooth.sh boot
    ) &
    (
        # Set volume on startup by simulating button presses
        # Alternative is shared memory to keymon
        # Delay is to prevent startup audio pop
        sleep 3
        if [ -n "$EVENT_PATH_VOLUME" ]; then
            {
                echo 1 115 1 # Vol up pressed
                echo 1 115 0 # Vol up released
                echo 1 114 1 # Vol down pressed
                echo 1 114 0 # Vol down released
                echo 0 0 0   # tell sendevent to exit
            } | sendevent $EVENT_PATH_VOLUME
        else
            # No volume event device (the Brick: the firmware owns the keys
            # outright), so the simulated presses above would go nowhere and
            # the firmware level stays at its boot value of 0. Write the
            # stored level to the firmware command file instead. Do not
            # persist or show the OSD: the stored level is already correct,
            # only the firmware has not been told it yet.
            stored_vol="$(get_volume_level)"
            case "$stored_vol" in
                ''|*[!0-9]*) ;;
                *) set_volume "$stored_vol" false false ;;
            esac
        fi
        sleep 1
        echo 0 > /sys/class/speaker/mute
    ) &
}

# PyUI's backlight command (App/PyUI/set-backlight.sh) for the env-driven device: the panel
# only, PyUI saves the level. Same curve as TrimUIDevice; the display commands are a133p.sh's.
apply_backlight() {
    local raw
    case "$1" in
        0) raw=1 ;;
        10) raw=255 ;;
        [1-9]) raw=$(($1 * 25)) ;;
        *) return 1 ;;
    esac
    "$DEVICE_PYTHON3_PATH" -c "import ctypes, fcntl, os
fd = os.open('/dev/disp', os.O_RDWR)
fcntl.ioctl(fd, 0x102, (ctypes.c_ulong * 4)(0, $raw, 0, 0))
os.close(fd)"
}
