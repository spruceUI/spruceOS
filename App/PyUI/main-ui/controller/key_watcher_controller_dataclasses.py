
from collections import namedtuple


# namedtuple, not @dataclass: see utils.field_equality
# A ControllerInput and its KeyState
InputResult = namedtuple("InputResult", ("controller_input", "key_state"))

KeyEvent = namedtuple("KeyEvent", ("event_type", "code", "value"))

    