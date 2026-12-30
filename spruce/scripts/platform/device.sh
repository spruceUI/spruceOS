#!/bin/sh

# Intended to be sourced by helperFunctions.sh but NOT anywhere else.
# It relies on functions inside helperFunctions.sh to operate properly.

get_python_path() {
    log_message "Missing get_python_path function"
}

get_config_path() {
    log_message "Missing get_config_path function"
}

cores_online() {
    log_message "Missing cores_online function"
}

set_smart() {
    log_message "Missing set_smart function"
}

set_performance() {
    log_message "Missing set_performance function"
}

set_overclock() {
    log_message "Missing set_overclock function"
}

set_powersave() {
    log_message "Missing set_powersave function -- using smart"
    set_smart
}

# Vibrate the device
# Usage: vibrate [duration] [--intensity Strong|Medium|Weak]
#        vibrate [--intensity Strong|Medium|Weak] [duration]
# If no duration is provided, defaults to 50ms
# If no intensity is provided, gets value from settings
vibrate() {
    log_message "Missing vibrate function"
}

# ---------------------------------------------------------------------------
# rgb_led <zones> <effect> [color] [duration_ms] [cycles] [Flip led trigger]
#
# Controls RGB LEDs on TrimUI Brick / Smart Pro.
#
# PARAMETERS:
#   <zones>        A string containing any combination of: l r m 1 2
#                  (order does not matter)
#                  Zones resolve to:
#                     l  → left LED
#                     r  → right LED
#                     m  → middle LED
#                     1  → front LED f1
#                     2  → front LED f2
#                  Example: "lrm12b", "m1", "r2", "l"
#
#   <effect>       One of the following keywords or numeric equivalents:
#                     0 | off | disable      → off
#                     1 | linear | rise      → linear rise
#                     2 | breath*            → breathing pattern
#                     3 | sniff              → "sniff" animation
#                     4 | static | on        → solid color
#                     5 | blink*1            → blink pattern 1
#                     6 | blink*2            → blink pattern 2
#                     7 | blink*3            → blink pattern 3
#
#   [color]        Hex RGB color (default: "FFFFFF")
#
#   [duration_ms]  Animation duration in milliseconds (default: 1000)
#
#   [cycles]       Number of animation cycles (default: 1)
#
#   [led trigger]  none battery-charging-or-full battery-charging battery-full 
#                  battery-charging-blink-full-solid usb-online ac-online 
#                  timer heartbeat gpio default-on mmc1 mmc0
#
#
# EXAMPLES:
#   rgb_led lrm breathe FF8800 2000 3 heartbeat
#   rgb_led m2 blink1 00FFAA
#   rgb_led 12 static
#   rgb_led r off
# ---------------------------------------------------------------------------

rgb_led() {
    log_message "Missing rgb_led function"
}

enable_or_disable_rgb() {
    log_message "Missing enable_or_disable_rgb function"
}

# One line per per-zone LED setting: config key, then the rgb_led zone it
# colors or the max_scale node it sets. Empty without per-zone LED settings.
led_zone_settings() {
    :
}

# Toggle the RGB LEDs between the configured colour and off. Device-specific
# (the LED sysfs paths differ per device), so implemented in the device file.
toggle_led() {
    log_message "Missing toggle_led function"
}

enter_sleep() {
    log_message "Missing enter_sleep function"
}

new_execution_loop() {
    log_message "Missing new_execution_loop function"
}

setup_for_retroarch(){
    log_message "Missing setup_for_retroarch function"
}

send_virtual_key_L3() {
    log_message "Missing send_virtual_key_L3 function"
}

send_virtual_key_L3R3() {
    log_message "Missing send_virtual_key_L3R3 function"
}

send_menu_button_to_retroarch() {
    log_message "Missing send_menu_button_to_retroarch function"
}

pause_emulators() {
    log_message "Missing pause_emulators function"
}

unpause_emulators() {
    log_message "Missing unpause_emulators function"
}

prepare_for_pyui_launch(){
    :
}

post_pyui_exit(){
    log_message "Missing post_pyui_exit function"
}

launch_startup_watchdogs(){
    log_message "No device-specific launch_startup_watchdogs function. Launching non-lid common watchdogs."
    launch_common_startup_watchdogs_v2
}

set_loading_screen() {
    log_message "Missing set_loading_screen function"
}

A30_notify_about_FW_update_if_needed(){
    log_message "Device is not an A30. Nothing to do for A30_notify_about_FW_update_if_needed." -v
}

