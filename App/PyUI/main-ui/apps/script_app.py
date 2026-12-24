"""Run a launch script while PyUI stays up and shows the script's messages.

An app or launchlist entry opts in with "launchInPyUI": true next to its "launch" script. Instead
of exiting so the CFW can run the script, PyUI runs it through the CFW's runner
("launchInPyUiCmd" in py-ui-config.json) and listens itself on the CFW's realtime message port
("realtimeMessagePort"), the one the CFW's message writer otherwise starts a second PyUI for. The menu needs no restart and
the script no changes; with PYUI_HOSTS_MESSAGES set, the CFW's message writer leaves the
socket to the menu. Without both keys the script runs
after PyUI exits, as before.

For scripts that show progress, maybe ask through an option list, and return. Not for ones
that need PyUI gone: unmounting the card, replacing PyUI's files, restoring settings PyUI keeps
in memory, starting another program that draws to the screen, or leaving a command in
/tmp/cmd_to_run.sh.

For app developers: App/PyUI/docs/apps_in_pyui_readme.txt.
"""

import os
import subprocess

from controller.controller import Controller
from utils.logger import PyUiLogger
from utils.py_ui_config import PyUiConfig
from utils.realtime_message_network_listener import RealtimeMessageNetworkListener

class ScriptApp:
    """Runs CFW scripts and commands while PyUI shows their messages."""

    HOSTED_ENV = "PYUI_HOSTS_MESSAGES"

    @classmethod
    def run(cls, folder, launch, *args):
        """Run a script with its arguments and show its messages. False if PyUI can't host it."""
        runner = PyUiConfig.get_launch_in_pyui_cmd()
        if not runner or not os.path.isfile(runner):
            return False
        if cls._host(["sh", runner, folder, launch, *args], launch) is None:
            return False
        # A trigger left for PyUI's next start (Game Nursery's box art): that start is now.
        from menus.main_menu import MainMenu  # here: the main menu imports the Apps menu
        MainMenu.check_for_boxart_resizing()
        return True

    @classmethod
    def run_command(cls, command):
        """Run a command (a list of arguments) and show its messages, without the CFW's app
        runner: for a settings action (a menu option's "actionCmd"), not an app, so no activity
        tracking. Its exit status, or None if PyUI can't host it."""
        return cls._host(command, command[0])

    @classmethod
    def _host(cls, command, name):
        """Run command with PyUI listening on the message port. Its exit status, or None if the
        port isn't configured or another writer holds it."""
        logger = PyUiLogger.get_logger()
        port = PyUiConfig.get_realtime_message_port()
        if not port:
            return None
        listener = RealtimeMessageNetworkListener(port, hosted=True)
        try:
            listener.bind()
        except OSError:
            # A message writer from elsewhere holds the socket: leave the script to the CFW.
            logger.warning(f"Message socket {port} is taken; not running {name} inside PyUI")
            listener.stop()
            return None

        env = cls._launcher_environment()
        env[cls.HOSTED_ENV] = "1"
        process = subprocess.Popen(
            command, env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        logger.info(f"Running {name} inside PyUI (pid {process.pid})")
        try:
            listener.start(until=lambda: process.poll() is not None)
        finally:
            status = process.wait()
            logger.info(f"{name} exited with status {status}")
            # Presses the script read itself (prompts, option lists) must not reach the menu.
            Controller.clear_input_queue()
        return status

    @staticmethod
    def _launcher_environment():
        """The environment the CFW gives the commands it runs.

        PyUI's launch.sh sets PyUI's own libraries, preloads and SDL drivers before starting it
        as a child, so its environment as it started is the CFW's.
        """
        try:
            with open(f"/proc/{os.getppid()}/environ", "rb") as source:
                items = source.read().split(b"\0")
            return dict(os.fsdecode(item).split("=", 1) for item in items if b"=" in item)
        except OSError:
            return dict(os.environ)
