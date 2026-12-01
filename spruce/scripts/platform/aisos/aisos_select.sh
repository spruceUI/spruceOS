#!/bin/bash
# The AisOS boot selector (AISLPC Pocket AIS): spruce when a spruce card is in, stock RGBox when not.
#
# Spruce Setup.app (applyCenter/ on the card) installs this as /storage/.config/autostart/000-spruce-select.sh.
# AisOS's autostart runs it after rocknix-automount and before Weston, so it decides what Weston autolaunches:
#
#   spruce card in  The card is mounted read-only at /storage/.spruce-card, weston.ini's [autolaunch] path= points
#                   at aisos_handoff.sh (copied off the card), and system.automount is set to 0 so the next boots
#                   leave the card alone: with it on, stock mounts any SD card as its ROM card and fills its root
#                   with ~125 empty system folders. On a boot where stock already did that (the first one after the
#                   card goes in), those folders are removed again.
#   no spruce card  path= goes back to the stock frontend, system.automount back to what it was before spruce,
#                   and automount runs again at once, so stock finds an SD card of ROMs on this very boot.
#
# Bash, like AisOS's own autostart scripts: it uses stock's get_setting/set_setting. Sourced with
# SPRUCE_SELECT_LIB=1, it only defines its functions (aisos_setup.sh uses them).

LOG=/storage/spruce-select.log
WESTON_INI=/storage/.config/weston.ini
WESTON_DEFAULT_INI=/usr/share/weston/kiosk.ini
STOCK_FRONTEND=/usr/bin/start_rgbox.sh
LAUNCHER=/storage/.config/spruce-launch.sh
CARD_MOUNT=/storage/.spruce-card
# system.automount as it was before spruce set it to 0; present only while spruce has it off.
AUTOMOUNT_STATE=/storage/.config/spruce-automount
STOCK_DIRS=/usr/config/system-dirs.conf
# Spruce's own top-level folders. vfat ignores case, so stock's "bios" and "themes" are spruce's BIOS and Themes:
# never removed, even empty.
SPRUCE_TOP_DIRS=" app applycenter bios emu licenses miyoo miyoo355 persistent retroarch roms saves spruce themes trimui "

. /etc/profile.d/001-functions >/dev/null 2>&1

log() {
    echo "$(date '+%F %T') $*" >> "$LOG"
}

is_spruce_card() {
    [ -f "$1/.tmp_update/updater" ] && [ -f "$1/spruce/scripts/platform/aisos/aisos_handoff.sh" ]
}

# Point Weston's autolaunch at $1, from stock's default weston.ini if there is none yet. Written beside the file
# and renamed over it: Weston exits with its autolaunch client, so an ini cut short by a full eMMC is a black
# screen on every boot. Status 1, and the old file kept, when the new one did not come out whole.
set_autolaunch() {
    grep -qx "path=$1" "$WESTON_INI" 2>/dev/null && return 0
    _src="$WESTON_INI"
    [ -f "$_src" ] || _src="$WESTON_DEFAULT_INI"
    if grep -q '^path=' "$_src"; then
        sed "s|^path=.*|path=$1|" "$_src" > "$WESTON_INI.new"
    else
        { cat "$_src"; printf '\n[autolaunch]\npath=%s\nwatch=true\n' "$1"; } > "$WESTON_INI.new"
    fi
    if grep -qx "path=$1" "$WESTON_INI.new" 2>/dev/null &&
        [ "$(wc -l < "$WESTON_INI.new")" -ge "$(wc -l < "$_src")" ]; then
        mv -f "$WESTON_INI.new" "$WESTON_INI"
    else
        rm -f "$WESTON_INI.new"
        return 1
    fi
}

# Copy the card's handoff to $LAUNCHER, the same way and for the same reason. Status 1 when it is not whole.
install_launcher() {
    _from="$1/spruce/scripts/platform/aisos/aisos_handoff.sh"
    if cp -f "$_from" "$LAUNCHER.new" && [ "$(wc -c < "$LAUNCHER.new")" = "$(wc -c < "$_from")" ] &&
        chmod 0755 "$LAUNCHER.new"; then
        mv -f "$LAUNCHER.new" "$LAUNCHER"
    else
        rm -f "$LAUNCHER.new"
        return 1
    fi
}