check_if_fw_needs_update() {
    log_message "Missing check_if_fw_needs_update function"
}

# Report the device firmware version, when the platform exposes one.
device_get_fw_version() {
    log_message "Missing device_get_fw_version function"
}

# The newest update file for this device's base OS put on the card by hand, if any.
local_fw_update_file() {
    return 0
}

take_screenshot() {
    log_message "Missing take_screenshot function"
}

get_sftp_service_name() {
    log_message "Missing get_sftp_service_name function"
}

get_ssh_service_name() {
    log_message "Missing get_ssh_service_name function"
}

# May battery_level_watchdog.sh force a shutdown when the gauge reads 1 % or less?
# Default yes; a platform whose gauge is not trusted overrides this.
device_low_battery_shutdown_ok() {
    return 0
}

# Which "first_boot_<key>" flag gates the firstboot lane for this device.
# Unlike its neighbours here this is a real default, not a missing-function stub:
# every platform needs a working value, and per-platform is the right answer for
# all but the Anbernic XX family, which overrides it to share one flag across
# models so moving a card between them does not re-run firstboot. A variant shares its parent's.
get_firstboot_key() {
    echo "${PLATFORM_PARENT:-$PLATFORM}"
}

device_specific_wake_from_sleep() {
    log_message "Missing device_specific_wake_from_sleep function"
}

# Runs once the SD card is known to be good, a little before device_init and beside the work
# between them: for slow reads device_init needs, started in the background.
device_init_prepare() {
    :
}

# Start PyUI early in the boot, beside the shell work before the menu (boot/pyui_prestart.sh).
# Default: no.
device_prestarts_pyui() {
    return 1
}

# Runs, in the background, just before the TrimUI boards' startup watchdogs. Default: nothing to wait for.
device_before_watchdogs() {
    :
}

# Runs in the background once the menu has drawn its first frame, or once the boot does something
# else first (boot/after_first_frame.sh): for what the menu does not need and would wait for.
device_after_first_frame() {
    :
}

# Runs at the start of firstboot.sh, so after every update: changes to the scripts the device's own
# firmware boots with. Must do nothing where they are already made.
device_patch_firmware_boot() {
    :
}

device_init() {
    log_message "Missing device_init function"
}

init_gpio_a133p() {
    log_message "Missing init_gpio_a133p function"
}

device_init_a133p() {
    log_message "Missing device_init_a133p function"
}

device_delay_then_check_trimui_blobs() {
    log_message "Missing device_delay_then_check_trimui_blobs function"
}

device_run_tsps_blobs() {
    log_message "Missing device_run_tsps_blobs function"
}

device_run_boot_thermal_process() {
    log_message "Missing device_run_boot_thermal_process function"
}

device_run_thermal_process() {
    log_message "Missing device_run_thermal_process function"
}

device_stop_thermal_process() {
    log_message "Missing device_stop_thermal_process function"
}

set_event_arg_for_idlemon() {
    log_message "Missing set_event_arg_for_idlemon function"
}

set_event_arg() {
    log_message "Missing set_event_arg function"
}

# The pad's js node carries buttons and axes but not the rumble (EV_FF)
# that emulators write to its event node, which idlemon would count as input.
set_idlemon_to_pad() {
    _pad="${EVENT_PATH_READ_INPUTS_SPRUCE##*/}"
    _js="$_pad"
    for _node in /sys/class/input/"$_pad"/device/js*; do
        [ -e "$_node" ] && _js="${_node##*/}"
        break
    done
    EVENT_ARG="-e /dev/input/$_js"
}

set_default_ra_hotkeys() {
    log_message "Missing set_default_ra_hotkeys function"
}

volume_down() {
    log_message "Missing volume_down function"
}

volume_up() {
    log_message "Missing volume_up function"
}

# System volume (why do we differentiate?)
get_current_volume() {
    log_message "Missing get_current_volume function"
}

# Config volume (We should normalize and not have 2 functions)
get_volume_level() {
    log_message "Missing get_volume_level function"
}

get_current_volume_level() {
    log_message "Missing get_current_volume_level function"
}

# Arg1: Sets the volume on a scale of 0-20
# Arg2: (optional) 'true' to save to config, anything else to not save
set_volume() {
    log_message "Missing set_volume function"
}

set_volume_delta() {
    log_message "Missing set_volume_delta function"
}

