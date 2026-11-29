#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. "$SPRUCE_ROOT/spruce/scripts/helperFunctions.sh"

sleep 10
log_message "Enforcing SMART mode"
set_smart "$1"

