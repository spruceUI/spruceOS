#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

chmod +x $SPRUCE_ROOT/spruce/scripts/save_poweroff.sh
$SPRUCE_ROOT/spruce/scripts/save_poweroff.sh --reboot
