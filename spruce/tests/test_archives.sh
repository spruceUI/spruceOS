#!/bin/sh
# archiveUnpacker.sh and firstboot.sh: what gets unpacked, what is deleted, and what is kept to try again.
. "$(dirname "$0")/lib.sh"
new_card
# Members are named mnt/SDCARD/... and unpack to /. The card moves there, as 7zr refuses to unpack through a link.
sed -i "s#-o/;#-o'$T/root/';#" "$SCRIPTS/archiveUnpacker.sh"
grep -q "$T/root" "$SCRIPTS/archiveUnpacker.sh" || { echo "FAIL: the unpack command wasn't found"; exit 1; }
archives="$SD/spruce/archives"
mkdir -p "$T/root/mnt"
mv "$SD" "$T/root/mnt/SDCARD"
ln -s "$T/root/mnt/SDCARD" "$SD"
mkdir -p "$SD/Themes" "$archives/preMenu" "$archives/preCmd"

# pack ARCHIVE FILE...: holds each FILE, with its own name as its text
pack() {
    _archive="$1"; shift
    _src="$(mktemp -d)"
    for _file in "$@"; do mkdir -p "$_src/$(dirname "$_file")"; echo "$_file" > "$_src/$_file"; done
    (cd "$_src" && 7zr a "$_archive" ./* >/dev/null)
}
# damage ARCHIVE: its list still reads, its contents don't
damage() { printf 'XXXX' | dd of="$1" bs=1 seek=36 conv=notrunc 2>/dev/null; }
unpack() { run sh "$SCRIPTS/archiveUnpacker.sh" "$@"; }
state() { sed -n "s/^$1=//p" "$SD/Saves/spruce/unpacker_state"; }

check_status "nothing to unpack" 0 unpack
check "state: nothing to do" "complete queue-empty" "$(state state) $(state reason)"

# --- a theme, over an older one with copies PyUI made for a screen size
theme="$SD/Themes/New"
mkdir -p "$theme/skin_1280x720" "$theme/icons_1280x720" "$SD/Themes/Other/skin_1280x720"
: > "$theme/config_1280x720.json"; : > "$theme/skin_1280x720/a.png"; : > "$theme/icons_1280x720/a.png"
pack "$SD/Themes/New.7z" mnt/SDCARD/Themes/New/config.json mnt/SDCARD/Themes/New/skin/a.png
pack "$archives/preMenu/one.7z" mnt/SDCARD/App/One/x
pack "$archives/preCmd/two.7z" "mnt/SDCARD/Emu/Two/a b"
check_status "all queues" 0 unpack
check "all unpacked" "3" "$(ls "$theme/skin/a.png" "$SD/App/One/x" "$SD/Emu/Two/a b" | wc -l | tr -d ' ')"
check "archives gone" "" "$(find "$SD/" -name '*.7z')"
check "old sized copies gone, those of a folder the theme lacks kept" "config.json icons_1280x720 skin" "$(ls "$theme" | joined)"
check "another theme's kept" skin_1280x720 "$(ls "$SD/Themes/Other")"
mkdir -p "$theme/skin_640x480"
pack "$SD/Themes/New.7z" mnt/SDCARD/Themes/New/config.json mnt/SDCARD/Themes/New/config_640x480.json mnt/SDCARD/Themes/New/skin/a.png
unpack
check "sized images kept with a sized config" "config_640x480.json skin_640x480" "$(ls "$theme" | grep 640 | joined)"

: > "$theme/config.json.orig"; : > "$theme/config_640x480.json.default"
mkdir -p "$SD/Themes/Other"; : > "$SD/Themes/Other/config.json.orig"
pack "$SD/Themes/New.7z" mnt/SDCARD/Themes/New/skin/b.png
unpack
check "settings to reset to kept when the archive has no config" "config.json.orig config_640x480.json.default" "$(ls "$theme" | grep -e orig -e default | joined)"
pack "$SD/Themes/New.7z" mnt/SDCARD/Themes/New/config.json
unpack
check "gone with the config they belong to" "" "$(ls "$theme" | grep -e orig -e default)"
check "another theme's settings kept" config.json.orig "$(ls "$SD/Themes/Other" | grep orig)"

# --- archives that must not be unpacked, or can't be
pack "$archives/preMenu/bad.7z" etc/passwd
check_status "members outside the card" 1 unpack
check "nothing written" mnt "$(ls "$T/root")"
check "kept" "bad.7z failed_resumable queue-not-empty" "$(ls "$archives/preMenu") $(state state) $(state reason)"
rm "$archives/preMenu/bad.7z"
pack "$archives/preMenu/mixed.7z" mnt/SDCARD/App/Mixed/x mnt/elsewhere/x
check_status "one member outside the card" 1 unpack
check "none of it written" "One" "$(ls "$SD/App")"
rm "$archives/preMenu/mixed.7z"

pack "$archives/preMenu/broken.7z" mnt/SDCARD/App/Broken/x
damage "$archives/preMenu/broken.7z"
pack "$archives/preMenu/good.7z" mnt/SDCARD/App/Good/x
check_status "a damaged archive" 1 unpack
check "kept to try again" "broken.7z failed_resumable archive-extract-failure" "$(ls "$archives/preMenu") $(state state) $(state reason)"
check "the next one still unpacked" x "$(ls "$SD/App/Good")"
rm "$archives/preMenu/broken.7z"
pack "$archives/preMenu/broken.7z" mnt/SDCARD/App/Broken/x
check_status "tried again with a good one" 0 unpack
check "state: complete" complete "$(state state)"

pack "$SD/Themes/Later.7z" mnt/SDCARD/Themes/Later/config.json
pack "$archives/preMenu/later.7z" mnt/SDCARD/App/Later/x
check_status "first boot's theme phase" 0 unpack firstboot_theme_phase
check "themes only" "later.7z" "$(find "$SD/" -name '*.7z' | sed 's#.*/##')"
check_status "a mode that doesn't exist" 1 unpack nonsense
rm "$archives/preMenu/later.7z"

# --- first boot
scummvm="$SD/Emu/SCUMMVM" arcade="$SD/Emu/ARCADE" portmaster="$SD/App/PortMaster/portmaster.7z"
version="$SD/Persistent/portmaster/PortMaster/version"
mkdir -p "$scummvm" "$arcade" "$SD/App/PortMaster" "$SD/Roms/PICO8" "$SD/App/PyUI/main-ui"
echo 4.7.1 > "$SD/spruce/spruce"
# first_boot PLATFORM FAMILY: ends with 2 when a theme failed to unpack
first_boot() {
    set_platform "$1" "$2"
    run sh "$SCRIPTS/firstboot.sh"
}
pack_portmaster() {
    _src="$(mktemp -d)"
    mkdir -p "$_src/portmaster/PortMaster/config"
    echo "$1" > "$_src/portmaster/PortMaster/version"
    echo bundled > "$_src/portmaster/PortMaster/config/config.json"
    (cd "$_src" && 7zr a "$portmaster" portmaster >/dev/null)
}
pack "$scummvm/scummvm_64.7z" scummvm.64
pack "$scummvm/scummvm_extra.7z" extra/x
pack "$arcade/advmame.7z" advmame
pack_portmaster 2025.01.01-0000
: > "$SD/spruce/flags/first_boot_Brick.lock"
check_status "first boot" 0 first_boot Brick tina-stock
check "done once" "" "$(ls "$SD/spruce/flags")"
check "emulators unpacked, archives gone" "advmame extra scummvm.64" "$( (ls "$arcade"; ls "$scummvm") | joined)"
check "PortMaster installed" 2025.01.01-0000 "$(cat "$version")"
check "PortMaster archive gone" "" "$(ls "$SD/App/PortMaster")"
check "Splore cart" 1 "$(ls "$SD/Roms/PICO8" | grep -c Splore)"

echo mine > "$SD/Persistent/portmaster/PortMaster/config/config.json"
pack_portmaster 2025.02.01-0000
first_boot Brick tina-stock
check "newer PortMaster laid over, the user's config kept" "2025.02.01-0000 mine" "$(cat "$version" "${version%/*}/config/config.json" | joined)"
echo 2026.01.01-0000 > "$version"
pack_portmaster 2025.03.01-0000
first_boot Brick tina-stock
check "a PortMaster newer than the bundle left alone" 2026.01.01-0000 "$(cat "$version")"

pack "$arcade/advmame.7z" advmame
first_boot MiyooMini miyoomini
check "AdvanceMAME archive kept on a device that can't use it" advmame.7z "$(ls "$arcade" | grep 7z)"
damage "$arcade/advmame.7z"
pack "$SD/Themes/Bad.7z" etc/x
check_status "a theme that fails: warns, doesn't stop" 2 first_boot Brick tina-stock
check "a damaged AdvanceMAME archive is kept" advmame.7z "$(ls "$arcade" | grep 7z)"

rm "$arcade/advmame.7z" "$SD/Themes/Bad.7z"

# damage_end ARCHIVE: what comes first in it, the version file, still unpacks
damage_end() {
    printf 'XXXX' | dd of="$1" bs=1 seek=$((32 + $(7zr l -slt "$1" | sed -n 's/^Packed Size = \([0-9]\)/\1/p' | awk '{ n += $1 } END { print n }') - 20)) conv=notrunc 2>/dev/null
}
# pack_big_portmaster VERSION: unpacked in the order given, the damaged part last
pack_big_portmaster() {
    _src="$(mktemp -d)"
    mkdir -p "$_src/portmaster/PortMaster"
    echo "$1" > "$_src/portmaster/PortMaster/version"
    head -c 100000 /dev/urandom > "$_src/portmaster/PortMaster/zz"
    rm -f "$portmaster"
    (cd "$_src" && 7zr a -ms=off "$portmaster" portmaster >/dev/null)
}
pack "$scummvm/scummvm_64.7z" scummvm.64; damage "$scummvm/scummvm_64.7z"
pack "$scummvm/scummvm_extra.7z" extra/y
pack_big_portmaster 2027.01.01-0000; damage_end "$portmaster"
check "the damaged bundle's version still reads" 2027.01.01-0000 "$(7zr e -so "$portmaster" portmaster/PortMaster/version 2>/dev/null)"
first_boot Brick tina-stock
check "only the damaged ScummVM archive kept" scummvm_64.7z "$(ls "$scummvm" | grep 7z)"
check "PortMaster update failed: archive kept" portmaster.7z "$(ls "$SD/App/PortMaster")"
check "the user's PortMaster config still there" mine "$(cat "${version%/*}/config/config.json")"
rm "$scummvm/scummvm_64.7z"
pack_big_portmaster 2027.01.01-0000
first_boot Brick tina-stock
check "tried again with a good one" "2027.01.01-0000 mine " "$(cat "$version" "${version%/*}/config/config.json" | joined) $(ls "$SD/App/PortMaster")"

rm -rf "${SD:?}/Persistent/portmaster"
pack_big_portmaster 2027.01.01-0000; damage_end "$portmaster"
first_boot Brick tina-stock
check "PortMaster install failed: archive kept, no half install" "portmaster.7z " "$(ls "$SD/App/PortMaster") $(ls "$SD/Persistent")"
pack_big_portmaster 2027.01.01-0000
first_boot Brick tina-stock
check "installed at the next first boot" "2027.01.01-0000 " "$(cat "$version") $(ls "$SD/App/PortMaster")"
echo nonsense > "$portmaster"
first_boot Brick tina-stock
check "an unreadable bundle kept, the install left alone" "portmaster.7z 2027.01.01-0000" "$(ls "$SD/App/PortMaster") $(cat "$version")"

finish
