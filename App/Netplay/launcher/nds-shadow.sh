#!/bin/sh
# Entered in place of spruce's drastic, drastic64 or dsperate after stock setup.
if [ -z "$NETPLAY_PAK" ] && [ -r /tmp/netplay/active-pak ]; then
	_ap="$(cat /tmp/netplay/active-pak 2>/dev/null)"
	[ -f "$_ap/launcher/firmware.sh" ] && NETPLAY_PAK="$_ap"
fi
: "${NETPLAY_PAK:=/mnt/SDCARD/App/Netplay}"
. "$NETPLAY_PAK/launcher/firmware.sh"
NP=$NETPLAY_PAK
# The hook mounted this file as it was then: a Netplay installed since, or a
# mount the hook could not replace while it was in use, leaves the old one in
# front of spruce's DS emulator. Hand over to the pak's current copy, under the same name.
# What spruce ran (drastic, drastic64, dsperate): a handed-over copy keeps it.
NETPLAY_NDS_BIN=${NETPLAY_NDS_BIN:-$(basename "$0")}
export NETPLAY_NDS_BIN
if [ -z "${NETPLAY_SHADOW_CURRENT:-}" ] && [ -f "$NP/launcher/nds-shadow.sh" ] &&
   command -v cmp >/dev/null 2>&1 && ! cmp -s "$0" "$NP/launcher/nds-shadow.sh"; then
	echo "[netplay] a newer launcher is installed; running it" >&2
	NETPLAY_SHADOW_CURRENT=1 exec sh "$NP/launcher/nds-shadow.sh" "$@"
