
from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from display.font_purpose import FontPurpose
from display.render_mode import RenderMode
from themes.theme import Theme
from menus.language.language import Language


class OnScreenKeyboard:
    touch_tap_activates_item = True
    _HINT_ITEMS = (
        (ControllerInput.A, "keyboardHintSelect", "A Select"),
        (ControllerInput.B, "keyboardHintDelete", "B Del"),
        (ControllerInput.L1, "keyboardHintShift", "L1 Shift"),
        (ControllerInput.R1, "keyboardHintCaps", "R1 Caps"),
        (ControllerInput.START, "keyboardHintDone", "START Done"),
        (ControllerInput.SELECT, "keyboardHintCancel", "SELECT Cancel"),
    )
    _HINT_SEPARATOR = "   "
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
        self.shifted = False
        self.caps = False
        running = True  
        self.selected_row_index = 0
        self.selected_key_index = 0
        self.entered_text = starting_text
        key_w = Device.get_device().screen_width() // 16 #13 keys, set to 16 for spacing
        key_w_offset = Device.get_device().screen_width() // 13
        key_h = key_w
        hint_layout = self._prepare_hint_layout(Device.get_device().screen_width())
        _, _, _, _, hint_strip_height = hint_layout
        bottom_bar_h = 0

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
            key_h = key_w
            if not bottom_bar_h:
                bottom_bar_h = Display.get_bottom_bar_height(force_include_bottom_bar=True)
            while key_h > 10 and 6 * key_h + max(4, key_h // 4) + hint_strip_height > Device.get_device().screen_height() - next_y - bottom_bar_h:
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

            self._render_hint_bar(hint_layout, next_y, key_h)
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
                    self._activate_action(ControllerInput.L1, keys)
                elif Controller.last_input() == ControllerInput.R1:
                    self._activate_action(ControllerInput.R1, keys)
                elif Controller.last_input() == ControllerInput.B:
                    should_close, return_value = self._activate_action(ControllerInput.B, keys)
                    if should_close:
                        return return_value
                elif Controller.last_input() == ControllerInput.SELECT:
                    should_close, return_value = self._activate_action(ControllerInput.SELECT, keys)
                    if should_close:
                        return return_value
                elif Controller.last_input() == ControllerInput.START:
                    should_close, return_value = self._activate_action(ControllerInput.START, keys)
                    if should_close:
                        return return_value
                elif Controller.last_input() == ControllerInput.A:
                    should_close, return_value = self._activate_action(ControllerInput.A, keys)
                    if should_close:
                        return return_value
                elif Controller.last_input() == ControllerInput.TOUCH_TAP:
                    touch_point = Controller.take_touch_point()
                    hint_action = self._touch_hint_at(touch_point)
                    if hint_action is not None:
                        should_close, return_value = self._activate_action(hint_action, keys, from_touch_hint=True)
                        if should_close:
                            return return_value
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

    @staticmethod
    def _hint_key_color(label_color):
        """Pick a high-contrast button color based on the theme's hint label brightness."""
        r, g, b = label_color[:3]
        luminance = 0.299 * r + 0.587 * g + 0.114 * b
        return OnScreenKeyboard._HINT_KEY_COLOR_DARK_BG if luminance >= 128 else OnScreenKeyboard._HINT_KEY_COLOR_LIGHT_BG

    def _draw_hint_segment(self, text, x, y, color, purpose, custom_font):
        if custom_font is not None:
            return Display.render_text_using_font(
                custom_font, text, x, y, color, purpose,
                render_mode=RenderMode.TOP_LEFT_ALIGNED,
                cache_purpose=(purpose, custom_font.font_path, custom_font.line_height),
            )
        return Display.render_text(
            text=text, x=x, y=y, purpose=purpose,
            color=color, render_mode=RenderMode.TOP_LEFT_ALIGNED,
        )

    def _prepare_hint_layout(self, screen_w):
        """Measure hint pairs and the scaled font once for this keyboard session."""
        purpose = FontPurpose.BOTTOM_BAR_HINT
        pairs = [
            (action, *self._split_hint_pair(Language.label(key, default)))
            for action, key, default in self._HINT_ITEMS
        ]
        separator = self._HINT_SEPARATOR
        single_line = separator.join(btn + lbl for _, btn, lbl in pairs)
        max_w = max(0, screen_w - 16)
        single_line_width, natural_line_height = Display.get_text_dimensions(purpose, single_line)

        custom_font = None
        chosen_line_height = natural_line_height
        if single_line_width > max_w:
            candidate_font = Display.get_font_at_size(purpose, max(10, int(Theme.get_font_size(purpose) * 0.75)))
            if candidate_font is not None:
                custom_width, custom_line_height = Display.get_text_dimensions_using_font(candidate_font, single_line)
                if custom_width <= max_w:
                    custom_font = candidate_font
                    single_line_width = custom_width
                    chosen_line_height = custom_line_height

        if custom_font is None and single_line_width > max_w:
            split_at = (len(pairs) + 1) // 2
            grouped_hints = [pairs[:split_at], pairs[split_at:]]
        else:
            grouped_hints = [pairs]
        rows = []
        for hint_row in grouped_hints:
            if len(grouped_hints) == 1:
                row_width = single_line_width
            else:
                row_text = separator.join(btn + lbl for _, btn, lbl in hint_row)
                row_width = Display.get_text_dimensions(purpose, row_text)[0]
            rows.append((hint_row, row_width))
        hint_strip_height = chosen_line_height * len(rows) + 4 * (len(rows) - 1)
        label_color = Theme.text_color(purpose)
        key_color = self._hint_key_color(label_color)
        return (rows, custom_font, label_color, key_color, hint_strip_height)

    def _render_hint_bar(self, layout, start_y, key_h):
        """Render the controller hint strip below the key grid."""
        rows, custom_font, label_color, key_color, _hint_strip_height = layout
        purpose = FontPurpose.BOTTOM_BAR_HINT
        separator = self._HINT_SEPARATOR
        screen_w = Device.get_device().screen_width()
        screen_h = Device.get_device().screen_height()
        self._hint_hit_rects = []
        row_ys = []
        y = start_y + max(4, key_h // 4)
        for hint_row, row_width in rows:
            cursor_x = max(0, (screen_w - row_width) // 2)
            row_height = 0
            for idx, (action, button_token, label_token) in enumerate(hint_row):
                segment_start_x = cursor_x
                button_width, button_height = self._draw_hint_segment(button_token, cursor_x, y, key_color, purpose, custom_font)
                cursor_x += button_width
                row_height = max(row_height, button_height)
                tail = label_token + (separator if idx < len(hint_row) - 1 else "")
                if tail:
                    label_width, label_height = self._draw_hint_segment(tail, cursor_x, y, label_color, purpose, custom_font)
                    cursor_x += label_width
                    row_height = max(row_height, label_height)
                self._hint_hit_rects.append([action, segment_start_x, y, cursor_x, None])
            row_ys.append(y)
            y += row_height + 4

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
        for action, x0, y0, x1, y1 in getattr(self, "_hint_hit_rects", []):
            if x0 <= x < x1 and y0 <= y < y1:
                return action
        return None

    def _activate_action(self, action, keys, from_touch_hint=False):
        """Run a controller action for a hardware button or a touched hint.

        Returns (should_close, value); a touched Delete on an empty entry
        is a no-op, unlike the hardware B button which cancels.
        """
        if action == ControllerInput.A:
            if self._activate_key(keys[self.selected_row_index][self.selected_key_index]):
                return True, self.entered_text
        elif action == ControllerInput.B:
            if self.entered_text:
                self.entered_text = self.entered_text[:-1]
            elif not from_touch_hint:
                return True, None
        elif action == ControllerInput.L1:
            self._toggle_shift()
        elif action == ControllerInput.R1:
            self._toggle_caps()
        elif action == ControllerInput.START:
            return True, self.entered_text
        elif action == ControllerInput.SELECT:
            return True, None
        return False, None