# Display levels (backlight, brightness, contrast, saturation, hue, disp_red/green/blue) of the display profile
# picked in PyUI (.display_profile). Day keeps the plain keys, warm (less blue light) and night
# the same keys prefixed with warm_ and night_. PyUI's DeviceUserConfig uses the same keys: read
# and save levels only through these.
# $1: level name; $2: printed when nothing is saved; $3: (optional) day, warm or night, to read
# that profile instead of the current one. A level not saved yet is the day's.
#
# With no usable $SYSTEM_JSON, as on a new card's first boot, the levels are the shipped default's,
# which PyUI will start from. The file is not created here: its default volume is 0, and the boot
# scripts would mute the device with it.
get_display_level() {
    local _level_saved="" _level_file
    for _level_file in "$SYSTEM_JSON" "$SYSTEM_JSON_DEFAULT"; do
        [ -s "$_level_file" ] || continue
        _level_saved="$(jq -r --arg key "$1" --arg profile "$3" '
            (if $profile == "" then .display_profile else $profile end) as $current
            | (if $current == "night" or $current == "warm" then .[$current + "_" + $key] else null end) // .[$key] // empty
            ' "$_level_file" 2>/dev/null)" && break
    done
    echo "${_level_saved:-$2}"
}

# $1: level name; $2: the level, a number. Saves only, the caller drives the panel.
save_display_level() {
    json_update "$SYSTEM_JSON" --arg key "$1" --arg level "$2" '
        .[(if .display_profile == "night" or .display_profile == "warm" then .display_profile + "_" else "" end) + $key]
            = ($level | tonumber)'
}

# Current device backlight value and setter, used by the brightness shortcuts.
current_backlight() {
    log_message "Missing current_backlight function"
}

get_backlight_level() {
    log_message "Missing get_backlight_level function"
}

# device_set_<setting> puts a level on the panel and saves it to the current display profile:
# backlight takes 0-10, the others 0-20. A level out of range is clamped. They return 1 when
# the device can't do it.
#
# The panel half is the platform's: apply_backlight and apply_display_<setting> each take a
# level and save nothing (PyUI saves its own levels, and a screensaver dim is never saved).
# A platform defines only the ones its panel supports, and has no default here because
# spruce-device-env.sh offers PyUI the settings whose function exists.
device_set_backlight() {
    _device_set_level apply_backlight backlight "$1" 0 10
}

device_set_brightness() {
    _device_set_level apply_display_brightness brightness "$1" 0 20
}

# Contrast 0 is an unreadable screen.
device_set_contrast() {
    _device_set_level apply_display_contrast contrast "$1" 1 20
}

device_set_saturation() {
    _device_set_level apply_display_saturation saturation "$1" 0 20
}

device_set_hue() {
    _device_set_level apply_display_hue hue "$1" 0 20
}

# $1: panel function; $2: level name; $3: level; $4 and $5: lowest and highest level
_device_set_level() {
    local _new_level="$3" _applied=0
    if ! command -v "$1" >/dev/null 2>&1; then
        log_message "$PLATFORM can't set its $2"
        return 1
    fi
    case "${_new_level#-}" in
        ''|*[!0-9]*)
            log_message "Invalid $2 level: $_new_level"
            return 1
            ;;
    esac
    [ "$_new_level" -lt "$4" ] && _new_level="$4"
    [ "$_new_level" -gt "$5" ] && _new_level="$5"
    if ! "$1" "$_new_level"; then
        log_message "Failed to apply $2 level $_new_level"
        _applied=1
    fi
    if ! save_display_level "$2" "$_new_level"; then
        log_message "Failed to save $2 level $_new_level to $SYSTEM_JSON"
        return 1
    fi
    return "$_applied"
}

# Whether the panel has settings besides the backlight. PyUI offers display profiles only then.
device_supports_display_profiles() {
    local _setting
    for _setting in brightness contrast saturation hue; do
        command -v "apply_display_$_setting" >/dev/null 2>&1 && return 0
    done
    return 1
}

# The profile night mode ends with: day or warm, whichever was last in use. Every switch to
# one of them, here or in PyUI, saves it.
get_daytime_display_profile() {
    local _daytime
    _daytime="$(jq -r '.daytime_display_profile // empty' "$SYSTEM_JSON" 2>/dev/null)"
    case "$_daytime" in
        warm) echo warm ;;
        *) echo day ;;
    esac
}

