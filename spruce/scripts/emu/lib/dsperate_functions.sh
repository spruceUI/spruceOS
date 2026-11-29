#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

# Requires globals:
#   ROM_FILE
#   GAME
#   EMU_JSON_PATH
#   PLATFORM
#   CORE
#   LD_LIBRARY_PATH
#   LOG_DIR
#
# Provides:
#   run_dsperate


DSPERATE_BIOS_DIR=$SPRUCE_ROOT/BIOS/nds
export DS_CHEEVOS_CFW_CONFIG="$SPRUCE_ROOT/Saves/spruce/cheevos.cfg"
export EMU_DIR="$SPRUCE_ROOT/Emu/NDS" # override this so NDSi can refer back to NDS emu folder easily

dsperate_bios_missing() {
	_missing=""
	for _f in $1; do
		[ -f "$DSPERATE_BIOS_DIR/$_f" ] || _missing="$_missing $_f"
	done
	echo "$_missing"
}

display_dsperate_bios_message() {
	start_pyui_message_writer
	log_and_display_message "DSperate needs a DS BIOS dump.\nMissing from BIOS/nds:$1\nDumps are not included."
	sleep 8
	stop_pyui_message_writer
}

seed_dsperate_config() {
	_src_dir="$SPRUCE_ROOT/Emu/NDS/dsperate-configs"
	_cfg_dir="$SPRUCE_ROOT/Saves/dsperate"

	mkdir -p $SPRUCE_ROOT/Saves/saves/dsperate \
			 $SPRUCE_ROOT/Saves/states/dsperate \
			 $SPRUCE_ROOT/Saves/dsperate/games

	for _cfg in a30.ini rgb30.ini v10.ini pixel2.ini no-sticks.ini one-stick.ini two-sticks.ini tate.ini zero40.ini games/BootMenu.ini games/BootMenuDSi.ini; do
		if [ ! -f "${_cfg_dir}/${_cfg}" ] && [ -f "${_src_dir}/${_cfg}" ]; then
			cp -f "${_src_dir}/${_cfg}" "${_cfg_dir}/${_cfg}"
			log_message "DSperate: seeded $_cfg"
		fi
	done

	if [ "$PLATFORM" = "RG351P" ]; then
		for _cfg in rg351p.ini rg351p-tate.ini; do
			if [ ! -f "${_cfg_dir}/${_cfg}" ] && [ -f "${_src_dir}/${_cfg}" ]; then
				cp -f "${_src_dir}/${_cfg}" "${_cfg_dir}/${_cfg}"
				log_message "DSperate: seeded $_cfg"
			fi
		done
	fi
}

# Hand DSperate the spruce RetroAchievements sign-in as a username + token
# file it only reads (DS_CHEEVOS_CFW_CONFIG); its own in-menu sign-in wins.
prepare_dsperate_cheevos() {
	. $SPRUCE_ROOT/spruce/scripts/network/raproxyFunctions.sh
	unset DS_CHEEVOS_HOST
	rac_mode="$(get_config_value '.menuOptions."RetroAchievements Settings".modeToggle.selected' "Manual")"
	rac_user="$(get_config_value '.menuOptions."RetroAchievements Settings".username.selected' "")"
	case "$rac_mode" in
		Casual|Softcore|Hardcore) [ -n "$rac_user" ] || { rm -f "$DS_CHEEVOS_CFW_CONFIG"; return 0; } ;;
		Disabled) rm -f "$DS_CHEEVOS_CFW_CONFIG"; return 0 ;;
		*) return 0 ;;
	esac
	# DSperate is softcore only, so the proxy takes every mode
	DS_CHEEVOS_HOST="$(raproxy_address)" && export DS_CHEEVOS_HOST
	if ! grep -qx "cheevos_username = \"$rac_user\"" "$DS_CHEEVOS_CFW_CONFIG" 2>/dev/null; then
		rac_pass="$(get_config_value '.menuOptions."RetroAchievements Settings".password.selected' "")"
		_token="$(rac_login_token "$rac_user" "$rac_pass")"
		if [ -n "$_token" ]; then
			printf 'cheevos_username = "%s"\ncheevos_token = "%s"\n' "$rac_user" "$_token" > "$DS_CHEEVOS_CFW_CONFIG"
			log_message "DSperate: fetched a RetroAchievements token for $rac_user"
		else
			rm -f "$DS_CHEEVOS_CFW_CONFIG"
			log_message "DSperate: RetroAchievements login failed for $rac_user"
		fi
	fi
}

