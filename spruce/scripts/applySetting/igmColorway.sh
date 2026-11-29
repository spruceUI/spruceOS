#!/bin/sh
# changeCmd for the in-game menu colourway: materialise the chosen file so the
# RetroArch binary only ever has to open one path. Backgrounded - PyUI runs
# changeCmd on the UI thread.

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh

(
    name="$(get_config_value '.menuOptions."In-Game Menu Settings".raIgmColorway.selected' "spruce")"
    src="$SPRUCE_ROOT/RetroArch/igm/${name}.json"
    [ -f "$src" ] || src="$SPRUCE_ROOT/RetroArch/igm/spruce.json"
    [ -f "$src" ] && cp -f "$src" "$SPRUCE_ROOT/RetroArch/igm.json"
) </dev/null >/dev/null 2>&1 &
