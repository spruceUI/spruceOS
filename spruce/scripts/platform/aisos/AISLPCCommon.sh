#!/bin/sh
# Shared device functions for AISLPC handhelds on their stock AisOS (a ROCKNIX fork: systemd, connman, a
# read-only squashfs root). The platform file sources this and adds only what its hardware needs.
#
#   - aisos_handoff.sh has stopped Weston and PipeWire and mounted the card at /mnt/SDCARD before spruce
#     starts, and spruce runs in its chroot: the panel (KMSDRM) and ALSA are spruce's.
#   - connman owns Wi-Fi association and DHCP. Spruce's networks (the card's wpa_supplicant.conf, as on the
#     rest of the fleet) reach it as a provisioning file of their own beside stock's wifi.config.
#   - SSH is stock's sshd, run inside the chroot (aisos_handoff.sh), so sessions land there.
#   - Battery, backlight and input nodes are found at run time (AISLPCCommon.cfg), not named.

. "/mnt/SDCARD/spruce/scripts/platform/common64bit.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/cpu_control_functions.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/watchdog_launcher.sh"
. "/mnt/SDCARD/spruce/scripts/retroarch_utils.sh"
. "/mnt/SDCARD/spruce/scripts/platform/utils/sleep_functions.sh"

AISLPC_DEBUG_LOG="/mnt/SDCARD/Saves/spruce/aislpc_debug.log"

device_init() {
    resolve_pad_node
    log_message "$PLATFORM: card is ${SD_DEV:-<unresolved>} at $SD_MOUNTPOINT"
    resolve_key_event_node
    setup_mainui_alias
    # Seed a fresh card's system json first, so the boot backlight is the level PyUI and the hotkeys then read.
    if [ ! -f "$SYSTEM_JSON" ] && [ -f "$SYSTEM_JSON_DEFAULT" ]; then
        cp "$SYSTEM_JSON_DEFAULT" "$SYSTEM_JSON"
    fi
    device_set_backlight "$(get_backlight_level)"
    apply_saved_display_settings >/dev/null 2>&1 &
    DEVICE_INIT_WAIT_PIDS="$DEVICE_INIT_WAIT_PIDS $!"
    aislpc_create_volume_control
    device_run_thermal_process
    /mnt/SDCARD/spruce/scripts/bluetooth.sh boot &
    aislpc_debug_dump &
}

# The softvol "Master" does not survive a reboot, and this kernel locks a user control to the process that
# creates it: left to PyUI's first sound, every amixer write is refused until PyUI restarts, and the control
# sits at full. Create it here from a process that exits (a moment of silence), then set the saved level.
aislpc_create_volume_control() {
    amixer cget name="$VOLUME_CONTROL" >/dev/null 2>&1 && return 0
    grep -qs "^pcm.softvol" "$HOME/.asoundrc" || /mnt/SDCARD/spruce/scripts/asound-setup.sh "$HOME" >/dev/null 2>&1
    head -c 17640 /dev/zero | aplay -q -D spruce_speaker -t raw -f S16_LE -c 2 -r 44100 >/dev/null 2>&1
    if amixer cget name="$VOLUME_CONTROL" >/dev/null 2>&1; then
        set_volume "$(get_volume_level)" false
    else
        log_message "$PLATFORM: could not create the $VOLUME_CONTROL volume control"
    fi
}

new_execution_loop() {
    log_message "new_execution_loop unneeded on this device" -v
}

# Stock's OpenSSH unit, which aisos_handoff.sh runs inside spruce's chroot, so the spruce/happygaming login works
# and sessions see /mnt/SDCARD. Not spruce's dropbear: that 32-bit build cannot get a pty on this kernel, and every
# interactive login closed at once.
get_ssh_service_name() {
    echo "sshd"
}

  #################
#####   INPUT   #####
  #################

# Does event node $1 declare key code $2?
aislpc_node_has_key() {
    _caps="/sys/class/input/$1/device/capabilities/key"
    [ -r "$_caps" ] || return 1
    awk -v k="$2" '{
        s=""
        for (i=1; i<=NF; i++) { w=$i; if (i>1) { while (length(w)<16) w="0" w } s=s w }
        nib=int(k/4); bit=k%4; pos=length(s)-nib
        if (pos < 1) exit 1
        v=index("0123456789abcdef",tolower(substr(s,pos,1)))-1
        div=1; for (j=0; j<bit; j++) div*=2   # no ^: busybox awk may lack it
        exit (v >= 0 && int(v/div)%2 == 1) ? 0 : 1
    }' "$_caps"
}

# Both KEY_VOLUMEDOWN (114) and KEY_VOLUMEUP (115): some adc-keys nodes declare a phantom single one.
node_reports_volume_keys() {
    aislpc_node_has_key "$1" 114 && aislpc_node_has_key "$1" 115
}

