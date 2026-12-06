"""What a session asks of the PyUI process it runs in (.agents/pyui.md, "In-process sessions").

PyUI is already up when a session starts: Spruce's menus run the app inside PyUI's own process.
The session reads Spruce's UI language and log level from it, borrows its texture caches and
gives them back empty, gives back PyUI's touch navigation view, shows a message when it fails,
and changes Spruce's settings through PyUI, which keeps them in memory and would otherwise
overwrite changes made to the file.
"""

from __future__ import annotations

import logging

from cheevos.ui.pyui import texture_budget

logger = logging.getLogger(__name__)

_before: dict[str, object] = {}  # PyUI state the session gives back


def enter() -> None:
    """Put PyUI's texture caches on the app's budget for the session."""
    from controller.controller import Controller
    from devices.device import Device
    from display.display import Display

    device = Device.get_device()
    texture_budget.install(Display, device.screen_width(), device.screen_height())
    _before["touch view"] = Controller.touch_navigation_view


def leave() -> None:
    """Free the session's textures, give PyUI back plain caches and its touch view."""
    from controller.controller import Controller
    from display.display import Display

    texture_budget.uninstall(Display)
    # PyUI's views make themselves the touch navigation view while they take input. Left in
    # place, the last of ours would keep the whole app alive after PyUI unloads it.
    Controller.touch_navigation_view = _before.pop("touch view", None)


def language() -> str:
    """Return the language Spruce's UI is set to.

    Returns:
        Its name as PyUI names its language files, e.g. ``"Catalan"``.
    """
    from utils.py_ui_config import PyUiConfig

    return PyUiConfig.get_language() or "English"


def log_level() -> int:
    """Return Spruce's PyUI log level, defaulting to WARNING if unset."""
    from utils.cfw_system_config import CfwSystemConfig

    level = CfwSystemConfig.get_log_level()
    return logging.WARNING if level is None else level


def show_message(text: str, seconds: float) -> None:
    """Show a message on a blank screen, the way Spruce shows its own.

    Args:
        text: The message; PyUI wraps it to the screen.
        seconds: How long it stays, blocking.
    """
    from display.display import Display

    Display.display_message(text, int(seconds * 1000))


def set_spruce_setting(section: str, name: str, value: str) -> None:
    """Change one of Spruce's text settings, when it has that setting and another value.

    PyUI saves Spruce's settings file and runs the setting's change command.

    Args:
        section: Settings section, e.g. ``"RetroAchievements Settings"``.
        name: Setting key, e.g. ``"webApiKey"``.
        value: The new value.
    """
    from utils.cfw_system_config import CfwSystemConfig

    current = CfwSystemConfig.get_selected_value(section, name)
    if isinstance(current, str) and current != value:
        CfwSystemConfig.set_menu_option(section, name, value)
        logger.info("Updated Spruce's %s setting", name)
