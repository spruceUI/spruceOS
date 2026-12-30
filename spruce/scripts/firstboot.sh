#!/bin/sh

. /mnt/SDCARD/spruce/scripts/helperFunctions.sh
. /mnt/SDCARD/spruce/scripts/firstbootLaneCommon.sh
. /mnt/SDCARD/spruce/scripts/network/sshFunctions.sh
FIRSTBOOT_PACKAGE_PHASE_FLAG="firstboot_packages_extracting"

start_pyui_message_writer

flag_remove "first_boot_$(get_firstboot_key)"
log_message "Starting firstboot script on $PLATFORM"

SPRUCE_LOGO="/mnt/SDCARD/spruce/imgs/tree_sm_close_crop.png"
SPRUCE_VERSION="$(cat "/mnt/SDCARD/spruce/spruce")"
SPLORE_CART="/mnt/SDCARD/Roms/PICO8/-=☆ Launch Splore ☆=-.splore"
FIRSTBOOT_PRE_EXTRACT_SCREENS="$SPRUCE_LOGO|Installing spruce $SPRUCE_VERSION|5"
FIRSTBOOT_ARCHIVE_TOTAL=0
FIRSTBOOT_ARCHIVE_COMPLETED=0

cleanup_firstboot() {
    flag_remove "$FIRSTBOOT_PACKAGE_PHASE_FLAG"
}
trap cleanup_firstboot EXIT

show_firstboot_screen() {
    img="$1"
    text="$2"
    duration="${3:-5}"
    if [ "${SPRUCE_FIRSTBOOT_UI:-0}" = "1" ]; then
        case "$text" in
            "Check out the spruce wiki on our GitHub page for tips and FAQs!"*) ;;
            *) text="Sprucing up your device...\n${text}" ;;
        esac
    fi

    display_image_and_text "$img" 35 25 "$text" 75
    sleep "$duration"
}

run_firstboot_screen_table() {
    table_rows="$1"
    [ -n "$table_rows" ] || return 0

    printf '%s\n' "$table_rows" | while IFS='|' read -r img text duration; do
        [ -n "$img" ] || continue
        show_firstboot_screen "$img" "$text" "${duration:-5}"
    done
}

run_firstboot_intro_phase() {
    run_firstboot_screen_table "$FIRSTBOOT_PRE_EXTRACT_SCREENS"

    SSH_SERVICE_NAME=$(get_ssh_service_name)
    if [ "$SSH_SERVICE_NAME" = "dropbearmulti" ]; then
        log_message "Preparing SSH keys if necessary"
        dropbear_generate_keys &
    fi
}

log_firstboot_archive_status() {
    event="$1"
    label="$2"
    status="$3"
    extra_context="$4"
    percent="$(calculate_progress_percent "$FIRSTBOOT_ARCHIVE_COMPLETED" "$FIRSTBOOT_ARCHIVE_TOTAL")"

    log_message "Firstboot: archive_progress event=$event label=$label status=$status progress=${percent}% completed=$FIRSTBOOT_ARCHIVE_COMPLETED total=$FIRSTBOOT_ARCHIVE_TOTAL ${extra_context}"
}

show_firstboot_archive_progress() {
    firstboot_progress_show "$FIRSTBOOT_ARCHIVE_COMPLETED" "$FIRSTBOOT_ARCHIVE_TOTAL" "$SPRUCE_LOGO"
}

PORTMASTER_7Z="/mnt/SDCARD/App/PortMaster/portmaster.7z"
PORTMASTER_ROOT="/mnt/SDCARD/Persistent/portmaster"

# True when the bundled PortMaster is newer than the one under Persistent/.
# Versions are YYYY.MM.DD-HHMM, so plain sort order is version order. A missing
# installed version counts as older; a device that self-updated past the bundle
# is left alone.
firstboot_portmaster_bundle_is_newer() {
    [ -f "$PORTMASTER_7Z" ] || return 1
    bundle_ver="$(7zr e -so "$PORTMASTER_7Z" portmaster/PortMaster/version 2>/dev/null | tr -d '\r\n')"
    [ -n "$bundle_ver" ] || return 1
    installed_ver="$(cat "$PORTMASTER_ROOT/PortMaster/version" 2>/dev/null | tr -d '\r\n')"
    [ "$bundle_ver" != "$installed_ver" ] || return 1
    [ "$(printf '%s\n%s\n' "$installed_ver" "$bundle_ver" | sort | tail -n1)" = "$bundle_ver" ]
}

