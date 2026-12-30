#!/bin/sh
# helperFunctions.sh: versions, buttons, flags, settings, messages, folders and upgrade scripts.
. "$(dirname "$0")/lib.sh"
new_card
load_helpers

# --- versions
# get_version needs a tr that knows [:space:]; Ubuntu's busybox has one that doesn't
[ "$(echo 'a b' | tr -d '[:space:]')" = ab ] && spaces="4.5.0-Beta:4.5.0-Beta" || spaces=
for case in "4.5.0:4.5.0" "3.3.1-20250123:3.3.1-20250123" $spaces \
    "4:0" "v4.5.0:0" "4.5.0-2025:0" "junk:0" ":0"; do
    echo "${case%:*}" > "$SD/spruce/spruce"
    check "get_version '${case%:*}'" "${case##*:}" "$(get_version)"
done
rm "$SD/spruce/spruce"
check "get_version without the file" 0 "$(get_version)"
echo 4.5.0 > "$SD/spruce/spruce"
check "release version" 4.5.0 "$(get_version_complex)"
: > "$SD/4.5.0-20260101"
check "nightly version" 4.5.0-20260101 "$(get_version_complex)"

check_status "older patch" 0 version_older_than 1.2.3 1.2.4
check_status "compared as numbers" 0 version_older_than 1.9.0 1.10.0
check_status "same version" 1 version_older_than 1.2.3 1.2.3
check_status "newer version" 1 version_older_than 2.0.0 1.99.99

check_status "beta before its release" 0 baseos_version_older 1.2.0-beta.1 1.2.0
check_status "release after its beta" 1 baseos_version_older 1.2.0 1.2.0-beta.1
check_status "beta of a later version" 1 baseos_version_older 1.3.0-beta.1 1.2.0
check_status "unreadable version" 2 baseos_version_older "" 1.2.0
check_status "unreadable latest version" 2 baseos_version_older 1.2.0 latest

# --- BaseOS or FlipBase
printf 'BASEOS_VERSION="1.2.0"\nBASEOS_TARGET=rg34xx\n' > "$T/etc/baseos-release"
check "BaseOS version" 1.2.0 "$(baseos_field VERSION)"
check "BaseOS project" spruceUI/BaseOS "$(baseos_repo)"
github_latest_version() { echo 1.3.0; }
check "BaseOS update found" true "$(baseos_fw_needs_update)"
github_latest_version() { return 1; }
TARGET_BASEOS_VERSION=1.2.0
check "offline: compared with the cfg" false "$(baseos_fw_needs_update)"
: > "$SD/baseos-rg34xx-1.3.0.bosupd"; : > "$SD/baseos-rg28xx-1.4.0.bosupd"
check "update file for this model" "$SD/baseos-rg34xx-1.3.0.bosupd" "$(baseos_local_update_file)"
printf 'FLIPBASE_VERSION=2.0.0\nFLIPBASE_TARGET=my355\n' > "$T/etc/flipbase-release"
check "FlipBase wins" 2.0.0 "$(baseos_field VERSION)"
check "FlipBase project" apommel/FlipBase "$(baseos_repo)"

# --- the button remapper
B_A="1 305"; B_B="1 304"; B_X="1 308"; B_L3=DOESNT_EXIST
echo '{}' > "$SYSTEM_JSON"
check "no mapping" "1 305" "$(buttons_acting_as 1)"
echo '{"button_mapping":{"1":2,"2":1}}' > "$SYSTEM_JSON"
check "A and B swapped: A" "1 304" "$(buttons_acting_as 1)"
check "A and B swapped: B" "1 305" "$(buttons_acting_as 2)"
echo '{"button_mapping":{"3":1}}' > "$SYSTEM_JSON"
check "two buttons as A" "1 305,1 308" "$(buttons_acting_as 1 | paste -sd, -)"
echo '{"button_mapping":{"1":3}}' > "$SYSTEM_JSON"
check "nothing left as A: the factory one" "1 305" "$(buttons_acting_as 1)"
check "a button the board lacks" "" "$(buttons_acting_as 13)"
echo '{' > "$SYSTEM_JSON"
check "unreadable system.json" "1 305" "$(buttons_acting_as 1)"

