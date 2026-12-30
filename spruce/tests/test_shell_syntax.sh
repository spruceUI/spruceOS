#!/bin/sh
# No bash-only syntax in the scripts that sh runs. On a device sh is busybox, or dash on some, and there
# such a line fails or, worse, does something else.
. "$(dirname "$0")/lib.sh"
command -v shellcheck >/dev/null || { echo "SKIPPED: shellcheck isn't installed"; exit 0; }

cd "$REPO" || exit 1
find App Emu miyoo miyoo355 spruce trimui .tmp_update -name '*.sh' -type f ! -path '*/tests/*' ! -path '*/python*' > "$T/all"
while IFS= read -r file; do
    line=; IFS= read -r line < "$file" 2>/dev/null
    case "$line" in *bash*) ;; "#!"*sh*) echo "$file" ;; esac
done < "$T/all" > "$T/scripts"
[ "$(wc -l < "$T/scripts")" -gt 200 ] || check "scripts found" "over 200" "$(wc -l < "$T/scripts")"

# Left out, as busybox and dash both have them: local, echo -n, test -ef and -nt, ulimit -c.
# Known: files that already have some. Fix one and take it off the list.
tr '\n' '\0' < "$T/scripts" | xargs -0 -n 40 -P 4 shellcheck -s sh -f gcc 2>/dev/null |
    grep -E '\[SC30[0-9][0-9]\]$' | grep -vE '\[SC30(13|37|43|45)\]$' |
    grep -vE '^(spruce/scripts/platform/twig/leds_manager|miyoo355/app/my355/init|miyoo355/app/my355/payload/runmiyoo)\.sh:' > "$T/found"
check "bash-only syntax" "" "$(cat "$T/found")"

finish
