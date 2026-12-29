

from games.utils.game_system import GameSystem
from menus.games.utils.rom_file_name_utils import RomFileNameUtils
from utils.field_equality import FieldEquality


class RomInfo(FieldEquality):
    __slots__ = _FIELDS = ("game_system", "rom_file_path", "is_collection", "display_name")
    
    game_system: "GameSystem"
    rom_file_path: str
    is_collection: bool
    display_name: str

    def __init__(self, game_system: "GameSystem", rom_file_path: str, display_name=None, is_collection=False):
        self.game_system = game_system
        self.rom_file_path = rom_file_path
        self.display_name = display_name or RomFileNameUtils.get_rom_name_without_extensions(game_system, rom_file_path)
        self.is_collection = is_collection