#!/bin/sh

. /mnt/SDCARD/spruce/scripts/helperFunctions.sh

BACKUP_DIR=/mnt/SDCARD/Saves/spruce
ICON_PATH="/mnt/SDCARD/spruce/imgs/backup.png"
BAD_IMG="/mnt/SDCARD/spruce/imgs/notfound.png"

##### FUNCTIONS #####

backup_emu_settings() {
    mkdir -p "/mnt/SDCARD/Saves/spruce/emu_backups"
    for config in /mnt/SDCARD/Emu/*/config.json; do
        emu_name="$(basename "$(dirname "$config")")"
        cp -f "$config" "/mnt/SDCARD/Saves/spruce/emu_backups/$emu_name.json"
        log_message "Backed up config.json for $emu_name"
    done
}

backup_spruce_config() {
    mkdir -p "/mnt/SDCARD/Saves/spruce/backups"
    cp -f "/mnt/SDCARD/Saves/spruce/spruce-config.json"  "/mnt/SDCARD/Saves/spruce/backups/spruce-config.json"
    log_message "Backed up spruce-config.json"
}

# py-ui-config.json ships with spruce, so an update replaces the settings PyUI saves in it
backup_pyui_settings() {
    jq '{gameSystemSortMode, gameSystemSortTypePrio, gameSystemSortBrandPrio, gameSystemSortYearPrio,
         gameSystemSortNamePrio, language, showAllGameSystems, showAmPm, syncTimeViaNetwork,
         turboDelayMs, use24HourClock} | with_entries(select(.value != null))' \
        "/mnt/SDCARD/App/PyUI/py-ui-config.json" | json_write "/mnt/SDCARD/Saves/spruce/backups/pyui-settings.json" &&
        log_message "Backed up PyUI settings"
}

backup_theme_configs() {
    local backup_root="/mnt/SDCARD/Saves/spruce/theme_backups"
    mkdir -p "$backup_root"

    for config in /mnt/SDCARD/Themes/*/config*json /mnt/SDCARD/Themes/*/igm.json; do
        # an unmatched glob expands to the pattern itself
        [ -f "$config" ] || continue
        theme_dir="$(dirname "$config")"
        theme_name="$(basename "$theme_dir")"

        mkdir -p "$backup_root/$theme_name"
        cp -f "$config" "$backup_root/$theme_name/"
        log_message "Backed up $(basename "$config") for $theme_name"
    done

    # Theme settings saved as default; ones that are gone must not come back from an older backup.
    rm -f "$backup_root"/*/config*.json.default
    for saved in /mnt/SDCARD/Themes/*/config*.json.default; do
        [ -f "$saved" ] || continue
        theme_name="$(basename "$(dirname "$saved")")"

        mkdir -p "$backup_root/$theme_name"
        cp -f "$saved" "$backup_root/$theme_name/"
        log_message "Backed up $(basename "$saved") for $theme_name"
    done

    for selected in /mnt/SDCARD/Themes/*/options/selected.json; do
        # an unmatched glob expands to the pattern itself
        [ -f "$selected" ] || continue
        theme_dir="$(dirname "$(dirname "$selected")")"
        theme_name="$(basename "$theme_dir")"

        mkdir -p "$backup_root/$theme_name/options"
        cp -f "$selected" "$backup_root/$theme_name/options/"
        log_message "Backed up options/selected.json for $theme_name"
    done
}


##### MAIN EXECUTION #####

log_message "----------Running Backup script----------"

# Disable idle/shutdown timer during backup
killall -q idlemon 2>/dev/null
killall -q idle_watchdog.sh 2>/dev/null

start_pyui_message_writer

display_image_and_text "$ICON_PATH" 25 25 "Backing up your spruce configs and files! Please wait.........." 75

# twinkle them lights
rgb_led lrm12b breathe FFFF00 2100 "-1" mmc0

# Create Saves/spruce directory and 'backups' subdirectory if they don't exist
mkdir -p "$BACKUP_DIR/backups"

# Set up logging
log_file="$BACKUP_DIR/spruceBackup.log"
> "$log_file"  # Empty out or create the log file
log_message "Created or verified spruce and backups directories"

# Get current timestamp
timestamp=$(date +"%Y%m%d_%H%M%S")
log_message "Starting backup process with timestamp: $timestamp"

# Replace zip_file with 7z_file
seven_z_file="$BACKUP_DIR/backups/spruceBackup_${timestamp}.7z"
log_message "Backup file will be: $seven_z_file"

# Things being backed up:
# - spruce emulator and system configs
# - modified theme configs
# - Drastic saves and configs
# - RetroArch main configs
# - RetroArch core configs
# - RetroArch overlays (excluding specific folders)