# Lay the bundled PortMaster/ tree over an existing install - the same thing
# pugwash's self-update does with upstream's PortMaster.zip - so an update
# leaves every device on the bundled version whether or not it ever had WiFi.
# Everything outside PortMaster/ (the Python runtime) is unchanged since the
# tar.gz days, so only that subtree is written. config/ is skipped: it holds the
# user's theme, release channel and warning timers, and upstream's zip does not
# carry it either. libs/ (installed runtimes), autoinstall/ and the logs are
# not in the archive beyond placeholders, so they survive untouched.
#
# Stale modules from the old pylibs/ are left behind rather than rmtree'd
# first: a failed extraction would otherwise leave no pylibs at all, and an
# unused file that upstream renamed away harms nothing. A pylibs.zip left by a
# self-update that never got its follow-up launch IS removed - it is older than
# what was just written, and launch.sh would unpack it over the new tree.
run_firstboot_portmaster_overlay() {
    log_location="/mnt/SDCARD/Saves/spruce/portmaster_extract.log"
    log_firstboot_archive_status "ARCHIVE_BEGIN" "PortMaster" "start" "archive=portmaster.7z mode=overlay"

    7zr x -y -scsUTF-8 -o"/mnt/SDCARD/Persistent/" "$PORTMASTER_7Z" \
        portmaster/PortMaster -x'!portmaster/PortMaster/config' >>"$log_location" 2>&1
    rc=$?
    if [ "$rc" -eq 0 ]; then
        rm -f "$PORTMASTER_ROOT/PortMaster/pylibs.zip"
        chmod -R +x "$PORTMASTER_ROOT/PortMaster" 2>/dev/null
    fi

    FIRSTBOOT_ARCHIVE_COMPLETED=$((FIRSTBOOT_ARCHIVE_COMPLETED + 1))
    show_firstboot_archive_progress

    if [ "$rc" -eq 0 ]; then
        log_firstboot_archive_status "ARCHIVE_RESULT" "PortMaster" "success" "archive=portmaster.7z mode=overlay rc=$rc"
    else
        log_firstboot_archive_status "ARCHIVE_RESULT" "PortMaster" "failed" "archive=portmaster.7z mode=overlay rc=$rc"
    fi
    return "$rc"
}

plan_firstboot_archive_totals() {
    PORTMASTER_ARCHIVE_COUNT=0
    if [ "$DEVICE_SUPPORTS_PORTMASTER" = "true" ] && [ -f "$PORTMASTER_7Z" ]; then
        if [ ! -d "$PORTMASTER_ROOT" ] || firstboot_portmaster_bundle_is_newer; then
            PORTMASTER_ARCHIVE_COUNT=1
        fi
    fi

    SCUMMVM_ARCHIVE_COUNT=0
    if [ -f "$SCUMMVM_7Z" ]; then
        SCUMMVM_ARCHIVE_COUNT=$((SCUMMVM_ARCHIVE_COUNT + 1))
    fi
    [ -f "$SCUMMVM_DIR/scummvm_extra.7z" ] && SCUMMVM_ARCHIVE_COUNT=$((SCUMMVM_ARCHIVE_COUNT + 1))
    [ -f "$SCUMMVM_DIR/scummvm_theme.7z" ] && SCUMMVM_ARCHIVE_COUNT=$((SCUMMVM_ARCHIVE_COUNT + 1))
    if [ "$PLATFORM" = "MiyooMini" ] && [ -f "$SCUMMVM_DIR/scummvm_mini_plugins.7z" ]; then
        SCUMMVM_ARCHIVE_COUNT=$((SCUMMVM_ARCHIVE_COUNT + 1))
    fi

    ADVMAME_ARCHIVE_COUNT=0
    if [ -n "$ADVMAME_7Z" ] && [ -f "$ADVMAME_7Z" ]; then
        ADVMAME_ARCHIVE_COUNT=1
    fi

    FIRSTBOOT_THEME_ARCHIVE_TOTAL="$(firstboot_progress_count_archives_matching "/mnt/SDCARD/Themes" '*.7z')"
    FIRSTBOOT_PREMENU_ARCHIVE_TOTAL="$(firstboot_progress_count_archives_matching "/mnt/SDCARD/spruce/archives/preMenu" '*.7z')"
    FIRSTBOOT_PRECMD_ARCHIVE_TOTAL="$(firstboot_progress_count_archives_matching "/mnt/SDCARD/spruce/archives/preCmd" '*.7z')"
    FIRSTBOOT_ARCHIVE_TOTAL=$((PORTMASTER_ARCHIVE_COUNT + SCUMMVM_ARCHIVE_COUNT + ADVMAME_ARCHIVE_COUNT + FIRSTBOOT_THEME_ARCHIVE_TOTAL + FIRSTBOOT_PREMENU_ARCHIVE_TOTAL + FIRSTBOOT_PRECMD_ARCHIVE_TOTAL))
}

