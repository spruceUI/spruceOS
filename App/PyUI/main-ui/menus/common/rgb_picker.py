from controller.controller_inputs import ControllerInput
from menus.language.language import Language
from themes.theme_options import ThemeOptions


class RgbPicker:
    @staticmethod
    def normalize_hex_color(color):
        color = color.strip()
        return ThemeOptions.clean_hex(color if color.startswith("#") else "#" + color)

    @staticmethod
    def show_rgb_picker(current, title="Color"):
        from themes.theme import Theme
        values = list(Theme.hex_to_color(RgbPicker.normalize_hex_color(current) or "#000000"))
        channel = 0
        labels = ["R", "G", "B"]
        from controller.controller import Controller
        from display.display import Display
        from display.font_purpose import FontPurpose
        from display.render_mode import RenderMode
        from devices.device import Device
        from menus.common.bottom_bar import BottomBarHint

        hints = [
            BottomBarHint(ControllerInput.A, Language.label("saveText", "Save")),
            BottomBarHint(ControllerInput.B, Language.label("cancelText", "Cancel")),
            BottomBarHint(ControllerInput.X, Language.label("resetText", "Reset")),
        ]

        while True:
            hex_color = "#" + "".join(f"{v:02X}" for v in values)
            Display.clear(title, bottom_bar_hints=hints)
            w = Device.get_device().screen_width()
            h = Device.get_device().screen_height()
            top = Display.get_top_bar_height()
            bottom = h - Display.get_bottom_bar_height()
            line_h = Display.get_line_height(FontPurpose.LIST)
            gap = line_h // 2
            # The help line, wrapped at its double spaces where it is wider than the screen. Only the
            # contextual bottom bar shows the A/B/X hints, so otherwise the help line names them too.
            if Theme.context_buttons_enabled():
                help_text = Language.get("rgbPickerNavKeys", "Up/Down channel  Left/Right +/-1  L1/R1 +/-10")
            else:
                help_text = Language.get("screensaverColorPickerKeys",
                                         "Up/Down channel  Left/Right +/-1  L1/R1 +/-10  X reset  A save  B cancel")
            help_lines = []
            for part in help_text.split("  "):
                joined = help_lines[-1] + "  " + part if help_lines else part
                if help_lines and Display.get_text_dimensions(FontPurpose.LIST, joined)[0] <= w - 2 * gap:
                    help_lines[-1] = joined
                else:
                    help_lines.append(part)
            # Swatch, gap, three channel rows, hex row, gap, help rows, with a gap at each end.
            swatch_w = int(w * 0.55)
            swatch_h = max(line_h, min(int(h * 0.28), bottom - top - (4 + len(help_lines)) * line_h - 4 * gap))
            x = (w - swatch_w) // 2
            y = top + gap
            Display.render_box(tuple(values), x, y, swatch_w, swatch_h)

            start_y = y + swatch_h + gap
            for index, label in enumerate(labels):
                prefix = "> " if index == channel else "  "
                bar_len = 18
                filled = int(values[index] / 255 * bar_len)
                bar = "[" + ("#" * filled).ljust(bar_len, "-") + "]"
                text = f"{prefix}{label} {values[index]:03d} {bar}"
                color_tuple = (255, 230, 109) if index == channel else (255, 255, 255)
                Display.render_text(text, int(w * 0.22), start_y + index * line_h, color_tuple, FontPurpose.LIST, RenderMode.TOP_LEFT_ALIGNED)

            Display.render_text(hex_color, int(w * 0.5), start_y + 3 * line_h, (102, 247, 255), FontPurpose.LIST, RenderMode.TOP_CENTER_ALIGNED)
            help_y = bottom - gap - len(help_lines) * line_h
            for index, line in enumerate(help_lines):
                Display.render_text(line, int(w * 0.5), help_y + index * line_h, (170, 170, 170), FontPurpose.LIST, RenderMode.TOP_CENTER_ALIGNED)
            Display.present()

            if not Controller.get_input(timeout=0.1):
                continue

            pressed = Controller.last_input()
            if pressed == ControllerInput.A:
                return hex_color
            if pressed == ControllerInput.B:
                return None
            if pressed == ControllerInput.X:
                values = [0, 0, 0]
            elif pressed == ControllerInput.DPAD_UP:
                channel = (channel - 1) % 3
            elif pressed == ControllerInput.DPAD_DOWN:
                channel = (channel + 1) % 3
            elif pressed == ControllerInput.DPAD_LEFT:
                values[channel] = max(0, values[channel] - 1)
            elif pressed == ControllerInput.DPAD_RIGHT:
                values[channel] = min(255, values[channel] + 1)
            elif pressed == ControllerInput.L1:
                values[channel] = max(0, values[channel] - 10)
            elif pressed == ControllerInput.R1:
                values[channel] = min(255, values[channel] + 10)
