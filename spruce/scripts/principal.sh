#!/bin/sh

# Principal Script for Miyoo A30
#
# This script serves as the main control loop for the system. It operates as follows:
#
# Initializes by ensuring keymon is running
# Enters an infinite loop that:
#    a. Checks for and handles game switching if necessary
#    b. If not switching games, it runs the main UI
#    c. After UI closes, it either:
#       - Loads and runs a game
#       - Or executes a custom command
# Then the loop repeats, returning to the main UI
#
# Throughout this process, it monitors various system flags and
# responds accordingly, managing the overall system state.

# Source the helper functions
. /mnt/SDCARD/spruce/scripts/helperFunctions.sh
. /mnt/SDCARD/spruce/scripts/boot/pyui_prestart.sh

# A CPU mode change still in flight makes set_performance a no-op.
CPU_LOCK_WAIT_TICKS=30
CPU_LOCK_WAIT_TICK_S=0.05

wait_for_cpu_mode_change() {
    local ticks=0
    while flag_check "setting_cpu" && [ "$ticks" -lt "$CPU_LOCK_WAIT_TICKS" ]; do
        sleep "$CPU_LOCK_WAIT_TICK_S"
        ticks=$((ticks + 1))
    done
}

BOOT_TO_KEY='.menuOptions."System Settings".bootTo.selected'

# Games and ports only: PyUI starts those through an Emu launcher, apps with "cd".
capture_custom_boot_target() {
    grep -q '^chmod a+x "[^"]*/Emu/' /tmp/cmd_to_run.sh || return 0
    [ "$(get_config_value "$BOOT_TO_KEY" "spruceUI")" = "Set Custom..." ] || return 0
    if cp /tmp/cmd_to_run.sh "$CUSTOM_BOOT_FILE" && set_config_value "$BOOT_TO_KEY" "Custom"; then
        log_message "Custom boot target set: $(cat "$CUSTOM_BOOT_FILE")"
    else
        log_message "Custom boot target could not be saved."
    fi
}

