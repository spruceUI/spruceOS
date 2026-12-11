#!/bin/sh

. /mnt/SDCARD/spruce/scripts/helperFunctions.sh

ICON_PATH="/mnt/SDCARD/Themes/SPRUCE/icons/app/gamelist.png"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

start_pyui_message_writer
display_image_and_text "$ICON_PATH" "Extracting jar icons... this shouldn't take longer than a few seconds."

"$(get_python_path)" "$SCRIPT_DIR/extract_j2me_icons.py" "$1"

display_text_with_percentage_bar "Extracting jar icons" 100 "Done"
sleep 2
stop_pyui_message_writer
auto_regen_tmp_update
