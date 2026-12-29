import os
import sys

from utils.logger import PyUiLogger


class StartupFiles:
    """Lists the files PyUI had loaded by its first frame, so the CFW can read them into the
    page cache early in the next boot. See docs/startup_files_readme.txt."""

    ENV_VAR = "PYUI_STARTUP_FILES"  # where the list goes; launch.sh exports it
    # Python itself and the GPU driver are left out: reading them whole holds up the rest of
    # the boot for longer than it saves PyUI (measured on the Smart Pro S).
    MAX_BYTES = 1024 * 1024
    MAPS = "/proc/self/maps"

    def __init__(self, list_path=None):
        self.list_path = list_path or os.environ.get(self.ENV_VAR)

    def save(self):
        """Adds what this launch loaded to the list. The card is written only when a file is
        new: which menu comes first differs between launches."""
        if not self.list_path:
            return
        try:
            known = self._read()
            listed = set(known)
            new = [path for path in self._loaded() if path not in listed and self._is_wanted(path)]
            if new:
                self._write([path for path in known if self._is_wanted(path)] + new)
        except OSError as e:
            PyUiLogger.get_logger().warning(f"Could not save the startup file list: {e}")

    def _loaded(self):
        paths = []
        for module in list(sys.modules.values()):
            path = getattr(module, "__cached__", None) or getattr(module, "__file__", None)
            if isinstance(path, str):
                paths.append(path)
        paths.extend(self._mapped_files())
        return list(dict.fromkeys(paths))

    def _mapped_files(self):
        try:
            with open(self.MAPS, encoding="utf-8", errors="replace") as maps:
                fields = [line.rstrip("\n").split(None, 5) for line in maps]
        except OSError:
            return []
        return [f[5] for f in fields if len(f) == 6 and f[5].startswith("/") and not f[5].startswith("/dev/")]

    def _is_wanted(self, path):
        return os.path.isfile(path) and os.path.getsize(path) <= self.MAX_BYTES

    def _read(self):
        try:
            with open(self.list_path, encoding="utf-8") as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def _write(self, paths):
        temp_path = self.list_path + ".tmp"
        with open(temp_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(paths) + "\n")
        os.replace(temp_path, self.list_path)