run_firstboot_archive_extract() {
    archive_path="$1"
    dest_dir="$2"
    log_location="$3"
    label="$4"

    [ -f "$archive_path" ] || return 0

    archive_name="$(basename "$archive_path")"
    log_firstboot_archive_status "ARCHIVE_BEGIN" "$label" "start" "archive=$archive_name"
    SPRUCE_SUPPRESS_EXTRACT_PROGRESS_UI=1 extract_7z_with_progress "$archive_path" "$dest_dir" "$log_location" "$label"
    rc=$?
    FIRSTBOOT_ARCHIVE_COMPLETED=$((FIRSTBOOT_ARCHIVE_COMPLETED + 1))
    show_firstboot_archive_progress

    if [ "$rc" -eq 0 ]; then
        log_firstboot_archive_status "ARCHIVE_RESULT" "$label" "success" "archive=$archive_name rc=$rc"
    else
        log_firstboot_archive_status "ARCHIVE_RESULT" "$label" "failed" "archive=$archive_name rc=$rc"
    fi

    return "$rc"
}

# Only ever remove an archive that was actually unpacked. A damaged one, or one the
# card had no room for, is kept and tried again at the next first boot.
unpack_firstboot_archive() {
    [ -f "$1" ] || return 0
    if run_firstboot_archive_extract "$@"; then
        rm -f "$1"
    else
        log_message "Firstboot: keeping $1, extraction failed"
        return 1
    fi
}

run_firstboot_package_phase() {
    flag_add "$FIRSTBOOT_PACKAGE_PHASE_FLAG" --tmp
    SCUMMVM_DIR="/mnt/SDCARD/Emu/SCUMMVM"
    case "$PLATFORM" in
        "A30")       SCUMMVM_7Z="$SCUMMVM_DIR/scummvm_a30.7z" ;;
        "MiyooMini") SCUMMVM_7Z="$SCUMMVM_DIR/scummvm_mini.7z" ;;
        *)           SCUMMVM_7Z="$SCUMMVM_DIR/scummvm_64.7z" ;;
    esac

    ADVMAME_DIR="/mnt/SDCARD/Emu/ARCADE"
    ADVMAME_7Z=""
    case "$PLATFORM" in
        # Anbernic* is the whole XX line - every Anbernic platform we build for is
        # H700 aarch64, which is what the shipped advmame binary is. A platform
        # left out of this list simply skips AdvanceMAME and keeps its archive.
        "Brick" | "BrickOakMOSS" | "BrickPro" | "SmartPro" | "SmartProS" | "Zero28" | "Zero40" | "XU20" | "V90S" | "V20" | "Flip" | "Miniloong" | "Pixel2" | Anbernic*)
            ADVMAME_7Z="$ADVMAME_DIR/advmame.7z"
            ;;
    esac

    plan_firstboot_archive_totals

    log_firstboot_archive_status "ARCHIVE_PLAN" "all" "plan" "package_total=$((PORTMASTER_ARCHIVE_COUNT + SCUMMVM_ARCHIVE_COUNT + ADVMAME_ARCHIVE_COUNT)) theme_total=$FIRSTBOOT_THEME_ARCHIVE_TOTAL pre_menu_total=$FIRSTBOOT_PREMENU_ARCHIVE_TOTAL pre_cmd_total=$FIRSTBOOT_PRECMD_ARCHIVE_TOTAL"
    show_firstboot_archive_progress

    if [ "$DEVICE_SUPPORTS_PORTMASTER" = "true" ]; then
        mkdir -p /mnt/SDCARD/Persistent/
        if [ ! -d "$PORTMASTER_ROOT" ] ; then
            # Half an install would pass for a whole one at the next first boot
            unpack_firstboot_archive "$PORTMASTER_7Z" /mnt/SDCARD/Persistent/ /mnt/SDCARD/Saves/spruce/portmaster_extract.log "PortMaster" ||
                rm -rf "$PORTMASTER_ROOT"
        elif [ "$PORTMASTER_ARCHIVE_COUNT" -eq 1 ]; then
            log_message "Firstboot: PortMaster installed but older than the bundle, overlaying"
            if run_firstboot_portmaster_overlay; then
                rm -f "$PORTMASTER_7Z"
            else
                # The new version file may be in place already, and would stop the next try
                log_message "Firstboot: keeping $PORTMASTER_7Z, extraction failed"
                rm -f "$PORTMASTER_ROOT/PortMaster/version"
            fi
        elif [ -f "$PORTMASTER_7Z" ] && [ -z "$bundle_ver" ]; then
            log_message "Firstboot: keeping $PORTMASTER_7Z, its version can't be read"
        else
            log_message "Firstboot: PortMaster already installed and current, skipping archive extraction"
            rm -f "$PORTMASTER_7Z"
        fi
    fi

    for archive in "$SCUMMVM_7Z" "$SCUMMVM_DIR/scummvm_extra.7z" "$SCUMMVM_DIR/scummvm_theme.7z"; do
        unpack_firstboot_archive "$archive" "$SCUMMVM_DIR" /mnt/SDCARD/Saves/spruce/scummvm_extract.log "ScummVM"
    done
    if [ "$PLATFORM" = "MiyooMini" ]; then
        unpack_firstboot_archive "$SCUMMVM_DIR/scummvm_mini_plugins.7z" "$SCUMMVM_DIR" /mnt/SDCARD/Saves/spruce/scummvm_extract.log "ScummVM"
    fi
    chmod +x "$SCUMMVM_DIR"/scummvm.64 "$SCUMMVM_DIR"/scummvm.a30 "$SCUMMVM_DIR"/scummvm.mini "$SCUMMVM_DIR"/fixjoy 2>/dev/null

    # Empty on a platform that skips AdvanceMAME: its archive stays, as the card may later move to a
    # device that does want it.
    [ -z "$ADVMAME_7Z" ] ||
        unpack_firstboot_archive "$ADVMAME_7Z" "$ADVMAME_DIR" /mnt/SDCARD/Saves/spruce/advmame_extract.log "AdvanceMAME"

    chmod +x "$ADVMAME_DIR"/advmame 2>/dev/null

    log_firstboot_archive_status "PACKAGE_PHASE_STATUS" "package-phase" "complete" "completed=$FIRSTBOOT_ARCHIVE_COMPLETED"
    flag_remove "$FIRSTBOOT_PACKAGE_PHASE_FLAG"
}

