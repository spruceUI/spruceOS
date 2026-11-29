#!/bin/sh
# changeCmd of Settings > Network Settings > Device name (hostnameSource, passes the chosen
# source as $1) and Custom device name (hostname, passes "name" then what was typed). PyUI has
# already saved the value. Applies the resulting name as the hostname and the <name>.local name.

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh
. $SPRUCE_ROOT/spruce/scripts/network/hostnameFunctions.sh
. $SPRUCE_ROOT/spruce/scripts/network/mdnsFunctions.sh

SPRUCE_CFG=$SPRUCE_ROOT/Saves/spruce/spruce-config.json
HOSTNAME_PATH='.menuOptions."Network Settings".hostname.selected'

# Custom device name only: put the normalised name in place of what was typed, so the setting
# shows what is really used (empty when nothing valid remains, which means the device name).
if [ "$1" = name ]; then
    typed="$(normalize_hostname "$2")"
    if [ "$typed" != "$2" ]; then
        jq --arg name "$typed" "$HOSTNAME_PATH = \$name" "$SPRUCE_CFG" >"$SPRUCE_CFG.tmp" &&
            [ -s "$SPRUCE_CFG.tmp" ] && mv -f "$SPRUCE_CFG.tmp" "$SPRUCE_CFG"
        rm -f "$SPRUCE_CFG.tmp"
    fi
fi

name="$(get_spruce_hostname)"
log_message "hostname: device name is now $name"
device_set_hostname "$name"
echo "$name" >"$HOSTNAME_STATE_FILE"

# Only a running responder needs telling; it announces the new name when restarted.
# No network check here: this runs on PyUI's UI thread, and the restart's sync checks the link.
# The firmware's avahi-daemon: restart it with the kernel hostname set above (as
# sync_mdns_process would, without recomputing the name).
if avahi_is_running; then
    stop_mdns_process
    announce_via_avahi "$name"
elif mdns_is_running; then
    restart_mdns_process
fi
exit 0
