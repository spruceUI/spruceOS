#!/bin/sh
# emu/lib/ra_functions.sh: achievements mode, languages, and saves when a game's core changes.
. "$(dirname "$0")/lib.sh"
new_card
load_helpers
. "$SCRIPTS/emu/lib/ra_functions.sh"
log_message() { :; }

# --- achievements
echo '{"menuOptions":{"RetroAchievements Settings":{"modeToggle":{"selected":"Hardcore"},"username":{"selected":"me"},"password":{"selected":"old"}}}}' > "$SPRUCE_CONFIG_JSON"
EMU_JSON_PATH="$T/emu.json" GAME=g
echo '{}' > "$EMU_JSON_PATH"
check "console without the option" Hardcore "$(resolve_cheevos_mode)"
echo '{"menuOptions":{"Achievements":{"selected":"Off","overrides":{"h":"Default"}}}}' > "$EMU_JSON_PATH"
check "console off" Disabled "$(resolve_cheevos_mode)"
check "game on again" Hardcore "$(GAME=h; resolve_cheevos_mode)"

PLATFORM_CFG="$T/retroarch.cfg"
saved() { jq -r '.menuOptions."RetroAchievements Settings" | "\(.username.selected) \(.password.selected)"' "$SPRUCE_CONFIG_JSON"; }
printf 'cheevos_username = "me"\ncheevos_password = "new=1"\n' > "$PLATFORM_CFG"
backup_rac_creds_to_spruce_cfg
check "password changed in RetroArch is kept" "me new=1" "$(saved)"
printf 'cheevos_username = "me"\ncheevos_password = ""\n' > "$PLATFORM_CFG"
backup_rac_creds_to_spruce_cfg
check "blanked password isn't" "me new=1" "$(saved)"

# --- languages
check "RetroArch language" 7 "$(ra_language_for_ui_language "Portuguese (BR)")"
check "RetroArch has no such language" "" "$(ra_language_for_ui_language Klingon)"

# --- a changed core
saves="$SD/Saves/saves" states="$SD/Saves/states"
EMU_NAME=GBA ROM_FILE="$SD/Roms/GBA/Game (USA).gba"
CORE_PATH=/cores/mgba_libretro.so
check "first launch remembers the core" mGBA "$(get_cached_core_path)"
CORE_PATH=/cores/gpsp_libretro.so
check "the last core, not this one" mGBA "$(get_cached_core_path)"
cache_core_path gpSP
check "new core remembered" gpSP "$(get_cached_core_path)"
cache_core_path UNKNOWN
check "UNKNOWN is no core to change from" "gpSP gpSP" "$(get_cached_core_path) $(cat "$SD/Saves/spruce/last_core_run/GBA/Game (USA).gba")"

mkdir -p "$saves/mGBA" "$saves/gpSP" "$states/gpSP"
echo mgba > "$saves/mGBA/Game (USA).srm"
echo other > "$saves/mGBA/Game (USA) 2.srm"
echo gpsp > "$saves/gpSP/Game (USA).srm"
echo state > "$states/gpSP/Game (USA).state.auto"
keep='.menuOptions."Emulator Settings".keepSavesBetweenCores.selected'
set_config_value "$keep" Never
handle_changed_core mGBA gpSP
check "Never: save left" gpsp "$(cat "$saves/gpSP/Game (USA).srm")"
check "Never: state left" 1 "$(ls "$states/gpSP" | grep -c 'auto$')"
set_config_value "$keep" Always
handle_changed_core mGBA gpSP
check "Always: save copied" mgba "$(cat "$saves/gpSP/Game (USA).srm")"
check "Always: old core keeps its save" mgba "$(cat "$saves/mGBA/Game (USA).srm")"
check "Always: replaced save kept" gpsp "$(cat "$saves/gpSP/Game (USA).srm.bak-"*)"
check "Always: another game's save left alone" "" "$(ls "$saves/gpSP" | grep 'USA) 2')"
check "Always: the state of the other save set aside" 0 "$(ls "$states/gpSP" | grep -c 'auto$')"

finish
