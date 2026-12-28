#!/bin/sh
# The Brick Pro's speaker amp: speaker-amp.sh {on|off}. PyUI's SPEAKER_AMP_CMD (BrickPro.cfg).
#
# The amp stays on even when nothing plays and amplifies board noise into an audible hiss
# (#1616; the real fix belongs in TrimUI's driver, trimui/firmware_brickpro#5). Wired
# headphones are unaffected: plugging them in mutes the speaker in hardware.

switch_amp() {
    amixer -q -c 0 cset "name=HpSpeaker Switch" "$1"
}

case "$1" in
    on) switch_amp on ;;
    # Changing the volume powers the amp back on while the control still reads "off", and the
    # driver ignores a write that doesn't change the value: go through "on" to make "off" stick.
    off) switch_amp on; switch_amp off ;;
    *)
        echo "Usage: $0 {on|off}" >&2
        exit 2
        ;;
esac
