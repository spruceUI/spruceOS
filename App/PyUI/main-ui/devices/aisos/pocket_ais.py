import os
from pathlib import Path

from devices.charge.charge_status import ChargeStatus
from devices.darkmoss.darkmoss_device import DarkmossDevice
from utils import throttle
from utils.logger import PyUiLogger

# The evdev names tried for the pad, in order (PAD_NAME_CANDIDATES in PocketAIS.cfg).
PAD_NAMES = ("play_joystick", "rocknix-singleadc-joypad", "retrogame_joypad", "gpio-keys-joypad")
BTN_SOUTH = 304


def _has_key(event_dir, code):
    try:
        words = (event_dir / "device" / "capabilities" / "key").read_text().split()
    except OSError:
        return False
    bits = 0
    for word in words:
        bits = (bits << 64) | int(word, 16)
    return bool(bits >> code & 1)


def _find_pad():
    events = sorted(Path("/sys/class/input").glob("event*"), key=lambda p: int(p.name[5:]))
    names = {}
    for event_dir in events:
        try:
            names[event_dir.name] = (event_dir / "device" / "name").read_text().strip()
        except OSError:
            pass
    for wanted in PAD_NAMES:
        for event, name in names.items():
            if name == wanted:
                return f"/dev/input/{event}"
    for event_dir in events:
        try:
            has_axes = (event_dir / "device" / "capabilities" / "abs").read_text().strip() != "0"
        except OSError:
            continue
        if has_axes and _has_key(event_dir, BTN_SOUTH):
            return f"/dev/input/{event_dir.name}"
    return None


def _panel_mode():
    """(width, height) of the first connected connector that is not HDMI, else 640x480."""
    for connector in sorted(Path("/sys/class/drm").glob("card*-*")):
        if "HDMI" in connector.name or "Writeback" in connector.name:
            continue
        try:
            if (connector / "status").read_text().strip() != "connected":
                continue
            mode = (connector / "modes").read_text().split()[0]
            width, height = mode.split("x", 1)
            return int(width), int("".join(c for c in height if c.isdigit()))
        except (OSError, ValueError, IndexError):
            continue
    return 640, 480


def _battery_dir():
    for supply in sorted(Path("/sys/class/power_supply").glob("*")):
        try:
            if (supply / "type").read_text().strip() == "Battery":
                return supply
        except OSError:
            continue
    return Path("/sys/class/power_supply/battery")


class PocketAIS(DarkmossDevice):
    """AISLPC Pocket AIS (RK3562) on its stock AisOS, a ROCKNIX fork: the dArkMoss device on another base.
    The panel mode, pad node and battery are read off the unit, not named (bring-up; see PocketAIS.cfg)."""

    SYSTEM_JSON_NAME = "pocketais-system.json"
    DEFAULT_JSON_DIR = Path(__file__).resolve().parent / "json"
    BATTERYPLUS_PERCENT_FILE = None
    # play_joystick's codes, read off the unit (the ROCKNIX joypad numbering); labels not yet pressed out.
    SELECT_KEY = 314
    START_KEY = 315
    MENU_KEY = 102  # KEY_HOME: the Home key. BTN_MODE is declared but no key sends it.
    # The backlight node and range differ from dArkMoss's, and the shell owns both: use the py-ui-config scripts.
    VOLUME_BACKLIGHT_CMDS = True

    def __init__(self, device_name):
        self._width, self._height = _panel_mode()
        self._battery = _battery_dir()
        super().__init__(device_name)

    def _resolve_joypad(self):
        node = os.environ.get("EVENT_PATH_READ_INPUTS_SPRUCE")
        if not node or not os.path.exists(node):
            node = _find_pad()
        if node:
            PyUiLogger.get_logger().info(f"{self.device_name}: joypad at {node}")
        else:
            PyUiLogger.get_logger().error(f"{self.device_name}: no joypad found, controls will not respond")
            node = "/dev/input/event0"
        return node

    def screen_width(self):
        return self._width

    def screen_height(self):
        return self._height

    @throttle.limit_refresh(15)
    def get_battery_percent(self):
        try:
            return int((self._battery / "capacity").read_text().strip())
        except (OSError, ValueError):
            return 0

    @throttle.limit_refresh(5)
    def get_charge_status(self):
        try:
            status = (self._battery / "status").read_text().strip()
        except OSError:
            return ChargeStatus.DISCONNECTED
        return ChargeStatus.CHARGING if status == "Charging" else ChargeStatus.DISCONNECTED

    def is_hdmi_connected(self):
        return False

    def get_fw_version(self):
        values = {}
        try:
            with open("/etc/os-release") as f:
                for line in f:
                    if "=" in line:
                        key, value = line.rstrip("\n").split("=", 1)
                        values[key] = value.strip('"')
        except OSError:
            return "Unknown"
        version = values.get("OS_VERSION", "")
        return f"AisOS {version}".strip()