# $1: day, warm or night. Makes it the current display profile and puts its levels on the panel.
device_set_display_profile() {
    case "$1" in
        day|warm|night) ;;
        *) log_message "Unknown display profile: $1"; return 1 ;;
    esac
    # Before the save: PyUI reacts to the save, and dims again if its screensaver is on.
    apply_backlight "$(get_display_level backlight 10 "$1")"
    if ! json_update "$SYSTEM_JSON" --arg profile "$1" '
        .display_profile = $profile | if $profile == "night" then . else .daytime_display_profile = $profile end'; then
        log_message "Failed to save display profile $1 to $SYSTEM_JSON"
        apply_backlight "$(get_display_level backlight 10)"
        return 1
    fi
    apply_saved_display_settings
}

# The current profile's saved levels, the backlight aside. $1: see apply_saved_display_rgb.
apply_saved_display_settings() {
    local _setting
    for _setting in brightness contrast saturation hue; do
        command -v "apply_display_$_setting" >/dev/null 2>&1 || continue
        "apply_display_$_setting" "$(get_display_level "$_setting" 10)"
    done
    apply_saved_display_rgb "$1"
}

# A panel with colour gains defines apply_display_rgb, which takes red, green and blue: 0-255,
# where 128 changes nothing. $1: (optional) skip_neutral, when the panel is known to be at 128.
apply_saved_display_rgb() {
    local _red _green _blue
    command -v apply_display_rgb >/dev/null 2>&1 || return 0
    _red="$(get_display_level disp_red 128)"
    _green="$(get_display_level disp_green 128)"
    _blue="$(get_display_level disp_blue 128)"
    [ "$1" = skip_neutral ] && [ "$_red $_green $_blue" = "128 128 128" ] && return 0
    apply_display_rgb "$_red" "$_green" "$_blue"
}

# Puts the saved display levels on the panel at boot: PyUI applies a level only when it changes.
restore_display() {
    apply_backlight "$(get_display_level backlight 10)"
    apply_saved_display_settings skip_neutral
}

device_resume_backlight() {
    log_message "Missing device_resume_backlight function"
}

device_backlight_down() {
    log_message "Missing device_backlight_down function"
}

device_backlight_up() {
    log_message "Missing device_backlight_up function"
}

device_contrast_down() {
    log_message "Missing device_contrast_down function"
}

device_contrast_up() {
    log_message "Missing device_contrast_up function"
}

device_supports_contrast_controls() {
    return 1
}

turn_off_screen() {
    log_message "Missing turn_off_screen function"
}

turn_on_screen() {
    log_message "Missing turn_on_screen function"
}

work_led_off() {
    log_message "Missing work_led_off function"
}

work_led_on() {
    log_message "Missing work_led_on function"
}

# Optional hardware capability and connection probes.
has_lid() {
    log_message "Missing has_lid function"
    return 1
}

has_rgb_leds() {
    log_message "Missing has_rgb_leds function"
    return 1
}

has_v4_screen() {
    log_message "Missing has_v4_screen function"
    return 1
}

device_hdmi_connected() {
    log_message "Missing device_hdmi_connected function"
    return 1
}

device_headphones_connected() {
    log_message "Missing device_headphones_connected function"
    return 1
}

# 'Discharging', 'Charging', or 'Full' are possible values. Mind the capitalization.
device_get_charging_status() {
    log_message "Missing device_get_charging_status function"
}

device_get_battery_percent() {
    log_message "Missing device_get_battery_percent function"
}

device_enter_sleep() {
    log_message "Missing device_enter_sleep"
}

trigger_device_sleep() {
    log_message "Missing trigger_device_sleep function"
}

device_exit_sleep() {
    log_message "Missing device_exit_sleep"
}

device_lid_sensor_ready() {
    log_message "Missing device_lid_sensor_ready"
    return 1  # <-- sets exit status to 1 (failure)
}

# Returns 1 to indicate open, 0 otherwise
device_lid_open(){
    log_message "Missing device_lid_open"
    return 1
}

device_prepare_for_ports_run() {
    log_message "Missing device_prepare_for_ports_run function"
}

device_cleanup_after_ports_run() {
    log_message "Missing device_cleanup_after_ports_run function"
}

device_uses_pseudo_sleep() {
    log_message "Missing device_uses_pseudo_sleep function"
    echo "false"
}

device_woke_via_timer() {
    log_message "Missing device_woke_via_timer function"
    echo "false"
}

device_continue_sleep() {
    log_message "Missing device_continue_sleep function"
}

run_poweroff_cmd() {
    log_message "Missing run_poweroff_cmd -- using default of poweroff"
    poweroff
}

