#!/bin/sh
# Apply thermal control setting change immediately.
# Called when the user changes the Thermal Control option in System Settings.

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

exec $SPRUCE_ROOT/spruce/smartpros/bin/update-thermal-watchdog-to-setting "$@"
