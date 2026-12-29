import os
import threading


class LogRotation:
    """Moves a log's older files up one (pyui.log -> pyui.1.log -> pyui.2.log...) at a launch."""

    OLD_LOGS_KEPT = 5

    def __init__(self, log_dir, name="pyui"):
        self.base = os.path.join(log_dir, name)
        self.log = f"{self.base}.log"
        self.last = f"{self.log}.tmp"

    def start(self):
        """Frees the log's name, and returns the thread that numbers the old ones. Each rename
        takes ~25 ms on a slow SD card, so the launch waits for the first one only."""
        self._try(self._set_last_aside)
        thread = threading.Thread(target=self._try, args=(self._number_old_logs,), name="LogRotation")
        thread.start()
        return thread

    def _try(self, step):
        try:
            step()
        except OSError as e:
            print(f"Error rotating logs (likely RO filesystem): {e}")

    def _set_last_aside(self):
        if os.path.exists(self.log):
            os.replace(self.log, self.last)

    def _number_old_logs(self):
        if not os.path.exists(self.last):
            return
        for i in range(self.OLD_LOGS_KEPT - 1, 0, -1):
            if os.path.exists(f"{self.base}.{i}.log"):
                os.replace(f"{self.base}.{i}.log", f"{self.base}.{i + 1}.log")
        os.replace(self.last, f"{self.base}.1.log")
