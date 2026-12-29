#!/bin/sh
# The one way for shell code to change a JSON file on the card. Never `jq ... > tmp && mv`.
#
#   json_update FILE [jq options] FILTER   change a file in place
#       json_update "$SYSTEM_JSON" --arg v "$level" '.vol = ($v | tonumber)'
#   ... | json_write FILE                  create or replace a file with stdin
#   json_valid FILE                        is it exactly one JSON object or array?
#   json_recover FILE                      put the last good copy back if FILE is damaged
#   json_lock FILE / json_unlock FILE      for a writer that can't use the above
#
# All return non-zero, with FILE untouched, when they fail. Reading needs none of this: a file
# is only ever replaced whole, so `jq FILTER FILE` sees the old version or the new one.
#
# What json_update and json_write guard against:
# - Two writers at once: one lock per file, held from the read to the replace. A holder that
#   was killed is detected and its lock taken over.
# - Writers that don't take the lock (PyUI, sed -i): if the file changed since it was read,
#   the change is redone on the new contents. This only narrows the race, it can't close it.
# - Power off: the new contents are flushed to the card, then renamed over the old, then the
#   rename is flushed. The temp file is beside FILE since a rename is atomic only within one
#   filesystem; mktemp's /tmp is another one.
# - A full or failing card, or a bad filter: the result must read back as one JSON object or
#   array before it replaces anything.
# - A file damaged anyway: FILE.lastgood is the version before the last change. A damaged file is
#   kept as FILE.corrupt and the change applied to FILE.lastgood. Not .bak: PyUI moves damaged
#   configs there. Not *.json: globs such as the bug report's would pick up its passwords.
#
# Needs only jq and busybox, and can be sourced without helperFunctions.sh. Don't read from a
# command that itself updates FILE when piping into json_write: it would wait for its own lock.

JSON_LOCK_DIR="${JSON_LOCK_DIR:-/tmp}"      # must be a tmpfs, so no lock outlives a reboot
JSON_LOCK_TIMEOUT="${JSON_LOCK_TIMEOUT:-10}" # seconds

_json_log() {
    if command -v log_message >/dev/null 2>&1; then
        log_message "json: $1"
    else
        echo "json: $1" >&2
    fi
}

# Sets _json_id to "pid.starttime" of process $1, or fails if it is gone. The start time tells a
# reused pid apart. "self" is the calling shell even in a ( ... ) & subshell, where $$ is still
# the parent; for that this must not be called in a $( ).
_json_proc_id() {
    local IFS=' ' _pid _stat=""
    _json_id=""
    { read -r _stat < "/proc/$1/stat"; } 2>/dev/null
    [ -n "$_stat" ] || return 1
    _pid="${_stat%% *}"
    # shellcheck disable=SC2086 # split on purpose
    set -- ${_stat##*) }    # the name before the ")" can hold spaces
    case "$1" in Z|X) return 1 ;; esac
    _json_id="$_pid.${20}"
}

_json_owner_alive() {
    _json_proc_id "${1%%.*}" && [ "$_json_id" = "$1" ]
}

# Sets _json_real to $1 with symlinks resolved, so that every name of a file gets the same lock
# and a symlink isn't replaced by a plain file, and _json_lockfile to its lock.
_json_resolve() {
    local IFS='/' _dir _part
    _json_real="$(readlink -f "$1" 2>/dev/null)"
    if [ -z "$_json_real" ]; then
        # not there yet, on a busybox whose readlink wants the file to exist
        case "$1" in */*) _dir="${1%/*}" ;; *) _dir=. ;; esac
        _dir="$(readlink -f "${_dir:-/}" 2>/dev/null)"
        [ -n "$_dir" ] || return 1
        _json_real="${_dir%/}/${1##*/}"
    fi
    set -f
    _json_lockfile="$JSON_LOCK_DIR/json"
    for _part in $_json_real; do
        [ -n "$_part" ] && _json_lockfile="${_json_lockfile}_$_part"
    done
    set +f
    _json_lockfile="$_json_lockfile.lock"
}

# The lock is a symlink whose target names the owner: creating one is atomic, and it is never
# seen without its owner. No flock: not every firmware's busybox has it.
json_lock() {
    local _me _owner _now _deadline=""
    _json_resolve "$1" || { _json_log "no folder for $1"; return 1; }
    _json_proc_id self || { _json_log "can't read /proc/self/stat"; return 1; }
    _me="$_json_id"
    until ln -s "$_me" "$_json_lockfile" 2>/dev/null; do
        _owner="$(readlink "$_json_lockfile" 2>/dev/null)"
        if [ -n "$_owner" ] && ! _json_owner_alive "$_owner"; then
            _json_break_lock "$_me" "$_owner" && continue
        fi
        read -r _now _ < /proc/uptime
        _now="${_now%.*}"
        [ -n "$_deadline" ] || _deadline=$((_now + JSON_LOCK_TIMEOUT))
        if [ "$_now" -ge "$_deadline" ]; then
            _json_log "gave up waiting for $1, locked by ${_owner:-nobody}"
            return 1
        fi
        sleep 0.1 2>/dev/null || sleep 1
    done
    return 0
}

