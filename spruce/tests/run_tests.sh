#!/bin/sh
# Runs every shell test here, all at once, and prints the output of the ones that fail, last.
# Needs jq and 7zr, and shellcheck for test_shell_syntax.
# Not part of a release: the release workflows leave spruce/tests out.
# Usage: sh spruce/tests/run_tests.sh [SHELL]    e.g. "busybox sh" or dash; default sh

shell="${1:-sh}"
tests="$(CDPATH="" cd -- "$(dirname "$0")" && pwd)"
for tool in jq 7zr; do
    command -v "$tool" >/dev/null || { echo "$tool is needed to run the tests"; exit 1; }
done
out="$(mktemp -d)" || exit 1
trap 'rm -rf "${out:?}"' EXIT

for test in "$tests"/test_*.sh; do
    name="$(basename "$test" .sh)"
    # shellcheck disable=SC2086 # "busybox sh" is two words
    ( $shell "$test" > "$out/$name.log" 2>&1; echo $? > "$out/$name.status" ) &
done
wait

failed=
count=0
for file in "$out"/*.log; do
    count=$((count + 1))
    name="$(basename "$file" .log)"
    if [ "$(cat "$out/$name.status" 2>/dev/null)" = 0 ]; then
        echo "ok    $name"
        grep '^SKIPPED' "$file" | sed 's/^/      /'
    else
        failed="$failed $name"
    fi
done
for name in $failed; do
    echo
    echo "FAIL  $name"
    sed 's/^/      /' "$out/$name.log"
    grep -q '^FAIL' "$out/$name.log" || echo "      it stopped with exit status $(cat "$out/$name.status") before a check failed"
done
[ -z "$failed" ] || echo
# shellcheck disable=SC2086 # a list of names
set -- $failed
echo "$((count - $#)) of $count test files passed ($shell)${failed:+. Failed:$failed}"
[ "$#" -eq 0 ]
