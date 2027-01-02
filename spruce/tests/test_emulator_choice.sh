#!/bin/sh
# emu/lib/general_functions.sh and core_mappings.sh: which emulator, core and CPU mode a game gets.
. "$(dirname "$0")/lib.sh"
new_card
load_helpers
. "$SCRIPTS/emu/lib/general_functions.sh"
. "$SCRIPTS/emu/lib/core_mappings.sh"
log_message() { :; }

EMU_JSON_PATH="$T/emu.json"
GAME="Game (USA).zip"
EMU_NAME=TEST
PLATFORM_PARENT=

# core JSON: the core for the system, then for GAME
core() {
    echo "{\"menuOptions\":$1}" > "$EMU_JSON_PATH"
    CORE=unset; set_emu_core_from_emu_json; _system="$CORE"
    CORE=unset; get_core_override
    echo "$_system $CORE"
}
over() { printf '"overrides":{"%s":"%s"}' "$GAME" "$1"; }

PLATFORM=Brick PLATFORM_ARCHITECTURE=aarch64 RA_BUILD=
check "one Emulator option" "a a" "$(core '{"Emulator":{"selected":"a"}}')"
check "a game's own core" "a g" "$(core "{\"Emulator\":{\"selected\":\"a\",$(over g)}}")"
check "Emulator_<platform> first" "p g" \
    "$(core "{\"Emulator\":{\"selected\":\"a\"},\"Emulator_Brick\":{\"selected\":\"p\",$(over g)}}")"
check "the option listing this device" "d g" \
    "$(core "{\"Emulator\":{\"selected\":\"a\",\"devices\":[\"MIYOO_A30\"]},\"Emulator_X\":{\"selected\":\"d\",\"devices\":[\"TRIMUI_A133P\"],$(over g)}}")"
both='{"Emulator_32":{"selected":"b32","devices":["MIYOO_FLIP"]},"Emulator_64":{"selected":"b64","devices":["MIYOO_FLIP"]},"Emulator_Flip":{"selected":"p"}}'
PLATFORM=Flip
RA_BUILD=32-bit; check "32-bit RetroArch" "b32 b32" "$(core "$both")"
RA_BUILD=64-bit; check "64-bit RetroArch" "b64 b64" "$(core "$both")"
RA_BUILD=; check "no RetroArch choice" "p p" "$(core "$both")"
PLATFORM=BrickOakMOSS PLATFORM_PARENT=Brick
check "a variant uses its parent's" "p p" "$(core '{"Emulator":{"selected":"a"},"Emulator_Brick":{"selected":"p"}}')"
PLATFORM=A30 PLATFORM_PARENT='' PLATFORM_ARCHITECTURE=armhf
echo '{"menuOptions":{"Emulator_32":{"selected":"b32"},"Emulator_64":{"selected":"b64"}}}' > "$EMU_JSON_PATH"
set_emu_core_from_emu_json; check "32-bit device" b32 "$CORE"
PLATFORM=Brick PLATFORM_ARCHITECTURE=aarch64
set_emu_core_from_emu_json; check "64-bit device" b64 "$CORE"

# --- RetroArch build and CPU mode
printf '{"default_emulator":"d","menuOptions":{"raBuild":{"selected":"64-bit",%s},"Governor":{"selected":"Smart",%s}}}' \
    "$(over 32-bit)" "$(over Overclock)" > "$EMU_JSON_PATH"
DEVICE_HAS_32_BIT_RA=true
check "a game's RetroArch build" 32-bit "$(get_effective_ra_build)"
check "another game's" 64-bit "$(GAME=other; get_effective_ra_build)"
check "no choice on this device" "" "$(DEVICE_HAS_32_BIT_RA=; get_effective_ra_build)"
check "the system's CPU mode" Smart "$(get_cpu_mode_from_emu_json)"
MODE=Smart; get_mode_override; check "a game's CPU mode" Overclock "$MODE"
use_default_emulator; check "default emulator" d "$CORE"

unset LD_PRELOAD
: > "$T/fix.so"
VK_DISPLAY_PRELOAD="$T/fix.so"
check "Vulkan fix goes first" "$T/fix.so:other.so" "$(LD_PRELOAD=other.so; vk_display_preload)"
VK_DISPLAY_PRELOAD="$T/none.so"
check "Vulkan fix that isn't there" "" "$(vk_display_preload)"

# --- save folder of each core
check "core folder" "mGBA" "$(get_core_folder mgba_libretro.so)"
check "arqAVR core folder" "arqAVR" "$(get_core_folder arq_avr_libretro.so)"
check "arqVB core folder" "arqVB" "$(get_core_folder arq_vb_libretro.so)"
check "arqCMDR core folder" "arqCMDR" "$(get_core_folder arq_cmdr_libretro.so)"
check "arqDOS core folder" "arqDOS" "$(get_core_folder arq_dos_libretro.so)"
check "arqM68K core folder" "arqM68K" "$(get_core_folder arq_m68k_libretro.so)"
check "arqMSX core folder" "arqMSX" "$(get_core_folder arq_msx_libretro.so)"
check "arqPCE core folder" "arqPCE" "$(get_core_folder arq_pce_libretro.so)"
check "arqZ80 core folder" "arqZ80" "$(get_core_folder arq_z80_libretro.so)"
check "unknown core" UNKNOWN "$(get_core_folder nothing_libretro.so)"
PLATFORM_ARCHITECTURE=armhf; check "32-bit states" RACE-32 "$(get_core_folder race_libretro.so)"
PLATFORM_ARCHITECTURE=aarch64; check "64-bit states" RACE-64 "$(get_core_folder race_libretro.so)"

ra="$REPO/RetroArch/.retroarch"
jq -r '.menuOptions // {} | to_entries[] | select(.key | startswith("Emulator")) | .value.options[]?' \
    "$REPO"/Emu/*/config.json | sort -u > "$T/offered"
unmapped="$(while IFS= read -r core; do
    [ -e "$ra/cores/${core}_libretro.so" ] || [ -e "$ra/cores64/${core}_libretro.so" ] || continue
    [ "$(get_core_folder "${core}_libretro.so")" != UNKNOWN ] || echo "$core"
done < "$T/offered" | joined)"
# Without a name, changing to or from the core moves no saves
check "cores offered in Emu/*/config.json without a save folder" "" "$unmapped"

finish
