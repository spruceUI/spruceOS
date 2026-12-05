#!/bin/bash
# Undo Spruce Setup on the AISLPC Pocket AIS: put the eMMC back as stock AisOS had it. Run from stock's app list
# by applyCenter/Restore Stock.app on the spruce card (power on without the card, put it in at the No SD popup,
# then run the app; RGBox runs apps as root).
#
#   - writes the backed-up stock DDR init back (aisos_ddr_upgrade.sh --restore), from the eMMC's backup or, when
#     that is gone, the card's;
#   - puts the stock boot logo back, when the Boot Logo app changed it;
#   - removes the boot selector and the launcher it copies beside it;
#   - puts weston.ini back as it was before setup (or removes it, when stock had none);
#   - puts system.automount back to what it was;
#   - removes the rest of what spruce keeps on the eMMC: its connman provisioning, the loader backups (once the
#     loader is restored; the card keeps its copy), the *.prespruce backups, its mount point and its logs;
#   - reboots into stock.
#
# Not touched: stock's own settings and networks, and /storage/.ssh (a key put there by hand is the user's).
# Logs to Saves/spruce/pocketais-restore.log on the card.
# For tests only: AISOS_RESTORE_ROOT (a directory standing in for /), with AISOS_DDR_TARGET for the loader.

here="$(cd "$(dirname "$0")" && pwd)"
card="$(cd "$here/../../../.." && pwd)"
R="${AISOS_RESTORE_ROOT:-}"

SPRUCE_SELECT_LIB=1 . "$here/aisos_select.sh" || { echo "no aisos_select.sh beside $0" >&2; exit 1; }

LOG="$card/Saves/spruce/pocketais-restore.log"
CONFIG="$R/storage/.config"
SELECTOR="$CONFIG/autostart/000-spruce-select.sh"
SYSTEM_CFG="$CONFIG/system/configs/system.cfg"
BACKUP_DIR="$CONFIG/spruce-backup"
CARD_BACKUP_DIR="$card/Saves/spruce/pocketais-loader-backup"
WESTON_INI="$CONFIG/weston.ini"
LAUNCHER="$CONFIG/spruce-launch.sh"
AUTOMOUNT_STATE="$CONFIG/spruce-automount"
CARD_MOUNT="$R/storage/.spruce-card"

mkdir -p "${LOG%/*}" 2>/dev/null
log() {
    echo "$(date '+%F %T') $*" >> "$LOG"
}

fail() {
    log "FAILED: $*"
    exit 1
}

log "---- restoring stock from $card"
[ -n "$R" ] || [ "$(id -u)" = "0" ] || fail "not running as root"
[ -n "$R" ] || grep -qs '^HW_DEVICE="\{0,1\}RK3562' /etc/os-release || fail "not an RK3562 on AisOS"
[ -d "$CONFIG" ] || fail "no $CONFIG"

# The loader first: it is the one step that can fail and leave something to keep (the backups).
loader_ok=1
_from=""
for _d in "$BACKUP_DIR" "$CARD_BACKUP_DIR"; do
    [ -f "$_d/loader-64.img" ] && [ -f "$_d/loader-1088.img" ] && { _from="$_d"; break; }
done
if [ -n "$_from" ]; then
    if LOG="$LOG" AISOS_DDR_BACKUP_DIR="$_from" bash "$here/aisos_ddr_upgrade.sh" --restore; then
        log "stock DDR init restored from $_from"
    else
        loader_ok=0
        log "FAILED restoring the DDR init (see above): its backups stay where they are"
    fi
else
    log "no loader backup on the eMMC or the card: the DDR init was never upgraded, or stays as it is"
fi

if [ -f "$BACKUP_DIR/logo.bmp" ]; then
    [ -n "$R" ] || mount -o remount,rw /flash
    if cp "$BACKUP_DIR/logo.bmp" "$R/flash/logo.bmp" && cp "$BACKUP_DIR/logo.bmp" "$R/flash/logo_kernel.bmp"; then
        log "stock boot logo restored"
    else
        loader_ok=0
        log "FAILED restoring the boot logo: its backup stays where it is"
    fi
    sync
    [ -n "$R" ] || mount -o remount,ro /flash
fi

rm -f "$SELECTOR" "$LAUNCHER"
log "removed the boot selector"

if [ -f "$WESTON_INI.prespruce" ]; then
    mv -f "$WESTON_INI.prespruce" "$WESTON_INI" && log "weston.ini is the one from before setup"
elif [ -f "$WESTON_INI" ]; then
    # Stock had none: the selector made this one from stock's default to point it at spruce.
    rm -f "$WESTON_INI" && log "removed the weston.ini setup made"
fi

# Only the one setting setup changed: system.cfg holds everything set in stock since.
automount_restore || log "system.automount was not changed by spruce"
rm -f "$SYSTEM_CFG.prespruce"

rm -f "$R/storage/.cache/connman/spruce.config"
rmdir "$CARD_MOUNT" 2>/dev/null
[ "$loader_ok" = 1 ] && rm -rf "$BACKUP_DIR"
rm -f "$R/storage/spruce-setup.log" "$R/storage/spruce-select.log" "$R/storage/spruce-handoff.log" \
    "$R/storage/spruce-handoff.log.old"
drop_core_dumps "$R"

sync
if [ "$loader_ok" = 1 ]; then
    log "done: rebooting into stock"
else
    log "done, with the failures above: rebooting into stock"
fi
[ -n "$R" ] && exit 0
sleep 1
systemctl reboot
