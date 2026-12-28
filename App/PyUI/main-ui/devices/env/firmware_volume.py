import threading
import time

from devices.utils.file_watcher import FileWatcher
from display.display import Display


class FirmwareVolume:
    """A volume the firmware's own key daemon owns: PyUI only shows it.

    The daemon saves it in the stock settings file, or keeps it in shared memory
    (a SharedMemoryLevel), which is read instead while the daemon has it.
    """

    # Of the daemon's 0-20 to PyUI's 0-100.
    STEP = 5

    def __init__(self, stock_settings, shared_level=None):
        self.stock_settings = stock_settings
        self.shared_level = shared_level if shared_level is not None and shared_level.attach() else None
        self.level = None

    def watch(self):
        if self.shared_level is not None:
            threading.Thread(target=self._poll, daemon=True).start()
        else:
            # The file is on jffs2, with one-second mtimes: two presses in a second look like
            # one, unless it is read again for a while after a change.
            self.watcher_thread, self.watcher_stop_event = FileWatcher().start_file_watcher(
                self.stock_settings.path, self.refresh, interval=0.2,
                repeat_trigger_for_mtime_granularity_issues=True)

    def _poll(self):
        while True:
            self.refresh()
            time.sleep(0.1)

    def refresh(self):
        level = self.shared_level.read() if self.shared_level is not None else self.stock_settings.volume()
        if level is None or level == self.level:
            return
        self.level = level
        Display.volume_changed(self.get_volume())

    def get_volume(self):
        return (self.level or 0) * self.STEP
