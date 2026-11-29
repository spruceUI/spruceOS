#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

# Requires globals: EMU_DIR, ROM_FILE, PLATFORM, CORE, LOG_DIR
# Provides: run_advmame

run_advmame() {
	COMMON_DIR="$SPRUCE_ROOT/Saves/saves/advmame"
	export HOME="$(platform_path "$SPRUCE_ROOT/Saves/saves/advmame/%s")"
	mkdir -p "$HOME/.advance"
	$SPRUCE_ROOT/spruce/scripts/asound-setup.sh "$HOME"
	
	for file in cheat.dat event.dat hiscore.dat history.dat; do
		if [ -f "$EMU_DIR/$file" ]; then
			[ ! -f "$COMMON_DIR/$file" ] && cp "$EMU_DIR/$file" "$COMMON_DIR/"
			rm "$EMU_DIR/$file"
		fi

		if [ -f "$COMMON_DIR/$file" ]; then
			cp -f "$COMMON_DIR/$file" "$HOME/.advance/"
		fi
	done

	DEF_RC="$(platform_path "$EMU_DIR/advmame-%s.rc")"
	RC_FILE=$HOME/.advance/advmame.rc

	if [ ! -f "$RC_FILE" ] && [ -f "$DEF_RC" ]; then
		cp "$DEF_RC" "$RC_FILE"
	fi

	ADVMAME_LOG="$(emu_log_file)"
	ROM_DIR=$(dirname "$ROM_FILE")

	cd "$EMU_DIR"
	case "$PLATFORM" in
		"SmartPro"|"Brick"|"BrickOakMOSS"|"BrickPro")
			[ -f "$EMU_DIR/advmame.log" ] && rm "$EMU_DIR/advmame.log"
			export LD_LIBRARY_PATH="$SPRUCE_ROOT/Persistent/portmaster/PortMaster:$LD_LIBRARY_PATH"
			export SDL_GAMECONTROLLERCONFIG="/Persistent/portmaster/PortMaster/gamecontrollerdb.txt"
			export SDL_VIDEODRIVER=mali
			"$EMU_DIR/setalpha" 0
			$SPRUCE_ROOT/Persistent/portmaster/PortMaster/gptokeyb2 $EMU_DIR/advmame -c "$EMU_DIR/advmame.ini" &
			$EMU_DIR/advmame -dir_rom "$ROM_DIR" "${GAME%.*}" -log
			[ -f "$EMU_DIR/advmame.log" ] && cp "$EMU_DIR/advmame.log" "$ADVMAME_LOG"
			kill -9 $(pidof gptokeyb2) 2>/dev/null
			;;
		"SmartProS"|"Flip")
			[ -f "$EMU_DIR/advmame.log" ] && rm "$EMU_DIR/advmame.log"
			export LD_LIBRARY_PATH="$SPRUCE_ROOT/Persistent/portmaster/PortMaster:$LD_LIBRARY_PATH"
			export SDL_GAMECONTROLLERCONFIG="/Persistent/portmaster/PortMaster/gamecontrollerdb.txt"
			$SPRUCE_ROOT/Persistent/portmaster/PortMaster/gptokeyb2 $EMU_DIR/advmame -c "$EMU_DIR/advmame.ini" &
			$EMU_DIR/advmame -dir_rom "$ROM_DIR" "${GAME%.*}" -log
			[ -f "$EMU_DIR/advmame.log" ] && cp "$EMU_DIR/advmame.log" "$ADVMAME_LOG"
			kill -9 $(pidof gptokeyb2) 2>/dev/null
			;;
		"Pixel2")
			[ -f "$EMU_DIR/advmame.log" ] && rm "$EMU_DIR/advmame.log"
			export SDL_GAMECONTROLLERCONFIG="$SPRUCE_ROOT/Emu/PORTS/gamecontrollerdb_nintendo.txt"
			gptokeyb2 $EMU_DIR/advmame -c "$EMU_DIR/advmame.ini" &
			$EMU_DIR/advmame -dir_rom "$ROM_DIR" "${GAME%.*}" -log
			[ -f "$EMU_DIR/advmame.log" ] && cp "$EMU_DIR/advmame.log" "$ADVMAME_LOG"
			kill -9 $(pidof gptokeyb2)
			;;
	esac

	for file in cheat.dat event.dat hiscore.dat history.dat; do
		if [ -f "$HOME/.advance/$file" ]; then
			cp -f "$HOME/.advance/$file" "$COMMON_DIR/"
			rm -f "$HOME/.advance/$file"
		fi
	done
}