device_run_reboot_cmd() {
    log_message "Missing device_run_reboot_cmd -- using default of reboot"
    reboot
}

save_volume_to_config_file() {
    VOLUME_LV=$1

    json_update "$SYSTEM_JSON" --arg vol "$VOLUME_LV" '.vol = ($vol | tonumber)'
}

device_prepare_for_poweroff() {
    log_message "Missing device_prepare_for_poweroff function" -v
}

device_home_button_pressed() {
    log_message "Missing device_home_button_pressed function" -v
}

# Current position of the physical switch, in the same 1/0 convention
# /usr/trimui/bin/scene.sh uses: 1 = switch on, 0 = switch off.
#
# Echo nothing when the device cannot read it. apply-switch-action treats an
# empty answer as "do not touch the LEDs/radio at boot", which is the behaviour
# every device had before this existed - so a device with no reader is no worse
# off, it just does not get the boot-time apply.
device_get_switch_position() {
    echo ""
}

# True when the OS underneath spruce owns the radio end to end - association
# and DHCP both - so spruce must not start a wpa_supplicant or a DHCP client of
# its own alongside it. Default false: every device that manages WiFi through
# spruce keeps the existing behaviour.
device_manages_own_wifi() {
    return 1
}

device_wifi_power_on() { 
    log_message "Missing device_wifi_power_on function"
}

device_wifi_power_off() {
    log_message "Missing device_wifi_power_off function"
}

# device_has_wifi_radio, device_usb_wifi_onboard_release/restore and
# device_wifi_scan_networks (wifi.sh scan, for a host daemon of its own) must stay
# undefined here: callers use command -v to choose their default behaviour.

device_wifi_is_available() {
    log_message "Missing device_wifi_is_available function"
    return 1
}

# Give a device a chance to bring its wireless interface back when it is not
# there. Default is to do nothing: on most devices the interface either exists
# or the radio is genuinely absent, and only SDIO parts that fail to enumerate
# need recovering.
device_ensure_wifi_interface() {
    return 0
}

# Save a network ($1 SSID, $2 password, empty for an open network) and point the
# running supplicant at it. Called by wifi.sh connect; never log the password.
device_wifi_connect() {
    wpa_add_network "$1" "$2"
}

# Called by wifi.sh forget-all, which applies the saved setting afterwards.
device_wifi_forget_all() {
    wpa_forget_all_networks
}

# enable_zram.sh exits early where this answers non-zero; a kernel without zram says 1
device_supports_zram() {
    return 0
}

# Bluetooth, driven by bluetooth.sh. A board with a radio answers 0 here and overrides
# only the hooks its hardware needs; dArkMoss (systemd) overrides up/down whole.
device_bluetooth_supported() {
    return 1
}

# Attach the controller so hci0 appears; non-zero when it cannot come up.
device_bluetooth_radio_up() {
    :
}

device_bluetooth_radio_down() {
    hciconfig hci0 down 2>/dev/null
}

# Cut the controller's power for sleep, where radio_down leaves it powered.
device_bluetooth_power_off() {
    :
}

device_bluetoothd_start() {
    /etc/bluetooth/bluetoothd start
}

device_bluetoothd_stop() {
    killall bluetoothd 2>/dev/null
}

# BT_HCI_WAIT (seconds, 5) and BT_BLUEALSA_ARGS (-p a2dp-source) tune the sequence.
device_bluetooth_up() {
    device_bluetooth_radio_up || return 1
    bt_wait_hci || return 1
    hciconfig hci0 up 2>/dev/null
    if ! pidof bluetoothd >/dev/null 2>&1; then
        ( cd / && device_bluetoothd_start ) </dev/null >/dev/null 2>&1
        _n=0
        while ! pidof bluetoothd >/dev/null 2>&1 && [ "$_n" -lt 5 ]; do
            sleep 1
            _n=$((_n + 1))
        done
        pidof bluetoothd >/dev/null 2>&1 || return 1
        sleep 1    # let it claim org.bluez: bluez-alsa 1.3.1 registers only at start
    fi
    bt_start_bluealsa
}

device_bluetooth_down() {
    bt_stop_bluealsa
    device_bluetoothd_stop
    device_bluetooth_radio_down
}

# Start a daemon away from its caller: no inherited descriptors (PyUI waits
# on its pipes), no working directory on the card (unmount), its own session.
bt_spawn() {
    if command -v setsid >/dev/null 2>&1; then
        ( cd / && exec setsid "$@" ) </dev/null >/dev/null 2>&1 &
    else
        ( cd / && exec "$@" ) </dev/null >/dev/null 2>&1 &
    fi
}

