#!/bin/sh

HELPER_FUNCTIONS="/mnt/SDCARD/spruce/scripts/helperFunctions.sh"

if [ ! -f "$HELPER_FUNCTIONS" ]; then
    echo "Error: helperFunctions.sh not found: $HELPER_FUNCTIONS" >&2
    exit 1
fi

if [ ! -f "$1" ]; then
    echo "Usage: $0 <tz file>" >&2
    exit 2
fi

# shellcheck source=/dev/null
. "$HELPER_FUNCTIONS"

if ! command -v apply_system_timezone >/dev/null 2>&1; then
    echo "Error: function 'apply_system_timezone' is not available" >&2
    exit 1
fi

apply_system_timezone "$1"
