#!/bin/bash
# usage: pr-checks.sh <base> <head>

set -u

base=$1
head=$2
max_added_kb=20480
python=${PYTHON:-python3}
fail=0

err() {
	echo "::error file=$1::$2"
	fail=1
}

is_text() {
	git cat-file blob "$1" | grep -Iq ''
}

eol() {
	git cat-file blob "$1" | awk '/\r$/ {c++} END {if (!c) print "lf"; else if (c == NR) print "crlf"; else print "mixed"}'
}

check_sh() {
	local sha=$1 path=$2 out
	case "$(git cat-file blob "$sha" | head -n1)" in
		*bash*) out=$(git cat-file blob "$sha" | bash -n /dev/stdin 2>&1) ;;
		*) out=$(git cat-file blob "$sha" | busybox sh -n /dev/stdin 2>&1) ;;
	esac || err "$path" "$(echo "$out" | head -n1 | sed 's|^/dev/stdin: ||')"
}

check_py() {
	local out
	out=$(git cat-file blob "$1" | "$python" -c '
import sys
try:
    compile(sys.stdin.buffer.read(), sys.argv[1], "exec", dont_inherit=True)
except (SyntaxError, ValueError) as e:
    sys.exit("line %s: %s" % (getattr(e, "lineno", "?"), getattr(e, "msg", e)))
' "$2" 2>&1) || err "$2" "$out"
}

check_json() {
	local out
	out=$(git cat-file blob "$1" | "$python" -c '
import json, sys
try:
    json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
except ValueError as e:
    sys.exit(str(e))
' 2>&1) || err "$2" "invalid JSON: $out"
}

while IFS= read -r -d '' meta; do
	IFS= read -r -d '' path
	read -r oldmode newmode oldsha newsha status <<<"${meta#:}"
	case $status in
		D) continue ;;
		R* | C*) IFS= read -r -d '' path ;;
	esac
	case $newmode in
		100644 | 100755) ;;
		*) continue ;;
	esac

	case ${path##*/} in
		CLAUDE.md | AGENTS.md | .env | .DS_Store | Thumbs.db)
			err "$path" "this file should not be committed"
			;;
	esac

	if [ "$oldmode" = 100755 ] && [ "$newmode" = 100644 ]; then
		err "$path" "executable bit removed"
	fi

	if [ "$status" = A ]; then
		kb=$(($(git cat-file -s "$newsha") / 1024))
		if [ "$kb" -gt "$max_added_kb" ]; then
			err "$path" "new file is over $((max_added_kb / 1024)) MB"
		fi
	elif [ "$oldsha" != "$newsha" ] && is_text "$oldsha" && is_text "$newsha"; then
		old_eol=$(eol "$oldsha")
		new_eol=$(eol "$newsha")
		if [ "$old_eol" != mixed ] && [ "$old_eol" != "$new_eol" ]; then
			err "$path" "line endings changed from $old_eol to $new_eol"
		fi
	fi

	case $path in
		*/lib/python3*) ;;
		*.sh) check_sh "$newsha" "$path" ;;
		*.py) check_py "$newsha" "$path" ;;
		*.json) check_json "$newsha" "$path" ;;
	esac
done < <(git diff --raw -z --no-abbrev -M "$base" "$head")

exit $fail
