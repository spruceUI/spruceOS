#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

# Requires globals:
#   EMU_DIR
#   ROM_FILE
#   PLATFORM
#   GAME
#   LD_LIBRARY_PATH
#   LOG_DIR
#
# Provides:
#   run_openbor
#   move_screenshots_if_present

SS_DIR="$SPRUCE_ROOT/Saves/screenshots/OpenBOR"

move_screenshots_if_present() {
	if [ -n "$(ls -A $HOME/ScreenShots/*.png 2>/dev/null)" ]; then
		mv $HOME/ScreenShots/*.png "$SS_DIR/" 2>/dev/null
	fi
}

run_openbor() {
	export HOME=$SPRUCE_ROOT/Saves/saves/OPENBOR
	mkdir -p $HOME
	cd $HOME
	$SPRUCE_ROOT/spruce/scripts/asound-setup.sh "$HOME"

	mkdir -p "$HOME/ScreenShots"
	mkdir -p "$SS_DIR"

	move_screenshots_if_present
	mount -o bind "$SS_DIR" "$HOME/ScreenShots"

	if [ "$PLATFORM" = "Flip" ]; then

		if [ "$GAME" = "Final Fight LNS.pak" ]; then
			export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:$EMU_DIR/lib64mod
			$EMU_DIR/OpenBOR_64_mod "$ROM_FILE" > $(emu_log_file) 2>&1
		else
			export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:$HOME
			$EMU_DIR/OpenBOR_Flip "$ROM_FILE" > $(emu_log_file) 2>&1
		fi

	elif [ "$PLATFORM" = "A30" ]; then

		export LD_LIBRARY_PATH="$EMU_DIR"/lib:/usr/miyoo/lib:/usr/lib
		killall -q -USR2 joystickinput
		if [ "$GAME" = "Final Fight LNS.pak" ]; then
			$EMU_DIR/OpenBOR_mod "$ROM_FILE" > $(emu_log_file) 2>&1
		else
			$EMU_DIR/OpenBOR_new "$ROM_FILE" > $(emu_log_file) 2>&1
		fi
		killall -q -USR1 joystickinput

	elif [ "$PLATFORM" = "Pixel2" ]; then

		if [ "$GAME" = "Final Fight LNS.pak" ]; then
			LNS_SAVE="$SPRUCE_ROOT/Saves/saves/OPENBOR/Saves/Final Fight LNS.cfg"

			# Copy default save with controller mappings
			if [ ! -f "$LNS_SAVE" ]; then
				mkdir -p "$SPRUCE_ROOT/Saves/saves/OPENBOR/Saves/"
				cp $EMU_DIR/default-fflns.cfg "$LNS_SAVE"
			fi

			$EMU_DIR/OpenBOR_64_mod "$ROM_FILE" > $(emu_log_file) 2>&1
		else
			$EMU_DIR/OpenBOR_Pixel2 "$ROM_FILE" > $(emu_log_file) 2>&1
		fi

	else # TrimUI Brick, SmartPro, or SmartProS

		if [ "$GAME" = "Final Fight LNS.pak" ]; then
			if [ "$PLATFORM" = "SmartPro" ] || [ "$PLATFORM" = "Brick" ] || [ "$PLATFORM" = "BrickOakMOSS" ] || [ "$PLATFORM" = "BrickPro" ]; then
				export SDL_VIDEODRIVER=mali
				"$SPRUCE_ROOT/Emu/PSP/setalpha" 0
				export LD_LIBRARY_PATH=$EMU_DIR/lib64mod:$LD_LIBRARY_PATH
				$EMU_DIR/OpenBOR_64_mod "$ROM_FILE" > $(emu_log_file) 2>&1
			else
				export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:$EMU_DIR/lib64mod
				$EMU_DIR/OpenBOR_64_mod "$ROM_FILE" > $(emu_log_file) 2>&1
			fi
		else
			export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:$EMU_DIR/lib64
			$EMU_DIR/OpenBOR_TrimUI "$ROM_FILE" > $(emu_log_file) 2>&1
		fi

	fi
	sync

	umount "$HOME/ScreenShots"
}
