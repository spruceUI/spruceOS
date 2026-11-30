

from controller.controller_inputs import ControllerInput
from menus.settings.list_of_options_selection_menu import ListOfOptionsSelectionMenu
from menus.settings.screensaver_settings_menu import ScreenSaverSettingsMenu
from menus.settings.theme.theme_options_apply import ThemeOptionsApply
from menus.settings.theme.theme_options_colors_menu import ThemeOptionsColorsMenu
from menus.settings.theme.theme_settings_fonts import ThemeSettingsFonts
from menus.settings.theme.theme_settings_game_select_menu import ThemeSettingsGameSelectMenu
from menus.settings.theme.theme_settings_grid_view import ThemeSettingsGridView
from menus.settings.theme.theme_settings_main_menu import ThemeSettingsMainMenu
from menus.settings.theme.theme_settings_misc import ThemeSettingsMisc
from menus.settings.theme.theme_settings_system_select_menu import ThemeSettingsSystemSelectMenu
from menus.settings.theme.theme_settings_top_bar import ThemeSettingsTopAndBottomBar
from themes.theme_options import ThemeOptions
from themes.theme import Theme
from views.grid_or_list_entry import GridOrListEntry
from views.selection import Selection
from views.view_creator import ViewCreator
from views.view_type import ViewType


from menus.language.language import Language

class ThemeSettingsMenu():
    def __init__(self):
        pass

    def launch_main_menu_theme_options(self, input):
        if (input == ControllerInput.A):
            ThemeSettingsMainMenu().show_theme_options_menu()

    def launch_game_select_menu_theme_options(self, input):
        if (input == ControllerInput.A):
            ThemeSettingsGameSelectMenu().show_theme_options_menu()

    def launch_system_select_menu_theme_options(self, input):
        if (input == ControllerInput.A):
            ThemeSettingsSystemSelectMenu().show_theme_options_menu()

    def launch_font_menu_theme_options(self, input):
        if (input == ControllerInput.A):
            ThemeSettingsFonts().show_theme_options_menu()

    def launch_misc_menu_theme_options(self, input):
        if (input == ControllerInput.A):
            ThemeSettingsMisc().show_theme_options_menu()

    def launch_grid_view_menu_theme_options(self, input):
        if (input == ControllerInput.A):
            ThemeSettingsGridView().show_theme_options_menu()

    def launch_top_and_bottom_bar_menu_theme_options(self, input):
        if (input == ControllerInput.A):
            ThemeSettingsTopAndBottomBar().show_theme_options_menu()

    def launch_screensaver_settings(self,input):
        if(ControllerInput.A == input):
            ScreenSaverSettingsMenu().show_menu()

    def change_variant(self, input, theme_dir, manifest, variants):
        sel = ThemeOptions.read_selected(theme_dir, manifest)
        ids = [v["id"] for v in variants]
        index = ListOfOptionsSelectionMenu.pick_or_cycle(input, variants, ids.index(sel["variant"]) if sel["variant"] in ids else None,
                                                         Language.get("themeOptionsVariant", "Variant"), ThemeOptions.display_name)
        if index is not None:
            sel["variant"] = ids[index]
            ThemeOptions.write_selected(theme_dir, manifest, sel)

    def launch_colors_menu(self, input, theme_dir, manifest):
        if ControllerInput.A == input:
            ThemeOptionsColorsMenu(theme_dir, manifest).show_menu()

    def build_theme_options_rows(self):
        theme_dir = Theme.get_theme_path()
        manifest = ThemeOptions.load_manifest(theme_dir) if theme_dir else None
        if manifest is None:
            return []
        rows = []
        pending = " *" if ThemeOptions.needs_apply(theme_dir, manifest) else ""
        variants = ThemeOptions.variants(manifest)
        if len(variants) >= 2:
            sel = ThemeOptions.read_selected(theme_dir, manifest)
            name = next((ThemeOptions.display_name(v) for v in variants if v["id"] == sel["variant"]), "")
            rows.append(
                GridOrListEntry(
                    primary_text=Language.get("themeOptionsVariant", "Variant"),
                    value_text="<    " + str(name) + "    >" + pending,
                    image_path=None,
                    image_path_selected=None,
                    description=None,
                    icon=None,
                    value=lambda input: self.change_variant(input, theme_dir, manifest, variants)
                )
            )
        if ThemeOptions.roles(manifest) or ThemeOptions.palette_names(manifest):
            rows.append(
                GridOrListEntry(
                    primary_text=Language.get("themeOptionsColors", "Colors"),
                    value_text=pending.strip(),
                    image_path=None,
                    image_path_selected=None,
                    description=None,
                    icon=None,
                    value=lambda input: self.launch_colors_menu(input, theme_dir, manifest)
                )
            )
        return rows

    def build_options_list(self):
        option_list = self.build_theme_options_rows()

        option_list.append(
            GridOrListEntry(
                primary_text=Language.main_menu_theme_options(),
                value_text="",
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.launch_main_menu_theme_options
            )
        )

        option_list.append(
            GridOrListEntry(
                primary_text=Language.system_select_theme_options(),
                value_text="",
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.launch_system_select_menu_theme_options
            )
        )


        option_list.append(
            GridOrListEntry(
                primary_text=Language.game_select_menu_theme_options(),
                value_text="",
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.launch_game_select_menu_theme_options
            )
        )

        option_list.append(
            GridOrListEntry(
                primary_text=Language.fonts(),
                value_text="",
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.launch_font_menu_theme_options
            )
        )

        option_list.append(
            GridOrListEntry(
                primary_text=Language.misc(),
                value_text="",
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.launch_misc_menu_theme_options
            )
        )

        option_list.append(
            GridOrListEntry(
                primary_text=Language.grid_view_theme_options(),
                value_text="",
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.launch_grid_view_menu_theme_options
            )
        )

        option_list.append(
            GridOrListEntry(
                primary_text=Language.top_and_bottom_bar_options(),
                value_text="",
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.launch_top_and_bottom_bar_menu_theme_options
            )
        )

        option_list.append(
                GridOrListEntry(
                        primary_text=Language.get("screensaver", "Screensaver"),
                        image_path=None,
                        image_path_selected=None,
                        description=None,
                        icon=None,
                        value=self.launch_screensaver_settings
                )
        )


        return option_list

    def show_theme_options_menu(self):
        selected = Selection(None, None, 0)
        list_view = None
        self.theme_changed = False
        while (selected is not None):
            option_list = self.build_options_list()

            if (list_view is None or self.theme_changed):
                list_view = ViewCreator.create_view(
                    view_type=ViewType.ICON_AND_DESC,
                    top_bar_text=Language.settings(),
                    options=option_list,
                    selected_index=selected.get_index())
                self.theme_changed = False
            else:
                list_view.set_options(option_list)

            control_options = [ControllerInput.A, ControllerInput.DPAD_LEFT, ControllerInput.DPAD_RIGHT,
                               ControllerInput.L1, ControllerInput.R1]
            selected = list_view.get_selection(control_options)

            if (selected.get_input() in control_options):
                selected.get_selection().get_value()(selected.get_input())
            elif (ControllerInput.B == selected.get_input()):
                ThemeOptionsApply.prompt_pending_changes(Theme.get_theme_path())
                selected = None
