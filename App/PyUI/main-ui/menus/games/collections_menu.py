
import os
from devices.device import Device
from menus.games.roms_menu_common import RomsMenuCommon
from menus.games.utils.collections_manager import CollectionsManager
from menus.games.utils.rom_info import RomInfo
from menus.games.utils.rom_select_options_builder import RomSelectOptionsBuilder
from themes.theme import Theme
from utils.consts import Consts
from utils.logger import PyUiLogger
from utils.py_ui_state import PyUiState
from views.grid_or_list_entry import GridOrListEntry


class CollectionsMenu(RomsMenuCommon):
    def __init__(self, current_collection = None):
        super().__init__()
        self.current_collection = current_collection
        #PyUiLogger.get_logger().info("CollectionsMenu.init(" + str(self.current_collection) +")")

    def _get_rom_list(self) -> list[GridOrListEntry]:
        #PyUiLogger.get_logger().info("_get_rom_list self.current_collection = " + str(self.current_collection) +")")
        if(self.current_collection is None):
            rom_list = []
            collections = CollectionsManager.get_collection_names()
            collections_path = Device.get_device().get_collections_path()
            theme_name = os.path.basename(os.path.normpath(Theme.get_theme_path()))
            theme_imgs_dir = os.path.join(collections_path,theme_name,"Imgs")
            if not os.path.isdir(theme_imgs_dir):
                theme_imgs_dir = None
            for collection in collections:
                # Should not use muos game system config to get around this but it works for now
                rom_info = RomSelectOptionsBuilder.get_instance().build_fake_game_system(collection, collection, is_collection=True)
                # Get the base filename without extension
                img_path = os.path.join(collections_path,"Imgs",collection+".png")
                if theme_imgs_dir:
                    theme_img_path = os.path.join(theme_imgs_dir,collection+".png")
                    if os.path.isfile(theme_img_path):
                        img_path = theme_img_path

                rom_list.append(
                    GridOrListEntry(
                        primary_text=collection,
                        image_path=img_path,
                        image_path_selected=img_path,
                        description=None, 
                        icon=None,
                        value=rom_info)
                )
            return rom_list
        else:
            return self.build_rom_selection_for_collection(self.current_collection)

    def run_rom_selection(self) :
        if(self.current_collection is not None):
            return self._run_rom_selection_for_rom_list(
                self.current_collection,
                self.build_rom_selection_for_collection(self.current_collection))
        return self._run_rom_selection("Collections", verify_system=False)

    #def _run_subfolder_menu(self, rom_info : RomInfo) -> list[GridOrListEntry]:
    #    if(self.current_collection is None):
    #        rom_list = CollectionsManager.get_games_in_collection(rom_info.rom_file_path)
    #        return CollectionsMenu(rom_info.rom_file_path)._run_rom_selection_for_rom_list(rom_info.rom_file_path, rom_list)
    #    else:
    #s        return None

    def _menu_pressed(self, selection, rom_list):
        if(selection.is_collection):
            pass        
        else:
            super()._menu_pressed(selection,rom_list)

    def _check_for_last_subfolder_existance(self, page_name, folder, last_subfolder, rom_list):
        if(last_subfolder == ''):
            return None
        elif(getattr(self, 'subfolder', '') == last_subfolder):
            return None
        else:
            collections = CollectionsManager.get_collection_names()
            for collection in collections:
                PyUiLogger.get_logger().info(f"collection: {collection}")
                if collection == last_subfolder:
                    self._load_collection_menu(RomInfo(None, collection, is_collection=True))
                    # Backed out of the reopened collection, so highlight it
                    PyUiState.set_last_game_selection(
                        page_name,
                        collection,
                        getattr(self, 'subfolder', '') or '',
                        folder=folder
                    )
            return None
        
    def prefer_savestate_screenshot(self):
        return Device.get_device().get_system_config().use_savestate_screenshots(Consts.COLLECTIONS)
