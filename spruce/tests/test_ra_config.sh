#!/bin/sh
# emu/lib/ra_functions.sh, prepare_ra_config: what each RetroArch launch changes in the user's config.
. "$(dirname "$0")/lib.sh"
new_card
load_helpers
. "$SCRIPTS/emu/lib/ra_functions.sh"
log_message() { :; }

mkdir -p "$SD/RetroArch/platform"
seed="$SD/RetroArch/platform/retroarch-Brick.cfg.bak"
cp "$REPO/RetroArch/platform/retroarch-Brick.cfg.bak" "$seed"
live="$SD/Saves/ra-configs/retroarch-Brick.cfg"
EMU_JSON_PATH="$T/emu.json" GAME=g
echo '{}' > "$EMU_JSON_PATH"
rac='.menuOptions."RetroAchievements Settings"' emu='.menuOptions."Emulator Settings"'
value() { sed -n "s/^$1 = \"\(.*\)\"/\1/p" "$live"; }
hotkey="$RA_HOTKEY_LINE"

# --- the first launch, with nothing set
prepare_ra_config
changed="$(diff "$seed" "$live" | sed -n 's/^> \([^ ]*\) .*/\1/p')"
case "$changed" in ""|"$hotkey") ;; *) check "seeded, only the hotkey may change" "$hotkey" "$changed" ;; esac
check "same number of lines" "$(wc -l < "$seed")" "$(wc -l < "$live")"

# --- the user's own settings
sed -i 's/^video_smooth = .*/video_smooth = "mine"/; s/^savestate_auto_save = .*/savestate_auto_save = "true"/' "$live"
echo 'my_own_key = "1"' >> "$live"
cp "$live" "$T/before"
prepare_ra_config
check "nothing set in spruce: nothing changed" "" "$(diff "$T/before" "$live")"

set_config_value "$rac.modeToggle.selected" Hardcore
set_config_value "$rac.username.selected" 'me & co'
set_config_value "$rac.password.selected" 'a&b|c\d'
set_config_value "$emu.raAutoSave.selected" False
set_config_value "$emu.raAutoLoad.selected" True
echo '{"language":"French"}' > "$SD/Saves/spruce/shared-system.json"
prepare_ra_config
check "name with odd characters" 'me & co' "$(value cheevos_username)"
check "password with odd characters" 'a&b|c\d' "$(value cheevos_password)"
check "hardcore: no states loaded" "true true false" "$(value cheevos_enable) $(value cheevos_hardcore_mode_enable) $(value savestate_auto_load)"
check "auto save and language" "false 2" "$(value savestate_auto_save) $(value user_language)"
check "the user's settings are still there" "mine 1" "$(value video_smooth) $(value my_own_key)"
cp "$live" "$T/before"
prepare_ra_config; prepare_ra_config
check "again and again changes nothing" "" "$(diff "$T/before" "$live")"

set_config_value "$rac.enableOfflineProxy.selected" True
prepare_ra_config
check "offline proxy: not hardcore" "true false" "$(value cheevos_enable) $(value cheevos_hardcore_mode_enable)"
set_config_value "$rac.modeToggle.selected" Casual
prepare_ra_config
check "casual: states load" "true false true" "$(value cheevos_enable) $(value cheevos_hardcore_mode_enable) $(value savestate_auto_load)"

for key in Select:"$RA_SELECT_VAL" Start:"$RA_START_VAL" Menu:"$RA_HOME_VAL"; do
    set_config_value "$emu.raHotkeyTrimUI.selected" "${key%%:*}"
    prepare_ra_config
    check "hotkey on ${key%%:*}" "${key#*:}" "$(value "$hotkey")"
done

# --- achievements off for one console, in Manual mode
set_config_value "$rac.modeToggle.selected" Manual
echo '{"menuOptions":{"Achievements":{"selected":"Off"}}}' > "$EMU_JSON_PATH"
prepare_ra_config; prepare_ra_config
check "off on this console" false "$(value cheevos_enable)"
echo '{}' > "$EMU_JSON_PATH"
prepare_ra_config
check "back on for the next" true "$(value cheevos_enable)"
sed -i 's/^cheevos_enable = .*/cheevos_enable = "false"/' "$live"
prepare_ra_config
check "off in RetroArch itself: stays off" false "$(value cheevos_enable)"

# --- settings are only ever replaced, so every device's config has to have them
for file in "$REPO"/RetroArch/platform/retroarch-*.cfg.bak; do
    for key in cheevos_enable cheevos_hardcore_mode_enable cheevos_username cheevos_password \
        savestate_auto_save savestate_auto_load user_language; do
        check "$key in ${file##*/}" 1 "$(grep -c "^$key = " "$file")"
    done
done

finish
