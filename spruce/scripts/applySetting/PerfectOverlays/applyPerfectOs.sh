#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh
. $SPRUCE_ROOT/spruce/scripts/retroarch_utils.sh

apply_offset_filter() {
    log_message "Applying GBAOffset.filt for MiyooMini"
    update_ra_config_file_with_new_setting \
        $SPRUCE_ROOT/RetroArch/.retroarch/config/gpSP/GBA.cfg \
        "video_filter = \":/.retroarch/filters/video/GBAOffset.filt\""
    update_ra_config_file_with_new_setting \
        $SPRUCE_ROOT/RetroArch/.retroarch/config/mGBA/GBA.cfg \
        "video_filter = \":/.retroarch/filters/video/GBA/GBAOffset.filt\""
}

remove_offset_filter() {
    log_message "Removing GBAOffset.filt"
    update_ra_config_file_with_new_setting \
        $SPRUCE_ROOT/RetroArch/.retroarch/config/gpSP/GBA.cfg \
        "video_filter = \"\""
    update_ra_config_file_with_new_setting \
        $SPRUCE_ROOT/RetroArch/.retroarch/config/mGBA/GBA.cfg \
        "video_filter = \"\""
}

if [ "$1" = "True" ]; then
    if ! flag_check "perfectOverlays"; then
        $SPRUCE_ROOT/spruce/scripts/applySetting/PerfectOverlays/GB.sh apply
        $SPRUCE_ROOT/spruce/scripts/applySetting/PerfectOverlays/GBC.sh apply
        $SPRUCE_ROOT/spruce/scripts/applySetting/PerfectOverlays/GBA.sh apply
        log_message "Turning on Perfect Overlays"
        flag_add "perfectOverlays"
    fi

    case "$PLATFORM" in
        "MiyooMini"*)
            if ! grep -q "GBAOffset.filt" $SPRUCE_ROOT/RetroArch/.retroarch/config/gpSP/GBA.cfg; then
                apply_offset_filter
            fi
            ;;
        *)
            if grep -q "GBAOffset.filt" $SPRUCE_ROOT/RetroArch/.retroarch/config/gpSP/GBA.cfg; then
                remove_offset_filter
            fi
            ;;
    esac


elif [ "$1" = "False" ]; then
    if flag_check "perfectOverlays"; then
        remove_offset_filter
        $SPRUCE_ROOT/spruce/scripts/applySetting/PerfectOverlays/GB.sh remove
        $SPRUCE_ROOT/spruce/scripts/applySetting/PerfectOverlays/GBC.sh remove
        $SPRUCE_ROOT/spruce/scripts/applySetting/PerfectOverlays/GBA.sh remove
        log_message "Turning off Perfect Overlays"
        flag_remove "perfectOverlays"
    fi
fi
