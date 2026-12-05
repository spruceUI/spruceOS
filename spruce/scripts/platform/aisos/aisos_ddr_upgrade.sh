#!/bin/bash
# Upgrade the AISLPC Pocket AIS's DDR init on the eMMC, from stock AisOS's ddr-v1.07 (RAM at 798 MHz) to
# Rockchip's ddr-v1.10 (1056 MHz). Run by aisos_setup.sh, as root on stock AisOS. See ddr/README.md.
#
#   aisos_ddr_upgrade.sh [CARD]            upgrade, if both loader copies are stock's (or already upgraded)
#   aisos_ddr_upgrade.sh --restore [CARD]  write the backed-up stock loader back
#
# The boot ROM reads the loader (DDR init + SPL, "RKNS") from eMMC sector 64, or from its copy at sector 1088
# when the first one is not valid. Only those two 768-sector ranges are written, and one at a time, copy 1088
# first: a valid loader is on the eMMC throughout. Anything other than stock's loader or this image, at either
# copy, and nothing is touched. Each copy is backed up (once: the first backup is the stock one) to the eMMC
# and, given CARD, to the card, and every write is read back from the eMMC itself and compared.
#
# Logs to $LOG (aisos_setup.sh passes its own), else /storage/spruce-setup.log.
# For tests only: AISOS_DDR_TARGET (a file standing in for /dev/mmcblk0) and AISOS_DDR_BACKUP_DIR.

here="$(cd "$(dirname "$0")" && pwd)"
IMG="$here/ddr/rk3562-idbloader-ddr-v1.10.img"
IMG_SHA=19262ec63e4c9c23e72934d587dff06210f4fe224967b7318dda9a951882241b
STOCK_DDR="ddr-v1.07-6e9ae14bbb"
EMMC="${AISOS_DDR_TARGET:-/dev/mmcblk0}"
BACKUP_DIR="${AISOS_DDR_BACKUP_DIR:-/storage/.config/spruce-backup}"
SECTORS=768
# Write order: the copy the boot ROM falls back to first.
COPIES="1088 64"
LOG="${LOG:-/storage/spruce-setup.log}"

RESTORE=0
if [ "$1" = "--restore" ]; then
    RESTORE=1
    shift
fi
CARD="$1"
CARD_BACKUP_DIR="${CARD:+$CARD/Saves/spruce/pocketais-loader-backup}"
TMP="/tmp/spruce-ddr.$$"

log() {
    echo "$(date '+%F %T') ddr: $*" >> "$LOG"
}

cleanup() {
    rm -f "$TMP"
}
trap cleanup EXIT

# Reads come from the eMMC, not the page cache, so a check after a write sees what was written. (O_DIRECT is
# for the block device: a test file on tmpfs refuses it.)
DIRECT=""
[ -b "$EMMC" ] && DIRECT="iflag=direct"

# Copy $1 (its first sector) to stdout.
read_copy() {
    dd if="$EMMC" bs=512 skip="$1" count="$SECTORS" $DIRECT 2>/dev/null
}

sha_of() {
    sha256sum "$1" | cut -d' ' -f1
}

# "new" (this image), "stock" (stock AisOS's loader) or "other", for the copy at sector $1.
copy_kind() {
    read_copy "$1" > "$TMP" || { echo other; return; }
    if [ "$(sha_of "$TMP")" = "$IMG_SHA" ]; then
        echo new
    elif [ "$(head -c 4 "$TMP" | tr -d '\0')" = "RKNS" ] && grep -aqF "$STOCK_DDR" "$TMP"; then
        echo stock
    else
        echo other
    fi
}

# What the copy at $1 says it is, for the log.
copy_ddr_string() {
    _s="$(read_copy "$1" | grep -ao 'ddr-v[0-9.]*-[0-9a-f]*' | head -n 1)"
    echo "${_s:-no DDR version in it}"
}

# Write $1 (a 768-sector file) at sector $2 and check it on the eMMC.
write_copy() {
    _want="$(sha_of "$1")"
    dd if="$1" of="$EMMC" bs=512 seek="$2" conv=fsync,notrunc 2>/dev/null || return 1
    sync
    read_copy "$2" > "$TMP" && [ "$(sha_of "$TMP")" = "$_want" ]
}

