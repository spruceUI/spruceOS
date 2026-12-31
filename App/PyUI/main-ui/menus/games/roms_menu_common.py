
import os
import subprocess
from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from games.utils.rom_list_verifier import RomListVerifier
from menus.games.utils.collections_manager import CollectionsManager
from menus.games.utils.recents_manager import RecentsManager
from menus.games.utils.rom_info import RomInfo
from menus.games.utils.rom_select_options_builder import RomSelectOptions
from menus.common.bottom_bar import BottomBarHint
from menus.language.language import Language
from themes.theme import Theme
from utils.logger import PyUiLogger
from utils.py_ui_state import PyUiState
from views.grid_or_list_entry import GridOrListEntry
from views.rom_grid_or_list_entry import RomGridOrListEntry
from views.selection import Selection
from abc import ABC, abstractmethod
from functools import cached_property

from views.view_creator import ViewCreator
from views.view_type import ViewType


class RomsMenuCommon(ABC):
    def __init__(self, ):
        self.support_only_game_launching = Device.get_device().get_system_config().game_selection_only_mode_enabled()

    # Imported when first used, here and for GameConfigMenu: they bring in the scrapers and the
    # network modules, which kept the list waiting after every game. MenuPreloader loads them next.
    @cached_property
    def in_game_menu_listener(self):
        from menus.games.in_game_menu_listener import InGameMenuListener
        return InGameMenuListener()

    @cached_property
    def popup_menu(self):
        from menus.games.game_select_menu_popup import GameSelectMenuPopup
        return GameSelectMenuPopup()

    def _remove_extension(self,file_name):
        return os.path.splitext(file_name)[0]
    
    def _get_image_path(self, rom_path):
        # Get the base filename without extension (e.g., "DKC")
        return RomSelectOptions.get_builder().get_image_path(rom_path, prefer_savestate_screenshot=self.prefer_savestate_screenshot())
        
    def _extract_game_system(self, rom_path):
        rom_path = os.path.abspath(os.path.normpath(rom_path))
        parts = os.path.normpath(rom_path).split(os.sep)
        try:
            roms_index = [p.lower() for p in parts].index("roms")
            return parts[roms_index + 1]
        except (ValueError, IndexError) as e:
            PyUiLogger.get_logger().error(f"Error extracting subdirectory after 'Roms' for {rom_path}: {e}")
        return None  # "Roms" not found or no subdirectory after it
    
    @abstractmethod
    def _get_rom_list(self) -> list[GridOrListEntry]:
        pass
    
    def _run_subfolder_menu(self, rom_info : RomInfo) -> list[GridOrListEntry]:
        from menus.games.game_select_menu import GameSelectMenu
        return GameSelectMenu().run_rom_selection(rom_info.game_system, rom_info.rom_file_path)


    def _load_collection_menu(self, rom_info : RomInfo) -> list[GridOrListEntry]:
        self.current_collection = rom_info.rom_file_path
        PyUiState.set_in_game_selection_screen(True)
        rom_list = self.build_rom_selection_for_collection(self.current_collection)
        while(ControllerInput.B != self._run_rom_selection_for_rom_list(self.current_collection, rom_list)):
            pass

        PyUiState.set_in_game_selection_screen(False)
        self.current_collection = None

    def build_rom_selection_for_collection(self, collection):
        raw_rom_list = CollectionsManager.get_games_in_collection(collection)
        
        rom_list = []
        builder = RomSelectOptions.get_builder()
        get_image_path_fn = builder.get_image_path

        for rom_info in raw_rom_list:
            # Collections never stored a display name at all - the entry only
            # holds a path and a system - so this used to be the filename
            # whatever gamelist.xml said. A collection of NeoGeo roms was
            # unreadable as a result.
            game_entry = builder.get_game_entry(rom_info)
            display_name = builder.resolve_display_name(rom_info, game_entry)
            rom_list.append(
                    RomGridOrListEntry(
                            # No _remove_extension here: resolve_display_name never returns
                            # one, and splitext on a real title cuts it at the
                            # first period - "Mr. Do!" became "Mr".
                            display_name=display_name  +" (" + self._extract_game_system(rom_info.rom_file_path)+")",
                            folder_name=collection,
                            game_system=rom_info.game_system,
                            rom_file_path=rom_info.rom_file_path,
                            game_entry=game_entry,
                            prefer_savestate_screenshot=self.prefer_savestate_screenshot(),
                            get_image_path_fn=get_image_path_fn,
                            get_favorite_icon=None
                    )
            )

        # CollectionsManager sorted these by filename, which stops matching what
        # is on screen now that the name comes from gamelist.xml. Sort on the
        # text actually shown, the same key build_rom_list uses.
        rom_list.sort(key=lambda entry: entry.get_sort_key())

        return rom_list

    def get_view_type(self):
        return Theme.get_game_selection_view_type()

    def full_screen_grid_resize_type(self):
        return Theme.get_full_screen_grid_game_menu_resize_type()

    def get_set_top_bar_text_to_game_selection(self):
        return Theme.get_set_top_bar_text_to_game_selection()

    def get_game_select_row_count(self):
        return Theme.get_game_select_row_count()
    
    def get_game_select_col_count(self):
        return Theme.get_game_select_col_count()
    
    def get_game_select_carousel_col_count(self):
        return Theme.get_game_select_carousel_col_count()
    
    def get_game_select_use_vertical_carousel(self):
        return Theme.get_game_select_use_vertical_carousel()

    def get_image_resize_height_multiplier(self):
        return None
    
    def _get_bottom_bar_hints(self, selected_entry):
        back = [] if self.support_only_game_launching else [BottomBarHint(ControllerInput.B, Language.label("backText", Theme.back_text()))]
        if(selected_entry is None):
            return back
        value = selected_entry.get_value()
        rom_path = getattr(value, "rom_file_path", None) or getattr(selected_entry, "rom_file_path", None)
        is_openable = getattr(value, "is_collection", False) or (rom_path is not None and os.path.isdir(rom_path))
        hints = [
            BottomBarHint(ControllerInput.A, Language.label("openText", "Open") if is_openable else Language.label("launchText", "Launch")),
        ] + back
        if(not self.support_only_game_launching and not getattr(value, "is_collection", False)):
            hints.append(BottomBarHint(ControllerInput.X, Language.label("optionsText", "Options")))
        return hints

    def create_view(self, page_name, rom_list, selected):
        view = ViewCreator.create_view(
                        view_type=self.get_view_type(),
                        top_bar_text=Language.translate("pageTitles", page_name),
                        options=rom_list,
                        selected_index=selected.get_index(),
                        rows=self.get_game_select_row_count(),
                        cols=self.get_game_select_col_count(),
                        carousel_cols=Theme.get_game_select_carousel_col_count(),
                        grid_resized_width=Theme.get_grid_game_select_img_width(),
                        grid_resized_height=Theme.get_grid_game_select_img_height(),
                        use_mutli_row_grid_select_as_backup_for_single_row_grid_select=Theme.get_game_select_show_sel_bg_grid_mode(),
                        hide_grid_bg=not Theme.get_game_select_show_sel_bg_grid_mode(),
                        show_grid_text=Theme.get_game_select_show_text_grid_mode(),
                        set_top_bar_text_to_selection=self.get_set_top_bar_text_to_game_selection(), 
                        set_bottom_bar_text_to_selection=not Theme.get_set_top_bar_text_to_game_selection() and (Theme.get_game_selection_view_type() == ViewType.CAROUSEL or Theme.get_game_selection_view_type() == ViewType.GRID),
                        grid_selected_bg=Theme.get_grid_game_selected_bg(),
                        grid_resize_type=Theme.get_grid_game_selected_resize_type(),
                        grid_img_y_offset=Theme.get_grid_game_img_y_offset(),
                        carousel_selected_entry_width_percent=Theme.get_carousel_game_select_primary_img_width(),
                        carousel_shrink_further_away=Theme.get_carousel_game_select_shrink_further_away(),
                        carousel_sides_hang_off_edge=Theme.get_carousel_game_select_sides_hang_off(),
                        missing_image_path=Theme.get_missing_image_path(),
                        allow_scrolling_text=True, # roms select is allowed to scroll
                        full_screen_grid_resize_type=self.full_screen_grid_resize_type(),
                        image_resize_height_multiplier=self.get_image_resize_height_multiplier(),
                        icon_and_desc_use_image_in_place_of_icon=True,
                        veritcal_carousel=self.get_game_select_use_vertical_carousel(),
                        )
        view.set_bottom_bar_hints_provider(self._get_bottom_bar_hints)
        return view

    def _build_rom_list(self, verify_system=True):
        rom_list = self._get_rom_list()

        filtered_roms = []
        supported = {}  # by system: most lists have a single one
        for rom_info_ui_entry in rom_list:
            game_system = rom_info_ui_entry.game_system if verify_system else None
            if(verify_system and game_system.game_system_config):
                supported_device = supported.get(id(game_system))
                if supported_device is None:
                    supported_device = supported[id(game_system)] = bool(Device.supports_device(game_system.game_system_config.get_devices()))
                if supported_device:
                    filtered_roms.append(rom_info_ui_entry)
            else:
                # Collections are fake without a system
                filtered_roms.append(rom_info_ui_entry)

        return filtered_roms

    def _run_rom_selection(self, page_name, verify_system=True):
        return self._run_rom_selection_for_rom_list(
            page_name,
            self._build_rom_list(verify_system),
            refresh_rom_list=lambda: self._build_rom_list(verify_system)
        )

    def _rom_file_path_of(self, entry):
        # A ROM's entry makes its value each time it is asked for
        return entry.rom_file_path if isinstance(entry, RomGridOrListEntry) else entry.get_value().rom_file_path

    def _keep_selection_on_refresh(self, rom_list, selected):
        """Stay on the same game after the list has been rebuilt underneath us."""
        if(selected is None):
            return selected

        previous_path = None
        if(selected.get_selection() is not None and selected.get_selection().get_value() is not None):
            previous_path = selected.get_selection().get_value().rom_file_path

        if(previous_path is not None):
            for index, entry in enumerate(rom_list):
                if(entry.get_value().rom_file_path == previous_path):
                    return Selection(entry, selected.get_input(), index)

        # The game we were sitting on is gone, so stay as close to it as we can
        index = min(selected.get_index(), max(len(rom_list) - 1, 0))
        entry = rom_list[index] if rom_list else None
        return Selection(entry, selected.get_input(), index)

    def get_additional_menu_options(self):
        return []

    def _menu_pressed(self, selection, rom_list):
        self.popup_menu.run_game_select_popup_menu(selection, self.get_additional_menu_options(), rom_list)

    def _get_menu_button_game_options(self, selection, rom_list):
        return self.popup_menu.get_game_options(selection, self.get_additional_menu_options(), rom_list, use_full_text=True)

    def _check_for_last_subfolder_existance(self, page_name, folder, last_subfolder, rom_list):
        if (
            last_subfolder and
            getattr(self, 'subfolder', '') != last_subfolder and
            getattr(self, 'subfolder', '') != '' and
            os.path.isdir(last_subfolder)
        ):
            PyUiLogger.get_logger().info(f"Subfolder does not match {last_subfolder} vs {getattr(self, 'subfolder', '') }")
            rom_info_subfolder = RomInfo(game_system=rom_list[0].get_value().game_system,rom_file_path=last_subfolder)
            return_value = self._run_subfolder_menu(rom_info_subfolder)
            if(return_value is not None and return_value != ControllerInput.B):
                return return_value
            # Backed out of the reopened folder, so highlight it
            PyUiState.set_last_game_selection(page_name, last_subfolder, getattr(self, 'subfolder', '') or '', folder=folder)

    def default_to_last_game_selection(self):
        return True

    def _selection_folder(self):
        return None

    def _restore_selection_after_rom_deletion(self, page_name, rom_list, selected_index):
        if len(rom_list) > 1:
            next_index = selected_index + 1
            if next_index == len(rom_list):
                next_index = selected_index - 1
            next_game = rom_list[next_index].get_value()
            PyUiState.set_last_game_selection(
                page_name,
                next_game.rom_file_path,
                getattr(self, 'subfolder', '') or '',
                folder=self._selection_folder()
            )
            return

        game_system = getattr(self, 'game_system', None)
        if (
            len(rom_list) == 1
            and game_system is not None
            and page_name == game_system.display_name
            and not getattr(self, 'subfolder', None)
        ):
            PyUiState.set_last_game_selection(page_name, None, '')
            PyUiState.set_in_game_selection_screen(False)
   
    def _run_rom_selection_for_rom_list(self, page_name, rom_list, refresh_rom_list=None) :
        selected = Selection(None,None,0)
        view = None
        shown_rom_list = None
        rom_list_generation = RomListVerifier.generation()
        folder = self._selection_folder()
        last_game_file_path, last_subfolder = PyUiState.get_last_game_selection(page_name, folder=folder)

        last_subfolder = self._check_for_last_subfolder_existance(page_name, folder, last_subfolder, rom_list)

        if(last_subfolder is not None):
            return last_subfolder

        # Backing out of a reopened folder or collection updates what to highlight
        last_game_file_path, _ = PyUiState.get_last_game_selection(page_name, folder=folder)

        if(self.default_to_last_game_selection()):
            for index, entry in enumerate(rom_list):
                if(self._rom_file_path_of(entry) == last_game_file_path):
                    selected = Selection(None,None,index)

        while(selected is not None):
            # A background check found the cached listing was out of date, so
            # pick up what's actually in the folder now.
            if(refresh_rom_list is not None and RomListVerifier.generation() != rom_list_generation):
                rom_list_generation = RomListVerifier.generation()
                rom_list = refresh_rom_list()
                selected = self._keep_selection_on_refresh(rom_list, selected)
                view = self.create_view(page_name,rom_list,selected)
                PyUiLogger.get_logger().info(f"Refreshed rom list for {page_name}")

            Display.set_page_bg(page_name)
            if(view is None):
                view = self.create_view(page_name,rom_list,selected)
            elif(rom_list is not shown_rom_list):
                view.set_options(rom_list)  # goes through every game, so not after each press
            shown_rom_list = rom_list

            accepted_inputs = [ControllerInput.A, ControllerInput.X, ControllerInput.MENU, ControllerInput.SELECT]
            if(Theme.skip_main_menu()):
                accepted_inputs += [ControllerInput.L1, ControllerInput.R1]
            selected = view.get_selection(accepted_inputs)
            if(selected is not None and (selected.get_selection() is not None or ControllerInput.B == selected.get_input())):
                if(ControllerInput.A == selected.get_input()):
                    PyUiState.set_last_game_selection(
                        page_name,
                        selected.get_selection().get_value().rom_file_path,
                        getattr(self, 'subfolder', '') or '',
                        folder=folder
                    )

                    if(selected.get_selection().get_value().is_collection):
                        PyUiState.set_last_game_selection(
                            page_name,
                            "Collection",
                            selected.get_selection().get_value().rom_file_path,
                            folder=folder
                        )
                        
                        self._load_collection_menu(selected.get_selection().get_value())
                        
                        PyUiState.set_last_game_selection(
                            page_name,
                            selected.get_selection().get_value().rom_file_path,
                            getattr(self, 'subfolder', '') or '',
                            folder=folder
                        )
                            
                    elif(self.launched_via_special_case(selected.get_selection().get_value())):
                        pass
                    
                    elif(os.path.isdir(selected.get_selection().get_value().rom_file_path)):
                        # If the selected item is a directory, open it
                        PyUiState.set_last_game_selection(
                            page_name,
                            "",
                            selected.get_selection().get_value().rom_file_path,
                            folder=folder
                        )
                        return_value = self._run_subfolder_menu(selected.get_selection().get_value())
                        if(return_value is not None and return_value != ControllerInput.B):
                            return return_value
                        else:
                            PyUiState.set_last_game_selection(
                            page_name,
                            selected.get_selection().get_value().rom_file_path,
                            getattr(self, 'subfolder', '') or '',
                            folder=folder
                        )

                    else:
                        RecentsManager.add_game(selected.get_selection().get_value())
                        self.run_game(selected.get_selection().get_value())
                elif(ControllerInput.X == selected.get_input() and selected.get_selection().get_value().is_collection):
                    # A collection has no game settings, and no file to delete
                    pass
                elif(ControllerInput.X == selected.get_input() and not self.support_only_game_launching):
                    PyUiState.set_last_game_selection(
                        page_name, selected.get_selection().get_value().rom_file_path,
                        getattr(self, 'subfolder', '') or '',
                        folder=folder
                    )
                    selected_index = selected.get_index()
                    gen_additional_game_options = lambda selected=selected.get_selection().get_value(), rom_list=rom_list, self=self: self._get_menu_button_game_options(selected, rom_list)
                    from menus.games.game_config_menu import GameConfigMenu
                    GameConfigMenu(
                        selected.get_selection().get_value().game_system, 
                        selected.get_selection().get_value(), 
                        gen_additional_game_options,
                        on_rom_deleted=lambda: self._restore_selection_after_rom_deletion(
                            page_name, rom_list, selected_index
                        )
                    ).show_config(os.path.basename(selected.get_selection().get_value().rom_file_path))
                    # Regenerate as game config menu might've changed something
                    rom_list = self._get_rom_list()
                elif(ControllerInput.MENU == selected.get_input() and not self.support_only_game_launching):
                    PyUiState.set_last_game_selection(
                        page_name, selected.get_selection().get_value().rom_file_path,
                        getattr(self, 'subfolder', '') or '',
                        folder=folder
                    )
                    prev_view = Theme.get_game_selection_view_type()
                    self._menu_pressed(selected.get_selection().get_value(), rom_list)
                    # Regenerate as game config menu might've changed something
                    original_length = len(rom_list)
                    rom_list = self._get_rom_list()
                    new_length = len(rom_list)
                    if(Theme.get_game_selection_view_type() != prev_view or original_length != new_length):
                        view = self.create_view(page_name,rom_list,selected)
                elif(ControllerInput.B == selected.get_input() and (not self.support_only_game_launching)):
                    
                    #What is happening on muOS where this is becoming None?
                    if(selected is not None and selected.get_selection() is not None and selected.get_selection().get_value() is not None):
                        PyUiState.set_last_game_selection(
                            page_name,
                            selected.get_selection().get_value().rom_file_path,
                            getattr(self, 'subfolder', '') or '',
                            folder=folder
                        )

                    return ControllerInput.B
                elif(ControllerInput.SELECT == selected.get_input() and not self.support_only_game_launching):
                    self.popup_menu.toggle_view()
                    view = self.create_view(page_name,rom_list,selected)
                elif(Theme.skip_main_menu() and ControllerInput.L1 == selected.get_input()):
                    PyUiState.set_last_game_selection(
                        page_name,
                        selected.get_selection().get_value().rom_file_path,
                        getattr(self, 'subfolder', '') or '',
                        folder=folder
                    )
                    return ControllerInput.L1
                elif(Theme.skip_main_menu() and ControllerInput.R1 == selected.get_input()):
                    PyUiState.set_last_game_selection(
                        page_name,
                        selected.get_selection().get_value().rom_file_path,
                        getattr(self, 'subfolder', '') or '',
                        folder=folder
                    )
                    return ControllerInput.R1

        Display.restore_bg()
        
    def run_game(self, game_path):
        PyUiLogger.get_logger().info("run_game(" + game_path.rom_file_path +")")
        #recents is handled one level up to account for launched_via_special_case

        game_thread: subprocess.Popen = Device.get_device().run_game(game_path)
        if (game_thread is not None):
            self.in_game_menu_listener.game_launched(
                game_thread, game_path)
            Controller.clear_input_queue()

        Display.reinitialize()
        PyUiLogger.get_logger().info("Finished run_game(" + game_path.rom_file_path +")")


    def launched_via_special_case(self, rom_info : RomInfo):
        subfolder_launch_file = rom_info.game_system.game_system_config.subfolder_launch_file()
        subfolder_launch_file_extension = rom_info.game_system.game_system_config.subfolder_launch_file_extension()

        folder = rom_info.rom_file_path
        if not os.path.isdir(folder):
            return False

        launch_file = None
        if subfolder_launch_file:
            launch_file = os.path.join(folder, subfolder_launch_file)
        elif subfolder_launch_file_extension:
            launch_file = os.path.join(
                folder,
                os.path.basename(folder) + subfolder_launch_file_extension
            )

        if launch_file is not None and os.path.isfile(launch_file):
            RecentsManager.add_game(rom_info)
            self.run_game(RomInfo(rom_info.game_system, launch_file))
            return True
        return False
