#!/bin/sh
# dArkMoss update for the RGB30, RGB20SX, Miniloong, A10 Mini (and V4), G350, V10, RG351P, XU Mini M and Pixel 2, called by firmwareUpdate.sh.
#
# Every dArkMoss release ships a dArkMoss_<UNIT>_<tag>.dmupd beside its image:
# the boot partition plus the rootfs files the dArkMoss build authored, with its
# own apply.sh inside. Nothing on TF1 knows how to update itself, but spruce
# runs as root on a writable rootfs here, so this fetches the payload, checks
# it against the release's SHA256SUMS, runs its applier, and reboots.
# A platform cfg can point it at another release with DARKMOSS_UPDATE_REPO and
# DARKMOSS_UPDATE_TAG (see dArkMossCommon.cfg); by default it is spruceUI/dArkMoss's latest.

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh
. $SPRUCE_ROOT/spruce/scripts/runtimeHelper.sh

SD_ROOT="$SPRUCE_ROOT"
API="$(darkmoss_release_api)"
MANUAL_HELP="Please visit github.com/$(darkmoss_update_repo) to manually download the proper image for your device."
UNIT="$(darkmoss_unit)"

bail() {
    log_and_display_message "$1"
    sleep 6
    exit 1
}

INSTALLED="$(darkmoss_installed_version)"
log_message "darkmossUpdate.sh: installed ${INSTALLED:-unknown}"

# A .dmupd put at the root of the card by hand is installed as it is: there is
# no release to check it against, and its applier still checks what is inside.
LOCAL="$(local_fw_update_file)"
if [ -n "$LOCAL" ]; then
    ASSET_NAME="$(basename "$LOCAL")"
    ASSET_SIZE="$(stat -c %s "$LOCAL")"
    LATEST="$(printf '%s' "$ASSET_NAME" | sed "s/^dArkMoss_${UNIT}_//; s/\\.dmupd$//; s/^[vV]//")"
    log_message "darkmossUpdate.sh: found $LOCAL"
else
    if [ "$(jq -r '.wifi' "$SYSTEM_JSON" 2>/dev/null)" != "1" ]; then
        bail "WiFi is off, so the update cannot be downloaded. Please enable WiFi from spruce settings and try again."
    fi
    if ! curl -sf -m 20 -o /tmp/darkmoss_release.json "$API"; then
        bail "Could not reach GitHub to look for a dArkMoss update. Please try again later."
    fi

    if [ -n "$DARKMOSS_UPDATE_TAG" ]; then
        LATEST="$(darkmoss_release_version /tmp/darkmoss_release.json)"
    else
        LATEST="$(jq -r '.tag_name // empty' /tmp/darkmoss_release.json | sed 's/^[vV]//')"
    fi
    ASSET_NAME="$(jq -r --arg t "dArkMoss_${UNIT}_" '.assets[]? | select(.name | startswith($t) and endswith(".dmupd")) | .name' /tmp/darkmoss_release.json | head -n 1)"
    ASSET_URL="$(jq -r --arg n "$ASSET_NAME" '.assets[]? | select(.name == $n) | .browser_download_url' /tmp/darkmoss_release.json | head -n 1)"
    ASSET_SIZE="$(jq -r --arg n "$ASSET_NAME" '.assets[]? | select(.name == $n) | .size' /tmp/darkmoss_release.json | head -n 1)"
    SUMS_URL="$(jq -r '.assets[]? | select(.name == "SHA256SUMS") | .browser_download_url' /tmp/darkmoss_release.json | head -n 1)"

    if [ -z "$ASSET_NAME" ] || [ -z "$ASSET_URL" ]; then
        bail "dArkMoss ${LATEST:-latest} has no update file for this device ($UNIT), so it has to be installed by hand.\n\n$MANUAL_HELP"
    fi

    # With a fixed tag the version comes only from the asset name: an
    # unreadable one cannot be compared, and the tag gives no fallback.
    [ -z "$DARKMOSS_UPDATE_TAG" ] || [ -n "$LATEST" ] || bail "Could not read the dArkMoss release version. $MANUAL_HELP"

    if [ -n "$INSTALLED" ]; then
        _have="$(printf '%s' "$INSTALLED" | awk -F. '{printf "%d%03d%03d", $1, $2, $3}')"
        _latest="$(printf '%s' "$LATEST" | awk -F. '{printf "%d%03d%03d", $1, $2, $3}')"
        if [ "$_have" -ge "$_latest" ] 2>/dev/null; then
            hide_fw_app
            log_and_display_message "Your installed dArkMoss $INSTALLED is already the latest release. Press A to close."
            acknowledge
            exit 0
        fi
    fi
fi

# The payload is downloaded to TF2 and unpacked onto TF1's rootfs. On a
# single-card unit (DARKMOSS_SINGLE_CARD=1) both are partitions of TF1.
_sd_name="spruce card"
_root_name="dArkMoss card"
if [ "${DARKMOSS_SINGLE_CARD:-0}" = "1" ]; then
    _sd_name="SPRUCEOS partition"
    _root_name="system partition"