is_rk3562_aisos() {
    grep -qa 'rockchip,rk3562' /proc/device-tree/compatible 2>/dev/null &&
        grep -qs '^HW_DEVICE="\{0,1\}RK3562' /etc/os-release
}

is_emmc() {
    [ -n "$AISOS_DDR_TARGET" ] && return 0
    [ -b "$EMMC" ] && [ "$(cat "/sys/block/${EMMC##*/}/device/type" 2>/dev/null)" = "MMC" ]
}

# Save the stock copy at sector $1, unless a backup of it exists already.
backup_copy() {
    _b="$BACKUP_DIR/loader-$1.img"
    if [ ! -f "$_b" ]; then
        mkdir -p "$BACKUP_DIR" || return 1
        read_copy "$1" > "$_b.tmp" && [ "$(stat -c %s "$_b.tmp")" = "$((SECTORS * 512))" ] &&
            mv -f "$_b.tmp" "$_b" || { rm -f "$_b.tmp"; return 1; }
        log "backed up the loader at sector $1 to $_b ($(sha_of "$_b"))"
    fi
    if [ -n "$CARD_BACKUP_DIR" ] && [ ! -f "$CARD_BACKUP_DIR/loader-$1.img" ]; then
        mkdir -p "$CARD_BACKUP_DIR" && cp "$_b" "$CARD_BACKUP_DIR/loader-$1.img" &&
            log "copied it to $CARD_BACKUP_DIR" || log "could not copy the backup to the card (the eMMC copy stands)"
    fi
    return 0
}

upgrade() {
    if [ "$(sha_of "$IMG" 2>/dev/null)" != "$IMG_SHA" ]; then
        log "skipped: $IMG is missing or not the expected image"
        return 0
    fi
    for _n in $COPIES; do
        case "$(copy_kind "$_n")" in
            new|stock) ;;
            *)
                log "skipped: the loader at sector $_n is neither stock's nor this one ($(copy_ddr_string "$_n")); leaving the DDR init alone"
                return 0
                ;;
        esac
    done
    _todo=""
    for _n in $COPIES; do
        [ "$(copy_kind "$_n")" = "stock" ] && _todo="$_todo $_n"
    done
    if [ -z "$_todo" ]; then
        log "already upgraded (both copies are ddr-v1.10)"
        return 0
    fi
    for _n in $_todo; do
        backup_copy "$_n" || { log "FAILED backing up the loader at sector $_n; nothing written"; return 1; }
    done
    for _n in $_todo; do
        if write_copy "$IMG" "$_n"; then
            log "wrote ddr-v1.10 at sector $_n and checked it"
            continue
        fi
        log "FAILED: the loader at sector $_n did not read back as written; putting the stock one back"
        if write_copy "$BACKUP_DIR/loader-$_n.img" "$_n"; then
            log "stock loader restored at sector $_n"
        else
            log "FAILED restoring sector $_n too. The other copy still boots; restore with $0 --restore"
        fi
        return 1
    done
    log "done: the RAM runs at 1056 MHz from the next boot"
}

restore() {
    for _n in $COPIES; do
        [ -f "$BACKUP_DIR/loader-$_n.img" ] || { log "restore: no backup of sector $_n in $BACKUP_DIR"; return 1; }
    done
    for _n in $COPIES; do
        if write_copy "$BACKUP_DIR/loader-$_n.img" "$_n"; then
            log "restore: put the backed-up loader back at sector $_n"
        else
            log "restore: FAILED at sector $_n"
            return 1
        fi
    done
}

[ "$(id -u)" = "0" ] || { log "skipped: not running as root"; exit 1; }
is_rk3562_aisos || { log "skipped: not an RK3562 on AisOS"; exit 0; }
is_emmc || { log "skipped: $EMMC is not the eMMC"; exit 0; }

if [ "$RESTORE" = 1 ]; then
    restore
else
    upgrade
fi
