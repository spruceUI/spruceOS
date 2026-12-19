#!/bin/sh
#
# Which core an armed game really runs, and how the frontend is run around it.
# Sourced by each firmware's frontend shadow - nextui/minarch.elf in place of
# MinArch, spruce/retroarch.sh in place of RetroArch - which own only how their
# frontend is found and invoked. Everything a session decides about cores lives
# here, so the two firmwares cannot make different choices for the same session.
#
# The caller sets NP, PLATFORM, NETPLAY_SESSION (empty when unarmed) and defines
#
#   np_frontend <args...>   run the real frontend with the core at $SHIM_AS
#
# then calls np_route_core <requested core path>, np_stage_shim, and
# np_run_session <rom path> <args...>, whose status it exits with.

# The session's system for a ROM (sets _sys), from its folder: spruce names it
# Roms/<TAG>, NextUI Roms/<Name> (<TAG>). Returns 1 for a ROM outside Roms.
np_rom_system() {
	case "$1" in */Roms/*) ;; *) return 1 ;; esac
	_folder=${1#*/Roms/}
	_folder=${_folder%%/*}
	_sys=$(printf '%s\n' "$_folder" | sed -n 's/.*(\([^()]*\))[^()]*$/\1/p')
	[ -n "$_sys" ] || _sys=$_folder
	case "$_sys" in
		SMS) _sys=MS ;; THIRTYTWOX) _sys=32X ;; SUPA) _sys=SFC ;; MGBA) _sys=GBA ;;
	esac
	# A NextUI tag that names a pak rather than a system (armGBA.pak plays
	# GB, GBC and GBA from "Game Boy (armGBA)" and so on) agrees nothing on
	# its own: the system is the folder's name in front of the tag. Without
	# this the device keeps the pak's core while the peer runs the engine
	# agreed for that system, and the shim refuses the mismatched pair.
	if ! grep -q "^engine_core\.$_sys=\|^engine_none\.$_sys=" "$NETPLAY_SESSION" 2>/dev/null; then
		case "${_folder% (*}" in
			"Game Boy Advance") _sys=GBA ;;
			"Game Boy Color") _sys=GBC ;;
			"Game Boy") _sys=GB ;;
		esac
	fi
	return 0
}

# Whether the session found no core every device can run for this ROM's
# system (engine_none.<SYS>, written by the app when the host decided): each
# device's own core would only desync, so the game plays offline. Not with a
# test override core, which is how a system without an engine gets tried.
np_engine_offline() {
	[ -n "$NETPLAY_SESSION" ] || return 1
	[ -r /tmp/netplay/override-core ] && return 1
	np_rom_system "$1" || return 1
	grep -q "^engine_none\.$_sys=1" "$NETPLAY_SESSION" 2>/dev/null || return 1
	echo "[netplay] no core every device in the session can run for $_sys: playing offline" >&2
	return 0
}

# The core the session agreed for a ROM's system (app/engines.c decides; the
# app writes engine_core.<SYS>=<path> for this device into the session), or
# nothing: no agreement, or a peer that predates engines, leaves the
# firmware's own core.
np_engine_core() {
	[ -n "$NETPLAY_SESSION" ] || return 0
	np_rom_system "$1" || return 0
	_core=$(sed -n "s/^engine_core\.$_sys=//p" "$NETPLAY_SESSION" 2>/dev/null | head -n 1)
	[ -n "$_core" ] && [ -f "$_core" ] && echo "$_core"
	return 0
}

# The shim has to be loaded under the real core's filename. MinArch derives
# core.name from basename(path) truncated at the last underscore, and core.name
# feeds config_dir and states_dir; spruce maps the same basename to its save
# folder. Load it as anything else and the user's save states move. Copying per
# core name is what keeps those paths identical.
#
# An optional second argument is the core to run in place of the requested one
# (the session's engine, np_engine_core). The shim keeps the requested core's
# filename; everything decided about the core follows the one that runs.
np_route_core() {
	CORE="$1"
	CORE_NAME="$(basename "$CORE")"

	# Installed cores remain first choice. The setup app writes a per-core
	# selection only after both devices compare their installed builds and agree
	# that the same packaged compatibility build is available locally on each.
	RUN_CORE="${2:-$CORE}"
	REAL_CORE="$RUN_CORE"
	RUN_NAME="$(basename "$RUN_CORE")"
	CORE_ID="${RUN_NAME%_libretro.so}"
	# Word size of the frontend that will load the core. Normally the
	# platform's own; a 64-bit spruce device that negotiated down for a
	# 32-bit peer (compat_ra32) runs its 32-bit RetroArch instead, and
	# the caller says so with NETPLAY_SHIM_PLATFORM=my282.
	case "${NETPLAY_SHIM_PLATFORM:-$PLATFORM}" in
		my282|my285) COMPAT_ARCH=armv7 ;;
		*)     COMPAT_ARCH=aarch64 ;;
	esac
	COMPAT_CORE="$NP/cores/compatibility/$COMPAT_ARCH/$RUN_NAME"
	# The A30's stock SFC pak asks for Snes9x 2005. Compatibility negotiation
	# marks that requested identity, but deliberately routes it to the portable
	# Supafaust artifact shared with the other platforms under the canonical
	# snes9x filename.
	if [ "$CORE_ID" = "snes9x2005" ]; then
		COMPAT_CORE="$NP/cores/compatibility/$COMPAT_ARCH/snes9x_libretro.so"
	fi
	# Packaged cores are per word size too: under compat_ra32 the frontend
	# loading them is the 32-bit one, so route to the my282 builds.
	NETPLAY_CORE="$NP/cores/override/${NETPLAY_SHIM_PLATFORM:-$PLATFORM}/$RUN_NAME"
	DUAL_GAMBATTE_CORE="$NP/cores/override/${NETPLAY_SHIM_PLATFORM:-$PLATFORM}/gambatte_dual_libretro.so"
	DUAL_MGBA_CORE="$NP/cores/override/${NETPLAY_SHIM_PLATFORM:-$PLATFORM}/mgba_dual_libretro.so"
	# What a declined pairing relaunches on (np_run_session). Gambatte Dual
	# demotes to the network-serial Gambatte; mGBA has no network link of its
	# own, so mGBA Dual demotes to gpSP Plus, the GBA engine every device has.
	DUAL_FALLBACK_CORE=""
	CORE_NOTICE=""

	# The stock gambatte has Game Link compiled out and stock gpSP lacks this
	# pak's RFU fixes. During an armed session these two packaged builds are the
	# implementation, not merely a version fallback - so they get their own
	# notice ("net-enabled core"), distinct from the compatibility artifact that
	# is only ever selected because two devices' installed builds disagree.
	#
	# NETPLAY_SERIAL_FALLBACK names the file the shim writes when a pairing turns
	# out not to be hostable on both devices. It is created *by that process*,
	# so a stale one from a crash must not silently demote the next launch: the
	# retry in np_run_session removes it before every attempt.
	SERIAL_FALLBACK_MARKER="/tmp/netplay-serial-fallback.$$"
	case "$CORE_ID" in
		gambatte)
			# GB/GBC link sessions use the paired core: both consoles and the
			# serial cable stay in-process, while the shim exchanges only inputs.
			# Linked cartridges may differ, but each device must own both of them;
			# when the shim finds it cannot, it asks for the relaunch handled in
			# np_run_session. If the paired artifact is absent, retain the
			# network-link core.
			if [ -n "$NETPLAY_SESSION" ] &&
			   [ "$NETPLAY_DUAL_DISABLE" != "1" ] &&
			   grep -q '^instanced_gambatte=1$' "$NETPLAY_SESSION" 2>/dev/null &&
			   [ -f "$DUAL_GAMBATTE_CORE" ]; then
				REAL_CORE="$DUAL_GAMBATTE_CORE"
				NETPLAY_DUAL_CORE=1
				NETPLAY_SERIAL_FALLBACK="$SERIAL_FALLBACK_MARKER"
				export NETPLAY_DUAL_CORE NETPLAY_SERIAL_FALLBACK
				CORE_NOTICE=paired
				DUAL_FALLBACK_CORE="$NETPLAY_CORE"
			elif [ -f "$NETPLAY_CORE" ]; then
				REAL_CORE="$NETPLAY_CORE"
				NETPLAY_COMPAT_CORE=1
				export NETPLAY_COMPAT_CORE
				CORE_NOTICE=netlink
			fi
			;;
		gpsp)
			if [ -f "$NETPLAY_CORE" ]; then
				REAL_CORE="$NETPLAY_CORE"
				NETPLAY_COMPAT_CORE=1
				export NETPLAY_COMPAT_CORE
				CORE_NOTICE=netlink
			fi
			;;
		mgba)
			if [ -n "$NETPLAY_SESSION" ] &&
			   [ "$NETPLAY_DUAL_DISABLE" != "1" ] &&
			   grep -q '^instanced_mgba=1$' "$NETPLAY_SESSION" 2>/dev/null &&
			   [ -f "$DUAL_MGBA_CORE" ]; then
				REAL_CORE="$DUAL_MGBA_CORE"
				NETPLAY_DUAL_CORE=1
				CORE_NOTICE=paired
				DUAL_FALLBACK_CORE="$NP/cores/override/${NETPLAY_SHIM_PLATFORM:-$PLATFORM}/gpsp_plus_libretro.so"
				# Without gpSP Plus there is nothing to demote to: stock
				# mGBA links nothing, so the pairing stands or fails.
				if [ -f "$DUAL_FALLBACK_CORE" ]; then
					NETPLAY_SERIAL_FALLBACK="$SERIAL_FALLBACK_MARKER"
					export NETPLAY_SERIAL_FALLBACK
				fi
				export NETPLAY_DUAL_CORE
			fi
			;;
		armgba|arq_gba)
			# armGBA's own Link Mode option picks the shim's path:
			# Separate carries its cable over netpacket, Together
			# shares inputs. The frontend's option file is settled
			# before the core loads, so read it here; the shim falls
			# back to the frontend variable, then to Separate.
			# arqGBA is armGBA renamed (spruce): the same option,
			# named arq_gba_link_mode, in arqGBA's own file.
			if [ -z "$NETPLAY_ARMGBA_LINK_MODE" ]; then
				for _opt in \
					"$SDCARD_PATH/RetroArch/.retroarch/config/arqGBA/arqGBA.opt" \
					"$SDCARD_PATH/RetroArch/.retroarch/config/armGBA/armGBA.opt" \
					"$SDCARD_PATH/RetroArch/.retroarch/retroarch-core-options.cfg"; do
					[ -f "$_opt" ] || continue
					NETPLAY_ARMGBA_LINK_MODE="$(sed -n -e 's/^arq_gba_link_mode *= *"\(.*\)".*/\1/p' \
						-e 's/^armgba_link_mode *= *"\(.*\)".*/\1/p' "$_opt" | head -n 1)"
					[ -n "$NETPLAY_ARMGBA_LINK_MODE" ] && break
				done
				[ -n "$NETPLAY_ARMGBA_LINK_MODE" ] && export NETPLAY_ARMGBA_LINK_MODE
			fi
			;;
	esac
	if [ "$NETPLAY_DUAL_CORE" != "1" ] && [ -n "$NETPLAY_SESSION" ] &&
	   grep -q "^compat_core\.$CORE_ID=1$" "$NETPLAY_SESSION" 2>/dev/null &&
	   [ -f "$COMPAT_CORE" ]; then
		REAL_CORE="$COMPAT_CORE"
		NETPLAY_COMPAT_CORE=1
		export NETPLAY_COMPAT_CORE
		CORE_NOTICE=compatibility
		echo "[netplay] installed cores differ; using compatibility core for $RUN_NAME" >&2
	fi

	# If negotiation found no common fallback (including when the option is
	# off), retain the installed core but tell the player that determinism is
	# no longer assured. A selected compatibility artifact missing at launch is
	# treated the same way: it is unexpected, but warning and continuing is the
	# requested UX.
	#
	# The paired core is chosen for what it is, not because two builds
	# disagreed, so a compatibility verdict about the ordinary gambatte must not
	# relabel it.
	if [ "$NETPLAY_DUAL_CORE" != "1" ] && [ -n "$NETPLAY_SESSION" ] &&
	   grep -q "^compat_core\.$CORE_ID=1$" "$NETPLAY_SESSION" 2>/dev/null &&
	   [ ! -f "$COMPAT_CORE" ]; then
		CORE_NOTICE=mismatch
		echo "[netplay] selected compatibility core missing; using installed core" >&2
	elif [ -z "$CORE_NOTICE" ] && [ -n "$NETPLAY_SESSION" ] &&
	     grep -q "^core_mismatch\.$CORE_ID=1$" "$NETPLAY_SESSION" 2>/dev/null; then
		CORE_NOTICE=mismatch
	fi

	if [ -n "$CORE_NOTICE" ]; then
		NETPLAY_CORE_NOTICE="$CORE_NOTICE"
		export NETPLAY_CORE_NOTICE
	fi
	NETPLAY_REAL_CORE="$REAL_CORE"
	export NETPLAY_REAL_CORE
}

