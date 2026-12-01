#!/bin/sh
# Hands an AisOS boot (AISLPC Pocket AIS) from Weston to spruce.
#
# The selector in /storage/.config/autostart (eMMC) copies this to /storage/.config/spruce-launch.sh and points
# weston.ini's [autolaunch] path= at it when a spruce card is in, so Weston runs it as its one client:
#
#   no argument  Start the session as its own systemd unit (outside Weston's cgroup, so stopping Weston does
#                not take it down) and idle until Weston goes.
#   --session    Check the card, stop Weston and PipeWire (spruce draws through KMSDRM and opens ALSA itself),
#                remount the card read-write at /mnt/SDCARD, run spruce's updater.
#
# /mnt/SDCARD is hardcoded across spruce, so that is where the card goes and nowhere else. AisOS's root is a
# read-only squashfs with no /mnt at all, so spruce runs in a chroot: an overlay of the real root (its writes
# land in RAM) holding /mnt/SDCARD, with the live /dev /proc /sys /run /tmp /var /storage /flash bound in.
# SYSTEMD_IGNORE_CHROOT=1 lets systemctl inside it reach the host's systemd (poweroff, suspend, units);
# without it systemctl ignores every command there. Nothing outside /run changes, and none of it survives boot.
#
# If the card is not usable, or spruce exits, Weston is restarted and this hands it the stock frontend for the
# rest of the boot (FALLBACK_FLAG lives in /run, so the next boot tries spruce again). Spruce exiting to power off
# or reboot (POWEROFF_FLAG) is not that: the session is left to systemd.

LOG=/storage/spruce-handoff.log
FALLBACK_FLAG=/run/spruce-handoff-fallback
# PocketAIS.sh's device_prepare_for_poweroff: spruce is powering off or rebooting.
POWEROFF_FLAG=/run/spruce-powering-off
STOCK_FRONTEND=/usr/bin/start_rgbox.sh
# Where the selector mounts the card read-only to find this script.
SELECTOR_MOUNT=/storage/.spruce-card
SPRUCE_MOUNT=/mnt/SDCARD
SPRUCE_ROOT=/run/spruce-root
SPRUCE_ROOT_RW=/run/spruce-root-rw

log() {
    echo "$(date '+%F %T') [$$] $*" >> "$LOG"
}

# The log is on the eMMC, so it is capped: once past LOG_MAX_BYTES at a launch it
# becomes $LOG.old (the one before is dropped) and a fresh log starts. At most about twice the cap stays on disk.
LOG_MAX_BYTES=262144
rotate_log() {
    [ -f "$LOG" ] || return 0
    [ "$(wc -c < "$LOG")" -gt "$LOG_MAX_BYTES" ] || return 0
    mv -f "$LOG" "$LOG.old"
}

if [ "$1" != "--session" ]; then
    rotate_log
    if [ -e "$FALLBACK_FLAG" ]; then
        log "fallback flag set: running the stock frontend"
        exec "$STOCK_FRONTEND"
    fi
    self="$(readlink -f "$0")"
    log "Weston launched the handoff ($self); starting spruce-session"
    systemctl reset-failed spruce-session.service >/dev/null 2>&1
    if ! systemd-run --unit=spruce-session --collect --no-block /bin/sh "$self" --session >> "$LOG" 2>&1; then
        log "systemd-run failed: running the stock frontend"
        touch "$FALLBACK_FLAG"
        exec "$STOCK_FRONTEND"
    fi
    # Weston only needs its client to stay up until the session stops Weston.
    while :; do sleep 3600; done
fi

# Stock's OpenSSH runs inside the chroot while spruce does (see sshd_into_chroot): a runtime drop-in on
# sshd.service, in /run so a stock boot never sees it.
SSHD_DROPIN=/run/systemd/system/sshd.service.d/spruce.conf

# Give sshd back to stock as it was: without the drop-in, and restarted only if it was running.
sshd_back_to_stock() {
    [ -e "$SSHD_DROPIN" ] || return 0
    rm -f "$SSHD_DROPIN"
    systemctl daemon-reload
    systemctl try-restart sshd.service
    log "sshd handed back to stock"
}

