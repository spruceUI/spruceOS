from devices.darkmoss.darkmoss_device import DarkmossDevice


class Xu10(DarkmossDevice):
    """MagicX XU10 on dArkMoss: RK3326, 640x480 landscape, xu10-joypad.

    The pad's codes are the XU Mini M's, but the panel is unrotated and the
    sticks read straight, so the base class's rotation and stick mapping apply.
    """

    JOYPAD_NODE = "/dev/input/by-path/platform-xu10-joypad-event-joystick"
    SYSTEM_JSON_NAME = "xu10-system.json"
    # The 4.4 kernel lists the panel colour properties but rejects every set.
    PANEL_CALIBRATION = False
    MENU_KEY = 704  # BTN_TRIGGER_HAPPY1, a real button here
    # The rk3326 base has no softvol Master and a 0-100 backlight: use the py-ui-config scripts.
    VOLUME_BACKLIGHT_CMDS = True

    def screen_width(self):
        return 640

    def screen_height(self):
        return 480
