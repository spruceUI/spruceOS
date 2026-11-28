#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

# Requires globals:
#   EMU_DIR
#   ROM_FILE
#   GAME
#   PLATFORM
#   EMU_JSON_PATH
#   DISPLAY_WIDTH
#   DISPLAY_HEIGHT
#   DISPLAY_ROTATION
#   PATH
#   LD_LIBRARY_PATH
#   LOG_DIR
#
# Requires functions:
#   check_and_connect_wifi
#
# Provides:
#   run_pico8
#   load_pico8_control_profile

seed_pico8_data() {
    PICO8_HOME="$SPRUCE_ROOT/Saves"
    PICO8_SEED="$EMU_DIR/.lexaloffle"
    PICO8_DATA="$PICO8_HOME/.lexaloffle"

    if [ ! -d "$PICO8_DATA" ] && [ -d "$PICO8_SEED" ]; then
        mkdir -p "$PICO8_HOME" && cp -a "$PICO8_SEED" "$PICO8_HOME/"
    fi
}

run_pico8() {
    # send signal USR2 to joystickinput to switch to KEYBOARD MODE
	# this allows joystick to be used as DPAD in MainUI
	killall -q -USR2 joystickinput

	seed_pico8_data
	export HOME="$PICO8_HOME"
	export PATH="$PATH:$SPRUCE_ROOT/BIOS"

	STRETCH="$(jq -r '.menuOptions.Stretch.selected' "$EMU_JSON_PATH")"
	if [ "$STRETCH" = "True" ]; then
		case "$DISPLAY_ROTATION" in
			"90"|"270") SCALING="-draw_rect 0,0,$DISPLAY_HEIGHT,$DISPLAY_WIDTH" ;; # handle A30's rotated screen
			"0"|"180")  SCALING="-draw_rect 0,0,$DISPLAY_WIDTH,$DISPLAY_HEIGHT" ;;
		esac
	else
		SCALING=""
	fi

	cd "$EMU_DIR"
	$SPRUCE_ROOT/spruce/scripts/asound-setup.sh "$EMU_DIR"

	if [ "$PLATFORM" = "A30" ]; then
		export SDL_VIDEODRIVER=mali
		export SDL_JOYSTICKDRIVER=a30
		PICO8_BINARY="pico8_dyn"
		# Sound after sleep: pcmreopen (pico8-spruce) reopens the device, which it cannot do under dmix.
		export LD_PRELOAD="$EMU_DIR/libpcmreopen.so${LD_PRELOAD:+:$LD_PRELOAD}"
		PICO8_ASOUND="$EMU_DIR/.asoundrc"
		cat > "$PICO8_ASOUND" <<EOF
