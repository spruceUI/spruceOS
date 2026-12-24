"""spruce asks the menu to reopen its audio output with SIGWINCH (docs/audio_reopen_readme.txt).

The handler only writes a byte to a pipe and a thread does the reopen, so the handler takes no lock. SIGWINCH is
ignored by default, so a request that reaches a helper-mode PyUI, or the menu before listen(), does nothing.
"""

import os
import signal
import threading

from utils.logger import PyUiLogger


class AudioReopenSignal:
    _pipe = None

    @classmethod
    def _note_request(cls, signum, frame):
        try:
            os.write(cls._pipe[1], b"r")
        except OSError:
            pass  # the pipe is full: a reopen is already waiting

    @classmethod
    def listen(cls, reopen):
        """The menu only, on the main thread: call reopen() on a thread after each request (a burst makes one)."""
        if cls._pipe is not None:
            return
        cls._pipe = os.pipe()
        os.set_blocking(cls._pipe[1], False)
        threading.Thread(target=cls._serve, args=(reopen,), name="AudioReopen", daemon=True).start()
        signal.signal(signal.SIGWINCH, cls._note_request)

    @classmethod
    def _serve(cls, reopen):
        while True:
            os.read(cls._pipe[0], 64)
            try:
                reopen()
            except Exception as e:
                PyUiLogger.get_logger().warning(f"Audio reopen on request failed: {e}")