# The pad by evdev name (PAD_NAME_CANDIDATES, from the platform cfg), then the first node that reports
# BTN_SOUTH and has axes.
resolve_pad_node() {
    _pad=""
    _old_ifs="$IFS"; IFS='|'
    for _name in $PAD_NAME_CANDIDATES; do
        for _dir in /sys/class/input/event*; do
            if [ "$(cat "$_dir/device/name" 2>/dev/null)" = "$_name" ]; then
                _pad="/dev/input/$(basename "$_dir")"
                break 2
            fi
        done
    done
    IFS="$_old_ifs"
    if [ -z "$_pad" ]; then
        for _dir in /sys/class/input/event*; do
            _ev="$(basename "$_dir")"
            [ "$(cat "$_dir/device/capabilities/abs" 2>/dev/null)" != "0" ] || continue
            aislpc_node_has_key "$_ev" 304 && { _pad="/dev/input/$_ev"; break; }
        done
    fi
    if [ -n "$_pad" ]; then
        export EVENT_PATH_READ_INPUTS_SPRUCE="$_pad"
        export EVENT_PATH_SEND_TO_RA_AND_PPSSPP="$_pad"
        export EVENT_PATH_SEND_TO_DRASTIC="$_pad"
        log_message "$PLATFORM: joypad at $_pad ($(cat "/sys/class/input/${_pad##*/}/device/name" 2>/dev/null))"
    else
        log_message "$PLATFORM: no joypad node found - controls will be dead"
    fi
}

# Find the power and volume nodes by asking the kernel, and persist them to SPRUCE_INPUT_NODES_FILE: the
# button watchdogs are separate processes that re-source the platform cfg, which reads that file back.
#
# When the volume keys sit on the pad itself, every pad watcher already sees them; EVENT_PATH_VOLUME is parked
# on the power node so nothing reads the pad twice, and VOLUME_KEYS_ON_PAD tells buttons_watchdog to leave
# volume to the menu while one is up.
resolve_key_event_node() {
    _power=""
    _volume=""
    _seen=""

    for _dir in /sys/class/input/event*; do
        [ -e "$_dir" ] || continue
        _ev=$(basename "$_dir")
        _name=$(cat "$_dir/device/name" 2>/dev/null)
        _seen="$_seen ${_ev}:${_name}"

        if node_reports_volume_keys "$_ev" && [ -z "$_volume" ]; then
            _volume="/dev/input/$_ev"
        fi
        case "$_name" in
            *pwrkey*|*Power*|*power*) [ -z "$_power" ] && _power="/dev/input/$_ev" ;;
        esac
    done

    log_message "$PLATFORM: input nodes:$_seen"

    if [ -n "$_power" ] && [ -c "$_power" ]; then
        export EVENT_PATH_POWER="$_power"
        log_message "$PLATFORM: power key on $_power"
    fi

    VOLUME_KEYS_ON_PAD=0
    if [ -n "$_volume" ] && [ -c "$_volume" ]; then
        if [ "$_volume" = "$EVENT_PATH_READ_INPUTS_SPRUCE" ]; then
            VOLUME_KEYS_ON_PAD=1
            export EVENT_PATH_VOLUME="$EVENT_PATH_POWER"
            log_message "$PLATFORM: volume keys are on the joypad node"
        else
            export EVENT_PATH_VOLUME="$_volume"
            log_message "$PLATFORM: volume keys on $_volume"
        fi
    else
        log_message "$PLATFORM: no node reports the volume keys - leaving $EVENT_PATH_VOLUME"
    fi
    export VOLUME_KEYS_ON_PAD

    {
        echo "EVENT_PATH_READ_INPUTS_SPRUCE='${EVENT_PATH_READ_INPUTS_SPRUCE}'"
        echo "EVENT_PATH_SEND_TO_RA_AND_PPSSPP='${EVENT_PATH_READ_INPUTS_SPRUCE}'"
        echo "EVENT_PATH_SEND_TO_DRASTIC='${EVENT_PATH_READ_INPUTS_SPRUCE}'"
        echo "EVENT_PATH_VOLUME='${EVENT_PATH_VOLUME}'"
        echo "EVENT_PATH_POWER='${EVENT_PATH_POWER}'"
        echo "VOLUME_KEYS_ON_PAD='${VOLUME_KEYS_ON_PAD}'"
    } > "$SPRUCE_INPUT_NODES_FILE" 2>/dev/null
}

setup_mainui_alias() {
    MAINUI="/mnt/SDCARD/spruce/flip/bin/MainUI"
    PY="/mnt/SDCARD/spruce/flip/bin/python3.10"

    if [ ! -f "$PY" ]; then
        log_message "$PLATFORM: $PY missing - PyUI cannot start"
        return 1
    fi

    if [ -s "$MAINUI" ] && [ "$(stat -c%s "$MAINUI" 2>/dev/null)" = "$(stat -c%s "$PY" 2>/dev/null)" ]; then
        return 0
    fi

    touch "$MAINUI" 2>/dev/null
    mount -o bind "$PY" "$MAINUI" 2>/dev/null

    if [ ! -s "$MAINUI" ]; then
        log_message "$PLATFORM: MainUI bind mount failed, copying interpreter instead"
        umount "$MAINUI" 2>/dev/null
        cp "$PY" "$MAINUI" || { log_message "$PLATFORM: could not create MainUI"; return 1; }
        chmod +x "$MAINUI" 2>/dev/null
    fi
    log_message "$PLATFORM: MainUI alias ready ($(stat -c%s "$MAINUI" 2>/dev/null) bytes)"
}

  ###################
#####   POWER   #####
  ###################

device_get_battery_percent() {
    cat "$BATTERY/capacity" 2>/dev/null || echo 0
}

device_get_charging_status() {
    cat "$BATTERY/status" 2>/dev/null || echo "Discharging"
}