# Remove the empty system folders stock's automount creates at the root of the card mounted at $1.
clean_stock_dirs() {
    _root="$1"
    [ -f "$STOCK_DIRS" ] || return 0
    _n=0
    # Deepest first, so a nested entry goes before its parent.
    for _d in $(awk '$1 == "d" && $2 ~ "^/storage/roms/" { sub("^/storage/roms/", "", $2); sub("/$", "", $2); print $2 }' \
            "$STOCK_DIRS" | sort -r); do
        _top="$(echo "${_d%%/*}" | tr 'A-Z' 'a-z')"
        case "$SPRUCE_TOP_DIRS" in *" $_top "*) continue ;; esac
        rmdir "$_root/$_d" 2>/dev/null && _n=$((_n + 1))
    done
    # 010-pico8 touches an empty Splore.png into its folder.
    if [ -f "$_root/pico-8/Splore.png" ] && [ ! -s "$_root/pico-8/Splore.png" ]; then
        rm -f "$_root/pico-8/Splore.png" && rmdir "$_root/pico-8" 2>/dev/null && _n=$((_n + 1))
    fi
    log "removed $_n empty stock folders from the card at $_root"
}

# system.automount to 0, keeping what it was so a boot without the card can put it back.
automount_off() {
    _cur="$(get_setting system.automount)"
    [ "$_cur" = "0" ] && return 0
    [ -f "$AUTOMOUNT_STATE" ] || echo "${_cur:-1}" > "$AUTOMOUNT_STATE"
    set_setting system.automount 0
    log "system.automount ${_cur:-unset} -> 0"
}

# Put back what automount_off changed. Status 0 when it did.
automount_restore() {
    [ -f "$AUTOMOUNT_STATE" ] || return 1
    _was="$(cat "$AUTOMOUNT_STATE")"
    set_setting system.automount "${_was:-1}"
    rm -f "$AUTOMOUNT_STATE"
    log "system.automount restored to ${_was:-1}"
}

# RGBox dumps core (200-300 MB, to the eMMC) when one of its apps reboots the unit. Call before such a reboot:
# no dumps until the reboot resets core_pattern, and the ones already there are removed. $1 stands in for / in tests.
drop_core_dumps() {
    [ -n "$1" ] || echo '|/usr/bin/true' > /proc/sys/kernel/core_pattern
    _n=0
    for _c in "$1"/storage/.cache/cores/core.*; do
        [ -f "$_c" ] && rm -f "$_c" && _n=$((_n + 1))
    done
    [ "$_n" -gt 0 ] && log "removed $_n core dumps from /storage/.cache/cores"
    return 0
}

# Sets card_dev and card_dir to the first SD partition holding spruce, mounting it read-only at CARD_MOUNT when
# nothing has it mounted. Status 1 when there is none.
find_spruce_card() {
    card_dev=""
    card_dir=""
    for _dev in $(blkid | cut -d: -f1 | grep '^/dev/mmcblk1p'); do
        for _mp in $(awk -v d="$_dev" '$1 == d { print $2 }' /proc/mounts); do
            if is_spruce_card "$_mp"; then
                card_dev="$_dev"
                card_dir="$_mp"
                return 0
            fi
        done
        awk -v d="$_dev" '$1 == d { found = 1 } END { exit !found }' /proc/mounts && continue
        mkdir -p "$CARD_MOUNT"
        mount -o ro "$_dev" "$CARD_MOUNT" 2>/dev/null || continue
        if is_spruce_card "$CARD_MOUNT"; then
            card_dev="$_dev"
            card_dir="$CARD_MOUNT"
            return 0
        fi
        umount "$CARD_MOUNT"
    done
    return 1
}

# Stock mounted the card (system.automount was on): it sits at /storage/games-external with /storage/roms bound
# (or overlaid) onto it. Clean its root while it is writable, then take it away from stock and mount it read-only
# where aisos_handoff.sh looks for it.
take_card_from_stock() {
    clean_stock_dirs "$card_dir"
    sync
    if awk '$2 == "/storage/roms" && $1 == "overlay" { found = 1 } END { exit !found }' /proc/mounts; then
        umount -l /storage/roms
    fi
    for _mp in $(awk -v d="$card_dev" '$1 == d { print $2 }' /proc/mounts | sort -r); do
        umount "$_mp" 2>/dev/null || umount -l "$_mp"
    done
    mkdir -p "$CARD_MOUNT"
    if mount -o ro "$card_dev" "$CARD_MOUNT"; then
        card_dir="$CARD_MOUNT"
        log "took $card_dev from stock's ROM mounts"
        return 0
    fi
    log "could not remount $card_dev read-only at $CARD_MOUNT"
    return 1
}

[ -n "$SPRUCE_SELECT_LIB" ] && return 0

if find_spruce_card; then
    if [ "$card_dir" != "$CARD_MOUNT" ]; then
        take_card_from_stock || { set_autolaunch "$STOCK_FRONTEND"; exit 0; }
    fi
    automount_off
    if install_launcher "$card_dir" && set_autolaunch "$LAUNCHER"; then
        log "spruce card $card_dev at $card_dir -> autolaunch $LAUNCHER"
    else
        set_autolaunch "$STOCK_FRONTEND"
        log "could not install $LAUNCHER (is the eMMC full?) -> autolaunch $STOCK_FRONTEND"
    fi
else
    set_autolaunch "$STOCK_FRONTEND"
    if automount_restore; then
        # Its first run this boot skipped the SD card; with the setting back, mount it for stock now.
        systemctl restart rocknix-automount.service
    fi
    log "no spruce card -> autolaunch $STOCK_FRONTEND"
fi
