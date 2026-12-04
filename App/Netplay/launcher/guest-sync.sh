#!/bin/sh
#
# A guest syncs with its host again before each game (pre-launch.sh).
#
# A session grows as guests join (three or four players): the host decides
# the session's cores, compatibility cores and player count again for every
# guest that arrives, and a guest that joined earlier picks that up here, as
# joining did. Only for a guest whose host takes more than two players
# (host_multipeer=1, from joining); a failed sync launches the game with what
# this device already has.
#
# Expects NETPLAY_PAK, NETPLAY_STATE and PLATFORM (the Netplay platform).

_s="$NETPLAY_STATE/session"
grep -q '^role=client$' "$_s" 2>/dev/null || exit 0
grep -q '^host_multipeer=1$' "$_s" 2>/dev/null || exit 0
# Not over the internet: the room is two players, decided at joining, and the
# host's broker holds its room for the session link, so a sync would only
# retry and delay the game.
grep -q '^inet_room=.' "$_s" 2>/dev/null && exit 0
_bin="$NETPLAY_PAK/bin/$PLATFORM/netplay.elf"
[ -x "$_bin" ] || exit 0
# Netplay's own log folder first: in spruce's RetroArch launch LOGS_PATH is
# spruce's.
LOGS_PATH=${NETPLAY_LOGS:-${LOGS_PATH:-$NETPLAY_STATE/logs}}
: "${HOME:=$NETPLAY_STATE/home}"
export LOGS_PATH HOME
mkdir -p "$LOGS_PATH"
echo "== $(date '+%F %T') ctl sync (before a game)" >> "$LOGS_PATH/netplay-ctl.txt"
if ! (cd "$NETPLAY_PAK" && "$_bin" --ctl sync >> "$LOGS_PATH/netplay-ctl.txt" 2>&1); then
	echo "[netplay] sync with the host failed; launching with what this device has" >&2
fi
exit 0