fi
FREE_MB="$(df -m "$SD_ROOT" | awk 'END {print $4}')"
NEED_MB=$(( (${ASSET_SIZE:-0} / 1048576) + 50 ))
if [ "${FREE_MB:-0}" -lt "$NEED_MB" ]; then
    bail "Not enough free space on the ${_sd_name} for the dArkMoss update: ${NEED_MB} MiB needed, ${FREE_MB} MiB free."
fi
ROOT_FREE_MB="$(df -m / | awk 'END {print $4}')"
ROOT_NEED_MB=$(( (${ASSET_SIZE:-0} / 1048576) * 3 + 100 ))
if [ "${ROOT_FREE_MB:-0}" -lt "$ROOT_NEED_MB" ]; then
    bail "Not enough free space on the ${_root_name} to install the update: ${ROOT_NEED_MB} MiB needed, ${ROOT_FREE_MB} MiB free."
fi

if [ "$(device_get_battery_percent)" -lt 15 ] && [ "$(device_get_charging_status)" = "Discharging" ]; then
    bail "Please charge your device to at least 15%, or plug it in, then try again."
fi

if [ -n "$LOCAL" ]; then
    log_and_display_message "$ASSET_NAME is on the card (you have dArkMoss ${INSTALLED:-an unknown version}).\n\nPress A to install it now, or B to cancel."
    confirm || { log_message "darkmossUpdate.sh: user cancelled"; exit 0; }
else
    log_and_display_message "dArkMoss $LATEST is available (you have ${INSTALLED:-an unknown version}).\n\nPress A to download and install it now, or B to cancel."
    confirm || { log_message "darkmossUpdate.sh: user cancelled"; exit 0; }

    if ! download_and_display_progress "$ASSET_URL" "$SD_ROOT/$ASSET_NAME" "$ASSET_NAME" "$ASSET_SIZE"; then
        rm -f "$SD_ROOT/$ASSET_NAME"
        bail "The dArkMoss update could not be downloaded. Please try again later."
    fi

    # The applier checks the archives inside against the manifest, but the manifest
    # itself is only trusted because the whole file matches the release's sums.
    # download_url_to_file follows GitHub's redirect for release files (a bare curl -sf saved them empty).
    if [ -n "$SUMS_URL" ] && download_url_to_file "$SUMS_URL" /tmp/darkmoss_sums; then
        WANT="$(awk -v n="$ASSET_NAME" '$2 == n || $2 == "*"n {print $1}' /tmp/darkmoss_sums | head -n 1)"
        GOT="$(sha256sum "$SD_ROOT/$ASSET_NAME" | cut -d' ' -f1)"
        if [ -n "$WANT" ] && [ "$WANT" != "$GOT" ]; then
            rm -f "$SD_ROOT/$ASSET_NAME"
            bail "The downloaded dArkMoss update was damaged in transit and has been deleted. Please try again."
        fi
        if [ -n "$WANT" ]; then log_message "darkmossUpdate.sh: checksum ok for $ASSET_NAME"
        else log_message "darkmossUpdate.sh: WARNING no SHA256SUMS entry for $ASSET_NAME, skipping the checksum check"; fi
    else
        log_message "darkmossUpdate.sh: WARNING could not fetch SHA256SUMS, skipping the checksum check"
    fi
fi

APPLY_DIR="$(mktemp -d /var/tmp/dmupd-apply.XXXXXX)"
if ! tar -xf "$SD_ROOT/$ASSET_NAME" -C "$APPLY_DIR" apply.sh 2>/dev/null; then
    rm -rf "$APPLY_DIR" "$SD_ROOT/$ASSET_NAME"
    bail "$ASSET_NAME is not a dArkMoss update and has been deleted.\n\n$MANUAL_HELP"
fi

log_and_display_message "Installing dArkMoss $LATEST. This takes a minute or two. Do not power off the device."
sh "$APPLY_DIR/apply.sh" "$SD_ROOT/$ASSET_NAME" > "$APPLY_DIR/apply.log" 2>&1
APPLY_RC=$?
while IFS= read -r line; do
    log_message "darkmossUpdate.sh: $line"
done < "$APPLY_DIR/apply.log"
rm -rf "$APPLY_DIR"
rm -f "$SD_ROOT/$ASSET_NAME"
sync

if [ "$APPLY_RC" -ne 0 ]; then
    # Reflashing the image recreates the SPRUCEOS partition, so on one card it wipes spruce too.
    if [ "${DARKMOSS_SINGLE_CARD:-0}" = "1" ]; then
        bail "The dArkMoss update did not complete; spruce.log on the SPRUCEOS drive has the details. Before reflashing, copy everything off the SPRUCEOS drive: reflashing dArkMoss erases this whole card, spruce included."
    fi
    bail "The dArkMoss update did not complete; spruce.log has the details. If the device no longer boots, reflash the dArkMoss image on TF1. Your spruce card is unaffected."
fi

log_and_display_message "dArkMoss $LATEST is installed. Your device will now reboot."
sleep 5
$SPRUCE_ROOT/spruce/scripts/save_poweroff.sh --reboot
