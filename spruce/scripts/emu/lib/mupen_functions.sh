#!/bin/sh

# Requires globals:
#   EMU_DIR
#   ROM_FILE
#   PLATFORM
#   DISPLAY_WIDTH
#   DISPLAY_HEIGHT
#   LD_LIBRARY_PATH
#   LOG_DIR
#
# Provides:
#   run_mupen_standalone
#   run_mupen_pow2

# Read a value from mupen64plus.cfg by [section] and key.
# Usage: get_cfg_value section key default
get_cfg_value() {
	local result
	result=$(awk -v sec="$1" -v key="$2" '
		/^\[/ { in_sec = (index($0, "[" sec "]") > 0) }
		in_sec && index($0, key) == 1 && index($0, "=") > 0 {
			sub(/^[^=]*= */, "")
			sub(/ *$/, "")
			print
			exit
		}
	' "$HOME/.config/mupen64plus/mupen64plus.cfg" 2>/dev/null)
	echo "${result:-$3}"
}

# Build launch args from current config. Called before each launch so
# a restart picks up any settings changed via the overlay menu.
build_mupen_args() {
	# Calculate 4:3 canvas for the Rice/Glide64mk2 viewport centering patch
	G_WIDTH=$((DISPLAY_HEIGHT * 4 / 3))
	G_HEIGHT=$DISPLAY_HEIGHT

	# That assumes a panel at least as wide as 4:3, which every device had until
	# the RGB30: it is square at 720x720, so the canvas came out 960 wide and
	# 240px of the picture hung off the right edge. The centering branch below
	# cannot help - it only fires when the panel is WIDER than the canvas.
	#
	# Fit to width instead and shorten the canvas to keep 4:3. Provably a no-op
	# on every other device, where DISPLAY_HEIGHT*4/3 is already <= DISPLAY_WIDTH
	# (Brick/BrickPro 1024x768 -> 1024, SmartPro/S 1280x720 -> 960, Flip/Pixel2
	# 640x480 -> 640).
	if [ "$G_WIDTH" -gt "$DISPLAY_WIDTH" ]; then
		G_WIDTH=$DISPLAY_WIDTH
		G_HEIGHT=$((DISPLAY_WIDTH * 3 / 4))
	fi

	# Read video plugin from overlay config (written to [SpruceOS] section)
	# Values: 0=GLideN64, 1=Rice, 2=Glide64mk2
	SA_PLUGIN_NUM=$(get_cfg_value SpruceOS VideoPlugin 1)
	# Rice for the rest of this launch once GLideN64 has failed to load (run_mupen_standalone)
	[ -n "${MUPEN_RICE_FALLBACK:-}" ] && SA_PLUGIN_NUM=1
	case "$SA_PLUGIN_NUM" in
		0) SA_PLUGIN="gliden64" ;;
		2) SA_PLUGIN="glide64mk2" ;;
		*) SA_PLUGIN="rice" ;;
	esac

	# Map plugin name to .so filename
	case "$SA_PLUGIN" in
		rice) GFX_PLUGIN="mupen64plus-video-rice.so" ;;
		glide64mk2) GFX_PLUGIN="mupen64plus-video-glide64mk2.so" ;;
		gliden64) GFX_PLUGIN="mupen64plus-video-GLideN64.so" ;;
		*) GFX_PLUGIN="mupen64plus-video-rice.so" ;;
	esac

	if [ "$PLATFORM" = "A30" ]; then
		ARGS="--gfx $GFX_PLUGIN --resolution 480x360"
	elif [ "$SA_PLUGIN" = "gliden64" ]; then
		ARGS="--gfx $GFX_PLUGIN --resolution ${DISPLAY_WIDTH}x${DISPLAY_HEIGHT} --set Video-GLideN64[AspectRatio]=1"
	else
		ARGS="--gfx $GFX_PLUGIN --resolution ${G_WIDTH}x${G_HEIGHT} --set Video-Rice[ResolutionWidth]=$DISPLAY_WIDTH --set Video-Rice[ResolutionHeight]=$DISPLAY_HEIGHT"
		if [ "$DISPLAY_WIDTH" -gt "$G_WIDTH" ]; then
			export M64P_VIEWPORT_X=$(( (DISPLAY_WIDTH - G_WIDTH) / 2 ))
		fi
	fi

	export EMU_VIDEO_PLUGIN="$SA_PLUGIN"
}

