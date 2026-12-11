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

ensure_rom_folder() {
    _rom_system="$1"
    _rom_dir="/mnt/SDCARD/Roms/$_rom_system"

    if [ ! -d "$_rom_dir" ]; then
        if mkdir -p "$_rom_dir"; then
            log_message "$TARGET_VERSION: created ROM folder $_rom_dir"
        else
            log_message "$TARGET_VERSION: failed to create ROM folder $_rom_dir"
            _upgrade_warnings=1
        fi
    fi
}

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

# Move a core's saves or states into its arq folder. If the destination already
# exists, merge files without replacing anything. Same-name files from the old
# folder are preserved under recovered-from-armulators/ in the destination.
move_core_data_dir() {
    _source="$1"
    _destination="$2"

    [ -d "$_source" ] || [ -L "$_source" ] || return 0
    if [ ! -e "$_destination" ] && [ ! -L "$_destination" ]; then
        if mkdir -p "${_destination%/*}" && mv "$_source" "$_destination"; then
            log_message "4.7.1: moved $_source to $_destination"
            return 0
        fi
        log_message "4.7.1: failed to move $_source to $_destination"
        _upgrade_warnings=1
        return 1
    fi

    if [ ! -d "$_destination" ]; then
        _recovered="${_destination}.recovered-from-armulators"
        _suffix=1
        while [ -e "$_recovered" ] || [ -L "$_recovered" ]; do
            _recovered="${_destination}.recovered-from-armulators.$_suffix"
            _suffix=$((_suffix + 1))
        done
        if mv "$_source" "$_recovered"; then
            log_message "4.7.1: destination is not a directory; preserved $_source as $_recovered"
            return 0
        fi
        log_message "4.7.1: failed to preserve $_source beside non-directory $_destination"
        _upgrade_warnings=1
        return 1
    fi

    _file_list="$(mktemp /tmp/4.7.1-core-data.XXXXXX)" || {
        log_message "4.7.1: could not create file list for $_source"
        _upgrade_warnings=1
        return 1
    }
    if ! find "$_source" \( -type f -o -type l \) -print > "$_file_list"; then
        rm -f "$_file_list"
        log_message "4.7.1: could not enumerate files in $_source"
        _upgrade_warnings=1
        return 1
    fi

    while IFS= read -r _source_file; do
        [ -e "$_source_file" ] || [ -L "$_source_file" ] || continue
        _relative_path="${_source_file#"$_source"/}"
        _destination_file="$_destination/$_relative_path"

        if [ ! -e "$_destination_file" ] && [ ! -L "$_destination_file" ] &&
            mkdir -p "${_destination_file%/*}" && mv "$_source_file" "$_destination_file"; then
            continue
        fi

        _recovery_root="$_destination/recovered-from-armulators"
        _recovery_file="$_recovery_root/$_relative_path"
        _suffix=1
        while [ -e "$_recovery_file" ] || [ -L "$_recovery_file" ]; do
            _recovery_file="${_recovery_root}/${_relative_path}.recovered.$_suffix"
            _suffix=$((_suffix + 1))
        done
        if mkdir -p "${_recovery_file%/*}" && mv "$_source_file" "$_recovery_file"; then
            log_message "4.7.1: preserved conflicting file as $_recovery_file"
        else
            log_message "4.7.1: failed to move $_source_file from $_source"
            _upgrade_warnings=1
        fi
    done < "$_file_list"
    rm -f "$_file_list"

    find "$_source" -depth -type d -empty -exec rmdir {} \; 2>/dev/null
    if [ -d "$_source" ]; then
        log_message "4.7.1: some files remain in $_source; leaving them in place"
        _upgrade_warnings=1
    else
        log_message "4.7.1: merged $_source into $_destination"
    fi
}

migrate_core_data() {
    _old_folder="$1"
    _new_folder="$2"
    for _base in /mnt/SDCARD/Saves/saves /mnt/SDCARD/Saves/states; do
        move_core_data_dir "$_base/$_old_folder" "$_base/$_new_folder"
    done
}

# RetroArch stores core options and overrides together under
# config/<core>/<core>.*. Move that folder, preserving destination files, and
# rename core-named files such as the .opt and .cfg files for the new core.
migrate_retroarch_core_settings() {
    _old_dir="$1"
    _new_dir="$2"
    _ra_config="/mnt/SDCARD/RetroArch/.retroarch/config"

    [ -d "$_ra_config" ] || return 0
    move_core_data_dir "$_ra_config/$_old_dir" "$_ra_config/$_new_dir"
    move_core_data_dir "$_ra_config/remaps/$_old_dir" "$_ra_config/remaps/$_new_dir"

    _settings_dir="$_ra_config/$_new_dir"
    [ -d "$_settings_dir" ] || return 0
    for _old_setting in "$_settings_dir/$_old_dir."*; do
        [ -f "$_old_setting" ] || [ -L "$_old_setting" ] || continue
        _setting_suffix="${_old_setting#"$_settings_dir/$_old_dir"}"
        _new_setting="$_settings_dir/$_new_dir$_setting_suffix"
        if [ ! -e "$_new_setting" ] && [ ! -L "$_new_setting" ]; then
            if mv "$_old_setting" "$_new_setting"; then
                log_message "4.7.1: renamed RetroArch core setting to $_new_setting"
            else
                log_message "4.7.1: failed to rename RetroArch core setting $_old_setting"
                _upgrade_warnings=1
            fi
        else
            _recovered="$_new_setting.recovered-from-armulators"
            _suffix=1
            while [ -e "$_recovered" ] || [ -L "$_recovered" ]; do
                _recovered="$_new_setting.recovered-from-armulators.$_suffix"
                _suffix=$((_suffix + 1))
            done
            if mv "$_old_setting" "$_recovered"; then
                log_message "4.7.1: preserved conflicting RetroArch core setting as $_recovered"
            else
                log_message "4.7.1: failed to preserve RetroArch core setting $_old_setting"
                _upgrade_warnings=1
            fi
        fi
    done
}

