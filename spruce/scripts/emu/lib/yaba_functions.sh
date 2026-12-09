#!/bin/sh

# Requires globals:
#   EMU_DIR
#   ROM_FILE
#   PLATFORM
#   CORE
#   LD_LIBRARY_PATH
#   LOG_DIR
#
# Provides:
#   run_yabasanshiro

seed_yabasanshiro_data() {
	YABA_HOME="/mnt/SDCARD/Saves"
	YABA_SEED="$EMU_DIR/.yabasanshiro"
	YABA_DATA="$YABA_HOME/.yabasanshiro"

	YABA_ES_SEED="$EMU_DIR/.emulationstation"
	YABA_ES_DATA="$YABA_HOME/.emulationstation"

	if [ ! -d "$YABA_DATA" ] && [ -d "$YABA_SEED" ]; then
		mkdir -p "$YABA_HOME" && cp -a "$YABA_SEED" "$YABA_HOME/"
	fi

	if [ ! -d "$YABA_ES_DATA" ] && [ -d "$YABA_ES_SEED" ]; then
		mkdir -p "$YABA_HOME" && cp -a "$YABA_ES_SEED" "$YABA_HOME/"
	fi
}

run_yabasanshiro() {
	export LD_LIBRARY_PATH=$EMU_DIR/lib64:$LD_LIBRARY_PATH
	seed_yabasanshiro_data
	export HOME="$YABA_HOME"
	cd "$EMU_DIR"
	/mnt/SDCARD/spruce/scripts/asound-setup.sh "$EMU_DIR"
	SATURN_BIOS="/mnt/SDCARD/BIOS/saturn_bios.bin"
	KEYMAP_FILE="$YABA_DATA/keymapv2.json"
	ES_CFG_FILE="$YABA_ES_DATA/es_temporaryinput.cfg"
	YABASANSHIRO="./yabasanshiro"
	case "$PLATFORM" in
		"Flip")
			GUID=030000005e0400008e02000014010000
			;;
		"Brick"|"BrickOakMOSS"|"BrickPro"|"SmartPro"|"SmartProS")
			GUID=0300a3845e0400008e02000014010000
			;;
		"Pixel2")
			GUID=19008d96010000000221000000010000
			;;
		"Anbernic"*)
			GUID=19000000010000000100000000010000
			seed_xx_yaba_keymap
			;;
	esac

	[ -n "$GUID" ] && \
	jq --arg guid "$GUID" '.player1.deviceGUID = $guid' "$KEYMAP_FILE" > "${KEYMAP_FILE}.tmp" && mv "${KEYMAP_FILE}.tmp" "$KEYMAP_FILE"
	seed_yaba_pad

	if [ -f "$SATURN_BIOS" ] && [ "$CORE" = "yabasanshiro-standalone-bios" ]; then
		"$YABASANSHIRO" -r 3 -i "$ROM_FILE" -b "$SATURN_BIOS" > $(emu_log_file) 2>&1
	else
		"$YABASANSHIRO" -r 3 -i "$ROM_FILE" > $(emu_log_file) 2>&1
	fi
}
# Anbernic RG XX (H700). yabasanshiro reads the pad as a raw SDL joystick keyed
# by GUID, and every model shares one GUID while the trigger indices differ by
# layout, so the keymap entry is a shipped default per platform
# (Emu/SATURN/xx-pad/keymap-<PLATFORM>.json), merged into keymapv2.json once,
# when the file has no ANBERNIC-keys entry: a bind changed inside the emulator
# stays. Raw indices under the staged mali SDL2: A 3, B 4, Y 5, X 6, L1 7,
# R1 8, SELECT 9, START 10, MENU 11, then L3 12 / L2 13 / R2 14 / R3 15 on
# two-stick models, L2 12 / R2 13 on stickless ones (measured on a CubeXX). The
# libretro core's Saturn layout, as the fleet's X360 entries have it: A on the
# bottom button, B on the right, X on the left, Y on the top, C/Z on L1/R1, L/R
# on L2/R2.
seed_xx_yaba_keymap() {
	key="0_ANBERNIC-keys_19000000010000000100000000010000"
	[ -f "$KEYMAP_FILE" ] || return 0
	if jq -e --arg key "$key" 'has($key) and .player1.deviceName == "ANBERNIC-keys"' "$KEYMAP_FILE" >/dev/null 2>&1; then
		return 0
	fi
	src="$(platform_path "$EMU_DIR/xx-pad/keymap-%s.json")"
	if [ -f "$src" ]; then
		jq --slurpfile seed "$src" '. + $seed[0] | .player1.deviceName = "ANBERNIC-keys"' "$KEYMAP_FILE" > "${KEYMAP_FILE}.tmp" && mv "${KEYMAP_FILE}.tmp" "$KEYMAP_FILE"
	else
		# Fallback only: no shipped entry for this platform. Not reached while
		# Emu/SATURN/xx-pad ships one per platform.
		log_message "xx saturn keymap: no shipped entry for $PLATFORM, generating a fallback from layout ${XX_PAD_LAYOUT:-2stick}"
		generate_xx_yaba_keymap_fallback
	fi
}