# Anbernic RG XX (H700): the pad is read through the staged mali SDL2, whose
# raw joystick numbering is +3 over udev (A b3 ... MENU b11), with the
# stick-click keys interleaving the triggers per XX_PAD_LAYOUT. Three things
# make the fleet's N64 layout hold here:
#   - gptokeyb2 is not started: the mali SDL2 has no evdev keyboard path, so
#     its keystrokes never arrive. Every N64 button is a raw joystick binding
#     in the pad table instead (the positional map still goes to SDL for
#     anything that asks);
#   - mupen's own input-sdl plugin matches InputAutoCfg.ini by joystick name,
#     and the table is mupen's read-only asset, so it ships per platform
#     under pad/ like every board's (apply_mupen_pad_table) and is put in
#     place before launch;
#   - the [CoreEvents] joypad hotkeys in the shared mupen64plus.cfg are
#     Xbox-360-numbered (J0B8 = guide) and cannot serve this pad, so the
#     same chords are passed as --set overrides in this pad's numbering:
#     MENU (b11) + START stop, + R1 save, + L1 load, + hat slot, + B reset,
#     + Y screenshot, + X pause, + A mute, + SELECT speed limiter.
# The --set overrides live in run_mupen_standalone, appended to the
# positional parameters after $ARGS is split, because "Joy Mapping Stop"
# carries spaces and cannot travel through a word-split string.
# The board's pad table, pad/InputAutoCfg-<PLATFORM>.ini (a variant platform's: else its parent's;
# or the table its cfg names in MUPEN_PAD_TABLE), copied over the live InputAutoCfg.ini; 1 when none.
apply_mupen_pad_table() {
	src="$(platform_path "$HOME/pad/InputAutoCfg-%s.ini")"
	[ -n "${MUPEN_PAD_TABLE:-}" ] && src="$HOME/pad/InputAutoCfg-$MUPEN_PAD_TABLE.ini"
	[ -f "$src" ] || return 1
	cp -f "$src" "$HOME/InputAutoCfg.ini"
}

apply_xx_mupen_pad() {
	case "$PLATFORM" in
		"Anbernic"*) ;;
		*) return 0 ;;
	esac
	export_sdl_gamecontroller_map positional

	# The overlay menu navigates on raw joystick indices and defaults to the
	# X360 numbering (b0/b1 confirm/back), which here are the ESC and VOL-
	# phantom keys: no way to back out of a submenu. Hand it this pad's numbers
	# and names (EMU_OVERLAY_BTNMAP / EMU_OVERLAY_BTNLABELS, read by the overlay).
	export EMU_OVERLAY_BTNMAP="a=3,b=4,l1=7,r1=8,menu=11,select=9,up=-1,down=-1,left=-1,right=-1"
	labels="Esc,Vol-,Vol+,A,B,Y,X,L1,R1,Select,Start,Menu"
	case "$XX_PAD_LAYOUT" in
		nostick) labels="$labels,L2,R2" ;;
		1stick)  labels="$labels,L3,L2,R2" ;;
		*)       labels="$labels,L3,L2,R2,R3" ;;
	esac
	export EMU_OVERLAY_BTNLABELS="$labels"

	# apply_mupen_pad_table has copied the platform's table in; without one, fix up
	# the one trigger that moves. Not reached while pad/ ships one per platform.
	AC="$HOME/InputAutoCfg.ini"
	if [ ! -f "$(platform_path "$HOME/pad/InputAutoCfg-%s.ini")" ] && [ -f "$AC" ]; then
		log_message "xx mupen pad: no shipped InputAutoCfg for $PLATFORM, rewriting Z Trig as a fallback"
		case "$XX_PAD_LAYOUT" in
			nostick) ztrig="button(12)" ;;
			*)       ztrig="button(13)" ;;
		esac
		awk -v z="$ztrig" '
			/^\[/ { in_xx = ($0 == "[Linux: ANBERNIC-keys]") }
			in_xx && /^Z Trig = / { print "Z Trig = " z; next }
			{ print }
		' "$AC" > "$AC.tmp" && mv "$AC.tmp" "$AC"
	fi
}

run_mupen_standalone() {

	export HOME="$EMU_DIR/${MUPEN_DIR:-mupen64plus}"
	/mnt/SDCARD/spruce/scripts/asound-setup.sh "$HOME"
	export XDG_CONFIG_HOME="$HOME"
	export XDG_DATA_HOME="$HOME"
	export LD_LIBRARY_PATH="$HOME:$LD_LIBRARY_PATH"
	cd "$HOME"

	case "$ROM_FILE" in
	*.n64 | *.v64 | *.z64)
		ROM_PATH="$ROM_FILE"
		;;
	*.zip)
		TEMP_ROM=$(mktemp -d)
		"$(get_python_path)" -c "
import zipfile, sys
with zipfile.ZipFile(sys.argv[1]) as z:
    z.extractall(sys.argv[2])