# While spruce runs, the power and volume keys are spruce's, and stock has two listeners that act on them too.
# logind (HandlePowerKey=suspend) suspends on the key's release: a hold to power off showed spruce's shutdown
# message, slept, and only powered off after the next wake. input_sense (input.service) suspends on a short
# press, opens stock's power menu on a long one, and steps stock's volume. logind is held off by an inhibitor
# that lasts as long as this session; input.service is stopped and masked for this boot (in /run), because
# stock's resume hook starts it again after every sleep.
KEY_INHIBIT_PID=""
keys_to_spruce() {
    systemd-inhibit --what=handle-power-key:handle-suspend-key:handle-lid-switch --mode=block \
        --who=spruce --why="spruce handles the power key" tail -f /dev/null >/dev/null 2>&1 &
    KEY_INHIBIT_PID=$!
    systemctl mask --runtime --now input.service >/dev/null 2>&1
    log "the power and volume keys are spruce's (inhibitor $KEY_INHIBIT_PID, input.service masked)"
}

keys_back_to_stock() {
    if [ -n "$KEY_INHIBIT_PID" ]; then
        for _p in $(pgrep -P "$KEY_INHIBIT_PID" 2>/dev/null) "$KEY_INHIBIT_PID"; do
            kill "$_p" 2>/dev/null
        done
        KEY_INHIBIT_PID=""
    fi
    systemctl unmask --runtime input.service >/dev/null 2>&1
    systemctl start input.service >/dev/null 2>&1
}

fall_back() {
    log "FALLBACK: $*"
    keys_back_to_stock
    sshd_back_to_stock
    touch "$FALLBACK_FLAG"
    sync
    systemctl restart weston.service
    exit 1
}

log "---- spruce-session starting"

# No core dumps from anything spruce runs. AisOS's core_pattern writes them to /storage/.cache/cores on the eMMC,
# whose STORAGE partition is about 1.2 GB, with no size cap: one PyUI crash loop left eleven ~130 MB dumps there in
# 80 seconds. Every process of the session inherits this limit; stock's own frontend keeps its setting. For live
# debugging, AisOS ships gdb and gdbserver.
ulimit -c 0
# Dumps already there (stock's RGBox left one per Spruce Setup or Restore Stock run, 200-300 MB each) go.
_n=0
for _c in /storage/.cache/cores/core.*; do
    [ -f "$_c" ] && rm -f "$_c" && _n=$((_n + 1))
done
[ "$_n" -gt 0 ] && log "removed $_n core dumps from /storage/.cache/cores"

# The card: wherever the selector mounted it, else the first SD partition that holds spruce.
card_dev="$(awk -v m="$SELECTOR_MOUNT" '$2 == m { print $1; exit }' /proc/mounts)"
card_dir="$SELECTOR_MOUNT"
if [ -z "$card_dev" ]; then
    card_dev="$(awk -v m="$SPRUCE_MOUNT" '$2 == m { print $1; exit }' /proc/mounts)"
    card_dir="$SPRUCE_MOUNT"
fi
[ -n "$card_dev" ] || fall_back "no card mounted at $SELECTOR_MOUNT or $SPRUCE_MOUNT"
[ -f "$card_dir/.tmp_update/updater" ] && [ -f "$card_dir/spruce/scripts/runtime.sh" ] ||
    fall_back "$card_dev holds no spruce install"
log "card $card_dev (mounted at $card_dir)"

