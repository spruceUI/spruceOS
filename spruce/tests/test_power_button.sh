#!/bin/sh
# power_button_watchdog.sh: what it does with the events of the buttons. Its functions only, not its loop.
. "$(dirname "$0")/lib.sh"
new_card
load_functions "$SCRIPTS/power_button_watchdog.sh" handle_event

B_POWER=1_116
LAST_POWER_DOWN=0
log_message() { :; }
date() { echo date >> "$T/started"; echo "$NOW"; }
power_key_down() { echo down >> "$T/did"; }
power_key_up() { echo up >> "$T/did"; }

# events SECOND EVENT...: what comes of them
events() {
    NOW="$1"; shift
    : > "$T/did"
    for event in "$@"; do handle_event "$event"; done
}
did() { paste -sd ' ' "$T/did"; }

: > "$T/started"
events 100 "key 1_103 1" "key 1_103 0" "key 1_115 1" "" "key 1_1160 1"
check "other buttons: nothing" "" "$(did)"
check "other buttons: no program is started for them" "" "$(cat "$T/started")"

events 100 "key $B_POWER 1"
check "power pressed" down "$(did)"
events 103 "key $B_POWER 0"
check "power released" up "$(did)"
events 103 "key $B_POWER 1"
check "pressed again in the same second" "" "$(did)"
events 104 "key $B_POWER 1"
check "pressed again later" down "$(did)"

finish
