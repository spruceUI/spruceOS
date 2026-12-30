#!/bin/sh
# Switches the display profile at the times in Display Settings > Night Mode Times.
#
# It acts when a set time has passed since the last check, so one that passed while the device was
# off or asleep is caught up on, and a profile picked by hand stays until the next set time.
# Night mode ends with the profile that was last in use before it, Day or Warm.
# launch_night_mode_watchdog starts it, only while the schedule is on.
#
# The clock can be wrong for a while after power-on: 1970, or some later date, until the RTC or the
# network sets it. Times here are whole minutes since 1970.

. /mnt/SDCARD/spruce/scripts/helperFunctions.sh

SPRUCE_CONFIG="/mnt/SDCARD/Saves/spruce/spruce-config.json"
SHARED_SYSTEM_JSON="/mnt/SDCARD/Saves/spruce/shared-system.json"
ZONEINFO_DIR="/mnt/SDCARD/spruce/zoneinfo"
# When a set time was last dealt with. A card can move between devices, each with its own profile.
LAST_HANDLED_FILE="$NIGHT_MODE_STATE_PREFIX$PLATFORM"

DAY_MINUTES=1440
# 2025-01-01, as in timesync.py. An earlier clock has not been set yet.
EARLIEST_CLOCK=28928160
# At power-on, how long to wait for a clock that is behind the last handled time. After that it
# is taken as right: the clock must have been ahead before.
CLOCK_WAIT_SECONDS=600
CLOCK_POLL_SECONDS=5
CHECK_SECONDS=10
SWITCH_CHECK_SECONDS=2
# A clock set back by less than this is a small correction: wait for it to catch up.
MAX_SETBACK_MINUTES=3

# "<minutes since 1970> <HH:MM>", in the timezone picked in PyUI, which sets TZ only for itself.
local_now() {
    _tz="$(jq -r '.timezone // empty' "$SHARED_SYSTEM_JSON" 2>/dev/null)"
    if [ -n "$_tz" ] && [ -f "$ZONEINFO_DIR/$_tz" ]; then
        _date="$(TZ=":$ZONEINFO_DIR/$_tz" date "+%s %H:%M")"
    else
        _date="$(date "+%s %H:%M")"
    fi
    echo "$((${_date% *} / 60)) ${_date#* }"
}

# "HH:MM" as minutes since midnight. Fails on anything else.
to_minutes() {
    case "$1" in
        [0-2][0-9]:[0-5][0-9]) ;;
        *) return 1 ;;
    esac
    _hour="${1%:*}"
    _minute="${1#*:}"
    echo $((${_hour#0} * 60 + ${_minute#0}))
}

# Minutes from time of day $1 forward to $2, over midnight if need be.
minutes_between() {
    echo $((($2 - $1 + DAY_MINUTES) % DAY_MINUTES))
}

# Prints "night <when>", or "day <when>" when night mode ends, for the latest set time after $1.
# Prints nothing if none has passed since.
profile_due() {
    _times="$(jq -r '.menuOptions."Display Settings".nightModeSchedule.subMenu.options
        | "\(.start.selected) \(.end.selected)"' "$SPRUCE_CONFIG" 2>/dev/null)"
    _start="$(to_minutes "${_times% *}")" && _end="$(to_minutes "${_times#* }")" || return 1
    [ "$_start" -ne "$_end" ] || return 0

    _now="$(local_now)"
    _time_of_day="$(to_minutes "${_now#* }")" || return 1
    _now="${_now% *}"
    _profile=night
    _age="$(minutes_between "$_start" "$_time_of_day")"
    _day_age="$(minutes_between "$_end" "$_time_of_day")"
    if [ "$_day_age" -lt "$_age" ]; then
        _profile=day
        _age="$_day_age"
    fi
    [ $((_now - _age)) -gt "$1" ] && echo "$_profile $((_now - _age))"
    return 0
}

save_last_handled() {
    echo "$1" > "$LAST_HANDLED_FILE"
}

# Switches to profile $1, and again if the save failed or another write to SYSTEM_JSON, such as a
# volume change, was made from a copy read before the switch and undid it.
switch_profile() {
    for _attempt in 1 2 3; do
        [ "$(jq -r '.display_profile // "day"' "$SYSTEM_JSON")" = "$1" ] && return 0
        log_message "Night mode schedule: switching to the $1 display profile"
        device_set_display_profile "$1"
        sleep "$SWITCH_CHECK_SECONDS"
    done
}

last="$(cat "$LAST_HANDLED_FILE" 2>/dev/null)"
case "$last" in *[!0-9]*) last="" ;; esac

waited=0
while true; do
    now=$(($(date +%s) / 60))
    if [ "$now" -ge "$EARLIEST_CLOCK" ]; then
        [ "$now" -ge "${last:-0}" ] && break
        [ "$waited" -ge "$CLOCK_WAIT_SECONDS" ] && break
    fi
    sleep "$CLOCK_POLL_SECONDS"
    waited=$((waited + CLOCK_POLL_SECONDS))
done

# Just turned on in the menu (no file), or the clock was ahead: only times from now on count.
if [ -z "$last" ] || [ "$now" -lt "$last" ]; then
    last="$now"
    save_last_handled "$now"
fi

switched_for=0  # the set time last switched for
while true; do
    epoch="$(date +%s)"
    now=$((epoch / 60))

    if [ "$now" -ge "$EARLIEST_CLOCK" ] && [ $((last - now)) -gt "$MAX_SETBACK_MINUTES" ]; then
        # The clock was ahead. If that caused a switch, go back to what fits the right time.
        last="$now"
        [ "$switched_for" -gt "$now" ] && last=0
        save_last_handled "$now"
    fi

    # Some devices keep running while asleep, with this marker up. An unreadable config is one
    # PyUI is writing, and without SYSTEM_JSON (a new card) there is nowhere to save the profile:
    # the next check covers this one too.
    if [ "$now" -gt "$last" ] && [ "$now" -ge "$EARLIEST_CLOCK" ] && [ -s "$SYSTEM_JSON" ] \
        && [ ! -e /tmp/sleep_helper_started ] && due="$(profile_due "$last")"; then
        last="$now"
        if [ -n "$due" ]; then
            switched_for="${due#* }"
            case "$due" in
                night*) switch_profile night ;;
                *) switch_profile "$(get_daytime_display_profile)" ;;
            esac
            save_last_handled "$now"
        fi
    fi

    # Checks land on the minute.
    pause=$((60 - epoch % 60))
    [ "$pause" -gt "$CHECK_SECONDS" ] && pause="$CHECK_SECONDS"
    sleep "$pause"
done
