"""The menu's farewell frame at power-off (docs/shutdown_readme.txt).

The SIGURG handler only notes the request. The main thread draws the farewell at
its next checkpoint (an input wait or a present) and then sleeps there until the
shell kills it.
"""

import signal
import threading

from utils.logger import PyUiLogger

class ShutdownFarewell:
    """Notes a power-off request and shows the farewell at the UI thread's next checkpoint."""

    def __init__(self):
        self._requested = False
        self._ui_thread = None
        self._show_farewell = None

    def _note_request(self, signum, frame):
        # Only a flag: drawing or locking here could deadlock the UI code. Python also
        # writes the signal to the wakeup fd (see arm), which ends an idle input wait.
        self._requested = True

    def listen(self):
        """Note power-off requests from now on. The menu only, on the main thread."""
        # Windows, where only the desktop version runs, has no such signal
        if hasattr(signal, "SIGURG"):
            signal.signal(signal.SIGURG, self._note_request)

    def arm(self, show_farewell, wakeup_fd=None):
        """Let the calling (main) thread's checkpoints call show_farewell(), at once if
        power-off was already requested. wakeup_fd (ControllerInterface.signal_wakeup_fd)
        wakes an idle input wait; without one the menu notices at its next redraw."""
        if wakeup_fd is not None:
            signal.set_wakeup_fd(wakeup_fd, warn_on_full_buffer=False)
        self._show_farewell = show_farewell
        self._ui_thread = threading.get_ident()
        self.checkpoint()

    def checkpoint(self):
        """Once power-off is requested, on the UI thread: show the farewell and never return."""
        if not self._requested or threading.get_ident() != self._ui_thread:
            return
        self._ui_thread = None  # drawing the farewell must not come back here
        try:
            self._show_farewell()
        except Exception:
            PyUiLogger.get_logger().exception("Could not show the farewell frame")
        # Keep the frame on screen until the shell kills us. SIGTERM still exits.
        while True:
            signal.pause()


class Shutdown:
    """Holds the one ShutdownFarewell, as Device holds the device: Shutdown.get_shutdown().checkpoint().
    It starts with one, so the apps outside PyUI that use Controller and Display need no setup."""
    _impl: ShutdownFarewell = ShutdownFarewell()

    @staticmethod
    def init(impl: ShutdownFarewell):
        Shutdown._impl = impl

    @staticmethod
    def get_shutdown() -> ShutdownFarewell:
        return Shutdown._impl