keys="$(printf '1 305\n1 304')"
check_status "line from a key" 0 line_from_keys "0.1 key 1 304 1" "$keys"
check_status "line from a longer code" 1 line_from_keys "0.1 key 1 3041 1" "$keys"
check_status "line from another key" 1 line_from_keys "0.1 key 1 308 1" "$keys"
check_status "no keys" 1 line_from_keys "0.1 key 1 305 1" ""
printf 'a key 1 305 1\nb key 1 353 1\n' > "$T/capture"
check "last line of the listed keys" "a key 1 305 1" "$(last_line_from_keys "$T/capture" "$keys")"
check "last_key_line skips the rider" "a key 1 305 1" "$(last_key_line "$T/capture" "1 305" "")"
check "last_key_line without keys" "" "$(last_key_line "$T/capture" "")"

# confirm reads A as yes and B as no
echo '{}' > "$SYSTEM_JSON"
getevent() { echo "0.1 key $pressed 1"; }
pressed="$B_A"; check_status "confirm: A" 0 confirm
pressed="$B_B"; check_status "confirm: B" 1 confirm

# --- flags
flag_add one
check_status "flag set" 0 flag_check one
check "flag is on the card" "one.lock" "$(ls "$SD/spruce/flags")"
flag_remove one
check_status "flag removed" 1 flag_check one
flag_add two --tmp
check "a --tmp flag is not on the card" "" "$(ls "$SD/spruce/flags")"
check_status "--tmp flag set" 0 flag_check two
flag_remove two
check_status "--tmp flag removed" 1 flag_check two

# --- log_message
log_file="$T/spruce.log"
log_message "shown" >/dev/null
log_message "hidden" -v >/dev/null
log_message "elsewhere" "" "$T/logs/other.log" >/dev/null
check "verbose message left out" "shown" "$(sed 's/.* - //' "$log_file")"
check "custom log file" "elsewhere" "$(sed 's/.* - //' "$T/logs/other.log")"
flag_add log_verbose --tmp
log_message "now logged" -v >/dev/null
check "verbose message logged" "-v - now logged" "$(tail -n 1 "$log_file" | cut -d' ' -f3-)"
flag_remove log_verbose

# --- settings
check "setting's default" "Off" "$(get_config_value '.menuOptions."A B".c.selected' Off)"
set_config_value '.menuOptions."A B".c.selected' 'x "y" $z'
check "setting saved" 'x "y" $z' "$(get_config_value '.menuOptions."A B".c.selected' Off)"
echo '{}' > "$SYSTEM_JSON"
set_pyui_config_value .theme SPRUCE
check "PyUI setting saved" SPRUCE "$(get_pyui_config_value .theme none)"
check "PyUI setting's default" none "$(get_pyui_config_value .nothing none)"
check "no UI language" "" "$(get_ui_language)"
echo '{"language":"French"}' > "$SD/Saves/spruce/shared-system.json"
check "UI language" French "$(get_ui_language)"

echo '{"label":"App","x":1}' > "$T/app.json"
app_label_hide "$T/app.json"; app_label_hide "$T/app.json"
check "app hidden, twice" '{"#label":"App","x":1}' "$(jq -cS . "$T/app.json")"
app_label_show "$T/app.json"; app_label_show "$T/app.json"
check "app shown, twice" '{"label":"App","x":1}' "$(jq -cS . "$T/app.json")"

# --- messages to PyUI must be JSON, whatever is in the text
tab="$(printf '\t')"
text="say \"hi\"${tab}C:\\dir"
: > "$T/messages"
log_and_display_message "$text" >/dev/null
check "quotes, tab and backslash" "$text" "$(jq -r '.args[0]' "$T/messages")"
: > "$T/messages"
log_and_display_message 'one\ntwo' >/dev/null
check "\\n is a line break" "one,two" "$(jq -r '.args[0]' "$T/messages" | paste -sd, -)"
: > "$T/messages"
display_text_with_percentage_bar 'a "b"' 50 >/dev/null
display_text_with_percentage_bar t 50 'c "d"' >/dev/null
display_text_with_percentage_bar t 50 bottom otaDownload >/dev/null
display_image_and_text img.png 'text "q"' >/dev/null
check "arguments of each message" '["a \"b\"","50"] ["t","50","c \"d\""] ["t","50","bottom","otaDownload"] ["img.png","text \"q\"","35","25","75"]' \
    "$(jq -c .args "$T/messages" | joined)"

# --- small ones
check "half way" 50 "$(calculate_progress_percent 5 10)"
check "nothing to do is done" 100 "$(calculate_progress_percent 0 0)"
check "past the end" 100 "$(calculate_progress_percent 11 10)"
check "known color" FF1100 "$(map_color_name_to_hex Orange)"
check "unknown color is white" FFFFFF "$(map_color_name_to_hex Beige)"

