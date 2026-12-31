#!/bin/sh

. /mnt/SDCARD/spruce/scripts/emu/lib/core_mappings.sh
. /mnt/SDCARD/spruce/scripts/emu/lib/igm_language.sh
# Requires globals:
#   PLATFORM
#   BRAND
#   CORE
#   EMU_DIR
#   ROM_FILE
#   EMU_JSON_PATH
#   DISPLAY_WIDTH
#   DISPLAY_HEIGHT
#   DISPLAY_ASPECT_RATIO
#   LD_LIBRARY_PATH
#
# Requires functions:
#   get_config_value
#   log_message
#
# Provides:
#   prepare_ra_config
#   export_spruce_theme_dir
#   run_retroarch
#   ready_architecture_dependent_states
#   stash_architecture_dependent_states
#   load_n64_controller_profile
#   save_custom_n64_controller_profile

export RA_DIR="/mnt/SDCARD/RetroArch"

# ── sysfs rumble env setup ─────────────────────────────────────────
# Export the right env vars so RetroArch's sysfs rumble fallback patch
# knows which hardware interface to use for this device.

setup_rumble_env() {
	case "$PLATFORM" in
		"SmartProS")
			export RUMBLE_MOTOR_SCALE="/sys/class/motor/max_scale"
			export RUMBLE_MOTOR_LEVEL="/sys/class/motor/level"
			;;
		"A30")
			export RUMBLE_TIMED_PATH="/sys/devices/virtual/timed_output/vibrator/enable"
			;;
		"SmartPro"|"Brick"|"BrickOakMOSS"|"BrickPro"|"Flip")
			export RUMBLE_SYSFS_PATH="/sys/class/gpio/${RUMBLE_GPIO}/value"
			;;
	esac
}

# A console may turn achievements off for its own launches. The switch can only
# disable (the global mode stays the ceiling) and it holds no RetroArch state of
# its own: every launcher resolves the mode it runs with at launch time.
CHEEVOS_CONSOLE_OFF_STATE="/mnt/SDCARD/Saves/spruce/cheevos-console-off.state"

console_achievements_disabled() {
	[ -n "$EMU_JSON_PATH" ] || return 1
	[ -f "$EMU_JSON_PATH" ] || return 1
	# The console's Achievements menu option (Default | Off), read the same way
	# the Governor and core overrides are: a per-game override wins over the
	# console-wide selection, and a console without the option follows the
	# device-wide mode.
	[ "$(jq -r --arg game "${GAME:-}" '.menuOptions.Achievements as $a | if $a then ($a.overrides[$game] // $a.selected // "Default") else "Default" end' "$EMU_JSON_PATH" 2>/dev/null)" = "Off" ]
}

# The achievements mode this launch runs with: the global mode, or Disabled when
# the console is off. RetroArch, the wifi wait and the standalone emulators all
# read the mode through here, so one switch covers every path.
resolve_cheevos_mode() {
	if console_achievements_disabled; then
		echo "Disabled"
		return
	fi
	get_config_value '.menuOptions."RetroAchievements Settings".modeToggle.selected' "Manual"
}

# Manual mode writes nothing and RetroArch saves its config on exit, so a forced
# off would outlive its console. Put back the value it replaced on the next
# launch of a console that is not off.
restore_cheevos_after_console_off() {
	[ -f "$CHEEVOS_CONSOLE_OFF_STATE" ] || return 0
	console_achievements_disabled && return 0
	prior="$(cat "$CHEEVOS_CONSOLE_OFF_STATE")"
	case "$prior" in
		'"true"'|'true'|'"false"'|'false')
			TMP_CFG="$(mktemp)"
			if sed -e "s|^cheevos_enable.*|cheevos_enable = $prior|" "$PLATFORM_CFG" > "$TMP_CFG"; then
				mv "$TMP_CFG" "$PLATFORM_CFG"
			else
				rm -f "$TMP_CFG"
			fi
			;;
	esac
	rm -f "$CHEEVOS_CONSOLE_OFF_STATE"
}

