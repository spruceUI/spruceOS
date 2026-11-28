#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh

rm -f $SPRUCE_ROOT/Saves/pyui-favorites.json

log_message "Favorites: Cleared by request of user."

killall MainUI