# A flat battery on the charger would otherwise boot, shut down and repeat. Any online supply that is not the
# battery is a charger.
device_low_battery_shutdown_ok() {
    for _p in /sys/class/power_supply/*; do
        [ "$_p" = "$BATTERY" ] && continue
        if [ "$(cat "$_p/online" 2>/dev/null)" = "1" ]; then
            log_message "$PLATFORM battery: charger online, not forcing a shutdown"
            return 1
        fi
    done
}

device_headphones_connected() {
    are_headphones_plugged_in
}

  #################
#####   FAN   #####
  #################

# The BSP's pwm-fan driver runs the fan itself from the SoC temperature (the board's rockchip,temp-trips:
# a step every 5 C from 50 to 70 C) and puts back any speed written while it does. pwm1_enable chooses:
# 1 the driver's own curve, 0 the speed in pwm1 (0-255). Spruce keeps it at 0 and sets the speed from
# System Settings > Fan Speed. Measured: about 2000 rpm at 50; the factory test expects about 7000 at 128
# and 11000 at 255.
AISLPC_FAN_PID="/tmp/aislpc_fan.pid"
AISLPC_FAN_LOW=100
AISLPC_FAN_MEDIUM=160
AISLPC_FAN_HIGH=255

aislpc_fan_dir() {
    for _h in /sys/class/hwmon/hwmon*; do
        [ "$(cat "$_h/name" 2>/dev/null)" = "pwmfan" ] && { echo "$_h"; return 0; }
    done
    return 1
}

has_fan() {
    aislpc_fan_dir >/dev/null
}

# A fixed speed, the driver's curve off.
aislpc_fan_pwm() {
    _fan="$(aislpc_fan_dir)" || return 1
    echo 0 > "$_fan/pwm1_enable" 2>/dev/null
    echo "$1" > "$_fan/pwm1" 2>/dev/null
}

# The SoC temperature in whole degrees C.
aislpc_soc_temp() {
    _zone=/sys/class/thermal/thermal_zone0
    for _z in /sys/class/thermal/thermal_zone*; do
        [ "$(cat "$_z/type" 2>/dev/null)" = "soc-thermal" ] && { _zone="$_z"; break; }
    done
    echo $(( $(cat "$_zone/temp" 2>/dev/null || echo 0) / 1000 ))
}

# Adaptive. The driver's curve switches at one temperature per step, so a game that sits on a step (Flycast
# held 48-51 C against its 50 C one) starts and stops the fan every few seconds. This one steps up at 52, 60,
# 68 and 73 C and only back down 5-6 C lower. The SoC starts throttling at 75 C.
aislpc_fan_adaptive() {
    _lvl=0
    _set=""
    while :; do
        _t="$(aislpc_soc_temp)"
        case "$_lvl" in
            0) [ "$_t" -ge 52 ] && _lvl=1 ;;
            1) if [ "$_t" -ge 60 ]; then _lvl=2; elif [ "$_t" -lt 46 ]; then _lvl=0; fi ;;
            2) if [ "$_t" -ge 68 ]; then _lvl=3; elif [ "$_t" -lt 55 ]; then _lvl=1; fi ;;
            3) if [ "$_t" -ge 73 ]; then _lvl=4; elif [ "$_t" -lt 63 ]; then _lvl=2; fi ;;
            4) [ "$_t" -lt 68 ] && _lvl=3 ;;
        esac
        if [ "$_lvl" != "$_set" ]; then
            case "$_lvl" in
                0) aislpc_fan_pwm 0 ;;
                1) aislpc_fan_pwm 50 ;;
                2) aislpc_fan_pwm "$AISLPC_FAN_LOW" ;;
                3) aislpc_fan_pwm "$AISLPC_FAN_MEDIUM" ;;
                4) aislpc_fan_pwm "$AISLPC_FAN_HIGH" ;;
            esac
            _set="$_lvl"
        fi
        sleep 3
    done
}

aislpc_fan_stop_adaptive() {
    [ -f "$AISLPC_FAN_PID" ] || return 0
    kill "$(cat "$AISLPC_FAN_PID")" 2>/dev/null
    rm -f "$AISLPC_FAN_PID"
}

# Apply $1, or the Fan Speed setting without one.
device_run_thermal_process() {
    has_fan || return 0
    _mode="${1:-$(get_config_value '.menuOptions."System Settings".fanSpeed.selected' "Adaptive")}"
    aislpc_fan_stop_adaptive
    case "$_mode" in
        Off)    aislpc_fan_pwm 0 ;;
        Low)    aislpc_fan_pwm "$AISLPC_FAN_LOW" ;;
        Medium) aislpc_fan_pwm "$AISLPC_FAN_MEDIUM" ;;
        High)   aislpc_fan_pwm "$AISLPC_FAN_HIGH" ;;
        *)
            aislpc_fan_adaptive </dev/null >/dev/null 2>&1 &
            echo $! > "$AISLPC_FAN_PID"
            ;;
    esac
    log_message "$PLATFORM: fan $_mode"
}

device_stop_thermal_process() {
    has_fan || return 0
    aislpc_fan_stop_adaptive
    aislpc_fan_pwm 0
}

  ####################
#####   FIRMWARE   #####
  ####################

# AisOS is the vendor's; spruce offers no update for it.
# For PyUI's About screen.
device_get_fw_version() {
    _ver=$(sed -n 's/^OS_VERSION="\{0,1\}\([^"]*\)"\{0,1\}$/\1/p' /etc/os-release 2>/dev/null)
    echo "AisOS${_ver:+ $_ver}"
}

check_if_fw_needs_update() {
    echo "false"
}

  ###################
#####   SLEEP   #####
  ###################

WAKE_ALARM_PATH="/sys/class/rtc/rtc0/wakealarm"

device_get_hw_epoch() {
    cat /sys/class/rtc/rtc0/since_epoch 2>/dev/null
}

# Through systemd, so the base's sleep hooks run. The call returns before the suspend, so wait for the sleep
# unit to finish: systemd-suspend.service is oneshot and stays "activating" for the whole suspend, and until
# it finishes logind refuses any new power action. Capped at 30 s so a stuck hook cannot hang the wake.
trigger_device_sleep() {
    systemctl suspend >/dev/null 2>&1 || return 1
    sleep 2
    _n=0
    while [ "$_n" -lt 60 ]; do
        case "$(systemctl show -p ActiveState --value systemd-suspend.service 2>/dev/null)" in
            activating|active|deactivating) sleep 0.5; _n=$((_n + 1)) ;;
            *) break ;;
        esac
    done
}

# The game is stopped and the panel dark across the suspend: a timed wake would otherwise light the panel and
# run the game until save_poweroff closes it. Only a manual wake restores both.
device_enter_sleep() {
    IDLE_TIMEOUT="$1"
    log_message "Entering sleep w/ IDLE_TIMEOUT of $IDLE_TIMEOUT"
    save_sleep_info "$IDLE_TIMEOUT" || return 1
    set_wake_alarm "$IDLE_TIMEOUT" "$WAKE_ALARM_PATH" || return 1
    signal_emulators STOP
    echo 0 > "$DEVICE_BACKLIGHT_PATH"
    device_stop_thermal_process
    trigger_device_sleep
}

aislpc_exit_sleep() {
    set_volume "$(get_volume_level)" false
    echo 0 >"$WAKE_ALARM_PATH" 2>/dev/null
    apply_backlight "$(get_backlight_level)"
    device_run_thermal_process
    signal_emulators CONT
}

signal_emulators() {
    for process in $EMU_PROCESSES; do
        killall -q -"$1" "$process" 2>/dev/null
    done
}

device_exit_sleep() {
    aislpc_exit_sleep
}

device_hdmi_connected() {
    [ -n "$HDMI_STATE_PATH" ] || return 1
    case "$(cat "$HDMI_STATE_PATH" 2>/dev/null)" in
        1|connected) return 0 ;;
        *) return 1 ;;
    esac
}

  ###################
#####   NETWORK   #####
  ###################

device_manages_own_wifi() {
    return 0
}

device_wifi_power_on() {
    aislpc_sync_connman_networks
    connmanctl enable wifi >/dev/null 2>&1
}

device_wifi_power_off() {
    connmanctl disable wifi >/dev/null 2>&1
}

device_start_dhcp_client() {
    return 0
}

device_stop_dhcp_client() {
    return 0
}

device_set_hostname() {
    hostname "$1" 2>/dev/null
}

aislpc_connman_connected() {
    case "$(connmanctl state 2>/dev/null | sed -n 's/^ *State = //p')" in
        ready|online) return 0 ;;
    esac
    return 1
}

# Wait up to $1 seconds for connman to be connected.
aislpc_wait_connman() {
    _w=0
    while [ "$_w" -lt "$1" ]; do
        aislpc_connman_connected && return 0
        sleep 1
        _w=$((_w + 1))
    done
    return 1
}

# AisOS loads the Wi-Fi driver and restarts connman within a couple of seconds at boot, and connman has been
# seen left idle from there until Wi-Fi was toggled by hand (2026-11-29, cause not found: the driver's logging
# pushes the boot out of the journal). So when a saved network is not joined a while after Wi-Fi is enabled,
# ask for a scan, which lets auto-connect run, and failing that power-cycle the radio.
device_extra_wifi_setup() {
    (
        mkdir /tmp/aislpc_wifi_nudge 2>/dev/null || exit 0
        trap 'rmdir /tmp/aislpc_wifi_nudge 2>/dev/null' EXIT
        ls -d /storage/.cache/connman/wifi_* >/dev/null 2>&1 || [ -f /storage/.cache/connman/wifi.config ] || exit 0
        aislpc_wait_connman 15 && exit 0
        wifi_setting_wanted || exit 0
        log_message "$PLATFORM: connman still not connected; asking for a scan"
        connmanctl scan wifi >/dev/null 2>&1
        aislpc_wait_connman 15 && { log_message "$PLATFORM: connected after the scan"; exit 0; }
        wifi_setting_wanted || exit 0
        log_message "$PLATFORM: still not connected; power-cycling Wi-Fi"
        connmanctl disable wifi >/dev/null 2>&1
        sleep 2
        connmanctl enable wifi >/dev/null 2>&1
        if aislpc_wait_connman 30; then
            log_message "$PLATFORM: connected after the power-cycle"
        else
            log_message "$PLATFORM: Wi-Fi did not connect"
        fi
    ) </dev/null >/dev/null 2>&1 &
}

# connman reads every *.config in its storage directory as provisioning, and picks up changes to them as they
# happen. Stock keeps its one network in wifi.config (wifictl rewrites it, and deletes connman's saved services,
# each time a network is joined from stock's menu); spruce keeps its own file beside it and never touches
# stock's. So a network joined in either OS is known to connman in both.
AISLPC_CONNMAN_DIR=/storage/.cache/connman
AISLPC_CONNMAN_CONFIG="$AISLPC_CONNMAN_DIR/spruce.config"
AISLPC_STOCK_WIFI_CONFIG="$AISLPC_CONNMAN_DIR/wifi.config"

# $1 as lowercase hex, which is how connman names a service (wifi_<mac>_<hex ssid>_<mode>_<security>) and how
# a provisioning file can name a network with no escaping at all.
aislpc_hex() {
    printf '%s' "$1" | od -An -v -tx1 | tr -d ' \n'
}

# A value as GLib's key files read it back: backslash and whitespace escaped (leading and trailing whitespace
# would otherwise be dropped).
aislpc_keyfile_escape() {
    printf '%s' "$1" | sed 's/\\/\\\\/g; s/ /\\s/g; s/\t/\\t/g'
}

# Write spruce.config from the card's networks. Rewritten only when it changes: connman reprovisions on every
# write, which can drop the link it is on. A network stock's wifi.config already provisions is left to it, so
# connman never has two provisions for one network.
aislpc_sync_connman_networks() {
    _tmp="$AISLPC_CONNMAN_CONFIG.tmp"
    _n=0
    mkdir -p "$AISLPC_CONNMAN_DIR" || return 1
    _stock_ssid="$(sed -n 's/^[[:space:]]*Name[[:space:]]*=[[:space:]]*//p' "$AISLPC_STOCK_WIFI_CONFIG" 2>/dev/null | head -n 1)"
    # umask before the file is opened: it holds passwords.
    (
        umask 077
        {
            echo "# Written by spruce (AISLPCCommon.sh) from /mnt/SDCARD/Saves/spruce/wpa_supplicant.conf."
            wpa_conf_list_networks | while IFS="$(printf '\t')" read -r _ssid _psk; do
                [ -n "$_ssid" ] || continue
                [ "$_ssid" = "$_stock_ssid" ] && continue
                _n=$((_n + 1))
                printf '\n[service_spruce_%s]\nType = wifi\nSSID = %s\n' "$_n" "$(aislpc_hex "$_ssid")"
                if [ -n "$_psk" ]; then
                    printf 'Passphrase = %s\n' "$(aislpc_keyfile_escape "$_psk")"
                fi
            done
        } > "$_tmp"
    ) || { rm -f "$_tmp"; return 1; }
    if ! grep -q '^\[service_' "$_tmp"; then
        rm -f "$_tmp"
        [ -e "$AISLPC_CONNMAN_CONFIG" ] || return 0
        rm -f "$AISLPC_CONNMAN_CONFIG"
        log_message "$PLATFORM: no saved networks; removed $AISLPC_CONNMAN_CONFIG"
        return 0
    fi
    if [ -f "$AISLPC_CONNMAN_CONFIG" ] && [ "$(cat "$_tmp")" = "$(cat "$AISLPC_CONNMAN_CONFIG")" ]; then
        rm -f "$_tmp"
        chmod 600 "$AISLPC_CONNMAN_CONFIG"
        return 0
    fi
    mv -f "$_tmp" "$AISLPC_CONNMAN_CONFIG" || { rm -f "$_tmp"; return 1; }
    log_message "$PLATFORM: gave connman $(grep -c '^\[service_' "$AISLPC_CONNMAN_CONFIG") network(s) from the card"
}

