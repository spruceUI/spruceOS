#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh

df -h "$SD_DEV" | awk 'NR==2 {print $3 " used of " $2}'