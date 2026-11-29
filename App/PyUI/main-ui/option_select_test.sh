#!/bin/bash

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

export PYSDL2_DLL_PATH="$SPRUCE_ROOT/App/PyUI/dll"
export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:/usr/miyoo/lib"

$SPRUCE_ROOT/spruce/flip/bin/python3 OptionSelectUI.py "title" /mnt/sdcard/options.json