get_video_effect() {
	_setting="$(jq -r '.menuOptions.dsperateVideoEffect.selected // "None"' "${EMU_JSON_PATH:-$SPRUCE_ROOT/Emu/NDS/config.json}")"

    _override=$(jq -r --arg game "$GAME" ".menuOptions.dsperateVideoEffect.overrides[\$game]" "${EMU_JSON_PATH:-$SPRUCE_ROOT/Emu/NDS/config.json}")
    if [ -n "$_override" ] && [ "$_override" != "null" ]; then
        _setting="$_override"
    fi

	echo "$_setting"
}



# DSperate reads .nds and .zip itself (the vendored miniz in core/cart/zip.cpp),
# so .7z is the only container that needs unpacking. NDS extlist also offers
# .rar, which nothing on the card can open - 7zr is a 7z-only build.
#
# Unpacked to the card, not to mktemp's /tmp: /tmp is tmpfs here, and an NDS
# ROM is tens to hundreds of megabytes of RAM the emulator is about to want for
# itself.
#
# The unpacked file keeps the archive's own name because DSperate derives the
# battery save from the ROM's filename stem, not from the game code
# (save_path() in its main.cpp). Extract every game to a fixed "rom.nds" and
# they all share one .sav, which loses saves rather than just misplacing them.
DSPERATE_TMP_DIR="$SPRUCE_ROOT/spruce/tmp/dsperate"

prepare_dsperate_rom() {
	case "$1" in
	*.7z | *.7Z) ;;
	*) echo "$1"; return 0 ;;
	esac

	# A previous launch killed with -9 leaves its unpacked ROM behind.
	rm -rf "$DSPERATE_TMP_DIR"
	mkdir -p "$DSPERATE_TMP_DIR"

	_member="$(7zr l -slt "$1" 2>/dev/null | sed -n 's/^Path = //p' | grep -iE '\.nds$' | head -1)"
	if [ -z "$_member" ]; then
		log_message "DSperate: no .nds inside $(basename "$1")"
		return 1
	fi

	# Uncompressed size against what the card has free, both in KB. NF-2 is the
	# Available column counted from the right, so a wrapped df line still reads.
	_need_kb=$(( $(7zr l -slt "$1" 2>/dev/null | sed -n 's/^Size = //p' | awk '{s+=$1} END {print s+0}') / 1024 + 1 ))
	_free_kb="$(df -k "$DSPERATE_TMP_DIR" | awk 'END {print $(NF-2)}')"
	if [ "$_free_kb" -lt $((_need_kb + 16384)) ]; then
		log_message "DSperate: not enough card space to unpack $(basename "$1"): needs ${_need_kb}KB, ${_free_kb}KB free"
		return 1
	fi

	_stem="$(basename "$1")"
	_out="$DSPERATE_TMP_DIR/${_stem%.*}.nds"
	if ! 7zr e "$1" "$_member" -so > "$_out"; then
		log_message "DSperate: could not unpack $(basename "$1")"
		return 1
	fi
	log_message "DSperate: unpacked $(basename "$1") to the card"
	echo "$_out"
}

