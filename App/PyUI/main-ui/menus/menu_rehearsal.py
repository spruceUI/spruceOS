import time

from controller.controller import Controller
from display.display import Display
from menus.menu_preloader import MenuPreloader
from utils.logger import PyUiLogger


class RehearsalOver(BaseException):
    """Leaves a menu that is being rehearsed. Not an Exception, so that no menu handles it."""


class MenuRehearsal:
    """Draws the first screen of menus nobody has opened yet, without showing it, while the
    user is idle on another one. What makes a first time slow (reading configs, opening fonts,
    drawing texts, decoding icons) is kept, so the real first time is as fast as later ones.

    A menu runs its own code up to its first frame. Display then calls frame_drawn() instead of
    presenting it, which leaves the menu again. A button pressed meanwhile ends the rehearsal at
    the next text or image; it carries on when the user is idle again."""

    # Longer than the time between two presses of someone moving around
    IDLE_SECONDS = 0.25

    def __init__(self, menus):
        """menus: what opens each menu, most used first. They must not change anything before
        their first frame."""
        self._waiting = list(menus)

    def continue_if_idle(self):
        """Rehearse the next menu if the user is idle. Call it on the UI thread after a wait for
        input, from a screen that is drawn again right after."""
        if not self._waiting or not MenuPreloader.finished or Controller.last_controller_input is not None:
            return
        if time.monotonic() - Display.last_change_time() < self.IDLE_SECONDS:
            return
        if self._rehearse(self._waiting[0]):
            self._waiting.pop(0)

    def checkpoint(self):
        """Display is about to draw something."""
        if Controller.controller_interface.has_pending_input():
            self._interrupted = True
            raise RehearsalOver()

    def frame_drawn(self):
        """Display would present the frame now."""
        raise RehearsalOver()

    def _rehearse(self, open_menu):
        """False if a button ended it early."""
        self._interrupted = False
        Display.rehearsal = self
        try:
            open_menu()
        except RehearsalOver:
            pass
        except Exception:
            # Opening the menu for real reports the problem where it matters
            PyUiLogger.get_logger().warning("Could not rehearse a menu", exc_info=True)
        finally:
            Display.rehearsal = None
            # What it drew is not part of the next frame
            Display._frame_draws = []
            Display.next_frame.forget()
            Display._add_index_last_args = None
        # Not a gap between two waits for input: get_input would throw away what was pressed in it
        Controller.last_input_time = time.monotonic()
        return not self._interrupted