" "$ROM_FILE" "$TEMP_ROM"
		ROM_PATH="$(find "$TEMP_ROM" -type f | head -1)"
		;;
	*.7z)
		TEMP_ROM=$(mktemp)
		ROM_PATH="$TEMP_ROM"
		7zr e "$ROM_FILE" -so >"$TEMP_ROM"
		;;
	esac

	export M64P_AUTOLOAD=1
	export EMU_OVERLAY_ROMFILE="$ROM_FILE"
	mkdir -p /mnt/SDCARD/Saves/screenshots/mupen64plus

	rm -f /tmp/mupen_restart
	[ "$PLATFORM" = "Flip" ] && echo "-1" > /sys/class/miyooio_chr_dev/joy_type
	MUPEN_RICE_FALLBACK=""

	while true; do
		build_mupen_args

		set -- $ARGS
		apply_mupen_pad_table
		case "$PLATFORM" in
			"Anbernic"*)
				apply_xx_mupen_pad
				set -- "$@" \
					--set "CoreEvents[Joy Mapping Stop]=J0B11/B10" \
					--set "CoreEvents[Joy Mapping Save State]=J0B11/B8" \
					--set "CoreEvents[Joy Mapping Load State]=J0B11/B7" \
					--set "CoreEvents[Joy Mapping Increment Slot]=J0B11/H0V2" \
					--set "CoreEvents[Joy Mapping Reset]=J0B11/B4" \
					--set "CoreEvents[Joy Mapping Screenshot]=J0B11/B5" \
					--set "CoreEvents[Joy Mapping Pause]=J0B11/B6" \
					--set "CoreEvents[Joy Mapping Mute]=J0B11/B3" \
					--set "CoreEvents[Joy Mapping Speed Limiter Toggle]=J0B11/B9"
				;;
			"RG351P")
				# OSH PB pad, raw SDL: A b0 B b1 X b2 Y b3 L1 b4 R1 b5 START b6
				# SELECT b7 L3 b8 R3 b9. The shared cfg's Xbox-numbered J0B8 chords
				# would land on L3+SELECT (stop) and L3+START (speed limiter) here;
				# give the fleet's MENU chords on the menu click (L3, or R3 per
				# Button Settings, B_MENU from RG351P.cfg).
				case "$B_MENU" in
					"1 313") _mupen_hk=9 ;;
					*) _mupen_hk=8 ;;
				esac
				set -- "$@" \
					--set "CoreEvents[Joy Mapping Stop]=J0B$_mupen_hk/B6" \
					--set "CoreEvents[Joy Mapping Save State]=J0B$_mupen_hk/B5" \
					--set "CoreEvents[Joy Mapping Load State]=J0B$_mupen_hk/B4" \
					--set "CoreEvents[Joy Mapping Increment Slot]=J0B$_mupen_hk/H0V2" \
					--set "CoreEvents[Joy Mapping Reset]=J0B$_mupen_hk/B1" \
					--set "CoreEvents[Joy Mapping Screenshot]=J0B$_mupen_hk/B3" \
					--set "CoreEvents[Joy Mapping Pause]=J0B$_mupen_hk/B2" \
					--set "CoreEvents[Joy Mapping Mute]=J0B$_mupen_hk/B0" \
					--set "CoreEvents[Joy Mapping Speed Limiter Toggle]=J0B$_mupen_hk/B7"
				export EMU_OVERLAY_BTNMAP="a=0,b=1,l1=4,r1=5,menu=$_mupen_hk,select=7,up=-1,down=-1,left=-1,right=-1"
				export EMU_OVERLAY_BTNLABELS="A,B,X,Y,L1,R1,Start,Select,L3,R3,L2,R2"
				;;
			"XU10")
				# Raw SDL: B b0 A b1 X b2 Y b3 L1 b4 R1 b5 SELECT b8 START b9, d-pad b12-b15
				# (no hat), MENU b16. The shared cfg's J0B8 chords would sit on SELECT, this
				# pad's C-Up; give the fleet's MENU chords on b16 (slot: d-pad right).
				set -- "$@" \
					--set "CoreEvents[Joy Mapping Stop]=J0B16/B9" \
					--set "CoreEvents[Joy Mapping Save State]=J0B16/B5" \
					--set "CoreEvents[Joy Mapping Load State]=J0B16/B4" \
					--set "CoreEvents[Joy Mapping Increment Slot]=J0B16/B15" \
					--set "CoreEvents[Joy Mapping Reset]=J0B16/B0" \
					--set "CoreEvents[Joy Mapping Screenshot]=J0B16/B3" \
					--set "CoreEvents[Joy Mapping Pause]=J0B16/B2" \
					--set "CoreEvents[Joy Mapping Mute]=J0B16/B1" \
					--set "CoreEvents[Joy Mapping Speed Limiter Toggle]=J0B16/B8"
				# The emulator menu reads raw numbers too: confirm right and back bottom (retro layout),
				# the d-pad's own buttons, SELECT as its modifier (it ignores b16, the MENU key).
				# The names below are the pad's print.
				export EMU_OVERLAY_BTNMAP="a=1,b=0,l1=4,r1=5,menu=-1,select=8,up=12,down=13,left=14,right=15"
				export EMU_OVERLAY_BTNLABELS="A,B,Y,X,L1,R1,L2,R2,Select,Start,L3,R3,Up,Down,Left,Right"
				;;
		esac
		case "$PLATFORM" in
			"A30")
				export M64P_ROTATE=1
				./a30_input_shim /dev/input/event3 &
				sleep 0.3
				;;
			"Anbernic"*)
				# No gptokeyb2: the mali SDL2 has no evdev keyboard path, so
				# its keystrokes never arrive. The pad table is all raw joystick.
				;;
			*)
				./gptokeyb2 "mupen64plus" -c "./defkeys.gptk" &
				sleep 0.3
				;;
		esac

		# Stickless XX: the N64 stick is axes 0/1, which have no stick behind
		# them there, so let the d-pad drive them for the run.
		treat_dpad_as_analog
		./mupen64plus "$@" "$ROM_PATH" > $(emu_log_file) 2>&1
		mupen_rc=$?
		treat_dpad_as_dpad

		case "$PLATFORM" in
			"A30") kill -9 $(pidof a30_input_shim) 2>/dev/null ;;
			"Anbernic"*) ;;
			*) kill -9 $(pidof gptokeyb2) ;;
		esac

		# mupen64plus exits 12 when a plugin fails to load, before any emulation: a GLideN64
		# that cannot load here gets one relaunch with Rice (the chosen setting is kept)
		if [ "$mupen_rc" = 12 ] && [ "$SA_PLUGIN" = "gliden64" ] && [ -z "${MUPEN_RICE_FALLBACK:-}" ]; then
			log_message "mupen_functions.sh: GLideN64 did not load (exit 12); relaunching with Rice"
			MUPEN_RICE_FALLBACK=1
			continue
		fi

		# Restart loop: overlay writes /tmp/mupen_restart when user selects Restart
		if [ -f /tmp/mupen_restart ]; then
			rm -f /tmp/mupen_restart
			log_message "mupen_functions.sh: Restarting mupen64plus"
		else
			break
		fi
	done

	rm -rf "$TEMP_ROM"
}