prepare_ra_config() {

	export PLATFORM_CFG="$(platform_path "/mnt/SDCARD/Saves/ra-configs/retroarch-%s.cfg")"

	if [ ! -f "$PLATFORM_CFG" ]; then
		log_message "No retroarch-${PLATFORM}.cfg found."
		ensure_ra_config_path >/dev/null
		[ -f "$PLATFORM_CFG" ] && log_message "$PLATFORM_CFG seeded from .bak file."
	fi

	restore_cheevos_after_console_off

	# Set up RetroAchievements based on spruceUI config
	global_rac_mode="$(get_config_value '.menuOptions."RetroAchievements Settings".modeToggle.selected' "Manual")"
	rac_mode="$(resolve_cheevos_mode)"
	rac_user="$(get_config_value '.menuOptions."RetroAchievements Settings".username.selected' "")"
	rac_pass="$(get_config_value '.menuOptions."RetroAchievements Settings".password.selected' "")"
	rac_user=$(printf '%s' "$rac_user" | sed 's/[\\&|]/\\&/g')
	rac_pass=$(printf '%s' "$rac_pass" | sed 's/[\\&|]/\\&/g')

	log_message "Cheevos mode is $rac_mode" -v
	case "$rac_mode" in
		"Disabled")
			# disable cheevos but leave everything else alone
			# When a console switch forces this (the global mode is not Disabled
			# already), remember the value it overrides: Manual mode would
			# otherwise hand a disabled console over to the next one.
			if [ "$global_rac_mode" != "Disabled" ] && [ ! -f "$CHEEVOS_CONSOLE_OFF_STATE" ]; then
				prior="$(sed -n 's|^cheevos_enable[[:space:]]*=[[:space:]]*\(.*\)$|\1|p' "$PLATFORM_CFG" | head -n 1)"
				[ -n "$prior" ] && printf '%s\n' "$prior" > "$CHEEVOS_CONSOLE_OFF_STATE"
			fi
			TMP_CFG="$(mktemp)"
			if sed -e "s|^cheevos_enable.*|cheevos_enable = \"false\"|" "$PLATFORM_CFG" > "$TMP_CFG"; then
				mv "$TMP_CFG" "$PLATFORM_CFG"
			else
				rm -f "$TMP_CFG"
			fi
			;;
		"Casual"|"Softcore")
			TMP_CFG="$(mktemp)"
			if sed \
				-e "s|^cheevos_enable.*|cheevos_enable = \"true\"|" \
				-e "s|^cheevos_hardcore_mode_enable.*|cheevos_hardcore_mode_enable = \"false\"|" \
				-e "s|^cheevos_username.*|cheevos_username = \"$rac_user\"|" \
				-e "s|^cheevos_password.*|cheevos_password = \"$rac_pass\"|" \
			"$PLATFORM_CFG" > "$TMP_CFG"; then
				mv "$TMP_CFG" "$PLATFORM_CFG"
			else
				rm -f "$TMP_CFG"
			fi
			;;
		"Hardcore")
			TMP_CFG="$(mktemp)"
			if sed \
				-e "s|^cheevos_enable.*|cheevos_enable = \"true\"|" \
				-e "s|^cheevos_hardcore_mode_enable.*|cheevos_hardcore_mode_enable = \"true\"|" \
				-e "s|^cheevos_username.*|cheevos_username = \"$rac_user\"|" \
				-e "s|^cheevos_password.*|cheevos_password = \"$rac_pass\"|" \
			"$PLATFORM_CFG" > "$TMP_CFG"; then
				mv "$TMP_CFG" "$PLATFORM_CFG"
			else
				rm -f "$TMP_CFG"
			fi
			;;
	esac

	# The proxy cannot validate a hardcore run, so Hardcore runs casual while it is
	# on. The saved mode is left alone, so turning the proxy off restores Hardcore.
	if [ "$rac_mode" = "Hardcore" ] &&
		[ "$(get_config_value '.menuOptions."RetroAchievements Settings".enableOfflineProxy.selected' "False")" = "True" ]; then
		log_message "Offline proxy on; casual for this launch"
		TMP_CFG="$(mktemp)"
		if sed -e "s|^cheevos_hardcore_mode_enable.*|cheevos_hardcore_mode_enable = \"false\"|" "$PLATFORM_CFG" > "$TMP_CFG"; then
			mv "$TMP_CFG" "$PLATFORM_CFG"
		else
			rm -f "$TMP_CFG"
		fi
	fi

	# Set auto save state based on spruceUI config
	auto_save="$(get_config_value '.menuOptions."Emulator Settings".raAutoSave.selected' "Custom")"
	log_message "auto save setting is $auto_save" -v
	if [ "$auto_save" = "True" ]; then
		TMP_CFG="$(mktemp)"
	    sed 's|^savestate_auto_save.*|savestate_auto_save = "true"|' "$PLATFORM_CFG" > "$TMP_CFG"
		mv "$TMP_CFG" "$PLATFORM_CFG"
	elif [ "$auto_save" = "False" ]; then
		TMP_CFG="$(mktemp)"
	    sed 's|^savestate_auto_save.*|savestate_auto_save = "false"|' "$PLATFORM_CFG" > "$TMP_CFG"
		mv "$TMP_CFG" "$PLATFORM_CFG"
	fi

	# Set auto load state based on spruceUI config
	auto_load="$(get_config_value '.menuOptions."Emulator Settings".raAutoLoad.selected' "Custom")"
	log_message "auto load setting is $auto_load" -v
	if [ "$auto_load" = "True" ] && [ "$rac_mode" != "Hardcore" ]; then
		TMP_CFG="$(mktemp)"
	    sed 's|^savestate_auto_load.*|savestate_auto_load = "true"|' "$PLATFORM_CFG" > "$TMP_CFG"
		mv "$TMP_CFG" "$PLATFORM_CFG"
	elif [ "$auto_load" = "False" ] || [ "$rac_mode" = "Hardcore" ]; then
		TMP_CFG="$(mktemp)"
	    sed 's|^savestate_auto_load.*|savestate_auto_load = "false"|' "$PLATFORM_CFG" > "$TMP_CFG"
		mv "$TMP_CFG" "$PLATFORM_CFG"
	fi

	# Set hotkey enable button based on spruceUI config
	case "$BRAND" in
		"TrimUI" | "GKD" | "MagicX")
			hotkey_enable="$(get_config_value '.menuOptions."Emulator Settings".raHotkeyTrimUI.selected' "Menu")"
			;;
		"Miyoo" | "Anbernic")
			hotkey_enable="$(get_config_value '.menuOptions."Emulator Settings".raHotkeyMiyoo.selected' "Select")"
			;;
	esac
	log_message "ra hotkey enable button is $hotkey_enable" -v

	case "$hotkey_enable" in
		"Select")
			TMP_CFG="$(mktemp)"
			sed "s|^$RA_HOTKEY_LINE = .*|$RA_HOTKEY_LINE = \"$RA_SELECT_VAL\"|" "$PLATFORM_CFG" > "$TMP_CFG"
			mv "$TMP_CFG" "$PLATFORM_CFG"
			;;
		"Start")
			TMP_CFG="$(mktemp)"
			sed "s|^$RA_HOTKEY_LINE = .*|$RA_HOTKEY_LINE = \"$RA_START_VAL\"|" "$PLATFORM_CFG" > "$TMP_CFG"
			mv "$TMP_CFG" "$PLATFORM_CFG"
			;;
		"Menu")
			TMP_CFG="$(mktemp)"
			sed "s|^$RA_HOTKEY_LINE = .*|$RA_HOTKEY_LINE = \"$RA_HOME_VAL\"|" "$PLATFORM_CFG" > "$TMP_CFG"
			mv "$TMP_CFG" "$PLATFORM_CFG"
		;;
		*) ;;
	esac

	# Show RetroArch's menu in the UI language when it has one
	ra_language="$(ra_language_for_ui_language "$(get_ui_language)")"
	if [ -n "$ra_language" ]; then
		TMP_CFG="$(mktemp)"
		if sed "s|^user_language = .*|user_language = \"$ra_language\"|" "$PLATFORM_CFG" > "$TMP_CFG"; then
			mv "$TMP_CFG" "$PLATFORM_CFG"
		else
			rm -f "$TMP_CFG"
		fi
	fi

	sync
}

