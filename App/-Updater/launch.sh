#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

cd "$(dirname "$0")"
. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh
"$(get_python_path)" ./updater.py