# connman's service for the SSID $1 among the networks it can see, or empty.
aislpc_connman_service() {
    connmanctl services 2>/dev/null | awk -v h="_$(aislpc_hex "$1")_managed_" '
        { for (i = 1; i <= NF; i++) if (substr($i, 1, 5) == "wifi_" && index($i, h)) { print $i; exit } }'
}

# Save a network ($1 SSID, $2 password, empty for an open one) on the card, provision it, and join it now if
# it is in range (otherwise connman joins it when it is). Never log the password.
device_wifi_connect() {
    wpa_conf_save_network "$1" "$2" || return 1
    aislpc_sync_connman_networks || return 1
    connmanctl enable wifi >/dev/null 2>&1
    connmanctl scan wifi >/dev/null 2>&1
    _svc="$(aislpc_connman_service "$1")"
    if [ -z "$_svc" ]; then
        log_message "$PLATFORM: $1 is saved but not in range; connman will join it when it is"
        return 0
    fi
    # connman tries a provisioned network as soon as it sees it; asking again while it does fails "In progress".
    _out="$(timeout 30 connmanctl connect "$_svc" 2>&1)"
    case "$_out" in
        *Connected*|*"In progress"*|*"Already connected"*) return 0 ;;
    esac
    aislpc_wait_connman 10 && return 0
    log_message "$PLATFORM: connman could not join $1: $_out"
    return 1
}