# The root spruce runs in: the real one if /mnt/SDCARD can exist there, else the chroot (see the top).
make_spruce_root() {
    mkdir -p "$SPRUCE_ROOT" "$SPRUCE_ROOT_RW" || return 1
    mount -t tmpfs -o mode=0755 tmpfs "$SPRUCE_ROOT_RW" || return 1
    mkdir -p "$SPRUCE_ROOT_RW/upper" "$SPRUCE_ROOT_RW/work"
    mount -t overlay overlay \
        -o "lowerdir=/,upperdir=$SPRUCE_ROOT_RW/upper,workdir=$SPRUCE_ROOT_RW/work" "$SPRUCE_ROOT" || return 1
    # Private: /run is shared, and a mount made in the chroot would otherwise land on every peer of it, the
    # copy the /run bind below holds included.
    mount --make-private "$SPRUCE_ROOT" || return 1
    # /run first: its copy then holds the bare overlay, not the binds below. rslave, so an unmount inside
    # the chroot never reaches the host's mounts.
    for _d in run dev proc sys tmp var storage flash; do
        [ -d "/$_d" ] || continue
        mount --rbind "/$_d" "$SPRUCE_ROOT/$_d" && mount --make-rslave "$SPRUCE_ROOT/$_d" || return 1
    done
    # gpudriver (gpu.driver=libmali) bind-mounts the Mali userspace file by file over /usr/lib's Mesa, and the
    # mali kernel driver is the one bound. The overlay sees only the squashfs under those binds, so repeat them,
    # or the chroot gets Mesa against the mali kernel driver.
    awk '$2 ~ "^/usr/" { print $2 }' /proc/mounts | while read -r _m; do
        mount --bind "$_m" "$SPRUCE_ROOT$_m" || log "could not mirror the $_m bind"
    done
    # /mnt is a tmpfs of its own, not a directory in the overlay. AisOS's bash works out its directory by walking
    # ".." and matching directory entries by inode, which overlayfs does not keep consistent: a bash with no PWD
    # (an SSH login, say) anywhere inside the overlay cannot tell where it is. Across a mount it compares by stat
    # instead, so with /mnt a mount, /mnt/SDCARD resolves. (The kernel's getcwd is fine; this bash avoids it.)
    mkdir -p "$SPRUCE_ROOT/mnt" && mount -t tmpfs -o mode=0755 tmpfs "$SPRUCE_ROOT/mnt" || return 1
    mkdir -p "$SPRUCE_ROOT$SPRUCE_MOUNT"
    add_spruce_account
}

# The fleet's root-equivalent "spruce" account (spruce/happygaming), which SSH logs in and Samba attaches its
# password to; stock AisOS has only root. Written into the chroot's /etc only. Each file is made a plain copy in
# the RAM layer first: on a LibreELEC-style image /etc/shadow can be a link into /storage, and appending through
# it would write the account into stock's own file on the eMMC.
# Home on the card, where the fleet's SSH sessions start: a home inside the overlay (/root) leaves bash lost
# (see the /mnt tmpfs above).
SPRUCE_PASSWD_LINE='spruce:x:0:0:spruce:/mnt/SDCARD:/bin/sh'
SPRUCE_SHADOW_LINE='spruce:$6$spruceos00$.nwqRlVkLe.wmkXcEHXcu127ZFxpFQ.8JDbdh4CRd.FbF5biVcIl9qeE9T6QNAbbJaFKp3MLUwlaPUN0alXcl.:19000:0:99999:7:::'
add_spruce_account() {
    for _f in passwd shadow; do
        _p="$SPRUCE_ROOT/etc/$_f"
        _body="$(cat "$_p" 2>/dev/null)"
        rm -f "$_p"
        printf '%s\n' "$_body" | grep -v '^spruce:' > "$_p"
    done
    echo "$SPRUCE_PASSWD_LINE" >> "$SPRUCE_ROOT/etc/passwd"
    echo "$SPRUCE_SHADOW_LINE" >> "$SPRUCE_ROOT/etc/shadow"
    chmod 644 "$SPRUCE_ROOT/etc/passwd"
    chmod 600 "$SPRUCE_ROOT/etc/shadow"
    # dropbear refuses a user whose shell /etc/shells does not list (OpenSSH does not check), and root's and
    # spruce's shell is /bin/sh: kept for a dropbear started by hand.
    _sh="$SPRUCE_ROOT/etc/shells"
    if [ -e "$_sh" ] && ! grep -qx '/bin/sh' "$_sh"; then
        _body="$(cat "$_sh")"
        rm -f "$_sh"
        printf '%s\n/bin/sh\n' "$_body" > "$_sh"
        chmod 644 "$_sh"
    fi
    log "added the spruce account to the chroot"
}

