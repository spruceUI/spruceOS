

from controller.controller_inputs import ControllerInput
from devices.device import Device
from menus.settings import settings_menu
from utils.user_prompt import UserPrompt
from views.grid_or_list_entry import GridOrListEntry


from menus.language.language import Language

class KidModeListMenu(settings_menu.SettingsMenu):
    def __init__(self):
        super().__init__()

    def prompt_kid_list_mode(self, input, name, game_list):
        if(ControllerInput.A == input):
            if UserPrompt.prompt_yes_no(Language.label("kidModeTitle", "Kid Mode"),
                                        [Language.label("kidModePrompt1", "Would you like to enter kid mode?"),
                                         Language.label("kidListModePrompt2", "Only this list will be shown:"),
                                         name,
                                         Language.label("kidModePrompt3", "To exit enter the Konami Code"),
                                         "↑↑↓↓←→←→BA,START,SELECT"]):
                Device.get_device().get_system_config().set_kid_mode_enabled(True, game_list)
                Device.get_device().exit_pyui()

    def build_options_list(self):
        from menus.games.utils.collections_manager import CollectionsManager
        lists = [(Language.favorites(), "Favorites"), (Language.recents(), "Recents")]
        lists += [(name, "Collection:" + name) for name in CollectionsManager.get_collection_names()]
        return [
            GridOrListEntry(
                primary_text=name,
                value_text=None,
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=lambda input, name=name, game_list=game_list: self.prompt_kid_list_mode(input, name, game_list)
                )
            for name, game_list in lists
        ]

class ModesMenu(settings_menu.SettingsMenu):
    def __init__(self):
        super().__init__()

    def prompt_games_only_mode(self,input):
        if(ControllerInput.A == input):
            if UserPrompt.prompt_yes_no(Language.label("gameOnlyModeTitle", "Game Selection Only Mode"),
                                        [Language.label("gameOnlyModePrompt1", "Would you like to enter game selection only mode?"),
                                         Language.label("gameOnlyModePrompt2", "Boot straight into the game selection screen"),
                                         Language.label("gameOnlyModePrompt3", "To exit enter the Konami Code"), 
                                         "↑↑↓↓←→←→BA,START,SELECT"]):
                Device.get_device().get_system_config().set_game_selection_only_mode_enabled(True)
                Device.get_device().exit_pyui()
            else:
                return

    def prompt_simple_mode(self,input):
        if(ControllerInput.A == input):
            if UserPrompt.prompt_yes_no(Language.label("simpleModeTitle", "Simple Mode"),
                                        [Language.label("simpleModePrompt1", "Would you like to enter simple mode?"),
                                         Language.label("simpleModePrompt2", "It has restricted access to settings"),
                                         Language.label("simpleModePrompt3", "To exit enter the Konami Code"), 
                                         "↑↑↓↓←→←→BA,START,SELECT"]):
                Device.get_device().get_system_config().set_simple_mode_enabled(True)
                Device.get_device().exit_pyui()
            else:
                return

    def prompt_kid_mode(self,input):
        if(ControllerInput.A == input):
            if UserPrompt.prompt_yes_no(Language.label("kidModeTitle", "Kid Mode"),
                                        [Language.label("kidModePrompt1", "Would you like to enter kid mode?"),
                                         Language.label("kidModePrompt2", "Boot straight into games shown by box art"),
                                         Language.label("kidModePrompt3", "To exit enter the Konami Code"), 
                                         "↑↑↓↓←→←→BA,START,SELECT"]):
                Device.get_device().get_system_config().set_kid_mode_enabled(True)
                Device.get_device().exit_pyui()
            else:
                return

    def build_options_list(self):
        option_list = []
        

        option_list.append(
            GridOrListEntry(
                primary_text=Language.enter_game_selection_only_mode(),
                value_text=None,
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.prompt_games_only_mode
                )
            )
        option_list.append(
            GridOrListEntry(
                primary_text=Language.enter_simple_mode(),
                value_text=None,
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.prompt_simple_mode
                )
            )
        option_list.append(
            GridOrListEntry(
                primary_text=Language.enter_kid_mode(),
                value_text=None,
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.prompt_kid_mode
                )
            )
        option_list.append(
            GridOrListEntry(
                primary_text=Language.enter_kid_list_mode(),
                value_text=None,
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=lambda input: KidModeListMenu().show_menu() if ControllerInput.A == input else None
                )
            )


        return option_list
