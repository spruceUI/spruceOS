#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh

# Standalone only: user configuration lives in Saves/flycast, seeded from
# Emu/DC/default_configs. RetroArch's Flycast files and the DC/NAOMI/Atomiswave menu picks are left alone.
DEF="$SPRUCE_ROOT/Emu/DC/default_configs"
LIVE_CFG="$SPRUCE_ROOT/Saves/flycast/emu.cfg"
DEFAULT_CFG="$DEF/flycast/emu.cfg"
LIVE_MAP="$SPRUCE_ROOT/Saves/flycast/mappings/SDL_Xbox 360 Controller.cfg"
DEFAULT_MAP="$DEF/flycast/mappings/SDL_Xbox 360 Controller.cfg"

log_message "Resetting Flycast config to default."
mkdir -p "${LIVE_MAP%/*}"
[ -e "$DEFAULT_CFG" ] && cp -f "$DEFAULT_CFG" "$LIVE_CFG"
[ -e "$DEFAULT_CFG" ] || log_message "Reset Flycast config: $DEFAULT_CFG does not exist, nothing restored"
[ -e "$DEFAULT_MAP" ] && cp -f "$DEFAULT_MAP" "$LIVE_MAP"
[ -e "$DEFAULT_MAP" ] || log_message "Reset Flycast config: $DEFAULT_MAP does not exist, mapping not restored"
# NAOMI/Atomiswave use the _arcade file when it exists, else a clone of the Dreamcast one
LIVE_ARCADE_MAP="${LIVE_MAP%.cfg}_arcade.cfg"
DEFAULT_ARCADE_MAP="${DEFAULT_MAP%.cfg}_arcade.cfg"
[ -e "$DEFAULT_ARCADE_MAP" ] && cp -f "$DEFAULT_ARCADE_MAP" "$LIVE_ARCADE_MAP"
[ -e "$DEFAULT_ARCADE_MAP" ] || log_message "Reset Flycast config: $DEFAULT_ARCADE_MAP does not exist, arcade mapping not restored"

# The board's pad map table (FLYCAST_PAD_MAP, from its platform cfg; UNVERIFIED generated maps, DC controls audit)
if [ -n "$FLYCAST_PAD_MAP" ]; then
    for DEFAULT_PAD in "$DEF/flycast/pads/$FLYCAST_PAD_MAP"/SDL_*.cfg; do
        LIVE_PAD="${LIVE_MAP%/*}/${DEFAULT_PAD##*/}"
        [ -e "$DEFAULT_PAD" ] && cp -f "$DEFAULT_PAD" "$LIVE_PAD"
        [ -e "$DEFAULT_PAD" ] || log_message "Reset Flycast config: $DEF/flycast/pads/$FLYCAST_PAD_MAP does not exist, pad map not restored"
    done
fi
