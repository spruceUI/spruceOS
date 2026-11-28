#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

# Prints the device's network name: the one mdnsd settled on (it may have added
# -2 for a clash) or the one wifi.sh set, else what Device name gives.
NAME_FILE=/tmp/spruce_hostname
if [ -s "$NAME_FILE" ]; then
    head -n 1 "$NAME_FILE"
    exit 0
fi

# shellcheck source=/dev/null
. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh
# shellcheck source=/dev/null
. $SPRUCE_ROOT/spruce/scripts/network/hostnameFunctions.sh
get_spruce_hostname
