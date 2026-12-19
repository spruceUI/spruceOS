#!/bin/sh

HELPER_FUNCTIONS="/mnt/SDCARD/spruce/scripts/helperFunctions.sh"

if [ ! -f "$HELPER_FUNCTIONS" ]; then
    echo "Error: helperFunctions.sh not found: $HELPER_FUNCTIONS" >&2
    exit 1
fi

for arg in "$1" "$2"; do
    case "$arg" in
        ''|*[!0-9]*)
            echo "Usage: $0 <hz> <level>" >&2
            exit 2
            ;;
    esac
done

# shellcheck source=/dev/null
. "$HELPER_FUNCTIONS"

if ! command -v apply_lcd_frequency >/dev/null 2>&1; then
    echo "Error: function 'apply_lcd_frequency' is not available" >&2
    exit 1
fi

apply_lcd_frequency "$1" "$2"