# Forget spruce's networks: the card's file and spruce.config, from which connman drops them. Not stock's
# network (wifi.config): stock's menu owns that. Not wpa_forget_all_networks either: with no NetworkManager it
# kills wpa_supplicant, which here is connman's.
device_wifi_forget_all() {
    [ -n "$WPA_SUPPLICANT_FILE" ] && printf '%s\n' "ctrl_interface=DIR=/var/run/wpa_supplicant" "update_config=1" \
        > "$WPA_SUPPLICANT_FILE"
    aislpc_sync_connman_networks
}

# For wifi.sh scan: connman's sweep, read back from the kernel's scan results, which carry the BSSID, channel
# and dBm that connmanctl does not print. One line per network: ssid, dBm, MHz, secured, bssid; iw escapes the
# SSID as \xHH, which PyUI decodes. Hidden networks are left out.
device_wifi_scan_networks() {
    connmanctl scan wifi >/dev/null 2>&1
    iw dev "${WIFI_IFACE:-wlan0}" scan dump 2>/dev/null | awk '
        function flush() {
            if (bssid != "" && ssid != "") printf "%s\t%d\t%d\t%d\t%s\n", ssid, sig, freq, sec, bssid
            bssid = ""; ssid = ""; sig = -100; freq = 0; sec = 0
        }
        /^BSS / { flush(); bssid = $2; sub(/\(.*/, "", bssid); next }
        /^[ \t]+freq:/ { freq = int($2) }
        /^[ \t]+signal:/ { sig = int($2) }
        /^[ \t]+SSID: / { ssid = $0; sub(/^[ \t]+SSID: /, "", ssid) }
        /^[ \t]+capability:/ && / Privacy/ { sec = 1 }
        /^[ \t]+(RSN|WPA):/ { sec = 1 }
        END { flush() }
    '
}

  #################
#####   AUDIO   #####
  #################

are_headphones_plugged_in() {
    [ -n "$HEADPHONE_STATE_PATH" ] && [ "$(cat "$HEADPHONE_STATE_PATH" 2>/dev/null)" = "1" ]
}

apply_playback_path() {
    if are_headphones_plugged_in; then
        amixer -q cset name="$AUDIO_PATH_CONTROL" "$AUDIO_PATH_HP" 2>/dev/null
    else
        amixer -q cset name="$AUDIO_PATH_CONTROL" "$AUDIO_PATH_SPK" 2>/dev/null
    fi
}

get_volume_level() {
    jq -r '.vol' "$SYSTEM_JSON" 2>/dev/null || echo 0
}

volume_up() {
    VOLUME_LV=$(get_volume_level)
    if [ "$VOLUME_LV" -lt 20 ]; then
        set_volume "$(( VOLUME_LV + 1 ))"
    fi
}

volume_down() {
    VOLUME_LV=$(get_volume_level)
    if [ "$VOLUME_LV" -gt 0 ]; then
        set_volume "$(( VOLUME_LV - 1 ))"
    fi
}

get_current_volume() {
    amixer get "${VOLUME_CONTROL:-Master}" 2>/dev/null | sed -n 's/.*\[\([0-9]\+\)%\].*/\1/p' | head -1
}

# Level before path: switching output with the old level applied makes a burst.
set_volume() {
    VOLUME_LV="$1"
    SAVE_TO_CONFIG="${2:-true}"

    VOLUME_PCT=$(( VOLUME_LV * 5 ))
    [ "$VOLUME_PCT" -gt 100 ] && VOLUME_PCT=100
    [ "$VOLUME_PCT" -lt 0 ] && VOLUME_PCT=0

    amixer -q sset -M "${VOLUME_CONTROL:-Master}" "${VOLUME_PCT}%" 2>/dev/null
    apply_playback_path
    log_message "$PLATFORM: volume ${VOLUME_LV}/20 (${VOLUME_PCT}%)"

    if [ "$SAVE_TO_CONFIG" = true ]; then
        save_volume_to_config_file "$VOLUME_LV" 2>/dev/null
    fi
}

# PyUI's volumeCmd: the 0-20 level PyUI has already saved.
apply_volume() {
    set_volume "$1" false
}

# The Pocket AIS has no Bluetooth controller (its UART feeds the LED MCU); these are for a model that has one.
device_bluetooth_up() {
    systemctl start bluetooth
}

device_bluetooth_down() {
    systemctl stop bluetooth
}

get_backlight_level() {
    get_display_level backlight 5
}

# Panel only, for PyUI's backlightCmd: PyUI saves the level itself, and its screensaver dim must not be saved.
apply_backlight() {
    level="$1"
    [ "$level" -lt 0 ] && level=0
    [ "$level" -gt 10 ] && level=10
    eval "raw=\$SYSTEM_BACKLIGHT_LEVEL_$level"
    echo "$raw" > "$DEVICE_BACKLIGHT_PATH"
    echo 0 > "${DEVICE_BACKLIGHT_PATH%/brightness}/bl_power" 2>/dev/null
}

device_set_backlight() {
    apply_backlight "$1"
    log_message "$PLATFORM: backlight ${level}/10 (raw $raw)"
    save_display_level backlight "$level"
}

apply_display_brightness() {
    _apply_panel_property brightness "$1"
}

apply_display_contrast() {
    _apply_panel_property contrast "$1"
}

apply_display_saturation() {
    _apply_panel_property saturation "$1"
}

apply_display_hue() {
    _apply_panel_property hue "$1"
}

# PyUI offers only the settings the panel has.
device_has_display_setting() {
    _panel="$(_panel_properties)"
    case " ${_panel#* } " in *" $1 "*) return 0 ;; esac
    return 1
}

