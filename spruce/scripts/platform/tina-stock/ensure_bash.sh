#!/bin/sh

SYSTEM_BASH="/bin/bash"
BUNDLED_BASH="/mnt/SDCARD/spruce/smartpro/bin/bash"
# shellcheck disable=SC2016
BASH_PROBE='a=(1); [ "${a[0]}" = 1 ]'

if "$SYSTEM_BASH" -c "$BASH_PROBE" >/dev/null 2>&1; then
    exit 0
fi

if ! "$BUNDLED_BASH" -c "$BASH_PROBE" >/dev/null 2>&1; then
    echo "Cannot install Bash: bundled shell is not usable" >&2
    exit 1
fi

TEMP_BASH="${SYSTEM_BASH}.spruce-new"
if ! rm -f "$TEMP_BASH"; then
    echo "Cannot prepare $TEMP_BASH" >&2
    exit 1
fi
if cp "$BUNDLED_BASH" "$TEMP_BASH" && chmod +x "$TEMP_BASH" && mv -f "$TEMP_BASH" "$SYSTEM_BASH"; then
    exit 0
fi
rm -f "$TEMP_BASH"
echo "Cannot install Bash at $SYSTEM_BASH" >&2
exit 1
