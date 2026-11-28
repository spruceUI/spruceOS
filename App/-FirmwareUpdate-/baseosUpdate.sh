#!/bin/sh
# BaseOS update for the Anbernic XX line and the Miyoo Flip, called by
# firmwareUpdate.sh.
#
# BaseOS (1.3.0 and newer on the XX) updates itself from a .bosupd file dropped at the
# root of the frontend card: it applies the update at the next boot and removes
# the file afterwards. So all this does is work out which file this model needs,
# fetch it from the BaseOS releases, check it, and offer a reboot.

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

. $SPRUCE_ROOT/spruce/scripts/helperFunctions.sh
. $SPRUCE_ROOT/spruce/scripts/runtimeHelper.sh

SD_ROOT="$SPRUCE_ROOT"

bail() {
    log_and_display_message "$1"
    sleep 6
    exit 1
}

# No network is the normal case on a model with no built-in radio, so say what
# to do about it rather than just refusing.
dongle_bail() {
    bail "This device needs a USB WiFi dongle to download updates. Plug one in and enable WiFi, or put the .bosupd from github.com/$REPO at the root of this card and run this app again.\n\nPress A to close."
}

INSTALLED="$(baseos_field VERSION)"
TARGET="$(baseos_field TARGET)"
OS_NAME=BaseOS
[ -f /etc/flipbase-release ] && OS_NAME=FlipBase
case "$TARGET" in
    "") bail "Could not tell which $OS_NAME build this device runs, so there is nothing safe to download." ;;
    my355)
        DONE_MSG="Your device will now reboot to install the update, then restart once finished."
        ;;
    *)
        DONE_MSG="Your device will now reboot into the update procedure, and then power itself off once finished."
        ;;
esac
REPO="$(baseos_repo)"
API="https://api.github.com/repos/$REPO/releases/latest"
MANUAL_HELP="Please visit github.com/$REPO to manually download the proper version for your device."

log_message "baseosUpdate.sh: installed $INSTALLED, target $TARGET"

# A .bosupd put at the root of the card by hand only needs the reboot.
LOCAL="$(local_fw_update_file)"
if [ -n "$LOCAL" ]; then
    log_message "baseosUpdate.sh: found $LOCAL"
    log_and_display_message "$(basename "$LOCAL") is on the card (you have $OS_NAME $INSTALLED).\n\nPress A to install it now, or B to cancel."
    confirm || { log_message "baseosUpdate.sh: user cancelled"; exit 0; }
    if [ "$(device_get_battery_percent)" -lt 15 ] && [ "$(device_get_charging_status)" = "Discharging" ]; then
        bail "Please charge your device to at least 15%, or plug it in, then try again."
    fi
    sync
    log_and_display_message "$DONE_MSG"
    sleep 8
    $SPRUCE_ROOT/spruce/scripts/save_poweroff.sh --reboot
    exit 0
fi

log_and_display_message "$OS_NAME $INSTALLED is installed. Checking for a newer one. Press A to continue."
acknowledge

if ! device_wifi_is_available; then
    dongle_bail 
elif [ "$(jq -r '.wifi' "$SYSTEM_JSON" 2>/dev/null)" != "1" ]; then
    bail "WiFi is off, so the update cannot be downloaded. Please enable WiFi from spruce settings and try again."
fi
if ! curl -sf -m 20 -o /tmp/baseos_release.json "$API"; then
    bail "Could not reach GitHub to look for a $OS_NAME update. Please try again later."
fi

LATEST="$(jq -r '.tag_name // empty' /tmp/baseos_release.json | sed 's/^v//')"
ASSET_NAME="$(jq -r --arg t "$TARGET" '.assets[]? | select(.name | (startswith("baseos-" + $t + "-") or startswith("flipbase-" + $t + "-")) and endswith(".bosupd")) | .name' /tmp/baseos_release.json | head -n 1)"
ASSET_URL="$(jq -r --arg n "$ASSET_NAME" '.assets[]? | select(.name == $n) | .browser_download_url' /tmp/baseos_release.json | head -n 1)"
ASSET_SIZE="$(jq -r --arg n "$ASSET_NAME" '.assets[]? | select(.name == $n) | .size' /tmp/baseos_release.json | head -n 1)"
SUMS_URL="$(jq -r '.assets[]? | select(.name == "SHA256SUMS") | .browser_download_url' /tmp/baseos_release.json | head -n 1)"
# GitHub's own sha256 of the asset, for releases without a SHA256SUMS (baseos-my355 before 1.2.0).
ASSET_DIGEST="$(jq -r --arg n "$ASSET_NAME" '.assets[]? | select(.name == $n) | .digest // empty' /tmp/baseos_release.json | head -n 1 | sed -n 's/^sha256://p')"

