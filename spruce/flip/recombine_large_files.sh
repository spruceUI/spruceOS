#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

if [ -f "$SPRUCE_ROOT/spruce/flip/miyoo355_rootfs_32.img_partaa" ]; then
    rm $SPRUCE_ROOT/spruce/flip/miyoo355_rootfs_32.img
    cat $SPRUCE_ROOT/spruce/flip/miyoo355_rootfs_32.img_part* > $SPRUCE_ROOT/spruce/flip/miyoo355_rootfs_32.img
    rm $SPRUCE_ROOT/spruce/flip/miyoo355_rootfs_32.img_part*
fi

if [ -f "$SPRUCE_ROOT/spruce/flip/muOS-pixie-reduced.sqsh-partaa" ]; then
    rm $SPRUCE_ROOT/spruce/flip/muOS-pixie-reduced.sqsh
    cat $SPRUCE_ROOT/spruce/flip/muOS-pixie-reduced.sqsh-part* > $SPRUCE_ROOT/spruce/flip/muOS-pixie-reduced.sqsh
    rm $SPRUCE_ROOT/spruce/flip/muOS-pixie-reduced.sqsh-part*
fi