run_mupen_pow2() {
	export HOME="/mnt/SDCARD/Saves/spruce/mupen64plus-pow2"
	export XDG_CONFIG_HOME="$HOME"
	export XDG_DATA_HOME="$HOME"
	export LD_LIBRARY_PATH="$EMU_DIR/pow2:$LD_LIBRARY_PATH"
	MUPEN_CONFIG_DIR="$XDG_CONFIG_HOME"
	MUPEN_DATA_DIR="$EMU_DIR/pow2/data"
	MUPEN_SCREENSHOT_DIR="/mnt/SDCARD/Saves/screenshots/mupen64plus-pow2"

	mkdir -p "$MUPEN_CONFIG_DIR" "$XDG_DATA_HOME" "$MUPEN_SCREENSHOT_DIR"
	/mnt/SDCARD/spruce/scripts/asound-setup.sh "$HOME"
	cd "$EMU_DIR/pow2"

	TEMP_ROM=""
	case "$ROM_FILE" in
	*.n64 | *.v64 | *.z64)
		ROM_PATH="$ROM_FILE"
		;;
	*.zip)
		TEMP_ROM=$(mktemp -d)
		"$(get_python_path)" -c "
import zipfile, sys
with zipfile.ZipFile(sys.argv[1]) as z:
    z.extractall(sys.argv[2])
" "$ROM_FILE" "$TEMP_ROM"
		ROM_PATH="$(find "$TEMP_ROM" -type f | head -1)"
		;;
	*.7z)
		TEMP_ROM=$(mktemp)
		ROM_PATH="$TEMP_ROM"
		7zr e "$ROM_FILE" -so >"$TEMP_ROM"
		;;
	*)
		ROM_PATH="$ROM_FILE"
		;;
	esac

	export M64P_AUTOLOAD=1
	export EMU_OVERLAY_ROMFILE="$ROM_FILE"
	case "$PLATFORM" in
		"Anbernic"* | XUMiniM | XU10 | RG351P | PocketAIS) export_sdl_gamecontroller_map positional ;;
	esac
	treat_dpad_as_analog
	./mupen64plus \
		--configdir "$MUPEN_CONFIG_DIR" \
		--datadir "$MUPEN_DATA_DIR" \
		--sshotdir "$MUPEN_SCREENSHOT_DIR" \
		--fullscreen \
		--resolution "${DISPLAY_WIDTH}x${DISPLAY_HEIGHT}" \
		"$ROM_PATH" > "$(emu_log_file)" 2>&1
	mupen_rc=$?
	treat_dpad_as_dpad
	rm -rf "$TEMP_ROM"
	return "$mupen_rc"
}
