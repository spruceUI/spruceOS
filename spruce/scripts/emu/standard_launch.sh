#!/bin/sh
# One Emu launch.sh to rule them all!
# This script is Ry's baby, please treat her well -Sun
# Ry 2024-09-24

##### DEFINE BASE VARIABLES #####

. /mnt/SDCARD/spruce/scripts/helperFunctions.sh

log_message "-----Launching Emulator-----"
log_message "trying: $0 $@"

. /mnt/SDCARD/spruce/scripts/emu/lib/general_functions.sh

export LOG_DIR=/mnt/SDCARD/Saves/spruce
VERBOSE_SETTING="$(get_config_value '.menuOptions."Emulator Settings".verboseLogging.selected' "False")"
if [ "$VERBOSE_SETTING" = "True" ]; then
	export VERBOSE_EMU=1
else
	export VERBOSE_EMU=0
fi
emu_name=${0#*/Emu/}   # remove prefix up to /Emu/
emu_name=${emu_name%%/*}  # keep only up to next /
export EMU_NAME="$emu_name"
export EMU_DIR="/mnt/SDCARD/Emu/${EMU_NAME}"
export EMU_JSON_PATH="${EMU_DIR}/config.json"
export GAME="$(basename "$1")"
export MODE="$(get_cpu_mode_from_emu_json)"
log_message "EMU_NAME is $EMU_NAME, EMU_DIR is $EMU_DIR, GAME is $GAME, MODE is $MODE"
ROM_FILE="$(echo "$1" | sed 's|/media/SDCARD0/|/mnt/SDCARD/|g')"
export PYUI_ROM_PATH="$ROM_FILE"
export ROM_FILE="$(readlink -f "$ROM_FILE")"

. /mnt/SDCARD/spruce/scripts/emu/lib/led_functions.sh
. /mnt/SDCARD/spruce/scripts/emu/lib/network_functions.sh
. /mnt/SDCARD/spruce/scripts/emu/lib/ra_functions.sh
. /mnt/SDCARD/spruce/scripts/boot/pyui_prestart.sh

 ########################
##### MAIN EXECUTION #####
 ########################

export RA_BUILD="$(get_effective_ra_build)"
set_emu_core_from_emu_json
if [ -z "$CORE" ] || [ "$CORE" = "null" ]; then	use_default_emulator ; fi
get_core_override
get_mode_override
# B on the WiFi wait screen goes back to the menu, so this comes before anything is set up for the game
handle_network_services
if [ $? -eq 2 ]; then
	log_message "-----Launch cancelled on the WiFi wait screen-----"
	exit 0
fi
set_cpu_mode
led_effect &
flag_add 'emulator_launched' --tmp


case $EMU_NAME in
		
	"3DS")
		/mnt/SDCARD/spruce/scripts/enable_zram.sh 1 # ensure 1 GB if possible
		set_rotation_for_miniloong_vulkan
		run_retroarch
		reset_rotation_for_miniloong_vulkan
		/mnt/SDCARD/spruce/scripts/enable_zram.sh & # revert to default size
		;;
	"A30PORTS")
		. /mnt/SDCARD/spruce/scripts/emu/lib/ports_functions.sh
		run_A30_port
		;;

	"ARCADE")
		if [ "$CORE" = "advmame-standalone" ]; then
			. /mnt/SDCARD/spruce/scripts/emu/lib/advmame_functions.sh
			run_advmame
		else
			run_retroarch
		fi
		;;
		
	"COCO")			
		if [ "$CORE" = "librexroar" ]; then
			run_retroarch
		else
			. /mnt/SDCARD/spruce/scripts/emu/lib/xroar_functions.sh
			run_xroar
		fi
		;;
		
	"DC"|"NAOMI"|"ATOMISWAVE")
		case "$CORE" in
			Flycast-standalone|Flycast2024-standalone)
				. /mnt/SDCARD/spruce/scripts/emu/lib/flycast_functions.sh
				run_flycast_standalone
				;;
			Flycast-libretro)      export CORE="flycast";     run_retroarch ;;
			Flycast2021-libretro)  export CORE="flycast2021"; run_retroarch ;;
			Flycast2024-libretro)  export CORE="flycast2024"; run_retroarch ;;
			*)                     run_retroarch ;;
		esac
		;;

	"GB"*)
		if [ "$DISPLAY_ASPECT_RATIO" = "4:3" ]; then
			APPLY_PO="$(get_config_value '.menuOptions."Emulator Settings".perfectOverlays.selected' "False")"
		else
			APPLY_PO="False"
		fi
		/mnt/SDCARD/spruce/scripts/applySetting/PerfectOverlays/applyPerfectOs.sh "$APPLY_PO"
		run_retroarch
		;;

	"MEDIA")
		if [ "$CORE" = "gvu" ] || [ "$OPEN_GVU_BROWSER" = "true" ]; then
			. /mnt/SDCARD/spruce/scripts/emu/lib/media_functions.sh
			run_gvu
		elif [ "$CORE" = "ffplay" ]; then
			. /mnt/SDCARD/spruce/scripts/emu/lib/media_functions.sh
			run_ffplay
		elif [ "$CORE" = "mpv" ]; then
			. /mnt/SDCARD/spruce/scripts/emu/lib/media_functions.sh
			run_mpv
		else
			run_retroarch
		fi
		;;

	"NDS"|"NDSI")
		if [ "$CORE" = "pokedaisy_ds" ] || [ "$CORE" = "arq_nds" ]; then
			run_retroarch
			
		elif [ "$CORE" = "DSperate-Tate" ]; then
			. /mnt/SDCARD/spruce/scripts/emu/lib/dsperate_functions.sh
			run_dsperate --tate

		elif [ "$CORE" = "DSperate" ] || [ "$GAME" = "BootMenu.nds" ] || [ "$GAME" = "BootMenuDSi.nds" ]; then
			. /mnt/SDCARD/spruce/scripts/emu/lib/dsperate_functions.sh
			run_dsperate

		elif [ "$EMU_NAME" = "NDSI" ]; then
			log_message "Unsupported core '$CORE' for NDSI; falling back to DSperate"
			. /mnt/SDCARD/spruce/scripts/emu/lib/dsperate_functions.sh
			run_dsperate

		else
			. /mnt/SDCARD/spruce/scripts/emu/lib/drastic_functions.sh
			run_drastic
		fi
		;;

	"N64")
		if [ "$CORE" = "mupen64plus-pow2" ]; then
			. /mnt/SDCARD/spruce/scripts/emu/lib/mupen_functions.sh
			run_mupen_pow2
		elif [ "$CORE" = "mupen64plus-standalone" ]; then
			. /mnt/SDCARD/spruce/scripts/emu/lib/mupen_functions.sh
			run_mupen_standalone
		else
			load_n64_controller_profile
			run_retroarch
			save_custom_n64_controller_profile
		fi
		;;

	"GAMETANK")
		if [ "$CORE" = "gametank-standalone" ]; then
			. /mnt/SDCARD/spruce/scripts/emu/lib/gametank_functions.sh
			run_gametank_standalone
		else
			run_retroarch
		fi
		;;

	"JAGUAR")
		if [ "$CORE" = "bigpemu-standalone" ]; then
			. /mnt/SDCARD/spruce/scripts/emu/lib/bigpemu_functions.sh
			run_bigpemu_standalone
		else
			run_retroarch
		fi
		;;

	"J2ME")
		# The core execvp's "java"; fonts come from the JRE's own
		# fontconfig.properties, so nothing else needs setting up here.
		# The devices have no writable home, so java.util.prefs fails and then
		# retries every 30s. Point it at tmpfs instead.
		export JAVA_TOOL_OPTIONS="-Duser.home=/tmp"
		if [ "$PLATFORM_ARCHITECTURE" = "armhf" ]; then
			export PATH="$EMU_DIR/jre32/bin:$PATH"
		else
			export PATH="$EMU_DIR/jre/bin:$PATH"
		fi
		run_retroarch
		;;

	"OPENBOR")
		. /mnt/SDCARD/spruce/scripts/emu/lib/openbor_functions.sh
		run_openbor
		;;

	"PICO8")			
		. /mnt/SDCARD/spruce/scripts/emu/lib/pico8_functions.sh
		load_pico8_control_profile
		run_pico8
		;;

	"PORTS")
		. /mnt/SDCARD/spruce/scripts/emu/lib/ports_functions.sh
		run_port
		;;

	"PSP")
		. /mnt/SDCARD/spruce/scripts/emu/lib/ppsspp_functions.sh
		run_ppsspp
		;;

	"SATURN")
		if [ "$CORE" = "yabasanshiro-standalone-bios" ] || [ "$CORE" = "yabasanshiro-standalone-hle" ]; then
			. /mnt/SDCARD/spruce/scripts/emu/lib/yaba_functions.sh
			run_yabasanshiro
		else
			CORE="${CORE%_libretro}"
			run_retroarch
		fi
		;;

	"SCUMMVM")
		. /mnt/SDCARD/spruce/scripts/emu/lib/scummvm_functions.sh
		if [ "$OPEN_SCUMMVM_MENU" = "true" ]; then
			run_scummvm_menu
			sync_game_id
		elif [ "$RUN_SCUMMVM_SCAN" = "true" ]; then
			run_scummvm_scan
		elif [ "$CORE" = "scummvm-standalone" ]; then
			run_scummvm
		else
			CORE="${CORE%_libretro}"
			run_retroarch
		fi
		;;

	*)
		run_retroarch
		;;
esac

prestart_pyui_after_game # does nothing if run_retroarch has done it

kill -9 $(pgrep -f enforceSmartCPU.sh) || true
sync

wifi_request apply


log_message "-----Closing Emulator-----"

treat_dpad_as_dpad
auto_regen_tmp_update