# Spruce's SSH here is stock's own sshd.service (AISLPCCommon.sh's get_ssh_service_name), run inside the chroot:
# sessions see /mnt/SDCARD, and the chroot's passwd holds the spruce account. Spruce's dropbear is not used: it
# is a 32-bit build, and on this kernel it cannot give a session its pty ("ioctl(TIOCSCTTY): I/O error"), so
# every interactive login closed at once. The drop-in clears the unit's conditions, which only start it when
# stock's own SSH setting is on, since spruce's setting decides now; everything else (host keys in
# /storage/.cache/ssh, so stock and spruce answer with one fingerprint, root's key in /storage/.ssh, password
# logins) is stock's. A running sshd is restarted into the chroot; one that is not stays off until spruce
# starts it.
sshd_into_chroot() {
    mkdir -p "${SSHD_DROPIN%/*}" || return 1
    cat > "$SSHD_DROPIN" <<DROPIN
# Written by aisos_handoff.sh for this boot: sshd runs in spruce's chroot.
[Unit]
ConditionKernelCommandLine=
ConditionPathExists=

[Service]
RootDirectory=$SPRUCE_ROOT
Environment=SYSTEMD_IGNORE_CHROOT=1
ExecStart=
ExecStart=/usr/sbin/sshd -D -o SetEnv=SYSTEMD_IGNORE_CHROOT=1 \$SSH_ARGS
DROPIN
    systemctl daemon-reload
    systemctl try-restart sshd.service
    log "sshd runs in the chroot from now on"
}

# The bundled python3.10's RPATH ($ORIGIN/../lib, flip/lib) outranks LD_LIBRARY_PATH, so its Debian libraries
# win over AisOS's own for everything python loads, the GPU stack's dependencies included (flip/lib's
# libwayland-client wants a libffi.so.8, its libXdmcp a libbsd, neither of which AisOS has). In the chroot only,
# cover flip/lib with a view of it whose libraries AisOS also ships point at AisOS's copies; the rest point at
# the card's files, through a second bind. vfat cannot be an overlayfs layer, hence links, not whiteouts.
make_flip_lib_view() {
    _fl="$card_mount/spruce/flip/lib"
    _real="$root/mnt/.spruce-flip-lib"
    _view="$SPRUCE_ROOT_RW/flip-lib"
    [ -d "$_fl" ] || return 0
    mkdir -p "$_real" "$_view" && mount --bind "$_fl" "$_real" || return 1
    _sys=0
    for _e in $(ls -A "$_real"); do
        case "$_e" in
            *.so*)
                if [ -f "$_real/$_e" ] && [ -e "/usr/lib/$_e" ]; then
                    ln -s "/usr/lib/$_e" "$_view/$_e"
                    _sys=$((_sys + 1))
                    continue
                fi
                ;;
        esac
        ln -s "/mnt/.spruce-flip-lib/$_e" "$_view/$_e"
    done
    mount --bind "$_view" "$_fl" || return 1
    log "flip/lib view: $_sys of its libraries from AisOS"
}

if [ -d "$SPRUCE_MOUNT" ] || mkdir -p "$SPRUCE_MOUNT" 2>/dev/null; then
    root=""
    log "$SPRUCE_MOUNT is on the real root"
else
    make_spruce_root || fall_back "could not build the chroot at $SPRUCE_ROOT"
    root="$SPRUCE_ROOT"
    log "spruce runs in the chroot at $SPRUCE_ROOT"
fi
card_mount="$root$SPRUCE_MOUNT"

{
    echo "--- active units before the handoff"
    systemctl list-units --type=service --state=active --no-pager --no-legend 2>&1 | awk '{print "  " $1}'
} >> "$LOG"

log "stopping Weston"
systemctl stop weston.service
_n=0
while pidof weston >/dev/null 2>&1 && [ "$_n" -lt 20 ]; do
    sleep 0.25
    _n=$((_n + 1))
done
pidof weston >/dev/null 2>&1 && fall_back "Weston did not stop"

log "stopping PipeWire"
systemctl stop pipewire-pulse.socket pipewire-pulse.service pipewire.socket pipewire.service \
    wireplumber.service >/dev/null 2>&1

keys_to_spruce

# The selector's read-only mount goes (vfat will not take the same card ro and rw at once); a card already
# read-write where spruce wants it is kept.
if [ "$card_dir" != "$SPRUCE_MOUNT" ]; then
    umount "$card_dir" || umount -l "$card_dir"
