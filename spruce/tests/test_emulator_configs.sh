#!/bin/sh
# Emu/*/config.json and spruce-config.json: every choice is one of its options, and every device exists.
. "$(dirname "$0")/lib.sh"
new_card
load_helpers

xx_lid_wake_supported() { :; }
XX_RGB_MODEL=1
for cfg in "$REPO"/spruce/scripts/platform/*/*.cfg; do
    PLATFORM="$(basename "$cfg" .cfg)"
    case "$PLATFORM" in MIYOO_MINI*) echo "$PLATFORM" ;; *) device_names ;; esac
done | sort -u > "$T/devices"

for file in "$REPO"/Emu/*/config.json "$REPO/Saves/spruce/spruce-config.json"; do
    name="${file#"$REPO"/}"
    # Every object with both, however deep
    wrong="$(jq -r 'paths(type == "object") as $p | getpath($p)
        | select((.options | type) == "array" and (.options | length) > 0 and has("selected"))
        | select(.selected as $s | .options | index([$s]) | not)
        | "\($p[-1]): \(.selected)"' "$file" 2>&1)"
    check "$name: selected, but not an option" "" "$wrong"
    wrong="$(jq -r '.. | objects | .devices? // empty | arrays | .[]' "$file" | sort -u | grep -vxF -f "$T/devices")"
    check "$name: devices that don't exist" "" "$(echo "$wrong" | joined)"
done

finish
