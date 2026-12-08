#!/bin/sh
# Translate the in-game menu (RetroArch's and the PICO-8 one from
# spruceUI/pico8-spruce). Its words come only from igm.json, which the menu
# reads once at launch, so write a copy of the file it would have used with
# the words from the UI language's "inGameMenu" section (keyed by the English
# text) and point SPRUCE_THEME_DIR at it - both menus use that variable only
# to find igm.json. Anything that can't be translated leaves the launch
# exactly as it was.
#
# Requires functions:
#   get_ui_language
#
# Provides:
#   export_igm_language

IGM_LANG_OUT_DIR="${IGM_LANG_OUT_DIR:-/tmp/spruce-igm}"

export_igm_language() {
	_igm_out="$IGM_LANG_OUT_DIR/igm.json"
	rm -f "$_igm_out"

	_igm_lang="$(get_ui_language)"
	case "$_igm_lang" in ""|null|English) return 0 ;; esac
	_igm_lang_file="/mnt/SDCARD/App/PyUI/lang/${_igm_lang}.json"
	[ -f "$_igm_lang_file" ] || return 0

	# The file the menu would have opened, in its own order.
	_igm_default="/mnt/SDCARD/RetroArch/igm/spruce.json"
	if [ -n "${SPRUCE_THEME_DIR:-}" ] && [ -f "$SPRUCE_THEME_DIR/igm.json" ]; then
		_igm_src="$SPRUCE_THEME_DIR/igm.json"
	elif [ -f /mnt/SDCARD/RetroArch/igm.json ]; then
		_igm_src=/mnt/SDCARD/RetroArch/igm.json
	else
		_igm_src="$_igm_default"
	fi
	[ -f "$_igm_src" ] || return 0

	mkdir -p "$IGM_LANG_OUT_DIR" 2>/dev/null || return 0
	# Missing words come from the default file so they get translated too, plus
	# the PICO-8 menu's own label, which that file doesn't list. A theme's own
	# words stay unless they match an English default. A relative font path is
	# relative to the source file, so make it absolute.
	if jq --slurpfile lang "$_igm_lang_file" --slurpfile def "$_igm_default" \
		--arg dir "${_igm_src%/*}" --arg platform "${PLATFORM:-}" '
		($lang[0].inGameMenu // empty) as $m
		# The Miyoo Mini bitmap font stops at U+00FF.
		| def fits: $platform != "MiyooMini" or (explode | all(. < 256));
		def tr: with_entries(.value |= (if type == "string" then (($m[.] // .) as $t | if ($t | fits) then $t else . end) else . end));
		.text = ((($def[0].text // {}) + (.text // {})) | tr)
		| .labels = (({"pico8": "PICO-8 Menu"} + ($def[0].labels // {}) + (.labels // {})) | tr)
		| if (.font.path? | type) == "string" and (.font.path | startswith("/") | not)
		  then .font.path = ($dir + "/" + .font.path) else . end
		' "$_igm_src" > "$_igm_out.tmp" 2>/dev/null && [ -s "$_igm_out.tmp" ]; then
		mv -f "$_igm_out.tmp" "$_igm_out" && export SPRUCE_THEME_DIR="$IGM_LANG_OUT_DIR"
	else
		rm -f "$_igm_out.tmp"
	fi
	return 0
}
