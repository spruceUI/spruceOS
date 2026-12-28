import os
import threading
import time

from utils.logger import PyUiLogger

class PollingFileWatcher():

    def _signature(self, path):
        # The size too: exFAT times can be 2 seconds coarse.
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)

    def _call(self, callback):
        try:
            callback()
        except Exception as e:  # one bad callback must not end the watching
            PyUiLogger.get_logger().warning(f"File watcher callback failed: {e}")

    def watch_file(self, path, callback, interval, repeat_trigger_for_mtime_granularity_issues, stop_event=None):
        last_seen = None
        prev_loop_executed_counter = 0.0
        try:
            last_seen = self._signature(path)
        except OSError:
            PyUiLogger.get_logger().warning(f"{path} not found for file watcher; waiting for it to appear.")
        else:
            # It may have changed between the caller's own read of it and now.
            self._call(callback)
        while stop_event is None or not stop_event.is_set():
            try:
                seen = self._signature(path)
                if last_seen is None:
                    PyUiLogger.get_logger().info(f"{path} appeared.")
                    last_seen = seen
                    self._call(callback)
                    if repeat_trigger_for_mtime_granularity_issues:
                        prev_loop_executed_counter = 2.0
                elif seen != last_seen:
                    PyUiLogger.get_logger().info(f"{path} detection changed.")
                    last_seen = seen
                    self._call(callback)
                    if repeat_trigger_for_mtime_granularity_issues:
                        prev_loop_executed_counter = 2.0
                elif(prev_loop_executed_counter > 0.0):
                    self._call(callback)
                    prev_loop_executed_counter -= interval
            except FileNotFoundError:
                PyUiLogger.get_logger().warning(f"{path} not found for file watcher.")
            if stop_event is not None:
                stop_event.wait(interval)
            else:
                time.sleep(interval)

    def start_file_watcher(self, path, callback, interval=1.0, repeat_trigger_for_mtime_granularity_issues=False):
        stop_event = threading.Event()
        thread = threading.Thread(
            target=self.watch_file,
            args=(path, callback, interval, repeat_trigger_for_mtime_granularity_issues, stop_event),
            daemon=True
        )
        thread.start()
        return thread, stop_event
