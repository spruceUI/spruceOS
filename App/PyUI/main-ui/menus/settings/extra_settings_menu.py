
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from display.on_screen_keyboard import OnScreenKeyboard
from games.utils.box_art_resizer import BoxArtResizer
from menus.language.language import Language
from menus.settings import settings_menu
from menus.settings.animation_settings_menu import AnimationSettingsMenu
from menus.settings.cfw_system_settings_menu_for_category import CfwSystemSettingsMenuForCategory
from menus.settings.controller_settings_menu import ControllerSettingsMenu
from menus.settings.display_settings_menu import DisplaySettingsMenu
from menus.settings.sound_settings import SoundSettings
from menus.settings.game_art_display_settings_menu import GameArtDisplaySettingsMenu
from menus.settings.game_select_settings_menu import GameSelectSettingsMenu
from menus.settings.game_switcher_settings_menu import GameSwitcherSettingsMenu
from menus.settings.language_menu import LanguageMenu
from menus.settings.modes_menu import ModesMenu
from menus.settings.game_system_select_settings_menu import GameSystemSelectSettingsMenu
from menus.settings.time_settings_menu import TimeSettingsMenu
from utils.cfw_system_config import CfwSystemConfig
from utils.py_ui_config import PyUiConfig
from views.grid_or_list_entry import GridOrListEntry