run_firstboot_theme_phase() {
    # Themes are intentionally part of firstboot, but firstboot phase completion is not the
    # same thing as full boot completion. runtime.sh still owns the single closing UX once all
    # required foreground unpack work has finished cleanly, including the degraded-warning path.
    log_message "Firstboot: Running theme extraction phase before runtime-owned completion UX"

    if SPRUCE_FIRSTBOOT_UI="${SPRUCE_FIRSTBOOT_UI:-0}" \
        SPRUCE_FIRSTBOOT_ARCHIVE_TOTAL="$FIRSTBOOT_ARCHIVE_TOTAL" \
        SPRUCE_FIRSTBOOT_ARCHIVE_COMPLETED="$FIRSTBOOT_ARCHIVE_COMPLETED" \
        /mnt/SDCARD/spruce/scripts/archiveUnpacker.sh firstboot_theme_phase; then
        return 0
    fi

    log_message "Firstboot: Theme extraction phase completed with warnings; continuing to wrap-up."
    return 2
}

run_firstboot_wrapup_firmware_notice() {
    if command -v A30_notify_about_FW_update_if_needed >/dev/null 2>&1; then
        A30_notify_about_FW_update_if_needed
    fi
}

run_firstboot_wrapup_splore_launcher() {
    if [ ! -f "$SPLORE_CART" ]; then
        touch "$SPLORE_CART" && log_message "firstboot.sh: created $SPLORE_CART"
    else
        log_message "firstboot.sh: $SPLORE_CART already found."
    fi
}

run_firstboot_wrapup_pyui_compile() {
    # Not with -O: that writes .opt-1.pyc files, which only a python started with -O reads.
    "$(get_python_path)" -m compileall -q /mnt/SDCARD/App/PyUI/main-ui/
}

run_firstboot_wrapup_phase() {
    run_firstboot_wrapup_firmware_notice
    run_firstboot_wrapup_splore_launcher
    run_firstboot_wrapup_pyui_compile
}

# First: the firstboot flag is already gone, so an abort further on must not skip it.
device_patch_firmware_boot
run_firstboot_intro_phase
run_firstboot_package_phase
run_firstboot_theme_phase
theme_phase_rc=$?
case "$theme_phase_rc" in
    0) ;;
    2) ;;
    *) exit "$theme_phase_rc" ;;
esac
run_firstboot_wrapup_phase

log_message "Finished firstboot script"
if [ "$theme_phase_rc" -eq 2 ]; then
    exit 2
fi
