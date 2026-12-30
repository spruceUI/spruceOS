#!/bin/sh

# mnt "/mnt/SDCARD/spruce/scripts/whte_rbt.obj"
# >access security
# access: PERMISSION DENIED.
# >access security grid
# access: PERMISSION DENIED.
# >access main security grid
# access: PERMISSION DENIED.

. /mnt/SDCARD/spruce/scripts/helperFunctions.sh
. /mnt/SDCARD/spruce/scripts/runtimeHelper.sh
. /mnt/SDCARD/spruce/scripts/boot/pyui_prestart.sh

WIKI_ICON="/mnt/SDCARD/spruce/imgs/book.png"
HAPPY_ICON="/mnt/SDCARD/spruce/imgs/smile.png"
SPRUCE_ICON="/mnt/SDCARD/spruce/imgs/tree_sm_close_crop.png"

[ "$LED_PATH" != "not applicable" ] && echo mmc0 > "$LED_PATH"/trigger 2>/dev/null

export HOME="/mnt/SDCARD"

# A shutdown is in progress and init respawned us. Leave immediately - before
# rotate_logs, which would destroy the log of the shutdown, and long before
# read_only_check, which would remount the card read-write and undo the clean
# unmount save_poweroff.sh just performed.
if flag_check "shutting_down"; then
    exit 0
fi

prestart_pyui
rotate_logs
log_file="/mnt/SDCARD/Saves/spruce/spruce.log" # Resetting log file location
log_message "---------Starting up---------"
write_device_info

run_sd_card_fix_if_triggered    # do this before anything else
device_init_prepare

# Extra cores stay up through the boot; the first set_smart offlines them.
boot_performance=
if ! flag_check "setting_cpu" && set_performance --no-offline; then
    boot_performance=--boot-performance
fi
read_ahead_pyui_files
# Roms/PORTS -> Roms/ports on the first boot after an install/update; before device_init.
if [ -f /mnt/SDCARD/spruce/flags/ports_PORTS_migration ]; then
    . /mnt/SDCARD/spruce/scripts/ports_migration.sh
    migrate_ports_dir
fi
# HOME is shared by every device on the card; the device that needs one writes it in device_init.
rm -f "$HOME/.asoundrc"
json_recover "$SYSTEM_JSON"
json_recover /mnt/SDCARD/Saves/spruce/spruce-config.json
device_init
# After device_init, which may swap the C library; awaited with its jobs, before the frontend.
manage_ds_bootmenu_stubs &
DEVICE_INIT_WAIT_PIDS="$DEVICE_INIT_WAIT_PIDS $!"
ensure_dev_shm
ensure_dev_fd
battery_snapshot boot &
restore_volume_after_audio_service &
# WiFi and RAOfflineProxy start after the menu's first frame (boot/after_first_frame.sh),
# or below, on boots that run something else first.

# Flag cleanup
flag_remove "log_verbose" &
flag_remove "low_battery" &
flag_remove "in_menu" &

unstage_archives_wanted
check_and_handle_firmware_app &
check_and_hide_update_app &
randomize_theme_if_requested &

# firstboot.sh owns onboarding and firstboot-required phases, but runtime owns the single
# closing UX because only runtime knows when every required foreground unpack step has
# finished. firstboot may return success, warning, or failure; runtime chooses the closing
# UX accordingly. "Happy gaming" should remain first-boot-only and appear once.
if flag_check "first_boot_$(get_firstboot_key)"; then
    boot_performance=
    start_boot_jobs "first boot"
    wait_device_init_jobs   # firstboot.sh puts a PyUI on screen
    SPRUCE_FIRSTBOOT_UI=1 "/mnt/SDCARD/spruce/scripts/firstboot.sh"
    firstboot_rc="$?"

    if [ "$firstboot_rc" -eq 0 ] || [ "$firstboot_rc" -eq 2 ]; then
        foreground_unpack_ok=0
        if run_unpacker_foreground "firstboot foreground run" "1"; then
            foreground_unpack_ok=1
        fi

        if [ "$foreground_unpack_ok" -eq 1 ] || [ "$firstboot_rc" -eq 2 ]; then
            if [ "$foreground_unpack_ok" -ne 1 ] && [ "$firstboot_rc" -eq 2 ]; then
                log_message "Firstboot: Showing warning completion UX despite foreground unpack result because firstboot returned warning."
            fi
            display_image_and_text "$WIKI_ICON" 35 25 "Check out the spruce wiki on our GitHub page for tips and FAQs!" 75
            sleep 3
            if [ "$firstboot_rc" -eq 2 ]; then
                display_image_and_text "$SPRUCE_ICON" 35 25 "Spruce setup completed with warnings.\nSome themes may need attention." 75
            else
                display_image_and_text "$HAPPY_ICON" 35 25 "Happy gaming.........." 75
            fi
            sleep 3
        else
            log_message "Firstboot: Skipping completion UX because foreground unpack did not finish cleanly."
        fi
    else
        log_message "Firstboot: firstboot.sh returned non-zero; skipping completion UX."
    fi
elif archives_queued; then
    cancel_pyui_prestart
    boot_performance=
    run_unpacker_foreground "foreground run" "0"
    start_boot_jobs "unpacked"
fi

# Run upgrade scripts on first boot after PC installer (or if flag was left by a failed restore)
if flag_check "run_upgrades"; then
    boot_performance=
    start_boot_jobs "upgrades"
    log_message "run_upgrades flag detected, running upgrade scripts"
    run_upgrade_scripts
    flag_remove "run_upgrades"
fi

(
    /mnt/SDCARD/spruce/scripts/set_up_swap.sh || true
    /mnt/SDCARD/spruce/scripts/enable_zram.sh || true
) &

# Not awaited: the first menu frame does not need the watchdogs up.
launch_startup_watchdogs &

# check whether to auto-resume into a game
if flag_check "save_active"; then
    # A game comes first, so start now: the proxy gets the resume setup as a head start
    start_boot_jobs "auto-resume"
    if auto_resume_game; then
        log_message "Auto Resume contract: staged intent in runtime helper; principal.sh owns execution."
    else
        log_message "Auto Resume contract: staging failed; continuing with normal runtime/menu path."
    fi
    flag_remove "save_active"
else
    log_message "Auto Resume skipped (no save_active flag)"
fi

update_checker &

# Set up the boot_to action prior to getting into the principal loop
set_up_boot_action

# Nothing from device_init may still be touching the display or the LEDs under the frontend.
# PyUI waits for the display itself; a game staged to run first does not.
if [ -f /tmp/cmd_to_run.sh ]; then
    cancel_pyui_prestart
    start_boot_jobs "game first"
    wait_device_init_jobs
else
    wait_device_init_jobs --except-display
fi
# In case PyUI never draws its first frame
( sleep 20; start_boot_jobs "no first frame after 20 s" ) &

# start main loop
log_message "Starting main loop"
/mnt/SDCARD/spruce/scripts/principal.sh ${boot_performance:+"$boot_performance"}
