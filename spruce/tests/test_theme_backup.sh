#!/bin/sh
# spruceBackup.sh and spruceRestore.sh: theme configs, and what PyUI's theme reset goes back to.
. "$(dirname "$0")/lib.sh"
new_card
cp "$REPO/App/spruceBackup/spruceBackup.sh" "$REPO/App/spruceRestore/spruceRestore.sh" "$T/"
move_paths "$T/spruceBackup.sh" "$T/spruceRestore.sh"
load_helpers
load_functions "$T/spruceBackup.sh" backup_theme_configs
load_functions "$T/spruceRestore.sh" restore_theme_configs
theme="$SD/Themes/My Theme" backup="$SD/Saves/spruce/theme_backups/My Theme"
mkdir -p "$theme" "$backup"

echo tweaked > "$theme/config.json"; echo shipped > "$theme/config.json.orig"
echo saved > "$theme/config.json.default"; echo scaled > "$theme/config_720x720.json"
echo igm > "$theme/igm.json"; echo same > "$theme/config_640x480.json"
: > "$backup/config_720x720.json.default"
run backup_theme_configs
check "backed up, without the original or an old default" \
    "config.json config.json.default config_640x480.json config_720x720.json igm.json" "$(ls "$backup" | joined)"

# A new version of the theme, on a card PyUI hasn't scaled it on
rm -f "$theme"/*
echo new > "$theme/config.json"; echo same > "$theme/config_640x480.json"
run restore_theme_configs
check "settings restored" "tweaked saved scaled" "$(cat "$theme/config.json" "$theme/config.json.default" "$theme/config_720x720.json" | joined)"
check "the theme's own config kept" new "$(cat "$theme/config.json.orig")"
check "an empty original for a scaled config" 0 "$(wc -c < "$theme/config_720x720.json.orig" | tr -d ' ')"
check "no other originals" "config.json.orig config_720x720.json.orig" "$(ls "$theme" | grep orig | joined)"
run restore_theme_configs
check "restoring again keeps them" new "$(cat "$theme/config.json.orig")"

finish