fi
bin=$NETPLAY_NDS_BIN
real=/tmp/netplay/nds/$bin
[ -x "$real" ] || exit 127
[ -f "$NETPLAY_STATE/session" ] || exec "$real" "$@"
# The player's DS emulator for sessions (Configuration > Cores, ds_core in
# Netplay's settings), when spruce launched the other one. spruce already set
# up for the emulator it chose, so this runs spruce's own launch function for
# the other (run_dsperate, run_drastic), which ends in its binary - this
# launcher again, under the right name. What the first emulator's setup put
# under Emu/NDS in the library paths and preload is taken back out first:
# DraStic's libraries and preloads are not DSperate's. Once only.
np_ds_switch() {
	[ -z "${NETPLAY_DS_SWITCHED:-}" ] || return 0
	want=$(sed -n 's/^ds_core=//p' "$NETPLAY_STATE/settings" 2>/dev/null | head -n 1)
	case "$want:$bin" in
		dsperate:drastic|dsperate:drastic64) [ -x /tmp/netplay/nds/dsperate ] || return 0 ;;
		drastic:dsperate) [ -x /tmp/netplay/nds/drastic ] || return 0 ;;
		*) return 0 ;;
	esac
	[ -n "${EMU_DIR:-}" ] && [ -n "${ROM_FILE:-}" ] && [ -f /mnt/SDCARD/spruce/scripts/emu/lib/"$want"_functions.sh ] || return 0
	np_strip() {
		_out= _ifs=$IFS; IFS=:
		for _p in $1; do case "$_p" in ''|"$EMU_DIR"/*) ;; *) _out=${_out:+$_out:}$_p ;; esac; done
		IFS=$_ifs; printf '%s' "$_out"
	}
	LD_LIBRARY_PATH=$(np_strip "${LD_LIBRARY_PATH:-}")
	LD_PRELOAD=$(np_strip "${LD_PRELOAD:-}")
	[ -n "$LD_PRELOAD" ] || unset LD_PRELOAD
	unset SDL_AUDIODRIVER SDL_GAMECONTROLLERCONFIG DS_ROTATE NETPLAY_NDS_BIN NETPLAY_SHADOW_CURRENT
	NETPLAY_DS_SWITCHED=1
	export LD_LIBRARY_PATH NETPLAY_DS_SWITCHED
	. /mnt/SDCARD/spruce/scripts/helperFunctions.sh
	. /mnt/SDCARD/spruce/scripts/emu/lib/general_functions.sh
	if [ "$want" = dsperate ]; then
		CORE=DSperate
	else
		# This device's first DraStic build in spruce's Emulator menu.
		section=
		for name in $(platform_names); do
			jq -e ".menuOptions.Emulator_$name" "$EMU_JSON_PATH" >/dev/null 2>&1 && { section=Emulator_$name; break; }
		done
		[ -n "$section" ] || section=$(emu_option_key_for_device)
		CORE=$(jq -r --arg k "$section" '.menuOptions[$k].options[]? | select(startswith("DraStic"))' \
			"$EMU_JSON_PATH" 2>/dev/null | head -n 1)
		[ -n "$CORE" ] || CORE=DraStic-original
	fi
	export CORE
	echo "[netplay] session DS emulator: $want ($CORE), not spruce's $bin" >&2
	. /mnt/SDCARD/spruce/scripts/emu/lib/"$want"_functions.sh
	run_"$want"
	exit $?
}
np_ds_switch
SPRUCE_PLATFORM=$PLATFORM
PLATFORM=$(np_spruce_platform "$SPRUCE_PLATFORM") || exec "$real" "$@"
NETPLAY_SESSION=$NETPLAY_STATE/session
export PLATFORM NETPLAY_SESSION
. "$NP/launcher/pre-launch.sh"
[ -f "$NETPLAY_SESSION" ] || exec "$real" "$@"
role=$(sed -n 's/^role=//p' "$NETPLAY_SESSION" | head -n 1)
peer=$(sed -n 's/^peer=//p' "$NETPLAY_SESSION" | head -n 1)
case "$role" in
	host) ;;
	client) case "$peer" in ''|*[!0-9.]*) exec "$real" "$@" ;; esac ;;
	*) exec "$real" "$@" ;;
esac
rom=$1
case "$rom" in "$SDCARD_PATH/Roms/"*|/mnt/sdcard/Roms/*)
	sh "$NP/launcher/save-backup.sh" "$rom" || :
	sh "$NP/launcher/invite.sh" send "$rom" "$bin" || : ;;
esac
# With Netplay's verbose logs on, mirror the emulator's output into the
# same per-process archive the other spruce launches get (core-route.sh's
# netplay-games layout), which is what check.sh reads afterwards. Nothing
# archived the DS output before, so a spruce DS session left no log at
# all. DSperate's own verbose lines (MP waits, lan pacing) only exist
# with DS_VERBOSE, as on NextUI (cores/dsperate/launch.sh). The emulator
# still runs in the foreground and its exit status is preserved.
np_nds_run() {
	grep -q '^verbose_logs=1$' "$NETPLAY_SESSION" 2>/dev/null || exec "$@"
	command -v tee >/dev/null 2>&1 || exec "$@"
	[ "$bin" = dsperate ] && export DS_VERBOSE=1 DS_LAN_LOG=1
	_game=$(basename "$rom" | sed 's/[^A-Za-z0-9._-]/_/g')
	_sid=$(sed -n 's/^session_id=//p' "$NETPLAY_SESSION" | head -n 1)
	case "$_sid" in *[!0-9A-Fa-f]*|'') _sid=unknown-session ;; esac
	_dir="$NETPLAY_LOGS/netplay-games/${_game:-unknown-game}/$_sid"
	mkdir -p "$_dir" 2>/dev/null || exec "$@"
	_stamp=$(date +%Y%m%d-%H%M%S 2>/dev/null)
	_status="/tmp/netplay-nds-status-$$"
	{ "$@" ; echo $? > "$_status" ; } 2>&1 | tee "$_dir/${_stamp:-unknown-time}-$role-$$.log"
	if [ -f "$_status" ]; then
		read -r _rc < "$_status"
		rm -f "$_status"
		exit "${_rc:-1}"
	fi
	exit 1
}

if [ "$bin" = drastic ] || [ "$bin" = drastic64 ]; then
	radio=$NP/bin/$PLATFORM/libdrastic_wifi.so
	[ -f "$radio" ] || exec "$real" "$@"
	if [ "$role" = host ]; then DRASTIC_WIFI_LAN=host; else DRASTIC_WIFI_LAN=join:$peer; fi
	DRASTIC_WIFI_LAN_NAME=Netplay
	DRASTIC_WIFI_LAN_TIMEOUT_MS=100
	grep -q '^adhoc_ssid=' "$NETPLAY_SESSION" && DRASTIC_WIFI_LAN_TIMEOUT_MS=50
	export DRASTIC_WIFI_LAN DRASTIC_WIFI_LAN_NAME DRASTIC_WIFI_LAN_TIMEOUT_MS
# Test hook: lines of /tmp/netplay/override-drastic.env (NAME=VALUE) are
# exported for the radio, e.g. DRASTIC_WIFI_LAN_TIMEOUT_MS=400.
if [ -r /tmp/netplay/override-drastic.env ]; then
	while IFS= read -r _kv; do
		case "$_kv" in [A-Z_]*=*) export "$_kv"; echo "netplay: test override, $_kv" >&2 ;; esac
	done < /tmp/netplay/override-drastic.env
fi
	real=/tmp/netplay/nds/drastic
	# Exported, not a prefix: busybox sh keeps a prefix assignment on a
	# function call out of the commands the function runs, so DraStic
	# started without the radio.
	LD_PRELOAD="$radio${LD_PRELOAD:+:$LD_PRELOAD}"
	export LD_PRELOAD
	np_nds_run "$real" "$@"
fi
# Test hook (docs/experimental-cores.md): /tmp/netplay/override-dsperate names
# another DSperate build to run instead, such as handheld-link-cores' patched
# v3.0.3, which takes the LAN timeout as DSPERATE_MP_TIMEOUT_MS. Lines of
# /tmp/netplay/override-dsperate.env (NAME=VALUE) are exported for it.
if [ "$bin" = dsperate ] && [ -r /tmp/netplay/override-dsperate ]; then
	_over=$(head -n 1 /tmp/netplay/override-dsperate)
	if [ -x "$_over" ]; then
		real=$_over
		echo "netplay: test override, DSperate $real" >&2
		if [ -r /tmp/netplay/override-dsperate.env ]; then
			while IFS= read -r _kv; do
				case "$_kv" in [A-Z_]*=*) export "$_kv" ;; esac
			done < /tmp/netplay/override-dsperate.env
		fi
	fi
fi
# spruce's own DSperate. Netplay's LAN fixes are upstream from v3.5.0, which
# spruce ships, so Netplay carries no DSperate of its own. One older than
# that (no DS_LAN_TIMEOUT_MS; Netplay's Cores screen shows it as present, not
# ready) plays this game offline rather than a session it cannot hold.
if ! grep -q -e DS_LAN_TIMEOUT_MS -e DSPERATE_MP_TIMEOUT_MS "$real" 2>/dev/null; then
	echo "netplay: spruce's DSperate predates v3.5.0; playing offline" >&2
	exec "$real" "$@"
fi
if [ "$role" = host ]; then set -- "$@" --lan-host Netplay; else set -- "$@" --lan-join "$peer"; fi
DS_LAN_TIMEOUT_MS=100
grep -q '^adhoc_ssid=' "$NETPLAY_SESSION" && DS_LAN_TIMEOUT_MS=50
export DS_LAN_TIMEOUT_MS
# The same budget for a build that reads it under the other name, unless the
# override's env set its own.
[ -n "${DSPERATE_MP_TIMEOUT_MS:-}" ] || export DSPERATE_MP_TIMEOUT_MS=$DS_LAN_TIMEOUT_MS
set -- "$@" --no-autoload
np_nds_run "$real" "$@"
