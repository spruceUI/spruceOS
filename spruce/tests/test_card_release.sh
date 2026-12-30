#!/bin/sh
# Getting the SD card free at shutdown (save_poweroff_stage2.sh) and for a repair (tasks/repairSD.sh):
# what counts as using the card, on recorded kernel tables. The two keep copies of the same helpers.
. "$(dirname "$0")/lib.sh"
mkdir -p "$T/tmp"

SYS_BLOCK="$T/block" MOUNTINFO="$T/mountinfo" PROC="$T/proc"
SD_DEV=/dev/mmcblk1p1 SD_MOUNTPOINT=/mnt/SDCARD CARD_MP=/mnt/SDCARD
sed "s#/proc/\(mounts\|uptime\)#$T/\1#g" "$REPO/spruce/scripts/save_poweroff_stage2.sh" > "$T/stage2.sh"
load_functions "$T/stage2.sh" resolve_sd_mountpoint stage2_on_card stage2_uptime_cs stage2_card_loops \
    stage2_card_maps_re stage2_dependent_mounts stage2_holder_pids stage2_link_mnt_pids
load_functions "$REPO/spruce/scripts/tasks/repairSD.sh" strip_card_paths card_loops card_dependent_mounts \
    card_mounts_in card_is_mounted card_swapoff card_maps_re card_link_mnt_pids repair_holder_pids pid_names \
    repair_kill_holders repair_release_card remount_card

# loop0 is a file on the card, loop1 isn't
mkdir -p "$SYS_BLOCK/loop0/loop" "$SYS_BLOCK/loop1/loop"
echo /mnt/SDCARD/runtime.squashfs > "$SYS_BLOCK/loop0/loop/backing_file"; echo 7:0 > "$SYS_BLOCK/loop0/dev"
echo /mnt/SDCARD2/other.img > "$SYS_BLOCK/loop1/loop/backing_file"; echo 7:1 > "$SYS_BLOCK/loop1/dev"
write_mountinfo() {
    cat > "$MOUNTINFO" <<'EOF'
1 0 179:1 / / rw - ext4 /dev/root rw
20 1 179:33 / /mnt/SDCARD rw,noatime shared:5 - vfat /dev/mmcblk1p1 rw,utf8
21 1 179:33 /spruce/etc/profile /etc/profile rw - vfat /dev/mmcblk1p1 rw
22 1 7:0 / /opt/runtime ro shared:1 master:2 - squashfs /dev/loop0 ro
23 1 0:30 / /usr rw - overlay overlay rw,lowerdir=/usr,upperdir=/mnt/SDCARD/up,workdir=/mnt/SDCARD/work
24 23 0:31 / /usr/share/x rw - tmpfs tmpfs rw
25 1 0:32 / /tmp rw - tmpfs tmpfs rw
26 20 0:33 / /mnt/SDCARD/Roms/ports rw - tmpfs tmpfs rw
27 1 7:1 / /opt/other ro - squashfs /dev/loop1 ro
28 1 179:34 / /mnt/SDCARD2 rw - vfat /dev/mmcblk2p1 rw
EOF
}
write_mountinfo

dependent="/mnt/SDCARD/Roms/ports /usr/share/x /usr /opt/runtime /etc/profile"
for prefix in stage2_card card; do
    check "$prefix: loops on the card" "loop0 7:0" "$("${prefix}_loops")"
    check "$prefix: device numbers, as in maps" "b3:21|07:00" "$("${prefix}_maps_re")"
done
for prefix in stage2 card; do
    check "$prefix: mounts that need the card, newest first" "$dependent" "$("${prefix}_dependent_mounts" | joined)"
    check "$prefix: their ids, the card's last" "26 24 23 22 21 20" "$("${prefix}_dependent_mounts" ids | joined)"
done

# --- where the card is
cat > "$T/mounts" <<'EOF'
/dev/root / ext4 rw 0 0
/dev/mmcblk1p1 /mnt/sdcard/mmcblk1p1/deep vfat rw 0 0
/dev/mmcblk1p1 /mnt/sdcard vfat rw 0 0
/dev/mmcblk0p7 /data ext4 rw 0 0
EOF
check "mount point by device: the shortest" /mnt/sdcard "$(resolve_sd_mountpoint)"
SD_MOUNTPOINT=/mnt/sdcard
# These paths don't exist here, which readlink -f refuses
on_card() ( readlink() { echo "$2"; }; stage2_on_card "$1" )
check_status "a path on the card" 0 on_card /mnt/sdcard/x
check_status "a path off the card" 1 on_card /data
check_status "a name that only starts like it" 1 on_card /mnt/sdcard2
echo "12.08 3.00" > "$T/uptime"
check "uptime: 08 isn't octal" 1208 "$(stage2_uptime_cs)"
check "library path without the card" "/usr/lib:/lib" "$(strip_card_paths "/mnt/SDCARD/spruce/lib:/usr/lib::/mnt/sdcard/x:/lib")"

