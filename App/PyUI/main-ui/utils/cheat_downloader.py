"""Settings > Tasks > Download cheats.

Downloads libretro's cheats.zip once (the set RetroArch's own "Update Cheats" uses), then
matches each game by title to a cheat file, locally, and writes the match as
RetroArch/.retroarch/cheats/<system>/<game>.cht so the in-game menu's Cheats list finds it.
Games that already have a cheat file are left alone. RetroArch cores only: standalone emulators
do not read these files.
"""

import os
import re
import time
import zipfile
from email.utils import parsedate_to_datetime
from urllib.request import Request, urlopen

from devices.device import Device
from display.display import Display
from menus.language.language import Language
from utils.scrapers.ss_regions import SsRegions
from utils.scrapers.box_art_scraper import BoxArtScraper
from utils.idle_shutdown import IdleShutdown
from utils.logger import PyUiLogger
from utils.py_ui_config import PyUiConfig
from utils.progress_renderer import (
    ProgressReading,
    LoadingScreen,
    ProgressStyle,
    ProgressRenderer,
)


class CheatDownloader:
    def __init__(self):
        self.scraper = BoxArtScraper()
        self.cancelled = False
        # Where RetroArch reads cheat files, and where the downloaded set is kept: the CFW's
        # folders, so they come from its config.
        self.cheats_dir = PyUiConfig.get_cheats_dir()
        self.zip_path = PyUiConfig.get_cheats_zip_path()

    def _message(self, text: str, duration_ms: int = 0):
        PyUiLogger.get_logger().info(f"CheatDownloader: {text}")
        Display.display_message(text, duration_ms)

    def _cancel_pressed(self) -> bool:
        if not self.cancelled and BoxArtScraper._cancel_pressed():
            self.cancelled = True
        return self.cancelled

    def _download(self) -> bool:
        """Fetch cheats.zip unless the cached copy is current. True when a zip is there to use."""
        have = os.path.exists(self.zip_path)
        if not Device.get_device().is_wifi_enabled():
            return have
        themed = ProgressRenderer.get_instance().begin_progress_run(LoadingScreen.CHEATS_DOWNLOAD)
        request = Request(CheatDownloader.CHEATS_URL)
        if have:
            request.add_header("If-Modified-Since",
                               time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime(os.path.getmtime(self.zip_path))))
        tmp = self.zip_path + ".tmp"
        try:
            with urlopen(request, timeout=CheatDownloader.TIMEOUT) as response:
                total = int(response.headers.get("Content-Length") or 0)
                modified = response.headers.get("Last-Modified")
                os.makedirs(os.path.dirname(self.zip_path), exist_ok=True)
                done, shown = 0, -1
                with open(tmp, "wb") as out:
                    while True:
                        if self._cancel_pressed():
                            break
                        chunk = response.read(256 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        mb = done // (1024 * 1024)
                        if mb != shown:
                            shown = mb
                            kind, payload = CheatDownloader.cheats_download_update(done, total, themed)
                            ProgressRenderer.get_instance().emit_progress(kind, payload, self._message)
            if self.cancelled or (total and done != total):
                os.remove(tmp)
                return have and not self.cancelled
            os.replace(tmp, self.zip_path)
            if modified:
                stamp = parsedate_to_datetime(modified).timestamp()
                os.utime(self.zip_path, (stamp, stamp))
            return True
        except Exception as e:
            # 304 Not Modified arrives as an HTTPError: the cached zip is current
            if getattr(e, "code", None) != 304:
                PyUiLogger.get_logger().warning(f"CheatDownloader: download failed: {e}")
            if os.path.exists(tmp):
                os.remove(tmp)
            return have

    def _has_cheats(self, folder: str, rom_name: str) -> bool:
        """A cheat file the user may have made or edited: never overwritten."""
        return (os.path.exists(os.path.join(self.cheats_dir, folder, rom_name + ".cht"))
                or os.path.exists(os.path.join(self.cheats_dir, rom_name + ".cht")))

    @staticmethod
    def _roms(game_system) -> list:
        extensions = tuple(e.lower() for e in game_system.game_system_config.get_extlist())
        images = Device.get_device().get_game_images_folder_name()
        roms = []
        for folder in game_system.folder_paths:
            for root, dirs, files in os.walk(folder):
                dirs[:] = [d for d in dirs if not d.startswith(images) and not d.startswith(".")]
                roms.extend(f for f in files if f.lower().endswith(extensions) and not f.startswith("."))
        return roms

    def _cheat_folder(self, system_name: str):
        return CheatDownloader.CHEAT_FOLDERS.get(system_name) or self.scraper.get_ra_alias(system_name)

    @IdleShutdown.pauses_idle_shutdown
    def run(self):
        if not self.cheats_dir or not self.zip_path:
            PyUiLogger.get_logger().warning("CheatDownloader: cheatsDir or cheatsZipPath is not configured")
            self._message(Language.label("cheatsUnavailable", "Cheat downloads are not available."), 3000)
            return
        have_zip = self._download()
        if self.cancelled:
            self._message(Language.label("cheatsStopped", "Stopped."), 2000)
            return
        if not have_zip:
            self._message(Language.label("cheatsNoDownload", "Could not download the cheat list. Connect to Wi-Fi and try again."), 3000)
            return

        self._message(Language.label("cheatsMatching", "Matching cheats to your games..."))
        added = already = 0
        try:
            archive = zipfile.ZipFile(self.zip_path)
        except (OSError, zipfile.BadZipFile) as e:
            PyUiLogger.get_logger().warning(f"CheatDownloader: bad zip: {e}")
            os.remove(self.zip_path)
            self._message(Language.label("cheatsNoDownload", "Could not download the cheat list. Connect to Wi-Fi and try again."), 3000)
            return

        with archive:
            by_folder = {}
            for name in archive.namelist():
                folder, _, file = name.rpartition("/")
                if file.lower().endswith(".cht"):
                    by_folder.setdefault(folder, []).append(file)

            region = Device.get_device().get_system_config().get_preferred_region()
            systems = Device.get_device().get_game_system_utils().get_active_systems()
            for game_system in systems:
                if self.cancelled:
                    break
                folder = self._cheat_folder(game_system.system_name)
                files = by_folder.get(folder) if folder else None
                if not files:
                    continue
                index = CheatDownloader.cheat_index([f[:-4] for f in files if not CheatDownloader.NOT_CHEATS.search(f)])
                for rom in self._roms(game_system):
                    if self._cancel_pressed():
                        break
                    rom_name = os.path.splitext(rom)[0]
                    if self._has_cheats(folder, rom_name):
                        already += 1
                        continue
                    match = CheatDownloader.match_cheat(rom_name, index, region)
                    if not match:
                        continue
                    target_dir = os.path.join(self.cheats_dir, folder)
                    os.makedirs(target_dir, exist_ok=True)
                    target = os.path.join(target_dir, rom_name + ".cht")
                    tmp = target + ".tmp"
                    with open(tmp, "wb") as out:
                        out.write(archive.read(folder + "/" + match + ".cht"))
                    os.replace(tmp, target)
                    added += 1
                    self._message(Language.label("cheatsProgress", "{system}: cheats added for {added} games")
                                  .replace("{system}", game_system.display_name).replace("{added}", str(added)))

        if self.cancelled:
            summary = Language.label("cheatsStoppedSummary", "Stopped. Cheats added for {added} games.")
        else:
            summary = Language.label("cheatsSummary", "Cheats added for {added} games. {already} already had cheats.")
        self._message(summary.replace("{added}", str(added)).replace("{already}", str(already)), 4000)

    CHEATS_URL = "https://buildbot.libretro.com/assets/frontend/cheats.zip"

    TIMEOUT = 30

    # rumble patches, not cheats
    NOT_CHEATS = re.compile(r"\(Rumbles?\)", re.IGNORECASE)

    # pre-release builds: their addresses rarely fit the retail game, so used only when nothing else matches
    PRE_RELEASE = re.compile(r"\((Beta|Proto|Prototype|Sample|Demo|Kiosk)\b[^)]*\)", re.IGNORECASE)

    _TAGS = re.compile(r"\s*[\(\[][^)\]]*[\)\]]")

    _ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10"}

    # dropped from titles: articles move ("Castle, The"), and libretro writes "&" as "_"
    _IGNORED = {"the", "a", "an", "and"}

    PREFERRED_REGIONS = {
        "us": ["usa", "world", "europe"],
        "eu": ["europe", "world", "usa"],
        "jp": ["japan", "world", "usa"],
        "wor": ["world", "usa", "europe"],
    }

    # Each region key's first word in SsRegions.NAME_REGIONS.
    _REGION_WORDS = {key: word for word, key in reversed(list(SsRegions.NAME_REGIONS.items()))}

    @staticmethod
    def _cheats_total_text(total):
        """The old denominator: MB when known, otherwise the literal "?"."""
        return str(total // (1024 * 1024) or "?")

    @staticmethod
    def build_cheats_download_legacy_message(done_mb, total):
        """Exact pre-ticket message, byte-for-byte, including the "? MB" case."""
        return (Language.label("cheatsDownloading", "Downloading cheats... {done} / {total} MB")
                .replace("{done}", str(done_mb))
                .replace("{total}", CheatDownloader._cheats_total_text(total)))

    @staticmethod
    def build_cheats_download_bottom_text(done_mb, total):
        """Keep the MB counts on the themed loading screen as auxiliary information."""
        return (Language.label("cheatsDownloadingCounts", "{done} / {total} MB")
                .replace("{done}", str(done_mb))
                .replace("{total}", CheatDownloader._cheats_total_text(total)))

    @staticmethod
    def build_cheats_download_reading(done, total):
        """Real bytes/total percent (None when Content-Length was absent)."""
        done_mb = done // (1024 * 1024)
        return ProgressReading(
            text=Language.label("cheatsDownloadingTitle", "Downloading cheats..."),
            current=done,
            total=total,
            bottom_text=CheatDownloader.build_cheats_download_bottom_text(done_mb, total),
            loading_screen=LoadingScreen.CHEATS_DOWNLOAD,
            show_percent=False,
            bottom_lines=(CheatDownloader.build_cheats_download_bottom_text(done_mb, total),),
        )

    @staticmethod
    def cheats_download_update(done, total, themed):
        """Return a ProgressStyle and the legacy message or themed reading; no fake 100%."""
        if themed:
            reading = CheatDownloader.build_cheats_download_reading(done, total)
            if reading.percent is not None:
                return (ProgressStyle.THEMED, reading)
        return (ProgressStyle.LEGACY, CheatDownloader.build_cheats_download_legacy_message(
            done // (1024 * 1024), total))

    @staticmethod
    def title_key(name: str) -> str:
        """A title with tags, case, punctuation and the words above ignored. Cheats only fit the
        game they were made for, so a match must have the same title: no fuzzy matching."""
        words = re.findall(r"[a-z0-9]+", CheatDownloader._TAGS.sub("", name).lower())
        # joined without spaces: "Solar Striker" / "SolarStriker", "Ping Pong" / "Pingpong"
        return "".join(CheatDownloader._ROMAN.get(w, w) for w in words if w not in CheatDownloader._IGNORED)

    @staticmethod
    def _region_rank(name: str, wanted: list) -> int:
        tags = " ".join(CheatDownloader._TAGS.findall(name)).lower()
        for i, region in enumerate(wanted):
            if region in tags:
                return i
        return len(wanted)

    @staticmethod
    def cheat_index(names: list):
        """A system's cheat files by title key, and by the title before any subtitle."""
        by_title, by_main_title = {}, {}
        for n in names:
            by_title.setdefault(CheatDownloader.title_key(n), []).append(n)
            by_main_title.setdefault(CheatDownloader.title_key(CheatDownloader._TAGS.sub("", n).split(" - ")[0]), []).append(n)
        return by_title, by_main_title

    @staticmethod
    def match_cheat(rom_name: str, index, spruce_region: str):
        """The cheat file (without .cht) for a ROM, or None. index: cheat_index() of the system's files."""
        by_title, by_main_title = index
        key = CheatDownloader.title_key(rom_name)
        if not key:
            return None
        same = by_title.get(key, [])
        if not same and " - " not in CheatDownloader._TAGS.sub("", rom_name):
            # libretro's title may add a subtitle ("Kwirk - He's A-maze-ing!"); only if it is one game
            same = by_main_title.get(key, [])
            if len({CheatDownloader.title_key(n) for n in same}) != 1:
                return None
        if not same:
            return None
        order = CheatDownloader._region_order(rom_name, spruce_region)
        return min(same, key=lambda n: (bool(CheatDownloader.PRE_RELEASE.search(n)), CheatDownloader._region_rank(n, order), len(n)))

    @staticmethod
    def _region_order(rom_name: str, spruce_region) -> list:
        """Regions named in the ROM's own tags first, then spruce's preferred region."""
        keys = SsRegions().regions_in_name(rom_name) + [SsRegions().key_for_spruce(spruce_region)]
        order = []
        for k in keys:
            for region in CheatDownloader.PREFERRED_REGIONS.get(k, [CheatDownloader._REGION_WORDS[k]]):
                if region not in order:
                    order.append(region)
        return order

    # libretro's cheat folders where they differ from its thumbnail folders
    CHEAT_FOLDERS = {
        "EIGHTHUNDRED": "Atari - 8-bit Family",
        "NDSI": "Nintendo - Nintendo DS",
        "ZXS": "Sinclair - ZX Spectrum +3",
    }