# RetroArch's user_language (enum retro_language in libretro.h) for a PyUI
# language file name; empty when RetroArch has no such language or none is set.
ra_language_for_ui_language() {
	case "$1" in
		"English") echo 0 ;;
		"Japanese") echo 1 ;;
		"French") echo 2 ;;
		"Spanish") echo 3 ;;
		"German") echo 4 ;;
		"Italian") echo 5 ;;
		"Portuguese (BR)") echo 7 ;;
		"Portuguese (Eur)") echo 8 ;;
		"Russian") echo 9 ;;
		"Korean") echo 10 ;;
		"Chinese (T)") echo 11 ;;
		"Chinese (S)") echo 12 ;;
		"Polish") echo 14 ;;
		"Vietnamese") echo 15 ;;
		"Greek") echo 17 ;;
		"Turkish") echo 18 ;;
		"Ukrainian") echo 26 ;;
		"Catalan") echo 29 ;;
	esac
}

# Anbernic RG XX under BaseOS. The platform cfg carries the sdl2 drivers and
# the built-in pad's player binds (no autoconfig ships for "ANBERNIC-keys":
# every model reports the same name, so a name-matched profile could not tell
# a stickless pad from a two-stick one - the Brick precedent, whose cfg binds
# its pad the same way). The 64-bit build therefore needs nothing here. The
# 32-bit build cannot see the pad through its SDL2 (no udevd) and reads it
# through linuxraw, whose numbering differs, so it gets a shipped per-platform
# overlay (retroarch-<PLATFORM>-32bit.cfg: linuxraw driver, binds, hotkeys,
# config saving off) plus a tiny modifier overlay per spruce option, appended
# with RetroArch's "|" delimiter; Custom falls back to SELECT there, the
# shipped modifier on this line.
#
# Shared rather than inlined in run_retroarch because the standalone RetroArch
# app launchers build their own command line and skipped all of this. The 32-bit
# app was therefore launching with the platform cfg's sdl2 joypad driver, which
# cannot see the pad on BaseOS - so it had no controls at all, while the same
# binary launched with a game worked fine.
#
# Requires RA_BIN and RA_DIR; appends to RA_PARAMS.
apply_baseos_ra_overlay() {
	[ -n "$SPRUCE_BASEOS" ] || return 0
	case "$RA_BIN" in
		ra32.*) ;;
		*) return 0 ;;
	esac
	overlay="$(platform_path "$RA_DIR/platform/retroarch-%s-32bit.cfg")"
	[ -f "$overlay" ] || return 0
	case "$(get_config_value '.menuOptions."Emulator Settings".raHotkeyMiyoo.selected' "Menu")" in
		"Select") modifier="$RA_DIR/platform/retroarch-AnbernicRG_XX-32bit-modifier-select.cfg" ;;
		"Start")  modifier="$RA_DIR/platform/retroarch-AnbernicRG_XX-32bit-modifier-start.cfg" ;;
		"Menu")   modifier="$RA_DIR/platform/retroarch-AnbernicRG_XX-32bit-modifier-menu.cfg" ;;
		*)        modifier="$RA_DIR/platform/retroarch-AnbernicRG_XX-32bit-modifier-select.cfg" ;;
	esac
	[ -f "$modifier" ] && overlay="$overlay|$modifier"
	RA_PARAMS="${RA_PARAMS} --appendconfig $overlay"
}