# spruce's and Onion's RetroArch keep a save folder per core
# (sort_savefiles_enable), named after the core. A session that runs another
# core than the one the player launched (gpSP Plus or mGBA Dual for gpSP,
# Gambatte Dual for Gambatte) would find no save in its own folder, start the
# game fresh, and leave its progress where the player's core never looks.
# NextUI keeps one folder per system and needs none of this.

# The folder RetroArch names after a firmware core: spruce's own table when
# there is one, else the library names of the cores Netplay routes from.
np_core_save_folder() {
	_f=$(basename "$1")
	_cm=$SDCARD_PATH/spruce/scripts/emu/lib/core_mappings.sh
	if [ -f "$_cm" ]; then
		_d=$( . "$_cm" >/dev/null 2>&1; get_core_folder "$_f" 2>/dev/null )
		case "$_d" in ''|UNKNOWN) ;; *) echo "$_d"; return 0 ;; esac
	fi
	case "${_f%_libretro.so}" in
		fceumm) echo FCEUmm ;;
		snes9x) echo Snes9x ;;
		snes9x2005) echo "Snes9x 2005" ;;
		mednafen_supafaust) echo Supafaust ;;
		picodrive) echo PicoDrive ;;
		genesis_plus_gx) echo "Genesis Plus GX" ;;
		pcsx_rearmed) echo PCSX-ReARMed ;;
		gpsp) echo gpSP ;;
		mgba) echo mGBA ;;
		armgba) echo armGBA ;;
		arq_gba) echo arqGBA ;;
		gambatte) echo Gambatte ;;
		tgbdual) echo "TGB Dual" ;;
		gearsystem) echo Gearsystem ;;
		race) echo RACE ;;
		mednafen_wswan) echo "Beetle WonderSwan" ;;
		*) return 1 ;;
	esac
}