# Wait up to $1 seconds (BT_HCI_WAIT, 5) for the controller to appear as hci0.
# Some BusyBox builds have no fractional sleep.
bt_wait_hci() {
    _n=$(( ${1:-${BT_HCI_WAIT:-5}} * 10 ))
    while [ ! -d /sys/class/bluetooth/hci0 ] && [ "$_n" -gt 0 ]; do
        if sleep 0.1 2>/dev/null; then
            _n=$((_n - 1))
        else
            sleep 1
            _n=$((_n - 10))
        fi
    done
    [ -d /sys/class/bluetooth/hci0 ]
}

# Power-cycle the rfkill switch $1 (its state file) of a chip on a UART.
bt_rfkill_pulse() {
    echo 0 > "$1"
    sleep 1
    echo 1 > "$1"
    sleep 1
}

bt_start_bluealsa() {
    pidof bluealsa >/dev/null 2>&1 && return 0
    # shellcheck disable=SC2086 # the options split on purpose
    bt_spawn bluealsa ${BT_BLUEALSA_ARGS:--p a2dp-source}
}

# A wedged bluealsa (bluez-alsa 1.3.1, seen on the Zero 40) ignores SIGTERM:
# the stuck thread is its main loop.
bt_stop_bluealsa() {
    killall bluealsa 2>/dev/null || return 0
    _n=0
    while pidof bluealsa >/dev/null 2>&1 && [ "$_n" -lt 2 ]; do
        sleep 1
        _n=$((_n + 1))
    done
    killall -9 bluealsa 2>/dev/null
    return 0
}

# The headsets' A2DP volume controls. ALSA cuts names at 43 characters
# ("<name> - A2DP Playback Volum"), so match A2DP anywhere and skip the switch.
bt_headset_volume_controls() {
    ${BTCTL_TIMEOUT:-timeout 2} amixer -D bluealsa scontrols 2>/dev/null |
        sed -n "s/^Simple mixer control '\(.*A2DP.*\)',0$/\1/p" | grep -v ' Switc'
}

# The 0-20 level on each headset, bounded so a hung bluealsa cannot block the keys;
# a board with another volume path overrides it.
bt_headset_volume() {
    pidof bluealsa >/dev/null 2>&1 || return 0
    bt_headset_volume_controls | while read -r _ctl; do
        ${BTCTL_TIMEOUT:-timeout 2} amixer -D bluealsa sset "$_ctl" "$(( $1 * 127 / 20 ))" >/dev/null 2>&1
    done
}

device_bt_audio_connected() {
    bt_headset_volume "$(get_volume_level)"
}

# Whether wifi_watchdog.sh restarts a link that has no address. Off where the OS owns the radio.
device_wifi_watchdog_enabled() {
    ! device_manages_own_wifi
}

device_system_handles_sdcard_unmount() {
    # return 0 = true
    # return non-zero = false
    log_message "Missing device_system_handles_sdcard_unmount function; assuming it does" -v
    return 0
}

device_needs_strict_unmount() {
    # return 0 = true
    # return non-zero = false
    #
    # Whether save_poweroff_stage2.sh should take its strict unmount path:
    # resolve the mount point from /proc/mounts rather than guessing it from
    # cpuinfo, kill cwd/exe holders as well as fd holders, retry the umount, and
    # escalate the power command if init does not act on it.
    #
    # That path exists for the Anbernic XX under BaseOS, where the old code
    # matched nothing and unmounted nothing. Every other device already had a
    # shutdown that worked, and stage 2 is the last thing that runs before the
    # power is cut - the worst place in the tree to carry a change no one has
    # tested on that hardware. So it is off by default and each device opts in.
    return 1
}

device_power_transition_bypasses_init() {
    # return 0 = true
    # return non-zero = false
    #
    # Whether `poweroff`/`reboot` can be trusted to do anything on this device.
    # The busybox applets only signal PID 1 and return; if init is blocked for
    # the whole Spruce session those signals are never serviced and the device
    # just sits there with its card unmounted. A device
    # answering true tells stage 2 to skip the plain applets and the 10 s waits
    # on them, take the filesystems down the REISUB way (sysrq s/u/s) and call
    # the forced form straight away, which is reboot(2) and needs no init.
    # Only meaningful together with device_needs_strict_unmount. Default off.
    return 1
}