# DSperate has its own per-device profiles with an explicit GBA save path.
# Update both shipped templates and installed copies so they follow the moved
# save directory after the core rename.
migrate_dsperate_gba_save_path() {
    for _cfg in /mnt/SDCARD/Emu/NDS/dsperate-configs/*.ini /mnt/SDCARD/Saves/dsperate/*.ini; do
        [ -f "$_cfg" ] || continue
        if ! grep -q 'gba_saves = /mnt/SDCARD/Saves/saves/armGBA' "$_cfg"; then
            continue
        fi
        if sed -i 's|gba_saves = /mnt/SDCARD/Saves/saves/armGBA|gba_saves = /mnt/SDCARD/Saves/saves/arqGBA|g' "$_cfg"; then
            log_message "4.7.1: updated DSperate GBA save path in $_cfg"
        else
            log_message "4.7.1: failed to update DSperate GBA save path in $_cfg"
            _upgrade_warnings=1
        fi
    done
}

# The last-core cache stores the save folder name for each ROM. Translate old
# arm* folder names so the first launch after the core rename is treated as the
# same core and does not prompt to transfer saves that were already migrated.
migrate_cached_core_names() {
    _cache_root="/mnt/SDCARD/Saves/spruce/last_core_run"
    [ -d "$_cache_root" ] || return 0

    _cache_list="$(mktemp /tmp/4.7.1-core-cache.XXXXXX)" || {
        log_message "4.7.1: could not create cache file list"
        _upgrade_warnings=1
        return 1
    }
    if ! find "$_cache_root" -type f -print > "$_cache_list"; then
        rm -f "$_cache_list"
        log_message "4.7.1: could not enumerate cached core names"
        _upgrade_warnings=1
        return 1
    fi

    while IFS= read -r _cache_file; do
        [ -f "$_cache_file" ] || continue
        _cached_core="$(cat "$_cache_file")"
        case "$_cached_core" in
            armGBA) _new_cached_core="arqGBA" ;;
            armNES) _new_cached_core="arqNES" ;;
            armSNES) _new_cached_core="arqSNES" ;;
            armN64) _new_cached_core="arqN64" ;;
            *) continue ;;
        esac

        _tmp="$(mktemp "${_cache_file}.tmp.XXXXXX")" || {
            log_message "4.7.1: could not create temporary file for $_cache_file"
            _upgrade_warnings=1
            continue
        }
        if cp -p "$_cache_file" "$_tmp" && printf '%s\n' "$_new_cached_core" > "$_tmp" && mv -f "$_tmp" "$_cache_file"; then
            log_message "4.7.1: migrated cached core name $_cached_core to $_new_cached_core in $_cache_file"
        else
            rm -f "$_tmp"
            log_message "4.7.1: failed to migrate cached core name in $_cache_file"
            _upgrade_warnings=1
        fi
    done < "$_cache_list"
    rm -f "$_cache_list"
}

migrate_core_name armgba arq_gba
migrate_core_name armnes arq_nes
migrate_core_name armsnes arq_snes
migrate_core_name armn64 arq_n64

migrate_core_data armGBA arqGBA
migrate_core_data armNES arqNES
migrate_core_data armSNES arqSNES
migrate_core_data armN64 arqN64
migrate_retroarch_core_settings armGBA arqGBA
migrate_retroarch_core_settings armNES arqNES
migrate_retroarch_core_settings armSNES arqSNES
migrate_retroarch_core_settings armN64 arqN64
migrate_dsperate_gba_save_path
migrate_cached_core_names

# A normal file overlay does not delete files removed from the package.
# Remove the retired core binaries and info files that survive file overlays.
remove_retired_core_files armgba
remove_retired_core_files armnes
remove_retired_core_files armnes_arcade
remove_retired_core_files armsnes
remove_retired_core_files armn64

ensure_rom_folder THOMSON
ensure_rom_folder ZX81

if [ "$_upgrade_warnings" -eq 0 ]; then
    log_message "Upgrade to version $TARGET_VERSION completed successfully"
else
    log_message "Upgrade to version $TARGET_VERSION completed with warnings"
fi
exit 0
