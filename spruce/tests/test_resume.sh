#!/bin/sh
# The game switcher's list (button_actions.sh), and what a boot goes into (runtimeHelper.sh).
. "$(dirname "$0")/lib.sh"
new_card
load_helpers
load_functions "$SCRIPTS/button_actions.sh" update_gameswitcher_json
load_functions "$SCRIPTS/runtimeHelper.sh" auto_resume_game set_up_boot_action
log_message() { :; }

# --- the game switcher
list="$SD/Saves/gameswitcher.json"
mkdir -p "$SD/Roms/GBA"
# play NAME: with the command the menu launches it by
play() { update_gameswitcher_json "\"$SD/Emu/GBA/../../spruce/scripts/emu/standard_launch.sh\" \"$SD/Roms/GBA/$1\"" shot; }
first() { jq -r '.[0] | "\(.game_system_name) \(.rom_file_path)"' "$list"; }
count=0
# shellcheck disable=SC2016
for name in "plain.gba" "Tom & Jerry (USA) [!].gba" "Don't \$HOME \`x\`.gba" "Pokémon - Édition.gba" "  two  spaces.gba"; do
    count=$((count + 1))
    play "$name"
    check "added: $name" "GBA $SD/Roms/GBA/$name" "$(first)"
    check "games listed after $name" "$count" "$(jq length "$list")"
done
play plain.gba
check "played again: moved to the top, not added twice" "GBA $SD/Roms/GBA/plain.gba $count" "$(first) $(jq length "$list")"
rm -f "$list.lastgood"; echo '[{"rom' > "$list"
play plain.gba
check "a damaged list starts again" "1 1" "$(jq length "$list") $(ls "$SD/Saves" | grep -c 'gameswitcher.json.bak')"

# --- resuming the last game
mkdir -p "$SD/App/PyUI"
launcher="$SD/App/PyUI/launch.sh"
printf '#!/bin/sh\n' > "$launcher"; chmod +x "$launcher"
cmd="$T/tmp/cmd_to_run.sh"
last="\"$SD/spruce/scripts/emu/standard_launch.sh\" \"$SD/Roms/GBA/Don't & [!].gba\""
echo "$last" > "$FLAGS_DIR/lastgame.lock"
check_status "resume" 0 auto_resume_game
check "the last game, exactly" "$last" "$(cat "$cmd")"
check "ready to run, and still there for next time" "yes yes" "$([ -x "$cmd" ] && echo yes) $([ -f "$FLAGS_DIR/lastgame.lock" ] && echo yes)"
echo other > "$cmd"
check_status "already set up" 1 auto_resume_game
check "left alone" other "$(cat "$cmd")"
flag_remove autoresume_staged
rm "$FLAGS_DIR/lastgame.lock"
check_status "no last game" 1 auto_resume_game
check "nothing to run, so the menu" "no no" "$([ -e "$cmd" ] && echo yes || echo no) $(flag_check autoresume_staged && echo yes || echo no)"
# PyUI's start hangs: the clock moves 5 seconds each time it is read
echo "$last" > "$FLAGS_DIR/lastgame.lock"
printf '#!/bin/sh\nexec sleep 100\n' > "$launcher"
echo 0 > "$T/clock"
date() { _now=$(($(cat "$T/clock") + 5)); echo "$_now" > "$T/clock"; echo "$_now"; }
check_status "PyUI hangs: resumes anyway" 0 auto_resume_game
check "the last game" "$last" "$(cat "$cmd")"

# --- the boot action
# boot ACTION: what it leaves to run
boot() {
    rm -f "$cmd"
    set_config_value '.menuOptions."System Settings".bootTo.selected' "$1"
    set_up_boot_action >/dev/null
    cat "$cmd" 2>/dev/null
}
mkdir -p "$SD/BIOS"
check "spruceUI" "" "$(boot spruceUI)"
check "random game" "\"$SD/App/RandomGame/random.sh\"" "$(boot "Random Game")"
check "Splore without Pico-8" "" "$(boot Splore)"
: > "$SD/BIOS/pico8.dat"; : > "$SD/BIOS/pico8_64"
check "Splore" "\"$SD/Emu/PICO8/../../spruce/scripts/emu/standard_launch.sh\" \"$SD/Roms/PICO8/-=☆ Launch Splore ☆=-.splore\"" "$(boot Splore)"
check "custom, not set" "" "$(boot Custom)"
echo 'echo mine' > "$CUSTOM_BOOT_FILE"
check "custom" "echo mine" "$(boot Custom)"
flag_add save_active
check "a game to resume comes first" "" "$(boot "Random Game")"

finish
