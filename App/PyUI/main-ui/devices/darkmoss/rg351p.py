import glob
import os

from controller.controller_inputs import ControllerInput
from controller.key_state import KeyState
from controller.key_watcher_controller import HorizontalStickAxis, VerticalStickAxis
from controller.key_watcher_controller_dataclasses import InputResult, KeyEvent
from controller.named_pad import NamedPad, NamedPadKeyWatcher, PadStickRanges
from devices.darkmoss.v10 import V10, V10KeyMappingProvider
from utils.logger import PyUiLogger


class RG351PPad(NamedPad):
    """The RG351P's pad, the CFW's proxy of it first."""

    def __init__(self):
        super().__init__(RG351P.PAD_NAME, RG351P.PROXY_PHYS)


class RG351PKeyMappingProvider(V10KeyMappingProvider):
    """The V10's SELECT+START menu chord on the RG351P's USB pad.

    Codes are ArkOS's RG351P EmulationStation config. The d-pad is a hat
    (ABS_HAT0X/Y), looked up straight from the key map; each hat press first
    releases the opposite direction, since the hat can go from -1 to 1
    without a 0 in between. The sticks (left ABS_Z/ABS_RX, right
    ABS_RY/ABS_RZ) navigate like the d-pad, as on the other dArkMoss
    two-stick devices. Their range is read from the kernel (EVIOCGABS), not
    assumed: the centre is the middle of the range and the deadzone a quarter
    of the full span, so a stick at rest never scrolls the menus. The left
    stick is reversed in hardware on both axes (leftx:a0~, lefty:a1~ in
    AmberELEC's gamecontrollerdb and our own RG351P.cfg SDL map), so its
    directions are swapped. An axis whose range cannot be read is ignored.
    One stick click is MENU, per Button Settings > Menu button (the V10
    provider's _menu_thumb_code); the other stays L3/R3.
    """

    SELECT_KEY = 311
    START_KEY = 310
    L3_KEY = 312
    R3_KEY = 313
    ABS_HAT0X = 16
    ABS_HAT0Y = 17
    ABS_Z = 2
    ABS_RX = 3
    ABS_RY = 4
    ABS_RZ = 5

    # code -> axis. HorizontalStickAxis presses its first argument on negative
    # values, VerticalStickAxis likewise: the left stick's pairs are swapped
    # because that stick is inverted.
    STICK_AXES = {
        ABS_Z: HorizontalStickAxis(ControllerInput.LEFT_STICK_RIGHT, ControllerInput.LEFT_STICK_LEFT),
        ABS_RX: VerticalStickAxis(ControllerInput.LEFT_STICK_DOWN, ControllerInput.LEFT_STICK_UP),
        ABS_RY: HorizontalStickAxis(ControllerInput.RIGHT_STICK_LEFT, ControllerInput.RIGHT_STICK_RIGHT),
        ABS_RZ: VerticalStickAxis(ControllerInput.RIGHT_STICK_UP, ControllerInput.RIGHT_STICK_DOWN),
    }

    THUMB_FALLBACK = {
        L3_KEY: ControllerInput.L3,
        R3_KEY: ControllerInput.R3,
    }

    def __init__(self, key_mappings):
        super().__init__(key_mappings)
        self.stick_ranges = PadStickRanges(RG351PPad(), self.STICK_AXES)

    def load_stick_ranges(self, node):
        self.stick_ranges.load(node)

    def reset(self):
        self.select_down = False
        self.menu_down = False
        self.select_released_by_chord = False
        self.thumb_pressed_as.clear()

    def get_mapped_events(self, key_event):
        if key_event.event_type == self.EV_ABS:
            if key_event.code in (self.ABS_HAT0X, self.ABS_HAT0Y):
                return self.key_mappings.get(key_event)
            return self.stick_ranges.get_mapped_events(key_event)
        return super().get_mapped_events(key_event)


