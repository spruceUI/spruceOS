from controller.controller_inputs import ControllerInput
from controller.key_state import KeyState
from controller.key_watcher_controller import KeyMappingProvider
from controller.key_watcher_controller_dataclasses import InputResult
from devices.device import Device
from utils.cfw_system_config import CfwSystemConfig


class MenuButtonChoiceProvider(KeyMappingProvider):
    """Makes one of several buttons MENU, by a setting; everything else is the provider's.

    The setting is read at each press, so a change needs no restart. Without a saved choice
    it is the first button, and none of them on a device the setting is not offered on.
    """

    EV_KEY = 1

    def __init__(self, provider, buttons, category, option):
        """buttons: key code -> the button it is while it is not MENU."""
        self.provider = provider
        self.buttons = buttons
        self.category = category
        self.option = option
        # What each button went down as: its release has to match, whatever the setting says by then.
        self.pressed_as = {}

    def _menu_button(self):
        option = CfwSystemConfig.get_menu_option(self.category, self.option) or {}
        if not Device.supports_device(option.get("devices")):
            return None
        names = [button.name for button in self.buttons.values()]
        selected = option.get("selected")
        return ControllerInput[selected if selected in names else names[0]]

    def get_mapped_events(self, key_event):
        button = self.buttons.get(key_event.code) if key_event.event_type == self.EV_KEY else None
        if button is None:
            return self.provider.get_mapped_events(key_event)
        if key_event.value == 1:
            pressed = ControllerInput.MENU if button == self._menu_button() else button
            self.pressed_as[key_event.code] = pressed
            return [InputResult(pressed, KeyState.PRESS)]
        if key_event.value == 0 and key_event.code in self.pressed_as:
            return [InputResult(self.pressed_as.pop(key_event.code), KeyState.RELEASE)]
        return None