# The value of KEY in a RetroArch config, quotes removed.
np_ra_cfg_value() {
	sed -n "s/^$2[[:space:]]*=[[:space:]]*\"\{0,1\}\([^\"]*\)\"\{0,1\}[[:space:]]*\$/\1/p" "$1" 2>/dev/null | tail -n 1
}

# Usage: np_save_cfg PLAYER_CORE SESSION_CORE ROM [RetroArch arguments...]
# When the session's core is not the player's, writes a RetroArch config that
# points saves at the player's core's folder, and prints its path. Prints
# nothing when the cores match or saves are not sorted by core. A guest's save
# RAM is hidden from the frontend by the shim, so this never lets a guest
# write the player's save.
np_save_cfg() {
	_pc=$1; _sc=$2; _rom=$3; shift 3
	[ -n "$_pc" ] && [ -n "$_sc" ] || return 0
	[ "$(basename "$_pc")" != "$(basename "$_sc")" ] || return 0
	_cfg=; _prev=
	for _a in "$@"; do
		[ "$_prev" = "--config" ] && _cfg=$_a
		_prev=$_a
	done
	if [ -z "$_cfg" ]; then
		for _c in "${HOME:-/nonexistent}/.retroarch/retroarch.cfg" \
			"$SDCARD_PATH/RetroArch/.retroarch/retroarch.cfg"; do
			[ -f "$_c" ] && { _cfg=$_c; break; }
		done
	fi
	[ -n "$_cfg" ] && [ -f "$_cfg" ] || return 0
	[ "$(np_ra_cfg_value "$_cfg" sort_savefiles_enable)" = true ] || return 0
	[ "$(np_ra_cfg_value "$_cfg" sort_savefiles_by_content_enable)" != true ] || return 0
	[ "$(np_ra_cfg_value "$_cfg" savefiles_in_content_dir)" != true ] || return 0
	_root=$(np_ra_cfg_value "$_cfg" savefile_directory)
	case "$_root" in /*) _root=${_root%/} ;; *) return 0 ;; esac
	_folder=$(np_core_save_folder "$_pc") || _folder=
	if [ -z "$_folder" ]; then
		# A core neither table knows: the folder with this game's newest save.
		_stem=$(basename "$_rom"); _stem=${_stem%.*}
		_newest=
		for _s in "$_root"/*/"$_stem".*; do
			[ -f "$_s" ] || continue
			{ [ -z "$_newest" ] || [ "$_s" -nt "$_newest" ]; } && _newest=$_s
		done
		[ -n "$_newest" ] || return 0
		_folder=$(basename "$(dirname "$_newest")")
	fi
	_out=${NETPLAY_RA_SAVES_CFG:-/tmp/netplay/ra-saves.cfg}
	mkdir -p "$_root/$_folder" "$(dirname "$_out")" 2>/dev/null || return 0
	{
		echo "# Netplay: this game's saves stay with the core the player launched."
		echo "savefile_directory = \"$_root/$_folder\""
		echo 'sort_savefiles_enable = "false"'
	} > "$_out" || return 0
	echo "[netplay] saves from $_folder, the player's core's folder" >&2
	echo "$_out"
}

