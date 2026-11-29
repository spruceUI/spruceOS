#!/bin/bash
# One-time spruce setup for the AISLPC Pocket AIS on its stock AisOS, run from stock's app list by
# applyCenter/Spruce Setup.app on the spruce card (RGBox runs apps as root).
#
# Stock never runs anything off an SD card at boot, so this puts the one hook spruce needs on the eMMC:
#   - backs up weston.ini and system.cfg (as *.prespruce, once: a second run keeps the first backups);
#   - installs aisos_select.sh as /storage/.config/autostart/000-spruce-select.sh;
#   - turns system.automount off and removes the empty system folders stock just created on the card, as the
#     selector would on the next boot, so that boot does not scaffold the card again;
#   - reboots. From then on the device boots spruce whenever a spruce card is in, and stock when not.
#
# Logs to /storage/spruce-setup.log.

here="$(cd "$(dirname "$0")" && pwd)"
card="$(cd "$here/../../../.." && pwd)"

# The selector's functions first: it defines LOG and log() too, and this run logs to its own file.
SPRUCE_SELECT_LIB=1 . "$here/aisos_select.sh" || { echo "no aisos_select.sh beside $0" >&2; exit 1; }

LOG=/storage/spruce-setup.log
CONFIG=/storage/.config
SELECTOR="$CONFIG/autostart/000-spruce-select.sh"
SYSTEM_CFG="$CONFIG/system/configs/system.cfg"

log() {
    echo "$(date '+%F %T') $*" >> "$LOG"
}

fail() {
    log "FAILED: $*"
    exit 1
}

log "---- spruce setup from $card"
[ "$(id -u)" = "0" ] || fail "not running as root"
is_spruce_card "$card" || fail "$card is not a spruce card"

for f in "$CONFIG/weston.ini" "$SYSTEM_CFG"; do
    if [ -f "$f" ] && [ ! -e "$f.prespruce" ]; then
        cp -p "$f" "$f.prespruce" || fail "backing up $f"
        log "backed up $f"
    fi
done

mkdir -p "$CONFIG/autostart" || fail "creating $CONFIG/autostart"
cp -f "$here/aisos_select.sh" "$SELECTOR" && chmod 0755 "$SELECTOR" || fail "installing $SELECTOR"
log "installed $SELECTOR"

automount_off
clean_stock_dirs "$card"

sync
log "done: rebooting into spruce"
sleep 1
systemctl reboot