class ExtraSettingsMenu(settings_menu.SettingsMenu):
    def __init__(self):
        super().__init__()
        self.on_screen_keyboard = OnScreenKeyboard()

    def launch_display_settings(self,input):
        if(ControllerInput.A == input):
            DisplaySettingsMenu().show_menu()

    def launch_sound_settings(self, input):
        if(ControllerInput.A == input):
            SoundSettings().show_menu()

    def launch_time_settings(self,input):
        if(ControllerInput.A == input):
            TimeSettingsMenu().show_menu()

    def launch_game_system_select_settings(self,input):
        if(ControllerInput.A == input):
            if(GameSystemSelectSettingsMenu().show_menu()):
                self.theme_changed = True
                self.theme_ever_changed = True

    def launch_game_select_settings(self,input):
        if(ControllerInput.A == input):
            if(GameSelectSettingsMenu().show_menu()):
                self.theme_changed = True
                self.theme_ever_changed = True

    def launch_stock_os_menu(self,input):
        if(ControllerInput.A == input):
            Device.get_device().launch_stock_os_menu()

    def launch_controller_settings(self,input):
        if(ControllerInput.A == input):
            ControllerSettingsMenu().show_menu()

    def launch_modes_menu(self,input):
        if(ControllerInput.A == input):
            ModesMenu().show_menu()

    def launch_animation_settings(self,input):
        if(ControllerInput.A == input):
            AnimationSettingsMenu().show_menu()
            
    def launch_gammeswitcher_settings(self,input):
        if(ControllerInput.A == input):
            GameSwitcherSettingsMenu().show_menu()

    def change_language_setting(self, input):
        if (ControllerInput.A == input):
            lang = LanguageMenu().ask_user_for_language()
            if (lang is not None):
                PyUiConfig.set_language(lang)
                Language.load()
                Display.clear_text_cache()
                # Rebuild this screen and the one before it: their titles were
                # set in the old language when they were first drawn.
                self.theme_changed = True

    def launch_game_art_display_settings(self,input):
        if(ControllerInput.A == input):
            GameArtDisplaySettingsMenu().show_menu()

    def resize_boxart(self, input):
        if (ControllerInput.A == input):
            BoxArtResizer.patch_boxart()
            

    def launch_settings_for_category(self,input, category):
        if(ControllerInput.A == input):
            CfwSystemSettingsMenuForCategory(category).show_menu()


    def is_excluded_setting(self,category):
        merged_settings_names = (
            ControllerSettingsMenu.SETTINGS_NAME,
            GameSwitcherSettingsMenu.SETTINGS_NAME,
        )
        return any(
            category in settings_menu.SettingsMenu.related_config_categories(settings_name)
            for settings_name in merged_settings_names
        )


    def build_options_list(self):
        option_list = []

        option_list.append(
            GridOrListEntry(
                primary_text=Language.sound_settings(),
                value_text="",
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.launch_sound_settings
            )
        )
        
        device = Device.get_device()

        # Only show display settings if the device supports any calibration features
        if (
            device.supports_brightness_calibration()
            or device.supports_contrast_calibration()
            or device.supports_saturation_calibration()
            or device.supports_hue_calibration()
            or device.supports_rgb_calibration()
        ):
            option_list.append(
                    GridOrListEntry(
                            primary_text=Language.display_settings(),
                            value_text=None,
                            image_path=None,
                            image_path_selected=None,
                            description=None,
                            icon=None,
                            value=self.launch_display_settings
                        )
                )

        option_list.append(
                GridOrListEntry(
                        primary_text=Language.animation_settings(),
                        image_path=None,
                        image_path_selected=None,
                        description=None,
                        icon=None,
                        value=self.launch_animation_settings
                )
        )

        option_list.append(
                GridOrListEntry(
                        primary_text=Language.time_settings(),
                        value_text=None,
                        image_path=None,
                        image_path_selected=None,
                        description=None,
                        icon=None,
                        value=self.launch_time_settings
                    )
            )
        
        option_list.append(
                GridOrListEntry(
                        primary_text=Language.game_system_select_settings(),
                        value_text=None,
                        image_path=None,
                        image_path_selected=None,
                        description=None,
                        icon=None,
                        value=self.launch_game_system_select_settings
                    )
            )
        
        option_list.append(
                GridOrListEntry(
                        primary_text=Language.game_select_settings(),
                        value_text=None,
                        image_path=None,
                        image_path_selected=None,
                        description=None,
                        icon=None,
                        value=self.launch_game_select_settings
                    )
            )
        
        if(PyUiConfig.allow_pyui_game_switcher()):
            option_list.append(
                    GridOrListEntry(
                            primary_text=Language.game_switcher_settings(),
                            image_path=None,
                            image_path_selected=None,
                            description=None,
                            icon=None,
                            value=self.launch_gammeswitcher_settings
                    )
            )
        option_list.append(
                GridOrListEntry(
                        primary_text=Language.game_art_display_settings(),
                        image_path=None,
                        image_path_selected=None,
                        description=None,
                        icon=None,
                        value=self.launch_game_art_display_settings
                )
        )

        option_list.append(
                GridOrListEntry(
                        primary_text=Language.controller_settings(),
                        image_path=None,
                        image_path_selected=None,
                        description=None,
                        icon=None,
                        value=self.launch_controller_settings
                )
        )

        option_list.extend(Device.get_device().get_extra_settings_options())

        option_list.append(
            GridOrListEntry(
                primary_text=Language.language_settings(),
                value_text=None,
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.change_language_setting
            )
        )        

                    
        option_list.append(
            GridOrListEntry(
                primary_text=Language.locked_down_modes(),
                value_text=None,
                image_path=None,
                image_path_selected=None,
                description=Language.label("lockedDownModesDesc", "Simpler modes for new users or kids"),
                icon=None,
                value=self.launch_modes_menu
                )
            )

        if(PyUiConfig.include_stock_os_launch_option()):
            option_list.append(
                    GridOrListEntry(
                            primary_text=Language.stock_os_menu(),
                            value_text=None,
                            image_path=None,
                            image_path_selected=None,
                            description=None,
                            icon=None,
                            value=self.launch_stock_os_menu
                        )
                )

        
        for category in CfwSystemConfig.get_categories():
            menu_options = CfwSystemConfig.get_menu_options(category=category)
            contains_entry_for_device = False
            for name, option in menu_options.items():
                devices = option.get('devices')
                supported_device = Device.supports_device(devices)
                if(supported_device):
                    contains_entry_for_device = True
                    break

            if(contains_entry_for_device and not self.is_excluded_setting(category)):
                option_list.append(
                        GridOrListEntry(
                                primary_text=Language.settings_category(category),
                                value_text=None,
                                image_path=None,
                                image_path_selected=None,
                                description=None,
                                icon=None,
                                value=lambda 
                                    input_value, 
                                    category=category: self.launch_settings_for_category(input_value, category)
                            )
                    )

      

        option_list.sort(key=lambda entry: entry.get_sort_key())
        return option_list
