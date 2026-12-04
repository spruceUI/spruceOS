
import os
import sys
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from menus.language.language import Language
from menus.settings import settings_menu
from menus.settings.about_menu import AboutMenu
from menus.settings.extra_settings_menu import ExtraSettingsMenu
from menus.settings.display_settings_menu import DisplaySettingsMenu
from menus.settings.cfw_system_settings_menu_for_category import CfwSystemSettingsMenuForCategory
from menus.settings.bluetooth_menu import BluetoothMenu
from menus.settings.sound_settings import SoundSettings
from menus.settings.tasks_menu import TasksMenu
from menus.settings.theme.theme_selection_menu import ThemeSelectionMenu
from menus.settings.theme.theme_settings_menu import ThemeSettingsMenu
from menus.common.bottom_bar import BottomBarHint
from themes.theme import Theme
from utils.cfw_system_config import CfwSystemConfig
from utils.py_ui_config import PyUiConfig
from views.grid_or_list_entry import GridOrListEntry
from views.selection import Selection
from views.view_creator import ViewCreator
from views.view_type import ViewType


class BasicSettingsMenu(settings_menu.SettingsMenu):
    def __init__(self):
        super().__init__()
        self.wifi_menu = Device.get_device().get_wifi_menu()
        self.bt_menu = BluetoothMenu()
        self.theme_ever_changed = False

    def shutdown(self, input: ControllerInput):
        if(ControllerInput.A == input):
           Device.get_device().prompt_power_down()
    
    def lumination_adjust(self, input: ControllerInput):
        if(ControllerInput.X == input and self.has_display_settings()):
            DisplaySettingsMenu().show_menu()
        elif(ControllerInput.DPAD_LEFT == input or ControllerInput.L1 == input):
            Device.get_device().lower_lumination()
        elif(ControllerInput.DPAD_RIGHT == input or ControllerInput.R1 == input):
            Device.get_device().raise_lumination()
        
    def volume_adjust(self, input: ControllerInput):
        if(ControllerInput.DPAD_LEFT == input):
            Device.get_device().volume_down()
        elif(ControllerInput.L1 == input):
            Device.get_device().volume_down()
        elif(ControllerInput.DPAD_RIGHT == input):
            Device.get_device().volume_up()
        elif(ControllerInput.R1 == input):
            Device.get_device().volume_up()

    def show_wifi_menu(self, input):
        if(ControllerInput.DPAD_LEFT == input or ControllerInput.DPAD_RIGHT == input):
            if(Device.get_device().is_wifi_enabled()):
                Device.get_device().disable_wifi()
            else:
                Device.get_device().enable_wifi()
            Device.get_device().note_wifi_change()

        if(ControllerInput.A == input):
            self.wifi_menu.show_wifi_menu()
        elif(ControllerInput.X == input and self.has_network_settings()):
            CfwSystemSettingsMenuForCategory("Network Settings").show_menu()

    def show_bt_menu(self, input):
        if(ControllerInput.DPAD_LEFT == input or ControllerInput.DPAD_RIGHT == input):
            if(Device.get_device().is_bluetooth_enabled()):
                Device.get_device().disable_bluetooth()
            else:
                Device.get_device().enable_bluetooth()
        else:
            self.bt_menu.show_bluetooth_menu()

    def get_theme_folders(self):
        theme_dir = PyUiConfig.get("themeDir")
        return sorted(
            [
                name for name in os.listdir(theme_dir)
                if os.path.isdir(os.path.join(theme_dir, name)) and
                os.path.isfile(os.path.join(theme_dir, name, "config.json"))
            ]
        )    
    
    
    def change_theme(self, input):
        self.theme_ever_changed = True
        theme_folders = self.get_theme_folders()
        selected_index = theme_folders.index(Device.get_device().get_system_config().get_theme())
        theme_changed = False
        if(ControllerInput.X == input and not Device.get_device().get_system_config().simple_mode_enabled()):
            ThemeSettingsMenu().show_theme_options_menu()
        elif(ControllerInput.A == input):
            new_selected_index = ThemeSelectionMenu().get_selected_option_index(theme_folders, Language.theme())
            if(new_selected_index is not None):
                theme_changed = selected_index != new_selected_index
                selected_index = new_selected_index
        else:
            return

        if(theme_changed):
            Theme.set_theme_path(os.path.join(PyUiConfig.get("themeDir"), theme_folders[selected_index]), Device.get_device().screen_width(), Device.get_device().screen_height())
            Display.init_fonts()   
            Device.get_device().get_system_config().set_theme(theme_folders[selected_index])
            Device.get_device().set_theme(os.path.join(PyUiConfig.get("themeDir"), theme_folders[selected_index]))
            sys.exit() # Restart

    def launch_extra_settings(self,input):
        if(ControllerInput.A == input):
            if(ExtraSettingsMenu().show_menu()):
                self.theme_changed = True

    def launch_tasks(self,input):
        if(ControllerInput.A == input):
            TasksMenu().show_menu()

    def launch_about(self,input):
        if(ControllerInput.A == input):
            AboutMenu().show_menu()

    def launch_theme_settings(self,input):
        if(ControllerInput.A == input):
            ThemeSettingsMenu().show_theme_options_menu()

    def exit(self,input):
        if(ControllerInput.A == input):
            sys.exit()

            
    def launch_sound_options(self, input):
        if (input == ControllerInput.A):
            SoundSettings().show_menu()


    def get_bottom_bar_hints(self, selected_entry):
        hints = [
            BottomBarHint(ControllerInput.A, Language.label("selectText", "Select")),
            BottomBarHint(ControllerInput.B, Language.label("backText", "Back")),
        ]
        if(selected_entry is not None and selected_entry.get_primary_text() == Language.theme()
                and not Device.get_device().get_system_config().simple_mode_enabled()):
            hints.append(BottomBarHint(ControllerInput.X, Language.theme_settings()))
        elif(selected_entry is not None and selected_entry.get_primary_text() == Language.backlight()
                and self.has_display_settings()):
            hints.append(BottomBarHint(ControllerInput.X, Language.display_settings()))
        elif(selected_entry is not None and selected_entry.get_primary_text() == Language.wifi()
                and self.has_network_settings()):
            hints.append(BottomBarHint(ControllerInput.X, Language.settings_category("Network Settings")))
        return hints

    @staticmethod
    def has_display_settings():
        device = Device.get_device()
        return (
            device.supports_brightness_calibration()
            or device.supports_contrast_calibration()
            or device.supports_saturation_calibration()
            or device.supports_hue_calibration()
            or device.supports_rgb_calibration()
        )

    @staticmethod
    def has_network_settings():
        menu_options = CfwSystemConfig.get_menu_options("Network Settings")
        return any(
            Device.supports_device(option.get("devices"))
            for option in menu_options.values()
        )

    def build_options_list(self):
        option_list = []
        option_list.append(
                GridOrListEntry(
                        primary_text=Language.power_off(),
                        image_path=None,
                        image_path_selected=None,
                        description=None,
                        icon=None,
                        value=self.shutdown
                    )
            )
        option_list.append(
                GridOrListEntry(
                        primary_text=Language.backlight(),
                        value_text="<    " + str(Device.get_device().lumination()) + "    >",
                        image_path=None,
                        image_path_selected=None,
                        description=None,
                        icon=None,
                        value=self.lumination_adjust
                    )
            )

        if(Device.get_device().supports_volume()):
            option_list.append(
                    GridOrListEntry(
                            primary_text=Language.volume(),
                            value_text="<    " + str(Device.get_device().get_volume()//5) + "    >",
                            image_path=None,
                            image_path_selected=None,
                            description=None,
                            icon=None,
                            value=self.volume_adjust
                        )
                )
        

        if(not Device.get_device().get_system_config().simple_mode_enabled()):

            if(Device.get_device().supports_wifi() and self.wifi_menu is not None):
                option_list.append(
                        GridOrListEntry(
                                primary_text=Language.wifi(),
                                value_text="<    " + (Device.get_device().get_ip_addr_text()) + "    >",
                                image_path=None,
                                image_path_selected=None,
                                description=None,
                                icon=None,
                                value=self.show_wifi_menu
                            )
                    )
            
            if(Device.get_device().get_bluetooth_scanner() is not None):
                option_list.append(
                        GridOrListEntry(
                                primary_text=Language.bluetooth(),
                                value_text="<    " + Language.on_off_label(Device.get_device().is_bluetooth_enabled()) + "    >",
                                image_path=None,
                                image_path_selected=None,
                                description=None,
                                icon=None,
                                value=self.show_bt_menu
                            )
                    )
                
        option_list.append(
                GridOrListEntry(
                        primary_text=Language.theme(),
                        value_text=Device.get_device().get_system_config().get_theme(),
                        image_path=None,
                        image_path_selected=None,
                        description=None,
                        icon=None,
                        value=self.change_theme
                    )
        )
            

        if(not Device.get_device().get_system_config().simple_mode_enabled()):
            option_list.append(
                        GridOrListEntry(
                                primary_text=Language.theme_settings(),
                                value_text=None,
                                image_path=None,
                                image_path_selected=None,
                                description=None,
                                icon=None,
                                value=self.launch_theme_settings
                        )
            )

            option_list.append(
                GridOrListEntry(
                    primary_text=Language.sound_settings(),
                    value_text="",
                    image_path=None,
                    image_path_selected=None,
                    description=None,
                    icon=None,
                    value=self.launch_sound_options
                )
            )

            option_list.append(
                    GridOrListEntry(
                            primary_text=Language.additional_settings(),
                            value_text=None,
                            image_path=None,
                            image_path_selected=None,
                            description=None,
                            icon=None,
                            value=self.launch_extra_settings
                        )
                )

            option_list.append(
                    GridOrListEntry(
                            primary_text=Language.tasks(),
                            value_text=None,
                            image_path=None,
                            image_path_selected=None,
                            description=None,
                            icon=None,
                            value=self.launch_tasks
                        )
                )

            option_list.append(
                    GridOrListEntry(
                            primary_text=Language.aboutThisDevice(),
                            value_text=None,
                            image_path=None,
                            image_path_selected=None,
                            description=None,
                            icon=None,
                            value=self.launch_about
                        )
                )

            option_list.append(
                    GridOrListEntry(
                            primary_text=Language.exit_py_ui(),
                            value_text=None,
                            image_path=None,
                            image_path_selected=None,
                            description=None,
                            icon=None,
                            value=self.exit
                        )
                )
        

        return option_list


    def show_menu(self) :
        selected = Selection(None, None, 0)
        list_view = None
        self.theme_changed = False
        while(selected is not None):
            option_list = self.build_options_list()
            
            if(self.theme_changed):
                self.theme_ever_changed = True

            if(list_view is None or self.theme_changed):
                Display.clear_text_cache()
                list_view = ViewCreator.create_view(
                    view_type=ViewType.ICON_AND_DESC,
                    top_bar_text=Language.settings(), 
                    options=option_list,
                    selected_index=selected.get_index())
                list_view.set_bottom_bar_hints_provider(self.get_bottom_bar_hints)
                    
                self.theme_changed = False
            else:
                list_view.set_options(option_list)

            control_options = [ControllerInput.A,ControllerInput.X, ControllerInput.DPAD_LEFT, ControllerInput.DPAD_RIGHT,
                                                  ControllerInput.L1, ControllerInput.R1]
            selected = list_view.get_selection(control_options)

            if(Theme.skip_main_menu() and (ControllerInput.L1 == selected.get_input() or ControllerInput.B == selected.get_input())):
                if(self.theme_ever_changed):
                    os._exit(0)
                return selected.get_input()
            if(Theme.skip_main_menu() and ControllerInput.R1 == selected.get_input()):
                if(self.theme_ever_changed):
                    os._exit(0)
                return ControllerInput.R1
            elif(selected.get_input() in control_options):
                selected.get_selection().get_value()(selected.get_input())
            elif(ControllerInput.B == selected.get_input()):
                if(not Theme.skip_main_menu()):
                    selected = None
        
        return False #shouldnt need to do this but jic
