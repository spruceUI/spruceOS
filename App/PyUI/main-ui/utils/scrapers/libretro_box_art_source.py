"""Box art from libretro's thumbnail server, matched by name against the lists in boxartdb."""

import os
from pathlib import Path
from typing import Callable, List, Optional
from urllib.parse import quote

from devices.device import Device
from menus.language.language import Language
from utils.logger import PyUiLogger
from utils.scrapers.box_art_source import BoxArtRequest, BoxArtSource
from utils.scrapers.host_ping import HostPing
from utils.scrapers.image_downloader import ImageDownloader
from utils.scrapers.libretro_systems import LibretroSystems
from utils.scrapers.name_matcher import GameNameMatcher


class LibretroBoxArtSource(BoxArtSource):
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

    def __init__(self):
        script_dir = Path(__file__).resolve().parent.parent.parent.parent
        self.db_dir = os.path.join(script_dir, "boxartdb")
        PyUiLogger.get_logger().info(f"LibretroBoxArtSource: Using boxart db directory at {self.db_dir}")
        self.name_matcher = GameNameMatcher(Device.get_device().get_system_config().get_preferred_region())
        self.downloader = ImageDownloader()
        # sys_name -> (image names without ".png", {name: token_set}, {name: image file name})
        self._cache = {}
        self._arcade_xml_cache = None  # Single global dict: rom_name -> display_name for all arcade systems

    # ==========================================================
    # BoxArtSource
    # ==========================================================

    def reachable(self, notify: Callable[[str], None]) -> bool:
        if HostPing().reaches("thumbnails.libretro.com"):
            return True
        notify(Language.label("libretroUnavailable", "Libretro thumbnail service unavailable; trying fallback."))
        if HostPing().reaches("github.com"):
            return True
        notify(Language.label("libretroGithubUnavailable", "Libretro thumbnail GitHub repo is also currently unavailable. Please try again later."))
        return False

    def supports(self, system_name: str) -> bool:
        return bool(LibretroSystems().name_for(system_name))

    def download(self, request: BoxArtRequest) -> bool:
        # The system's own list first, then those of related systems (e.g. GB <-> GBC)
        for system in (request.system_name, *self.CROSS_SYSTEM_FALLBACKS.get(request.system_name, [])):
            if not self.supports(system):
                continue
            image_name = self.find_image_name(system, request.rom_name)
            if image_name:
                if system != request.system_name:
                    PyUiLogger.get_logger().info(f"BoxartScraper: Matched {request.rom_name} via {system} fallback")
                return self._download_image(system, image_name, request.image_path, request.cancelled)

        PyUiLogger.get_logger().info(f"BoxartScraper: No image found for {request.rom_name} in {request.system_name}.")
        return False

    def image_names(self, system_name: str) -> Optional[List[str]]:
        image_list_file = self._find_game_list_file(system_name)
        return self._read_list(image_list_file) if image_list_file else None

    def download_named(self, system_name: str, image_name: str, image_path: str) -> bool:
        return self._download_image(system_name, image_name, image_path)

    def _download_image(self, system_name: str, image_name: str, image_path: str,
                        cancelled: Callable[[], bool] = lambda: False) -> bool:
        ra_name = LibretroSystems().name_for(system_name)
        image = quote(image_name)
        boxart_url = f"http://thumbnails.libretro.com/{quote(ra_name)}/Named_Boxarts/{image}"
        fallback_url = f"https://raw.githubusercontent.com/libretro-thumbnails/{quote(ra_name.replace(' ', '_'))}/master/Named_Boxarts/{image}"

        PyUiLogger.get_logger().info(f"BoxartScraper: Downloading {boxart_url}")
        if self.downloader.download(boxart_url, image_path, cancelled):
            return True
        PyUiLogger.get_logger().info(f"BoxartScraper: failed {boxart_url}, trying fallback.")
        if self.downloader.download(fallback_url, image_path, cancelled):
            return True
        PyUiLogger.get_logger().info(f"BoxartScraper: failed {fallback_url}.")
        return False

    # ==========================================================
    # Matching a ROM to an image
    # ==========================================================

    def _read_list(self, path: str) -> List[str]:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().splitlines()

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

        return self.find_image_from_list(sys_name, search_name, self._read_list(image_list_file))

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
