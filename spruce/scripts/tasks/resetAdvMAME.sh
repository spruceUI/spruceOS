#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh

# AdvanceMAME keeps advmame.rc under Saves/saves/advmame/<PLATFORM>/.advance,
# seeded once from the shipped Emu/ARCADE/advmame-<PLATFORM>.rc by
# advmame_functions.sh; this puts the shipped file back. Platforms without a
# shipped .rc (AdvanceMAME is not offered there) log and do nothing.
LIVE_RC="$(platform_path "$SPRUCE_ROOT/Saves/saves/advmame/%s")/.advance/advmame.rc"
SHIPPED_RC="$(platform_path "$SPRUCE_ROOT/Emu/ARCADE/advmame-%s.rc")"

log_message "Resetting AdvanceMAME config to default."
mkdir -p "${LIVE_RC%/*}"
[ -e "$SHIPPED_RC" ] && cp -f "$SHIPPED_RC" "$LIVE_RC"
[ -e "$SHIPPED_RC" ] || log_message "Reset AdvanceMAME config: $SHIPPED_RC does not exist, nothing restored"
