#!/bin/sh
# shellcheck shell=dash  # busybox ash supports `local`
# LCD backlight PWM frequency helpers. Source this file; it only defines functions.
# Data lives in miyoo_lcd_frequency.json beside this file (PyUI gets its options from launch.sh): each model names a
# profile (node, unit, frequency floors) and its default Hz. LCD_FREQ_ENTRY merges them.

LCD_FREQ_ENTRY='(.models[$m] // empty) as $e | (.profiles[$e.profile] // empty) + $e'

LCD_FREQ_TABLE="${LCD_FREQ_TABLE:-/mnt/SDCARD/spruce/scripts/platform/utils/miyoo/miyoo_lcd_frequency.json}"

# Echo the active Hz for <model>, or nothing for Default/unsupported.
lcd_freq_hz() {
    local model="$1" hz node
    hz="$(jq -r '(.lcdFrequency // 0) | tostring' "$SYSTEM_JSON" 2>/dev/null)"
    case "$hz" in
        ''|*[!0-9]*|0) return 0 ;;
    esac
    node="$(jq -r --arg m "$model" --arg hz "$hz" \
        "$LCD_FREQ_ENTRY | if .frequencies[\$hz] != null then .period_node else empty end" \
        "$LCD_FREQ_TABLE" 2>/dev/null)"
    [ -n "$node" ] && [ -e "$node" ] && echo "$hz"
    return 0
}

# Echo "0" then <model>'s frequencies in ascending order, space separated; nothing when the
# model is not in the table or its period node is missing.
lcd_freq_options() {
    local model="$1" opts
    opts="$(jq -r --arg m "$model" \
        "$LCD_FREQ_ENTRY | select(.period_node != null) | \"\\(.period_node) \\(.frequencies | keys | map(tonumber) | sort | map(tostring) | join(\" \"))\"" \
        "$LCD_FREQ_TABLE" 2>/dev/null)"
    [ -n "$opts" ] && [ -e "${opts%% *}" ] || return 0
    echo "0 ${opts#* }"
}

# Echo the raw backlight value for <model> <hz> <level 0-10>; nothing if hz is not in the table.
lcd_freq_raw() {
    local model="$1" hz="$2" level="$3" bounds min max
    bounds="$(jq -r --arg m "$model" --arg hz "$hz" \
        "$LCD_FREQ_ENTRY | .frequencies[\$hz] | select(. != null) | \"\\(.min) \\(.max)\"" \
        "$LCD_FREQ_TABLE" 2>/dev/null)"
    [ -n "$bounds" ] || return 0
    min="${bounds% *}"
    max="${bounds#* }"
    case "$level" in
        ''|*[!0-9]*) level=0 ;;
    esac
    [ "$level" -gt 10 ] && level=10
    echo $((min + level * (max - min) / 10))
}

# Write the PWM period for <model> at <hz> (0 = model default). Never creates the node.
lcd_freq_write_period() {
    local model="$1" hz="$2" info node unit default_hz
    info="$(jq -r --arg m "$model" \
        "$LCD_FREQ_ENTRY | \"\\(.period_node) \\(.period_unit) \\(.default_hz)\"" \
        "$LCD_FREQ_TABLE" 2>/dev/null)"
    [ -n "$info" ] || return 0
    node="${info%% *}"
    default_hz="${info##* }"
    unit="${info#* }"
    unit="${unit%% *}"
    [ -e "$node" ] || return 0
    [ -z "$hz" ] || [ "$hz" = "0" ] && hz="$default_hz"
    [ "$unit" = "ns" ] && hz=$((1000000000 / hz))
    echo "$hz" > "$node"
}
