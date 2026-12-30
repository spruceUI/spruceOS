#!/bin/sh
# runtimeHelper.sh: whether an update is offered, which update file is used, and what gets unpacked for a device.
. "$(dirname "$0")/lib.sh"
new_card
load_helpers
load_functions "$SCRIPTS/runtimeHelper.sh" fetch_release_info check_for_update check_for_update_file \
    unstage_archive unstage_archives_wanted
log_message() { :; }
read_only_check() { :; }
wifi_available_on_device() { :; }
internet_reachable() { :; }

ota="$SD/App/-OTA" config="$SD/App/-OTA/config.json"
mkdir -p "$ota"
printf '{\n  "wifi": 1,\n  "x": 0\n}\n' > "$SYSTEM_JSON"

# curl fails with $T/curl's next line, 0 being success, and answers with $T/feed
curl() {
    echo "$*" >> "$T/curl_calls"
    _rc="$(sed -n 1p "$T/curl")"; sed -i 1d "$T/curl"
    [ "${_rc:-0}" = 0 ] || return "$_rc"
    while [ "$1" != -o ]; do shift; done
    cp "$T/feed" "$2"
}
feed() { printf 'RELEASE_VERSION=%s\r\nNIGHTLY_VERSION=%s\nNIGHTLY_COMMIT=%s\n' "$1" "$2" "${3:-}" > "$T/feed"; }
# installed VERSION [COMMIT]: forgets what was offered before
marker=none
installed() {
    rm -f "${SD:?}/$marker" "${SD:?}/commits_nightly.txt" "${ota:?}/last_check.timestamp"
    flag_remove update_available; flag_remove update_prompted
    echo "${1%%-*}" > "$SD/spruce/spruce"
    case "$1" in *-*) marker="$1"; : > "$SD/$1"; echo "Last commit: ${2:-}" > "$SD/commits_nightly.txt" ;; esac
    echo '{"label":"Check for Updates"}' > "$config"
}
channel() { set_config_value '.menuOptions."Network Settings".releaseChannel.selected' "$1"; }
# the update app's label after a check
offered() {
    : > "$T/curl_calls"
    check_for_update >/dev/null 2>&1
    jq -r .label "$config"
}
yes="Update Available" no="Check for Updates"
: > "$T/curl"

# --- the stable channel
channel Stable
feed 4.10.0 4.11.0-20260301
installed 4.9.0; check "4.10 after 4.9" "$yes" "$(offered)"
check "the version shown" "Version 4.10.0 is available" "$(jq -r .description "$config")"
check "nothing left behind" "config.json last_check.timestamp" "$(ls "$ota" | grep -v lastgood | joined)"
installed 4.10.0; check "same version" "$no" "$(offered)"
installed 4.11.0; check "newer than the release" "$no" "$(offered)"
installed 4.10.0-20260101; check "the release of the installed nightly" "$yes" "$(offered)"

# --- the nightly channel. No a, c, e, p or s in the commits: Ubuntu's busybox takes [:space:] for letters.
channel Nightly
installed 4.10.0; check "a nightly of a later version" "$yes" "$(offered)"
installed 4.11.0-20260201 ddddddd; check "a later nightly" "$yes" "$(offered)"
installed 4.11.0-20260401 ddddddd; check "an earlier nightly" "$no" "$(offered)"
feed 4.10.0 4.11.0-20260301 BBBBBBBBB
installed 4.11.0-20260301 bbbbbbbbb; check "the same nightly" "$no" "$(offered)"
installed 4.11.0-20260301 ddddddddd; check "the same nightly rebuilt" "$yes" "$(offered)"
check "the build shown" "A new build of version 4.11.0-20260301 (bbbbbbb) is available" "$(jq -r .description "$config")"

# --- when it asks again
channel Stable
feed 4.10.0 none
installed 4.9.0; offered >/dev/null
check_status "first time: tells the user" 0 flag_check update_available
flag_remove update_available
offered >/dev/null
check "within a day: doesn't even look" "" "$(cat "$T/curl_calls")"
echo 1000 > "$ota/last_check.timestamp"; offered >/dev/null
check_status "a day later, same version: doesn't tell again" 1 flag_check update_available
echo 1000 > "$ota/last_check.timestamp"; feed 4.10.1 none; offered >/dev/null
check_status "a newer version: tells again" 0 flag_check update_available
echo 99999999999 > "$ota/last_check.timestamp"; offered >/dev/null
check "clock behind the last check: looks" 1 "$(wc -l < "$T/curl_calls" | tr -d ' ')"

# --- trouble on the way
# after CODES: what is offered when curl's first calls end with these
after() {
    installed 4.9.0
    echo "$1" | tr ' ' '\n' > "$T/curl"
    offered
}
check "first server down: the next" "$yes" "$(after "22")"
check "certificate refused: again without checking it" "$yes" "$(after "60")"
check "only that once" "1 of 2" "$(grep -c -e '-k ' "$T/curl_calls") of $(wc -l < "$T/curl_calls" | tr -d ' ')"
check "all servers down" "$no" "$(after "22 22 22")"
echo '<html>login</html>' > "$T/feed"
installed 4.9.0; check "a login page instead" "$no" "$(offered)"
check "download folder removed" "config.json last_check.timestamp" "$(ls "$ota" | grep -v lastgood | joined)"
feed 4.10.0 none
printf '{\n  "wifi": 0,\n  "x": 0\n}\n' > "$SYSTEM_JSON"
installed 4.9.0; check "WiFi off" "$no " "$(offered) $(cat "$T/curl_calls")"
printf '{\n  "wifi": 1\n}\n' > "$SYSTEM_JSON"
internet_reachable() { return 1; }
installed 4.9.0; check "offline" "$no " "$(offered) $(cat "$T/curl_calls")"

# --- an update file on the card
check_status "no update file" 1 check_for_update_file
: > "$SD/spruceV4.4.9.7z"; : > "$SD/spruceV4.4.10.7z"; : > "$SD/spruceV4.4.7z"
check_for_update_file >/dev/null
check "the newest update file" "$SD/spruceV4.4.10.7z" "$UPDATE_FILE"
rm "$SD/spruceV4.4.9.7z" "$SD/spruceV4.4.10.7z" "$SD/spruceV4.4.7z"
mkdir "$ota/tmp"; : > "$ota/tmp/ota_queue"
check_status "an OTA put off" 0 check_for_update_file

# --- archives for this device
# wanted WIDTH HEIGHT CONTROLLER RA64 RA32
wanted() {
    archives="$SD/spruce/archives"
    rm -rf "${archives:?}"
    mkdir -p "$archives/staging" "$archives/preMenu" "$archives/preCmd"
    for _name in overlays_640x480 overlays_1280x720 autoconfig cores32 cores64; do : > "$archives/staging/$_name.7z"; done
    DISPLAY_WIDTH="$1" DISPLAY_HEIGHT="$2" DEVICE_CAN_USE_EXTERNAL_CONTROLLER="$3" DEVICE_USES_64_BIT_RA="$4" DEVICE_HAS_32_BIT_RA="$5"
    unstage_archives_wanted
    ls "$archives/preMenu" | sed 's/\.7z//' | joined
}
check "64-bit, 1280x720" "autoconfig cores64 overlays_1280x720" "$(wanted 1280 720 true true false)"
check "both RetroArches" "cores32 cores64 overlays_640x480" "$(wanted 640 480 false true true)"
check "32-bit, 752x560 takes 640x480 overlays" "cores32 overlays_640x480" "$(wanted 752 560 false false false)"

finish
