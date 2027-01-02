#!/bin/sh
# usage: default_cores.sh [spruceOS checkout [family/PLATFORM...]]
# Prints the core each system starts with on each platform (all of them by default), tab separated, in any order:
#   PLATFORM  Emu folder  label  core, or "-" when the system isn't offered on that platform
# The answers come from the launcher's own functions in that checkout, run as the shell tests run them. Needs jq.

card="$(CDPATH="" cd -- "${1:-$(dirname "$0")/../..}" && pwd)" || exit 1
if [ $# -lt 2 ]; then
    for cfg in "$card"/spruce/scripts/platform/*/*.cfg; do
        platform="$(basename "$(dirname "$cfg")")/$(basename "$cfg" .cfg)"
        # Not platforms, as in spruce/tests/test_platforms.sh
        case "$platform" in */*Common|*/MIYOO_MINI*|baseos-my355/*) ;; *) echo "$platform" ;; esac
    done | xargs -n 4 -P "$(nproc)" sh "$0" "$card"
    exit
fi
shift

. "$(dirname "$0")/../../spruce/tests/lib.sh"
REPO="$card"
new_card

for platform in "$@"; do
    set_platform "${platform#*/}" "${platform%/*}"
    (
        load_helpers > /dev/null
        # Releases up to 4.7.0 don't read what set_platform writes
        # shellcheck disable=SC2153 # set by load_helpers
        [ "$PLATFORM" = "${platform#*/}" ] || { echo "$platform was taken for $PLATFORM" >&2; exit 1; }
        . "$SCRIPTS/emu/lib/general_functions.sh"
        # shellcheck disable=SC2317 # called by general_functions.sh
        log_message() { :; }
        # shellcheck disable=SC2046 # one name per word
        names="$(printf '%s\n' $(device_names) | jq -R . | jq -sc .)"

        for EMU_JSON_PATH in "$REPO"/Emu/*/config.json; do
            EMU_NAME="$(basename "$(dirname "$EMU_JSON_PATH")")"
            [ "$EMU_NAME" != "-CUSTOM-SYSTEM-" ] || continue
            # As in standard_launch.sh, for a game with no choice of its own
            GAME=
            CORE=
            RA_BUILD="$(get_effective_ra_build)"
            set_emu_core_from_emu_json
            if [ -z "$CORE" ] || [ "$CORE" = null ]; then use_default_emulator; fi
            get_core_override
            jq -r --argjson names "$names" --arg p "$PLATFORM" --arg emu "$EMU_NAME" --arg core "$CORE" '
                (.devices // []) as $d
                | [$p, $emu, .label, if $d == [] or ($d - $names) != $d then $core else "-" end]
                | @tsv' "$EMU_JSON_PATH" || exit 1
        done
    ) || exit 1
done
