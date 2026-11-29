#!/bin/sh

. /mnt/SDCARD/spruce/scripts/helperFunctions.sh

# Wait until hall sensor is ready
for i in $(seq 1 25); do
    device_lid_sensor_ready && break
    sleep 0.2
done

if ! device_lid_sensor_ready; then
    log_message "Lid sensor never became ready, lid watchdog disabled"
    exit 1
fi

log_message "Lid watchdog started, monitoring lid state"

# Tracks whether THIS lid close has already been acted on, which is not the
# same as the raw lid state. Latching the raw state meant a close that was
# rejected (charging, under "Only when unplugged") still counted as handled:
# unplugging later with the lid still shut could never sleep, because the
# open->closed edge never came round again until the lid was physically
# cycled. Cleared when the lid actually opens.
close_handled=0
[ "$(device_lid_open)" = "0" ] && close_handled=1

launch_sleep_helper_once() {
    if [ -e /tmp/sleep_helper_started ]; then
        return 0
    fi
    /mnt/SDCARD/spruce/scripts/sleep_helper.sh
    # The helper returns only after the lid opened, so a lid shut by now is a new close.
    close_handled=0
}

# Read once at startup so "False" slows polling before the first close.
lid_sleep_enabled="$(get_config_value '.menuOptions."System Settings".enableLidSensor.selected' "True")"

while true; do
    # Read current lid state (1 = open, 0 = closed)
    current_state=$(device_lid_open)

    # Only read the setting for a close not yet handled: each read is a jq fork,
    # costly to repeat every 0.5s on a single-core device. (While shut and not
    # acted on - charging, or disabled - this stays true and re-reads each loop.)
    if [ "$current_state" = "0" ] && [ "$close_handled" = "0" ]; then
        lid_sleep_enabled="$(get_config_value '.menuOptions."System Settings".enableLidSensor.selected' "True")"

        case "$lid_sleep_enabled" in
            "True")
                close_handled=1
                launch_sleep_helper_once
                current_state=$(device_lid_open)
                ;;
            "Only when unplugged")
                if [ "$(device_get_charging_status)" = "Discharging" ]; then
                    close_handled=1
                    launch_sleep_helper_once
                    current_state=$(device_lid_open)
                fi
                ;;
        esac
    fi

    # An open lid arms the next close, whether or not this one was acted on.
    [ "$current_state" = "1" ] && close_handled=0
    # Lid sleep off: poll the sensor less often, as before.
    [ "$lid_sleep_enabled" = "False" ] && sleep 1
    sleep 0.5
done
