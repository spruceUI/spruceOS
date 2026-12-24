import json
import os
import subprocess
import tempfile
import time

from controller.controller import Controller
from controller.controller_inputs import ControllerInput as Key
from display.display import Display
from menus.language.language import Language
from utils import throttle
from utils.user_prompt import UserPrompt
from views.grid_or_list_entry import GridOrListEntry
from views.view_creator import ViewCreator
from views.view_type import ViewType

SOCKET = "/tmp/tailscaled.sock"
BIN = "bin" if os.environ.get("PLATFORM_ARCHITECTURE") == "armhf" else "bin64"
CLI = [f"/mnt/SDCARD/spruce/{BIN}/Tailscale/bin/tailscaled", "--socket=" + SOCKET]
CLI_ENV = dict(os.environ, TS_BE_CLI="1")


def status():
    # An unauthenticated daemon can return a nonzero exit status with valid JSON.
    result = subprocess.run(CLI + ["status", "--json"], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=3, env=CLI_ENV)
    return json.loads(result.stdout)


def login():
    Display.display_message(Language.label("tailscaleRequesting", "Requesting sign-in code. B to cancel."))
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        image = os.path.join(directory, "login.png")
        process = subprocess.Popen(CLI + ["up", "--accept-dns=false"], env=CLI_ENV,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    Display.display_message(Language.label("tailscaleSignInFailed", "Sign-in failed") if process.returncode
                                            else Language.label("tailscaleConnected", "Connected"), 1500)
                    return
                if not os.path.exists(image):
                    url = status().get("AuthURL")
                    if url:
                        subprocess.run(["qrencode", "-s", "6", "-o", image],
                                       input=url.encode(), check=True, timeout=5)
                        Display.display_image(image, render_bottom_bar_icons_and_images=False)
                if Controller.get_input(timeout=0.5) and Controller.last_input() == Key.B:
                    return
            Display.display_message(Language.label("tailscaleTimedOut", "Sign-in timed out"), 1500)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


@throttle.limit_refresh(2, background=True)
def snapshot():
    try:
        return status()
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"BackendState": "Unavailable"}


def options(info):
    state = info.get("BackendState", "Starting")
    label = {"Running": Language.label("tailscaleConnected", "Connected"),
             "NeedsLogin": Language.label("tailscaleNeedsLogin", "Sign in required"),
             "NeedsMachineAuth": Language.label("tailscaleNeedsApproval", "Awaiting approval")}.get(state, state)
    rows = [GridOrListEntry(primary_text=Language.label("tailscaleConnection", "Connection"), value_text=label)]
    if state == "Running":
        ip = next((ip for ip in info.get("TailscaleIPs") or [] if ":" not in ip), "-")
        rows.append(GridOrListEntry(primary_text=Language.label("tailscaleIpAddress", "IP address"), value_text=ip))
        rows.append(GridOrListEntry(primary_text=Language.label("tailscaleLogOut", "Log out"), value=logout))
    elif state in ("NeedsLogin", "Stopped"):
        rows.append(GridOrListEntry(primary_text=Language.label("tailscaleSignIn", "Sign in with QR code"), value=login))
    return rows


def logout():
    # Don't let the A press that opened the prompt confirm logout.
    while Controller.still_held_down():
        Controller.controller_interface.force_refresh()
        time.sleep(0.01)
    Controller.clear_last_input()
    if UserPrompt.prompt_yes_no("Tailscale", [Language.label("tailscaleLogout", "Log out of Tailscale?")]):
        subprocess.run(CLI + ["logout"], check=True, timeout=8, env=CLI_ENV,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def show_tailscale(input_value):
    if input_value != Key.A:
        return
    title = Language.label("tailscaleConfiguration", "Tailscale Configuration")
    previous = None
    index = 0
    while True:
        info = snapshot()
        if info is not previous:
            rows = options(info)
            view = ViewCreator.create_view(ViewType.ICON_AND_DESC, rows, title, min(index, len(rows) - 1))
            previous = info

        choice = view.get_selection([Key.A])
        if choice is None or choice.get_input() == Key.B:
            return
        index = choice.get_index()
        action = choice.get_selection().get_value()
        if choice.get_input() != Key.A or not callable(action):
            time.sleep(0.05)
            continue

        try:
            action()
        except (OSError, ValueError, subprocess.SubprocessError):
            Display.display_message(Language.label("tailscaleUnavailable", "Tailscale unavailable. Check WiFi and retry."), 2000)
        snapshot.force_refresh()
        previous = None
        index = 0
