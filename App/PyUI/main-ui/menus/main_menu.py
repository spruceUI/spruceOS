
from pathlib import Path
from functools import cached_property
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from menus.language.language import Language
from menus.common.bottom_bar import BottomBarHint
from menus.menu_rehearsal import MenuRehearsal
from themes.theme import Theme
from utils.logger import PyUiLogger
from utils.py_ui_state import PyUiState
from views.grid_or_list_entry import GridOrListEntry
from views.selection import Selection
from views.view_creator import ViewCreator
from views.view_type import ViewType


class LazySettingsMenu:
    """Settings menu that is created on first show and reused afterwards."""

    def __init__(self):
        self._menu = None

    def show_menu(self):
        if self._menu is None:
            from menus.settings.basic_settings_menu import BasicSettingsMenu
            self._menu = BasicSettingsMenu()
        return self._menu.show_menu()


class MainMenu:
    # Keep each menu and its imports until the user first opens it.
    @cached_property
    def settings_menu(self):
        return LazySettingsMenu()

    @cached_property
    def app_menu(self):
        from menus.app.app_menu import AppMenu
        return AppMenu()

    @cached_property
    def favorites_menu(self):
        from menus.games.favorites_menu import FavoritesMenu
        return FavoritesMenu()

    @cached_property
    def collections_menu(self):
        from menus.games.collections_menu import CollectionsMenu
        return CollectionsMenu()

    @cached_property
    def recents_menu(self):
        from menus.games.recents_menu import RecentsMenu
        return RecentsMenu()

    @cached_property
    def system_select_menu(self):
        from menus.games.game_system_select_menu import GameSystemSelectMenu
        return GameSystemSelectMenu(self)

    @cached_property
    def popup_menu(self):
        from menus.main_menu_popup import MainMenuPopup
        return MainMenuPopup()

    def build_startup_menu(self):
        """Build the systems menu now when the first screen is Games, as it is after
        every game, so its scan runs before background work starts and while the CPU
        is still in performance mode. The other menus are cheap to build."""
        if self.opens_on_games():
            self.system_select_menu  # cached_property: reading it builds the menu

    @staticmethod
    def opens_on_games():
        """Whether the first screen is the systems menu. Needs the theme and the saved state loaded."""
        if Device.get_device().get_system_config().game_selection_only_mode_enabled():
            return False
        selection = PyUiState.get_last_main_menu_selection()
        # Matches run_main_menu_selection: these themes open Games unless App or Setting was last.
        tabbed = Theme.skip_main_menu() or Theme.merge_main_menu_and_game_menu()
        return selection == "Game" or (tabbed and selection not in ["App", "Setting"])

    def build_rehearsal(self):
        """Prepares the menus Home opens, so the first time is as fast as later ones. Not the
        lists of games: they may have many, and pictures of any size."""
        open_menu = {"App": lambda: self.app_menu.run_app_selection(), "Setting": lambda: self.settings_menu.show_menu()}
        if not PyUiState.get_in_game_selection_screen():  # it would go on to the games of a system
            open_menu["Game"] = lambda: self.system_select_menu.run_system_selection()
        shown = [option.get_value() for option in self.build_options()]
        return MenuRehearsal([open_menu[name] for name in ("Game", "App", "Setting") if name in open_menu and name in shown])

    def reorder_options(self,ordering, objects):
        # Create a lookup map for ordering priority
        order_map = {text: index for index, text in enumerate(ordering)}
        
        # Sort objects based on the index of their primary text in the ordering list
        return sorted(objects, key=lambda obj: order_map.get(obj.get_primary_text(), float('inf')))

    def build_options(self):
        image_text_list = []
        if (Theme.get_recents_enabled()):
            image_text_list.append(
                GridOrListEntry(
                    primary_text=Language.recents(),
                    image_path=Theme.recent(),
                    image_path_selected=Theme.recent_selected(),
                    description=Language.label("recentDesc", "Recent"),
                    icon=None,
                    value="Recent"
                )
            )

        if (Theme.get_collections_enabled()):
            image_text_list.append(
                GridOrListEntry(
                    primary_text=Language.collections(),
                    image_path=Theme.collection(),
                    image_path_selected=Theme.collection_selected(),
                    description=Language.label("collectionDesc", "Collection"),
                    icon=None,
                    value="Collection"
                )
            )

        if (Theme.get_favorites_enabled()):
            image_text_list.append(
                GridOrListEntry(
                    primary_text=Language.favorites(),
                    image_path=Theme.favorite(),
                    image_path_selected=Theme.favorite_selected(),
                    description=Language.label("favoriteDesc", "Favorite"),
                    icon=None,
                    value="Favorite"
                )
            )

        image_text_list.append(
            GridOrListEntry(
                primary_text=Language.games(),
                image_path=Theme.game(),
                image_path_selected=Theme.game_selected(),
                description=Language.label("yourGamesDesc", "Your games"),
                icon=None,
                value="Game"
            )
        )

        if (Theme.get_apps_enabled()):

            image_text_list.append(
                GridOrListEntry(
                    primary_text=Language.apps(),
                    image_path=Theme.app(),
                    image_path_selected=Theme.app_selected(),
                    description=Language.label("yourAppsDesc", "Your Apps"),
                    icon=None,
                    value="App"
                )
            )

        if (Theme.get_settings_enabled()):
            image_text_list.append(
                GridOrListEntry(
                    primary_text=Language.settings(),
                    image_path=Theme.settings(),
                    image_path_selected=Theme.settings_selected(),
                    description=Language.label("yourSettingsDesc", "Your settings"),
                    icon=None,
                    value="Setting"
                )
            )

            
        return self.reorder_options(Theme.get_main_menu_option_ordering(),image_text_list)

    def _get_bottom_bar_hints(self, selected_entry):
        return [BottomBarHint(ControllerInput.A, Language.label("openText", "Open"))]

    def build_main_menu_view(self, options, selected):
        view = ViewCreator.create_view(
            view_type=Theme.get_view_type_for_main_menu(),
            top_bar_text=Theme.get_main_menu_title(), 
            options=options, 
            cols=Theme.get_main_menu_column_count(), 
            carousel_cols=Theme.get_main_menu_column_count(), #TODO do we care these are the same?
            rows=Theme.get_main_menu_row_count(),
            grid_resized_width=Theme.get_grid_main_menu_img_width(),
            grid_resized_height=Theme.get_grid_main_menu_img_height(),
            selected_index=selected.get_index(),
            show_grid_text=Theme.get_main_menu_show_text_grid_mode(),
            grid_view_wrap_around_single_row=Theme.get_main_menu_grid_wrap_around_single_row(),
            veritcal_carousel=Theme.get_main_menu_use_vertical_carousel()
        )
        view.set_bottom_bar_hints_provider(self._get_bottom_bar_hints)
        return view

    def launch_selection(self, selection):
        if("Game" == selection):
            PyUiLogger.get_logger().info(f"Launching Game Menu")
            PyUiState.set_last_main_menu_selection("Game")
            self.system_select_menu.run_system_selection()
            PyUiState.set_last_main_menu_selection(None)
        elif("App" == selection):
            PyUiLogger.get_logger().info(f"Launching App Menu")
            PyUiState.set_last_main_menu_selection("App")
            self.app_menu.run_app_selection()
            PyUiState.set_last_main_menu_selection(None)
        elif("Favorite" == selection):
            PyUiLogger.get_logger().info(f"Launching Favorite Menu")
            PyUiState.set_last_main_menu_selection("Favorite")
            self.favorites_menu.run_rom_selection()
            PyUiState.set_last_main_menu_selection(None)
        elif("Collection" == selection):
            PyUiLogger.get_logger().info(f"Launching Collection Menu")
            PyUiState.set_last_main_menu_selection("Collection")
            self.collections_menu.run_rom_selection()
            PyUiState.set_last_main_menu_selection(None)
        elif("Recent" == selection):
            PyUiLogger.get_logger().info(f"Launching Recent Menu")
            PyUiState.set_last_main_menu_selection("Recent")
            self.recents_menu.run_rom_selection()
            PyUiState.set_last_main_menu_selection(None)
        elif("Setting" == selection):
            PyUiLogger.get_logger().info(f"Launching Setting Menu")
            # Don't save state for settings
            self.settings_menu.show_menu()

    def check_for_gameswitcher(self):
        py_ui_dir = Path(__file__).resolve().parent.parent.parent
        gs_trigger_file = py_ui_dir / "pyui_gs_trigger"
        if (gs_trigger_file).exists():
            gs_trigger_file.unlink()
            from controller.controller import Controller
            from menus.games.recents_menu_gs import RecentsMenuGS
            Controller.gs_triggered = True
            RecentsMenuGS().run_rom_selection()
            Controller.gs_triggered = False

    @staticmethod
    def check_for_boxart_resizing():
        py_ui_dir = Path(__file__).resolve().parent.parent.parent
        boxart_resize_trigger_file = py_ui_dir / "pyui_resize_boxart_trigger"
        if (boxart_resize_trigger_file).exists():
            from games.utils.box_art_resizer import BoxArtResizer
            boxart_resize_trigger_file.unlink()
            BoxArtResizer.process_rom_folders()


    def game_selection_only_menu(self):
        game_list = Device.get_device().get_system_config().kid_mode_list() or ""
        if game_list == "Favorites":
            return self.favorites_menu
        if game_list == "Recents":
            return self.recents_menu
        if game_list.startswith("Collection:"):
            from menus.games.collections_menu import CollectionsMenu
            return CollectionsMenu(game_list[len("Collection:"):])
        from menus.games.just_games_menu import JustGamesMenu
        return JustGamesMenu()

    def run_main_menu_selection(self):
        if Device.get_device().get_system_config().game_selection_only_mode_enabled():
            (Path(__file__).resolve().parent.parent.parent / "pyui_gs_trigger").unlink(missing_ok=True)
            while(True):
                self.game_selection_only_menu().run_rom_selection()

        self.check_for_gameswitcher()
        self.check_for_boxart_resizing()
    

        if(Theme.skip_main_menu() or Theme.merge_main_menu_and_game_menu()):

            selection = PyUiState.get_last_main_menu_selection()
            if(selection not in ["Game","App","Setting"]):
                PyUiLogger.get_logger().info(f"Defaulting to Games tab on main menu due to invalid selection of {selection}")
                selection = "Game"

            while(True):
                Display.set_selected_tab(selection)
                if("Game" == selection):
                    PyUiState.set_last_main_menu_selection("Game")
                    controller_input = self.system_select_menu.run_system_selection()
                    if(ControllerInput.L1 == controller_input):
                        selection = "Setting"
                    elif(ControllerInput.R1 == controller_input):
                        selection = "App"
                    PyUiState.set_last_main_menu_selection(None)
                elif("App" == selection):
                    PyUiState.set_last_main_menu_selection("App")
                    controller_input = self.app_menu.run_app_selection()
                    PyUiLogger.get_logger().info(f"App Menu returned input: {controller_input}")
                    if(ControllerInput.L1 == controller_input):
                        selection = "Game"
                    elif(ControllerInput.R1 == controller_input):
                        selection = "Setting"
                    PyUiState.set_last_main_menu_selection(None)
                elif("Setting" == selection):
                    controller_input = self.settings_menu.show_menu()
                    if(ControllerInput.L1 == controller_input):
                        selection = "App"
                    elif(ControllerInput.R1 == controller_input):
                        selection = "Game"
                    PyUiState.set_last_main_menu_selection(None)

        else:
            self.launch_selection(PyUiState.get_last_main_menu_selection())            

            selected = Selection(None,None,0)

            image_text_list = self.build_options()
            view =  self.build_main_menu_view(image_text_list, selected)        
            rehearsal = self.build_rehearsal()
                
            expected_inputs = [ControllerInput.A, ControllerInput.MENU]
            from controller.controller import Controller
            while(True):      

                Controller.ignore_vertical_touch_swipes = (
                    Theme.get_view_type_for_main_menu() == ViewType.GRID
                    and Theme.get_main_menu_row_count() == 1
                )
                try:
                    selected = view.get_selection(expected_inputs)
                finally:
                    Controller.ignore_vertical_touch_swipes = False

                if(selected is not None):
                    if(ControllerInput.A == selected.get_input()): 
                        self.launch_selection(selected.get_selection().get_value())
                    elif(ControllerInput.MENU == selected.get_input()):
                        PyUiLogger.get_logger().info(f"Launching Main Menu Popup")  
                        self.popup_menu.run_popup_menu_selection()

                    if(selected.get_input() is None):
                        rehearsal.continue_if_idle()
                    else:
                        image_text_list = self.build_options()
                        view =  self.build_main_menu_view(image_text_list, selected)        
