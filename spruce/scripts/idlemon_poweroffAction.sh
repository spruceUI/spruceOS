#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

# This script is a wrapper to take action on an idle event sourced from:
# ./idlemon -p MainUI -t 30 -c 5 -s "/mnt/SDCARD/spruce/scripts/idlemon_poweroffAction.sh" -i

[ -z "$1" ] && exit 1

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh
process_name=$1

# A long job (long_task.sh start) is running: skip; idlemon fires again later.
if flag_check "long_task"; then
    log_message "Idle action for $process_name skipped: a long task is running"
    exit 0
fi

# Handle different process names....
case "$process_name" in

    MainUI|ra32*|ra64*|retroarch*|drastic*|PPSSPP*)
        $SPRUCE_ROOT/spruce/scripts/save_poweroff.sh
        ;;
    *)
        exit 1
        ;;
esac