# Puts the shim at $SHIM_AS. Fails, leaving the caller to launch stock, when it
# cannot be staged.
np_stage_shim() {
	SHIM_DIR="$NP/cores"
	SHIM_AS="$SHIM_DIR/$CORE_NAME"
	mkdir -p "$SHIM_DIR"
	if [ ! -f "$SHIM_AS" ] || ! cmp -s "$SHIM" "$SHIM_AS"; then
		# Write beside the destination and rename, so a power loss or
		# overlapping launch can never leave the frontend loading a partially
		# copied shared object.
		SHIM_TMP="$SHIM_AS.tmp.$$"
		if ! cp "$SHIM" "$SHIM_TMP" || ! mv -f "$SHIM_TMP" "$SHIM_AS"; then
			rm -f "$SHIM_TMP"
			echo "[netplay] could not stage shim as $SHIM_AS, launching stock" >&2
			return 1
		fi
	fi
}

# The firmware's ordinary per-system log is truncated by every launch. In
# verbose mode, mirror the complete emulator process output into an immutable
# file so a crash is not erased by the rejoin attempt that follows it. Launches
# are grouped by game and session id, but never appended to one ambiguous
# stream: each process gets its own timestamp/role/pid file. A demotion relaunch
# is a second process and gets its own file for the same reason.
np_run_frontend() {
	ROM_PATH="$1"
	shift
	if [ "$VERBOSE_LOGS" = "1" ]; then
		GAME_NAME="$(basename "$ROM_PATH")"
		SAFE_GAME="$(printf '%s' "$GAME_NAME" | sed 's/[^A-Za-z0-9._-]/_/g')"
		[ -n "$SAFE_GAME" ] || SAFE_GAME=unknown-game
		SESSION_ID="$(sed -n 's/^session_id=//p' "$NETPLAY_SESSION" | head -n 1)"
		ROLE="$(sed -n 's/^role=//p' "$NETPLAY_SESSION" | head -n 1)"
		case "$SESSION_ID" in *[!0-9A-Fa-f]*|'') SESSION_ID=unknown-session ;; esac
		case "$ROLE" in host|client) ;; *) ROLE=unknown ;; esac
		LOG_DIR="$NETPLAY_LOGS/netplay-games/$SAFE_GAME/$SESSION_ID"
		STAMP="$(date +%Y%m%d-%H%M%S 2>/dev/null)"
		[ -n "$STAMP" ] || STAMP=unknown-time
		LOG_BASENAME="$LOG_DIR/$STAMP-$ROLE-$$"
		ARCHIVE_LOG="$LOG_BASENAME.log"
		LOG_SEQUENCE=1
		while [ -e "$ARCHIVE_LOG" ]; do
			ARCHIVE_LOG="$LOG_BASENAME-$LOG_SEQUENCE.log"
			LOG_SEQUENCE=$((LOG_SEQUENCE + 1))
		done
		FIFO="/tmp/netplay-frontend-log-$$"
		rm -f "$FIFO"
		if mkdir -p "$LOG_DIR" 2>/dev/null && mkfifo "$FIFO" 2>/dev/null; then
			tee "$ARCHIVE_LOG" < "$FIFO" &
			tee_pid=$!
			{
				echo "=== Netplay game process ==="
				echo "time=$STAMP platform=$PLATFORM role=$ROLE session=$SESSION_ID pid=$$"
				echo "rom=$ROM_PATH"
				echo "requested_core=$CORE"
				echo "real_core=$REAL_CORE"
				np_frontend "$@"
				rc=$?
				echo "=== process exited status=$rc ==="
			} > "$FIFO" 2>&1
			wait "$tee_pid" 2>/dev/null
			rm -f "$FIFO"
			return "$rc"
		fi
		rm -f "$FIFO"
	fi
	np_frontend "$@"
}

