from controller.key_state import KeyState
from controller.key_watcher_controller import KeyMappingProvider
from controller.key_watcher_controller_dataclasses import InputResult


class TriggerAxis:
    """An analog trigger as a button: PRESS once it is pulled to the threshold, RELEASE once it falls to half
    of it, so a trigger held near the threshold does not flutter."""

    def __init__(self, control, threshold):
        self.control = control
        self.threshold = threshold
        self.pressed = False

    def get_mapped_events(self, value):
        if value >= self.threshold and not self.pressed:
            self.pressed = True
            return [InputResult(self.control, KeyState.PRESS)]
        if value <= self.threshold // 2 and self.pressed:
            self.pressed = False
            return [InputResult(self.control, KeyState.RELEASE)]
        return None


class TriggerAxisProvider(KeyMappingProvider):
    """Analog triggers as buttons; everything else is the provider's."""

    EV_ABS = 3

    def __init__(self, provider, trigger_axes):
        """trigger_axes: ABS code -> TriggerAxis."""
        self.provider = provider
        self.trigger_axes = trigger_axes

    def load_stick_ranges(self, node):
        self.provider.load_stick_ranges(node)

    def reset(self):
        self.provider.reset()
        for trigger in self.trigger_axes.values():
            trigger.pressed = False

    def get_mapped_events(self, key_event):
        trigger = self.trigger_axes.get(key_event.code) if key_event.event_type == self.EV_ABS else None
        if trigger is None:
            return self.provider.get_mapped_events(key_event)
        return trigger.get_mapped_events(key_event.value)
