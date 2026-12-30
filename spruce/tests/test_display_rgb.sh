#!/bin/sh
# The Flip's colour gains: set-display.sh to drm_gamma.py, and what PyUI is told of them.
. "$(dirname "$0")/lib.sh"
new_card Flip tina-stock
mkdir -p "$SD/App/PyUI"
cp "$REPO/App/PyUI/set-display.sh" "$REPO/App/PyUI/spruce-device-env.sh" "$SD/App/PyUI/"
move_paths "$SD/App/PyUI/set-display.sh" "$SD/App/PyUI/spruce-device-env.sh"
gamma="$SCRIPTS/platform/utils/flip/drm_gamma.py"
check_status "drm_gamma.py is where Flip.sh looks" 0 test -f "$gamma"

# Stands in for the Flip's Python
python="$SD/spruce/flip/bin/python3"
mkdir -p "${python%/*}"
printf '#!/bin/sh\necho "$*" > "%s/python"\n' "$T" > "$python"
chmod +x "$python"
set_display() { sh "$SD/App/PyUI/set-display.sh" "$@"; }
check_status "rgb" 0 set_display rgb 128 108 77
check "drm_gamma.py's arguments" "$gamma 128 108 77" "$(cat "$T/python")"
check_status "too few" 2 set_display rgb 128 108
check_status "not a number" 2 set_display rgb 128 108 x
check_status "one level for the rest" 2 set_display hue 1 2
check_status "none" 2 set_display hue

# rgb_cmd PLATFORM FAMILY: RGB_CMD as PyUI's ENV_VAR device gets it
rgb_cmd() {
    set_platform "$1" "$2"
    # shellcheck disable=SC2016
    env MINI_MODEL=MIYOO_MINI_FLIP sh -c '. "$1/helperFunctions.sh"; . "$2"; echo "$RGB_CMD"' \
        sh "$SCRIPTS" "$SD/App/PyUI/spruce-device-env.sh" 2>/dev/null | tail -n 1
}
check "the Flip has it" "$SD/App/PyUI/set-display.sh rgb" "$(rgb_cmd Flip tina-stock)"
check "the Minis' colours are PyUI's to set" "" "$(rgb_cmd MiyooMini miyoomini)"
check "no gains on the Brick" "" "$(rgb_cmd Brick tina-stock)"

if command -v python3 >/dev/null 2>&1; then
    check "table: never black, and clipped at white" "0 0 0 65535 32768 12288 65535" "$(python3 -B - "$gamma" <<'EOF'
import runpy, sys
gamma = runpy.run_path(sys.argv[1])["DrmGamma"]()
lut = gamma.table((128, 64, 0), 1024)
print(*(getattr(lut[i], c) for i in (0, 1023) for c in ("red", "green", "blue")), gamma.table((255, 128, 128), 256)[200].red)
EOF
)"
else
    echo "SKIPPED: the gamma table (no python3)"
fi

finish
