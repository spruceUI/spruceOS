from controller.controller_inputs import ControllerInput
from controller.key_state import KeyState
from controller.key_watcher_controller import KeyMappingProvider
from controller.key_watcher_controller_dataclasses import InputResult
from devices.device import Device
from utils.cfw_system_config import CfwSystemConfig


class MenuButtonProvider(KeyMappingProvider):
    """Base for a provider that changes some of another one's events."""

    def __init__(self, provider):
        self.provider = provider

    def load_stick_ranges(self, node):
        self.provider.load_stick_ranges(node)

    def reset(self):
        """Forgets what is held, for a pad that went away with buttons down."""
        self.provider.reset()


class MenuButtonChoiceProvider(MenuButtonProvider):
    """Makes one of several buttons MENU, by a setting; everything else is the provider's.

    The setting is read at each press, so a change needs no restart. Without a saved choice
    it is the first button, and none of them on a device the setting is not offered on.
    """

    EV_KEY = 1

    def __init__(self, provider, buttons, category, option):
        """buttons: key code -> the button it is while it is not MENU."""
        super().__init__(provider)
        self.buttons = buttons
        self.category = category
        self.option = option
        # What each button went down as: its release has to match, whatever the setting says by then.
        self.pressed_as = {}

    def reset(self):
        super().reset()
        self.pressed_as.clear()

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


class MenuChordProvider(MenuButtonProvider):
    """Two buttons together are MENU: pressing `second` while `first` is held.

    The menus never see the two held together: the chord releases `first` as it presses
    MENU, so first's own release is dropped when it comes. Letting go of `second` ends it.
    """

    def __init__(self, provider, first, second):
        super().__init__(provider)
        self.first = first
        self.second = second
        self._release_all()

    def reset(self):
        super().reset()
        self._release_all()

    def _release_all(self):
        self.first_held = False
        self.first_released_by_chord = False
        self.menu_held = False

    def get_mapped_events(self, key_event):
        events = self.provider.get_mapped_events(key_event) or []
        return [result for event in events for result in self._with_chord(event)]

    def _with_chord(self, event):
        is_press = event.key_state == KeyState.PRESS
        if event.controller_input == self.first:
            self.first_held = is_press
            already_released = self.first_released_by_chord and not is_press
            self.first_released_by_chord = False
            return [] if already_released else [event]
        if event.controller_input == self.second:
            if is_press and self.first_held:
                self.menu_held = True
                self.first_released_by_chord = True
                return [InputResult(self.first, KeyState.RELEASE), InputResult(ControllerInput.MENU, KeyState.PRESS)]
            if self.menu_held and not is_press:
                self.menu_held = False
                return [InputResult(ControllerInput.MENU, KeyState.RELEASE)]
        return [event]
