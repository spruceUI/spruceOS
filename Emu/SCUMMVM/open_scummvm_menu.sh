#!/bin/sh
: "${SPRUCE_ROOT:=/mnt/SDCARD}"

export OPEN_SCUMMVM_MENU=true
exec $SPRUCE_ROOT/Emu/SCUMMVM/../../spruce/scripts/emu/standard_launch.sh "$@"
