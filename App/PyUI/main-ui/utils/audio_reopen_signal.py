"""spruce asks the menu to reopen its audio output with SIGWINCH (docs/audio_reopen_readme.txt).

The handler only writes a byte to a pipe and a thread does the reopen, so the handler takes no lock. SIGWINCH is
ignored by default, so a request that reaches a helper-mode PyUI, or the menu before listen(), does nothing.
"""

import os
import signal
import threading

from utils.logger import PyUiLogger


class AudioReopenSignal:
    def __init__(self):
        self._pipe = None

    def _note_request(self, signum, frame):
        try:
            os.write(self._pipe[1], b"r")
        except OSError:
            pass  # the pipe is full: a reopen is already waiting

    def listen(self, reopen):
        """The menu only, on the main thread: call reopen() on a thread after each request (a burst makes one)."""
        if self._pipe is not None:
            return
        if not hasattr(signal, "SIGWINCH"):
            return  # Windows, where only the desktop version runs
        self._pipe = os.pipe()
        os.set_blocking(self._pipe[1], False)
        threading.Thread(target=self._serve, args=(reopen,), name="AudioReopen", daemon=True).start()
        signal.signal(signal.SIGWINCH, self._note_request)

    def _serve(self, reopen):
        while True:
            os.read(self._pipe[0], 64)
            try:
                reopen()
            except Exception as e:
                PyUiLogger.get_logger().warning(f"Audio reopen on request failed: {e}")