fi
if ! awk -v m="$card_mount" '$2 == m && $4 ~ /^rw/ { found = 1 } END { exit !found }' /proc/mounts; then
    umount "$card_mount" 2>/dev/null
    mount -t vfat -o rw,noatime,fmask=0022,dmask=0022,utf8,shortname=mixed "$card_dev" "$card_mount" ||
        fall_back "mounting $card_dev read-write at $card_mount failed"
fi
log "card mounted read-write at $card_mount"

# AisOS's alsa.conf reads ~/.config/alsa/asoundrc and /etc/asound.conf, not the ~/.asoundrc spruce writes, so
# ALSA's default stayed PipeWire's (stopped above: "Connection refused"). The chroot's /etc is its own RAM layer:
# include spruce's file from there, an empty one until asound-setup.sh writes it.
if [ -n "$root" ]; then
    make_flip_lib_view || fall_back "could not build the flip/lib view"
    [ -e "$card_mount/.asoundrc" ] || : > "$card_mount/.asoundrc"
    printf '%s\n' "# Written by aisos_handoff.sh: spruce's ALSA config, which this alsa.conf would not read." \
        "<$SPRUCE_MOUNT/.asoundrc>" > "$root/etc/asound.conf"
    sshd_into_chroot || log "could not move sshd into the chroot"
    # PortMaster names the firmware from /etc/os-release and takes AisOS's two ROCKNIX mentions (its git
    # organisation and home URL) for ROCKNIX before it looks for spruce. In the chroot the file goes without
    # them; what spruce reads from it (OS_NAME, OS_VERSION, HW_DEVICE) stays.
    if grep -vi rocknix /etc/os-release > "$root/etc/os-release.spruce" 2>/dev/null &&
        [ -s "$root/etc/os-release.spruce" ]; then
        mv "$root/etc/os-release.spruce" "$root/etc/os-release"
    else
        rm -f "$root/etc/os-release.spruce"
    fi
fi

# Leave nothing of Weston's session behind for SDL to find.
unset WAYLAND_DISPLAY SDL_VIDEODRIVER SDL_AUDIODRIVER
export SYSTEMD_IGNORE_CHROOT=1
# Spruce's own output goes to RAM, not the eMMC, in a tmpfs of its own: a writer that never stops fills
# SESSION_LOG_SIZE and no more. Not the card either: a log held open there keeps the card from unmounting at
# poweroff. The end of it is copied to $LOG when spruce exits other than by powering off.
SESSION_LOG_DIR=/run/spruce-session-log
SESSION_LOG_SIZE=8m
SESSION_LOG="$SESSION_LOG_DIR/session.log"
mkdir -p "$SESSION_LOG_DIR" &&
    { mountpoint -q "$SESSION_LOG_DIR" || mount -t tmpfs -o "size=$SESSION_LOG_SIZE,mode=0700" tmpfs "$SESSION_LOG_DIR"; } ||
    SESSION_LOG=/dev/null
log "running the updater (its output: $SESSION_LOG)"
if [ -n "$root" ]; then
    chroot "$root" /bin/sh -c "cd '$SPRUCE_MOUNT' && exec '$SPRUCE_MOUNT/.tmp_update/updater'" >> "$SESSION_LOG" 2>&1
else
    (cd "$SPRUCE_MOUNT" && exec "$SPRUCE_MOUNT/.tmp_update/updater") >> "$SESSION_LOG" 2>&1
fi
rc=$?

# save_poweroff.sh ends the runtime and then powers off from its stage 2, a process of this unit: falling back
# here would end the unit and stage 2 with it. Wait for systemd to take the session down instead.
if [ -e "$POWEROFF_FLAG" ]; then
    log "spruce is powering off (updater status $rc): waiting for it"
    _n=0
    while [ "$_n" -lt 120 ]; do
        sleep 1
        _n=$((_n + 1))
    done
    rm -f "$POWEROFF_FLAG"
    fall_back "spruce began a poweroff 120 s ago and it has not happened"
fi
if [ -f "$SESSION_LOG" ]; then
    { echo "--- the end of spruce's output"; tail -c 32768 "$SESSION_LOG"; } >> "$LOG"
fi
fall_back "spruce exited (status $rc)"
