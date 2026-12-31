#!/bin/sh
# Starts PyUI before the shell work ahead of the menu is done, at boot and after a game, on devices
# that opt in (device_prestarts_pyui).
# It imports its modules, then waits for launch.sh to hand it the real launch's environment and
# touches nothing before that. See App/PyUI/docs/prestart_readme.txt. Sourced, never run.

PYUI_PRESTART_PIPE=/tmp/pyui_prestart_pipe
PYUI_PRESTART_ENV_FILE=/tmp/pyui_prestart_env
PYUI_PRESTART_PID_FILE=/tmp/pyui_prestart_pid

# For runtime.sh. A device's own startup script may have done it even earlier; it exports PYUI_PRESTARTED.
prestart_pyui() {
    [ -z "${PYUI_PRESTARTED:-}" ] || return 0
    device_prestarts_pyui || return 0
    run_pyui_prestart &
    echo $! > "$PYUI_PRESTART_PID_FILE"
}

# For standard_launch.sh, once the emulator has exited: loading PyUI's libraries beside a program that
# still uses the display can fail for lack of memory.
prestart_pyui_after_game() {
    device_prestarts_pyui || return 0
    # A shutdown ends principal.sh before the game, and no menu follows.
    killall -q -0 principal.sh || return 0
    [ -p "$PYUI_PRESTART_PIPE" ] && return 0
    # In a subshell, so that it isn't a child of the game's script: save_poweroff.sh kills the last of those.
    (
        cd /
        unset TZ    # principal.sh sets it for the game only
        run_pyui_prestart &
        echo $! > "$PYUI_PRESTART_PID_FILE"
    )
}

# Becomes PyUI, so run it in the background. Only when the menu comes next, as far as can be
# told this early.
run_pyui_prestart() {
    for _flag in shutting_down save_active run_upgrades "first_boot_$(get_firstboot_key)"; do
        flag_check "$_flag" && exit 0
    done
    [ -e /mnt/SDCARD/FIX_MY_SDCARD ] && exit 0
    mkfifo "$PYUI_PRESTART_PIPE" || exit 0
    export PYUI_PRESTART_ENV="$PYUI_PRESTART_ENV_FILE"
    set --
    . /mnt/SDCARD/App/PyUI/launch.sh
}

# For runtime.sh and principal.sh, when something other than the menu turns out to come first.
cancel_pyui_prestart() {
    [ -f "$PYUI_PRESTART_PID_FILE" ] || return 0
    kill -9 "$(cat "$PYUI_PRESTART_PID_FILE")" 2>/dev/null
    rm -f "$PYUI_PRESTART_PID_FILE" "$PYUI_PRESTART_PIPE"
}

# For launch.sh: runs the command given as PyUI, in place of the shell. PyUI holds the pipe open
# for as long as it lives.
exec_pyui_prestart() {
    exec "$@" 8<>"$PYUI_PRESTART_PIPE"
}

# For launch.sh: lets a prestarted PyUI go on with this shell's environment and returns 0 once it
# has exited. Returns 1 when there is none, or it died: launch PyUI the usual way then.
run_prestarted_pyui() {
    [ -p "$PYUI_PRESTART_PIPE" ] || return 1
    # Opened for writing too, or this would wait for a PyUI that is already gone. Once this shell
    # lets go of that, PyUI has the only writing end and its exit ends the read below.
    exec 7<>"$PYUI_PRESTART_PIPE"
    exec 6<"$PYUI_PRESTART_PIPE"
    exec 7>&-
    rm -f "$PYUI_PRESTART_PIPE" "$PYUI_PRESTART_PID_FILE"
    cat /proc/self/environ > "$PYUI_PRESTART_ENV_FILE.new" && mv "$PYUI_PRESTART_ENV_FILE.new" "$PYUI_PRESTART_ENV_FILE"
    _prestarted=""
    read -r _prestarted <&6
    [ "$_prestarted" = "started" ] && read -r _ <&6
    exec 6<&-
    rm -f "$PYUI_PRESTART_ENV_FILE"
    [ "$_prestarted" = "started" ]
}