# --- the network proxy
proxy() {
    printf '{"menuOptions":{"Proxy Settings":{"enableProxy":{"selected":"%s"},"proxyAddress":{"selected":"%s"},"proxyPort":{"selected":"%s"}}}}' \
        "$1" "$2" "$3" > "$SPRUCE_CONFIG_JSON"
    http_proxy=old https_proxy=old
    set_network_proxy >/dev/null
    echo "${http_proxy:-} ${https_proxy:-}"
}
check "proxy on" "http://10.0.0.1:8080 http://10.0.0.1:8080" "$(proxy True 10.0.0.1 8080)"
check "proxy off" " " "$(proxy False 10.0.0.1 8080)"
check "proxy without an address" " " "$(proxy True "" 8080)"
check "proxy port is a word" " " "$(proxy True 10.0.0.1 http)"
check "proxy port out of range" " " "$(proxy True 10.0.0.1 65536)"

# --- merge_dir
mkdir -p "$T/from/shared/deep" "$T/from/only" "$T/to/shared"
echo new > "$T/from/shared/same"; echo old > "$T/to/shared/same"; echo kept > "$T/to/shared/mine"
echo x > "$T/from/shared/deep/a b"; echo x > "$T/from/.hidden"
merge_dir "$T/from" "$T/to"
check "merged tree" "./.hidden ./shared/deep/a b ./shared/mine ./shared/same" "$(cd "$T/to" && find . -type f | LC_ALL=C sort | joined)"
check "moved file wins" new "$(cat "$T/to/shared/same")"
check "source emptied" "" "$(ls -A "$T/from")"

# --- platform variants
PLATFORM=Child PLATFORM_PARENT=Parent
check "variant's names" "Child Parent" "$(platform_names | joined)"
check "neither file: its own name" "$T/p-Child.cfg" "$(platform_path "$T/p-%s.cfg")"
: > "$T/p-Parent.cfg"
check "the parent's file" "$T/p-Parent.cfg" "$(platform_path "$T/p-%s.cfg")"
: > "$T/p-Child.cfg"
check "its own file first" "$T/p-Child.cfg" "$(platform_path "$T/p-%s.cfg")"
check "no %s" "$T/plain" "$(platform_path "$T/plain")"
mkdir -p "$SD/RetroArch/platform"
echo seed > "$SD/RetroArch/platform/retroarch-Parent.cfg.bak"
cfg="$(ensure_ra_config_path)"
check "RetroArch config seeded" seed "$(cat "$cfg")"
echo mine > "$cfg"
check "RetroArch config not seeded again" mine "$(cat "$(ensure_ra_config_path)")"

# --- upgrade scripts
upgrades="$SD/App/spruceRestore/UpgradeScripts"
stamp="$SD/Saves/spruce/.lastUpdate"
mkdir -p "$upgrades"
for v in 4.2.0 4.3.0 4.4.0; do echo "echo $v >> '$T/ran'" > "$upgrades/$v.sh"; done
# upgrade [VERSION]: from that version, or without a stamp
upgrade() {
    : > "$T/ran"
    if [ -n "$1" ]; then echo "spruce_version=$1" > "$stamp"; else rm -f "$stamp"; fi
    ( run_upgrade_scripts ) >/dev/null 2>&1
    upgrade_status=$?
    ran="$(joined < "$T/ran")"
}
echo '{}' > "$SPRUCE_CONFIG_JSON"
upgrade ""
check "no stamp: all ran, in order" "4.2.0 4.3.0 4.4.0" "$ran"
check "stamp" "spruce_version=4.4.0" "$(cat "$stamp")"
upgrade 4.3.0
check "only newer ones ran" "4.4.0" "$ran"
upgrade 4.10.0
check "4.10 is newer than 4.4" "" "$ran"
for v in 4.9.0 4.10.0; do echo "echo $v >> '$T/ran'" > "$upgrades/$v.sh"; done
upgrade 4.4.0
check "4.9 before 4.10" "4.9.0 4.10.0" "$ran"
rm "$upgrades/4.9.0.sh" "$upgrades/4.10.0.sh"
echo '{"menuOptions":{"Network Settings":{"releaseChannel":{"selected":"Nightly"}}}}' > "$SPRUCE_CONFIG_JSON"
upgrade 4.4.0
check "nightly: the current version's runs again" "4.4.0" "$ran"
echo "exit 3" > "$upgrades/4.3.0.sh"
upgrade 4.1.0
check "stops at a failure" "1 4.2.0" "$upgrade_status $ran"
check "stamp before the failure" "spruce_version=4.2.0" "$(cat "$stamp")"

finish
