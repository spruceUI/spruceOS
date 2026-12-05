#!/bin/sh

TARGET_VERSION="4.7.1"

HELPER_FUNCTIONS="/mnt/SDCARD/spruce/scripts/helperFunctions.sh"
if [ -f "$HELPER_FUNCTIONS" ]; then
    . "$HELPER_FUNCTIONS"
else
    echo "Error: helperFunctions.sh not found, cannot proceed with the upgrade"
    exit 1
fi

_upgrade_warnings=0

# The arm* cores were replaced by arq* cores. Update saved emulator choices
# before removing the old binaries so config restore keeps selected cores and
# per-game overrides. This also keeps older installed configs coherent.
migrate_core_name() {
    _old_core="$1"
    _new_core="$2"

    for _cfg in /mnt/SDCARD/Saves/spruce/emu_backups/*.json /mnt/SDCARD/Emu/*/config.json; do
        [ -f "$_cfg" ] || continue

        jq -e --arg old "$_old_core" '
            (.default_emulator == $old) or
            any((.menuOptions // {}) | to_entries[];
                (.key | startswith("Emulator")) and
                ((.value.selected == $old) or
                 ((.value.options // []) | index($old) != null) or
                 any((.value.overrides // {}) | to_entries[]; .value == $old)))
        ' "$_cfg" >/dev/null 2>&1
        _status=$?
        case "$_status" in
            1) continue ;;
            0) ;;
            *)
                log_message "4.7.1: could not inspect core selections in $_cfg"
                _upgrade_warnings=1
                continue
                ;;
        esac

        _tmp="$(mktemp "${_cfg}.tmp.XXXXXX")" || {
            log_message "4.7.1: could not create temporary file for $_cfg"
            _upgrade_warnings=1
            continue
        }
        if cp -p "$_cfg" "$_tmp" && jq --arg old "$_old_core" --arg new "$_new_core" '
            if (.menuOptions | type) == "object" then
                .menuOptions |= with_entries(
                    if (.key | startswith("Emulator")) then
                        .value |= (
                            if (.options | type) == "array" then
                                .options |= map(if . == $old then $new else . end)
                            else . end |
                            if .selected == $old then .selected = $new else . end |
                            if (.overrides | type) == "object" then
                                .overrides |= map_values(if . == $old then $new else . end)
                            else . end
                        )
                    else . end
                )
            else . end |
            if .default_emulator == $old then .default_emulator = $new else . end
        ' "$_cfg" > "$_tmp" && mv -f "$_tmp" "$_cfg"; then
            log_message "4.7.1: migrated $_old_core selections to $_new_core in $_cfg"
        else
            rm -f "$_tmp"
            log_message "4.7.1: failed to migrate $_old_core selections in $_cfg"
            _upgrade_warnings=1
        fi
    done
}

remove_retired_core_files() {
    _core="$1"
    for _file in \
        "/mnt/SDCARD/RetroArch/.retroarch/cores/${_core}_libretro.so" \
        "/mnt/SDCARD/RetroArch/.retroarch/cores64/${_core}_libretro.so" \
        "/mnt/SDCARD/RetroArch/.retroarch/info/${_core}_libretro.info"; do
        [ -e "$_file" ] || [ -L "$_file" ] || continue
        if rm -f "$_file"; then
            log_message "4.7.1: removed retired core file $_file"
        else
            log_message "4.7.1: failed to remove retired core file $_file"
            _upgrade_warnings=1
        fi
    done
}

migrate_core_name armgba arq_gba
migrate_core_name armnes arq_nes
migrate_core_name armsnes arq_snes
migrate_core_name armn64 arq_n64

# A normal file overlay does not delete files removed from the package.
# Retire only the four replaced cores; armNES Arcade remains a separate core.
remove_retired_core_files armgba
remove_retired_core_files armnes
remove_retired_core_files armnes_arcade
remove_retired_core_files armsnes
remove_retired_core_files armn64

if [ "$_upgrade_warnings" -eq 0 ]; then
    log_message "Upgrade to version $TARGET_VERSION completed successfully"
else
    log_message "Upgrade to version $TARGET_VERSION completed with warnings"
fi
exit 0
