#!/bin/sh
: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh

if [ "$PLATFORM_ARCHITECTURE" = "armhf" ]; then
	SFTPGO_DIR="$SPRUCE_ROOT/spruce/bin/SFTPGo"
else # aarch64
	SFTPGO_DIR="$SPRUCE_ROOT/spruce/bin64/SFTPGo"
fi

start_sftpgo_process() {
    log_message "Starting SFTPGO..."
    nice -2 $SFTPGO_DIR/sftpgo/sftpgo serve -c $SFTPGO_DIR/sftpgo/ > /dev/null &
    log_message "SFTPGO started with PID $!";
}

stop_sftpgo_process() {
    kill -9 $(pidof sftpgo)
    log_message "SFTPGO process killed";
}