#!/bin/sh
# A30.sh's volume and backlight writes must not share a temp file (#2198).
# Run with: sh spruce/scripts/platform/tests/test_a30_system_json.sh
set -eu

test_dir="$(mktemp -d /tmp/spruce-a30-json.XXXXXX)"
trap 'rm -rf "$test_dir"' EXIT
script_dir="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"

SYSTEM_JSON="$test_dir/a30-system.json"
DEVICE_BACKLIGHT_PATH="$test_dir/brightness"
for level in 0 1 2 3 4 5 6 7 8 9 10; do eval "SYSTEM_BACKLIGHT_LEVEL_$level=$((level * 10))"; done
get_pyui_config_value() { jq -r "$1 // $2" "$SYSTEM_JSON" 2>/dev/null || echo "$2"; }
eval "$(sed -n '/^_update_system_json()/,/^}/p;/^save_volume_to_config_file()/,/^}/p;/^_map_backlight_to_system_value()/,/^}/p;/^device_backlight_down()/,/^}/p;/^device_backlight_up()/,/^}/p' "$script_dir/tina-stock/A30.sh")"

fresh_json() {
    printf '{"vol": 5, "backlight": 5, "wifi": 1, "theme": "SPRUCE"}\n' > "$SYSTEM_JSON"
}

json_ok() {
    jq -e '.vol and .backlight and .theme' "$SYSTEM_JSON" > /dev/null 2>&1
}

# Another writer's temp file is left alone.
fresh_json
printf 'another writer, half done\n' > "$SYSTEM_JSON.tmp"
save_volume_to_config_file 7
device_backlight_up
[ "$(jq -r '.vol' "$SYSTEM_JSON")" = 7 ]
[ "$(jq -r '.backlight' "$SYSTEM_JSON")" = 6 ]
[ "$(cat "$SYSTEM_JSON.tmp")" = "another writer, half done" ]
rm -f "$SYSTEM_JSON.tmp"

# An empty file is not written back over itself as empty JSON.
: > "$SYSTEM_JSON"
save_volume_to_config_file 3 2>/dev/null || true
[ ! -s "$SYSTEM_JSON" ]

# Many writers at once, like a held hotkey's loop and fresh key presses,
# still leave a file that parses, and leave no temp files behind.
fresh_json
round=0
while [ "$round" -lt 20 ]; do
    for i in 1 2 3 4 5 6; do
        save_volume_to_config_file "$i" 2>/dev/null &
        device_backlight_up 2>/dev/null &
        device_backlight_down 2>/dev/null &
    done
    wait
    json_ok || { echo "a30-system.json broken after round $round:"; cat "$SYSTEM_JSON"; exit 1; }
    round=$((round + 1))
done
[ -z "$(find "$test_dir" -name 'a30-system.json.*')" ]

echo "test_a30_system_json: ok"
