#!/bin/sh

if [ "$PLATFORM_ARCHITECTURE" = "armhf" ]; then
    TS_DAEMON=/mnt/SDCARD/spruce/bin/Tailscale/bin/tailscaled
else
    TS_DAEMON=/mnt/SDCARD/spruce/bin64/Tailscale/bin/tailscaled
fi
TS_DIR=/mnt/SDCARD/Saves/tailscale
TS_SOCKET=/tmp/tailscaled.sock

start_tailscale_process() (
    umask 077
    mkdir -p "$TS_DIR" || return 1
    export SSL_CERT_FILE=/mnt/SDCARD/spruce/etc/ca-certificates.crt
    modprobe tun 2>/dev/null
    mkdir -p /dev/net
    [ -c /dev/net/tun ] || mknod /dev/net/tun c 10 200 2>/dev/null
    tun=tailscale0
    ( : </dev/net/tun ) 2>/dev/null || tun=userspace-networking
    "$TS_DAEMON" --statedir="$TS_DIR" --socket="$TS_SOCKET" \
        --tun="$tun" --no-logs-no-support \
        </dev/null >/dev/null 2>&1 &
)

stop_tailscale_process() {
    killall tailscaled
}

# The combined binary acts as the tailscale CLI with TS_BE_CLI set.
tailscale_cli() {
    TS_BE_CLI=1 "$TS_DAEMON" --socket="$TS_SOCKET" "$@"
}
