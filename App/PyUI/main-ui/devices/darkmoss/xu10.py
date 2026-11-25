import glob

from controller.controller_inputs import ControllerInput
from controller.key_state import KeyState
from controller.key_watcher_controller_dataclasses import InputResult, KeyEvent
from devices.darkmoss.darkmoss_device import DarkmossDevice


class Xu10(DarkmossDevice):
    """MagicX XU10 on dArkMoss: RK3326, 640x480 landscape, xu10-joypad.

    The pad's codes are the XU Mini M's, but the panel is unrotated and the
    sticks read straight, so the base class's rotation and stick mapping apply.
    The face buttons are printed Xbox-style, so the menus follow the print.
    """

    # Printed A bottom, B right, X left, Y top. The codes stay by Nintendo position,
    # so RetroArch and the emulators are unchanged; only PyUI's names follow the print.
    PRINTED_FACE = {304: ControllerInput.A, 305: ControllerInput.B,
                    307: ControllerInput.Y, 308: ControllerInput.X}

    JOYPAD_NODE = "/dev/input/by-path/platform-xu10-joypad-event-joystick"
    SYSTEM_JSON_NAME = "xu10-system.json"
    # The 4.4 kernel lists the panel colour properties but rejects every set.
    PANEL_CALIBRATION = False
    MENU_KEY = 704  # BTN_TRIGGER_HAPPY1, a real button here
    # The rk3326 base has no softvol Master and a 0-100 backlight: use the py-ui-config scripts.
    VOLUME_BACKLIGHT_CMDS = True

    def _button_mappings(self):
        key_mappings = super()._button_mappings()
        for code, control in self.PRINTED_FACE.items():
            key_mappings[KeyEvent(1, code, 1)] = [InputResult(control, KeyState.PRESS)]
            key_mappings[KeyEvent(1, code, 0)] = [InputResult(control, KeyState.RELEASE)]
        return key_mappings

    def supports_wifi(self):
        # The radio is a USB dongle that may be absent, as on the RG351P: check sysfs as
        # XU10.sh's device_has_wifi_radio does, and ask the shell only while WiFi is on.
        if not (glob.glob("/sys/class/net/*/phy80211") or glob.glob("/sys/class/net/*/wireless")):
            return False
        if not self.is_wifi_enabled():
            return True
        return self._wifi_status().get("radio", "1") == "1"

    def screen_width(self):
        return 640

    def screen_height(self):
        return 480
