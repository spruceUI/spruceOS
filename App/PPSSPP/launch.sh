#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh
. $SPRUCE_ROOT/spruce/scripts/emu/lib/general_functions.sh
. $SPRUCE_ROOT/spruce/scripts/emu/lib/ppsspp_functions.sh

export HOME=$SPRUCE_ROOT/Saves
export EMU_DIR=$SPRUCE_ROOT/Emu/PSP/
export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$EMU_DIR"

unset ROM_FILE
LOG_DIR="$SPRUCE_ROOT/Saves/spruce"
CORE="PPSSPP-SA"

cd $EMU_DIR

run_ppsspp

auto_regen_tmp_update
