import time

from utils.logger import PyUiLogger


class ProcessWait:
    """Waits for a process someone else started, known by its PID, to exit."""

    def __init__(self, pid, name="process"):
        self.pid = str(pid)
        self.name = name

    def wait(self, timeout):
        """Returns once it has exited or after timeout seconds; at once if there is no such process."""
        if not self.pid.isdigit():
            return
        start = time.monotonic()
        while self._is_running():
            if time.monotonic() - start >= timeout:
                PyUiLogger.get_logger().warning(
                    f"{self.name} (pid {self.pid}) still running after {timeout} s; starting anyway")
                return
            time.sleep(0.01)
        PyUiLogger.get_logger().info(f"Waited {(time.monotonic() - start) * 1000:.0f} ms for {self.name}")

    def _is_running(self):
        try:
            with open(f"/proc/{self.pid}/stat") as stat:
                # The state follows the parenthesised name, which may itself contain spaces.
                return stat.read().rsplit(")", 1)[1].split()[0] != "Z"
        except (OSError, IndexError):
            return False