PANEL_PROPERTIES_FILE="/tmp/panel_properties"

# "<connector> <property>..." of the first connected panel with colour properties, found once a boot.
_panel_properties() {
    [ -s "$PANEL_PROPERTIES_FILE" ] || modetest -c 2>/dev/null | awk '
        /^[0-9]+\t[0-9]+\t/ {
            if (connector != "" && properties != "") exit
            connector = ($3 == "connected" && $4 !~ /HDMI|Writeback/) ? $1 : ""
            properties = ""
        }
        /^\t[0-9]+ (brightness|contrast|saturation|hue):$/ {
            if (connector != "") properties = properties " " substr($2, 1, length($2) - 1)
        }
        END { if (connector != "" && properties != "") print connector properties }
        ' > "$PANEL_PROPERTIES_FILE"
    cat "$PANEL_PROPERTIES_FILE"
}

# $1: property; $2: level, 0-20. The properties run 0-100. Fails when the panel has no such property.
_apply_panel_property() {
    local _panel
    _panel="$(_panel_properties)"
    case " ${_panel#* } " in
        *" $1 "*) modetest -w "${_panel%% *}:$1:$(($2 * 5))" ;;
        *) return 1 ;;
    esac
}

device_backlight_down() {
    device_set_backlight $(( $(get_backlight_level) - 1 ))
}

