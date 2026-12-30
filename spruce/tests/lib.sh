# Shared by the tests that run spruce's own scripts; source it first. Not a test itself.
# shellcheck shell=sh
#
# new_card copies spruce/scripts to a scratch card and points the absolute paths in the copy
# (/mnt/SDCARD, /tmp, /sys, /etc, serial ports) at $T, so the tests leave this machine alone.
# Replace commands by defining functions after sourcing a script, not through PATH: some busybox
# builds run their own applet before looking there.

REPO="$(CDPATH="" cd -- "$(dirname "$0")/../.." && pwd)"
T="$(mktemp -d "${TEST_ROOT:-/tmp}/spruce-test.XXXXXX")" || exit 1
trap 'rm -rf "${T:?}"' EXIT
SD="$T/SDCARD"
SCRIPTS="$SD/spruce/scripts"
SPRUCE_CONFIG_JSON="$SD/Saves/spruce/spruce-config.json"
export JSON_LOCK_DIR="$T/tmp" TMPDIR="$T/tmp"
_t_failures=0

# move_paths FILE...: the sed that does it
move_paths() {
    sed -i -e "s#\(^\|[^A-Za-z0-9_.}]\)/\(tmp\|sys\|etc\)\([^A-Za-z0-9_.-]\|\$\)#\1$T/\2\3#g" \
        -e "s#/dev/ttyS#$T/dev/ttyS#g" -e "s#/mnt/SDCARD#$SD#g" "$@"
}

# new_card [PLATFORM FAMILY]
new_card() {
    mkdir -p "$SD/spruce/flags" "$SD/Saves/spruce" "$T/tmp" "$T/sys" "$T/etc" "$T/dev"
    cp -r "$REPO/spruce/scripts" "$SD/spruce/"
    # shellcheck disable=SC2046 # no spaces in these names
    move_paths $(find "$SCRIPTS" -type f \( -name '*.sh' -o -name '*.cfg' \))
    # Take out what needs a device: waits, disk flushes and PyUI
    cat >> "$SCRIPTS/helperFunctions.sh" <<EOF
SYSTEM_JSON="$T/system.json"
sleep() { :; }
sync() { :; }
start_pyui_message_writer() { :; }
stop_pyui_message_writer() { :; }
display_message() { printf '%s\\n' "\$1" >> "$T/messages"; }
EOF
    echo '{}' > "$SPRUCE_CONFIG_JSON"
    set_platform "${1:-Brick}" "${2:-tina-stock}"
}

# What helperFunctions.sh finds when it is sourced next
set_platform() { echo "$1 $2 " > "$T/tmp/spruce_platform"; }

load_helpers() { . "$SCRIPTS/helperFunctions.sh"; }

# load_functions FILE NAME...: only these functions of a script that does things when sourced
load_functions() {
    _t_file="$1"; shift
    for _t_name in "$@"; do sed -n "/^$_t_name() *{/,/^}/p" "$_t_file"; done > "$T/functions.sh"
    . "$T/functions.sh"
    for _t_name in "$@"; do command -v "$_t_name" >/dev/null || check "$_t_name" "in $_t_file" "not found"; done
}

# check LABEL EXPECTED ACTUAL
check() {
    [ "$2" = "$3" ] && return 0
    printf "FAIL: %s: expected '%s', got '%s'\n" "$1" "$2" "$3"
    _t_failures=$((_t_failures + 1))
}

# check_status LABEL EXPECTED_STATUS COMMAND...
check_status() {
    _t_label="$1"; _t_want="$2"; shift 2
    "$@" >/dev/null 2>&1
    check "$_t_label (status)" "$_t_want" "$?"
}

# The lines of stdin on one line, for comparing lists
joined() { tr '\n' ' ' | sed 's/ *$//'; }

finish() {
    [ "$_t_failures" -eq 0 ] || { echo "$_t_failures failure(s)"; exit 1; }
    echo "PASS"
}