# --- who holds the card, among real processes
SD_MOUNTPOINT="$T/card"; mkdir -p "$T/card" "$T/card2"; : > "$T/card/file"
( cd "$T/card" && exec sleep 60 ) & by_cwd=$!
sleep 60 7< "$T/card/file" & by_fd=$!
( cd "$T/card2" && exec sleep 60 ) & not_holding=$!
sleep 1
STAGE2_DEP_IDS=
holders=" $(stage2_holder_pids | joined) "
kill "$by_cwd" "$by_fd" "$not_holding"
case "$holders" in *" $by_cwd "*) ;; *) check "shutdown: a working directory on the card" "$by_cwd" "$holders" ;; esac
case "$holders" in *" $by_fd "*) ;; *) check "shutdown: an open file on the card" "$by_fd" "$holders" ;; esac
case "$holders" in *" $not_holding "*|*" $$ "*) check "shutdown: only the holders" "$by_cwd $by_fd" "$holders" ;; esac
SD_MOUNTPOINT=/mnt/SDCARD

# --- and in a recorded /proc
# process PID PPID: with nothing on the card yet
process() {
    mkdir -p "$PROC/$1/fd" "$PROC/$1/fdinfo"
    printf 'State: S\nPPid:\t%s\n' "$2" > "$PROC/$1/status"
    echo "p$1" > "$PROC/$1/comm"
    : > "$PROC/$1/maps"; : > "$PROC/$1/mountinfo"
    ln -s / "$PROC/$1/cwd"; ln -s /bin/sh "$PROC/$1/exe"; ln -s / "$PROC/$1/root"
}
# write_processes NAME: in a new folder, which becomes PROC
write_processes() {
    PROC="$T/$1"
    for pid in 1 9000001 9000002 9000003 9000004 9000005 9000006; do process "$pid" 1; done
    process 9000007 "$$"
    ln -s /mnt/SDCARD/log "$PROC/1/fd/3"
    ln -s /mnt/SDCARD/log "$PROC/9000001/fd/3"
    ln -sfn /mnt/SDCARD/App "$PROC/9000002/cwd"
    ln -s /etc/profile "$PROC/9000003/fd/4"
    echo "7f00-7f01 r-xp 00000000 b3:21 77 /lib/libx.so" > "$PROC/9000004/maps"
    printf 'pos:\t0\nmnt_id:\t23\n' > "$PROC/9000005/fdinfo/3"
    ln -s /mnt/SDCARD2/log "$PROC/9000006/fd/3"
    ln -s /mnt/SDCARD/log "$PROC/9000007/fd/3"
}
write_processes proc1
check "repair: file, directory, bind, mapped file, overlay" "9000001 9000002 9000003 9000004 9000005" "$(repair_holder_pids | joined)"
check "repair: its own children, for the log" 9000007 "$(repair_holder_pids --with-own | tail -n 1)"

# --- is it still mounted? fsck must not run on a mounted card
CARD_DEV_NUM=179:33
check "every mount of the card" "/mnt/SDCARD /etc/profile" "$(card_mounts_in "$MOUNTINFO" | joined)"
check_status "mounted" 0 card_is_mounted
grep -v 179:33 "$MOUNTINFO" > "$T/free"
MOUNTINFO="$T/free"
check_status "not mounted" 1 card_is_mounted
echo "50 1 179:33 / /mnt/x rw - vfat /dev/mmcblk1p1 rw" > "$PROC/9000006/mountinfo"
check_status "mounted for another process" 0 card_is_mounted
MOUNTINFO="$T/none"
check_status "table unreadable: taken as mounted" 0 card_is_mounted

# --- the whole release
MOUNTINFO="$T/mountinfo"
write_processes proc2
printf 'Filename Type Size Used Priority\n/mnt/SDCARD/cachefile file 1 0 -2\n/dev/zram0 partition 1 0 5\n' > "$PROC/swaps"
: > "$T/calls"
sleep() { :; }
kill() { echo "kill $2" >> "$T/calls"; mv "$PROC/$2" "$T/killed$2"; }
swapoff() { echo "swapoff $1" >> "$T/calls"; }
losetup() { echo "losetup $2" >> "$T/calls"; }
mount() { echo "mount $*" >> "$T/calls"; }
umount() {
    echo "umount $1" >> "$T/calls"
    [ "$1" != "$busy" ] || return 1
    awk -v m="$1" '$5 != m' "$MOUNTINFO" > "$T/next" && mv "$T/next" "$MOUNTINFO"
}
calls() { grep "^$1" "$T/calls" | cut -d' ' -f2- | joined; }
busy=
check_status "card released" 0 repair_release_card
check "swap on the card only" /mnt/SDCARD/cachefile "$(calls swapoff)"
check "holders killed" "9000001 9000002 9000003 9000004 9000005" "$(calls kill)"
check "card unmounted last" "$dependent /mnt/SDCARD" "$(calls umount)"
check "other mounts left" "/ /tmp /opt/other /mnt/SDCARD2" "$(awk '{print $5}' "$MOUNTINFO" | joined)"
remount_card
check "back with its type and options, writable" "-t vfat -o rw,noatime,rw,utf8,rw /dev/mmcblk1p1 /mnt/SDCARD" "$(calls mount)"
write_mountinfo; busy=/mnt/SDCARD
check_status "a card that stays mounted" 1 repair_release_card

finish
