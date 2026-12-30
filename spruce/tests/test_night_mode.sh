#!/bin/sh
# night_mode_watchdog.sh: which display profile is due. Its functions only, not its loop.
. "$(dirname "$0")/lib.sh"
new_card
sed '/^last="\$(cat/,$d' "$SCRIPTS/night_mode_watchdog.sh" > "$T/night_mode.sh"
grep -q '^profile_due()' "$T/night_mode.sh" || { echo "FAIL: functions not found"; exit 1; }
load_helpers
. "$T/night_mode.sh"

check "midnight" 0 "$(to_minutes 00:00)"
check "leading zeros aren't octal" 549 "$(to_minutes 09:09)"
check "last minute" 1439 "$(to_minutes 23:59)"
for bad in "" null 9:00 12:60 12-30; do check_status "not a time: '$bad'" 1 to_minutes "$bad"; done
check "later the same day" 60 "$(minutes_between 600 660)"
check "over midnight" 120 "$(minutes_between 1380 60)"

schedule() {
    printf '{"menuOptions":{"Display Settings":{"nightModeSchedule":{"subMenu":{"options":{"start":{"selected":"%s"},"end":{"selected":"%s"}}}}}}}' \
        "$1" "$2" > "$SPRUCE_CONFIG"
}
# due HH:MM LAST: "<profile> <when>" on day 100, in minutes from that day's midnight
day=$((100 * 1440))
local_now() { echo "$((day + $(to_minutes "$clock"))) $clock"; }
due() {
    clock="$1"
    _due="$(profile_due $((day + $2)))"
    [ -z "$_due" ] || echo "${_due% *} $((${_due#* } - day))"
}
schedule 21:00 07:00
check "evening" "night 1260" "$(due 21:05 1200)"
check "on the minute" "night 1260" "$(due 21:00 1259)"
check "already handled" "" "$(due 21:05 1260)"
check "after midnight: last evening's" "night -180" "$(due 01:00 -200)"
check "morning" "day 420" "$(due 08:00 0)"
check "both passed: only the latest" "day 420" "$(due 08:00 -1000)"
check "neither passed" "" "$(due 12:00 700)"
schedule 01:00 05:00
check "night that starts after midnight" "night 60" "$(due 02:00 0)"
schedule 21:00 21:00
check "same times: never" "" "$(due 21:05 0)"
echo '{' > "$SPRUCE_CONFIG"
check_status "unreadable config" 1 profile_due 0

# --- the profile night mode ends with, and the levels of each
apply_backlight() { echo "backlight $1" >> "$T/panel"; }
apply_display_brightness() { :; }
apply_display_contrast() { :; }
apply_display_saturation() { :; }
apply_display_hue() { echo "hue $1" >> "$T/panel"; }
echo '{"backlight":8,"hue":10,"warm_backlight":6,"warm_hue":16,"night_backlight":2}' > "$SYSTEM_JSON"
check "day until another is used" day "$(get_daytime_display_profile)"
run device_set_display_profile night
check "still day" day "$(get_daytime_display_profile)"
: > "$T/panel"
run device_set_display_profile warm
check "warm's levels on the panel" "backlight 6 hue 16" "$(joined < "$T/panel")"
run save_display_level backlight 5
check "saved to warm only" "8 5 2" "$(jq -r '"\(.backlight) \(.warm_backlight) \(.night_backlight)"' "$SYSTEM_JSON")"
run device_set_display_profile night
check "back to warm" warm "$(get_daytime_display_profile)"
check "night's level" 2 "$(get_display_level backlight 10)"
check "night's hue is day's" 10 "$(get_display_level hue 0)"
check "another profile's level" 16 "$(get_display_level hue 0 warm)"
check "day's, by night" 8 "$(get_display_level backlight 0 day)"
run device_set_display_profile day
run device_set_display_profile night
check "back to day" day "$(get_daytime_display_profile)"
check_status "unknown profile" 1 device_set_display_profile dusk
echo '{"daytime_display_profile":"night"}' > "$SYSTEM_JSON"
check "never night" day "$(get_daytime_display_profile)"

apply_display_rgb() { echo "$*" >> "$T/panel"; }
: > "$T/panel"
echo '{}' > "$SYSTEM_JSON"
run apply_saved_display_rgb skip_neutral
check "neutral gains left alone at boot" "" "$(cat "$T/panel")"
run apply_saved_display_rgb
echo '{"display_profile":"warm","disp_red":128,"warm_disp_green":108,"warm_disp_blue":77}' > "$SYSTEM_JSON"
run apply_saved_display_rgb skip_neutral
check "gains" "128 128 128 128 108 77" "$(joined < "$T/panel")"

# --- switching
: > "$T/switched"
device_set_display_profile() { echo "{\"display_profile\":\"$1\"}" > "$SYSTEM_JSON"; echo "$1" >> "$T/switched"; }
echo '{}' > "$SYSTEM_JSON"
switch_profile day >/dev/null
check "day is the default" "" "$(cat "$T/switched")"
switch_profile night >/dev/null
check "switched once" night "$(joined < "$T/switched")"
device_set_display_profile() { echo "$1" >> "$T/switched"; }
: > "$T/switched"
switch_profile day >/dev/null
check "tries three times" "day day day" "$(joined < "$T/switched")"

finish