device_prepare_for_reboot() {
    # Runs on the reboot path only, after apps are closed and before stage 2
    # takes the card away - the last moment the device layer is still on hand.
    # For hardware where the plain kernel restart does not come back: the
    # Miniloong's rk817 is configured to power-cycle every rail on a SoC reset
    # ("reset the dev", pmic-reset-func 0) and the unit stays off, so it flips
    # the PMIC to register-only reset first (SPR-HIGH-051). Default: nothing.
    :
}

device_write_default_asound_rc() {
    # Do these need to be unique per device? Don't have a way 
    # to test currently
    log_message "Missing device_write_default_asound_rc function" -v
}

device_on_bt_audio_route() {
    # asound-setup.sh passes the headset's MAC after routing to it, or nothing for the
    # device's own output, for firmware whose volume path must know. Default: nothing.
    :
}

# USB sound cards (headsets, DACs). A board turns this on when its volume path
# follows the card, by testing ASOUND_SPRUCE_PCMS, which routing needs. PyUI asks
# it through App/PyUI/get-usb-audio-supported.sh. Default: off.
device_usb_audio_supported() {
    return 1
}

# PyUI opens its mixer after its first frame is drawn, not before it. Default: off.
# PyUI asks through App/PyUI/get-audio-option.sh, like the idle release below.
device_defer_startup_audio() {
    return 1
}

# PyUI closes its audio device after an idle spell with nothing playing (SDL keeps an
# open device's thread writing silence) and reopens it for the next sound. A board turns
# this on after a listen test for pops; PyUI asks through App/PyUI/get-audio-option.sh.
device_idle_release_audio() {
    return 1
}

# PyUI's settings-file watchers sleep until inotify reports a change, instead of looking
# every 0.2 s. Default: off. launch.sh exports FILE_WATCH_EVENT_TYPE (INOTIFY or POLLING).
device_pyui_file_events() {
    return 1
}

# The connected audio device's MAC, if any.
bt_connected_audio_mac() {
    pidof bluetoothd >/dev/null 2>&1 || return 1
    _bt_to="${BTCTL_TIMEOUT:-timeout 2}"
    for _mac in $($_bt_to bluetoothctl devices 2>/dev/null | awk '{print $2}'); do
        _info="$($_bt_to bluetoothctl info "$_mac" 2>/dev/null)" || continue
        echo "$_info" | grep -q "Connected: yes" || continue
        if echo "$_info" | grep "Name" | cut -d ' ' -f2- | grep -iqE "headset|speaker|audio|earbud|headphone"; then
            echo "$_mac"
            return 0
        fi
        case "$(echo "$_info" | grep "Icon" | awk '{print $2}')" in
            audio-headset|audio-card|audio-headphones) echo "$_mac"; return 0 ;;
        esac
    done
    return 1
}

# bluealsa holds an A2DP stream: the headset can be played to now.
bt_audio_ready() {
    ${BTCTL_TIMEOUT:-timeout 2} bluealsa-aplay -L 2>/dev/null | grep -q '^bluealsa:.*PROFILE=a2dp'
}

# The ALSA device PyUI plays through (get-bt-audio-device.sh): a USB card,
# spruce_bt or spruce_speaker with ASOUND_SPRUCE_PCMS, else the headset or nothing.
bt_audio_device() {
    if [ "$ASOUND_SPRUCE_PCMS" = 1 ]; then
        # Named directly, not as spruce_usb: a card plugged in after PyUI read
        # .asoundrc is missing from its copy.
        if usb_audio_read_route; then
            # shellcheck disable=SC2086 # card, device and usbbus, split on purpose
            set -- $usb_routed
            echo "plughw:$1,$2"
            return 0
        fi
        grep -q "^pcm.spruce_bt" "$HOME/.asoundrc" 2>/dev/null || return 0
        if bt_audio_ready && bt_connected_audio_mac >/dev/null; then
            echo spruce_bt
        else
            echo spruce_speaker
        fi
        return 0
    fi
    bt_audio_ready || return 0
    _mac="$(bt_connected_audio_mac)" && echo "bluealsa:DEV=$_mac,PROFILE=a2dp"
}


