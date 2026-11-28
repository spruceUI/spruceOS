#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

HELPER_FUNCTIONS="$SPRUCE_ROOT/spruce/scripts/helperFunctions.sh"

if [ ! -f "$HELPER_FUNCTIONS" ]; then
    echo "Error: helperFunctions.sh not found: $HELPER_FUNCTIONS" >&2
    exit 1
fi

# shellcheck source=/dev/null
. "$HELPER_FUNCTIONS"

restart_trimui_inputd