device_backlight_up() {
    device_set_backlight $(( $(get_backlight_level) + 1 ))
}

# spruce's ALSA config: a softvol "Master" over dmix on the codec, named spruce_speaker; asound-setup.sh adds
# spruce_bt and the default.
ASOUND_SPRUCE_PCMS=1
device_write_default_asound_rc() {
    cat > "$ASOUND_CONF" <<ASOUND
pcm.spruce_speaker {
    type        plug
    slave.pcm   "softvol"
}

ctl.!default {
    type        hw
    card        0
}

pcm.ddmix {
    ipc_key     1024
    type        dmix
    slave {
        pcm         "hw:0,0"
        period_time 0
        period_size 1024
        buffer_size 4096
        rate        44100
    }
}

pcm.softvol {
    type        softvol
    slave {
        pcm     "ddmix"
    }
    control {
        name    "Master"
        card    0
    }
}
ASOUND
}

  #############################
#####   MENU LOOP HOOKS   #####
  #############################

post_pyui_exit() {
    log_message "post_pyui_exit not needed on this device" -v
}

# No LEDs unless the platform file defines them.
enable_or_disable_rgb() {
    log_message "No controllable RGB LED on this device" -v
}

rgb_led() {
    return 0
}

  ###############################
#####   EMULATION AND PORTS   #####
  ###############################

setup_for_retroarch() {
    case "$CORE" in
        easyrpg)      export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$EMU_DIR/lib-Flip" ;;
        yabasanshiro) export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$EMU_DIR/lib64" ;;
    esac

    case "$RA_BIN" in
        ra32.*)
            export CORE_DIR="$RA_DIR/.retroarch/cores"
            export GLIBC_TUNABLES=glibc.rtld.execstack=2
            ;;
        *)      export CORE_DIR="$RA_DIR/.retroarch/cores64" ;;
    esac

    if [ -f "$EMU_DIR/${CORE}_libretro.so" ]; then
        export CORE_PATH="$EMU_DIR/${CORE}_libretro.so"
    else
        export CORE_PATH="$CORE_DIR/${CORE}_libretro.so"
    fi

    echo "$RA_BIN"
}

device_prepare_for_ports_run() {
    :
}

device_cleanup_after_ports_run() {
    log_message "device_cleanup_after_ports_run unneeded on this device" -v
}

# Force-feedback rumble through the pad's evdev node. On a unit without a motor the kernel accepts the effect
# and nothing happens.
vibrate() {
    duration=""
    intensity="$(get_config_value '.menuOptions."System Settings".rumbleIntensity.selected' "Medium")"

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

    case "$intensity" in
        "Off")    return 0 ;;
        "Weak")   intensity=0xC000; tier_duration=200 ;;
        "Medium") intensity=0xFFFF; tier_duration=300 ;;
        "Strong") intensity=0xFFFF; tier_duration=450 ;;
        *)        intensity=0xFFFF; tier_duration=300 ;;
    esac
    [ -n "$duration" ] || duration="$tier_duration"

    [ -x /mnt/SDCARD/spruce/bin64/rumble ] || return 0
    /mnt/SDCARD/spruce/bin64/rumble "$EVENT_PATH_READ_INPUTS_SPRUCE" "$intensity" "$duration"
}

# There is no usable fb0 under DRM, so grab the KMS plane. spruce/bin/ffmpeg is the static build with the
# kmsgrab demuxer (bin64/ffmpeg has none).
take_screenshot() {
    screenshot_path="$1"
    [ -n "$screenshot_path" ] || return 1
    _ff=""
    for _c in /mnt/SDCARD/spruce/bin/ffmpeg /usr/bin/ffmpeg; do
        [ -x "$_c" ] && { _ff="$_c"; break; }
    done
    [ -n "$_ff" ] || {
        log_message "take_screenshot: no ffmpeg with kmsgrab available"
        return 1
    }
    mkdir -p "$(dirname "$screenshot_path")" 2>/dev/null

    if timeout 15 "$_ff" -hide_banner -loglevel error \
        -f kmsgrab -i - \
        -vf "hwdownload,format=bgr0,format=rgba${SCREENSHOT_FILTER:+,$SCREENSHOT_FILTER}" \
        -frames:v 1 -update 1 -y "$screenshot_path" >/dev/null 2>&1; then
        return 0
    fi

    rm -f "$screenshot_path" 2>/dev/null
    log_message "take_screenshot: kmsgrab capture failed"
    return 1
}

get_config_path() {
    echo "$SYSTEM_JSON"
}

# RetroArch's udev button indices; hotkey is SELECT (8). The entries shipped as "nul" are reset to "nul" too.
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

# spruce's bundled netcat needs an ELF loader path this base lacks; AisOS's busybox nc does the job.
send_menu_button_to_retroarch() {
    if pgrep -f "ra64.universal|retroarch" >/dev/null; then
        echo "MENU_TOGGLE" | /usr/bin/nc -u -w1 127.0.0.1 55355
    fi
}

  ####################
#####   SHUTDOWN   #####
  ####################

device_system_handles_sdcard_unmount() {
    return 0
}

device_needs_strict_unmount() {
    return 1
}

