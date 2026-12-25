from controller.controller_inputs import ControllerInput
from devices.device import Device
from menus.language.language import Language


class DisplayProfileOption:
    """The display profile's row, for the menus that offer it."""

    PREVIOUS_INPUTS = (ControllerInput.DPAD_LEFT, ControllerInput.L1)
    NEXT_INPUTS = (ControllerInput.DPAD_RIGHT, ControllerInput.R1, ControllerInput.A)

    def value_text(self):
        profile = Device.get_device().display_profile()
        return "<    " + Language.label(f"displayProfile_{profile}", profile.capitalize()) + "    >"

    def adjust(self, input: ControllerInput):
        if(input in self.PREVIOUS_INPUTS):
            step = -1
        elif(input in self.NEXT_INPUTS):
            step = 1
        else:
            return
        device = Device.get_device()
        profiles = device.get_system_config().DISPLAY_PROFILES
        index = (profiles.index(device.display_profile()) + step) % len(profiles)
        device.set_display_profile(profiles[index])