pcm.pico8 {
    type softvol
    slave.pcm "plughw:sndcodec,0"
    control { name "Soft Volume Master" card sndcodec }
    min_dB -51.0
    max_dB 0.0
    resolution 256
}
EOF
		export ALSA_CONFIG_PATH="$PICO8_ASOUND"
		export AUDIODEV=pico8
		sed 's|^transform_screen 0$|transform_screen 135|' "$HOME/.lexaloffle/pico-8/config.txt" > "$HOME/.lexaloffle/pico-8/config.txt.tmp" && mv "$HOME/.lexaloffle/pico-8/config.txt.tmp" "$HOME/.lexaloffle/pico-8/config.txt"
		sed 's/^button_keys.*/button_keys 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0/' "$HOME/.lexaloffle/pico-8/config.txt" > "$HOME/.lexaloffle/pico-8/config.txt.tmp" && mv "$HOME/.lexaloffle/pico-8/config.txt.tmp" "$HOME/.lexaloffle/pico-8/config.txt"

	elif [ "$PLATFORM" = "MiyooMini" ]; then
		export SDL_VIDEODRIVER=mmiyoo
		export SDL_AUDIODRIVER=mmiyoo
		export EGL_VIDEODRIVER=mmiyoo
		export SDL_MMIYOO_DOUBLE_BUFFER=1
		PICO8_BINARY="pico8_dyn"
		killall audioserver
		cpuclock 1600
		# With audioserver gone nothing applies the volume, and MI_AO starts at full
		(sleep 2; set_volume "$(get_volume_level)" false) &
		export PICO8_IGM_INPUT=/dev/input/event0 PICO8_IGM_B_UP="1 103" PICO8_IGM_B_DOWN="1 108" \
			PICO8_IGM_B_LEFT="1 105" PICO8_IGM_B_RIGHT="1 106" PICO8_IGM_B_A="1 57" PICO8_IGM_B_B="1 29" \
			PICO8_IGM_HIDE_SCANCODE=41
		sed 's|^transform_screen 135$|transform_screen 0|' "$HOME/.lexaloffle/pico-8/config.txt" > "$HOME/.lexaloffle/pico-8/config.txt.tmp" && mv "$HOME/.lexaloffle/pico-8/config.txt.tmp" "$HOME/.lexaloffle/pico-8/config.txt"
		sed 's/^button_keys.*/button_keys 0 0 0 0 44 224 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0/' "$HOME/.lexaloffle/pico-8/config.txt" > "$HOME/.lexaloffle/pico-8/config.txt.tmp" && mv "$HOME/.lexaloffle/pico-8/config.txt.tmp" "$HOME/.lexaloffle/pico-8/config.txt"

	elif [ "$PLATFORM" = "Pixel2" ]; then
		enable_dpad_to_mouse
		PICO8_BINARY="pico8_64"
		sed 's|^transform_screen 135$|transform_screen 0|' "$HOME/.lexaloffle/pico-8/config.txt" > "$HOME/.lexaloffle/pico-8/config.txt.tmp" && mv "$HOME/.lexaloffle/pico-8/config.txt.tmp" "$HOME/.lexaloffle/pico-8/config.txt"
		sed 's/^button_keys.*/button_keys 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0/' "$HOME/.lexaloffle/pico-8/config.txt" > "$HOME/.lexaloffle/pico-8/config.txt.tmp" && mv "$HOME/.lexaloffle/pico-8/config.txt.tmp" "$HOME/.lexaloffle/pico-8/config.txt"

	elif [ "${PLATFORM#Anbernic}" != "$PLATFORM" ]; then
		PICO8_BINARY="pico8_64"

		# dll-mali's SDL2 lists only "mali dummy offscreen", so naming mali
		# saves a probe and stops a future SDL2 picking something else.
		export SDL_VIDEODRIVER=mali

		# PICO-8 downloads through libcurl, or through wget when config.txt
		# sets use_wget - which spruce ships as 1. BaseOS has no libcurl, so
		# wget is the only path, and BaseOS's wget is busybox, which cannot
		# do TLS: zero bytes for any https URL. Every cart fetch is https,
		# so Splore browsed fine but no cart would ever load, failing with
		# "could not connect to bbs". Put a curl-backed wget shim first on
		# PATH - curl is present and statically linked with its own SSL.
		# Scoped to this launch, so nothing else sees the shim.
		[ -x "$EMU_DIR/bin/wget" ] && export PATH="$EMU_DIR/bin:$PATH"

		# PICO-8 asks SDL_Init for the sensor subsystem, which dll-mali is
		# not built with, and SDL_Init is all-or-nothing - so it dies with
		# "FATAL ERROR: Unable to initialize SDL" before drawing anything.
		# Probed subsystem by subsystem on a CubeXX: TIMER, AUDIO, VIDEO,
		# JOYSTICK, HAPTIC, GAMECONTROLLER and EVENTS all initialise and
		# only SENSOR fails, so masking that one bit is the whole fix. The
		# shim does exactly that and nothing else; source sits beside it in
		# Emu/PICO8/src.
		#
		# The alternative was the stock Anbernic SDL2, which does have
		# sensors - but it finds zero joysticks under BaseOS with udev on,
		# with udev disabled, and with SDL_JOYSTICK_DEVICE naming the node.
		# dll-mali finds the pad because it carries NextUI's H700 joystick
		# classification patch, which exists because these pads report no
		# ABS_X/ABS_Y for stock heuristics to latch onto.
		[ -f "$EMU_DIR/lib-h700/libsdl_sensor_shim.so" ] && \
			export LD_PRELOAD="$EMU_DIR/lib-h700/libsdl_sensor_shim.so${LD_PRELOAD:+:$LD_PRELOAD}"

		# None of the shipped sdl_controllers.* profiles cover
		# ANBERNIC-keys, so without this PICO-8 would see the pad but have
		# no GameController mapping for it. Same handoff ppsspp_functions.sh
		# does: AnbernicXXCommon.cfg picks the map by BASEOS_TARGET.
		export_sdl_gamecontroller_map

		# The RG28XX panel is mounted turned (DISPLAY_ROTATION 270), but unlike
		# the A30 the mali-fbdev SDL2 rotates it itself and presents a landscape
		# 640x480 desktop, so PICO-8 must not transform on top of that: keep
		# transform_screen 0 on the whole line and size the stretch to the
		# desktop, not the panel.
		sed 's|^transform_screen 135$|transform_screen 0|' "$HOME/.lexaloffle/pico-8/config.txt" > "$HOME/.lexaloffle/pico-8/config.txt.tmp" && mv "$HOME/.lexaloffle/pico-8/config.txt.tmp" "$HOME/.lexaloffle/pico-8/config.txt"
		[ "$STRETCH" = "True" ] && SCALING="-draw_rect 0,0,$DISPLAY_WIDTH,$DISPLAY_HEIGHT"
		sed 's/^button_keys.*/button_keys 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0/' "$HOME/.lexaloffle/pico-8/config.txt" > "$HOME/.lexaloffle/pico-8/config.txt.tmp" && mv "$HOME/.lexaloffle/pico-8/config.txt.tmp" "$HOME/.lexaloffle/pico-8/config.txt"

	else
		PICO8_BINARY="pico8_64"

		# These SDLs hand pico-8 Menu as Escape, which opens its console
		case "$PLATFORM" in
			Flip|Brick*|SmartPro|Zero*|XU20) export PICO8_IGM_HIDE_SCANCODE=41 ;;
		esac

		# RG351P: keep RG351P.cfg's default SDL_GAMECONTROLLERCONFIG (a = South); the label-named map would swap O and X.

		# use_wget is 1, so PICO-8 shells out to wget for every cart fetch.
		# spruce/bin64/wget is first on PATH but is linked against
		# libpcre.so.1, which the RGB30's dArkMoss base does not ship - it
		# exits 127 with zero bytes and Splore fails "could not connect to
		# bbs". curl is present and works, so route downloads through the
		# same curl-backed wget shim Anbernic uses.
		[ -x "$EMU_DIR/bin/wget" ] && command -v curl >/dev/null 2>&1 && \
			export PATH="$EMU_DIR/bin:$PATH"

		sed 's|^transform_screen 135$|transform_screen 0|' "$HOME/.lexaloffle/pico-8/config.txt" > "$HOME/.lexaloffle/pico-8/config.txt.tmp" && mv "$HOME/.lexaloffle/pico-8/config.txt.tmp" "$HOME/.lexaloffle/pico-8/config.txt"
		sed 's/^button_keys.*/button_keys 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0/' "$HOME/.lexaloffle/pico-8/config.txt" > "$HOME/.lexaloffle/pico-8/config.txt.tmp" && mv "$HOME/.lexaloffle/pico-8/config.txt.tmp" "$HOME/.lexaloffle/pico-8/config.txt"
	fi

	# The spruce in-game menu and save states, from spruceUI/pico8-spruce.
	# Preloaded on the pico-8 command alone, so nothing else launch runs gets it.
	IGM_LIB=""
	if [ "$(jq -r '.menuOptions.inGameMenu.selected // "True"' "$EMU_JSON_PATH")" = "True" ]; then
		case "$PICO8_BINARY" in
			pico8_dyn) IGM_LIB="$EMU_DIR/lib-igm/pico8-igm-armhf.so" ;;
			*)         IGM_LIB="$EMU_DIR/lib-igm/pico8-igm-arm64.so" ;;
		esac
		[ -f "$IGM_LIB" ] || IGM_LIB=""
	fi
	PICO8_PRELOAD="$LD_PRELOAD"
	if [ -n "$IGM_LIB" ]; then
		PICO8_PRELOAD="$IGM_LIB${LD_PRELOAD:+:$LD_PRELOAD}"
		export_spruce_theme_dir
		touch /tmp/pico8_igm
	fi

	if [ "${GAME##*.}" = "splore" ]; then
		if [ "$(jq -r '.wifi // 0' "$SYSTEM_JSON")" -ne 0 ]; then
			check_and_connect_wifi
		fi
		LD_PRELOAD="$PICO8_PRELOAD" $PICO8_BINARY -splore -width $DISPLAY_WIDTH -height $DISPLAY_HEIGHT -root_path "$SPRUCE_ROOT/Roms/PICO8/" $SCALING > $(emu_log_file) 2>&1
	else
		# A state only loads in the pico-8 build that saved it, so each build keeps its own
		PICO_PAK_STATES_DIR="$SPRUCE_ROOT/Saves/states/PICO-8/$PICO8_BINARY" PICO8_IGM_CART="$ROM_FILE" \
			LD_PRELOAD="$PICO8_PRELOAD" $PICO8_BINARY -width $DISPLAY_WIDTH -height $DISPLAY_HEIGHT -scancodes -run "$ROM_FILE" $SCALING > $(emu_log_file) 2>&1
	fi
	rm -f /tmp/pico8_igm
	sync

	# send signal USR1 to joystickinput to switch to ANALOG MODE
	killall -q -USR1 joystickinput
}

