#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

mkdir -p $SPRUCE_ROOT/spruce/flip/muOS
mount -t squashfs $SPRUCE_ROOT/spruce/flip/muOS-pixie-reduced.sqsh $SPRUCE_ROOT/spruce/flip/muOS


