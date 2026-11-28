#!/bin/sh
: "${SPRUCE_ROOT:=/mnt/SDCARD}"

mkdir -p $SPRUCE_ROOT/Persistent/.32bit_chroot
mkdir -p $SPRUCE_ROOT/Persistent/.32bit_chroot/mnt
mkdir -p $SPRUCE_ROOT/Persistent/.32bit_chroot/mnt/sdcard

mount -t squashfs $SPRUCE_ROOT/spruce/flip/miyoo355_rootfs_32.img $SPRUCE_ROOT/Persistent/.32bit_chroot

mount --bind /sys $SPRUCE_ROOT/Persistent/.32bit_chroot/sys
mount --bind /dev $SPRUCE_ROOT/Persistent/.32bit_chroot/dev
mount --bind /proc $SPRUCE_ROOT/Persistent/.32bit_chroot/proc
mount --bind /var/run $SPRUCE_ROOT/Persistent/.32bit_chroot/var/run
mount --bind /mnt/sdcard $SPRUCE_ROOT/Persistent/.32bit_chroot/sdcard
mount --bind /mnt/sdcard $SPRUCE_ROOT/Persistent/.32bit_chroot/mnt/sdcard
