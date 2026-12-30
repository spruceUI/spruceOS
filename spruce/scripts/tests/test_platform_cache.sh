#!/bin/sh
# Runs helperFunctions.sh's device detection against fake device files: every script of a boot must
# get the same answer from the saved result (/tmp/spruce_platform) as from detecting it.
# Usage: sh spruce/scripts/tests/test_platform_cache.sh

helpers="$(cd "$(dirname "$0")/.." && pwd)/helperFunctions.sh"
root="$(mktemp -d)"
trap 'rm -rf "$root"' EXIT
failures=0

# The detection block alone, with every path it reads or writes moved under $root/dev
awk '/^PLATFORM_CACHE=/ { on = 1 } /^platform_config=/ { exit } on' "$helpers" |
    sed "s#/usr/magicx#$root/dev/magicx#g; s#/proc/cpuinfo#$root/dev/cpuinfo#g; s#/etc/os-release#$root/dev/os-release#g
         s#/etc/baseos-release#$root/dev/baseos-release#g; s#/sys/bus/sdio#$root/dev/sdio#g
         s#/proc/device-tree/model#$root/dev/model#g; s#/tmp/spruce_platform#$root/dev/cache#g" > "$root/detect.sh"
grep -q "$root/dev/cache" "$root/detect.sh" || { echo "FAIL: detection block not found"; exit 1; }

# What a script sees, and what its children inherit
detect() (
    unset PLATFORM PLATFORM_FAMILY BASEOS_TARGET SPRUCE_BASEOS
    sh -euc ". '$root/detect.sh'
        echo \"\$PLATFORM \$PLATFORM_FAMILY \${BASEOS_TARGET:-} \$(sh -c 'echo \$PLATFORM \$PLATFORM_FAMILY \$SPRUCE_BASEOS')\""
)

check() {
    [ "$2" = "$3" ] && return 0
    echo "FAIL: $1: expected '$2', got '$3'"
    failures=$((failures + 1))
}

new_device() {
    rm -rf "$root/dev"
    mkdir -p "$root/dev"
    echo "$1" > "$root/dev/cpuinfo"
}

# expect <yes|no: saved> <output>
expect() {
    check "$2, detected" "$2" "$(detect)"
    [ -f "$root/dev/cache" ] && saved=yes || saved=no
    check "$2, saved" "$1" "$saved"
    # With the device files gone, only the saved result can answer
    [ "$saved" = no ] || rm -rf "$root/dev/cpuinfo" "$root/dev/magicx" "$root/dev/os-release" "$root/dev/baseos-release"
    check "$2, again" "$2" "$(detect)"
}

for pair in sun8i:A30 TG5040:SmartPro TG3040:Brick TG5050:SmartProS TG4040:BrickPro 0xd05:Flip; do
    new_device "${pair%:*}"
    expect yes "${pair#*:} tina-stock  ${pair#*:} tina-stock"
done
new_device 0xd04; expect yes "Pixel2 twig  Pixel2 twig"
new_device SStar; expect yes "MiyooMini miyoomini  MiyooMini miyoomini"

new_device 0xd03; echo "BASEOS_TARGET=rg40xxv" > "$root/dev/baseos-release"
expect yes "AnbernicXX640480OneStick h700 rg40xxv AnbernicXX640480OneStick h700 1"

new_device 0xd03; mkdir "$root/dev/magicx"; echo v90s > "$root/dev/magicx/device"
expect yes "V90S oakmoss  V90S oakmoss"

new_device ""; echo 'HW_DEVICE="RK3562"' > "$root/dev/os-release"
expect yes "PocketAIS aisos  PocketAIS aisos"

darkmoss() {
    new_device "$1"
    printf 'OS_NAME="DARKMOSS"\nSPRUCE_PLATFORM="%s"\n' "$2" > "$root/dev/os-release"
}
darkmoss 0xd05 Miniloong; expect yes "Miniloong darkmoss  Miniloong darkmoss"
darkmoss 0xd04 A10Mini; echo "A10 Mini V4" > "$root/dev/model"
expect yes "A10MiniV4 darkmoss  A10MiniV4 darkmoss"

# An RGB20SX is an RGB30 until its WiFi chip shows up
darkmoss 0xd05 RGB30; expect no "RGB30 darkmoss  RGB30 darkmoss"
mkdir -p "$root/dev/sdio/devices/x"; echo "SDIO_ID=024C:D723" > "$root/dev/sdio/devices/x/uevent"
expect yes "RGB20SX darkmoss  RGB20SX darkmoss"

# The fallback for an unknown CPU is a guess
new_device unknown; expect no "MiyooMini miyoomini  MiyooMini miyoomini"

# A broken saved result is ignored and replaced
new_device TG3040; : > "$root/dev/cache"
expect yes "Brick tina-stock  Brick tina-stock"

[ "$failures" -eq 0 ] || { echo "$failures failure(s)"; exit 1; }
echo "OK"