class RG351P(V10):
    """Anbernic RG351P on dArkMoss: the V10's panel and board, a USB pad."""

    JOYPAD_NODE = "/dev/input/event2"
    SYSTEM_JSON_NAME = "rg351p-system.json"
    SELECT_KEY = 311
    START_KEY = 310

    def _resolve_joypad(self):
        node = RG351PPad().find_pad_node()
        if node:
            PyUiLogger.get_logger().info(f"{self.device_name}: joypad '{RG351P.PAD_NAME}' at {node}")
            return node
        PyUiLogger.get_logger().error(
            f"{self.device_name}: no '{RG351P.PAD_NAME}' input device yet, waiting for it"
        )
        # Never a numbered node: event2 may belong to another input device,
        # which would never fail with ENODEV and so never hand over to the
        # pad. "" leaves fd None and the watcher thread waits for the pad by name.
        return ""

    def _button_mappings(self):
        key_mappings = {}

        def bind(code, control):
            key_mappings[KeyEvent(1, code, 1)] = [InputResult(control, KeyState.PRESS)]
            key_mappings[KeyEvent(1, code, 0)] = [InputResult(control, KeyState.RELEASE)]

        bind(304, ControllerInput.A)
        bind(305, ControllerInput.B)
        bind(306, ControllerInput.X)
        bind(307, ControllerInput.Y)
        bind(308, ControllerInput.L1)
        bind(309, ControllerInput.R1)
        bind(314, ControllerInput.L2)
        bind(315, ControllerInput.R2)
        bind(self.START_KEY, ControllerInput.START)
        bind(self.SELECT_KEY, ControllerInput.SELECT)

        # Each hat press releases the opposite direction first: the hat can go
        # from -1 to 1 without reporting 0 in between.
        hat_y, hat_x = RG351PKeyMappingProvider.ABS_HAT0Y, RG351PKeyMappingProvider.ABS_HAT0X
        key_mappings[KeyEvent(3, hat_y, -1)] = [InputResult(ControllerInput.DPAD_DOWN, KeyState.RELEASE),
                                                InputResult(ControllerInput.DPAD_UP, KeyState.PRESS)]
        key_mappings[KeyEvent(3, hat_y, 1)] = [InputResult(ControllerInput.DPAD_UP, KeyState.RELEASE),
                                               InputResult(ControllerInput.DPAD_DOWN, KeyState.PRESS)]
        key_mappings[KeyEvent(3, hat_y, 0)] = [InputResult(ControllerInput.DPAD_UP, KeyState.RELEASE),
                                               InputResult(ControllerInput.DPAD_DOWN, KeyState.RELEASE)]
        key_mappings[KeyEvent(3, hat_x, -1)] = [InputResult(ControllerInput.DPAD_RIGHT, KeyState.RELEASE),
                                                InputResult(ControllerInput.DPAD_LEFT, KeyState.PRESS)]
        key_mappings[KeyEvent(3, hat_x, 1)] = [InputResult(ControllerInput.DPAD_LEFT, KeyState.RELEASE),
                                               InputResult(ControllerInput.DPAD_RIGHT, KeyState.PRESS)]
        key_mappings[KeyEvent(3, hat_x, 0)] = [InputResult(ControllerInput.DPAD_LEFT, KeyState.RELEASE),
                                               InputResult(ControllerInput.DPAD_RIGHT, KeyState.RELEASE)]
        return key_mappings

    def _mapping_provider(self, key_mappings):
        # The event node is resolved separately (get_controller_interface), so
        # look the pad up here too for its stick ranges.
        provider = RG351PKeyMappingProvider(key_mappings)
        provider.load_stick_ranges(RG351PPad().find_pad_node())
        return provider

    def get_controller_interface(self):
        # Same as DarkmossDevice's, with the watcher that follows the pad by
        # name. Wait for the pad first so the node and ranges below find it.
        RG351PPad().wait_for_pad_node()
        return NamedPadKeyWatcher(
            RG351PPad(),
            # Signed: the default unsigned format reads negative axis values as huge positives.
            event_format="llHHi",
            event_path=self._resolve_joypad(),
            mapping_provider=self._mapping_provider(self._button_mappings()),
        )

    def supports_wifi(self):
        # The radio is a USB dongle that may or may not be plugged in. The top
        # bar asks this every frame, so check sysfs as RG351P.sh's
        # device_has_wifi_radio does and only ask the shell (which may also
        # have marked the session radio-less) while WiFi is switched on.
        if not (glob.glob("/sys/class/net/*/phy80211") or glob.glob("/sys/class/net/*/wireless")):
            return False
        if not self.is_wifi_enabled():
            return True
        return self._wifi_status().get("radio", "1") == "1"

    # The internal output's volume is a hardware wheel after the codec: the
    # codec stays at full, with no volume setting or indicator (RG351P.sh's
    # set_volume pins it the same way on the shell side). A Bluetooth headset
    # sits outside the wheel, so while one is routed (RG351P.sh's
    # device_on_bt_audio_route keeps BT_ROUTE_FILE) the volume setting is
    # shown and its level goes to the headset.
    BT_ROUTE_FILE = "/tmp/rg351p_bt_route"

    def _bt_routed(self):
        return os.path.exists(self.BT_ROUTE_FILE)

    def supports_volume(self):
        return self._bt_routed()

    def _set_volume(self, volume):
        return super()._set_volume(volume if self._bt_routed() else 100)

    def change_volume(self, amount):
        if self._bt_routed():
            return super().change_volume(amount)
        # Internal output: keep the codec at full and leave the saved level
        # alone, so the headset level survives time on the speaker.
        self._set_volume(100)

    PAD_NAME = "OpenSimHardware OSH PB Controller"

    # The CFW's pad proxy for this device
    # mirrors the pad into a virtual device with this phys, which survives the
    # pad's re-enumeration on every wake; the real pad is grabbed meanwhile.
    PROXY_PHYS = "rg351p-padproxy"
