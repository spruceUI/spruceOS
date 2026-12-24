#!/bin/sh
# The Tailscale Configuration menu's commands. Network Settings > Enable Tailscale
# has a "subMenu" in spruce-config.json whose rows run these:
#
#   tailscaleMenu.sh state        print the connection state (an info row's valueCmd)
#   tailscaleMenu.sh ip           print the device's tailnet IPv4 address
#   tailscaleMenu.sh running      exit 0 when connected (visibleCmd)
#   tailscaleMenu.sh needs_login  exit 0 when signed out (visibleCmd)
#   tailscaleMenu.sh login        show a sign-in QR code until it connects, times out or B
#   tailscaleMenu.sh logout       log this device out of the tailnet
#
# PyUI runs the first four for their output each time the menu opens or an action ends,
# and the last two (actionCmd) while it shows their messages.

. /mnt/SDCARD/spruce/scripts/network/tailscaleFunctions.sh

# The rows ask for the same status several times in a row: reuse it for a moment.
STATUS_CACHE=/tmp/tailscale_menu_status.json
STATUS_CACHE_SECONDS=2
LOGIN_TIMEOUT_SECONDS=120

status_json() {
    _now="$(date +%s)"
    _mtime="$(stat -c %Y "$STATUS_CACHE" 2>/dev/null)"
    if [ -n "$_mtime" ] && [ $((_now - _mtime)) -lt "$STATUS_CACHE_SECONDS" ]; then
        cat "$STATUS_CACHE"
        return
    fi
    # An unauthenticated daemon can exit nonzero with valid JSON: go by the output.
    tailscale_cli status --json </dev/null >"$STATUS_CACHE.tmp" 2>/dev/null
    if jq -e .BackendState "$STATUS_CACHE.tmp" >/dev/null 2>&1; then
        mv "$STATUS_CACHE.tmp" "$STATUS_CACHE"
        cat "$STATUS_CACHE"
    else
        rm -f "$STATUS_CACHE.tmp" "$STATUS_CACHE"
        echo '{"BackendState":"Unavailable"}'
    fi
}

backend_state() {
    status_json | jq -r '.BackendState // "Starting"' 2>/dev/null || echo "Unavailable"
}

forget_status() {
    rm -f "$STATUS_CACHE" "$STATUS_CACHE.tmp"
}

show_message() {
    # $1 = text, $2 = seconds to leave it up
    display_message "$(printf '{"cmd":"MESSAGE","args":["%s"]}' "$(json_escape "$1")")"
    [ -n "$2" ] && sleep "$2"
}

stop_pid() {
    kill -0 "$1" 2>/dev/null || return 0
    kill "$1" 2>/dev/null
    _tries=0
    while kill -0 "$1" 2>/dev/null && [ "$_tries" -lt 20 ]; do
        sleep 0.1
        _tries=$((_tries + 1))
    done
    kill -9 "$1" 2>/dev/null
    wait "$1" 2>/dev/null
}

login() {
    show_message "Requesting sign-in code. B to cancel."
    work="$(mktemp -d /tmp/tailscale-login.XXXXXX)" || return 1
    image="$work/login.png"

    tailscale_cli up --accept-dns=false </dev/null >/dev/null 2>&1 &
    up_pid=$!

    cancel_keys="$(buttons_acting_as 2)"
    getevent "$EVENT_PATH_READ_INPUTS_SPRUCE" >"$work/events" 2>/dev/null &
    events_pid=$!

    result="timeout"
    deadline=$(( $(date +%s) + LOGIN_TIMEOUT_SECONDS ))
    while [ "$(date +%s)" -lt "$deadline" ]; do
        if ! kill -0 "$up_pid" 2>/dev/null; then
            if wait "$up_pid"; then result="connected"; else result="failed"; fi
            break
        fi
        if [ ! -f "$image" ]; then
            forget_status
            url="$(status_json | jq -r '.AuthURL // empty' 2>/dev/null)"
            if [ -n "$url" ] && printf '%s' "$url" | qrencode -s 6 -o "$image" >/dev/null 2>&1; then
                display_image_and_text "$image" 70 2 "Scan to sign in. B to cancel." 85
            fi
        fi
        if line_from_keys "$(last_line_from_keys "$work/events" "$cancel_keys")" "$cancel_keys"; then
            result="cancelled"
            break
        fi
        sleep 0.5
    done

    stop_pid "$events_pid"
    stop_pid "$up_pid"
    rm -rf "$work"
    forget_status

    case "$result" in
        connected) show_message "Connected" 1.5 ;;
        failed)    show_message "Sign-in failed" 1.5 ;;
        timeout)   show_message "Sign-in timed out" 1.5 ;;
    esac
}

logout() {
    if ! TS_BE_CLI=1 timeout 8 "$TS_DAEMON" --socket="$TS_SOCKET" logout </dev/null >/dev/null 2>&1; then
        show_message "Tailscale unavailable. Check WiFi and retry." 2
    fi
    forget_status
}

case "$1" in
    state)
        case "$(backend_state)" in
            Running)          echo "Connected" ;;
            NeedsLogin)       echo "Sign in required" ;;
            NeedsMachineAuth) echo "Awaiting approval" ;;
            *)                backend_state ;;
        esac
        ;;
    ip)
        status_json | jq -r '[(.TailscaleIPs // [])[] | select(contains(":") | not)][0] // "-"' 2>/dev/null \
            || echo "-"
        ;;
    running)
        [ "$(backend_state)" = "Running" ]
        ;;
    needs_login)
        case "$(backend_state)" in
            NeedsLogin|Stopped) exit 0 ;;
            *) exit 1 ;;
        esac
        ;;
    login|logout)
        # Only the actions draw and read buttons, so only they need the helpers.
        . /mnt/SDCARD/spruce/scripts/helperFunctions.sh
        "$1"
        ;;
    *)
        echo "Usage: $0 <state|ip|running|needs_login|login|logout>" >&2
        exit 2
        ;;
esac
