import os

# Where spruce lives; runtime.sh exports it for everything it starts.
SPRUCE_ROOT = os.environ.get("SPRUCE_ROOT", "/mnt/SDCARD")
os.environ.setdefault("SPRUCE_ROOT", SPRUCE_ROOT)


def expand_root(value):
    """$SPRUCE_ROOT and ${SPRUCE_ROOT} in a config value, or in every string inside one, as the
    real root. Nothing else is expanded, so other $ in a command reach its shell intact."""
    if isinstance(value, str):
        return value.replace("${SPRUCE_ROOT}", SPRUCE_ROOT).replace("$SPRUCE_ROOT", SPRUCE_ROOT)
    if isinstance(value, list):
        return [expand_root(v) for v in value]
    if isinstance(value, dict):
        return {k: expand_root(v) for k, v in value.items()}
    return value
