#!/bin/sh
: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh

log_message "Cleaning up macOS junk files..."
result="$("$(get_python_path)" $SPRUCE_ROOT/spruce/scripts/tasks/deleteMacFiles.py)"
log_message "$result"