if [ -z "$ASSET_NAME" ] || [ -z "$ASSET_URL" ]; then
    bail "$OS_NAME ${LATEST:-latest} has no update file for this model ($TARGET), so it has to be installed by hand.\n\n$MANUAL_HELP"
fi

# An update file only applies on top of a BaseOS new enough to look for one. Status 1 = not
# older (1.2.0-beta.1 is newer than 1.1.0, older than 1.2.0); 2 = unreadable, so no opinion.
if [ -n "$INSTALLED" ]; then
    baseos_version_older "$INSTALLED" "$LATEST"
    if [ $? -eq 1 ]; then
        hide_fw_app
        log_and_display_message "Your installed $OS_NAME $INSTALLED is already the latest version. Press A to close."
        acknowledge
        exit 0
    fi
fi

FREE_MB="$(df -m "$SD_ROOT" | awk 'END {print $4}')"
NEED_MB=$(( (${ASSET_SIZE:-0} / 1048576) + 50 ))
if [ "${FREE_MB:-0}" -lt "$NEED_MB" ]; then
    bail "Not enough free space for the $OS_NAME update: ${NEED_MB} MiB needed, ${FREE_MB} MiB free."
fi

if [ "$(device_get_battery_percent)" -lt 15 ] && [ "$(device_get_charging_status)" = "Discharging" ]; then
    bail "Please charge your device to at least 15%, or plug it in, then try again."
fi

log_and_display_message "$OS_NAME $LATEST is available (you have $INSTALLED).\n\nPress A to download and install it now, or B to cancel."
confirm || { log_message "baseosUpdate.sh: user cancelled"; exit 0; }

if ! download_and_display_progress "$ASSET_URL" "$SD_ROOT/$ASSET_NAME" "$ASSET_NAME" "$ASSET_SIZE"; then
    rm -f "$SD_ROOT/$ASSET_NAME"
    bail "The $OS_NAME update could not be downloaded. Please try again later."
fi

# A truncated or corrupt update file is worse than none: BaseOS would try to
# apply it at boot. Check it against the release's SHA256SUMS entry, else GitHub's
# digest of the asset, and skip the check only when neither is there.
WANT=""
WANT_FROM=""
# download_url_to_file follows GitHub's redirect for release files (a bare curl -sf saved it empty).
if [ -n "$SUMS_URL" ] && download_url_to_file "$SUMS_URL" /tmp/baseos_sums; then
    WANT="$(awk -v n="$ASSET_NAME" '$2 == n || $2 == "*"n {print $1}' /tmp/baseos_sums | head -n 1)"
    WANT_FROM="SHA256SUMS"
fi
if [ -z "$WANT" ] && [ -n "$ASSET_DIGEST" ]; then
    WANT="$ASSET_DIGEST"
    WANT_FROM="GitHub asset digest"
fi
if [ -n "$WANT" ]; then
    if [ "$(sha256sum "$SD_ROOT/$ASSET_NAME" | cut -d' ' -f1)" != "$WANT" ]; then
        rm -f "$SD_ROOT/$ASSET_NAME"
        bail "The downloaded $OS_NAME update was damaged in transit and has been deleted. Please try again."
    fi
    log_message "baseosUpdate.sh: checksum ok for $ASSET_NAME ($WANT_FROM, sha256 $WANT)"
else
    log_message "baseosUpdate.sh: WARNING no SHA256SUMS entry and no asset digest, skipping the checksum check"
fi

sync

log_and_display_message "$OS_NAME $LATEST is ready to install. $DONE_MSG"
sleep 8
$SPRUCE_ROOT/spruce/scripts/save_poweroff.sh --reboot