# Define the folders to backup
folders="
/mnt/SDCARD/Emu/NDS/backup
/mnt/SDCARD/Emu/NDS/backup-32
/mnt/SDCARD/Emu/NDS/backup-64
/mnt/SDCARD/Emu/NDS/config/drastic-A30.cfg
/mnt/SDCARD/Emu/NDS/config/drastic-Brick.cfg
/mnt/SDCARD/Emu/NDS/config/drastic-SmartPro.cfg
/mnt/SDCARD/Emu/NDS/config/drastic-SmartProS.cfg
/mnt/SDCARD/Emu/NDS/config/drastic-Flip.cfg
/mnt/SDCARD/Emu/NDS/config/drastic-Pixel2.cfg
/mnt/SDCARD/Emu/NDS/config/drastic-AnbernicRG28XX.cfg
/mnt/SDCARD/Emu/NDS/config/drastic-AnbernicRGCubeXX.cfg
/mnt/SDCARD/Emu/NDS/config/drastic-AnbernicXX640480.cfg
/mnt/SDCARD/Emu/NDS/config/drastic-AnbernicXX720480.cfg
/mnt/SDCARD/Emu/NDS/config/drastic-AnbernicXX640480NoStick.cfg
/mnt/SDCARD/Emu/NDS/config/drastic-AnbernicXX640480OneStick.cfg
/mnt/SDCARD/Emu/NDS/config/drastic-AnbernicXX720480NoStick.cfg
/mnt/SDCARD/Emu/NDS/savestates
/mnt/SDCARD/Emu/NDS/resources/settings_A30.json
/mnt/SDCARD/Emu/NDS/resources/settings_Flip.json
/mnt/SDCARD/Emu/NDS/resources/settings_MiyooMini.json
/mnt/SDCARD/Emu/NDS/resources/settings_Pixel2.json
/mnt/SDCARD/RetroArch/igm.json
/mnt/SDCARD/RetroArch/igm_items.json
/mnt/SDCARD/RetroArch/.retroarch/config
/mnt/SDCARD/RetroArch/.retroarch/overlay
/mnt/SDCARD/RetroArch/.retroarch/shaders
/mnt/SDCARD/RetroArch/.retroarch/cheats
/mnt/SDCARD/Saves/spruce/backups/spruce-config.json
/mnt/SDCARD/Saves/spruce/emu_backups
/mnt/SDCARD/Saves/spruce/theme_backups
/mnt/SDCARD/Saves/spruce/.lastUpdate
"

log_message "Folders to backup: $folders"

# Replace the tar creation and loop with a find command and tar
log_message "Starting backup process"
temp_file=$(mktemp)

# Check available space
required_space=$((50 * 1024 * 1024))  # 50 MB in bytes
available_space=$(df -k /mnt/SDCARD | awk 'NR==2 {print $4 * 1024}')

log_message "Required space: $required_space bytes"
log_message "Available space: $available_space bytes"

if [ "$available_space" -lt "$required_space" ]; then
    display_image_and_text "$BAD_IMG" 25 25 "Backup failed. Only $((available_space / 1024 / 1024)) MB available. You need at least 50 MB free space to backup your files." 75
    sleep 5
    exit 1
fi

log_message "Sufficient free space available. Proceeding with backup."

for item in $folders; do
    if [ -e "$item" ]; then
        log_message "Adding $item to backup list"
        echo "$item" >> "$temp_file"
    else
        log_message "Warning: $item does not exist, skipping..."
    fi
done

log_message "Backing up Emu config.json files"
backup_emu_settings

log_message "Backing up spruce-specific PyUI config"
backup_spruce_config
backup_pyui_settings

log_message "Backing up theme config files"
backup_theme_configs

log_message "Creating 7z archive"
# -mx=1: most of what we back up is already compressed - overlay and shader
# PNGs, theme and emu backup archives - so the LZMA2 effort buys little.
# Measured on the stock overlay+shaders set: 30M at -mx=5 vs 31M at -mx=1.
7zr a -spf -mmt=2 -mx=1 "$seven_z_file" @"$temp_file" -xr'!*/overlay/drkhrse/*' -xr'!*/overlay/Jeltron/*' -xr'!*/overlay/Perfect/*' -xr'!*/overlay/Onion-Spruce/*' 2>> "$log_file"

backup_rc=$?  # Capture immediately. The old code re-read $? in the elif, which
              # by then held the exit of the first `[ ]` test - so a hard 7zr
              # failure (exit 2+) was mis-reported as "completed with warnings"
              # and the script still returned 0.

if [ "$backup_rc" -eq 0 ]; then
    display_image_and_text "$ICON_PATH" 25 25 "Backup completed successfully! Backups can be found in the Saves/spruce/backups/ directory." 75
elif [ "$backup_rc" -eq 1 ]; then # 1 = warnings, archive still created
    display_image_and_text "$ICON_PATH" 25 25 "Backup completed but with warnings. Check Saves/spruce/spruceBackup.log for more details. Backups can be found in the Saves/spruce/backups/ directory." 75
else                              # 2+ = a real failure
    log_message "Backup failed: 7zr exit code $backup_rc"
    display_image_and_text "$BAD_IMG" 25 25 "Backup failed. Check Saves/spruce/spruceBackup.log for more details." 75
    rm -f "$temp_file"
    exit "$backup_rc"             # propagate so the updater can abort before it deletes anything
fi

rm "$temp_file"
sleep 5

# Clean up old backups, keeping only the 9 most recent
log_message "Cleaning up old backups..."
cd "$BACKUP_DIR/backups" || exit
ls -t spruceBackup_*.7z | tail -n +10 | while read -r old_backup; do
    log_message "Removing old backup: $old_backup"
    rm "$old_backup"
done

log_message "Backup process finished running"

auto_regen_tmp_update
sync
