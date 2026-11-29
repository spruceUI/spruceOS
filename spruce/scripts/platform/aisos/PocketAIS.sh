#!/bin/sh
# AISLPC Pocket AIS device functions, on stock AisOS (a ROCKNIX fork). The userland is close enough to dArkMoss's
# that its functions are the base; this file replaces what AisOS does differently:
#
#   - connman owns Wi-Fi association and DHCP (not NetworkManager), and stock keeps the networks joined from
#     its own menu. Spruce leaves it in charge; joining a new network from Spruce is not wired up yet.
#   - sshd.service is the SSH unit, and the user's root key lives in /storage/.ssh.
#   - No dArkMoss release to update to.
#   - The battery and backlight nodes are found at source time (PocketAIS.cfg), not named.
#
# aisos_handoff.sh has already stopped Weston and PipeWire before spruce starts, so the panel and ALSA are ours
# exactly as on dArkMoss.

. "/mnt/SDCARD/spruce/scripts/platform/darkmoss/dArkMossCommon.sh"

# Spruce's own dropbear, as on the rest of the fleet: the spruce/happygaming login (aisos_handoff.sh adds the
# account to the chroot), and since spruce starts it, sessions land in the chroot, card at /mnt/SDCARD. Turning SSH
# on stops stock's sshd first (stop_foreign_ssh); turning it off stops both.
get_ssh_service_name() {
    echo "dropbearmulti"
}

# dArkMossCommon's device_init clears two RK817 registers by raw I2C (bus 0, 0x20). Which PMIC sits where on
# this board is not confirmed, so nothing writes to it blind. The mainline-leftover problem it fixes may
# apply here too (the unit has run a ROCKNIX mainline build): check 0x99/0xa4 by hand before enabling it.
clear_stale_pmic_power_en() {
    :
}

  #################
#####   INPUT   #####
  #################

# Does event node $1 declare key code $2?
aisos_node_has_key() {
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

# dArkMossCommon's version uses awk's ^, which a busybox awk may not have.
node_reports_volume_keys() {
    aisos_node_has_key "$1" 114 && aisos_node_has_key "$1" 115
}

# The candidates first (dArkMossCommon's lookup), then the first node that reports BTN_SOUTH and has axes:
# the pad, whatever this BSP calls it.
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
            aisos_node_has_key "$_ev" 304 && { _pad="/dev/input/$_ev"; break; }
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

  ###################
#####   POWER   #####
  ###################

device_get_battery_percent() {
    cat "$BATTERY/capacity" 2>/dev/null || echo 0
}

device_get_charging_status() {
    cat "$BATTERY/status" 2>/dev/null || echo "Discharging"
}

# Any online supply that is not the battery is a charger.
device_low_battery_shutdown_ok() {
    for _p in /sys/class/power_supply/*; do
        [ "$_p" = "$BATTERY" ] && continue
        if [ "$(cat "$_p/online" 2>/dev/null)" = "1" ]; then
            log_message "$PLATFORM battery: charger online, not forcing a shutdown"
            return 1
        fi
    done
}

# save_poweroff.sh closes spruce's runtime before its stage 2 powers off, and aisos_handoff.sh sees the runtime
# end. This marker (in /run: shared with the chroot, gone next boot) tells it to wait for the poweroff instead of
# bringing back the stock frontend, which also ended the session and killed stage 2 with it.
device_prepare_for_poweroff() {
    touch /run/spruce-powering-off
    darkmoss_prepare_for_poweroff
    darkmoss_shutdown_logo "$1"
}

  ####################
#####   FIRMWARE   #####
  ####################

check_if_fw_needs_update() {
    echo "false"
}

  ###################
#####   NETWORK   #####
  ###################

device_wifi_power_on() {
    connmanctl enable wifi >/dev/null 2>&1
}

device_wifi_power_off() {
    connmanctl disable wifi >/dev/null 2>&1
}

# TODO: join through connman (it needs an agent for the passphrase, or a provisioning file in
# /storage/.cache/connman). Until then the networks stock already knows are the ones there are.
device_wifi_connect() {
    log_message "$PLATFORM: joining a network from spruce is not supported yet; join it from the stock OS"
    return 1
}
