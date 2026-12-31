import os

from utils.logger import PyUiLogger


class UiThreadPriority:
    """Lets the thread that draws the menu go before the rest of the system. Every button press
    also wakes the CFW's button scripts, which otherwise take the CPU just as a frame is due."""

    NICE = -15

    def raise_current_thread(self):
        """What this thread starts, a script or another thread, keeps the normal priority."""
        # Windows and macOS, where only the desktop version runs, have no such thing
        if not hasattr(os, "SCHED_RESET_ON_FORK"):
            return
        try:
            # First, so that nothing can start with the raised priority
            os.sched_setscheduler(0, os.SCHED_OTHER | os.SCHED_RESET_ON_FORK, os.sched_param(0))
            os.setpriority(os.PRIO_PROCESS, 0, self.NICE)  # on Linux: of this thread only
        except OSError as e:
            PyUiLogger.get_logger().info(f"Could not raise the menu's priority: {e}")
