from devices.aislpc.aislpc_device import AislpcDevice


class PocketAIS(AislpcDevice):
    """AISLPC Pocket AIS (RK3562, 1024x768)."""

    SYSTEM_JSON_NAME = "pocketais-system.json"
    PAD_NAMES = ("play_joystick", "rocknix-singleadc-joypad", "retrogame_joypad", "gpio-keys-joypad")
    MENU_KEY = 102  # KEY_HOME: the Home key. BTN_MODE is declared but no key sends it.
    # play_joystick reports each stick axis as -9..9.
    STICK_DEADZONE = 4
