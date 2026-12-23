#!/bin/sh

if [ "$PLATFORM_ARCHITECTURE" = "armhf" ]; then
    TS_DAEMON=/mnt/SDCARD/spruce/bin/Tailscale/bin/tailscaled
else
    TS_DAEMON=/mnt/SDCARD/spruce/bin64/Tailscale/bin/tailscaled
fi
TS_DIR=/mnt/SDCARD/Persistent/tailscale

start_tailscale_process() (
    umask 077
    mkdir -p "$TS_DIR" || return 1
    export SSL_CERT_FILE=/mnt/SDCARD/spruce/etc/ca-certificates.crt
    "$TS_DAEMON" --statedir="$TS_DIR" --socket=/tmp/tailscaled.sock \
        </dev/null >/dev/null 2>&1 &
)

stop_tailscale_process() {
    killall tailscaled
}
