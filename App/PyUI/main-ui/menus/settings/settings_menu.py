import os
import shlex
import subprocess
import sys
import time
from apps.script_app import ScriptApp
from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from display.font_purpose import FontPurpose
from display.on_screen_keyboard import OnScreenKeyboard
from menus.language.language import Language
from themes.theme import Theme
from utils.cfw_system_config import CfwSystemConfig
from utils.logger import PyUiLogger
from utils.user_prompt import UserPrompt
from views.grid_or_list_entry import GridOrListEntry
from views.selection import Selection
from views.view_creator import ViewCreator
from views.view_type import ViewType
from menus.common.bottom_bar import BottomBarHint
from abc import ABC, abstractmethod


class SettingsMenu(ABC):
    def __init__(self):
        self.on_screen_keyboard = OnScreenKeyboard()

    @abstractmethod
    def build_options_list(self):
        pass

    def get_bottom_bar_hints(self, selected_entry):
        return [
            BottomBarHint(ControllerInput.A, Language.label("selectText", "Select")),
            BottomBarHint(ControllerInput.B, Language.label("backText", "Back")),
        ]

    def get_title(self):
        return Language.settings()

    def reload_options(self):
        # Figure out in sub settings menus when this actually needs to change 
        # Probably just the main page with wifi/volume
        return True 

    def show_menu(self) :
        selected = Selection(None, None, 0)
        list_view = None
        self.theme_changed = False
        self.theme_ever_changed = False
        option_list = self.build_options_list()
        while(selected is not None):
            if(self.reload_options()):
                option_list = self.build_options_list()
            if(self.theme_changed):
                self.theme_ever_changed = True

            if(list_view is None or self.theme_changed):
                list_view = ViewCreator.create_view(
                    view_type=ViewType.ICON_AND_DESC,
                    top_bar_text=self.get_title(), 
                    options=option_list,
                    selected_index=selected.get_index())
                list_view.set_bottom_bar_hints_provider(self.get_bottom_bar_hints)
                self.theme_changed = False
            else:
                list_view.set_options(option_list)
    
            control_options = [ControllerInput.A, ControllerInput.DPAD_LEFT, ControllerInput.DPAD_RIGHT,
                                                  ControllerInput.L1, ControllerInput.R1]
            selected = list_view.get_selection(control_options)

            if(selected.get_input() in control_options):
                selected.get_selection().get_value()(selected.get_input())
            elif(ControllerInput.B == selected.get_input()):
                selected = None
        
        return self.theme_ever_changed

    def get_next_entry(self,current_entry, all_entries, direction):
        if current_entry not in all_entries:
            PyUiLogger.get_logger().info(f"Current entry {current_entry} is invalid.")
            return all_entries[0]

        current_index = all_entries.index(current_entry)
        next_index = (current_index + direction) % len(all_entries)
        return all_entries[next_index]

    def onscreen_keyboard_option(self, category, entry_name, input, current_value, update_value, display_name=None):
        if(ControllerInput.A == input):
            new_value = self.on_screen_keyboard.get_input(
                title_text=display_name or entry_name,
                starting_text=str(current_value)
            )
            if new_value is None:  # cancelled: keep the current value
                return
            PyUiLogger.get_logger().info(f"Updating {entry_name}")
            update_value(category, entry_name, new_value)


    def change_indexed_array_option_for_menu_options_list(self, category, entry_name, input, all_options, current_value, update_value, display_name=None):
        try:
            selected_index = all_options.index(current_value)
        except:
            selected_index = 0
            PyUiLogger.get_logger().error(f"{current_value} not found in options for {entry_name}")

        PyUiLogger.get_logger().info(f"{current_value} is index {selected_index}")

        if(ControllerInput.DPAD_LEFT == input):
            selected_index-=1
            if(selected_index < 0):
                selected_index = len(all_options) -1
        elif(ControllerInput.DPAD_RIGHT == input):
            selected_index+=1
            if(selected_index == len(all_options)):
                selected_index = 0
        elif(ControllerInput.A == input):
            selected_index = self.get_selected_index(Language.select_option_prompt(display_name or entry_name), all_options)

        PyUiLogger.get_logger().info(f"{current_value} is updated to index {selected_index}")

        if(selected_index is not None):
            PyUiLogger.get_logger().info(f"Updating {entry_name} to {all_options[selected_index]}")
            update_value(category, entry_name, all_options[selected_index])

    def replace_dynamic_text_in_description(self, description):
        if(description):
            # The name comes from a command: run it once per list build, and only if some text shows it.
            hostname = ""
            if "{hostname}" in description:
                if self._hostname_text is None:
                    self._hostname_text = Device.get_device().get_hostname_text()
                hostname = self._hostname_text
            description = description.format(ip_addr=Device.get_device().get_ip_addr_text(),
                                            hostname=hostname)
        return description


    @staticmethod
    def resolve_options_for_device(option):
        """The selectable values of a config entry, minus any this device cannot do.

        An entry in "options" is normally a plain string and every device sees
        it. It may instead be an object - {"label": ..., "devices": [...]} - and
        then it only appears on the devices named, matched the same way a
        setting's own "devices" list is, so a hardware-line family token works
        here too.

        This exists because "devices" on the setting itself is all-or-nothing:
        it decides whether the row appears at all. Without per-option filtering
        a setting shared across a line has to offer every device's actions to
        all of them - which is how the Anbernic XX RetroArch hotkey setting ends
        up offering "Menu", a button no XX model has.

        Returns plain strings, so everything downstream - the index lookup, the
        left/right cycling, the picker, and the value written to "selected" -
        is unchanged.
        """
        resolved = []
        for entry in option.get('options', []) or []:
            if isinstance(entry, dict):
                label = entry.get('label')
                if label is None:
                    continue
                if not Device.supports_device(entry.get('devices')):
                    continue
                resolved.append(label)
            else:
                resolved.append(entry)
        return resolved

    def build_options_list_from_config_menu_options(self, category, parent_path=()):
        """The rows for a category's options, or with parent_path (a path of option keys,
        as CfwSystemConfig.get_menu_option takes) for the options in that option's
        "subMenu"."""
        option_list = []
        self._hostname_text = None
        if parent_path:
            parent = CfwSystemConfig.get_menu_option(category, parent_path)
            menu_options = CfwSystemConfig.sub_menu_options(parent) if parent else {}
        else:
            menu_options = CfwSystemConfig.get_menu_options(category=category)

        for key, option in menu_options.items():
            # Top-level options keep their plain key as their name; nested ones use their path.
            name = tuple(parent_path) + (key,) if parent_path else key
            display_name = Language.menu_option_display(option.get('display'))
            description = self.replace_dynamic_text_in_description(
                Language.menu_option_description(option.get('description'))
            )
            devices = option.get('devices')
            supported_device = Device.supports_device(devices) and self.option_visible(option)
            if(supported_device):
                selected_value = CfwSystemConfig.get_selected_value(category,name)
                type = option.get('type')
                if "info" == type:
                    # A read-only row: its value is what its valueCmd prints.
                    option_list.append(
                        GridOrListEntry(
                            primary_text=display_name,
                            value_text=self.option_value_text(option),
                            description=description,
                            value=lambda input_value: None
                        )
                    )
                elif "action" == type:
                    # A row that runs its actionCmd on A, after its "confirm" prompt if it has one.
                    option_list.append(
                        GridOrListEntry(
                            primary_text=display_name,
                            value_text=self.option_value_text(option),
                            description=description,
                            value=lambda
                                input_value,
                                option=option,
                                display_name=display_name
                                : self.run_option_action(input_value, option, display_name)
                        )
                    )
                elif "freeText" == type:
                    # Older PyUI saved a cancelled keyboard as null: show it as blank, not "None".
                    text_value = "" if selected_value is None else str(selected_value)
                    option_list.append(
                        GridOrListEntry(
                            primary_text=display_name,
                            value_text=text_value,
                            image_path=None,
                            image_path_selected=None,
                            description=description,
                            icon=None,
                            value=lambda 
                                input_value, 
                                entry_name=name, 
                                category=category,
                                current_value=text_value,
                                update_value=self.option_updater(option, display_name),
                                display_name=display_name
                                : self.onscreen_keyboard_option(category, entry_name, input_value, current_value, update_value, display_name)
                        )
                    )
                elif self.theme_overrides(option.get('themeOverrideFile')):
                    option_list.append(
                        GridOrListEntry(
                            primary_text=display_name,
                            value_text=Language.label("setByTheme", "Set by theme"),
                            image_path=None,
                            image_path_selected=None,
                            description=Language.label(
                                "setByThemeDescription",
                                "Your current theme controls this setting."
                            ),
                            icon=None,
                            value=lambda input_value: None
                        )
                    )
                else:
                    option_list.append(
                                    GridOrListEntry(
                                    primary_text=display_name,
                                    value_text="<    " + Language.menu_option_value(selected_value) + "    >",
                                    image_path=None,
                                    image_path_selected=None,
                                    description=description,
                                    icon=None,
                                    value=lambda 
                                        input_value, 
                                        entry_name=name, 
                                        category=category,
                                        all_options=self.resolve_options_for_device(option),
                                        current_value=selected_value,update_value=self.option_updater(option, display_name),
                                        display_name=display_name
                                        : self.change_indexed_array_option_for_menu_options_list(category, entry_name, input_value, all_options, current_value, update_value, display_name)
                            )
                        )
                sub_menu_entry = self.sub_menu_entry(category, name, option)
                if sub_menu_entry is not None:
                    option_list.append(sub_menu_entry)
        return option_list

    def option_updater(self, option, title):
        """Saves a new value for an option, asking first when it has a "warning" and the
        value turns it on. Commands' output is read again afterwards: the change may alter it."""
        warning = option.get('warning')

        def update(category, name, value):
            if warning and value == "True" and not self.confirm_prompt(title, warning):
                return
            CfwSystemConfig.set_menu_option(category, name, value)
            self.clear_option_cmd_cache()
        return update

    def confirm_prompt(self, title, message_lines):
        """Yes/no prompt for a "warning" or "confirm" key: a string or a list of lines,
        each translated as a menu option description."""
        if isinstance(message_lines, str):
            message_lines = [message_lines]
        lines = []
        for line in message_lines:
            lines.extend(Display.split_message(
                Language.menu_option_description(line), FontPurpose.LIST, clip_to_device_width=True))
        # Don't let the A press that opened the prompt answer it.
        while Controller.still_held_down():
            Controller.controller_interface.force_refresh()
            time.sleep(0.01)
        Controller.clear_last_input()
        return UserPrompt.prompt_yes_no(title, lines)

    # How long a valueCmd or visibleCmd may take before its row reads as empty / hidden.
    OPTION_CMD_TIMEOUT_S = 5

    def option_cmd_result(self, cmd):
        """(exit status, stdout) of a menu option's valueCmd or visibleCmd.

        The list is rebuilt on every key press, so each command runs once and its result is
        kept until an action or a change runs, or the menu is opened again. The status is None
        when the command could not run."""
        cache = getattr(self, '_option_cmd_cache', None)
        if cache is None:
            cache = self._option_cmd_cache = {}
        if cmd not in cache:
            try:
                result = subprocess.run(shlex.split(cmd), stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        timeout=self.OPTION_CMD_TIMEOUT_S)
                cache[cmd] = (result.returncode, result.stdout.decode('utf-8', 'replace').strip())
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                PyUiLogger.get_logger().error(f"Command failed: {cmd} -> {type(e).__name__}")
                cache[cmd] = (None, "")
        return cache[cmd]

    def clear_option_cmd_cache(self):
        self._option_cmd_cache = {}

    def option_visible(self, option):
        """False when an option (or subMenu) has a visibleCmd that does not exit 0."""
        cmd = option.get('visibleCmd')
        return not cmd or self.option_cmd_result(cmd)[0] == 0

    def option_value_text(self, option):
        """What an info or action row shows as its value: its valueCmd's output, if it has one."""
        cmd = option.get('valueCmd')
        if not cmd:
            return None
        return Language.menu_option_value(self.option_cmd_result(cmd)[1])

    def run_option_action(self, input_value, option, title):
        if ControllerInput.A != input_value:
            return
        cmd = option.get('actionCmd')
        if not cmd:
            return
        confirm = option.get('confirm')
        if confirm and not self.confirm_prompt(title, confirm):
            return
        try:
            command = shlex.split(cmd)
        except ValueError:
            PyUiLogger.get_logger().error(f"Bad actionCmd: {cmd}")
            return
        if command:
            # PyUI shows the command's messages while it runs; run it plainly if it can't.
            if ScriptApp().run_command(command) is None:
                try:
                    subprocess.run(command, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except (OSError, subprocess.SubprocessError) as e:
                    PyUiLogger.get_logger().error(f"Command failed: {cmd} -> {type(e).__name__}")
        self.clear_option_cmd_cache()

    def sub_menu_entry(self, category, name, option):
        """The row that opens an option's "subMenu", or None when it has none or it is hidden.

        "subMenu": {"display", "description", "devices", "visibleCmd" as for any option;
        "showWhen": the parent value(s) it shows for (a string or a list; always, if absent);
        "options": the nested options, any kind a category holds, nesting included}."""
        sub_menu = option.get('subMenu')
        if not isinstance(sub_menu, dict) or not Device.supports_device(sub_menu.get('devices')):
            return None
        show_when = sub_menu.get('showWhen')
        if show_when is not None:
            values = show_when if isinstance(show_when, list) else [show_when]
            if CfwSystemConfig.get_selected_value(category, name) not in values:
                return None
        if not self.option_visible(sub_menu):
            return None
        title = Language.menu_option_display(sub_menu.get('display'))
        path = CfwSystemConfig.option_path(name)
        return GridOrListEntry(
            primary_text=title,
            description=self.replace_dynamic_text_in_description(
                Language.menu_option_description(sub_menu.get('description'))),
            value=lambda input_value: self.open_sub_menu(input_value, category, path, title)
        )

    def open_sub_menu(self, input_value, category, path, title):
        if ControllerInput.A != input_value:
            return
        from menus.settings.cfw_system_sub_menu import CfwSystemSubMenu  # it subclasses this
        CfwSystemSubMenu(category, path, title).show_menu()
        # What ran in there may change what this menu's commands print.
        self.clear_option_cmd_cache()

    def theme_overrides(self, file_name):
        theme_path = Theme.get_theme_path()
        return bool(file_name and theme_path and os.path.isfile(os.path.join(theme_path, file_name)))

    @classmethod
    def related_config_categories(cls, settings_name):
        return [
            category
            for category in CfwSystemConfig.get_categories()
            if category == settings_name or Language.settings_category(category) == settings_name
        ]

    def build_options_list_from_related_config_categories(self, settings_name):
        option_list = []
        for category in self.related_config_categories(settings_name):
            option_list.extend(self.build_options_list_from_config_menu_options(category))
        return option_list



    def build_defined_list_entry(self, primary_text, all_options, get_value_func,set_value_func) -> GridOrListEntry:

        current_value = get_value_func()

        return GridOrListEntry(
            primary_text=primary_text,
            value_text="<    " + Language.menu_option_value(current_value) + "    >",
            image_path=None,
            image_path_selected=None,
            description=None,
            icon=None,
            value=lambda 
                input_value, 
                entry_name=primary_text, 
                category=None,
                all_options=all_options,
                current_value=current_value,
                update_value= lambda category, entry_name, selected_value : set_value_func(selected_value)
                : self.change_indexed_array_option_for_menu_options_list(category, entry_name, input_value, 
                                                                         all_options, current_value, update_value)
        )

    def build_display_profile_entry(self, primary_text) -> GridOrListEntry:
        device = Device.get_device()
        return self.build_defined_list_entry(
            primary_text=primary_text,
            all_options=[profile.capitalize() for profile in device.get_system_config().DISPLAY_PROFILES],
            get_value_func=lambda: device.display_profile().capitalize(),
            set_value_func=lambda value: device.set_display_profile(value.lower())
        )

    def build_enabled_disabled_entry(self, primary_text, get_value_func, set_value_func) -> GridOrListEntry:

        return GridOrListEntry(
            primary_text=primary_text,
            value_text="<    " + Language.boolean_label(get_value_func()) + "    >",
            image_path=None,
            image_path_selected=None,
            description=None,
            icon=None,
            value=lambda input: self.change_enabled_disabled(
                input, get_value_func, set_value_func)
        )
    
    def build_numeric_entry(self, primary_text, get_value_func, set_value_func, min=1, max=sys.maxsize, step=1) -> GridOrListEntry:

        return GridOrListEntry(
            primary_text=primary_text,
            value_text="<    " + str(get_value_func()) + "    >",
            image_path=None,
            image_path_selected=None,
            description=None,
            icon=None,
            value=lambda input: self.change_numeric(
                input, get_value_func, set_value_func, min, max, step)
        )

    def build_percent_entry(self, primary_text, get_value_func, set_value_func) -> GridOrListEntry:

        return GridOrListEntry(
            primary_text=primary_text,
            value_text="<    " + str(get_value_func()) + "%    >",
            image_path=None,
            image_path_selected=None,
            description=None,
            icon=None,
            value=lambda input: self.change_numeric(
                input, get_value_func, set_value_func, min=0, max=100)
        )

    def build_view_type_entry(self, primary_text, get_value_func, set_value_func) -> GridOrListEntry:

        return GridOrListEntry(
            primary_text=primary_text,
            value_text="<    " + Language.view_type_label(get_value_func()) + "    >",
            image_path=None,
            image_path_selected=None,
            description=None,
            icon=None,
            value=lambda input: self.change_view_type(
                input, get_value_func, set_value_func)
        )
    
    
    def change_view_type(self, input, get_view_type_func, set_view_type_func):
        if input == ControllerInput.DPAD_LEFT:
            next_view_type = get_view_type_func().get_next(-1)
        elif input == ControllerInput.DPAD_RIGHT:
            next_view_type = get_view_type_func().get_next(+1)
        else:
            return  # No change for other inputs

        set_view_type_func(next_view_type)


    def build_enum_entry(self, primary_text, get_value_func, set_value_func, enum_section=None) -> GridOrListEntry:
        current = get_value_func()
        if enum_section == "resizeTypes":
            display_value = Language.resize_type_label(current)
        elif enum_section == "viewTypes":
            display_value = Language.view_type_label(current)
        elif enum_section:
            display_value = Language.enum_label(enum_section, current.name)
        else:
            display_value = current.name

        return GridOrListEntry(
            primary_text=primary_text,
            value_text="<    " + display_value + "    >",
            image_path=None,
            image_path_selected=None,
            description=None,
            icon=None,
            value=lambda input: self.change_enum_type(
                input, get_value_func, set_value_func)
        )
    
    def change_enum_type(self, input, get_value_func, set_value_func):
        if input == ControllerInput.DPAD_LEFT:
            next_view_type = get_value_func().get_next(-1)
        elif input == ControllerInput.DPAD_RIGHT:
            next_view_type = get_value_func().get_next(+1)
        else:
            return  # No change for other inputs

        set_value_func(next_view_type)

    def change_enabled_disabled(self, input, get_value_func, set_value_func):
        value = get_value_func()

        if input == ControllerInput.DPAD_LEFT:
            value = not get_value_func()
        elif input == ControllerInput.DPAD_RIGHT:
            value = not get_value_func()
        else:
            return  # No change for other inputs

        set_value_func(value)

    def change_numeric(self, input, get_value_func, set_value_func, min=1, max=sys.maxsize, step=1):
        value = get_value_func()
        if(value is None):
            value = 0
            
        delta = 0
        if input == ControllerInput.DPAD_LEFT:
            delta = -1
        elif input == ControllerInput.DPAD_RIGHT:
            delta = +1
        elif input == ControllerInput.L1:
            delta = -10
        elif input == ControllerInput.R1:
            delta = +10
        else:
            return  # No change for other inputs

        decimal_places = len(str(step).partition(".")[2])
        value = round(value + delta * step, decimal_places)
        if(min <= value <= max):
            set_value_func(value)

    def get_selected_index(self, title, options):
        selected = Selection(None, None, 0)
        option_list = []
        for index, opt in enumerate(options):
            option_list.append(
                GridOrListEntry(
                    primary_text=Language.menu_option_value(opt),
                    value=index
                )
            )

        #convert to text and desc and show the theme desc
        #maybe preview too if theyre common
        view = ViewCreator.create_view(
            view_type=ViewType.TEXT_ONLY,
            top_bar_text=title,
            options=option_list,
            selected_index=selected.get_index())

        accepted_inputs = [ControllerInput.A, ControllerInput.B]

        while (True):
            selected = view.get_selection(accepted_inputs)
            if (ControllerInput.A == selected.get_input()):
                return selected.get_selection().get_value()
            elif (ControllerInput.B == selected.get_input()):
                return None
