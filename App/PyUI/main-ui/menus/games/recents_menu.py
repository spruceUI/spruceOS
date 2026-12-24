
import re
import sys
from devices.device import Device
from menus.games.roms_menu_common import RomsMenuCommon
from menus.games.utils.recents_manager import RecentsManager
from menus.games.utils.rom_info import RomInfo
from menus.games.utils.rom_select_options_builder import RomSelectOptionsBuilder
from utils.consts import Consts
from views.grid_or_list_entry import GridOrListEntry
from typing import List

from views.rom_grid_or_list_entry import RomGridOrListEntry

class RecentsMenu(RomsMenuCommon):
    def __init__(self):
        super().__init__()

    def get_description(self, rom_info: RomInfo) -> str:
        return rom_info.game_system.display_name

    def get_amount_of_recents_to_allow(self):
        return sys.maxsize
    
    def get_rom_list(self) -> List[RomInfo]:
        return RecentsManager.get_recents()
    
    def _get_rom_list(self) -> list[GridOrListEntry]:
        rom_list = []
        recents : list[RomInfo] = self.get_rom_list()[:self.get_amount_of_recents_to_allow()]
        builder = RomSelectOptionsBuilder.get_instance()
        get_image_path_fn = builder.get_image_path

        for rom_info in recents:
            # gamelist.xml wins over the name stored when the game was played;
            # see FavoritesMenu for why the stored one goes stale.
            game_entry = builder.get_game_entry(rom_info)
            display_name = builder.resolve_display_name(rom_info, game_entry)
            system = self._extract_game_system(rom_info.rom_file_path)

            system_display_name = rom_info.game_system.display_name or system

            # Remove any trailing old or friendly "(System)" groups before adding
            # the canonical display name. This also avoids duplicates in recents
            # created before this change.
            suffix_names = [name for name in (system, system_display_name) if name]
            if suffix_names:
                suffix_pattern = "|".join(re.escape(name) for name in suffix_names)
                display_name = re.sub(
                    rf"(?:\s*\((?:{suffix_pattern})\))+$",
                    "",
                    display_name,
                )
            
            rom_list.append(
                RomGridOrListEntry(
                        display_name=f"{display_name} ({system_display_name})",
                        folder_name="Recents",
                        game_system=rom_info.game_system,
                        rom_file_path=rom_info.rom_file_path,
                        game_entry=game_entry,
                        prefer_savestate_screenshot=self.prefer_savestate_screenshot(),
                        get_image_path_fn=get_image_path_fn,
                        get_favorite_icon=None
                )

            )
        return rom_list

    def run_rom_selection(self) :
        return self._run_rom_selection("Recents")


    def prefer_savestate_screenshot(self):
        return Device.get_device().get_system_config().use_savestate_screenshots(Consts.RECENTS)
