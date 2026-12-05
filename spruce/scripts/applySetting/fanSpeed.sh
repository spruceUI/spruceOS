#!/bin/sh
# changeCmd for Fan Speed: apply on change. Backgrounded - PyUI runs changeCmd on the UI thread.

. /mnt/SDCARD/spruce/scripts/helperFunctions.sh

( device_run_thermal_process ) </dev/null >/dev/null 2>&1 &
