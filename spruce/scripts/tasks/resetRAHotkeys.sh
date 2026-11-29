#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh

LIVE_RA_CFG="$(platform_path "$SPRUCE_ROOT/Saves/ra-configs/retroarch-%s.cfg")"
BAK_RA_CFG="$(platform_path "$SPRUCE_ROOT/RetroArch/platform/retroarch-%s.cfg.bak")"

if [ ! -f "$LIVE_RA_CFG" ] && [ -f "$BAK_RA_CFG" ]; then
    mkdir -p $SPRUCE_ROOT/Saves/ra-configs
    cp "$BAK_RA_CFG" "$LIVE_RA_CFG" && log_message "$LIVE_RA_CFG seeded from .bak file."
fi

set_default_ra_hotkeys

log_message "RetroArch hotkeys have been reset to defaults."
