import os
import copy
from pathlib import Path

from controller.controller_inputs import ControllerInput
from menus.common.rgb_picker import RgbPicker
from menus.language.language import Language
from menus.settings import settings_menu
from themes.theme import Theme
from views.grid_or_list_entry import GridOrListEntry
from views.view_creator import ViewCreator
from views.view_type import ViewType


class ScreenSaverSettingsMenu(settings_menu.SettingsMenu):
    def __init__(self):
        super().__init__()

    def launch_screen_saver(self, input):
        pass

    def toggle_show_clock(self, input):
        if ControllerInput.A == input:
            current = Theme._data.get("screensaver", {}).get("showClock", True)
            self._set_screensaver_prop("showClock", not current)

    def toggle_show_date(self, input):
        if ControllerInput.A == input:
            current = Theme._data.get("screensaver", {}).get("showDate", True)
            self._set_screensaver_prop("showDate", not current)

    def toggle_show_battery(self, input):
        if ControllerInput.A == input:
            current = Theme._data.get("screensaver", {}).get("showBattery", True)
            self._set_screensaver_prop("showBattery", not current)

    def change_timeout(self, input):
        current = Theme.get_screensaver_timeout_sec()
        if ControllerInput.DPAD_RIGHT == input or ControllerInput.R1 == input:
            new_val = min(300, current + 5)
        elif ControllerInput.DPAD_LEFT == input or ControllerInput.L1 == input:
            new_val = max(0, current - 5)
        elif ControllerInput.A == input:
            new_val = 0 if current > 0 else 120
        else:
            return
        self._set_screensaver_prop("screensaverTimeoutSec", new_val)

    def toggle_low_power(self, input):
        if input in (ControllerInput.A, ControllerInput.DPAD_LEFT, ControllerInput.DPAD_RIGHT):
            current = Theme._data.get("screensaver", {}).get("lowPowerWhileIdle", True)
            self._set_screensaver_prop("lowPowerWhileIdle", not current)

    def toggle_dim_backlight(self, input):
        if input in (ControllerInput.A, ControllerInput.DPAD_LEFT, ControllerInput.DPAD_RIGHT):
            current = Theme._data.get("screensaver", {}).get("dimBacklight", True)
            self._set_screensaver_prop("dimBacklight", not current)

    def toggle_clock_style(self, input):
        if input not in (ControllerInput.A, ControllerInput.DPAD_LEFT, ControllerInput.DPAD_RIGHT):
            return
        old_style = self._get_clock_style()
        new_style = "digital" if old_style == "analog" else "analog"
        ss = Theme._data.get("screensaver", {})
        widgets = Theme.get_screensaver_widgets()

        # Each style keeps its own layout, so switching back restores the old one.
        layouts = ss.get("clockLayouts", {})
        layouts[old_style] = [{k: w[k] for k in ScreenSaverSettingsMenu.LAYOUT_KEYS if k in w} for w in widgets]
        saved = layouts.get(new_style)
        if saved and len(saved) == len(widgets):
            for widget, layout in zip(widgets, saved):
                widget.update(layout)
        elif new_style == "analog":
            self._apply_analog_layout(widgets)

        for widget in widgets:
            if widget.get("type") == "clock":
                widget["style"] = new_style
        ss["clockLayouts"] = layouts
        ss["widgets"] = widgets
        Theme._data["screensaver"] = ss
        Theme.save_changes()

    def _apply_analog_layout(self, widgets):
        from devices.device import Device
        device = Device.get_device()
        radius = min(device.screen_width(), device.screen_height()) * ScreenSaverSettingsMenu.ANALOG_RADIUS
        for widget in widgets:
            wtype = widget.get("type")
            if wtype in ScreenSaverSettingsMenu.ANALOG_LAYOUT_Y:
                widget["x"] = 0.5
                widget["y"] = ScreenSaverSettingsMenu.ANALOG_LAYOUT_Y[wtype]
            if wtype == "clock":
                widget["fontSize"] = max(10, int(radius / Theme._default_multiplier))

    def _get_clock_style(self):
        for widget in Theme.get_screensaver_widgets():
            if widget.get("type") == "clock":
                return widget.get("style", "digital")
        return "digital"

    def change_overlay_opacity(self, input):
        current = Theme._data.get("screensaver", {}).get("overlayOpacity", 0.3)
        if ControllerInput.DPAD_RIGHT == input or ControllerInput.R1 == input:
            new_val = min(1.0, round(current + 0.1, 1))
        elif ControllerInput.DPAD_LEFT == input or ControllerInput.L1 == input:
            new_val = max(0.0, round(current - 0.1, 1))
        elif ControllerInput.A == input:
            new_val = 0.0 if current > 0 else 0.5
        else:
            return
        self._set_screensaver_prop("overlayOpacity", new_val)

    def change_blur(self, input):
        from display.screensaver import ScreenSaver
        current = Theme.get_screensaver_blur()
        if ControllerInput.DPAD_RIGHT == input or ControllerInput.R1 == input:
            new_val = min(30, current + 2)
        elif ControllerInput.DPAD_LEFT == input or ControllerInput.L1 == input:
            new_val = max(0, current - 2)
        elif ControllerInput.A == input:
            new_val = 0 if current > 0 else ScreenSaver.DEFAULT_BLUR
        else:
            return
        self._set_screensaver_prop("blur", new_val)

    def edit_layout(self, input):
        if ControllerInput.A != input:
            return

        original = copy.deepcopy(Theme._data.get("screensaver", {}))
        ss = Theme._data.get("screensaver", {})
        widgets = ss.get("widgets") or Theme.get_screensaver_widgets()
        ss["widgets"] = widgets
        Theme._data["screensaver"] = ss

        selected = 0
        from controller.controller import Controller
        from display.screensaver import ScreenSaver
        from display.display import Display

        ScreenSaver.clear_cache()
        dirty = True
        while True:
            selected = max(0, min(selected, len(widgets) - 1))
            if dirty:
                self._render_layout_preview(ScreenSaver, widgets, selected)
                dirty = False

            if not Controller.get_input(timeout=0.2):
                continue

            # Only now: if the screensaver came on meanwhile, the canvas still shows it,
            # and the next preview would copy it as the current screen.
            Display.clear("")

            pressed = Controller.last_input()
            widget = widgets[selected]

            if pressed == ControllerInput.A:
                Theme.save_changes()
                ScreenSaver.clear_cache()
                return
            if pressed == ControllerInput.B:
                Theme._data["screensaver"] = original
                Display.clear_cache()
                ScreenSaver.clear_cache()
                return
            if pressed == ControllerInput.SELECT:
                selected = (selected + 1) % len(widgets)
                dirty = True
                continue
            if pressed == ControllerInput.X:
                widget["enabled"] = not widget.get("enabled", True)
                dirty = True
                continue
            if pressed == ControllerInput.DPAD_LEFT:
                widget["x"] = max(0.0, round(widget.get("x", 0.5) - 0.02, 2))
                dirty = True
            elif pressed == ControllerInput.DPAD_RIGHT:
                widget["x"] = min(1.0, round(widget.get("x", 0.5) + 0.02, 2))
                dirty = True
            elif pressed == ControllerInput.DPAD_UP:
                widget["y"] = max(0.0, round(widget.get("y", 0.5) - 0.02, 2))
                dirty = True
            elif pressed == ControllerInput.DPAD_DOWN:
                widget["y"] = min(1.0, round(widget.get("y", 0.5) + 0.02, 2))
                dirty = True
            elif pressed == ControllerInput.L1:
                widget["fontSize"] = max(10, int(widget.get("fontSize", 24)) - 2)
                dirty = True
            elif pressed == ControllerInput.R1:
                widget["fontSize"] = min(120, int(widget.get("fontSize", 24)) + 2)
                dirty = True
            elif pressed == ControllerInput.L2:
                widget["color"] = self._next_palette_color(widget.get("color", "#FFFFFF"), -1)
                dirty = True
            elif pressed == ControllerInput.R2:
                widget["color"] = self._next_palette_color(widget.get("color", "#FFFFFF"), 1)
                dirty = True
            elif pressed == ControllerInput.Y:
                if widget.get("type") == "battery":
                    widget["style"] = self._next_battery_style(widget.get("style", "percent"))
                else:
                    widget["font"] = self._next_font(widget.get("font"))
                dirty = True
            elif pressed == ControllerInput.START:
                new_color = self._show_rgb_picker(widget.get("color", "#FFFFFF"))
                if new_color is not None:
                    widget["color"] = new_color
                    dirty = True

    def _render_layout_preview(self, ScreenSaver, widgets, selected):
        original_color = widgets[selected].get("color", "#FFFFFF")
        original_value = widgets[selected].get("value")
        widgets[selected]["color"] = "#FFE66D"
        if widgets[selected].get("type") == "text":
            widgets[selected]["value"] = original_value or "TEXT"
        ScreenSaver.render()
        widgets[selected]["color"] = original_color
        if original_value is not None:
            widgets[selected]["value"] = original_value
        elif "value" in widgets[selected]:
            del widgets[selected]["value"]

    def _next_palette_color(self, color, direction):
        color = color.upper()
        try:
            index = ScreenSaverSettingsMenu.COLOR_PALETTE.index(color)
        except ValueError:
            index = 0
        return ScreenSaverSettingsMenu.COLOR_PALETTE[(index + direction) % len(ScreenSaverSettingsMenu.COLOR_PALETTE)]

    def _next_battery_style(self, current):
        styles = ["percent", "blocks", "bar", "pill", "segments"]
        try:
            index = styles.index(current)
        except ValueError:
            index = 0
        return styles[(index + 1) % len(styles)]

    def _next_font(self, current):
        fonts = self._find_fonts()
        if not fonts:
            return current
        try:
            index = fonts.index(current)
        except ValueError:
            index = -1
        return fonts[(index + 1) % len(fonts)]

    def _find_fonts(self):
        font_dirs = [Theme.get_theme_path()]
        fonts = []
        for font_dir in font_dirs:
            if not os.path.isdir(font_dir):
                continue
            for name in os.listdir(font_dir):
                if name.lower().endswith((".ttf", ".otf")) and name not in fonts:
                    fonts.append(name)
        fonts.sort()
        return fonts

    def change_bg_color(self, input):
        if ControllerInput.DPAD_LEFT == input:
            current = Theme._data.get("screensaver", {}).get("bgColor", "#000000")

            try:
                index = ScreenSaverSettingsMenu.COLOR_PALETTE.index(current)
            except ValueError:
                index = 0

            new_color = ScreenSaverSettingsMenu.COLOR_PALETTE[(index - 1) % len(ScreenSaverSettingsMenu.COLOR_PALETTE)]
            self._set_screensaver_prop("bgColor", new_color)
            return

        elif ControllerInput.DPAD_RIGHT == input:
            current = Theme._data.get("screensaver", {}).get("bgColor", "#000000")

            try:
                index = ScreenSaverSettingsMenu.COLOR_PALETTE.index(current)
            except ValueError:
                index = 0

            new_color = ScreenSaverSettingsMenu.COLOR_PALETTE[(index + 1) % len(ScreenSaverSettingsMenu.COLOR_PALETTE)]
            self._set_screensaver_prop("bgColor", new_color)
            return        
        elif ControllerInput.A == input:
            current = Theme._data.get("screensaver", {}).get("bgColor", "#000000")
            new_color = self._show_rgb_picker(current)
            if new_color is not None:
                self._set_screensaver_prop("bgColor", new_color)
        else:
            return

    def _show_rgb_picker(self, current):
        return RgbPicker.show_rgb_picker(current, Language.get("screensaverBgColor", "Background color"))

    def cycle_bg_image(self, input):
        steps = {ControllerInput.DPAD_LEFT: -1, ControllerInput.L1: -1, ControllerInput.DPAD_RIGHT: 1, ControllerInput.R1: 1}
        if input != ControllerInput.A and input not in steps:
            return

        from display.screensaver import ScreenSaver

        ss = Theme._data.get("screensaver", {})
        current = ss.get("bgImage", "")
        images = [ScreenSaver.SCREEN_SENTINEL, ScreenSaver.BOXART_SENTINEL, ""] + self._find_bg_images()
        if input == ControllerInput.A:
            selected = self._show_image_selection(images, current)
        else:
            # An image that is gone counts as the default, which is what is shown for it
            index = images.index(current if current in images else "")
            selected = images[(index + steps[input]) % len(images)]
        if selected is not None:
            self._set_screensaver_prop("bgImage", selected)
            if selected == ScreenSaver.SCREEN_SENTINEL:
                from display.screen_capture import ScreenCapture
                ScreenCapture().ensure_canvas()

    def _show_image_selection(self, images, current):
        from display.screensaver import ScreenSaver

        main_ui_dir = Path(__file__).resolve().parent.parent.parent
        default_screen_saver = str(main_ui_dir / 'themes' / 'screensaver.png')

        selected_index = 0
        option_list = []
        for index, path in enumerate(images):
            if path == current:
                selected_index = index

            # The boxart and current screen modes have no single file to preview, and the default
            # entry has no path at all, so all of them fall back to the bundled screensaver artwork
            is_boxart = path == ScreenSaver.BOXART_SENTINEL
            is_screen = path == ScreenSaver.SCREEN_SENTINEL
            image_path = default_screen_saver if (is_boxart or is_screen or not path) else path
            if is_boxart:
                description = Language.get("screensaverBgBoxartDesc", "Cycle randomly through box art on the card")
            elif is_screen:
                description = Language.get("screensaverBgScreenDesc", "Blur what was on screen when the screensaver started")
            else:
                description = path or Language.get("screensaverBgDefault", "Default")

            option_list.append(
                GridOrListEntry(
                    primary_text=self._format_image_label(path),
                    value=path,
                    image_path=image_path if os.path.exists(image_path) else None,
                    image_path_selected=image_path if os.path.exists(image_path) else None,
                    description=description,
                )
            )

        view = ViewCreator.create_view(
            view_type=ViewType.TEXT_AND_IMAGE,
            top_bar_text=Language.get("screensaverBgImage", "Background image"),
            options=option_list,
            selected_index=selected_index)

        while True:
            selected = view.get_selection([ControllerInput.A, ControllerInput.B])
            if ControllerInput.A == selected.get_input():
                return selected.get_selection().get_value()
            if ControllerInput.B == selected.get_input():
                return None

    def _find_bg_images(self):
        user_dir = Path(__file__).resolve().parent.parent.parent.parent
        os.makedirs(user_dir, exist_ok=True)
        main_ui_themes = Path(__file__).resolve().parent.parent.parent / "themes"
        paths = [user_dir, Theme.get_theme_path(), str(main_ui_themes)]
        images = []
        exts = (".png", ".jpg", ".jpeg", ".bmp", ".gif")
        for base in paths:
            if not os.path.exists(base):
                continue
            for f in os.listdir(base):
                path = os.path.join(base, f)
                lower = f.lower()
                is_user_screensaver = base == user_dir
                is_screensaver = is_user_screensaver or (lower.startswith("screensaver") and not lower.startswith("screensaver_color_"))
                if os.path.isfile(path) and lower.endswith(exts) and is_screensaver and path not in images:
                    images.append(path)
        images.sort()
        return images

    def _set_screensaver_prop(self, key, value):
        ss = Theme._data.get("screensaver", {})
        ss[key] = value
        Theme._data["screensaver"] = ss
        Theme.save_changes()

    def _get_screensaver_prop(self, key, default=True):
        return Theme._data.get("screensaver", {}).get(key, default)

    def _format_image_label(self, path):
        from display.screensaver import ScreenSaver
        if path == ScreenSaver.BOXART_SENTINEL:
            return Language.get("screensaverBgBoxart", "Random boxart")
        if path == ScreenSaver.SCREEN_SENTINEL:
            return Language.get("screensaverBgScreen", "Current screen")
        if not path:
            return Language.get("screensaverBgDefault", "Default")
        return os.path.basename(path)

    def _format_color_label(self, color):
        labels = {
            "#000000": "Black",
            "#1A1A1A": "Dark gray",
            "#102030": "Deep blue",
            "#201020": "Deep purple",
            "#102010": "Deep green",
            "#301010": "Deep red",
            "#302010": "Deep orange",
            "#303010": "Deep yellow",
            "#103030": "Deep teal",
            "#303030": "Gray",
            "#FFFFFF": "White",
            "#66F7FF": "Blue",
            "#FF4FD8": "Pink",
            "#FFE66D": "Yellow",
            "#FF9F1C": "Orange",
            "#FF4040": "Red",
            "#80FF72": "Green",
        }
        label = labels.get(color)
        return Language.translate("colorNames", label) if label else color

    def build_options_list(self):
        option_list = []

        timeout = Theme.get_screensaver_timeout_sec()
        timeout_text = Language.get("minutesSecondsFormat", "{minutes}m {seconds}s").replace("{minutes}", str(timeout // 60)).replace("{seconds}", str(timeout % 60)) if timeout > 0 else Language.get("off", "Off")
        option_list.append(
            GridOrListEntry(
                primary_text=Language.get("screensaverTimeout", "Timeout"),
                value_text="<    " + timeout_text + "    >",
                image_path=None,
                image_path_selected=None,
                description=Language.get("screensaverTimeoutDesc", "Minutes before screensaver activates (0=off)"),
                icon=None,
                value=self.change_timeout
            )
        )

        low_power = self._get_screensaver_prop("lowPowerWhileIdle", True)
        option_list.append(
            GridOrListEntry(
                primary_text=Language.get("screensaverLowPower", "Low power while idle"),
                value_text="<    " + (Language.get("on", "On") if low_power else Language.get("off", "Off")) + "    >",
                image_path=None,
                image_path_selected=None,
                description=Language.get("screensaverLowPowerDesc", "Slow the CPU down while the screensaver is showing (skipped for animated backgrounds)"),
                icon=None,
                value=self.toggle_low_power
            )
        )

        dim_backlight = self._get_screensaver_prop("dimBacklight", True)
        option_list.append(
            GridOrListEntry(
                primary_text=Language.get("screensaverDimBacklight", "Dim backlight while idle"),
                value_text="<    " + (Language.get("on", "On") if dim_backlight else Language.get("off", "Off")) + "    >",
                image_path=None,
                image_path_selected=None,
                description=Language.get("screensaverDimBacklightDesc", "Turn the backlight down while the screensaver is showing (skipped for animated backgrounds)"),
                icon=None,
                value=self.toggle_dim_backlight
            )
        )

        current_image = self._get_screensaver_prop("bgImage", "")
        option_list.append(
            GridOrListEntry(
                primary_text=Language.get("screensaverBgImage", "Background image"),
                value_text="<    " + self._format_image_label(current_image) + "    >",
                image_path=None,
                image_path_selected=None,
                description=Language.get("screensaverBgImageDesc", "Choose a screensaver background image"),
                icon=None,
                value=self.cycle_bg_image
            )
        )

        blur = Theme.get_screensaver_blur()
        option_list.append(
            GridOrListEntry(
                primary_text=Language.get("screensaverBlur", "Background blur"),
                value_text="<    " + (str(blur) if blur > 0 else Language.get("off", "Off")) + "    >",
                image_path=None,
                image_path_selected=None,
                description=Language.get("screensaverBlurDesc", "Blur the screensaver background image (still images only)"),
                icon=None,
                value=self.change_blur
            )
        )

        current_color = self._get_screensaver_prop("bgColor", "#000000")
        option_list.append(
            GridOrListEntry(
                primary_text=Language.get("screensaverBgColor", "Background color"),
                value_text="<    " + self._format_color_label(current_color) + "    >",
                image_path=None,
                image_path_selected=None,
                description=Language.get("screensaverBgColorDesc", "Solid background color when no image is selected"),
                icon=None,
                value=self.change_bg_color
            )
        )

        analog = self._get_clock_style() == "analog"
        option_list.append(
            GridOrListEntry(
                primary_text=Language.get("screensaverClockStyle", "Clock style"),
                value_text="<    " + (Language.get("screensaverClockAnalog", "Analog") if analog else Language.get("screensaverClockDigital", "Digital")) + "    >",
                image_path=None,
                image_path_selected=None,
                description=Language.get("screensaverClockStyleDesc", "Show the time as digits or as a clock face with hands"),
                icon=None,
                value=self.toggle_clock_style
            )
        )

        # TODO figure out why opacity isn't working
        #overlay_opacity = self._get_screensaver_prop("overlayOpacity", 0.3)
        #option_list.append(
        #    GridOrListEntry(
        #        primary_text=Language.get("screensaverOverlayOpacity", "Overlay opacity"),
        #        value_text="<    " + f"{int(overlay_opacity * 100)}%" + "    >",
        #        image_path=None,
        #        image_path_selected=None,
        #        description=Language.get("screensaverOverlayOpacityDesc", "Dark overlay over background (0=off, 100=full black)"),
        #        icon=None,
        #        value=self.change_overlay_opacity
        #    )
        #)

        option_list.append(
            GridOrListEntry(
                primary_text=Language.get("screensaverEditLayout", "Edit layout"),
                value_text=None,
                image_path=None,
                image_path_selected=None,
                description=Language.get("screensaverEditLayoutDesc", "D-pad move, L1/R1 size, L2/R2 color, START RGB color, Y font/battery style, X show/hide, A save, B cancel"),
                icon=None,
                value=self.edit_layout
            )
        )

        return option_list

    COLOR_PALETTE = [
        "#FFFFFF", "#66F7FF", "#FF4FD8", "#FFE66D", "#80FF72",
        "#FF9F1C", "#FF4040", "#AAAAAA", "#000000",
    ]

    LAYOUT_KEYS = ("x", "y", "fontSize")

    ANALOG_LAYOUT_Y = {"clock": 0.4, "date": 0.82, "battery": 0.9}

    ANALOG_RADIUS = 0.3
