#!/bin/sh

. /mnt/SDCARD/spruce/scripts/helperFunctions.sh

# darkmoss devices have the X and Y buttons swapped compared to the rest of the family. This function swaps them in config.ini so that vtree sees them correctly.
swap_x_and_y_buttons() {
    if [ -f "$CONFIG" ]; then
        sed -i -e 's/^OskKeyBksp=x/OskKeyBksp=y/' \
                -e 's/^OskKeyShift=y/OskKeyShift=x/' \
                -e 's/^KeyMenu=y/KeyMenu=x/' "$CONFIG"
    fi
}

restore_x_and_y_buttons() {
    if [ -f "$CONFIG" ]; then
        sed -i -e 's/^OskKeyBksp=y/OskKeyBksp=x/' \
                -e 's/^OskKeyShift=x/OskKeyShift=y/' \
                -e 's/^KeyMenu=x/KeyMenu=y/' "$CONFIG"
    fi
}


# Disable idle/shutdown timer while file manager is open
killall -q idlemon 2>/dev/null
killall -q idle_watchdog.sh 2>/dev/null

APP_DIR="$(dirname "$0")"
FILEMANAGER_HOME="/mnt/SDCARD/Saves/filemanager"

# vtree only reads the config.ini beside its binary, and updates replace that folder. The copy kept across
# updates is in Saves: put it in place before vtree starts and take vtree's back when it exits.
CONFIG="$APP_DIR/config.ini"
SAVED_CONFIG="$FILEMANAGER_HOME/config.ini"
[ -f "$SAVED_CONFIG" ] && cp "$SAVED_CONFIG" "$CONFIG"

export HOME="$FILEMANAGER_HOME"
cd "$APP_DIR"
/mnt/SDCARD/spruce/scripts/asound-setup.sh "$APP_DIR"

LOG_PATH="/mnt/SDCARD/Saves/spruce/vtree-${PLATFORM}.log"

# Force vtree to re-auto-detect screen res every launch (config.ini is shared
# across devices but the saved dims would be stale if you swap cards between
# Brick/TSPS/Flip/etc.). Other settings (theme, keybinds) are preserved.
if [ -f "$CONFIG" ]; then
    sed -i -e 's/^ScreenWidth=.*/ScreenWidth=0/' \
           -e 's/^ScreenHeight=.*/ScreenHeight=0/' \
           -e 's/^Rotation=.*/Rotation=0/' "$CONFIG"

    # Follow the UI language when vtree has a file for it (lang/<Language>.ini
    # uses the same names as PyUI's lang/<Language>.json).
    ui_language="$(get_ui_language)"
    if [ -n "$ui_language" ] && [ -f "$APP_DIR/lang/$ui_language.ini" ]; then
        sed -i "s/^Language=.*/Language=$ui_language/" "$CONFIG"
    fi
fi

case "$PLATFORM_FAMILY" in
    "darkmoss")
        swap_x_and_y_buttons
        export VTREE_GLES=1
        ;;
    "h700")
        restore_x_and_y_buttons
        export_sdl_gamecontroller_map positional
        ;;
    *)
        restore_x_and_y_buttons
        ;;
esac

case "$PLATFORM" in
    "A30")
        export LD_LIBRARY_PATH="$APP_DIR/lib-A30:$LD_LIBRARY_PATH"
        killall -q -USR2 joystickinput
        ./vtree.a30 --rotate=3 >"$LOG_PATH" 2>&1
        killall -q -USR2 joystickinput
        ;;
    "MiyooMini")
        # freemma releases the display from PyUI before vtree takes over.
        export PATH="/mnt/SDCARD/spruce/miyoomini/bin:$PATH"
        export LD_LIBRARY_PATH="/mnt/SDCARD/spruce/miyoomini/lib:$LD_LIBRARY_PATH"
        export SDL_VIDEODRIVER=mmiyoo
        export SDL_AUDIODRIVER=mmiyoo
        export EGL_VIDEODRIVER=mmiyoo
        export SDL_MMIYOO_DOUBLE_BUFFER=1
        freemma
        ./vtree.mini >"$LOG_PATH" 2>&1
        ;;
    *)
        ./vtree.aarch64 >"$LOG_PATH" 2>&1
        ;;
esac

[ -f "$CONFIG" ] && mkdir -p "$FILEMANAGER_HOME" && cp "$CONFIG" "$SAVED_CONFIG"
sync