run_dsperate() {

	[ "$1" = "--tate" ] && TATE_MODE="true"

	export HOME="$EMU_DIR"
	export XDG_CONFIG_HOME="$SPRUCE_ROOT/Saves"

	if [ "$GAME" = "BootMenu.nds" ]; then
		_missing="$(dsperate_bios_missing "bios9.bin bios7.bin firmware.bin")"
	elif [ "$GAME" = "BootMenuDSi.nds" ]; then
		_missing="$(dsperate_bios_missing "bios9.bin bios7.bin biosdsi9.bin biosdsi7.bin dsifirmware.bin nand.bin")"
	fi

	if [ -n "$_missing" ]; then
		log_message "DSperate: missing BIOS:$_missing"
		mkdir -p "$DSPERATE_BIOS_DIR"
		display_dsperate_bios_message "$_missing"
		return 1
	fi

	seed_dsperate_config
	prepare_dsperate_cheevos

	# DSperate opens Gamepads and Keyboards, but not joysticks so SDL needs to
	# be able to see them. DSperate also binds by SDL position (DS A = pad "b").
	export_sdl_gamecontroller_map positional

	if ! _rom="$(prepare_dsperate_rom "$ROM_FILE")"; then
		start_pyui_message_writer
		log_and_display_message "Could not unpack $(basename "$ROM_FILE")."
		sleep 4
		stop_pyui_message_writer
		return 1
	fi

	cd "$EMU_DIR"
	$SPRUCE_ROOT/spruce/scripts/asound-setup.sh "$HOME"

	# Speed, per-stage times and audio buffer depth, once a second. The buffer
	# depth is the one that matters: DSperate paces the emulator off the audio
	# queue, so a depth that oscillates means the pacing loop is the problem and
	# a steady one points at the resampler instead. Tied to verbose logging
	# because emu_log_file is /dev/null without it, so this would have nowhere
	# to go anyway.
	[ "$VERBOSE_EMU" = "1" ] && export DS_FPS=1

	# shared arguments for all DSperate invocations
	set -- "$_rom" \
		--fullscreen

	_video_effect="$(get_video_effect)"
	case "$_video_effect" in
		"None") ;;
		"Antialiasing") set -- "$@" --aa --seam blend ;;
		"Bilinear") set -- "$@" --linear ;;
		"Subtle Grid") set -- "$@" --lcd-grid 0.15 ;;
		"Chunky Grid") set -- "$@" --chunky --lcd-grid 1 ;;
		"Extra Chunky") set -- "$@" --chunky --chunky-cell 8 ;;
	esac

	# Allow user-provided usrcheat.dat in the BIOS/nds folder. If not provided,
	# fall back to the spruce default one defined in the .ini.
	if [ -f "$DSPERATE_BIOS_DIR"/usrcheat.dat ]; then 
		set -- "$@" --cheats "$DSPERATE_BIOS_DIR"/usrcheat.dat
	fi

	# The game switcher's thumbnail, written by DSperate itself with the auto
	# state (emu.autosave_png). The device's take_screenshot runs first in
	# the hold-Home path and this overwrites it a moment later, which is the
	# point: that grab reads the panel from outside and cannot see what the
	# emulator draws on a hardware scaler layer (the A30 got a jumble of the
	# frame at the wrong stride). PyUI uses the basename with no extension,
	# so we match that here too.
	_gs_dir="$SPRUCE_ROOT/Saves/states/.gameswitcher"
	_gs_name="$(basename "$ROM_FILE")"
	mkdir -p "$_gs_dir"
	set -- "$@" --autosave-png "$_gs_dir/${_gs_name%.*}.state.auto.png"

	if [ "$PLATFORM" = "A30" ]; then
		export DS_ROTATE=270
		export LD_LIBRARY_PATH="$EMU_DIR/lib:$LD_LIBRARY_PATH"
		./dsperate.a30 "$@" --config "$SPRUCE_ROOT/Saves/dsperate/a30.ini" > "$(emu_log_file)" 2>&1

	else
		case "$DEVICE_NUM_ANALOG_STICKS" in
			"0")
				if [ "$PLATFORM" = "V10" ]; then
					# V10 gets its own config because it doesn't have a menu/guide button to use as "mod"
					_config_path="$SPRUCE_ROOT/Saves/dsperate/v10.ini"

				elif [ "$PLATFORM" = "Pixel2" ]; then
					# Pixel2 gets its own config to accommodate for its inverted buttons
					_config_path="$SPRUCE_ROOT/Saves/dsperate/pixel2.ini"

				else
					_config_path="$SPRUCE_ROOT/Saves/dsperate/no-sticks.ini"
					grep -q "rg28xx" /etc/baseos-release && export DS_ROTATE=270
					# The V4's panel is mounted upside down and DSperate's KMS scanout skips the rotated SDL.
					[ "$PLATFORM" = "A10MiniV4" ] && export DS_ROTATE=180
				fi
				;;
			"1")
				_config_path="$SPRUCE_ROOT/Saves/dsperate/one-stick.ini"
				;;
			*)
				if [ "$PLATFORM" = "RGB30" ]; then
					# RGB30 gets its own config because it doesn't have a menu/guide button to use as "mod"
					_config_path="$SPRUCE_ROOT/Saves/dsperate/rgb30.ini"

				elif [ "$PLATFORM" = "RG351P" ]; then
					# RG351P: rgb30.ini without the L3 stylus tap, since L3 is its spruce menu button
					_config_path="$SPRUCE_ROOT/Saves/dsperate/rg351p.ini"

				elif [ "$PLATFORM" = "Zero40" ]; then
					# Z40 gets its own config to accommodate its unique touchscreen
					_config_path="$SPRUCE_ROOT/Saves/dsperate/zero40.ini"

				else
					_config_path="$SPRUCE_ROOT/Saves/dsperate/two-sticks.ini"
				fi
				;;
		esac

		if [ "$TATE_MODE" = "true" ]; then
			export DS_ROTATE=270
			_config_path="$SPRUCE_ROOT/Saves/dsperate/tate.ini"
		fi
		# RG351P: tate.ini without the L3 stylus tap, since L3 is its spruce menu button
		if [ "$TATE_MODE" = "true" ] && [ "$PLATFORM" = "RG351P" ]; then
			_config_path="$SPRUCE_ROOT/Saves/dsperate/rg351p-tate.ini"
		fi
		# RG351P: a tap on the stick click that is spruce's menu (Button Settings)
		# opens DSperate's pause menu, and the default mic = leftstick must not
		# fake a DS mic blow on every menu press. Tate needs a pad modifier: the
		# pad has no guide button. Also updates live copies seeded before this.
		if [ "$PLATFORM" = "RG351P" ] && [ -f "$_config_path" ]; then
			case "$B_MENU" in
				"1 313") _ds_menu=rightstick ;;
				*) _ds_menu=leftstick ;;
			esac
			# Only inside [padhotkeys]: [audio] has its own "mic = false".
			for _k in "pause.alt = $_ds_menu" "mic = none"; do
				_key="$(echo "${_k%% =*}" | sed 's/\./\\./g')"
				if sed -n '/^\[padhotkeys\]/,/^\[/p' "$_config_path" | grep -q "^$_key[[:space:]]*="; then
					sed -i "/^\[padhotkeys\]/,/^\[/s/^$_key[[:space:]]*=.*/$_k/" "$_config_path"
				else
					sed -i "/^\[padhotkeys\]/a $_k" "$_config_path"
				fi
			done
			sed -n '/^\[padhotkeys\]/,/^\[/p' "$_config_path" | grep -q '^modifier[[:space:]]*=' ||
				sed -i '/^\[padhotkeys\]/a modifier = back' "$_config_path"
		fi

		export LD_LIBRARY_PATH="$EMU_DIR/lib64:$LD_LIBRARY_PATH"
		# DSperate_flip_lib holds PyUI's SDL2 under the SONAME the loader wants:
		# spruce/flip/lib ships it as libSDL2-2.0.so, which PyUI loads by name
		# through ctypes but the loader never finds. DraStic's lib64_Flip build is
		# patched for DraStic and segfaults dsperate even rendering offscreen.
		[ "$PLATFORM" = "Flip" ] && export LD_LIBRARY_PATH="$EMU_DIR/DSperate_flip_lib:$LD_LIBRARY_PATH"
		# Mesa's lavapipe is a CPU Vulkan device: the Vulkan present picks it on
		# dArkMoss's Mali boards, crawls and segfaults. Hidden, it falls to the RGA.
		export VK_LOADER_DRIVERS_DISABLE='*lvp*'
		./dsperate "$@" --config "$_config_path" > "$(emu_log_file)" 2>&1
	fi

	rm -rf "$DSPERATE_TMP_DIR"
	sync
}
