import atexit
import os
import threading

from utils.logger import PyUiLogger


class BackgroundFileWriter:
    """Writes small files without the caller waiting for the SD card, which can take longer
    than drawing a screen. Files are replaced whole, and only the newest text of each is written.

    Ending PyUI must wait for flush(). sys.exit() does that by itself. os._exit does not, so leave
    through PyUiExit instead."""

    # What is written while a menu opens would compete with drawing it
    DELAY_SECONDS = 0.25

    def __init__(self):
        self._waiting = {}  # path -> text
        self._writing = False
        self._flushing = 0
        self._thread = None  # kept once started: starting one takes several ms on a slow device
        self._changed = threading.Condition()

    def write(self, path, text):
        with self._changed:
            self._waiting[path] = text
            if self._thread is None:
                self._thread = threading.Thread(target=self._write_all, name="FileWriter", daemon=True)
                self._thread.start()
                atexit.register(self.flush)
            self._changed.notify_all()

    def flush(self):
        """Wait until everything given to write() so far is on the card."""
        with self._changed:
            self._flushing += 1
            self._changed.notify_all()
            try:
                self._changed.wait_for(lambda: not self._waiting and not self._writing)
            finally:
                self._flushing -= 1

    def _write_all(self):
        while True:
            with self._changed:
                self._writing = False
                self._changed.notify_all()
                self._changed.wait_for(lambda: self._waiting)
                self._changed.wait_for(lambda: self._flushing, timeout=self.DELAY_SECONDS)
                path, text = self._waiting.popitem()
                self._writing = True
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
