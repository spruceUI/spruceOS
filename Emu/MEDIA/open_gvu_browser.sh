#!/bin/sh
: "${SPRUCE_ROOT:=/mnt/SDCARD}"

export OPEN_GVU_BROWSER=true
killall -q menubutton_watchdog.sh
$SPRUCE_ROOT/Emu/MEDIA/../../spruce/scripts/emu/standard_launch.sh "$@"
$SPRUCE_ROOT/spruce/scripts/menubutton_watchdog.sh &
