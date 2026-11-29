#!/bin/sh

sleep 10
. "/mnt/SDCARD/spruce/scripts/helperFunctions.sh"

log_message "Enforcing SMART mode"
set_smart "$1"

