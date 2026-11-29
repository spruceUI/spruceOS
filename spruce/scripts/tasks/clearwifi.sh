#!/bin/sh
# "Forget all WiFi networks" task. wifi.sh clears them and brings WiFi back as the setting says.

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

sh $SPRUCE_ROOT/spruce/scripts/network/wifi.sh forget-all
