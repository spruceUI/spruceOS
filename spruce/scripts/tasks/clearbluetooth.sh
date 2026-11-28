#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh

case "$($SPRUCE_ROOT/spruce/scripts/bluetooth.sh forget-all)" in
    ok) log_and_display_message "All Bluetooth devices forgotten." ;;
    *"bluetooth is off") log_and_display_message "Turn Bluetooth on first." ;;
    *) log_and_display_message "Some Bluetooth devices could not be forgotten. See spruce.log." ;;
esac
