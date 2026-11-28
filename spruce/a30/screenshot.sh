#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

$SPRUCE_ROOT/spruce/bin/fbgrab -a -f "/dev/fb0" -w "480" -h "640" -b 32 -l "480" "/tmp/screenshot.png" 2>/dev/null 

rm "$1"

$SPRUCE_ROOT/spruce/bin/ffmpeg -i "/tmp/screenshot.png" -vf "transpose=1" "$1"
