#!/bin/sh
# Runs under the calling shell: try it with busybox ash and dash.
# shellcheck disable=SC2030,SC2031 # subshells are the other writers

script_dir="$(CDPATH="" cd -- "$(dirname "$0")/../scripts" && pwd)"
test_dir="$(mktemp -d "${TEST_ROOT:-/tmp}/spruce-json.XXXXXX")" || exit 1
trap 'rm -rf "$test_dir" "$JSON_LOCK_DIR"' EXIT
export JSON_LOCK_DIR="$test_dir/locks"
mkdir "$JSON_LOCK_DIR"
# A card can't hold symlinks: locks stay on a real tmpfs when TEST_ROOT is one.
ln -s x "$JSON_LOCK_DIR/probe" 2>/dev/null || JSON_LOCK_DIR="$(mktemp -d /tmp/spruce-json-locks.XXXXXX)"
rm -f "$JSON_LOCK_DIR/probe"

log="$test_dir/log"
log_message() { echo "$1" >>"$log"; }
. "$script_dir/jsonFunctions.sh"

f="$test_dir/a dir/config.json"
mkdir "$test_dir/a dir"

check() {
    [ "$3" = "$2" ] || { echo "FAIL: $1: expected '$2', got '$3'"; cat "$log" 2>/dev/null; exit 1; }
}
no_leftovers() {
    check "$1: temp files" "" "$(ls "$test_dir/a dir" | grep '\.new$')"
    check "$1: locks" "" "$(ls "$JSON_LOCK_DIR")"
}
reset_file() { rm -f "$f".*; echo '{"n":0}' >"$f"; : >"$log"; }

# --- the basics
reset_file
json_update "$f" --arg v "a \"b\" \$c" '.s = $v'
check "update" 'a "b" $c' "$(jq -r .s "$f")"
check "previous version kept" '{"n":0}' "$(cat "$f.lastgood")"
json_update "$f" '.key = $value' --arg value x
check "options after the filter" x "$(jq -r .key "$f")"
json_update "$test_dir/none.json" . && check "missing file" fail ok
no_leftovers "basics"

# --- a bad result never replaces the file
for filter in 'empty' '.n' '1,2' 'nonsense(' '.n / 0'; do
    reset_file
    json_update "$f" "$filter" 2>/dev/null && check "filter $filter" fail ok
    check "filter $filter" '{"n":0}' "$(cat "$f")"
    no_leftovers "filter $filter"
done

# --- no change, no write
reset_file
json_update "$f" --arg v 1 '.a = $v'
before="$(ls -i "$f")"
json_update "$f" --arg v 1 '.a = $v'
check "unchanged file isn't rewritten" "$before" "$(ls -i "$f")"

# --- json_write
reset_file
echo '{"w":1}' | json_write "$f"
check "write" 1 "$(jq .w "$f")"
check "write keeps the previous version" '{"n":0}' "$(cat "$f.lastgood")"
printf '{"w":' | json_write "$f" && check "write half a file" fail ok
: | json_write "$f" && check "write nothing" fail ok
check "bad write leaves the file" 1 "$(jq .w "$f")"
echo '[]' | json_write "$test_dir/a dir/new one.json"
check "write a new file" '[]' "$(cat "$test_dir/a dir/new one.json")"
no_leftovers "write"

# --- many writers lose nothing
reset_file
JSON_LOCK_TIMEOUT=120
i=0
while [ "$i" -lt 8 ]; do
    i=$((i + 1))
    ( j=0; while [ "$j" -lt 10 ]; do j=$((j + 1)); json_update "$f" '.n += 1'; done ) &
done
bad=0
while [ "$(jobs -p | wc -l)" -gt 0 ] && [ "$(jq .n "$f" || echo x)" != 80 ] && [ "$bad" -lt 600 ]; do
    json_valid "$f" || check "a reader saw a partial file" fail ok
    bad=$((bad + 1))
    sleep 0.1
done
wait
check "80 increments by 8 writers" 80 "$(jq .n "$f")"
no_leftovers "many writers"