device_get_hw_epoch() {
    # hwclock output like: Sat Jan 10 14:23:54 2026  0.000000 seconds
    hw_output=$(hwclock 2>/dev/null)
    set -- $hw_output
    MON=$2
    DAY=$3
    TIME=$4
    YEAR=$5
    
    # Convert month name to number
    case "$MON" in
        Jan) MM=01 ;;
        Feb) MM=02 ;;
        Mar) MM=03 ;;
        Apr) MM=04 ;;
        May) MM=05 ;;
        Jun) MM=06 ;;
        Jul) MM=07 ;;
        Aug) MM=08 ;;
        Sep) MM=09 ;;
        Oct) MM=10 ;;
        Nov) MM=11 ;;
        Dec) MM=12 ;;
        *) MM=00 ;;  # fallback
    esac

    HW_STR="${YEAR}-${MM}-${DAY} ${TIME}"

    # Convert to epoch seconds
    date -d "$HW_STR" +%s 2>/dev/null
}

device_extra_wifi_setup() {
    # Do these need to be unique per device? Don't have a way
    # to test currently
    log_message "Missing device_extra_wifi_setup function"
}

# Which DHCP client this device uses, and how to stop it.
#
# These exist because a device that needs a different client had nowhere to say
# so: enable_wifi hardcoded udhcpc, and the only per-device hook was
# device_extra_wifi_setup, which runs *in addition to* it rather than instead of
# it. The Anbernic XX line used that hook to run "dhclient wlan0" - a binary
# that is not installed on that platform - so it logged a DHCP client it never
# actually started, on top of the udhcpc that was really doing the work.
#
# The default is the udhcpc invocation enable_wifi used to run inline, so every
# device that does not override these behaves exactly as before. The "already
# running" guard lives in the hook rather than the caller because the check is
# client-specific.
device_start_dhcp_client() {
    pgrep -f "udhcpc.*wlan0" >/dev/null || run_udhcpc_with_hostname -i wlan0 -b -t 5 -T 3
}

# Runs udhcpc with the hostname option. A udhcpc without -x support exits 1, so
# retry once without it rather than leave wifi with no IP. Returns the last status.
run_udhcpc_with_hostname() {
    # shellcheck disable=SC2086 # intentional: SPRUCE_HOSTNAME is [a-z0-9-] only
    udhcpc "$@" ${SPRUCE_HOSTNAME:+-x hostname:$SPRUCE_HOSTNAME}
    udhcpc_rc=$?
    if [ "$udhcpc_rc" -eq 1 ] && [ -n "${SPRUCE_HOSTNAME:-}" ]; then
        log_message "udhcpc rejected -x hostname:$SPRUCE_HOSTNAME; retrying without it"
        udhcpc "$@"
        udhcpc_rc=$?
    fi
    return "$udhcpc_rc"
}

# Sets the kernel hostname (enable_wifi calls it before starting DHCP).
device_set_hostname() {
    hostname "$1" 2>/dev/null
}

device_stop_dhcp_client() {
    killall -9 udhcpc 2>/dev/null
}

# ---------------------------------------------------------------------------
# Boot-session hooks (see spruce/scripts/boot/session.sh).
#
# The on-card session supervisor calls these around runtime.sh. Defaults are
# no-ops so every platform behaves exactly as before the supervisor existed;
# a device opts in by overriding them in its ${PLATFORM}.sh file.
# ---------------------------------------------------------------------------

# Extra preflight before runtime.sh is started. Return non-zero to refuse the
# boot (the supervisor then hands the device to stock); log the reason first.
device_boot_preflight() {
    return 0
}

# Runs once per boot before runtime.sh, after platform detection. The place for
# work the stock firmware would have done and Spruce now owns (codec init,
# compositor decisions, remounts) - not for watchdogs, which belong in
# launch_startup_watchdogs.
device_boot_pre_session() {
    return 0
}

# How to hand this boot to the vendor UI when Spruce cannot or will not run.
# Print a command line to exec, or nothing when the rootfs stub owns that hand-off
# (the supervisor then just returns to it). The Flip prints its stock launcher;
# devices whose stub blocks the stock init script leave this empty.
device_stock_ui_command() {
    printf ''
}

treat_dpad_as_analog() {
     log_message "Missing treat_dpad_as_analog function; assuming it does not the capability" -v
}

treat_dpad_as_dpad() { 
     log_message "Missing treat_dpad_as_dpad function; assuming it does not the capability" -v
}

swap_dpad_analog_toggle() { 
    log_message "Missing swap_dpad_analog_toggle function; assuming it does not the capability" -v
}

enable_dpad_to_analog() {
    log_message "Missing enable_dpad_to_analog function"
}

enable_dpad_to_mouse() {
    log_message "Missing enable_dpad_to_mouse function"
}
