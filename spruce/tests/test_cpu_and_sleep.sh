#!/bin/sh
# platform/utils/cpu_control_functions.sh and sleep_functions.sh, on a fake /sys.
. "$(dirname "$0")/lib.sh"
new_card
load_helpers
. "$SCRIPTS/platform/utils/cpu_control_functions.sh"
. "$SCRIPTS/platform/utils/sleep_functions.sh"
log_message() { :; }

cpus="$T/sys/devices/system/cpu"
for n in 0 1 2 3 4 5 6 7; do mkdir -p "$cpus/cpu$n"; echo 1 > "$cpus/cpu$n/online"; done
mkdir -p "$cpus/cpu0/cpufreq" "$T/sys/dram"
for file in scaling_governor scaling_min_freq scaling_max_freq; do echo 0 > "$cpus/cpu0/cpufreq/$file"; done
online() { cat "$cpus"/cpu*/online | tr -d '\n'; }
cpu0() { (cd "$cpus/cpu0/cpufreq" && cat scaling_governor scaling_min_freq scaling_max_freq) | joined; }

cores_online 0135; check "listed cores only" 11010100 "$(online)"
cores_online 67 --no-offline; check "--no-offline adds" 11010111 "$(online)"
cores_online ""; check "no list changes nothing" 11010111 "$(online)"
save_cores_online; cores_online 0; check "one core for sleep" 10000000 "$(online)"
restore_cores_online; check "cores back after sleep" 11010111 "$(online)"
cores_online 0-9; check "bad list: cores 0-3" 11110000 "$(online)"

DEVICE_MIN_CORES_ONLINE=0 CPU_SMART_CORES_ONLINE=01 DEVICE_MAX_CORES_ONLINE=0123
DEVICE_POWERSAVE_LOW_FREQ=100 DEVICE_POWERSAVE_HIGH_FREQ=200
CPU_SMART_MIN_FREQ=300 CPU_SMART_MAX_FREQ='' CPU_SMART_FLOOR_FREQ='' CPU_SMART_GOVENOR=''
CPU_PERF_MAX_FREQ=900 CPU_OVERCLOCK_MAX_FREQ=999
CONSERVATIVE_POLICY_DIR="$T/none" GPU_GOVENOR_DIR="$T/none"
DRAM_DEVFREQ_DIR="$T/sys/dram" DRAM_MIN_FREQ=1 DRAM_MAX_FREQ=9 DRAM_POWERSAVE_GOVERNOR=powersave
set_powersave; check "powersave" "conservative 100 200 10000000" "$(cpu0) $(online)"
check "powersave: memory" "powersave 9 1" "$(cat "$T/sys/dram"/* | joined)"
set_smart; check "smart" "conservative 300 900 11000000" "$(cpu0) $(online)"
set_smart 500; check "smart with an emulator's minimum" "conservative 500 900" "$(cpu0)"
CPU_SMART_FLOOR_FREQ=600 CPU_SMART_MAX_FREQ=800
set_smart 500; check "smart: the platform's floor and ceiling" "conservative 600 800" "$(cpu0)"
set_performance; check "performance" "performance 900 900 11110000" "$(cpu0) $(online)"
set_overclock; check "overclock" "performance 999 999 11110000" "$(cpu0) $(online)"
check_status "lock released" 1 flag_check setting_cpu
flag_add setting_cpu --tmp
set_powersave; check "another change under way: left alone" "performance 999 999" "$(cpu0)"
check_status "its lock kept" 0 flag_check setting_cpu

# --- sleep timer
clock=1000
device_get_hw_epoch() { echo "$clock"; }
trigger_device_sleep() { echo slept >> "$T/slept"; }
WAKE_ALARM_PATH="$T/sys/wakealarm"; : > "$WAKE_ALARM_PATH"; : > "$T/slept"
check "no timer saved" false "$(device_woke_via_timer)"
check_status "no timer saved: nothing to continue" 1 device_continue_sleep
save_sleep_info 300
clock=1100
check "woken early" "false 200" "$(device_woke_via_timer) $(compute_remaining_sleep_time)"
device_continue_sleep
check "sleeps for the rest" "+200 slept" "$(cat "$WAKE_ALARM_PATH" "$T/slept" | joined)"
clock=1291
check "woken by the timer, give or take" true "$(device_woke_via_timer)"
clock=1300; : > "$T/slept"
device_continue_sleep
check "time is up: stays awake" "" "$(cat "$T/slept")"
set_wake_alarm 0 "$WAKE_ALARM_PATH"
check "no alarm for 0 seconds" "+200" "$(cat "$WAKE_ALARM_PATH")"
clear_wake_alarm "$WAKE_ALARM_PATH"
check "alarm cleared" 0 "$(cat "$WAKE_ALARM_PATH")"
clock=
check_status "clock unreadable" 1 save_sleep_info 300
SLEEP_CHARGER_SETTLE_SECONDS=1
device_lid_open() { echo 1; }
check_status "lid opened while waiting" 1 wait_for_charger_to_settle
device_lid_open() { echo 0; }
check_status "lid still closed" 0 wait_for_charger_to_settle

finish
