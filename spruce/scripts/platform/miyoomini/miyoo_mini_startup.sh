#!/bin/sh


####################################################
## Note: This startup is different from the rest
## of the platforms, as MiyooMini does not support
## ADB over USB. Thus to make debugging easier we
## ensure we can at least get to ADB in case anything
## else goes wrong that would crash the startup
## sequence
####################################################

export PATH="/mnt/SDCARD/spruce/miyoomini/bin:/mnt/SDCARD/spruce/bin:$PATH"
export LD_LIBRARY_PATH="/mnt/SDCARD/spruce/miyoomini/lib/:/config/lib/:/customer/lib:/mnt/SDCARD/miyoo/lib"

# Read what PyUI loads into the page cache, ahead of its start in runtime.sh. The list leaves out files
# over 1 MB; on the Mini reading the start of Python and these two whole pays off.
(
    dd if=/mnt/SDCARD/spruce/bin/python/bin/python3.10 bs=64k count=46 of=/dev/null
    xargs cat < /mnt/SDCARD/Saves/spruce/pyui-startup-files-MiyooMini.txt
    cd /mnt/SDCARD && cat spruce/miyoomini/lib/libSDL2-2.0.so.0 spruce/miyoomini/lib/libSDL2_ttf-2.0.so
) >/dev/null 2>&1 &
export PYUI_FILES_READ_AHEAD=1

# A boot that the charger started shows a charge screen here and powers off, or returns to continue the boot.
# Before keymon, which would act on the POWER presses the charge screen reads.
sh /mnt/SDCARD/spruce/scripts/platform/miyoomini/charge_gate.sh

# The Plus's screen is off by ~8px unless /proc/ls is read, not sure why. That starts /dev/l, which keeps
# MI_SYS open, and the first process to open it after that waits ~2 s in the kernel. PyUI needs MI_SYS, so
# get this over with beside the rest of the boot; PyUI's first launch waits for this freemma, not its own.
. /mnt/SDCARD/spruce/scripts/platform/miyoomini/MiyooMini.cfg
if [ "$MINI_MODEL" = "MIYOO_MINI_PLUS" ]; then
    (
        cat /proc/ls
        _waits=0
        while [ "$_waits" -lt 50 ]; do
            for _pid in $(pidof l); do
                case "$(ls -l "/proc/$_pid/fd")" in *mi_sys*) break 2 ;; esac
            done
            usleep 10000
            _waits=$((_waits + 1))
        done
        exec freemma
    ) >/dev/null 2>&1 &
    echo $! > /tmp/boot_freemma_pid
fi

touch /mnt/SDCARD/spruce/bin/python/bin/MainUI
mount -o bind /mnt/SDCARD/spruce/bin/python/bin/python3.10 /mnt/SDCARD/spruce/bin/python/bin/MainUI

# As early as it can: runtime.sh would only get to it after loading its own helpers.
(
    . /mnt/SDCARD/spruce/scripts/helperFunctions.sh
    . /mnt/SDCARD/spruce/scripts/boot/pyui_prestart.sh
    run_pyui_prestart
) &
echo $! > /tmp/pyui_prestart_pid
export PYUI_PRESTARTED=1

# audioserver starts after the menu's first frame: device_after_first_frame in MiyooMini.sh.
/customer/app/keymon &

mount -o bind /mnt/SDCARD/spruce/miyoomini/etc/profile /etc/profile
mount -o bind /mnt/SDCARD/spruce/miyoomini/etc/passwd /etc/passwd
mount -o bind /mnt/SDCARD/spruce/miyoomini/etc/group /etc/group


mount -o bind /mnt/SDCARD/RetroArch/ra32.mini /mnt/SDCARD/RetroArch/retroarch

(
    # Not beside PyUI's start: wait until boot/after_first_frame.sh runs (the menu's first
    # frame). Give up after 20 s, so ADB still comes up when the rest of the boot crashes.
    _waits=0
    while [ ! -d /tmp/spruce_boot_jobs_started ] && [ "$_waits" -lt 40 ]; do
        sleep 0.5
        _waits=$((_waits + 1))
    done

    # On a first boot PyUI has not copied its template to Saves/ yet; read the
    # template it will copy instead of skipping the whole
    # bring-up and leaving wlan0 to PyUI minutes later, after firstboot.
    system_json="/mnt/SDCARD/Saves/miyoo-mini-system.json"
    [ -f "$system_json" ] || system_json="/mnt/SDCARD/App/PyUI/main-ui/devices/miyoo/mini/miyoo-mini-system.json"
    wifi_enabled="$(jq -r '.wifi // 0' "$system_json" 2>/dev/null)"
    # Only the Mini Plus and Mini Flip have the RTL8188FU radio; the OG Mini and
    # V4 do not, and the template's wifi=1 would otherwise send them through
    # insmod / axp_test / wpa_supplicant for nothing. Same discriminator as
    # is_mini_og in platform/MiyooMini.sh: axp_test ships only with the
    # AXP223 (WiFi) models.
    if [ -e /customer/app/axp_test ] && [ "${wifi_enabled:-0}" = "1" ]; then
        sh /mnt/SDCARD/spruce/scripts/network/wifi.sh apply --wait
        if [ "$(jq -r '.menuOptions."Network Settings".enableNetworkADB.selected // "False"' /mnt/SDCARD/Saves/spruce/spruce-config.json 2>/dev/null)" = "True" ]; then
            adbd &
        fi
    fi
) &

cd /mnt/SDCARD/spruce/scripts

./runtime.sh
