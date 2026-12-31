#!/bin/sh
# boot/pyui_prestart.sh: starting PyUI as a game closes, and what principal.sh's launch.sh then finds.
. "$(dirname "$0")/lib.sh"
new_card
load_helpers
. "$SCRIPTS/boot/pyui_prestart.sh"
log_message() { :; }

# A PyUI that waits for the environment of the real launch, as utils/prestart.py does
mkdir -p "$SD/App/PyUI"
cat > "$T/pyui" <<E2
#!/bin/sh
echo "tz=\$TZ dir=\$(pwd)" > "$T/started"
while [ ! -f "\$PYUI_PRESTART_ENV" ]; do command sleep 0.05; done
echo "\$(tr '\\0' '\\n' < "\$PYUI_PRESTART_ENV" | grep '^FROM_MENU=')" > "$T/took"
echo started >&8
E2
chmod +x "$T/pyui"
echo "exec_pyui_prestart \"$T/pyui\"" > "$SD/App/PyUI/launch.sh"

device_prestarts_pyui() { return "$prestarts"; }
killall() { echo "$*" > "$T/asked"; return "$principal_gone"; }
# close_game: returns once PyUI is up, if one was started
close_game() {
    rm -f "$T/started" "$T/took"
    TZ=game
    export TZ
    prestart_pyui_after_game
    [ -f "$PYUI_PRESTART_PID_FILE" ] || return 0
    _tries=100
    while [ ! -s "$T/started" ] && [ "$_tries" -gt 0 ]; do command sleep 0.05; _tries=$((_tries - 1)); done
}
left() { ls "$T/tmp" | grep prestart | joined; }
alive() { kill -0 "$1" 2>/dev/null && echo yes || echo no; }

prestarts=1 principal_gone=0
close_game
check "a device that doesn't: nothing" "" "$(left)"

prestarts=0 principal_gone=1
close_game
check "powering off: nothing" "" "$(left)"
check "asked whether principal.sh is there" "-q -0 principal.sh" "$(cat "$T/asked")"

principal_gone=0
flag_add shutting_down --tmp
prestart_pyui_after_game
command sleep 0.3
check "shutting down: no PyUI" "no" "$([ -p "$PYUI_PRESTART_PIPE" ] && echo yes || echo no)"
flag_remove shutting_down
cancel_pyui_prestart

PYUI_PRESTARTED=1 # left over from the boot
close_game
check "after a game: started, without the game's time zone and folder" "tz= dir=/" "$(cat "$T/started" 2>/dev/null)"
check "this shell is not told it is a prestart" "" "${PYUI_PRESTART_ENV:-}"
pid="$(cat "$PYUI_PRESTART_PID_FILE")"
prestart_pyui_after_game
check "one is waiting already: kept" "$pid" "$(cat "$PYUI_PRESTART_PID_FILE")"
export FROM_MENU=yes
check_status "the menu's launch uses it" 0 run_prestarted_pyui
check "with its own environment" "FROM_MENU=yes" "$(cat "$T/took")"
check "nothing left behind" "" "$(left)"

close_game
pid="$(cat "$PYUI_PRESTART_PID_FILE")"
check "the next game: started again" yes "$(alive "$pid")"
cancel_pyui_prestart
command sleep 0.1
check "something else comes first: gone" "no" "$(alive "$pid")"
check "nothing left behind by that" "" "$(left)"
check_status "the menu starts PyUI itself then" 1 run_prestarted_pyui

close_game
kill -9 "$(cat "$PYUI_PRESTART_PID_FILE")"
command sleep 0.1
check_status "it died: the menu starts PyUI itself" 1 run_prestarted_pyui
check "nothing left behind by that either" "" "$(left)"

finish
