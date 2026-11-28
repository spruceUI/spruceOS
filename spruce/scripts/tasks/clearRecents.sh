#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh

rm -f $SPRUCE_ROOT/Saves/pyui-recents.json

log_message "Recents: Cleared by request of user."

killall MainUI
