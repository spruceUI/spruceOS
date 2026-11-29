#!/bin/sh
# Vulkan only where the device defines device_vulkan_env; elsewhere standard_launch.sh
: "${SPRUCE_ROOT:=/mnt/SDCARD}"

export RA_VULKAN=1
. $SPRUCE_ROOT/spruce/scripts/emu/standard_launch.sh "$@"
