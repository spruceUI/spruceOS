#!/bin/sh
# Every platform in spruce/scripts/platform: its scripts load cleanly, and App/PyUI/launch.sh starts
# PyUI with a -device that device_names knows. When they disagree, the emulator picked in the UI
# isn't the one launched.
. "$(dirname "$0")/lib.sh"
new_card

mkdir -p "$SD/App/PyUI" "$T/bin"
cp "$REPO/App/PyUI/launch.sh" "$REPO/App/PyUI/spruce-device-env.sh" "$SD/App/PyUI/"
move_paths "$SD/App/PyUI/launch.sh" "$SD/App/PyUI/spruce-device-env.sh"
sed -i "s#/usr/bin/MainUI#$T/bin/MainUI#g" "$SD/App/PyUI/launch.sh"
# Stands in for the Python that runs PyUI
for main_ui in "$SD/spruce/bin/python/bin/MainUI" "$SD/spruce/flip/bin/MainUI" "$T/bin/MainUI"; do
    mkdir -p "${main_ui%/*}"
    cat > "$main_ui" <<EOF
#!/bin/sh
while [ \$# -gt 0 ]; do [ "\$1" != -device ] || echo "\$2" > "$T/device"; shift; done
EOF
    chmod +x "$main_ui"
done

count=0
for cfg in "$SCRIPTS"/platform/*/*.cfg; do
    platform="$(basename "$cfg" .cfg)"
    family="$(basename "$(dirname "$cfg")")"
    # Not platforms: shared code, the Mini's models, and the Flip on another base
    case "$family/$platform" in */*Common|*/MIYOO_MINI*|baseos-my355/*) continue ;; esac
    count=$((count + 1))
    set_platform "$platform" "$family"

    # shellcheck disable=SC2016
    names="$(sh -c '. "$1/helperFunctions.sh"; [ "$PLATFORM" = MiyooMini ] && MINI_MODEL=MIYOO_MINI_FLIP; device_names' \
        sh "$SCRIPTS" 2>"$T/stderr" | joined)"
    check "$platform: loads without errors" "" "$(cat "$T/stderr")"
    [ -n "$names" ] || check "$platform: device_names" "a name" ""

    : > "$T/device"
    MINI_MODEL=MIYOO_MINI_FLIP sh "$SD/App/PyUI/launch.sh" >/dev/null 2>&1
    device="$(cat "$T/device")"
    case " $names ENV_VAR " in
        *" ${device:-none} "*) ;;
        *) check "$platform: launch.sh's -device" "one of: $names" "$device" ;;
    esac
done
[ "$count" -ge 30 ] || check "platforms found" "30 or more" "$count"

finish
