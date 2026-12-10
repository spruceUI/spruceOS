
from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.font_purpose import FontPurpose
from display.render_mode import RenderMode
from themes.theme import Theme
from menus.language.language import Language


class OnScreenKeyboard:
    touch_tap_activates_item = True
    _HINT_ITEMS = (
        ("keyboardHintSelect", "A Select"),
        ("keyboardHintDelete", "B Del"),
        ("keyboardHintShift", "L1 Shift"),
        ("keyboardHintCaps", "R1 Caps"),
        ("keyboardHintDone", "START Done"),
        ("keyboardHintCancel", "SELECT Cancel"),
    )
    _HINT_KEY_COLOR_DARK_BG = (255, 210, 80)
    _HINT_KEY_COLOR_LIGHT_BG = (20, 90, 180)

    def __init__(self,):
        self.normal_keys = [
            ["`", "!", "@", "#", "$", "%", "^", "&", "*", "(", ")", "_", "="],       
            ["~", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "+"],      
            ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p", "[", "]", "\\"],      
            ["⇪", "a", "s", "d", "f", "g", "h", "j", "k", "l", ";", "'", "←"],                 
            ["↑", " ", "z", "x", "c", "v", "b", "n", "m", ",", ".", "/","↵"], 
            [" ", " ", " ", " ", " ", " ", " ", " ", " ", " ", " ", " ", " "] 
        ]

        self.shifted_keys = [
            ["`", "!", "@", "#", "$", "%", "^", "&", "*", "(", ")", "_", "="],
            ["~", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "+"], 
            ["Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P", "{", "}", "|"],
            ["⇪", "A", "S", "D", "F", "G", "H", "J", "K", "L", ":", '"', "←"],
            ["↑"," ", "Z", "X", "C", "V", "B", "N", "M", "<", ">", "?","↵"],  
            [" ", " ", " ", " ", " ", " ", " ", " ", " ", " ", " ", " ", " "] 
        ]

    def get_input(self, title_text, starting_text=""):
        previous_touch_view = Controller.touch_navigation_view
        Controller.touch_navigation_view = self
        try:
            return self._get_input(title_text, starting_text)
        finally:
            if Controller.touch_navigation_view is self:
                Controller.touch_navigation_view = previous_touch_view

    def _get_input(self, title_text, starting_text=""):
        from display.display import Display
        self.shifted = False
        self.caps = False
        running = True  
        self.selected_row_index = 0
        self.selected_key_index = 0
        self.entered_text = starting_text
        key_w = Device.get_device().screen_width() // 16 #13 keys, set to 16 for spacing
        key_w_offset = Device.get_device().screen_width() // 13
        key_h = key_w

        while running:
            Display.clear(Language.label("keyboardTitle", "Keyboard"))
            Display.render_image(
                image_path = Theme.keyboard_bg(),
                x = 0,
                y = Display.get_top_bar_height(), 
                render_mode = RenderMode.TOP_LEFT_ALIGNED, 
                target_width=Device.get_device().screen_width(), 
                target_height=Device.get_device().screen_height())

            next_y = Display.get_top_bar_height()
            entry_bar_text_x_offset = 10 #TODO get somewhere better
            if(title_text is not None):
                title_w, title_h = Display.render_text(text=title_text,
                    x = entry_bar_text_x_offset,
                    y = next_y, 
                    purpose = FontPurpose.ON_SCREEN_KEYBOARD, 
                    color=Theme.text_color_selected(FontPurpose.ON_SCREEN_KEYBOARD),
                    render_mode = RenderMode.TOP_LEFT_ALIGNED)
                next_y += title_h

            _entry_bar_w, entry_bar_h = Display.render_image(
                image_path = Theme.keyboard_entry_bg(),
                x = 0,
                y = next_y, 
                render_mode = RenderMode.TOP_LEFT_ALIGNED, 
                target_width=None, 
                target_height=key_h)

            screen_w = Device.get_device().screen_width()
            max_entry_width = max(0, screen_w - 2 * entry_bar_text_x_offset)
            Display.render_text(text=self._entry_display_text(max_entry_width),
                x = entry_bar_text_x_offset,
                y = next_y,
                purpose = FontPurpose.ON_SCREEN_KEYBOARD,
                color=Theme.text_color_selected(FontPurpose.ON_SCREEN_KEYBOARD),
                render_mode = RenderMode.TOP_LEFT_ALIGNED)

            keys = self.shifted_keys if self.shifted or self.caps else self.normal_keys
            x_pad = 10
            next_y += entry_bar_h
            # Shrink keys when 6 rows plus the hint strip would hit the bottom bar.
            hint_h = key_h // 2
            if hasattr(Display, "get_text_dimensions"):
                _, hint_h = Display.get_text_dimensions(FontPurpose.BOTTOM_BAR_HINT, "A")
            # Display.get_bottom_bar_height() is 0 when the theme ignores bars for layout; read the bar height directly.
            bottom_bar_obj = getattr(Display, "bottom_bar", None)
            bottom_bar_h = bottom_bar_obj.get_bottom_bar_height() if bottom_bar_obj is not None and hasattr(bottom_bar_obj, "get_bottom_bar_height") else 0
            while key_h > 10 and 6 * key_h + max(4, key_h // 4) + hint_h > Device.get_device().screen_height() - next_y - bottom_bar_h:
                key_h -= 1
            self.touch_key_width = key_w
            self.touch_key_height = key_h
            self.touch_key_x_offset = key_w_offset
            self.touch_key_x_pad = x_pad
            self.touch_key_y = next_y
            
            for row_index, key_row in enumerate(keys):
                y = next_y
                for key_index, key in enumerate(key_row):
                    x = x_pad + key_w_offset * key_index
                    
                    selected = False
                    if ((row_index == self.selected_row_index and key_index == self.selected_key_index) or
                        ("⇪" == key and self.caps) or
                        ("↑" == key and self.shifted)
                        ):
                        color = Theme.text_color_selected(FontPurpose.ON_SCREEN_KEYBOARD)
                        selected = True
                        Display.render_image(
                            image_path = Theme.key_selected_bg() if selected else Theme.key_bg(),
                            x = x,
                            y = y, 
                            render_mode = RenderMode.TOP_LEFT_ALIGNED, 
                            target_width=key_w, 
                            target_height=key_h)

                    else:
                        color = Theme.text_color(FontPurpose.ON_SCREEN_KEYBOARD)


                    Display.render_text(text=key,
                                            x = x + key_w //2,
                                            y = y + key_h //2, 
                                            purpose = FontPurpose.ON_SCREEN_KEYBOARD, 
                                            color=color,
                                            render_mode = RenderMode.MIDDLE_CENTER_ALIGNED)
                next_y += key_h

            self._render_hint_bar(next_y, key_h)
            Display.present()

            if Controller.get_input():
                if Controller.last_input() == ControllerInput.DPAD_UP:
                    if self.selected_row_index > 0:
                        self.selected_row_index -=1
                    else:
                        self.selected_row_index = len(self.normal_keys)-1
                elif Controller.last_input() == ControllerInput.DPAD_DOWN:
                    if self.selected_row_index < len(self.normal_keys)-1:
                        self.selected_row_index +=1
                    else:
                        self.selected_row_index = 0
                if Controller.last_input() == ControllerInput.DPAD_LEFT:
                    if self.selected_key_index > 0:
                        self.selected_key_index -=1
                    else:
                        self.selected_key_index = len(self.normal_keys[0])-1
                elif Controller.last_input() == ControllerInput.DPAD_RIGHT:
                    if self.selected_key_index < len(self.normal_keys[0])-1:
                        self.selected_key_index +=1
                    else:
                        self.selected_key_index = 0
                elif Controller.last_input() == ControllerInput.L1:
                    self._toggle_shift()
                elif Controller.last_input() == ControllerInput.R1:
                    self._toggle_caps()
                elif Controller.last_input() == ControllerInput.B:
                    if self.entered_text:
                        self.entered_text = self.entered_text[:-1]
                    else:
                        return None
                elif Controller.last_input() == ControllerInput.SELECT:
                    return None
                elif Controller.last_input() == ControllerInput.START:
                    return self.entered_text
                elif Controller.last_input() == ControllerInput.A:
                    selected_key = keys[self.selected_row_index][self.selected_key_index]
                    if self._activate_key(selected_key):
                        return self.entered_text
                elif Controller.last_input() == ControllerInput.TOUCH_TAP:
                    touch_point = Controller.take_touch_point()
                    hint_key = self._touch_hint_at(touch_point)
                    if hint_key is not None:
                        should_return, value = self._activate_hint(hint_key, keys)
                        if should_return:
                            return value
                    else:
                        key_position = self.touch_key_position_at(touch_point)
                        if key_position is not None:
                            self.selected_row_index, self.selected_key_index = key_position
                            selected_key = keys[self.selected_row_index][self.selected_key_index]
                            if self._activate_key(selected_key):
                                return self.entered_text
                elif Controller.last_input() == ControllerInput.TOUCH_DRAG:
                    key_position = self.touch_key_position_at(Controller.take_touch_point())
                    if key_position is not None:
                        self.selected_row_index, self.selected_key_index = key_position

    @property
    def selected(self):
        return self.selected_row_index * len(self.normal_keys[0]) + self.selected_key_index

    def touch_index_at(self, point):
        key_position = self.touch_key_position_at(point)
        if key_position is None:
            return None
        row, column = key_position
        return row * len(self.normal_keys[0]) + column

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

        x, y = point
        column = (x - self.touch_key_x_pad) // self.touch_key_x_offset
        row = (y - self.touch_key_y) // self.touch_key_height
        if (
            x < self.touch_key_x_pad
            or column < 0
            or column >= len(self.normal_keys[0])
            or row < 0
            or row >= len(self.normal_keys)
            or x >= self.touch_key_x_pad + self.touch_key_x_offset * len(self.normal_keys[0])
        ):
            return None
        return int(row), int(column)

    def _entry_display_text(self, max_width):
        """Return the trailing part of the entry text that fits max_width, prefixed with ... when clipped."""
        from display.display import Display
        text = self.entered_text
        if not text or Display.get_text_width_from_glyphs(FontPurpose.ON_SCREEN_KEYBOARD, text) <= max_width:
            return text

        ellipsis = "..."
        ellipsis_width = Display.get_text_width_from_glyphs(FontPurpose.ON_SCREEN_KEYBOARD, ellipsis)
        if max_width <= ellipsis_width:
            return ellipsis

        # Reversed, the chars that fit from the left are the entry's trailing chars.
        visible = Display.count_chars_that_fit(
            FontPurpose.ON_SCREEN_KEYBOARD, text[::-1], max_width - ellipsis_width)
        return ellipsis + text[len(text) - visible:]

    def _toggle_shift(self):
        """Toggle Shift and clear Caps so both modifiers are never active together."""
        self.shifted = not self.shifted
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
            self.entered_text = self.entered_text[:-1] if self.entered_text else self.entered_text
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

    @classmethod
    def _hint_key_color(cls, label_color):
        """Pick a high-contrast button color based on the theme's hint label brightness."""
        r, g, b = label_color[:3]
        luminance = 0.299 * r + 0.587 * g + 0.114 * b
        return cls._HINT_KEY_COLOR_DARK_BG if luminance >= 128 else cls._HINT_KEY_COLOR_LIGHT_BG

    def _draw_hint_segment(self, text, x, y, color, purpose, scaled_font):
        from display.display import Display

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
        """Render the non-interactive controller hint strip below the key grid."""
        from display.display import Display

        purpose = FontPurpose.BOTTOM_BAR_HINT
        pairs = [
            (key, *self._split_hint_pair(Language.label(key, default)))
            for key, default in self._HINT_ITEMS
        ]
        separator = "   "
        single_line = separator.join(btn + lbl for _, btn, lbl in pairs)
        screen_w = Device.get_device().screen_width()
        screen_h = Device.get_device().screen_height()
        max_w = max(0, screen_w - 16)

        scaled_font = None
        full_w = 0
        if hasattr(Display, "get_text_dimensions"):
            full_w, _ = Display.get_text_dimensions(purpose, single_line)
        if full_w > max_w and hasattr(Display, "get_scaled_font") and hasattr(Display, "render_text_using_font"):
            scaled_font, scaled_w = Display.get_scaled_font(purpose, max_w, single_line)
            if scaled_font is not None:
                full_w = scaled_w

        if scaled_font is None and full_w > max_w:
            split_at = (len(pairs) + 1) // 2
            pair_lines = [pairs[:split_at], pairs[split_at:]]
        else:
            pair_lines = [pairs]

        label_color = Theme.text_color(purpose)
        key_color = self._hint_key_color(label_color)
        self._hint_hit_rects = []
        row_ys = []
        y = start_y + max(4, key_h // 4)
        for row_pairs in pair_lines:
            row_text = separator.join(btn + lbl for _, btn, lbl in row_pairs)
            total_w = full_w if scaled_font is not None else 0
            if scaled_font is None and hasattr(Display, "get_text_dimensions"):
                total_w, _ = Display.get_text_dimensions(purpose, row_text)
            cur_x = max(0, (screen_w - total_w) // 2)
            row_h = 0
            for idx, (hint_key, btn_tok, lbl_tok) in enumerate(row_pairs):
                seg_x0 = cur_x
                btn_w, btn_h = self._draw_hint_segment(btn_tok, cur_x, y, key_color, purpose, scaled_font)
                cur_x += btn_w
                row_h = max(row_h, btn_h)
                tail = lbl_tok + (separator if idx < len(row_pairs) - 1 else "")
                if tail:
                    lbl_w, lbl_h = self._draw_hint_segment(tail, cur_x, y, label_color, purpose, scaled_font)
                    cur_x += lbl_w
                    row_h = max(row_h, lbl_h)
                self._hint_hit_rects.append([hint_key, seg_x0, y, cur_x, None])
            row_ys.append(y)
            y += row_h + 4

        for rect in self._hint_hit_rects:
            rect[4] = screen_h
            for row_y in row_ys:
                if row_y > rect[2]:
                    rect[4] = row_y
                    break
        self._hint_hit_rects = [tuple(rect) for rect in self._hint_hit_rects]

    def _touch_hint_at(self, point):
        if point is None:
            return None
        x, y = point
        for hint_key, x0, y0, x1, y1 in getattr(self, "_hint_hit_rects", []):
            if x0 <= x < x1 and y0 <= y < y1:
                return hint_key
        return None

    def _activate_hint(self, hint_key, keys):
        """Run the action bound to a touched hint; Done/Cancel close the keyboard."""
        if hint_key == "keyboardHintSelect":
            if self._activate_key(keys[self.selected_row_index][self.selected_key_index]):
                return True, self.entered_text
        elif hint_key == "keyboardHintDelete":
            if self.entered_text:
                self.entered_text = self.entered_text[:-1]
        elif hint_key == "keyboardHintShift":
            self._toggle_shift()
        elif hint_key == "keyboardHintCaps":
            self._toggle_caps()
        elif hint_key == "keyboardHintDone":
            return True, self.entered_text
        elif hint_key == "keyboardHintCancel":
            return True, None
        return False, None
