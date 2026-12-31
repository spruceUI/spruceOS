import importlib

from utils.logger import PyUiLogger


class MenuPreloader:
    """Imports the menus and views that startup leaves out, so the first time one opens it does
    not wait for its modules to load from the SD card. Run it off the UI thread, after the first
    frame. It only imports: a menu is still built when it is first opened.

    A menu opened meanwhile is safe: Python makes the UI thread wait for a module that is half
    loaded. That needs PyUI's modules to have no import cycles; a test checks it."""

    finished = False  # True once they have all been tried

    # Most used first. Each brings in the modules it imports itself.
    MODULES = (
        "menus.games.game_system_select_menu",
        "menus.games.game_config_menu",
        "menus.games.game_select_menu_popup",
        "menus.games.in_game_menu_listener",
        "menus.games.game_system_select_menu_popup",
        "views.grid_view",
        "views.descriptive_list_view",
        "views.non_descriptive_list_view",
        "views.image_list_view",
        "views.text_list_view",
        "menus.games.favorites_menu",
        "menus.games.recents_menu",
        "menus.games.collections_menu",
        "menus.app.app_menu",
        "menus.settings.basic_settings_menu",
        "menus.settings.cfw_system_sub_menu",
        "views.carousel_view",
        "views.full_screen_grid_view",
        "views.popup_text_list_view",
        "views.empty_view",
        "menus.main_menu_popup",
        "menus.games.search_games_for_system_menu",
        "menus.games.recents_menu_gs",
        "menus.games.just_games_menu",
    )

    def preload(self):
        for module in self.MODULES:
            try:
                importlib.import_module(module)
            except Exception:
                # Opening that menu imports it again, and reports the problem where it matters.
                PyUiLogger.get_logger().warning(f"Could not preload {module}", exc_info=True)
        MenuPreloader.finished = True