# Fallback generator for seed_xx_yaba_keymap - the table the shipped entries
# were rendered from.
generate_xx_yaba_keymap_fallback() {
	case "$XX_PAD_LAYOUT" in
		nostick) l2=12; r2=13 ;;
		*)       l2=13; r2=14 ;;
	esac
	key="0_ANBERNIC-keys_19000000010000000100000000010000"
	jq --arg key "$key" --argjson l2 "$l2" --argjson r2 "$r2" '
	  .[$key] = {
	    "a": {"id": 4, "type": "button", "value": 1},
	    "b": {"id": 3, "type": "button", "value": 1},
	    "c": {"id": 7, "type": "button", "value": 1},
	    "x": {"id": 5, "type": "button", "value": 1},
	    "y": {"id": 6, "type": "button", "value": 1},
	    "z": {"id": 8, "type": "button", "value": 1},
	    "l": {"id": $l2, "type": "button", "value": 1},
	    "r": {"id": $r2, "type": "button", "value": 1},
	    "select": {"id": 9, "type": "button", "value": 1},
	    "start": {"id": 10, "type": "button", "value": 1},
	    "up": {"id": 0, "type": "hat", "value": 1},
	    "right": {"id": 0, "type": "hat", "value": 2},
	    "down": {"id": 0, "type": "hat", "value": 4},
	    "left": {"id": 0, "type": "hat", "value": 8},
	    "analogx": {"id": 0, "type": "axis", "value": 1},
	    "analogy": {"id": 1, "type": "axis", "value": -1}
	  } | .player1.deviceName = "ANBERNIC-keys"' "$KEYMAP_FILE" > "${KEYMAP_FILE}.tmp" && mv "${KEYMAP_FILE}.tmp" "$KEYMAP_FILE"
}

# A board whose cfg names a pad table (SATURN_PAD_TABLE) ships Emu/SATURN/pad/keymap-<table>.json: player1 names that
# pad, and its entry is added when missing or seeded from another table (MagicX numbering), so in-emulator binds stay.
seed_yaba_pad() {
	[ -n "$SATURN_PAD_TABLE" ] || return 0
	src="$EMU_DIR/pad/keymap-$SATURN_PAD_TABLE.json"
	[ -f "$src" ] && [ -f "$KEYMAP_FILE" ] || return 0
	jq --slurpfile s "$src" '
	  $s[0] as $seed | $seed.player1 as $p | ("0_" + $p.deviceName + "_" + $p.deviceGUID) as $k
	  | .player1 = ((.player1 // {}) + {"DeviceID": 0, "deviceName": $p.deviceName, "deviceGUID": $p.deviceGUID})
	  | if (.[$k].spruce_table // "") == $seed[$k].spruce_table then . else .[$k] = $seed[$k] end
	' "$KEYMAP_FILE" > "${KEYMAP_FILE}.tmp" && mv "${KEYMAP_FILE}.tmp" "$KEYMAP_FILE"
	[ -f "$EMU_DIR/pad/es-$SATURN_PAD_TABLE.xml" ] && apply_yaba_es_entry "$EMU_DIR/pad/es-$SATURN_PAD_TABLE.xml"
}

# The menu button comes from .emulationstation/es_temporaryinput.cfg, matched by GUID then name; that pad's entry is
# replaced with the table's at each launch, since one pad name can carry two numberings.
apply_yaba_es_entry() {
	name=$(sed -n 's/.*deviceName="\([^"]*\)".*/\1/p' "$1" | head -1)
	[ -f "$ES_CFG_FILE" ] || { mkdir -p "${ES_CFG_FILE%/*}" && printf '<?xml version="1.0"?>\n<inputList>\n</inputList>\n' > "$ES_CFG_FILE"; }
	awk -v tag="deviceName=\"$name\"" -v snip="$1" '
		/<inputConfig / && index($0, tag) { skip = 1 }
		skip { if (/<\/inputConfig>/) skip = 0; next }
		/<\/inputList>/ { while ((getline l < snip) > 0) print l }
		{ print }' "$ES_CFG_FILE" > "$ES_CFG_FILE.tmp" && mv "$ES_CFG_FILE.tmp" "$ES_CFG_FILE"
}