# Hand the IGM the active theme dir so a theme can ship its own igm.json.
# .theme in $SYSTEM_JSON is a bare folder name, but the vendor stock
# configs store a full path, so accept either. Leaving the variable unset
# is fine - the binary falls through to the colourway it was given.
export_spruce_theme_dir() {
	_theme="$(jq -r '.theme // empty' "$SYSTEM_JSON" 2>/dev/null)"
	case "$_theme" in
		/*)      _theme_dir="${_theme%/}" ;;
		""|null) _theme_dir="/mnt/SDCARD/Themes/SPRUCE" ;;
		*)       _theme_dir="/mnt/SDCARD/Themes/${_theme}" ;;
	esac
	if [ -d "$_theme_dir" ]; then
		export SPRUCE_THEME_DIR="$_theme_dir"
	fi
}

run_retroarch() {
	prepare_ra_config 2>/dev/null
	case "$CORE" in
		"pokedaisy_gba"|"pokedaisy_gbc")
			seed_pokedaisy_ini 2>/dev/null
			set_pokedaisy_panel
			;;
	esac

	# Apply per-game or system-wide RA build selection. The binary names are
	# device-overridable because "64-bit" is not always the universal build -
	# Anbernic XX under BaseOS runs the H700-tuned ra64.h700. Hardcoding the
	# name here would quietly swap that back for the generic binary, which
	# still runs, so the only symptom would be lost performance.
	case "$RA_BUILD" in
		"32-bit") export RA_BIN="${RA_BIN_32:-ra32.universal}" ;;
		"64-bit") export RA_BIN="${RA_BIN_64:-ra64.universal}" ;;
	esac

	use_igm="$(get_config_value '.menuOptions."In-Game Menu Settings".raInGameMenu.selected' "True")"
	simple_mode="$(jq -r '(.simpleMode // false) or (.kidMode // false)' "$SYSTEM_JSON" 2>/dev/null)"
	[ "$simple_mode" = "true" ] && use_igm="True"

	# Sync IGM flag file with config setting
	IGM_FLAG="/mnt/SDCARD/RetroArch/IGM.txt"
	if [ "$use_igm" = "True" ]; then
		touch "$IGM_FLAG"
	else
		rm -f "$IGM_FLAG"
	fi
	IGM_ITEMS="/mnt/SDCARD/RetroArch/igm_items.json"
	[ -f "$IGM_ITEMS" ] ||
		/mnt/SDCARD/spruce/scripts/applySetting/igmItems.sh --now
	# Simple and Kid Mode hide the RetroArch Menu entry; the user's list waits in .simple.
	if [ "$simple_mode" = "true" ]; then
		[ -f "$IGM_ITEMS.simple" ] || cp -f "$IGM_ITEMS" "$IGM_ITEMS.simple"
		_items="$(jq -c '[.items[] | select(. != "retroarch")]' "$IGM_ITEMS.simple" 2>/dev/null)"
		case "$_items" in ""|"[]") _items='["resume","save","load","reset","exit"]' ;; esac
		echo "{\"items\":$_items}" | json_write "$IGM_ITEMS"
	elif [ -f "$IGM_ITEMS.simple" ]; then
		mv -f "$IGM_ITEMS.simple" "$IGM_ITEMS"
	fi

	export_spruce_theme_dir
	export_igm_language

	setup_for_retroarch
	cd "$RA_DIR"

	if [ -f "$EMU_DIR/${CORE}_libretro.so" ]; then
		export CORE_PATH="$EMU_DIR/${CORE}_libretro.so"
	else
		export CORE_PATH="$CORE_DIR/${CORE}_libretro.so"
	fi

	ra_start_setup_saves_and_states_for_core_differences

	log_message "export LD_LIBRARY_PATH=\"$LD_LIBRARY_PATH\""
	log_message "export PATH=\"$PATH\""
	#Swap below if debugging
	
	/mnt/SDCARD/spruce/scripts/asound-setup.sh "$RA_DIR"

	setup_rumble_env

	RA_PARAMS=""
	if [ "$VERBOSE_EMU" = "1" ]; then
		RA_PARAMS="-v"
	fi
	RA_PARAMS="${RA_PARAMS} --config ${PLATFORM_CFG}"

	apply_baseos_ra_overlay

	# RetroArch takes one --appendconfig, joined with "|"
	case "$RA_PARAMS" in
		*--appendconfig*) RA_PARAMS="${RA_PARAMS}|$RA_DIR/spruce-cheats.cfg" ;;
		*) RA_PARAMS="${RA_PARAMS} --appendconfig $RA_DIR/spruce-cheats.cfg" ;;
	esac

	case "$RA_BIN" in
		ra64.*)
			if [ "$RA_VULKAN" = 1 ] && command -v device_vulkan_env >/dev/null 2>&1 \
					&& device_vulkan_env; then
				RA_PARAMS="${RA_PARAMS}|$RA_DIR/vulkan.cfg"
			fi
			;;
	esac

	# Prevent SDL2 from applying Xbox 360 gamecontroller mapping to the
	# MIYOO Pad1 virtual joypad (shares vendor:product 045e:028e with Xbox).
	# Without this, SDL2 remaps buttons incorrectly (e.g. X→L1, Y→R1).
	case "$PLATFORM" in
		"A30")
			export SDL_GAMECONTROLLER_IGNORE_DEVICES=0x045E/0x028E
			;;
	esac

	# A platform cfg may name RetroArch's stdin (RA_STDIN). With a terminal there, RetroArch's udev input driver
	# takes SIGSEGV for itself and a core's own handler never runs again: the Flycast cores die at launch.
	if [ -n "${RA_STDIN:-}" ] && [ -r "$RA_STDIN" ]; then exec < "$RA_STDIN"; fi

	ra_preload="$(vk_display_preload)"
	if [ "$VERBOSE_EMU" = "1" ]; then
		log_message "Running CMD: HOME=\"$RA_DIR/\" LD_PRELOAD=\"$ra_preload\" \"$RA_DIR/$RA_BIN\" $RA_PARAMS --log-file /mnt/SDCARD/Saves/spruce/retroarch.log -L \"$CORE_PATH\" \"$ROM_FILE\""
		HOME="$RA_DIR/" LD_PRELOAD="$ra_preload" "$RA_DIR/$RA_BIN" $RA_PARAMS --log-file /mnt/SDCARD/Saves/spruce/retroarch.log -L "$CORE_PATH" "$ROM_FILE"
	else
		log_message "Running CMD: HOME=\"$RA_DIR/\" LD_PRELOAD=\"$ra_preload\" \"$RA_DIR/$RA_BIN\" $RA_PARAMS -L \"$CORE_PATH\" \"$ROM_FILE\""
		HOME="$RA_DIR/" LD_PRELOAD="$ra_preload" "$RA_DIR/$RA_BIN" $RA_PARAMS -L "$CORE_PATH" "$ROM_FILE"
	fi
	prestart_pyui_after_game # before the tidying up below, which takes about half a second on a Miyoo Mini
	backup_rac_creds_to_spruce_cfg
	ra_close_setup_saves_and_states_for_core_differences
}

ra_start_setup_saves_and_states_for_core_differences() {
	cached_core_folder=$(get_cached_core_path)
	
    # Get only the filename of the core
    core_basename=$(basename "$CORE_PATH")
	current_core_folder=$(get_core_folder "$core_basename")

    if [ "$cached_core_folder" != "$current_core_folder" ]; then
		log_message "Core changed : CURRENT = $current_core_folder, CACHED = $cached_core_folder"

		handle_changed_core "$cached_core_folder" "$current_core_folder" 
		cache_core_path "$current_core_folder"
	fi

	ready_architecture_dependent_states
}

ra_close_setup_saves_and_states_for_core_differences(){
	stash_architecture_dependent_states
}

cache_core_path() {
    core=$1

    cache_dir="/mnt/SDCARD/Saves/spruce/last_core_run/${EMU_NAME}"
    mkdir -p "$cache_dir"

    # Get only the basename of the ROM file
    rom_basename=$(basename "$ROM_FILE")

    cache_file="${cache_dir}/${rom_basename}"

    echo "$core" > "$cache_file"
}


get_cached_core_path() {
	# Get only the basename of the ROM file
    rom_basename=$(basename "$ROM_FILE")

    cache_file="/mnt/SDCARD/Saves/spruce/last_core_run/${EMU_NAME}/${rom_basename}"

    # UNKNOWN: saved while core_mappings.sh had no name for the core, so not a core to move saves from
    if [ -f "$cache_file" ] && [ "$(cat "$cache_file")" != "UNKNOWN" ]; then
        cat "$cache_file"
    else
		core_basename=$(basename "$CORE_PATH")
		current_core_folder=$(get_core_folder "$core_basename")
		cache_core_path "$current_core_folder"

        echo "$current_core_folder"
    fi
}

transfer_save(){
	cached_core_folder="$1"
	current_core_folder="$2"
	# Ensure if its first time swapping to this emu that the folder exists
	mkdir -p "/mnt/SDCARD/Saves/saves/$current_core_folder"

	KEEP_SAVES_BETWEEN_CORES="$(get_config_value '.menuOptions."Emulator Settings".keepSavesBetweenCores.selected' "Prompt")"
	if [ "$KEEP_SAVES_BETWEEN_CORES" = "Always" ]; then
		return 0
	elif [ "$KEEP_SAVES_BETWEEN_CORES" = "Never" ]; then
		return 1
	else
		start_pyui_message_writer
		log_and_display_message "RetroArch core changed!\n$cached_core_folder to $current_core_folder\nWould you like to transfer your old save?\n(This will remove the auto save-state).\n\nPress A to transfer, or B to continue"
		if confirm; then
			log_and_display_message "Transferring saves from\n$cached_core_folder to $current_core_folder"
			stop_pyui_message_writer
			return 0
		else
			log_and_display_message "Not transferring saves. Launching with new core."
			stop_pyui_message_writer
			return 1
		fi

	fi
}

handle_changed_core() {

	cached_core_folder="$1"
	current_core_folder="$2"

	if transfer_save "$1" "$2"; then
		log_message "Syncing saves between cores as per user setting."

		rom_basename=$(basename "$ROM_FILE")
		rom_name="${rom_basename%.*}" 

		timestamp=$(date +%s)

		saves_dir="/mnt/SDCARD/Saves/saves"
		# Find the cached save (any extension) in the cached core folder
		cached_save_file=$(find "$saves_dir/$cached_core_folder/" -maxdepth 1 -type f -name "${rom_name}.*" | head -n 1)
		if [ -n "$cached_save_file" ]; then

			# --- Handle Saves ---
			# Find the current save (any extension) in the current core folder
			current_save_file=$(find "$saves_dir/$current_core_folder/" -maxdepth 1 -type f -name "${rom_name}.*" | head -n 1)
			if [ -n "$current_save_file" ]; then
				mv "$current_save_file" "${current_save_file}.bak-$timestamp"
				log_message "Moved current save to ${current_save_file}.bak-$timestamp"
			else
				log_message "No current save exists in $current_core_folder for $rom_name"
			fi

			cp "$cached_save_file" "$saves_dir/$current_core_folder/"
			log_message "Copied save from $cached_save_file to $current_core_folder"

			# --- Handle States ---
			states_dir="/mnt/SDCARD/Saves/states"

			# Find the current state file (any extension, typically .auto) in current core folder
			current_state_file=$(find "$states_dir/$current_core_folder/" -maxdepth 1 -type f -name "${rom_name}.*" | head -n 1)
			if [ -n "$current_state_file" ]; then
				mv "$current_state_file" "${current_state_file}.bak-$timestamp"
				log_message "Moved current state to ${current_state_file}.bak-$timestamp"
			else
				log_message "No current state exists in $states_dir/$current_core_folder for $rom_name"
			fi

			# No state copy from cached folder, since cores rarely share state files

		else
			log_message "No cached save exists in $cached_core_folder for $rom_name so not moving any saves/states"
		fi
	fi
}


CORE_LIST="PCSX-ReARMed RACE fake-08 ChimeraSNES Tetracheilostoma"

ready_architecture_dependent_states() {
    STATES="/mnt/SDCARD/Saves/states"
    SAVES="/mnt/SDCARD/Saves/saves"

    # Derive suffix from RA binary, not platform architecture
    case "$RA_BIN" in
        ra32.*) SUFFIX="32" ;;
        ra64.*) SUFFIX="64" ;;
        *)
            SUFFIX="64"
            [ "$PLATFORM_ARCHITECTURE" = "armhf" ] && SUFFIX="32"
            ;;
    esac

    # List of cores to handle
    for CUR_CORE in ${CORE_LIST}; do
	    # Loop over both STATES and SAVES
        for BASE in "$STATES" "$SAVES"; do
            DIR_SUFFIX="$BASE/$CUR_CORE-$SUFFIX"
            DIR_BASE="$BASE/$CUR_CORE"

            # Only for SAVES: copy existing base files into SUFFIX dir if empty
			# This is because we used to have a common saves dir, so if it's the
			# first time it's being made, it means the user has just upgraded
			# Alternatively we could have users manually do this
            [ ! -d "$DIR_SUFFIX" ] && mkdir -p "$DIR_SUFFIX"
            if [ "$BASE" = "$SAVES" ] && [ -d "$DIR_BASE" ] && [ "$(ls -A "$DIR_SUFFIX")" = "" ]; then
                cp -a "$DIR_BASE/." "$DIR_SUFFIX/"
            fi

            [ ! -d "$DIR_BASE" ] && mkdir -p "$DIR_BASE"
            mount -o bind "$DIR_SUFFIX" "$DIR_BASE"
        done
    done
}

stash_architecture_dependent_states() {
    STATES="/mnt/SDCARD/Saves/states"
    SAVES="/mnt/SDCARD/Saves/saves"

    # List of cores to handle
    for CUR_CORE in $CORE_LIST; do
		for BASE in "$STATES" "$SAVES"; do
			mkdir -p "$BASE/$CUR_CORE-$SUFFIX"
			umount "$BASE/$CUR_CORE"
        done
    done
}

backup_rac_creds_to_spruce_cfg() {

	# if spruce setting for RAC mode is auto or disabled, do nothing.
	rac_mode="$(get_config_value '.menuOptions."RetroAchievements Settings".modeToggle.selected' "Manual")"
	case "$rac_mode" in
		"Casual"|"Softcore"|"Hardcore") ;;
		*) return ;;
	esac

	ra_user="$(grep '^cheevos_username' "$PLATFORM_CFG" | sed 's/.*= *"\(.*\)".*/\1/')"
	ra_pass="$(grep '^cheevos_password' "$PLATFORM_CFG" | sed 's/.*= *"\(.*\)".*/\1/')"
	json_user="$(get_config_value '.menuOptions."RetroAchievements Settings".username.selected' "")"
	json_pass="$(get_config_value '.menuOptions."RetroAchievements Settings".password.selected' "")"

	# if neither user nor pass have been updated during RA runtime, do nothing.
	[ "$ra_user" = "$json_user" ] && [ "$ra_pass" = "$json_pass" ] && return

	# don't update spruce json if either user or pass was blanked during runtime.
	[ -z "$ra_user" ] && return
	[ -z "$ra_pass" ] && return

	log_message "Cheevos creds updated during runtime. Syncing back to spruce-config.json."
	SPRUCE_JSON="/mnt/SDCARD/Saves/spruce/spruce-config.json"
	json_update "$SPRUCE_JSON" \
		--arg user "$ra_user" \
		--arg pass "$ra_pass" \
		'.menuOptions["RetroAchievements Settings"].username.selected = $user
		 | .menuOptions["RetroAchievements Settings"].password.selected = $pass'
}