json_unlock() {
    _json_resolve "$1" && rm -f "$_json_lockfile"
}

# $1: this process; $2: the dead owner. Removing the lock is itself locked: of two waiters that
# both saw the dead owner, the slower would otherwise remove the faster one's new lock.
_json_break_lock() {
    local _breaker _broke=1
    if ! ln -s "$1" "$_json_lockfile.break" 2>/dev/null; then
        _breaker="$(readlink "$_json_lockfile.break" 2>/dev/null)"
        [ -n "$_breaker" ] && ! _json_owner_alive "$_breaker" && rm -f "$_json_lockfile.break"
        return 1
    fi
    [ "$(readlink "$_json_lockfile" 2>/dev/null)" = "$2" ] && rm -f "$_json_lockfile" && _broke=0
    rm -f "$_json_lockfile.break"
    return "$_broke"
}

# jq calls an empty file valid, hence the count.
json_valid() {
    [ -s "$1" ] && jq -es 'length == 1 and (.[0] | type == "object" or type == "array")' "$1" >/dev/null 2>&1
}

# Flushes one file to the card. busybox's sync may only know how to flush everything.
_json_flush() {
    dd if=/dev/null of="$1" conv=notrunc,fsync 2>/dev/null || sync
}

_json_same() {
    if command -v cmp >/dev/null 2>&1; then
        cmp -s "$1" "$2"
    else
        [ "$(cat "$1")" = "$(cat "$2")" ]
    fi
}

_json_copy() {
    cp -p "$1" "$2" 2>/dev/null || cp "$1" "$2"     # -p: keep the mode where there is one
}

# Below here the lock is held and $1 is a resolved path, so FILE.new and FILE.lastgood.new can
# have fixed names: one left by a power cut is overwritten by the next change.

_json_drop_temps() {
    rm -f "$1.new" "$1.lastgood.new"
}

# FILE.new, already checked, becomes FILE, and FILE.lastgood.new, when there is one, FILE.lastgood.
_json_commit() {
    _json_flush "$1.new" || return 1
    [ ! -f "$1.lastgood.new" ] || mv -f "$1.lastgood.new" "$1.lastgood"
    mv -f "$1.new" "$1" || return 1
    _json_flush "$1"
    return 0
}

_json_restore() {
    if ! json_valid "$1.lastgood"; then
        _json_log "$1 is damaged and has no good copy"
        return 1
    fi
    _json_copy "$1" "$1.corrupt"
    rm -f "$1.lastgood.new"
    _json_copy "$1.lastgood" "$1.new" && _json_commit "$1" || return 1
    _json_log "$1 was damaged: restored its last good copy, the damaged one is $1.corrupt"
}

_json_update_locked() {
    local _file="$1" _try=0
    shift
    while [ "$_try" -lt 5 ]; do
        _try=$((_try + 1))
        _json_copy "$_file" "$_file.lastgood.new" && _json_copy "$_file.lastgood.new" "$_file.new" || return 1

        if ! jq "$@" "$_file.lastgood.new" > "$_file.new" || ! json_valid "$_file.new"; then
            json_valid "$_file.lastgood.new" && return 1    # the file is fine, the filter or the card isn't
            # Maybe only half written so far, by something that writes in place.
            sleep 1
            _json_same "$_file" "$_file.lastgood.new" || continue
            _json_restore "$_file" || return 1
            continue
        fi

        if _json_same "$_file.new" "$_file.lastgood.new"; then
            [ -f "$_file.lastgood" ] || mv -f "$_file.lastgood.new" "$_file.lastgood"
            return 0
        fi

        # Flushed before the last look at the file, so that little time passes after it.
        _json_flush "$_file.new" || return 1
        _json_same "$_file" "$_file.lastgood.new" || continue
        _json_commit "$_file"
        return
    done
    _json_log "$_file kept changing"
    return 1
}

json_update() {
    local _target _rc=0
    [ -f "$1" ] || { _json_log "can't update $1: no such file"; return 1; }
    json_lock "$1" || return 1
    _target="$_json_real"
    shift
    _json_update_locked "$_target" "$@" || _rc=1
    _json_drop_temps "$_target"
    json_unlock "$_target"
    [ "$_rc" = 0 ] || _json_log "failed to update $_target"
    return "$_rc"
}

json_write() {
    local _target _rc=1
    json_lock "$1" || return 1
    _target="$_json_real"
    _json_drop_temps "$_target"
    if cat > "$_target.new" && json_valid "$_target.new"; then
        json_valid "$_target" && _json_copy "$_target" "$_target.lastgood.new"
        _json_commit "$_target" && _rc=0
    fi
    _json_drop_temps "$_target"
    json_unlock "$_target"
    [ "$_rc" = 0 ] || _json_log "failed to write $_target"
    return "$_rc"
}

# A missing file is left missing: deleting a config is how it is reset.
json_recover() {
    local _target _rc=0
    [ -f "$1" ] || return 0
    json_valid "$1" && return 0
    json_lock "$1" || return 1
    _target="$_json_real"
    json_valid "$_target" || _json_restore "$_target" || _rc=1
    _json_drop_temps "$_target"
    json_unlock "$_target"
    return "$_rc"
}
