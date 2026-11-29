#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh

# accommodate both relative and absolute paths for PPSSPP bin location
case "$PSP_BIN" in
    "/"*) PPSSPPSDL="$PSP_BIN" ;;
    *)    PPSSPPSDL="$SPRUCE_ROOT/Emu/PSP/$PSP_BIN" ;;
esac

"$PPSSPPSDL" --version 2>/dev/null