import os
import tempfile

from controller.controller_inputs import ControllerInput
from display.display import Display
from display.on_screen_keyboard import OnScreenKeyboard
from menus.common.bottom_bar import BottomBarHint
from menus.common.rgb_picker import RgbPicker
from menus.language.language import Language
from menus.settings.list_of_options_selection_menu import ListOfOptionsSelectionMenu
from menus.settings.theme.theme_options_apply import ThemeOptionsApply
from themes.theme_options import ThemeOptions
from themes.theme import Theme
from utils.logger import PyUiLogger
from views.grid_or_list_entry import GridOrListEntry
from views.selection import Selection
from views.view_creator import ViewCreator
from views.view_type import ViewType


class ThemeOptionsColorsMenu():
    # The palette last picked this session, per theme dir, so "Revert to palette" keeps it
    # after leaving and reopening Colors.
    _last_palettes = {}
    # Set once a swatch can't be written, so no later row tries again this session.
    _swatch_failed = False
    _SWATCH_DIR = os.path.join(tempfile.gettempdir(), "pyui-swatches")

    def __init__(self, theme_dir, manifest):
        self.theme_dir = theme_dir
        self.manifest = manifest
        self.roles = ThemeOptions.roles(manifest)
        self.presets = sorted(ThemeOptions.palette_names(manifest), key=str.casefold)
        sel = ThemeOptions.read_selected(theme_dir, manifest)
        # The preset "Revert to palette" goes back to once the colors are custom
        remembered = ThemeOptionsColorsMenu._last_palettes.get(theme_dir)
        self.last_palette = (sel["palette"] or (remembered if remembered in self.presets else None)
                             or ThemeOptions.closest_palette(manifest, sel["colors"])
                             or ThemeOptions.default_selection(manifest)["palette"])
        self.role_entries = []

    def _selection(self):
        return ThemeOptions.read_selected(self.theme_dir, self.manifest)

    def _save(self, sel):
        ThemeOptions.write_selected(self.theme_dir, self.manifest, sel)

    def _set_palette(self, name):
        sel = self._selection()
        sel["palette"] = name
        sel["colors"] = ThemeOptions.palette_colors(self.manifest, name)
        self.last_palette = name
        ThemeOptionsColorsMenu._last_palettes[self.theme_dir] = name
        self._save(sel)

    def _swatch(self, name):
        """A strip of the palette's role colors, sized to the list's image area, or None for no
        preview (the image area is narrower than one pixel per role, or the strip can't be written)."""
        width = Theme.get_list_game_select_img_width()
        if ThemeOptionsColorsMenu._swatch_failed or width < len(self.roles):
            return None
        colors = ThemeOptions.palette_colors(self.manifest, name)
        try:
            return ThemeOptions.swatch_file(
                [ThemeOptions.clean_hex(colors.get(r["id"])) or "#000000" for r in self.roles],
                width, max(1, width // 4), ThemeOptionsColorsMenu._SWATCH_DIR)
        except OSError:
            ThemeOptionsColorsMenu._swatch_failed = True
            PyUiLogger.get_logger().exception("Can't write palette previews to %s" % ThemeOptionsColorsMenu._SWATCH_DIR)
            return None

    def change_palette(self, input):
        current = self._selection()["palette"]
        index = ListOfOptionsSelectionMenu.pick_or_cycle(input, self.presets, self.presets.index(current) if current in self.presets else None,
                                                         Language.get("themeOptionsPalette", "Palette"),
                                                         image_func=self._swatch if self.roles else None)
        if index is not None:
            self._set_palette(self.presets[index])

    def change_role_color(self, role_id, role_name, input):
        sel = self._selection()
        current = sel["colors"].get(role_id, "#000000")
        if ControllerInput.A == input:
            new_color = RgbPicker.show_rgb_picker(current, role_name)
        elif ControllerInput.X == input:
            text = OnScreenKeyboard().get_input(role_name, current.lstrip("#"), mode="hex")
            if not text:
                return
            new_color = RgbPicker.normalize_hex_color(text)
            if new_color is None:
                Display.display_message(Language.get("themeOptionsInvalidHex", "Invalid hex color"), 1500)
                return
        else:
            return
        if new_color is None or new_color == current:
            return
        sel["colors"][role_id] = new_color
        sel["palette"] = None
        self._save(sel)

    def revert_to_palette(self, input):
        if ControllerInput.A == input and self.last_palette:
            self._set_palette(self.last_palette)

    def apply(self, input):
        if ControllerInput.A == input:
            ThemeOptionsApply.apply_if_pending(self.theme_dir)

    def build_options_list(self):
        sel = self._selection()
        option_list = []
        self.role_entries = []

        if self.presets:
            option_list.append(
                GridOrListEntry(
                    primary_text=Language.get("themeOptionsPalette", "Palette"),
                    value_text="<    " + (sel["palette"] or Language.get("themeOptionsCustom", "Custom")) + "    >",
                    image_path=None,
                    image_path_selected=None,
                    description=None,
                    icon=None,
                    value=self.change_palette
                )
            )

        for role in self.roles:
            role_id = role["id"]
            role_name = ThemeOptions.display_name(role)
            entry = GridOrListEntry(
                primary_text=role_name,
                value_text=sel["colors"].get(role_id, ""),
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=lambda input, role_id=role_id, role_name=role_name: self.change_role_color(role_id, role_name, input)
            )
            self.role_entries.append(entry)
            option_list.append(entry)

        if sel["palette"] is None and self.last_palette:
            option_list.append(
                GridOrListEntry(
                    primary_text=Language.get("themeOptionsRevert", "Revert to palette"),
                    value_text=self.last_palette,
                    image_path=None,
                    image_path_selected=None,
                    description=None,
                    icon=None,
                    value=self.revert_to_palette
                )
            )

        option_list.append(
            GridOrListEntry(
                primary_text=Language.get("themeOptionsApply", "Apply"),
                value_text="",
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.apply
            )
        )
        return option_list

    def get_bottom_bar_hints(self, selected_entry):
        hints = [
            BottomBarHint(ControllerInput.A, Language.label("selectText", "Select")),
            BottomBarHint(ControllerInput.B, Language.label("backText", "Back")),
        ]
        if any(selected_entry is entry for entry in self.role_entries):
            hints.append(BottomBarHint(ControllerInput.X, Language.get("themeOptionsHex", "Hex")))
        return hints

    def show_menu(self):
        selected = Selection(None, None, 0)
        control_options = [ControllerInput.A, ControllerInput.X, ControllerInput.DPAD_LEFT,
                           ControllerInput.DPAD_RIGHT]
        while selected is not None:
            option_list = self.build_options_list()
            list_view = ViewCreator.create_view(
                view_type=ViewType.ICON_AND_DESC,
                top_bar_text=Language.get("themeOptionsColors", "Colors"),
                options=option_list,
                selected_index=selected.get_index())
            list_view.set_bottom_bar_hints_provider(self.get_bottom_bar_hints)
            selected = list_view.get_selection(control_options)

            if selected.get_input() in control_options:
                selected.get_selection().get_value()(selected.get_input())
            elif ControllerInput.B == selected.get_input():
                selected = None
