#!/bin/sh
# The scripts that edit RetroArch config files, move Roms/PORTS, and track first boot's progress.
# Needs a case-sensitive disk for the PORTS part.
. "$(dirname "$0")/lib.sh"
new_card
load_helpers
. "$SCRIPTS/applySetting/PerfectOverlays/configEditHelpers.sh"
. "$SCRIPTS/retroarch_utils.sh"
. "$SCRIPTS/ports_migration.sh"
. "$SCRIPTS/firstbootLaneCommon.sh"
log_message() { :; }

# --- overlay configs
f="$T/new dir/Gambatte.cfg"
update_config_file "$f" 'a = "1"
b = "2"'
check "file created" 'a = "1" b = "2"' "$(joined < "$f")"
update_config_file "$f" 'a = "3"'
check "value replaced, the rest kept" 'b = "2" a = "3"' "$(joined < "$f")"
remove_config_entries "$f" b
check "entry removed" 'a = "3"' "$(joined < "$f")"
remove_config_entries "$f" a
check "empty file removed" "" "$(ls "$T/new dir")"

# --- retroarch.cfg
printf 'menu = "1"\nother = "2"\n' > "$T/ra.cfg"
update_ra_config_file_with_new_setting "$T/ra.cfg" 'menu = "5"' 'added = "6"'
check "setting changed and added" 'menu = "5" other = "2" added = "6"' "$(joined < "$T/ra.cfg")"

# --- Roms/PORTS to Roms/ports
roms="$SD/Roms"
tree() { (cd "$roms" && find . -mindepth 1 | LC_ALL=C sort | joined); }
mkdir -p "$roms/PORTS/game"; : > "$roms/PORTS/game/a"
echo "$SD/Roms/PORTS/game" > "$SD/Saves/pyui-recents.json"
: > "$SD/spruce/flags/ports_PORTS_migration"
migrate_ports_dir
check "PORTS renamed" "./ports ./ports/game ./ports/game/a" "$(tree)"
check "recents follow" "$SD/Roms/ports/game" "$(cat "$SD/Saves/pyui-recents.json")"
check "flag cleared" "" "$(ls "$SD/spruce/flags")"
migrate_ports_dir
check "again changes nothing" "./ports ./ports/game ./ports/game/a" "$(tree)"
mkdir -p "$roms/PORTS/game"; : > "$roms/PORTS/game/b"
normalize_ports_dir "$roms"
check "both merged" "./ports ./ports/game ./ports/game/a ./ports/game/b" "$(tree)"
mv "$roms/ports" "$roms/.ports.migrating"
normalize_ports_dir "$roms"
check "interrupted rename finished" "./ports ./ports/game ./ports/game/a ./ports/game/b" "$(tree)"
roms="$SD/EmptyRoms"; mkdir "$roms"
normalize_ports_dir "$roms"
check "no ports folder: made" "./ports" "$(tree)"

# --- first boot's progress
: > "$T/1.7z"; : > "$T/2.7z"; : > "$T/3.txt"
check "archives counted" 2 "$(firstboot_progress_count_archives_matching "$T" '*.7z')"
check "none to count" 0 "$(firstboot_progress_count_archives_matching "$T" '*.zip')"
firstboot_progress_show 1 4 ""
check "progress saved" "4 1" "$(firstboot_progress_read_value total) $(firstboot_progress_read_value completed)"
check "progress shown" "Extracting files: 25%" "$(jq -r '.args[1]' "$T/messages" | tail -n 1)"
firstboot_progress_prepare_unpacker_context 1
check "read back by the unpacker" "4 1" "$FIRSTBOOT_PROGRESS_CONTEXT_TOTAL $FIRSTBOOT_PROGRESS_CONTEXT_COMPLETED"
firstboot_progress_finalize_unpacker_context 0
check "kept outside first boot" 4 "$(firstboot_progress_read_value total)"
firstboot_progress_finalize_unpacker_context 1
check "cleared at the end" "" "$(firstboot_progress_read_value total)"

finish
