import time

from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from display.font_purpose import FontPurpose
from display.render_mode import RenderMode
from menus.language.language import Language
from themes.theme import Theme


class OnScreenKeyboard:
    """Interactive on-screen keyboard supporting full QWERTY and compact hex layouts."""

    touch_tap_activates_item = True

    _CURSOR_CHAR = "_"
    _CURSOR_BLINK_INTERVAL = 0.65
    _CURSOR_IDLE_STOP_SECONDS = 30.0
    _ENTRY_TEXT_X_OFFSET = 10
    _GRID_X_PAD = 10
    _HINT_KEY_COLOR_DARK_BG = (255, 210, 80)
    _HINT_KEY_COLOR_LIGHT_BG = (20, 90, 180)
    _HINT_HORIZONTAL_MARGIN = 16
    _HINT_SEPARATOR = " \u00b7 "
    _HINT_ITEMS = (
        ("keyboardHintSelect", "A Select"),
        ("keyboardHintDelete", "B Del"),
        ("keyboardHintShift", "L1 Shift"),
        ("keyboardHintCaps", "R1 Caps"),
        ("keyboardHintDone", "START Done"),
        ("keyboardHintCancel", "SELECT Cancel"),
    )
    _HEX_OMITTED_HINTS = {"keyboardHintShift", "keyboardHintCaps"}
    _MODE_CONFIG = {
        "full": {"allows_modifiers": True},
        "hex": {"allows_modifiers": False},
    }
    _DONE_SENTINEL = object()

    def __init__(self):
        self.normal_keys = [
            ["`", "!", "@", "#", "$", "%", "^", "&", "*", "(", ")", "_", "="],
            ["~", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "+"],
            ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p", "[", "]", "\\"],
            ["⇪", "a", "s", "d", "f", "g", "h", "j", "k", "l", ";", "'", "←"],
            ["↑", " ", "z", "x", "c", "v", "b", "n", "m", ",", ".", "/", "↵"],
        ]
        self.shifted_keys = [
            ["`", "!", "@", "#", "$", "%", "^", "&", "*", "(", ")", "_", "="],
            ["~", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "+"],
            ["Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P", "{", "}", "|"],
            ["⇪", "A", "S", "D", "F", "G", "H", "J", "K", "L", ":", '"', "←"],
            ["↑", " ", "Z", "X", "C", "V", "B", "N", "M", "<", ">", "?", "↵"],
        ]
        self.hex_keys = [
            ["0", "1", "2", "3", "4", "5"],
            ["6", "7", "8", "9", "A", "B"],
            ["C", "D", "E", "F", "←", "↵"],
        ]
        self.mode = "full"

    def get_input(self, title_text, starting_text="", mask=False, mode="full"):
        """Show the keyboard and return the entered string, or None if cancelled."""
        previous_touch_view = Controller.touch_navigation_view
        Controller.touch_navigation_view = self
        try:
            return self._get_input(title_text, starting_text, mask=mask, mode=mode)
        finally:
            if Controller.touch_navigation_view is self:
                Controller.touch_navigation_view = previous_touch_view

    def _get_input(self, title_text, starting_text="", mask=False, mode="full"):
        self.mode = mode
        self.shifted = False
        self.caps = False
        self.mask = mask
        self.unmasked = False
        self.selected_row_index = 0
        self.selected_key_index = 0
        self.entered_text = starting_text

        screen_w = Device.get_device().screen_width()
        key_w = screen_w // 16
        key_w_offset = screen_w // 13
        key_h = key_w

        cursor_visible = True
        now = time.monotonic()
        last_blink_at = now
        last_input_at = now

        while True:
            keys = self._grid_keys()
            self._render_frame(title_text, keys, key_w, key_h, key_w_offset, cursor_visible)
            Display.present()

            blink_active = time.monotonic() - last_input_at < self._CURSOR_IDLE_STOP_SECONDS
            if self._poll_input(blink_active):
                cursor_visible = True
                now = time.monotonic()
                last_blink_at = now
                last_input_at = now
                result = self._handle_input(keys)
                if result is not self._DONE_SENTINEL:
                    return result
            else:
                now = time.monotonic()
                if now - last_input_at >= self._CURSOR_IDLE_STOP_SECONDS:
                    cursor_visible = True
                    last_blink_at = now
                elif now - last_blink_at >= self._CURSOR_BLINK_INTERVAL:
                    cursor_visible = not cursor_visible
                    last_blink_at = now

    def _poll_input(self, blink_active):
        try:
            if blink_active:
                return Controller.get_input(timeout=self._CURSOR_BLINK_INTERVAL)
            return Controller.get_input()
        except TypeError:
            return Controller.get_input()

    def _render_frame(self, title_text, keys, key_w, key_h, key_w_offset, cursor_visible):
        screen_w = Device.get_device().screen_width()
        screen_h = Device.get_device().screen_height()
        top_y = Display.get_top_bar_height()

        Display.clear(Language.label("keyboardTitle", "Keyboard"))
        Display.render_image(
            image_path=Theme.keyboard_bg(),
            x=0,
            y=top_y,
            render_mode=RenderMode.TOP_LEFT_ALIGNED,
            target_width=screen_w,
            target_height=screen_h,
        )

        next_y = top_y
        if title_text is not None:
            _, title_h = Display.render_text(
                text=title_text,
                x=self._ENTRY_TEXT_X_OFFSET,
                y=next_y,
                purpose=FontPurpose.ON_SCREEN_KEYBOARD,
                color=Theme.text_color_selected(FontPurpose.ON_SCREEN_KEYBOARD),
                render_mode=RenderMode.TOP_LEFT_ALIGNED,
            )
            next_y += title_h

        next_y = self._render_entry_bar(next_y, key_h, screen_w, cursor_visible)
        next_y = self._render_key_grid(keys, next_y, key_w, key_h, key_w_offset)
        self._render_hint_bar(next_y, key_h)

    def _render_entry_bar(self, y, key_h, screen_w, cursor_visible):
        entry_bar_w, entry_bar_h = Display.render_image(
            image_path=Theme.keyboard_entry_bg(),
            x=0,
            y=y,
            render_mode=RenderMode.TOP_LEFT_ALIGNED,
            target_width=None,
            target_height=key_h,
        )
        bar_w = min(entry_bar_w if entry_bar_w and entry_bar_w > 0 else screen_w, screen_w)
        max_entry_width = max(0, bar_w - 2 * self._ENTRY_TEXT_X_OFFSET)
        Display.render_text(
            text=self._entry_display_text(max_entry_width, cursor_visible=cursor_visible),
            x=self._ENTRY_TEXT_X_OFFSET,
            y=y,
            purpose=FontPurpose.ON_SCREEN_KEYBOARD,
            color=Theme.text_color_selected(FontPurpose.ON_SCREEN_KEYBOARD),
            render_mode=RenderMode.TOP_LEFT_ALIGNED,
        )
        return y + entry_bar_h

    def _render_key_grid(self, keys, start_y, key_w, key_h, key_w_offset):
        screen_w = Device.get_device().screen_width()
        grid_width = (len(keys[0]) - 1) * key_w_offset + key_w
        grid_x_pad = max(self._GRID_X_PAD, (screen_w - grid_width) // 2)

        self.touch_key_width = key_w
        self.touch_key_height = key_h
        self.touch_key_x_offset = key_w_offset
        self.touch_key_x_pad = grid_x_pad
        self.touch_key_y = start_y

        next_y = start_y
        for row_index, key_row in enumerate(keys):
            for key_index, key in enumerate(key_row):
                x = grid_x_pad + key_w_offset * key_index
                if self._is_key_highlighted(row_index, key_index, key):
                    color = Theme.text_color_selected(FontPurpose.ON_SCREEN_KEYBOARD)
                    Display.render_image(
                        image_path=Theme.key_selected_bg(),
                        x=x,
                        y=next_y,
                        render_mode=RenderMode.TOP_LEFT_ALIGNED,
                        target_width=key_w,
                        target_height=key_h,
                    )
                else:
                    color = Theme.text_color(FontPurpose.ON_SCREEN_KEYBOARD)

                Display.render_text(
                    text=key,
                    x=x + key_w // 2,
                    y=next_y + key_h // 2,
                    purpose=FontPurpose.ON_SCREEN_KEYBOARD,
                    color=color,
                    render_mode=RenderMode.MIDDLE_CENTER_ALIGNED,
                )
            next_y += key_h
        return next_y

    def _is_key_highlighted(self, row_index, key_index, key):
        return (
            (row_index == self.selected_row_index and key_index == self.selected_key_index)
            or (key == "⇪" and self.caps)
            or (key == "↑" and self.shifted)
        )

    def _handle_input(self, keys):
        last = Controller.last_input()
        if last in (
            ControllerInput.DPAD_UP,
            ControllerInput.DPAD_DOWN,
            ControllerInput.DPAD_LEFT,
            ControllerInput.DPAD_RIGHT,
        ):
            self._move_selection(last, keys)
        elif last == ControllerInput.L1 and self._allows_modifiers():
            self._toggle_shift()
        elif last == ControllerInput.R1 and self._allows_modifiers():
            self._toggle_caps()
        elif last == ControllerInput.Y and self.mask:
            self.unmasked = not self.unmasked
        elif last == ControllerInput.B:
            if self.entered_text:
                self.entered_text = self.entered_text[:-1]
            else:
                return None
        elif last == ControllerInput.SELECT:
            return None
        elif last == ControllerInput.START:
            return self.entered_text
        elif last == ControllerInput.A:
            if self._activate_key(keys[self.selected_row_index][self.selected_key_index]):
                return self.entered_text
        elif last in (ControllerInput.TOUCH_TAP, ControllerInput.TOUCH_DRAG):
            return self._handle_touch_input(last, keys)
        return self._DONE_SENTINEL

    def _move_selection(self, direction, keys):
        row_count = len(keys)
        col_count = len(keys[0])
        if direction == ControllerInput.DPAD_UP:
            self.selected_row_index = (self.selected_row_index - 1) % row_count
        elif direction == ControllerInput.DPAD_DOWN:
            self.selected_row_index = (self.selected_row_index + 1) % row_count
        elif direction == ControllerInput.DPAD_LEFT:
            self.selected_key_index = (self.selected_key_index - 1) % col_count
        elif direction == ControllerInput.DPAD_RIGHT:
            self.selected_key_index = (self.selected_key_index + 1) % col_count

    def _handle_touch_input(self, touch_input, keys):
        key_position = self.touch_key_position_at(Controller.take_touch_point())
        if key_position is None:
            return self._DONE_SENTINEL
        self.selected_row_index, self.selected_key_index = key_position
        if touch_input == ControllerInput.TOUCH_TAP and self._activate_key(
            keys[self.selected_row_index][self.selected_key_index]
        ):
            return self.entered_text
        return self._DONE_SENTINEL

    @property
    def selected(self):
        keys = self._grid_keys()
        return self.selected_row_index * len(keys[0]) + self.selected_key_index

    def touch_index_at(self, point):
        key_position = self.touch_key_position_at(point)
        if key_position is None:
            return None
        row, column = key_position
        return row * len(self._grid_keys()[0]) + column

    def touch_drag_index_at(self, point):
        return self.touch_index_at(point)

    def touch_follows_finger_from_anywhere(self, point):
        return self.touch_index_at(point) is not None

    def touch_uses_dpad_swipe(self, point):
        return self.touch_index_at(point) is None

    def touch_tap_input(self, point):
        return None

    @staticmethod
    def touch_swipe_sensitivity():
        return 2

    @staticmethod
    def touch_swipe_direction(dx, dy):
        if abs(dx) >= abs(dy):
            return ControllerInput.DPAD_RIGHT if dx > 0 else ControllerInput.DPAD_LEFT
        return ControllerInput.DPAD_DOWN if dy > 0 else ControllerInput.DPAD_UP

    def touch_key_position_at(self, point):
        if point is None or not hasattr(self, "touch_key_y"):
            return None

        keys = self._grid_keys()
        x, y = point
        column = (x - self.touch_key_x_pad) // self.touch_key_x_offset
        row = (y - self.touch_key_y) // self.touch_key_height
        if (
            x < self.touch_key_x_pad
            or column < 0
            or column >= len(keys[0])
            or row < 0
            or row >= len(keys)
            or x >= self.touch_key_x_pad + self.touch_key_x_offset * len(keys[0])
        ):
            return None
        return int(row), int(column)

    def _entry_display_text(self, max_width, cursor_visible=True):
        """Return the trailing slice of entry text plus optional cursor that fits in max_width."""
        raw_text = "*" * len(self.entered_text) if (self.mask and not self.unmasked) else self.entered_text
        cursor = self._CURSOR_CHAR if cursor_visible else ""
        if max_width <= 0:
            return cursor
        full = raw_text + self._CURSOR_CHAR
        if Display.get_text_dimensions(FontPurpose.ON_SCREEN_KEYBOARD, full)[0] <= max_width:
            return raw_text + cursor
        lo, hi = 1, len(raw_text)
        while lo < hi:
            mid = (lo + hi) // 2
            width = Display.get_text_dimensions(FontPurpose.ON_SCREEN_KEYBOARD, raw_text[mid:] + self._CURSOR_CHAR)[0]
            if width <= max_width:
                hi = mid
            else:
                lo = mid + 1
        return raw_text[lo:] + cursor

    def _allows_modifiers(self):
        """Return whether the active keyboard mode supports Shift/Caps modifiers."""
        mode = getattr(self, "mode", "full")
        return self._MODE_CONFIG.get(mode, self._MODE_CONFIG["full"])["allows_modifiers"]

    def _grid_keys(self):
        """Return the active key matrix for the current keyboard mode and modifier state."""
        if not self._allows_modifiers():
            return self.hex_keys
        return self.shifted_keys if getattr(self, "shifted", False) or getattr(self, "caps", False) else self.normal_keys

    def _toggle_shift(self):
        """Toggle Shift and clear Caps so both modifiers are never active together."""
        self.shifted = not self.shifted
        if self.shifted:
            self.caps = False

    def _toggle_caps(self):
        """Toggle Caps and clear Shift so both modifiers are never active together."""
        self.caps = not self.caps
        self.shifted = False

    def _activate_key(self, selected_key):
        if selected_key == "⇪":
            self._toggle_caps()
        elif selected_key == "↑":
            self._toggle_shift()
        elif selected_key == "←":
            if self.entered_text:
                self.entered_text = self.entered_text[:-1]
        elif selected_key == "↵":
            return True
        else:
            self.entered_text += selected_key
            self.shifted = False
        return False

    @staticmethod
    def _split_hint_pair(raw_label):
        """Split a '<BUTTON> <label>' hint into '<BUTTON>:' and ' <label>'."""
        button, sep, label = raw_label.partition(" ")
        if not sep:
            return raw_label, ""
        return f"{button}:", f" {label}"

    def _collect_hint_pairs(self):
        omit_modifiers = not self._allows_modifiers()
        labels = [
            Language.label(key, default)
            for key, default in self._HINT_ITEMS
            if not (omit_modifiers and key in self._HEX_OMITTED_HINTS)
        ]
        if self.mask:
            y_hint = (
                Language.label("keyboardHintHide", "Y Hide")
                if self.unmasked
                else Language.label("keyboardHintShow", "Y Show")
            )
            labels.append(y_hint)
        return [self._split_hint_pair(item) for item in labels]

    @classmethod
    def _hint_key_color(cls, label_color):
        """Pick a high-contrast button color based on the theme's hint label brightness."""
        r, g, b = label_color[:3]
        luminance = 0.299 * r + 0.587 * g + 0.114 * b
        return cls._HINT_KEY_COLOR_DARK_BG if luminance >= 128 else cls._HINT_KEY_COLOR_LIGHT_BG

    def _draw_hint_segment(self, text, x, y, color, purpose, scaled_font):
        if scaled_font is not None:
            return Display.render_text_using_font(
                scaled_font, text, x, y, color, purpose,
                render_mode=RenderMode.TOP_LEFT_ALIGNED,
                cache_purpose=(purpose, scaled_font.line_height),
            )
        return Display.render_text(
            text=text, x=x, y=y, purpose=purpose,
            color=color, render_mode=RenderMode.TOP_LEFT_ALIGNED,
        )

    def _render_hint_bar(self, start_y, key_h):
        """Render the non-interactive ASCII controller hint strip below the key grid."""
        pairs = self._collect_hint_pairs()
        purpose = FontPurpose.BOTTOM_BAR_HINT
        single_line = self._HINT_SEPARATOR.join(btn + lbl for btn, lbl in pairs)
        screen_w = Device.get_device().screen_width()
        max_w = max(0, screen_w - self._HINT_HORIZONTAL_MARGIN)

        scaled_font = None
        full_w = Display.get_text_dimensions(purpose, single_line)[0]
        if full_w > max_w and hasattr(Display, "get_scaled_font") and hasattr(Display, "render_text_using_font"):
            scaled_font, scaled_w = Display.get_scaled_font(purpose, max_w, single_line)
            if scaled_font is not None:
                full_w = scaled_w

        if scaled_font is None and hasattr(Display, "is_text_too_long") and Display.is_text_too_long(
            single_line, purpose, clip_to_device_width=True
        ):
            split_at = (len(pairs) + 1) // 2
            pair_lines = [pairs[:split_at], pairs[split_at:]]
        else:
            pair_lines = [pairs]

        label_color = Theme.text_color(purpose)
        key_color = self._hint_key_color(label_color)
        y = start_y + max(4, key_h // 4)
        for row_pairs in pair_lines:
            row_text = self._HINT_SEPARATOR.join(btn + lbl for btn, lbl in row_pairs)
            total_w = full_w if scaled_font is not None else Display.get_text_dimensions(purpose, row_text)[0]
            cur_x = max(0, (screen_w - total_w) // 2)
            row_h = 0
            for idx, (btn_tok, lbl_tok) in enumerate(row_pairs):
                btn_w, btn_h = self._draw_hint_segment(btn_tok, cur_x, y, key_color, purpose, scaled_font)
                cur_x += btn_w
                row_h = max(row_h, btn_h)
                tail = lbl_tok + (self._HINT_SEPARATOR if idx < len(row_pairs) - 1 else "")
                if tail:
                    lbl_w, lbl_h = self._draw_hint_segment(tail, cur_x, y, label_color, purpose, scaled_font)
                    cur_x += lbl_w
                    row_h = max(row_h, lbl_h)
            y += row_h + 4