load_pico8_control_profile() {
	seed_pico8_data
	export HOME="$PICO8_HOME"
	P8_DIR="$PICO8_DATA/pico-8"
	CONTROL_PROFILE="$(jq -r '.menuOptions.controlMode.selected' "$EMU_JSON_PATH")"
	STEWARD_MODE="$(jq -r '.menuOptions.stewardMode.selected' "$EMU_JSON_PATH")"

	case "$PLATFORM" in
		"A30")
			if [ "$STEWARD_MODE" = "On - A-ⓧ B-ⓞ X-Esc SELECT-Mouse" ]; then
				export LD_LIBRARY_PATH="$EMU_DIR"/lib-stew:$LD_LIBRARY_PATH
			else
				export LD_LIBRARY_PATH="$EMU_DIR"/lib-cine:$LD_LIBRARY_PATH
			fi
			;;
		"Flip")
			export LD_LIBRARY_PATH="$EMU_DIR"/lib-Flip:$LD_LIBRARY_PATH
			;;
		"MiyooMini")
			export LD_LIBRARY_PATH="$EMU_DIR"/lib-MiyooMini:$LD_LIBRARY_PATH
			;;
		"Brick"* | "SmartPro" | "Zero"* | "XU20" | "V90S" | "V20")
			export LD_LIBRARY_PATH="$EMU_DIR"/lib-a133p:$LD_LIBRARY_PATH
			;;
		"SmartProS")
			export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:"$EMU_DIR"/lib-a133p
			;;
		"Pixel2")
			export LD_LIBRARY_PATH=/usr/lib:$LD_LIBRARY_PATH
			;;
		"Anbernic"*)
			# Nothing to add. Under BaseOS the SDL2 PICO-8 needs is the
			# mali-fbdev build in dll-mali, which AnbernicXXCommon.cfg already
			# has on LD_LIBRARY_PATH; run_pico8 preloads a shim so its missing
			# sensor subsystem does not abort startup.
			;;
	esac

	case "$CONTROL_PROFILE" in
		"Doubled - A-ⓧ B-ⓞ Y-ⓧ X-ⓞ")	cp -f "$P8_DIR/sdl_controllers.facebuttons" "$P8_DIR/sdl_controllers.txt" ;;
		"One-hand - A-ⓧ B-ⓞ L1-ⓧ L2-ⓞ")	cp -f "$P8_DIR/sdl_controllers.onehand" 	"$P8_DIR/sdl_controllers.txt" ;;
		"Racing - A-ⓧ B-ⓞ L1-ⓧ R1-ⓞ")	cp -f "$P8_DIR/sdl_controllers.racing" 		"$P8_DIR/sdl_controllers.txt" ;;
		"Doubled II - B-ⓧ A-ⓞ X-ⓧ Y-ⓞ") cp -f "$P8_DIR/sdl_controllers.facebuttons_reverse" "$P8_DIR/sdl_controllers.txt" ;;
		"One-hand II - B-ⓧ A-ⓞ L2-ⓧ L1-ⓞ") cp -f "$P8_DIR/sdl_controllers.onehand_reverse"	"$P8_DIR/sdl_controllers.txt" ;;
		"Racing II - B-ⓧ A-ⓞ R1-ⓧ L1-ⓞ") cp -f "$P8_DIR/sdl_controllers.racing_reverse" 	"$P8_DIR/sdl_controllers.txt" ;;
	esac
}