# Through systemd, so the card is unmounted cleanly. By the time these run, save_poweroff has stopped the
# frontend, so a refused request leaves a black screen with the backlight on. logind refuses one while another
# power action is still finishing, so retry for a while, then start the target directly.
aislpc_power_action() {
    _n=0
    while :; do
        _out="$(systemctl "$1" 2>&1)" && return 0
        _n=$((_n + 1))
        log_message "$PLATFORM: systemctl $1 refused (try $_n): $_out"
        [ "$_n" -ge 10 ] && break
        sleep 1
    done
    log_message "$PLATFORM: starting $1.target directly"
    systemctl start "$1.target" --job-mode=replace-irreversibly --no-block
}

device_run_reboot_cmd() {
    aislpc_power_action reboot
}

run_poweroff_cmd() {
    aislpc_power_action poweroff
}

# save_poweroff.sh closes spruce's runtime before its stage 2 powers off, and aisos_handoff.sh sees the runtime
# end. The marker (in /run: shared with the chroot, gone next boot) tells it to wait for the poweroff instead of
# bringing back the stock frontend, which also ended the session and killed stage 2 with it. HUP is ignored
# because stopping the session hangs up everything still on its terminal; SIG_IGN survives exec, so that covers
# stage 2 too.
device_prepare_for_poweroff() {
    device_stop_thermal_process
    touch /run/spruce-powering-off
    trap "" HUP
    sync
}

  #####################
#####   BRING-UP   #####
  #####################

aislpc_drm_holders() {
    find /proc/[0-9]*/fd -lname '/dev/dri/*' 2>/dev/null | while read -r _fd; do
        _tgt="$(readlink "$_fd" 2>/dev/null)" || continue
        _pid="${_fd#/proc/}"
        _pid="${_pid%%/*}"
        _cmd="$(tr '\0' ' ' < "/proc/$_pid/cmdline" 2>/dev/null)"
        [ -z "$_cmd" ] && _cmd="[$(cat "/proc/$_pid/comm" 2>/dev/null)]"
        echo "  pid $_pid ($_cmd) -> $_tgt"
    done
}

# A snapshot of the machine on every boot, for reading off the card.
aislpc_debug_dump() {
    {
        echo "================ $(date 2>/dev/null) ================"
        echo "--- platform $PLATFORM"
        echo "--- kernel cmdline"
        cat /proc/cmdline 2>&1
        echo "--- device tree model"
        tr -d '\0' < /sys/firmware/devicetree/base/model 2>&1; echo
        echo "--- os-release"
        grep -E "^(OS_NAME|OS_VERSION|HW_DEVICE|PRETTY_NAME)=" /etc/os-release 2>&1
        echo "--- block devices"
        cat /proc/partitions 2>&1
        echo "--- /dev/dri"
        ls -l /dev/dri/ 2>&1
        echo "--- drm connectors"
        for _s in /sys/class/drm/*/status; do
            [ -r "$_s" ] && echo "  $_s = $(cat "$_s" 2>/dev/null)"
        done
        echo "--- who holds /dev/dri"
        _h="$(aislpc_drm_holders)"
        [ -n "$_h" ] && echo "$_h" || echo "  (nobody)"
        echo "--- input devices"
        for _dir in /sys/class/input/event*; do
            echo "  $(basename "$_dir"): $(cat "$_dir/device/name" 2>/dev/null) key=$(cat "$_dir/device/capabilities/key" 2>/dev/null) abs=$(cat "$_dir/device/capabilities/abs" 2>/dev/null) ff=$(cat "$_dir/device/capabilities/ff" 2>/dev/null) sw=$(cat "$_dir/device/capabilities/sw" 2>/dev/null)"
        done
        echo "--- resolved: pad=$EVENT_PATH_READ_INPUTS_SPRUCE power=$EVENT_PATH_POWER volume=$EVENT_PATH_VOLUME on_pad=$VOLUME_KEYS_ON_PAD"
        echo "--- sound cards and controls"
        cat /proc/asound/cards 2>&1
        amixer controls 2>&1 | head -40
        echo "--- backlight"
        for _b in /sys/class/backlight/*; do
            echo "  $_b max=$(cat "$_b/max_brightness" 2>/dev/null) now=$(cat "$_b/brightness" 2>/dev/null)"
        done
        echo "--- power supplies"
        for _p in /sys/class/power_supply/*; do
            echo "  $_p type=$(cat "$_p/type" 2>/dev/null) online=$(cat "$_p/online" 2>/dev/null) status=$(cat "$_p/status" 2>/dev/null) capacity=$(cat "$_p/capacity" 2>/dev/null)"
        done
        echo "--- pwm / leds"
        ls /sys/class/pwm/ /sys/class/leds/ 2>&1
        echo "--- gpu devfreq steps"
        cat "$GPU_GOVENOR_DIR/available_frequencies" 2>&1
        echo "--- wifi / bt modules"
        lsmod 2>/dev/null | grep -iE "aic|rtl|rtw|bcm|wlan|btusb|hci" || echo "  no wifi/bt module loaded"
        echo "--- failed units"
        systemctl list-units --failed --no-pager --no-legend 2>&1 | head -20
        echo "--- mounts"
        mount 2>&1 | grep -E "SDCARD|mmcblk"
        echo "--- network (connman)"
        ip -4 -o addr show 2>&1 | grep -v " lo " || echo "  no IPv4 address"
        echo "  connman state: $(connmanctl state 2>&1 | tr '\n' ' ')"
    } >> "$AISLPC_DEBUG_LOG" 2>&1
}