while true; do
    log_message "Starting new loop of principal.sh"

    # A long task that crashed before "long_task.sh end" must not keep blocking
    # the idle shutdown.
    flag_remove "long_task"

    # Exit-to-stock: the boot session supervisor reads this flag after runtime
    # returns and hands the boot to the vendor UI. Without a supervisor above
    # us there is nothing to hand to, so the flag is only honoured under one.
    if [ -n "$SPRUCE_BOOT_SESSION" ] && flag_check "exit_to_stock"; then
        log_message "exit_to_stock flag present; leaving principal.sh for the boot session"
        cancel_pyui_prestart
        exit 0
    fi

    # A staged command runs without passing through launch.sh, so only it needs
    # the graphics cleanup here; launch.sh does its own before the menu.
    if [ -f /tmp/cmd_to_run.sh ]; then
        cancel_pyui_prestart
        stop_pyui_message_writer
    else
        kill_pyui_message_writer
    fi
    # Not awaited: the menu does not depend on the LEDs.
    ( enable_or_disable_rgb; set_rgb_in_menu ) &
    set_network_proxy

    if [ ! -f /tmp/cmd_to_run.sh ]; then
        flag_remove "lastgame"  # create in menu flag and remove last played game flag
        flag_add "in_menu" --tmp
        low_battery_check       # Check for the low_battery flag and warn user if so
        hide_or_unhide_AccentColor_app

        # On a normal boot runtime.sh already set Performance. On return from
        # a game or app, boost again until PyUI's first frame.
        if [ "${1:-}" != "--boot-performance" ] || flag_check "setting_cpu"; then
            wait_for_cpu_mode_change
            set_performance --no-offline
        fi
        prepare_for_pyui_launch

        log_activity_event "PyUI" "START" &
        /mnt/SDCARD/App/PyUI/launch.sh
        log_activity_event "PyUI" "STOP"

        post_pyui_exit

        flag_remove "in_menu"
    fi
    # Consume the boot handoff before any staged command can run or be rejected.
    set --

    # clear the FB to get rid of residual Loading or Iconfresh screen if present
    touch /tmp/fbdisplay_exit
    cat /dev/zero > /dev/fb0 2>/dev/null

    # When you select a game or app, MainUI writes that command to a temp file and closes itself.
    # This section handles what becomes of that temp file.
    if [ -f /tmp/cmd_to_run.sh ]; then
        is_autoresume_launch=0
        if flag_check "autoresume_staged"; then
            is_autoresume_launch=1
            if flag_check "autoresume_consumed"; then
                log_message "Auto Resume contract violation prevented: staged command already consumed once in this boot; removing duplicate /tmp/cmd_to_run.sh"
                rm -f /tmp/cmd_to_run.sh
                flag_remove "autoresume_staged"
                continue
            fi
            flag_add "autoresume_consumed" --tmp
        fi

        if [ ! -s /tmp/cmd_to_run.sh ]; then
            log_message "cmd_to_run rejected: empty or invalid file; removing and continuing to menu."
            rm -f /tmp/cmd_to_run.sh
            [ "$is_autoresume_launch" -eq 1 ] && flag_remove "autoresume_staged"
            continue
        fi

        if ! sh -n /tmp/cmd_to_run.sh >/dev/null 2>&1; then
            log_message "cmd_to_run rejected: syntax check failed; removing and continuing to menu."
            rm -f /tmp/cmd_to_run.sh
            [ "$is_autoresume_launch" -eq 1 ] && flag_remove "autoresume_staged"
            continue
        fi

        if [ "$is_autoresume_launch" -eq 1 ]; then
            log_message "Auto Resume consume start: staged file accepted by canonical launcher"
        else
            capture_custom_boot_target
        fi

        sync
        cmd="$(sed 's/[[:space:]]*$//' /tmp/cmd_to_run.sh)"
        log_activity_event "$cmd" "START"
        wait_for_cpu_mode_change
        set_performance # lead with this to speed up launching

        udpbcast -f /tmp/host_msg 2>/dev/null &
        touch /tmp/miyoo_inputd/enable_turbo_input 2>/dev/null # Enables turbo buttons in-game for Flip
        chmod a+x /tmp/cmd_to_run.sh
        cp /tmp/cmd_to_run.sh "$FLAGS_DIR/lastgame.lock" # set up autoresume
        # PyUI sets TZ only in its own environment; games start from here. Only the game
        # gets it, so this shell's log lines stay in UTC like the rest of the log.
        _tz="$(jq -r '.timezone // empty' /mnt/SDCARD/Saves/spruce/shared-system.json 2>/dev/null)"
        [ -n "$_tz" ] && [ -f "/mnt/SDCARD/spruce/zoneinfo/$_tz" ] || _tz=""
        log_message "Running: $cmd"
        if [ -n "$_tz" ]; then
            TZ=":/mnt/SDCARD/spruce/zoneinfo/$_tz" /tmp/cmd_to_run.sh >/dev/null 2>&1
        else
            /tmp/cmd_to_run.sh >/dev/null 2>&1
        fi
        cmd_exit_code=$?

        rm /tmp/cmd_to_run.sh
        if [ -f /tmp/cmd_to_run.sh ]; then
            rm -f /tmp/cmd_to_run.sh
            log_message "cmd_to_run cleanup required second removal attempt"
        fi
        rm /tmp/host_msg 2>/dev/null
        rm /tmp/miyoo_inputd/enable_turbo_input 2>/dev/null # Disables turbo buttons in menu for Flip
        killall -9 udpbcast 2>/dev/null

        if [ "$is_autoresume_launch" -eq 1 ]; then
            flag_remove "autoresume_staged"
            log_message "Auto Resume consume complete: launched once via principal, exit_code=$cmd_exit_code, staged artifact removed"
        fi

        log_activity_event "$cmd" "STOP"
        sync
    fi

    if flag_check "tmp_update_repair_attempted"; then
        flag_remove "tmp_update_repair_attempted"
        log_message ".tmp_update folder repair appears to have been successful. Removing tmp_update_repair_attempted flag."
    fi

    # Bring up network services and idlemon in case they were disabled in-game or otherwise toggled
    /mnt/SDCARD/spruce/scripts/idle_watchdog.sh &
    if wifi_available_on_device && [ "$(jq -r '.wifi // 0' "$SYSTEM_JSON")" -eq 1 ]; then
        /mnt/SDCARD/spruce/scripts/network/networkservices.sh &
    fi

done
