from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
import os
from pathlib import Path
import subprocess
import time
from typing import List, Optional
from urllib.parse import quote

from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from games.utils.box_art_resizer import BoxArtResizer
from menus.games.utils.rom_file_name_utils import RomFileNameUtils
from menus.language.language import Language
from utils.scrapers.screenscraper import ScreenScraper, ScreenScraperError
from utils.scrapers.name_matcher import GameNameMatcher
from utils.scrapers.ss_systems import SsSystems
from utils.cached_exists import CachedExists
from utils.idle_shutdown import PausesIdleShutdown
from utils.logger import PyUiLogger
from utils.progress_renderer import (
    ProgressReading,
    LoadingScreen,
    ProgressStyle,
    Progress,
)


class BoxArtScraper:
    """
    Box art scraper with fuzzy matching algorithm.

    Improvements from Rust implementation:
    - Levenshtein edit distance for better fuzzy matching
    - Enhanced token matching (exact, substring with min length, fuzzy)
    - Expanded abbreviation support (13 entries)
    - Bracket and parenthesis removal in normalization
    - Improved weighted similarity algorithm with better penalties
    - Exact match fast path for performance
    - Higher threshold (0.4) to reduce false matches
    - Roman numeral conversion includes "1" → "i"
    """

    # Cross-system fallbacks: try the other system's game list AND Libretro repo
    CROSS_SYSTEM_FALLBACKS = {
        "FC": ["FDS"],
        "FDS": ["FC"],
        "GB": ["GBC"],
        "GBC": ["GB"],
        "PCE": ["PCECD"],
        "PCECD": ["PCE"],
        "MD": ["SEGACD", "THIRTYTWOX"],
        "NDS": ["NDSI"],
        "NDSI": ["NDS"],
        "NGP": ["NGPC"],
        "NGPC": ["NGP"],
        "SEGACD": ["MD"],
        "SATELLAVIEW": ["SFC"],
        "SFC": ["SATELLAVIEW", "SUFAMI"],
        "THIRTYTWOX": ["MD"],
        "ODYSSEY": ["VIDEOPAC"],
        "VIDEOPAC": ["ODYSSEY"],
        "WS": ["WSC"],
        "WSC": ["WS"]
    }
    """
    Python version of the box art scraper script, converted into a class.
    Matches original shell behavior but without watchdog logic.
    """

    def __init__(self):
        self.roms_dir = Device.get_device().get_roms_dir()
        script_dir = Path(__file__).resolve().parent.parent.parent.parent
        self.db_dir = os.path.join(script_dir,"boxartdb")
        PyUiLogger.get_logger().info(f"BoxArtScraper: Using boxart db directory at {self.db_dir}")
        self.game_system_utils = Device.get_device().get_game_system_utils()
        self.preferred_region = Device.get_device().get_system_config().get_preferred_region()
        self.name_matcher = GameNameMatcher(self.preferred_region)
        # sys_name -> (image names without ".png", {name: token_set}, {name: image file name})
        self._cache = {}
        self._arcade_xml_cache = None  # Single global dict: rom_name -> display_name for all arcade systems
        self._folder_to_system = None  # Lazy map: on-disk ROM folder name -> canonical system name
        self.cancelled = False
        self.screenscraper = ScreenScraper()
        self._stop_reported = False
    # ==========================================================
    # Helper Methods
    # ==========================================================

    def _ping(self, host: str, count: int = 2, timeout: int = 2) -> bool:
        """Ping a host to check connectivity."""
        result = subprocess.call(
            ["ping", "-c", str(count), "-W", str(timeout), host],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return result == 0

    def log_and_display_message(self, msg: str):
        PyUiLogger.get_logger().info(msg)
        Display.display_message(msg)

    def _emit_boxart_scrape_progress(self, count, total, found=None):
        """One decision point for both scrape loops' progress messages."""
        themed = Progress.get_renderer().is_themed_loading_screen(LoadingScreen.BOXART_SCRAPE)
        kind, payload = self.boxart_scrape_update(count, total, themed, found)
        Progress.get_renderer().emit_progress(kind, payload, self.log_and_display_message)

    def is_wifi_connected(self) -> bool:
        """Check network connectivity by pinging Cloudflare."""
        if self._ping("1.1.1.1", count=3, timeout=2):
            PyUiLogger.get_logger().info("Cloudflare ping successful; device is online.")
            return True
        else:
            self.log_and_display_message(Language.label("cloudflareOfflineAborting", "Cloudflare ping failed; device is offline. Aborting."))
            return False

    def get_ra_alias(self, system: str) -> str:
        """Return Libretro alias name for system."""
        mapping = {
            "AMIGA": "Commodore - Amiga",
            "ARCADE": "MAME",
            "ARDUBOY": "Arduboy Inc - Arduboy",
            "ATARI": "Atari - 2600",
            "ATARIST": "Atari - ST",
            "ATOMISWAVE": "Atomiswave",
            "CHAI": "ChaiLove",
            "COLECO": "Coleco - ColecoVision",
            "COMMODORE": "Commodore - 64",
            "CPC": "Amstrad - CPC",
            "CPS1": "FBNeo - Arcade Games",
            "CPS2": "FBNeo - Arcade Games",
            "CPS3": "FBNeo - Arcade Games",
            "DC": "Sega - Dreamcast",
            "DOOM": "DOOM",
            "DOS": "DOS",
            "EASYRPG": "RPG Maker",
            "EIGHTHUNDRED": "Atari - 8-bit",
            "FAIRCHILD": "Fairchild - Channel F",
            "FBNEO": "FBNeo - Arcade Games",
            "FC": "Nintendo - Nintendo Entertainment System",
            "FDS": "Nintendo - Family Computer Disk System",
            "FIFTYTWOHUNDRED": "Atari - 5200",
            "GB": "Nintendo - Game Boy",
            "GBA": "Nintendo - Game Boy Advance",
            "GBC": "Nintendo - Game Boy Color",
            "GG": "Sega - Game Gear",
            "GW": "Handheld Electronic Game",
            "INTELLIVISION": "Mattel - Intellivision",
            "JAGUAR": "Atari - Jaguar",
            "LOOPY": "Casio - Loopy",
            "LYNX": "Atari - Lynx",
            "MAME2003PLUS": "MAME",
            "MD": "Sega - Mega Drive - Genesis",
            "MS": "Sega - Master System - Mark III",
            "MSU1": "Nintendo - Super Nintendo Entertainment System",
            "MSUMD": "Sega - Mega Drive - Genesis",
            "MSX": "Microsoft - MSX",
            "N64": "Nintendo - Nintendo 64",
            "NAOMI": "Sega - Naomi",
            "NDS": "Nintendo - Nintendo DS",
            "NDSI": "Nintendo - Nintendo DSi",
            "NEOCD": "SNK - Neo Geo CD",
            "NEOGEO": "SNK - Neo Geo",
            "NGP": "SNK - Neo Geo Pocket",
            "NGPC": "SNK - Neo Geo Pocket Color",
            "ODYSSEY": "Magnavox - Odyssey2",
            "PC98": "NEC - PC-98",
            "PCE": "NEC - PC Engine - TurboGrafx 16",
            "PCECD": "NEC - PC Engine CD - TurboGrafx-CD",
            "PCFX": "NEC - PC-FX",
            "POKE": "Nintendo - Pokemon Mini",
            "PS": "Sony - PlayStation",
            "PSP": "Sony - PlayStation Portable",
            "QUAKE": "Quake",
            "SATELLAVIEW": "Nintendo - Satellaview",
            "SATURN": "Sega - Saturn",
            "SCUMMVM": "ScummVM",
            "SEGACD": "Sega - Mega-CD - Sega CD",
            "SEGASGONE": "Sega - SG-1000",
            "SEVENTYEIGHTHUNDRED": "Atari - 7800",
            "SFC": "Nintendo - Super Nintendo Entertainment System",
            "SGB": "Nintendo - Game Boy",
            "SGFX": "NEC - PC Engine SuperGrafx",
            "SUFAMI": "Nintendo - Sufami Turbo",
            "SUPERVISION": "Watara - Supervision",
            "THIRTYTWOX": "Sega - 32X",
            "TIC": "TIC-80",
            "VB": "Nintendo - Virtual Boy",
            "VECTREX": "GCE - Vectrex",
            "VIC20": "Commodore - VIC-20",
            "VIDEOPAC": "Philips - Videopac+",
            "WOLF": "Wolfenstein 3D",
            "WS": "Bandai - WonderSwan",
            "WSC": "Bandai - WonderSwan Color",
            "X68000": "Sharp - X68000",
            "ZXS": "Sinclair - ZX Spectrum",
        }
        return mapping.get(system.upper(), "")

    def _resolve_canonical_system_name(self, folder_name: str) -> str:
        """Map an on-disk ROM folder name (which may be an alternativeFolderName)
        to its canonical system name. All alias/extension/list lookups are keyed
        by the canonical name, so alternative folders must be resolved first.
        Falls back to the folder name itself if no active system claims it."""
        if self._folder_to_system is None:
            self._folder_to_system = {}
            for system in self.game_system_utils.get_active_systems():
                for path in system.folder_paths:
                    self._folder_to_system[os.path.basename(path)] = system.system_name
        return self._folder_to_system.get(folder_name, folder_name)

    def _get_supported_extensions(self, sys_name: str) -> list[str]:
        """Get extensions from Emu config.json."""
        game_system = self.game_system_utils.get_game_system_by_name(sys_name)
        if(game_system is None):
            return []
        else:
            return game_system.game_system_config.get_extlist()

    def _get_image_name(self, sys_name: str, rom_file: str) -> str:
        """The name the menus look for the ROM's box art under (Celeste.p8.png shows Celeste.png)."""
        return RomFileNameUtils.get_rom_name_without_extensions(
            self.game_system_utils.get_game_system_by_name(sys_name), rom_file)

    def _find_game_list_file(self, sys_name: str) -> Optional[str]:
        """
        Find the game list file for a system.
        If the system's file doesn't exist, look for another system with the same LibRetro alias.
        """
        # First try the direct file
        image_list_file = os.path.join(self.db_dir, f"{sys_name}_games.txt")
        if os.path.exists(image_list_file):
            return image_list_file

        # Explicit fallback mappings for systems that should share lists
        fallback_mapping = {
            "CPS1": "ARCADE",         # CPS1 uses ARCADE list (shared MAME repo)
            "CPS2": "ARCADE",         # CPS2 uses ARCADE list (shared MAME repo)
            "CPS3": "ARCADE",         # CPS3 uses ARCADE list (shared MAME repo)
            "MAME2003PLUS": "ARCADE", # MAME2003PLUS uses ARCADE list (shared MAME repo)
            "MSU1": "SFC",            # MSU1 uses SFC list (shared SNES repo)
            "EIGHTHUNDRED": "ATARI",  # Atari 800 uses main Atari list
        }

        if sys_name in fallback_mapping:
            fallback_sys = fallback_mapping[sys_name]
            fallback_file = os.path.join(self.db_dir, f"{fallback_sys}_games.txt")
            if os.path.exists(fallback_file):
                PyUiLogger.get_logger().info(f"BoxartScraper: Using {fallback_sys}_games.txt for {sys_name}")
                return fallback_file

        return None

    def _is_arcade_system(self, sys_name: str) -> bool:
        """Check if system is an arcade-type system that uses XML for name mapping."""
        arcade_systems = {"ARCADE", "CPS1", "CPS2", "CPS3", "FBNEO", "MAME2003PLUS", "NEOGEO"}
        return sys_name.upper() in arcade_systems or self._is_disc_arcade_system(sys_name)

    def _is_disc_arcade_system(self, sys_name: str) -> bool:
        """Arcade systems whose ROMs may also be full-title disc images, so a name
        missing from the XML falls back to filename matching instead of being skipped."""
        return sys_name.upper() in {"ATOMISWAVE", "NAOMI"}

    def _parse_arcade_xml(self) -> dict:
        """
        Parse central MAME XML to get ROM name -> Display name mapping.
        Loads once and caches for all arcade systems.
        Returns empty dict if XML not found or parsing fails.
        """
        # Check if already loaded
        if self._arcade_xml_cache is not None:
            return self._arcade_xml_cache

        # Path to central MAME XML
        xml_path = os.path.join(self.db_dir, "mame_names.xml")

        if not os.path.exists(xml_path):
            PyUiLogger.get_logger().warning(f"BoxartScraper: MAME XML not found at {xml_path}, falling back to ROM filename matching")
            self._arcade_xml_cache = {}
            return {}

        # Parse XML
        try:
            # Deferred: off the startup path.
            import xml.etree.ElementTree as ET
            tree = ET.parse(xml_path)
            root = tree.getroot()

            mapping = {}
            for game in root.findall('game'):
                path_elem = game.find('path')
                name_elem = game.find('name')

                if path_elem is not None and name_elem is not None:
                    path_text = path_elem.text
                    name_text = name_elem.text

                    if path_text and name_text:
                        # Strip ./ prefix and .zip extension
                        rom_name = path_text.replace('./', '').replace('.zip', '')
                        mapping[rom_name] = name_text

            PyUiLogger.get_logger().info(f"BoxartScraper: Loaded {len(mapping)} MAME ROM mappings from central XML")
            self._arcade_xml_cache = mapping
            return mapping

        except Exception as e:
            PyUiLogger.get_logger().warning(f"BoxartScraper: Failed to parse MAME XML: {e}")
            self._arcade_xml_cache = {}
            return {}

    def find_image_name(self, sys_name: str, rom_file_name: str) -> Optional[str]:
        """Match ROM to image name based on db/<system>_games.txt."""
        image_list_file = self._find_game_list_file(sys_name)
        if not image_list_file:
            PyUiLogger.get_logger().warning(f"BoxartScraper: Image list file not found for {sys_name}.")
            return None

        rom_without_ext = rom_file_name

        # For arcade systems, use central MAME XML to get display name
        # If not found, skip this ROM entirely (don't attempt fallback matching)
        search_name = rom_without_ext
        if self._is_arcade_system(sys_name):
            xml_mapping = self._parse_arcade_xml()
            if rom_without_ext in xml_mapping:
                search_name = xml_mapping[rom_without_ext]
                PyUiLogger.get_logger().debug(f"BoxartScraper: MAME lookup: {rom_without_ext} -> {search_name}")
            elif not self._is_disc_arcade_system(sys_name):
                PyUiLogger.get_logger().debug(f"BoxartScraper: MAME lookup: {rom_without_ext} not found in database, skipping")
                return None  # Skip ROMs not in MAME database

        with open(image_list_file, "r", encoding="utf-8", errors="ignore") as f:
            image_list = f.read().splitlines()

        return self.find_image_from_list(sys_name, search_name, image_list)

    def get_image_list_for_system(self, sys_name: str) -> List[str]:
        """Match ROM to image name based on db/<system>_games.txt."""
        image_list_file = self._find_game_list_file(sys_name)
        if not image_list_file:
            self.log_and_display_message(
                Language.label("imageListNotFound", "Image list file not found for {system}.").replace("{system}", sys_name)
            )
            time.sleep(2)
            return None

        with open(image_list_file, "r", encoding="utf-8", errors="ignore") as f:
            image_list = f.read().splitlines()

        return image_list
    

    def find_image_from_list(
        self,
        sys_name: str,
        rom_without_ext: str,
        image_list: List[str],
    ) -> Optional[str]:
        """Find the best matching image using the shared game-name matcher."""
        if sys_name not in self._cache:
            files = {}
            for image in image_list:
                files.setdefault(image.replace(".png", ""), image)  # the first file wins
            tokens = {
                name: self.name_matcher.tokenize(self.name_matcher.normalize_name(name))
                for name in files
            }
            self._cache[sys_name] = (list(files), tokens, files)
        names, tokens, files = self._cache[sys_name]
        best = self.name_matcher.find_best_match(rom_without_ext, names, tokens)
        return files[best] if best is not None else None

    # ==========================================================
    # Main Scraper Logic
    # ==========================================================
    
    # Function to process a single ROM file
    def process_rom(self, sys_name, ra_name, sys_imgs_dir, relative_path, file, rom_path=None):

        if self.cancelled:
           return None
        # Create subfolder structure inside Imgs to mirror ROM folder structure
        target_img_dir = os.path.join(sys_imgs_dir, relative_path)
        if not os.path.exists(target_img_dir):
            os.makedirs(target_img_dir, exist_ok=True)

        rom_name = self._get_image_name(sys_name, file)
        image_path = os.path.join(target_img_dir, f"{rom_name}.png")

        if self.download_boxart(sys_name, rom_name, image_path, rom_path):
            return image_path
        else:
            return None
        
    def download_boxart(self, sys_name: str, rom_file_name: str, image_path: str, rom_path: str = None) -> bool:
        if self.cancelled:
            return False
        if rom_path and self._download_from_screenscraper(sys_name, rom_file_name, rom_path, image_path):
            return True
        if self.cancelled:
            return False

        ra_name = self.get_ra_alias(sys_name)
        if not ra_name:
            PyUiLogger.get_logger().info(f"BoxartScraper: Remote system name not found - skipping {sys_name}.")
            return False

        remote_image_name = self.find_image_name(sys_name, rom_file_name)
        if remote_image_name:
            return self.download_remote_image(ra_name, remote_image_name, image_path)

        # Try cross-system fallbacks (e.g. GB <-> GBC)
        for fallback_sys in self.CROSS_SYSTEM_FALLBACKS.get(sys_name, []):
            fallback_ra = self.get_ra_alias(fallback_sys)
            if not fallback_ra:
                continue
            remote_image_name = self.find_image_name(fallback_sys, rom_file_name)
            if remote_image_name:
                PyUiLogger.get_logger().info(f"BoxartScraper: Matched {rom_file_name} via {fallback_sys} fallback")
                return self.download_remote_image(fallback_ra, remote_image_name, image_path)

        PyUiLogger.get_logger().info(f"BoxartScraper: No image found for {rom_file_name} in {sys_name}.")
        return False

    # ==========================================================
    # ScreenScraper (signed-in users; libretro is the fallback)
    # ==========================================================

    @staticmethod
    def _is_image(path: str) -> bool:
        # ScreenScraper answers "NOMEDIA" and the like with HTTP 200 instead of an image
        try:
            with open(path, "rb") as f:
                head = f.read(8)
        except OSError:
            return False
        return head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8\xff")

    def _download_from_screenscraper(self, sys_name, rom_name, rom_path, image_path) -> bool:
        system_id = SsSystems.SYSTEM_IDS.get(sys_name)
        if system_id is None or not self.screenscraper.ready():
            return False
        width, height = Device.get_device().get_boxart_large_resize_dimensions()
        try:
            url = self.screenscraper.box_art_url(system_id, rom_path, rom_name, self.preferred_region,
                                                 width, height, cancelled=lambda: self.cancelled)
        except ScreenScraperError as e:
            self.screenscraper.stop(e.kind)
            return False
        if not url:
            return False
        with self.screenscraper.slot():
            return self._download_file(url, image_path, accept=self._is_image)

    def start_screenscraper(self) -> None:
        """At the start of a run: check the login and size the threads, or fall back to libretro."""
        if not (self.screenscraper.has_dev_credentials() and self.screenscraper.signed_in()):
            return
        try:
            account = self.screenscraper.start()
            PyUiLogger.get_logger().info(
                f"ScreenScraper: {self.screenscraper.username}, {self.screenscraper.threads} thread(s), "
                f"{account.get('requeststoday', '?')}/{account.get('maxrequestsperday', '?')} requests today")
        except ScreenScraperError as e:
            self.screenscraper.stop(e.kind)
            self.report_screenscraper_stop()

    def report_screenscraper_stop(self) -> None:
        reason = self.screenscraper.stopped
        if reason is None or self._stop_reported:
            return
        self._stop_reported = True
        messages = {
            ScreenScraperError.LOGIN: Language.label("screenscraperLoginRejected", "ScreenScraper rejected the login. Using libretro box art."),
            ScreenScraperError.QUOTA: Language.label("screenscraperQuota", "Today's ScreenScraper limit is used up. Using libretro box art."),
            ScreenScraperError.CLOSED: Language.label("screenscraperClosed", "ScreenScraper is closed right now. Using libretro box art."),
            ScreenScraperError.NETWORK: Language.label("screenscraperUnreachable", "ScreenScraper could not be reached. Using libretro box art."),
            ScreenScraperError.CLOCK: Language.label("screenscraperClock", "ScreenScraper's certificate was rejected; check the date and time. Using libretro box art."),
        }
        self.log_and_display_message(messages.get(reason, messages[ScreenScraperError.NETWORK]))
        time.sleep(3)

    def download_remote_image_for_system(self, sys_name: str, remote_image_name: str, image_path: str):
        ra_name = self.get_ra_alias(sys_name)
        return self.download_remote_image(ra_name, remote_image_name, image_path)

    def download_remote_image(self, ra_name, remote_image_name, image_path):
        CachedExists.clear()

        image = quote(remote_image_name)
        boxart_url = f"http://thumbnails.libretro.com/{quote(ra_name)}/Named_Boxarts/{image}"
        fallback_url = f"https://raw.githubusercontent.com/libretro-thumbnails/{quote(ra_name.replace(' ', '_'))}/master/Named_Boxarts/{image}"

        PyUiLogger.get_logger().info(f"BoxartScraper: Downloading {boxart_url}")
        if self._download_file(boxart_url, image_path):
            return True
        PyUiLogger.get_logger().info(f"BoxartScraper: failed {boxart_url}, trying fallback.")
        if self._download_file(fallback_url, image_path):
            return True
        PyUiLogger.get_logger().info(f"BoxartScraper: failed {fallback_url}.")
        return False

    @PausesIdleShutdown()
    def download_boxart_batch(
        self,
        sys_name: str,
        roms_and_paths: list[tuple[str, str]],
        max_workers: int = 8,
    ):
        """
        Run download_boxart() concurrently for a batch of ROMs.

        roms_and_paths: list of (rom_file_name, image_path) or (rom_file_name, image_path, rom_path);
        the ROM path lets a signed-in user's box art come from ScreenScraper.
        """
        if(not self.check_wifi()):
            return
        Progress.get_renderer().begin_progress_run(LoadingScreen.BOXART_SCRAPE)  # gate cached for one run only
        if len(roms_and_paths) > 1:
            self.start_screenscraper()

        self.log_and_display_message(Language.label("scrapingBoxartPatient", "Scraping box art. Please be patient, especially with large libraries!"))
        if not roms_and_paths:
            self.log_and_display_message(
                Language.label("noMissingBoxartForSystem", "No roms are missing boxart for {system}.").replace("{system}", sys_name)
            )
            time.sleep(2)
            return

        ra_name = self.get_ra_alias(sys_name)
        if not ra_name and not (self.screenscraper.ready() and sys_name in SsSystems.SYSTEM_IDS):
            self.log_and_display_message(
                Language.label("remoteSystemNotFound", "Remote system name not found - unable to download box art for {system}.").replace("{system}", sys_name)
            )
            time.sleep(2)
            return

        # A game outside a Roms folder has no image path to save to
        roms_and_paths = [entry for entry in roms_and_paths if entry[1] is not None]

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [
                executor.submit(self.download_boxart, sys_name, entry[0], entry[1], entry[2] if len(entry) > 2 else None)
                for entry in roms_and_paths
            ]

            count = 0

            for future in as_completed(futures):
                count = count +1
                self._emit_boxart_scrape_progress(count, len(roms_and_paths))
                try:
                    future.result()  # triggers exception if any occurred
                except Exception as e:
                    PyUiLogger.get_logger().info(f"BoxartScraper: Error in batch download - {e}")
        
        self.report_screenscraper_stop()
        BoxArtResizer.patch_boxart_list([entry[1] for entry in roms_and_paths])

    @staticmethod
    def _cancel_pressed() -> bool:
        # Polled on this, the main, thread: SDL only delivers input to the thread that set up
        # video, so a watcher thread never saw B on a device.
        pressed = Controller.controller_interface.get_input(1)
        return Device.get_device().check_for_button_remap(pressed) == ControllerInput.B

    def run_scraper_tasks(self, max_workers, tasks):
        downloaded_files = []
        Progress.get_renderer().begin_progress_run(LoadingScreen.BOXART_SCRAPE)  # gate cached for one run only
        # Run tasks concurrently
        count = 0
        success_count = 0
        self.cancelled = False

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            pending = {executor.submit(self.process_rom, *t) for t in tasks}

            while pending:
                done, pending = wait(pending, timeout=0.05, return_when=FIRST_COMPLETED)
                for future in done:
                    count = count +1
                    try:
                        result = future.result()
                        if result: 
                            success_count = success_count +1
                            downloaded_files.append(result)
                    except Exception as e:
                        PyUiLogger.get_logger().info(f"BoxartScraper: Error processing a ROM - {e}")
                    # Emit after result(): "found" must include the ROM that just finished.
                    self._emit_boxart_scrape_progress(count, len(tasks), found=success_count)
                if not self.cancelled and self._cancel_pressed():
                    self.cancelled = True
                    PyUiLogger.get_logger().info("BoxartScraper: Scraping cancelled by user.")
                    self.log_and_display_message(Language.label("scrapingStopping", "Stopping..."))
                    # games not started never run; the few already downloading finish and keep their art
                    for future in pending:
                        future.cancel()
                    for future in pending:
                        if future.cancelled():
                            continue
                        try:
                            result = future.result()
                            if result:
                                downloaded_files.append(result)
                        except Exception as e:
                            PyUiLogger.get_logger().info(f"BoxartScraper: Error processing a ROM - {e}")
                    break

        self.report_screenscraper_stop()
        if self.cancelled:
            self.log_and_display_message(Language.label("scrapingStopped", "Scraping stopped."))
        else:
            self.log_and_display_message(Language.label("scrapingComplete", "Scraping complete!"))
        time.sleep(2)
        BoxArtResizer.patch_boxart_list(downloaded_files)


    def get_scrape_tasks_for_system(self, sys_dir: str) -> List[tuple]:
        tasks = []

        sys_path = os.path.join(self.roms_dir, sys_dir)
        # sys_dir may be an alternativeFolderName; resolve to the canonical
        # system name that the alias/extension/list lookups are keyed by.
        sys_name = self._resolve_canonical_system_name(os.path.basename(sys_path))

        # Central Imgs folder at system level
        sys_imgs_dir = os.path.join(sys_path, Device.get_device().get_game_images_folder_name())

        ra_name = self.get_ra_alias(sys_name)
        if not ra_name and not (self.screenscraper.ready() and sys_name in SsSystems.SYSTEM_IDS):
            PyUiLogger.get_logger().info(f"BoxartScraper: Remote system name not found - skipping {sys_name}.")
            return tasks

        extensions = self._get_supported_extensions(sys_name)
        game_system = self.game_system_utils.get_game_system_by_name(sys_name)
        if not extensions:
            PyUiLogger.get_logger().info(f"BoxartScraper: No supported extensions found for {sys_name}.")
            return tasks

        for root, _, files in os.walk(sys_path):
            if Device.get_device().get_game_images_folder_name() in root:
                continue

            # Calculate relative path from system root to preserve folder structure
            relative_path = os.path.relpath(root, sys_path)
            if relative_path == ".":
                relative_path = ""

            for file in files:
                if not any(file.lower().endswith(ext.lower()) for ext in extensions):
                    continue

                rom_name = RomFileNameUtils.get_rom_name_without_extensions(game_system, file)

                # Check if image already exists in mirrored Imgs subfolder
                target_img_dir = os.path.join(sys_imgs_dir, relative_path)
                if os.path.exists(target_img_dir) and any(os.path.splitext(f)[0] == rom_name for f in os.listdir(target_img_dir)):
                    continue

                tasks.append((sys_name, ra_name, sys_imgs_dir, relative_path, file, os.path.join(root, file)))
        return tasks

    def check_wifi(self):
        if not Device.get_device().is_wifi_enabled():
            Display.display_message(Language.label("wifiMustBeConnected", "Wifi must be connected"), 2000)
            return False

        if not self._ping("thumbnails.libretro.com"):
            self.log_and_display_message(Language.label("libretroUnavailable", "Libretro thumbnail service unavailable; trying fallback."))
            if not self._ping("github.com") and not self.screenscraper.ready():
                self.log_and_display_message(
                    Language.label("libretroGithubUnavailable", "Libretro thumbnail GitHub repo is also currently unavailable. Please try again later.")
                )
                time.sleep(3)
                return False
        return True
            
    @PausesIdleShutdown()
    def scrape_boxart(self, max_workers=8):
        self.log_and_display_message(
            Language.label("scrapingBoxartPatient", "Scraping box art. Please be patient, especially with large libraries!")
        )

        if(not self.check_wifi()):
            return
        self.start_screenscraper()

        tasks = []
        # First, collect all ROM files for all systems
        for sys_dir in [d for d in os.listdir(self.roms_dir) if os.path.isdir(os.path.join(self.roms_dir, d))]:
            tasks.extend(self.get_scrape_tasks_for_system(sys_dir))

        self.run_scraper_tasks(max_workers, tasks)
        


    # ==========================================================
    # File Download
    # ==========================================================

    def _download_file(self, url: str, dest_path: str, accept=None) -> bool:
        """Download to a temporary file and move it over dest_path only on success, so a failed
        or rejected download leaves any existing art in place."""
        tmp_path = dest_path + ".part"
        try:
            import urllib.request

            with urllib.request.urlopen(url, timeout=15) as response:
                with open(tmp_path, "wb") as output:
                    while True:
                        if self.cancelled:
                            return False

                        chunk = response.read(8192)

                        if not chunk:
                            break

                        output.write(chunk)

            if self.cancelled or (accept is not None and not accept(tmp_path)):
                return False
            os.replace(tmp_path, dest_path)
            return True

        except Exception as e:
            PyUiLogger.get_logger().error(e)
            return False

        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def build_boxart_scrape_legacy_message(self, count, total, found=None):
        """The exact pre-ticket message, byte-for-byte, for themes without art."""
        if found is None:
            return (Language.label("scrapingBoxartProgress", "Scraping box art... ({count}/{total})")
                    .replace("{count}", str(count))
                    .replace("{total}", str(total)))
        return (Language.label("scrapingBoxartProgressFound", "Scraping box art... ({count}/{total}). Found {found} so far.")
                .replace("{count}", str(count))
                .replace("{total}", str(total))
                .replace("{found}", str(found)))

    def build_boxart_scrape_count_line(self, count, total, found=None):
        """The bottom line: items checked first, then how many produced art."""
        if found is None:
            template = Language.label("scrapingBoxartCount",
                                      "{count} / {total} checked")
        else:
            template = Language.label("scrapingBoxartCountFound",
                                      "{count} / {total} checked \u00b7 {found} found")
            template = template.replace("{found}", str(found))
        return template.replace("{count}", str(count)).replace("{total}", str(total))

    def build_boxart_scrape_reading(self, count, total, found=None):
        """Real count/total percent; the count and found total share one bottom line."""
        bottom = self.build_boxart_scrape_count_line(count, total, found)
        return ProgressReading(
            text=Language.label("scrapingBoxartTitle", "Scraping box art..."),
            current=count,
            total=total,
            bottom_text=bottom,
            loading_screen=LoadingScreen.BOXART_SCRAPE,
            show_percent=False,
            bottom_lines=(bottom,),
        )

    def boxart_scrape_update(self, count, total, themed, found=None):
        """Return a ProgressStyle and the exact legacy message or themed reading.

        An unknown total never becomes a fabricated 100%: it keeps the old text.
        """
        if themed:
            reading = self.build_boxart_scrape_reading(count, total, found)
            if reading.percent is not None:
                return (ProgressStyle.THEMED, reading)
        return (ProgressStyle.LEGACY, self.build_boxart_scrape_legacy_message(count, total, found))
