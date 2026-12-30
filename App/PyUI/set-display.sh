#!/bin/sh

HELPER_FUNCTIONS="/mnt/SDCARD/spruce/scripts/helperFunctions.sh"

if [ ! -f "$HELPER_FUNCTIONS" ]; then
    echo "Error: helperFunctions.sh not found: $HELPER_FUNCTIONS" >&2
    exit 1
fi

case "$1" in
    contrast|saturation|brightness|hue)
        LEVELS=1
        ;;
    rgb)
        LEVELS=3
        ;;
    *)
        echo "Usage: $0 {contrast|saturation|brightness|hue} <level> | rgb <red> <green> <blue>" >&2
        exit 2
        ;;
esac

SETTING="$1"
shift
[ $# -eq "$LEVELS" ] || set -- ""
for LEVEL in "$@"; do
    case "$LEVEL" in
        ''|*[!0-9]*)
            echo "Usage: $0 $SETTING, then $LEVELS level(s)" >&2
            exit 2
            ;;
    esac
done

# shellcheck source=/dev/null
. "$HELPER_FUNCTIONS"

FUNCTION="apply_display_$SETTING"
if ! command -v "$FUNCTION" >/dev/null 2>&1; then
    echo "Error: function '$FUNCTION' is not available" >&2
    exit 1
fi

"$FUNCTION" "$@"