load_n64_controller_profile() {
	profile="$(jq -r '.menuOptions.controlMode.selected' "$EMU_JSON_PATH")"
	remap_source=""
	case "$profile" in
		*"Spruce"*) profile_name="$(basename "$(platform_path "/mnt/SDCARD/Emu/N64/remaps/Spruce-%s.rmp")" .rmp)" ;;	# the board's own layout
		*"Classic"*) profile_name="Classic" ;;
		*"Action"*) profile_name="Action" ;;
		*"Custom"*)
			remap_source="/mnt/SDCARD/Saves/n64/Custom.rmp"
			remap_seed="/mnt/SDCARD/Emu/N64/remaps/Custom.rmp"
			if [ ! -f "$remap_source" ] && [ -f "$remap_seed" ]; then
				mkdir -p "$(dirname "$remap_source")"
				cp "$remap_seed" "$remap_source"
			fi
			;;
		*) return 0 ;; # exit early if jq fails or config is broken
	esac

	SRC="/mnt/SDCARD/Emu/N64/remaps"
	DST="/mnt/SDCARD/RetroArch/.retroarch/config/remaps"
	[ -n "$remap_source" ] || remap_source="${SRC}/${profile_name}.rmp"
	if [ ! -f "$remap_source" ]; then
		log_message "N64 controls: no $remap_source, core remaps left as they are"
		return 0
	fi

	for dir in "$DST"/*; do
		[ ! -d "$dir" ] && continue
		dirname="$(basename "$dir")"
		case "$dirname" in
			*"n64"*|*"N64"*)
				cp -f "$remap_source" "${dir}/${dirname}.rmp"
				case "$profile_name" in Spruce-*) n64_override_deadzone "$dirname" ;; esac
			;;
			*) ;; # if core display name doesn't have N64 in it, do nothing.
		esac
	done
}

# Spruce puts C on buttons beside a real right stick: RetroArch ORs the two, so a stick resting at -1 swallows
# them unless a deadzone zeroes it first. The core overrides ship one; a restored backup can bring back older ones.
n64_override_deadzone() {
	cfg="/mnt/SDCARD/RetroArch/.retroarch/config/$1/$1.cfg"
	grep -q '^input_analog_deadzone' "$cfg" 2>/dev/null && return 0
	mkdir -p "$(dirname "$cfg")"
	[ -s "$cfg" ] && [ -n "$(tail -c 1 "$cfg")" ] && echo >> "$cfg"
	echo 'input_analog_deadzone = "0.010000"' >> "$cfg"
}

save_custom_n64_controller_profile() {
	profile="$(jq -r '.menuOptions.controlMode.selected' "$EMU_JSON_PATH")"
	case "$profile" in 
		*"Custom"* ) ;; # continue to remainder of function
		* ) return 0 ;; # exit function early; no need to back up remap
	esac

	REMAP_LIVE="/mnt/SDCARD/Saves/n64/Custom.rmp"
	REMAP_DIR="/mnt/SDCARD/RetroArch/.retroarch/config/remaps"

	case "$CORE" in
		"km_ludicrousn64_2k22_xtreme_amped") 	core_name="LudicrousN64 2K22 Xtreme Amped" ;;
		"km_parallel_n64_xtreme_amped_turbo") 	core_name="ParaLLEl N64 Xtreme Amped" ;;
		"mupen64plus") 							core_name="Mupen64Plus GLES2" ;;
		"parallel_n64") 						core_name="ParaLLEl N64" ;;
		"mupen64plus_next") 					core_name="Mupen64Plus-Next" ;;
		"armn64") 							core_name="armN64" ;;
		*) return 0 ;; # if not a known N64 core, do nothing
	esac

	mkdir -p "$(dirname "$REMAP_LIVE")"
	cp -f "${REMAP_DIR}/${core_name}/${core_name}.rmp" "$REMAP_LIVE"
}

seed_pokedaisy_ini() {
	src="/mnt/SDCARD/Emu/GBA/pokedaisy/default.ini"
	dst="/mnt/SDCARD/Saves/saves/PokeDaisy/pokedaisy/settings.ini"
	if [ -f "$src" ] && [ ! -f "$dst" ]; then
		mkdir -p "$(dirname "$dst")" 2>/dev/null
		cp "$src" "$dst" && log_message "Seeded PokeDaisy settings.ini from $src to $dst"
	fi
}

set_pokedaisy_panel() {
	case "${DISPLAY_WIDTH:-}" in
		""|*[!0-9]*) log_message "Cannot set PokeDaisy panel: invalid DISPLAY_WIDTH '$DISPLAY_WIDTH'"; return 1 ;;
	esac
	case "${DISPLAY_HEIGHT:-}" in
		""|*[!0-9]*) log_message "Cannot set PokeDaisy panel: invalid DISPLAY_HEIGHT '$DISPLAY_HEIGHT'"; return 1 ;;
	esac

	opt_file="/mnt/SDCARD/RetroArch/.retroarch/config/PokeDaisy/PokeDaisy.opt"
	if [ ! -f "$opt_file" ]; then
		log_message "Cannot set PokeDaisy panel: options file not found at $opt_file"
		return 1
	fi
	panel="${DISPLAY_WIDTH}x${DISPLAY_HEIGHT}"
	if grep -Fxq "pokedaisy_panel = \"$panel\"" "$opt_file"; then
		return 0
	fi
	if ! grep -q '^pokedaisy_panel[[:space:]]*=' "$opt_file"; then
		log_message "Cannot set PokeDaisy panel: setting not found in $opt_file"
		return 1
	fi

	if sed -i "s|^pokedaisy_panel[[:space:]]*=.*|pokedaisy_panel = \"$panel\"|" "$opt_file"; then
		log_message "Set PokeDaisy panel to $panel"
	else
		log_message "Failed to set PokeDaisy panel in $opt_file"
		return 1
	fi
}

# Sets or adds `key = "value"` in Azahar's core config. The match is anchored so that
# e.g. video_rotation never touches a longer key that ends in the same text.
set_azahar_cfg_value() {
	cfg="/mnt/SDCARD/RetroArch/.retroarch/config/Azahar/Azahar.cfg"
	key="$1"
	value="$2"
	mkdir -p "$(dirname "$cfg")"
	touch "$cfg"
	if grep -q "^${key}[[:space:]]*=" "$cfg"; then
		sed -i "s|^${key}[[:space:]]*=.*|${key} = \"${value}\"|" "$cfg"
	else
		[ -s "$cfg" ] && [ -n "$(tail -c 1 "$cfg")" ] && echo >> "$cfg"
		echo "${key} = \"${value}\"" >> "$cfg"
	fi
}

set_rotation_for_miniloong_vulkan() {
	[ "$PLATFORM" = "Miniloong" ] || return 0
	set_azahar_cfg_value video_rotation 1
	set_azahar_cfg_value aspect_ratio_index 10
}

reset_rotation_for_miniloong_vulkan() {
	set_azahar_cfg_value video_rotation 0
	set_azahar_cfg_value aspect_ratio_index 22
}
