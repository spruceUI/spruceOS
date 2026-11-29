#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh

"$SPRUCE_ROOT/RetroArch/$RA_BIN" --version 2>/dev/null \
| awk 'NR==2 {if ($3 ~ /Git/) {print $2 " (" $4} else {print $2}}'