# The shim pins the CPU governor for the session and records what it replaced
# in this file. A clean exit restores it and removes the file; after a crash
# the file is still here, and this is the only thing left to put it back.
# That is why an armed session never execs the frontend: this shell outlives it.
CPU_RECORD=/tmp/netplay-cpu-restore
np_cpu_restore_after_crash() {
	[ -f "$CPU_RECORD" ] || return 0
	while read -r dir gov min; do
		case "$dir" in */cpufreq) ;; *) continue ;; esac
		[ -n "$gov" ] && echo "$gov" > "$dir/scaling_governor" 2>/dev/null
		[ -n "$min" ] && echo "$min" > "$dir/scaling_min_freq" 2>/dev/null
	done < "$CPU_RECORD"
	rm -f "$CPU_RECORD"
	echo "[netplay] restored CPU scaling after an unclean exit" >&2
}

# Runs the frontend, and once more on the GBA Link Cable when the shim asks:
# the session chose the Wireless Adapter, this game opened on it, and another
# player's game cannot use it (shim.c gba_cart_tick). The second run cannot
# ask again: on the cable there is nothing left to change.
np_run_frontend_gba() {
	GBA_CABLE_MARKER="/tmp/netplay-gba-cable.$$"
	rm -f "$GBA_CABLE_MARKER"
	NETPLAY_GBA_CABLE_MARKER=$GBA_CABLE_MARKER
	export NETPLAY_GBA_CABLE_MARKER
	np_run_frontend "$@"
	rc=$?
	unset NETPLAY_GBA_CABLE_MARKER
	if [ -f "$GBA_CABLE_MARKER" ]; then
		echo "[netplay] $(cat "$GBA_CABLE_MARKER" 2>/dev/null); relaunching on the Link Cable" >&2
		rm -f "$GBA_CABLE_MARKER"
		NETPLAY_GBA_PORT=cable
		NETPLAY_CORE_NOTICE=gba-cable
		export NETPLAY_GBA_PORT NETPLAY_CORE_NOTICE
		np_run_frontend "$@"
		rc=$?
	fi
	return "$rc"
}

