import json
import os
import shutil

from themes.theme_options import ThemeOptions
from utils.logger import PyUiLogger


class ThemeReset:
    """The settings "Reset theme settings" goes back to, kept beside each theme config.

    config.json.orig is the config as it was before the first change; an empty one (made by
    spruceRestore.sh) means PyUI scaled the config from config.json and can do so again.
    config.json.default is what the user saved as default, and wins over it.
    archiveUnpacker.sh, spruceBackup.sh and spruceRestore.sh know these names too.
    """
    ORIGINAL = ".orig"
    DEFAULT = ".default"

    def __init__(self, config_path):
        self._config = config_path
        self._original = config_path + self.ORIGINAL
        self._default = config_path + self.DEFAULT

    def _copy(self, src, dest):
        tmp = dest + ".tmp"
        shutil.copyfile(src, tmp)
        os.replace(tmp, dest)

    def keep_original(self):
        """Called before a config is written. A failure must not stop the setting from being saved."""
        try:
            if os.path.isfile(self._config) and not os.path.exists(self._original):
                self._copy(self._config, self._original)
        except OSError:
            PyUiLogger.get_logger().exception(f"Could not keep the original of {self._config}")

    def save_default(self):
        self._copy(self._config, self._default)

    def forget(self):
        """The theme replaced this config, so what was kept of the old one no longer fits it."""
        for kept in (self._original, self._default):
            try:
                os.remove(kept)
            except FileNotFoundError:
                pass

    def _is_config(self, path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return isinstance(json.load(f), dict)
        except (OSError, ValueError):
            return False

    def _recolor(self, theme_dir):
        """The colors chosen in the theme options may have changed since the copy was made."""
        manifest = ThemeOptions.load_manifest(theme_dir)
        applied = ThemeOptions.read_applied(theme_dir, manifest) if manifest is not None else None
        if applied is None:
            return
        config_keys = ThemeOptions._colors_section(manifest).get("configKeys")
        if isinstance(config_keys, dict) and config_keys:
            ThemeOptions._patch_json_file(self._config, config_keys, applied["colors"])

    def reset(self, theme_dir):
        """Put the saved default, or else the original, back. False when there are none to go back to.

        The caller restarts PyUI afterwards.
        """
        for kept in (self._default, self._original):
            if self._is_config(kept):
                self._copy(kept, self._config)
                self._recolor(theme_dir)
                return True

        if (os.path.basename(self._config) != "config.json"
                and os.path.isfile(self._original) and os.path.getsize(self._original) == 0):
            os.remove(self._config)
            os.remove(self._original)
            return True
        return False
