import os

from utils.py_ui_state import PyUiState


class PyUiExit:
    """The way to end PyUI at once, in place of os._exit(), which would lose what is still being
    written in the background. sys.exit() needs no help: it waits for that by itself."""

    def exit_now(self):
        PyUiState.writer.flush()
        os._exit(0)