np_run_session() {
	# This happens once per game launch, before the first frontend attempt. A
	# paired-core fallback must not overwrite the original snapshot.
	if [ -n "$NETPLAY_SESSION" ] && [ -f "$NP/launcher/save-backup.sh" ]; then
		sh "$NP/launcher/save-backup.sh" "$1" ||
			echo "[netplay] could not back up original save for $1" >&2
	fi
	: "${NETPLAY_LOGS:=${USERDATA_PATH:-$SDCARD_PATH/.userdata/$PLATFORM}/logs}"
	VERBOSE_LOGS=0
	if [ -n "$NETPLAY_SESSION" ] &&
	   grep -q '^verbose_logs=1$' "$NETPLAY_SESSION" 2>/dev/null &&
	   command -v tee >/dev/null 2>&1; then
		VERBOSE_LOGS=1
	fi
	rm -f "$CPU_RECORD"

	if [ "$NETPLAY_DUAL_CORE" != "1" ]; then
		np_run_frontend_gba "$@"
		rc=$?
		np_cpu_restore_after_crash
		return "$rc"
	fi

	# Instanced link needs both devices to own both cartridges, and neither
	# device can know that until two running games have compared notes. The
	# paired core has no network Game Link of its own - it owns the cable
	# between its own two consoles - so a pairing that cannot be hosted here has
	# to become a different process running the net-enabled core. The shim
	# writes the marker and asks the frontend to shut down; we relaunch once,
	# with instancing off.
	#
	# Once, deliberately. The second attempt cannot ask for a third, so a bug in
	# the negotiation costs a reload rather than an unbreakable loop.
	rm -f "$SERIAL_FALLBACK_MARKER"
	np_run_frontend "$@"
	rc=$?
	if [ -f "$SERIAL_FALLBACK_MARKER" ]; then
		REASON="$(cat "$SERIAL_FALLBACK_MARKER" 2>/dev/null)"
		rm -f "$SERIAL_FALLBACK_MARKER"
		if [ -n "$DUAL_FALLBACK_CORE" ] && [ -f "$DUAL_FALLBACK_CORE" ]; then
			REAL_CORE="$DUAL_FALLBACK_CORE"
		else
			REAL_CORE="$RUN_CORE"
		fi
		echo "[netplay] instanced link declined (reason=$REASON); relaunching on $(basename "$REAL_CORE")" >&2
		NETPLAY_REAL_CORE="$REAL_CORE"
		NETPLAY_DUAL_DISABLE=1
		NETPLAY_CORE_NOTICE=serial-fallback
		NETPLAY_DUAL_CORE=
		unset NETPLAY_SERIAL_FALLBACK
		export NETPLAY_REAL_CORE NETPLAY_DUAL_DISABLE NETPLAY_CORE_NOTICE NETPLAY_DUAL_CORE
		np_run_frontend_gba "$@"
		rc=$?
	fi
	np_cpu_restore_after_crash
	return "$rc"
}
