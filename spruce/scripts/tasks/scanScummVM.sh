#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh
. $SPRUCE_ROOT/spruce/scripts/emu/lib/scummvm_functions.sh

EMU_DIR="$SPRUCE_ROOT/Emu/SCUMMVM"
LOG_DIR="$SPRUCE_ROOT/Saves/spruce"

log_message "Scanning for ScummVM games..."
run_scummvm_scan
log_message "ScummVM scan complete."

killall MainUI
