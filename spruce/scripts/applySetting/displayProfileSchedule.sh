#!/bin/sh

. /mnt/SDCARD/spruce/scripts/helperFunctions.sh
[ -r "$SYSTEM_JSON" ] || exit 0

worker=/tmp/display-profile-schedule.pid

if [ -f "$worker" ]; then
    read -r pid < "$worker"
    rm -f "$worker"
    command -v _wd_runs_script >/dev/null 2>&1 ||
        . /mnt/SDCARD/spruce/scripts/platform/utils/watchdog_launcher.sh
    case "$pid" in
        ''|*[!0-9]*) ;;
        *) _wd_runs_script "$pid" "$0" 2>/dev/null && kill "$pid" 2>/dev/null ;;
    esac
fi

read -r schedule start end <<EOF
$(jq -r '.menuOptions."Display Settings".displayProfileSchedule | [
    .selected // "False",
    ((.subMenu.options.nightProfileStart.selected // "20:00") | split(":") | (.[0] | tonumber) * 60 + (.[1] | tonumber)),
    ((.subMenu.options.nightProfileEnd.selected // "07:00") | split(":") | (.[0] | tonumber) * 60 + (.[1] | tonumber))
] | @tsv' /mnt/SDCARD/Saves/spruce/spruce-config.json)
EOF

duration=$(((end - start + 1440) % 1440))
[ "$schedule" = True ] && [ "$duration" -ne 0 ] || exit 0

last_target=""

apply_scheduled_profile() {
    local zone hour minute second minutes elapsed remaining target current tmp val setting
    local TZ="$TZ"
    zone=$(jq -r '.timezone // empty' /mnt/SDCARD/Saves/spruce/shared-system.json 2>/dev/null)
    [ -n "$zone" ] && [ -f "/mnt/SDCARD/spruce/zoneinfo/$zone" ] && export TZ=":/mnt/SDCARD/spruce/zoneinfo/$zone"
    read -r hour minute second <<EOF
$(date '+%H %M %S')
EOF
    minutes=$((${hour#0} * 60 + ${minute#0}))
    elapsed=$(((minutes - start + 1440) % 1440))
    if [ "$elapsed" -lt "$duration" ]; then
        target=night
        remaining=$((duration - elapsed))
    else
        target=day
        remaining=$((1440 - elapsed))
    fi

    if [ "$target" != "$last_target" ]; then
        last_target="$target"
        current=$(jq -r '.display_profile // "day"' "$SYSTEM_JSON" 2>/dev/null)
        if [ "$current" != "$target" ]; then
            tmp="$SYSTEM_JSON.tmp.$$"
            if jq --arg p "$target" '.display_profile = $p' "$SYSTEM_JSON" > "$tmp" && mv "$tmp" "$SYSTEM_JSON"; then
                val="$(get_display_level backlight)"
                case "$val" in ''|*[!0-9]*) ;; *) command -v apply_backlight >/dev/null 2>&1 && apply_backlight "$val" ;; esac
                for setting in contrast saturation brightness hue; do
                    command -v "apply_display_$setting" >/dev/null 2>&1 || continue
                    val="$(get_display_level "$setting")"
                    case "$val" in ''|*[!0-9]*) ;; *) "apply_display_$setting" "$val" ;; esac
                done
            else
                rm -f "$tmp"
            fi
        fi
    fi

    delay=$((remaining * 60 - ${second#0}))
    [ "$delay" -gt 1800 ] && delay=1800
}

apply_scheduled_profile
(
    while :; do
        trap 'kill "$!" 2>/dev/null; wait "$!" 2>/dev/null; exit 0' TERM INT
        sleep "$delay" &
        wait "$!" || exit 1
        trap - TERM INT
        apply_scheduled_profile
    done
) </dev/null >/dev/null 2>&1 &

set -C
echo "$!" > "$worker" || kill "$!" 2>/dev/null
