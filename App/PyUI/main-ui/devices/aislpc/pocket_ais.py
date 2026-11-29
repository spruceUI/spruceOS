from controller.controller_inputs import ControllerInput
from devices.aislpc.aislpc_device import AislpcDevice


class PocketAIS(AislpcDevice):
    """AISLPC Pocket AIS (RK3562, 1024x768)."""

    SYSTEM_JSON_NAME = "pocketais-system.json"
    PAD_NAMES = ("play_joystick", "rocknix-singleadc-joypad", "retrogame_joypad", "gpio-keys-joypad")
    MENU_KEY = 102  # KEY_HOME: the Home key. BTN_MODE is declared but no key sends it.
    # play_joystick reports each stick axis as -9..9.
    STICK_DEADZONE = 4
    # The triggers are ABS_Z and ABS_RZ, 0..9. Their BTN_TL2/TR2 keys are left out: L2's chatters as it moves.
    L2_KEY = None
    R2_KEY = None
    TRIGGER_AXES = {2: (ControllerInput.L2, 5), 5: (ControllerInput.R2, 5)}
    # The Back key (KEY_FN 464), left of Home: back in the menus, like B.
    EXTRA_KEYS = {464: ControllerInput.B}
