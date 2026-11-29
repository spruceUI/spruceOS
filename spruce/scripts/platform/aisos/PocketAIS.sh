#!/bin/sh
# AISLPC Pocket AIS device functions: what AISLPCCommon.sh shares, plus this model's stick-ring LEDs.

. "/mnt/SDCARD/spruce/scripts/platform/aisos/AISLPCCommon.sh"

  ###################
#####   RGB LED   #####
  ###################

# The two stick rings are an RGB MCU on /dev/ttyS1, driven by stock's mcu_led binary (on the host rootfs, so
# reachable from the chroot). vcc-led is the rings' power rail, gated through the regulator's debugfs enable.
# The MCU takes fixed effects by number, not a colour per LED, so the RGB LED Settings colour+effect map to the
# nearest: a solid or breathing primary/secondary, or the MCU's own scrolling rainbow. Protocol from stock's
# mcu_led_ctrl.sh.
MCU_LED_DEV="/dev/ttyS1"
MCU_LED_POWER="/sys/kernel/debug/regulator/vcc-led/enable"
MCU_LED_STATE="/tmp/pocketais_led_state"
MCU_LED_INIT_FLAG="/tmp/pocketais_led_init"

mcu_led_bin() {
    command -v mcu_led 2>/dev/null || { [ -x /usr/bin/mcu_led ] && echo /usr/bin/mcu_led; }
}

has_rgb_leds() {
    [ -c "$MCU_LED_DEV" ] && [ -n "$(mcu_led_bin)" ]
}

# Power the ring rail. Cutting it drops the MCU's state, so a power-off also forces the next init.
mcu_led_power_on() {
    [ -w "$MCU_LED_POWER" ] && [ "$(cat "$MCU_LED_POWER" 2>/dev/null)" != "1" ] && echo 1 > "$MCU_LED_POWER"
    return 0
}

mcu_led_power_off() {
    rm -f "$MCU_LED_INIT_FLAG"
    [ -w "$MCU_LED_POWER" ] && echo 0 > "$MCU_LED_POWER" 2>/dev/null
    return 0
}

# Stock opens the MCU with "init 12 6" (12 LEDs, 6 per ring) before any mode change; once per power-up is enough.
mcu_led_init() {
    [ -f "$MCU_LED_INIT_FLAG" ] && return 0
    "$(mcu_led_bin)" "$MCU_LED_DEV" init 12 6 >/dev/null 2>&1
    touch "$MCU_LED_INIT_FLAG"
}

# RGB LED Settings LEDmaxScale (5-80) to the MCU's brightness. The MCU's range is not documented; stock ships
# bri 2, so the 5-80 scale is spread over 1-6 and clamped. TODO: confirm the real maximum on the unit.
mcu_led_brightness() {
    _scale="$(get_config_value '.menuOptions."RGB LED Settings".LEDmaxScale.selected' "15")"
    case "$_scale" in ''|*[!0-9]*) _scale=15 ;; esac
    _b=$(( _scale * 6 / 80 ))
    [ "$_b" -lt 1 ] && _b=1
    [ "$_b" -gt 6 ] && _b=6
    echo "$_b"
}

# A hex colour to a bucket naming which of R/G/B are lit (>=0x80): r g b rg gb br, or w for white/none.
mcu_led_colour_bucket() {
    _hex="$1"
    case "$_hex" in
        [0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]) : ;;
        *) _hex="FFFFFF" ;;
    esac
    _r=$((0x${_hex%????})); _rest="${_hex#??}"; _g=$((0x${_rest%??})); _b=$((0x${_rest#??}))
    _on=""
    [ "$_r" -ge 128 ] && _on="${_on}r"
    [ "$_g" -ge 128 ] && _on="${_on}g"
    [ "$_b" -ge 128 ] && _on="${_on}b"
    case "$_on" in ""|rgb) echo w ;; *) echo "$_on" ;; esac
}

# (effect, colour bucket) to an mcu_led chgmode number:
#   solid:  G1 B2 R3 G+B4 R+G5 B+R6 R+B+G7   scrolling 8   off 9
#   breath: G17 B18 R19 G+B20 R+G21 B+R22 R+B+G23
mcu_led_mode() {
    _eff="$1"; _bucket="$2"
    case "$_eff" in
        off) echo 9; return ;;
        rainbow|*multi*|scroll*) echo 8; return ;;
    esac
    case "$_eff" in
        breath*)
            case "$_bucket" in
                g) echo 17 ;; b) echo 18 ;; r) echo 19 ;;
                gb) echo 20 ;; rg) echo 21 ;; br) echo 22 ;; *) echo 23 ;;
            esac ;;
        *)
            case "$_bucket" in
                g) echo 1 ;; b) echo 2 ;; r) echo 3 ;;
                gb) echo 4 ;; rg) echo 5 ;; br) echo 6 ;; *) echo 7 ;;
            esac ;;
    esac
}

# Zones are ignored: one MCU drives both rings together. Args mirror the shared helper: $2 effect, $3 hex.
rgb_led() {
    has_rgb_leds || return 0
    rgb_leds_enabled || return 0
    flag_check "leds_forced_off" && return 0

    _bin="$(mcu_led_bin)"
    _effect="${2:-static}"
    _hex="${3:-FFFFFF}"

    case "$_effect" in
        0|off|disable)
            echo "off" > "$MCU_LED_STATE"
            "$_bin" "$MCU_LED_DEV" chgmode 9 6 >/dev/null 2>&1
            mcu_led_power_off
            return 0 ;;
    esac

    _mode="$(mcu_led_mode "$_effect" "$(mcu_led_colour_bucket "$_hex")")"
    echo "$_effect $_hex" > "$MCU_LED_STATE"
    mcu_led_power_on
    mcu_led_init
    "$_bin" "$MCU_LED_DEV" bri "$(mcu_led_brightness)" 6 >/dev/null 2>&1
    "$_bin" "$MCU_LED_DEV" chgmode "$_mode" 6 >/dev/null 2>&1
}

enable_or_disable_rgb() {
    has_rgb_leds || return 0
    if ! rgb_leds_enabled; then
        [ "$(cat "$MCU_LED_STATE" 2>/dev/null)" = "off" ] && return 0
        echo "off" > "$MCU_LED_STATE"
        "$(mcu_led_bin)" "$MCU_LED_DEV" chgmode 9 6 >/dev/null 2>&1
        mcu_led_power_off
    fi
}

# The Fn LED toggle: force the rings off until toggled back, independent of the setting.
toggle_led() {
    has_rgb_leds || return 0
    if flag_check "leds_forced_off"; then
        flag_remove "leds_forced_off"
        set_rgb_in_menu
    else
        rgb_led lr off
        flag_add "leds_forced_off" --tmp
    fi
}

# AisOS's own resume hook re-inits the rings in stock's mode (mcu_led_ctrl.sh init), whatever spruce's
# setting says, and the MCU forgot spruce's mode with the rail down. So after the base's resume: the saved
# colour and effect again, or the rings off.
device_exit_sleep() {
    aislpc_exit_sleep
    rm -f "$MCU_LED_INIT_FLAG" "$MCU_LED_STATE"
    has_rgb_leds || return 0
    if rgb_leds_enabled && ! flag_check "leds_forced_off"; then
        set_rgb_in_menu
    else
        echo "off" > "$MCU_LED_STATE"
        "$(mcu_led_bin)" "$MCU_LED_DEV" chgmode 9 6 >/dev/null 2>&1
        mcu_led_power_off
    fi
}
