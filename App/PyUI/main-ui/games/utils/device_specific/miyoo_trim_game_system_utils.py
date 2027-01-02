

import os
from devices.device import Device
from devices.miyoo.user_config import UserConfig
from games.game_system_utils import GameSystemUtils
from games.utils.game_system import GameSystem 
from games.utils.rom_utils import RomUtils
from menus.games.file_based_game_system_config import FileBasedGameSystemConfig
from menus.games.utils.rom_file_name_utils import RomFileNameUtils
from menus.games.utils.rom_info import RomInfo
from utils.cached_exists import CachedExists
from utils.logger import PyUiLogger
from utils.py_ui_config import PyUiConfig

class MiyooTrimGameSystemUtils(GameSystemUtils):
    CORE_TO_FOLDER_LOOKUP = {
        "2048": ["2048"],
        "81": ["EightyOne"],
        "a5200": ["a5200"],
        "arq_avr": ["arqAVR"],
        "arq_atr": ["arqATR"],
        "arq_cmdr": ["arqCMDR"],
        "arq_clsc": ["arqCLSC"],
        "arq_dos": ["arqDOS"],
        "arq_gba": ["arqGBA"],
        "arq_gen": ["arqGEN"],
        "arq_jag": ["arqJAG"],
        "arq_m68k": ["arqM68K"],
        "arq_mos": ["arqMOS"],
        "arq_msx": ["arqMSX"],
        "arq_n64": ["arqN64"],
        "arq_nds": ["arqNDS"],
        "arq_neo": ["arqNEO"],
        "arq_nes_arcade": ["arqNES Arcade"],
        "arq_nes": ["arqNES"],
        "arq_pce": ["arqPCE"],
        "arq_pckt": ["arqPCKT"],
        "arq_psx": ["arqPSX"],
        "arq_sat": ["arqSAT"],
        "arq_snes": ["arqSNES"],
        "arq_vb": ["arqVB"],
        "arq_z80": ["arqZ80"],
        "ardens": ["Ardens"],
        "arduous": ["arduous"],
        "armgba": ["armGBA"],
        "armn64": ["armN64"],
        "armnes": ["armNES"],
        "armsnes": ["armSNES"],
        "atari800": ["Atari800"],
        "azahar": ["Azahar"],
        "bk": ["bk"],
        "bluemsx": ["blueMSX"],
        "cap32": ["cap32"],
        "chailove": ["ChaiLove"],
        "chimerasnes": ["ChimeraSNES"],
        "crocods": ["crocods"],
        "daphne": ["Daphne"],
        "dosbox_pure": ["DOSBox-pure"],
        "duckstation": ["DuckStation"],
        "easyrpg": ["EasyRPG Player"],
        "ecwolf": ["ecwolf"],
        "fake08": ["FAKE-08","fake-08"],
        "fbalpha2012": ["FB Alpha 2012"],
        "fbneo": ["FinalBurn Neo"],
        "fceumm": ["FCEUmm"],
        "flycast": ["Flycast"],
        "flycast2021": ["Flycast"],
        "flycast2024": ["Flycast"],
        "Flycast-libretro": ["Flycast"],
        "Flycast2021-libretro": ["Flycast"],
        "Flycast2024-libretro": ["Flycast"],
        "fmsx": ["fMSX"],
        "freechaf": ["FreeChaF"],
        "freeintv": ["FreeIntv"],
        "freej2me_plus": ["FreeJ2ME-Plus"],
        "frodo": ["Frodo"],
        "fuse": ["Fuse"],
        "gambatte": ["Gambatte"],
        "gametank": ["GameTank"],
        "gearboy": ["Gearboy"],
        "gearcoleco": ["Gearcoleco"],
        "gearsystem": ["Gearsystem"],
        "genesis_plus_gx": ["Genesis Plus GX"],
        "gme": ["Game Music Emulator"],
        "gpsp": ["gpSP"],
        "gw": ["Game & Watch"],
        "handy": ["Handy"],
        "hatari": ["Hatari"],
        "km_duckswanstation_xtreme_amped": ["SwanStation"],
        "km_flycast_xtreme": ["Flycast"],
        "km_ludicrousn64_2k22_xtreme_amped": ["LudicrousN64 2K22 Xtreme Amped"],
        "km_parallel_n64_xtreme_amped_turbo": ["ParaLLEl N64 Xtreme Amped"],
        "km_vjag_xtreme_amped": ["VJag Xtreme Amped"],
        "gamate": ["Gamate"],
        "gloopy": ["Gloopy"],
        "lowresnx": ["LowRes NX"],
        "lutro": ["lutro"],
        "mame2003_plus": ["MAME 2003-Plus"],
        "mame2003_xtreme": ["mame2003_xtreme"],
        "mednafen_lynx": ["Beetle Lynx"],
        "mednafen_ngp": ["Beetle NeoPop"],
        "mednafen_pce_fast": ["Beetle PCE Fast"],
        "mednafen_pce": ["Beetle PCE"],
        "mednafen_pcfx": ["Beetle PC-FX"],
        "mednafen_supafaust": ["Beetle Supafaust", "Supafaust"],
        "mednafen_supergrafx": ["Beetle SuperGrafx"],
        "mednafen_vb": ["Beetle VB"],
        "mednafen_wswan": ["Beetle WonderSwan"],
        "mgba": ["mGBA"],
        "mkxp-z": ["mkxp-z"],
        "mu": ["Mu"],
        "mupen64plus": ["Mupen64Plus GLES2"],
        "mupen64plus_next": ["Mupen64Plus-Next"],
        "neocd": ["NeoCD"],
        "nestopia": ["Nestopia"],
        "np2kai": ["Neko Project II kai"],
        "numero": ["Numero"],
        "o2em": ["O2EM"],
        "opera": ["Opera"],
        "parallel_n64": ["ParaLLEl N64"],
        "pcsx_rearmed": ["PCSX-ReARMed"],
        "picodrive": ["PicoDrive"],
        "pokedaisy_gba": ["PokeDaisy"],
        "pokedaisy_gbc": ["PokeDaisy"],
        "pokedaisy_ds": ["PokeDaisy DS"],
        "pokemini": ["PokeMini"],
        "potator": ["Potator"],
        "ppsspp": ["PPSSPP"],
        "prboom": ["PrBoom"],
        "prosystem": ["ProSystem"],
        "puae2021": ["PUAE 2021"],
        "puzzlescript": ["PuzzleScript"],
        "px68k": ["PX68K"],
        "quasi88": ["QUASI88"],
        "quicknes": ["QuickNES"],
        "race": ["RACE"],
        "reminiscence": ["REminiscence"],
        "retro8": ["retro-8 (alpha)"],
        "sameduck": ["SameDuck"],
        "scummvm": ["ScummVM"],
        "snes9x2002": ["Snes9x 2002"],
        "snes9x2005": ["Snes9x 2005"],
        "snes9x2005_plus": ["Snes9x 2005 Plus"],
        "snes9x2010": ["Snes9x 2010"],
        "snes9x": ["Snes9x"],
        "squirreljme": ["SquirrelJME"],
        "stella2014": ["Stella 2014"],
        "stella2023": ["Stella 2023"],
        "superwhizkid": ["superwhizkid"],
        "swanstation": ["SwanStation"],
        "tgbdual": ["TGB Dual"],
        "theodore": ["theodore"],
        "tic80": ["TIC-80"],
        "tetracheilostoma": ["Tetracheilostoma"],
        "thumbulator": ["Thumbulator"],
        "tyrquake": ["TyrQuake"],
        "uae4arm": ["uae4arm"],
        "uw8": ["uw8"],
        "uzem": ["Uzem"],
        "vecx": ["VecX"],
        "vemulator": ["VeMUlator"],
        "vice_x64": ["VICE x64"],
        "vice_xvic": ["VICE xvic", "VICE x64"],
        "virtualjaguar": ["Virtual Jaguar"],
        "x1": ["x1"],
        "librexroar": ["LibReXRoar"],
        "yabadabadoo": ["Yabadabadoo"],
        "yabasanshiro": ["YabaSanshiro"],
        "yabasanshiro_libretro": ["YabaSanshiro"]
    }

    def __init__(self, roms_paths, emu_path):
        """roms_paths: the folders of ROM system folders, main one first; emu_path: the folder
        of emulator (system) folders. The Device supplies both."""
        self.roms_paths = list(roms_paths)
        self.emu_path = emu_path
        self.rom_utils = RomUtils(self.roms_paths[0])

    def get_game_system_by_name(self, system_name) -> GameSystem:
        game_system_config = FileBasedGameSystemConfig(system_name, os.path.join(self.emu_path, system_name))

        if(game_system_config is not None):
            display_name = game_system_config.get_label()
            return GameSystem(self.build_paths_array(system_name, game_system_config),display_name, game_system_config)

        PyUiLogger.get_logger().error(f"Unable to load game system for {system_name}")
        return None

    def build_paths_array(self, system_name, game_system_config):
        alternative_folder_names = game_system_config.get_alternative_folder_names() or []
        folder_names = [system_name] + list(alternative_folder_names)

        paths = []
        for base_path in self.roms_paths:
            for folder in folder_names:
                for match in CachedExists.matches_ignore_case(base_path, folder):
                    full_path = os.path.join(base_path, match)
                    if full_path not in paths:
                        paths.append(full_path)

        return paths
    
    def get_active_systems(self) -> list[GameSystem]:
        active_systems : list[GameSystem]= []
        
        # Step 1: Get list of folders in self.emu_path
        try:
            folders = [name for name in os.listdir(self.emu_path)
                    if os.path.isdir(os.path.join(self.emu_path, name))]
        except FileNotFoundError:
            return []  # or handle the error as needed
        
        # Step 2–3: Check if the system is active
        for folder in folders:
            game_system = self.get_active_system(folder)
            if(game_system is not None):
                active_systems.append(game_system)

        # Step 4: Sort the list alphabetically
        if("Alphabetical" == UserConfig.game_system_sort_mode()):        
            active_systems.sort(key=lambda system: system.display_name)
        elif("SortOrderKey" == UserConfig.game_system_sort_mode()):
            active_systems.sort(key=lambda system: system.sort_order)
        elif("Custom" == UserConfig.game_system_sort_mode()):
            # Get priorities (1 = highest priority, 3 = lowest)
            type_priority = UserConfig.game_system_sort_type_priority()
            brand_priority = UserConfig.game_system_sort_brand_priority()
            year_priority = UserConfig.game_system_sort_year_priority()
            name_priority = UserConfig.game_system_sort_name_priority()

            # Create a mapping from priority to the field accessor
            priority_order = {
                type_priority: lambda s: s.type,
                brand_priority: lambda s: s.brand,
                year_priority: lambda s: s.release_year,
                name_priority: lambda s: s.display_name,
            }

            # Sort using a tuple key ordered by priority, then display_name
            active_systems.sort(
                key=lambda s: (
                    priority_order[1](s),
                    priority_order[2](s),
                    priority_order[3](s),
                    priority_order[4](s),
                )
            )

        # Step 5: Return the list
        return active_systems
 
    def get_active_system(self, system_name) -> GameSystem | None:
        try:
            game_system_config = FileBasedGameSystemConfig(system_name, os.path.join(self.emu_path, system_name))
        except Exception:
            return None  # no config.json, or a broken one

        show_all = UserConfig.show_all_game_systems()
        if(not (self.contains_needed_files(game_system_config) or show_all)):
            return None
        if(not Device.supports_device(game_system_config.get_devices())):
            return None
        folder_paths = self.build_paths_array(system_name, game_system_config)
        if(len(folder_paths) == 0):
            return None
        game_system = GameSystem(folder_paths, game_system_config.get_label(), game_system_config)
        return game_system if show_all or self.rom_utils.has_roms(game_system) else None

    def contains_needed_files(self, game_system_config):
        required_files_groups = game_system_config.required_files_groups()

        # If there are no required files, we consider it valid
        if not required_files_groups:
            return True

        for group in required_files_groups:
            # Ensure at least one file in the group exists
            if not any(os.path.exists(file_path) for file_path in group):
                # Log which group is missing
                missing_files = ", ".join(group)
                PyUiLogger.get_logger().warning(
                    f"{game_system_config.system_name} is missing required files: none of these exist [{missing_files}]"
                )
                return False  # This group failed
        
        return True  # All groups passed
    
    def check_for_image_with_core(self, core, saves_root, base_names):
        for base_name in base_names:
            state_png = os.path.join(saves_root, core, base_name + ".state.auto.png")
            if os.path.exists(state_png):
                return state_png
        return None

    def get_save_state_image(self, rom_info: RomInfo):
        # Get the base filename without extension
        # Normalize and split the path into components
        parts = os.path.normpath(rom_info.rom_file_path).split(os.sep)
        try:
            roms_index = next(i for i, part in enumerate(parts) if part.lower() == "roms")
        except StopIteration:
            PyUiLogger.get_logger().info(f"Roms not found in {rom_info.rom_file_path}")
            return None  # "Roms" not in path or nothing after "Roms"

        saves_root = os.sep.join(parts[:roms_index]) + os.sep + "Saves" + os.sep + "states"
        # RetroArch and the game switcher drop only the last extension: "cart.p8.png" saves as "cart.p8"
        base_names = list(dict.fromkeys([
            os.path.splitext(os.path.basename(rom_info.rom_file_path))[0],
            RomFileNameUtils.get_rom_name_without_extensions(rom_info.game_system, rom_info.rom_file_path),
        ]))

        core_selection_in_config = Device.get_device().get_core_for_game(rom_info.game_system.game_system_config, os.path.basename(rom_info.rom_file_path))
       
        found = []
        for core in self.CORE_TO_FOLDER_LOOKUP.get(core_selection_in_config) or []:
            for core_to_try in Device.get_device().get_core_name_overrides(core):
                state_png = self.check_for_image_with_core(core_to_try, saves_root, base_names)
                if(state_png is not None):
                    found.append(state_png)
        # A card shared between devices can hold both a -64 and a -32 folder
        if found:
            return max(found, key=os.path.getmtime)

        # This is SPRUCE specific but shouldn't add much slowdown / create issues as a fallback
        return self.check_for_image_with_core(".gameswitcher", saves_root, base_names)
