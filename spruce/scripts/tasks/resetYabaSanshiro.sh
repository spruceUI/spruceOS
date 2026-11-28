#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh

# Standalone only: its keymap lives in Saves/.yabasanshiro, seeded from the
# default under Emu/SATURN. backup.bin (battery RAM), RetroArch's YabaSanshiro files and
# the menu picks are never touched; each board's pad seed is applied again at launch.
DEF=$SPRUCE_ROOT/Emu/SATURN/default_configs

restore() {  # restore <default> <live>
    [ -f "$1" ] || { log_message "Reset YabaSanshiro config: $1 does not exist, $2 not restored"; return 1; }
    mkdir -p "${2%/*}"
    [ -f "$1" ] && cp -f "$1" "$2"
}

log_message "Resetting YabaSanshiro config to default."
restore "$DEF/yabasanshiro/keymapv2.json" $SPRUCE_ROOT/Saves/.yabasanshiro/keymapv2.json
