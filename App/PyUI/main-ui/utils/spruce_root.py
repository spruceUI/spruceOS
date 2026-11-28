import os

# Where spruce lives; runtime.sh exports it for everything it starts.
SPRUCE_ROOT = os.environ.get("SPRUCE_ROOT", "/mnt/SDCARD")