# --- a killed holder's lock is taken over, also by several waiters at once
reset_file
sh -c '. "$1"; json_lock "$2"; kill -9 $$' sh "$script_dir/jsonFunctions.sh" "$f" 2>/dev/null
check "killed holder left its lock" 1 "$(ls "$JSON_LOCK_DIR" | wc -l | tr -d ' ')"
i=0
while [ "$i" -lt 6 ]; do i=$((i + 1)); json_update "$f" '.n += 1' & done
wait
check "dead lock taken over" 6 "$(jq .n "$f")"
no_leftovers "dead lock"

# --- a pid that now belongs to another process is not the owner
_json_resolve "$f"
ln -s "1.999999999" "$_json_lockfile"
JSON_LOCK_TIMEOUT=2
json_update "$f" '.n = 50'
check "reused pid" 50 "$(jq .n "$f")"

# --- a live holder is waited for, then given up on; the ( ) & outlives nothing here, but its
# lock must name it and not the parent shell
( json_lock "$f"; sleep 5; json_unlock "$f" ) &
sleep 1
json_update "$f" '.n = 51' && check "live lock" fail ok
check "live lock respected" 50 "$(jq .n "$f")"
JSON_LOCK_TIMEOUT=20
json_update "$f" '.n = 52'
check "waited for the lock" 52 "$(jq .n "$f")"
wait
no_leftovers "live lock"

# --- a writer that ignores the lock (PyUI) isn't overwritten: change the file during the filter
reset_file
jq() {
    if [ ! -f "$test_dir/raced" ] && [ "$1" = .mine=1 ]; then
        : >"$test_dir/raced"
        command jq '.theirs = 1' "$f" >"$f.other" && mv "$f.other" "$f"
    fi
    command jq "$@"
}
json_update "$f" .mine=1
unset -f jq
check "both changes kept" '1 1' "$(jq -r '"\(.mine) \(.theirs)"' "$f")"
no_leftovers "other writer"

# --- damage
for damage in '' '{"n":' '{"n":1}}'; do
    reset_file
    json_update "$f" '.a = 1'
    json_update "$f" '.b = 1'
    printf '%s' "$damage" >"$f"
    json_update "$f" '.c = 1' 2>/dev/null
    check "damage '$damage': last good copy plus the change" '{"n":0,"a":1,"c":1}' "$(jq -c . "$f")"
    check "damage '$damage': kept" "$damage" "$(cat "$f.corrupt")"
    printf '%s' "$damage" >"$f"
    json_recover "$f"
    check "damage '$damage': recover" '{"n":0,"a":1}' "$(jq -c . "$f")"
    no_leftovers "damage '$damage'"
done
reset_file
echo '{' >"$f"
json_recover "$f" && check "recover without a good copy" fail ok
json_update "$f" '.a = 1' 2>/dev/null && check "update without a good copy" fail ok
check "nothing to recover from: file left" '{' "$(cat "$f")"
json_recover "$test_dir/none.json"
check "recover a missing file" "" "$(ls "$test_dir" | grep none)"
no_leftovers "recover"

# --- a file another writer is halfway through isn't damage
reset_file
json_update "$f" '.a = 1'
printf '{"n":' >"$f"
( sleep 0.5; echo '{"n":7}' >"$f" ) &
json_update "$f" '.c = 1' 2>/dev/null
wait
check "waits for a slow writer" '{"n":7,"c":1}' "$(jq -c . "$f")"
check "slow writer: not taken for damage" "" "$(ls "$test_dir/a dir" | grep corrupt)"

# --- one lock however the file is named, and a symlink stays one
if ln -s "$f" "$test_dir/link.json" 2>/dev/null; then
    reset_file
    _json_resolve "$test_dir/a dir/../link.json"
    one="$_json_lockfile"
    _json_resolve "$f"
    check "same lock" "$_json_lockfile" "$one"
    json_update "$test_dir/link.json" '.n = 3'
    check "through a symlink" 3 "$(jq .n "$f")"
    check "symlink kept" "$f" "$(readlink "$test_dir/link.json")"
fi

echo "PASS: jsonFunctions"
