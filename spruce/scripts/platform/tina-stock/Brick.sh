#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

# Intended to be sourced by helperFunctions.sh but NOT anywhere else
# It relies on functions inside helperFunctions.sh to operate properly
# (Not everything was cleanly broken apart since this is a refactor, in the future
#  we can try to make the file import chain cleaner)

. "$SPRUCE_ROOT/spruce/scripts/platform/tina-stock/trimui_a133p.sh"
. "$SPRUCE_ROOT/spruce/scripts/platform/BrickCommon.sh"
