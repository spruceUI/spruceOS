import os
import threading

from utils.logger import PyUiLogger


class BackgroundFileWriter:
    """Writes small files without the caller waiting for the SD card, which can take longer
    than drawing a screen. Files are replaced whole, and only the newest text of each is written.

    Its thread lives only while there is something to write, and is not a daemon: ending PyUI
    with sys.exit() waits for it. os._exit does not, so leave through PyUiExit instead."""

    def __init__(self):
        self._waiting = {}  # path -> text
        self._writing = False
        self._changed = threading.Condition()

    def write(self, path, text):
        with self._changed:
            self._waiting[path] = text
            if not self._writing:
                self._writing = True
                threading.Thread(target=self._write_all, name="FileWriter", daemon=False).start()

    def flush(self):
        """Wait until everything given to write() so far is on the card."""
        with self._changed:
            self._changed.wait_for(lambda: not self._writing)

    def _write_all(self):
        while True:
            with self._changed:
                if not self._waiting:
                    self._writing = False
                    self._changed.notify_all()
                    return
                path, text = self._waiting.popitem()
            try:
                self._replace(path, text)
            except Exception as e:
                PyUiLogger.get_logger().error(f"Failed to write {path}: {e}")

    def _replace(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp_path = f"{path}.tmp"
        with open(tmp_path, 'w') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
