#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

# Requires globals:
#   ROM_FILE
#   PLATFORM
#   EMU_JSON_PATH
#   LD_LIBRARY_PATH
#   PATH
#
# Provides:
#   extract_game_dir
#   is_retroarch_port
#   set_port_abxy_scheme
#   run_port
$SPRUCE_ROOT/spruce/scripts/asound-setup.sh $SPRUCE_ROOT/Saves/flip/home
extract_game_dir(){
    # long-term come up with better method.
    # this is short term for testing
    gamedir_line=$(grep "^GAMEDIR=" "$ROM_FILE")
    # If gamedir_name ends with a slash, remove the slash
    gamedir_line="${gamedir_line%/}"
    # Extract everything after the last '/' in the GAMEDIR line and assign it to game_dir
    game_dir="${PORTS_DIR:-$SPRUCE_ROOT/Roms/ports}/${gamedir_line##*/}"
    # If game_dir ends with a quote, remove the quote
    echo "${game_dir%\"}"
}

is_retroarch_port() {
    grep -q "retroarch" "$ROM_FILE"
}

set_port_abxy_scheme() {
    rm "$PM_DIR/gamecontrollerdb.txt"

    # try to get a controller mode override first
    PORT_CONTROL=$(jq -r --arg game "$GAME" ".menuOptions.controlMode.overrides[\$game]" "$EMU_JSON_PATH")

    # if that returns empty or literal null, fall back to selection for the whole PORTS system.
    if [ -z "$PORT_CONTROL" ] || [ "$PORT_CONTROL" = "null" ]; then
	    PORT_CONTROL="$(jq -r '.menuOptions.controlMode.selected' "$EMU_JSON_PATH")"
    fi

    # apply that selection
    if [ "$PORT_CONTROL" = "X360" ]; then
        cp "$SPRUCE_ROOT/Emu/PORTS/gamecontrollerdb_360.txt" "$PM_DIR/gamecontrollerdb.txt"
    else
        cp "$SPRUCE_ROOT/Emu/PORTS/gamecontrollerdb_nintendo.txt" "$PM_DIR/gamecontrollerdb.txt"
    fi

    # Neither db above has an entry for the Anbernic XX pad, and adding one
    # would not work: every model on the line reports the same GUID and name,
    # so a single row cannot get the triggers right on both the stick and the
    # stickless halves. AnbernicXXCommon.cfg already selects the correct map by
    # BASEOS_TARGET - pass it through the env hint instead, which SDL applies
    # after the db file and so wins. No-op on every other device.
    #
    # The two conventions line up with the two db files: the 360 file is the
    # stock SDL db, where "a" is the South button, and the nintendo file is the
    # same db with a/b and x/y swapped so "a" is the button marked A.
    if [ "$PORT_CONTROL" = "X360" ]; then
        export_sdl_gamecontroller_map positional
    else
        export_sdl_gamecontroller_map
    fi

    # RG351P: the db's stock OSH PB row is label-named (a = East = marked A),
    # the opposite of the convention the two db files assume. Swap in the row
    # just exported for this Controller Mode so _FILE readers agree with the env.
    if [ "$PLATFORM" = "RG351P" ] && [ -n "$SDL_GAMECONTROLLERCONFIG" ]; then
        _db="$PM_DIR/gamecontrollerdb.txt"
        grep -v '^03000000091200000031000011010000,' "$_db" > "$_db.tmp" 2>/dev/null
        printf '%s\n' "$SDL_GAMECONTROLLERCONFIG" >> "$_db.tmp" && mv "$_db.tmp" "$_db"
        unset _db
    fi
}

run_port() {
    log_message "Running port on $PLATFORM w/ ($PLATFORM_ARCHITECTURE)"

    # Flip only: a port may live on the second card.
    PORTS_DIR=$SPRUCE_ROOT/Roms/ports
    if [ "$PLATFORM" = "Flip" ]; then
        case "$ROM_FILE" in
            /media/sdcard1/*|"$(readlink -f /media/sdcard1 2>/dev/null)"/*)
                PORTS_DIR="$(dirname "$ROM_FILE")"
                ;;
        esac
    fi
    export PORTS_DIR

    device_prepare_for_ports_run

    # Setup variables
    export HOME="$SPRUCE_ROOT/Saves/flip/home"
    export LD_LIBRARY_PATH="$PORTS_LD_LIBRARY_PATH:$LD_LIBRARY_PATH"
    export LC_ALL=C

    export XDG_DATA_HOME="$SPRUCE_ROOT/Persistent/portmaster/"
    PM_DIR="$SPRUCE_ROOT/Persistent/portmaster/PortMaster"
    export PATH="$SPRUCE_ROOT/spruce/flip/bin/:$PATH"

    set_port_abxy_scheme
    if is_retroarch_port; then
        log_message "Launching RA port $ROM_FILE"
        cd $SPRUCE_ROOT/RetroArch/
        "$ROM_FILE" > $SPRUCE_ROOT/Saves/spruce/port.log 2>&1 &
    else
        mount -o bind \
            $SPRUCE_ROOT/Persistent/portmaster/bin/python3.10 \
            $SPRUCE_ROOT/Persistent/portmaster/bin/python

        log_message "PORTS_DIR: $PORTS_DIR, HOME=$HOME, LD_LIBRARY_PATH=$LD_LIBRARY_PATH, PATH=$PATH"
        # "&>" is bash-only. This script is #!/bin/sh, and on the Debian-based
        # dArkMoss that is dash, which parses it as two commands: the port
        # backgrounded, then a separate backgrounded null command holding the
        # redirect. $! then captured that null command, which exits at once, so
        # the wait below returned immediately, run_port returned, and
        # principal.sh brought PyUI back up on top of a still-running port -
        # the UI and the port fighting over the display. Measured: under dash
        # the wait returned in 0s, under bash in the full 8s.
        setsid "$ROM_FILE" > $SPRUCE_ROOT/Saves/spruce/port.log 2>&1 &
        SID=$!
        echo "$SID" > /tmp/last_port_sid
        wait "$SID"
        rm -f /tmp/last_port_sid
    fi

    device_cleanup_after_ports_run
}

run_A30_port() {

    # ensure the A30 RA config is available
    . $SPRUCE_ROOT/spruce/scripts/emu/lib/ra_functions.sh
    prepare_ra_config 2>/dev/null

    launch_script="$ROM_FILE"
    tmp_launch_script=""
    if is_retroarch_port; then
        tmp_launch_script=$(mktemp "${ROM_FILE}.a30.XXXXXX") || {
            log_message "Unable to create temporary A30 port launch script for $ROM_FILE"
            return 1
        }
        if ! sed -E '
            /^[[:space:]]*#/! {
                /[[:space:]](-c|--config)(=|[[:space:]])/! s#(^[[:space:]]*|[;&|][[:space:]]*)(exec[[:space:]]+)?([^[:space:];|&]*/)?retroarch([[:space:]]|$)#\1\2'"$SPRUCE_ROOT"'/RetroArch/ra32.a30 -c '"$SPRUCE_ROOT"'/Saves/ra-configs/retroarch-A30.cfg\4#
            }
        ' "$ROM_FILE" > "$tmp_launch_script"; then
            log_message "Unable to rewrite RetroArch invocation in $ROM_FILE for A30"
            rm -f "$tmp_launch_script"
            return 1
        fi
        launch_script="$tmp_launch_script"
    fi

    cd $SPRUCE_ROOT/Roms/A30PORTS
    /bin/sh "$launch_script"
    rm -f "$tmp_launch_script" 2>/dev/null
}
