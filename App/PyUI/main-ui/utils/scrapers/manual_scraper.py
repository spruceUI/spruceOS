"""Download missing ROM manuals from ScreenScraper into each system's Manuals folder."""

import os
import time
from urllib.request import urlopen

from devices.device import Device
from display.display import Display
from menus.language.language import Language
from utils.scrapers.ss_regions import SsRegions
from utils.scrapers.screenscraper import ScreenScraper, ScreenScraperError
from utils.scrapers.ss_systems import SsSystems
from utils.logger import PyUiLogger


class ManualSearchAborted(Exception):
    """The manual search cannot go on. The user has already been told why."""


class ManualScraper:
    """Scrape ScreenScraper manuals, storing one PDF per ROM in the system-level Manuals folder."""

    def __init__(self):
        self._client = None
        self._client_started = False

    def reset(self):
        """Forget the ScreenScraper session, so the next search starts clean.

        A failed search stops its client for good; this makes a new search independent of it."""
        self._client = None
        self._client_started = False

    @property
    def client(self):
        """Created on first use: reading the credential files is not free."""
        if self._client is None:
            self._client = ScreenScraper()
        return self._client

    def _message(self, message, duration=None):
        PyUiLogger.get_logger().info(message)
        if duration is None:
            Display.display_message(message)
        else:
            Display.display_message(message, duration)

    def _check_account(self):
        """True when a ScreenScraper account can be used; otherwise tell the user what to do."""
        if not self.client.has_dev_credentials():
            message = Language.label(
                "manualScraperNotAvailable", "ScreenScraper manuals are not available in this build."
            )
        elif not self.client.signed_in():
            message = Language.label(
                "manualScraperSignInRequired", "Sign in to ScreenScraper from the {app} app to download manuals."
            ).replace("{app}", Language.label("boxartScraperTitle", "Boxart Scraper"))
        else:
            return True
        self._message(message, duration=3000)
        return False

    def _check_wifi(self):
        if not Device.get_device().is_wifi_enabled():
            Display.display_message(Language.label("wifiMustBeConnected", "Wifi must be connected"), 2000)
            return False
        return True

    def _is_pdf(self, path):
        try:
            with open(path, "rb") as f:
                return f.read(5) == b"%PDF-"
        except OSError:
            return False

    def _download_one(self, rom_path, target, selected_manual):
        url = selected_manual.get("url") if isinstance(selected_manual, dict) else None
        if not url:
            return "missing"
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            tmp = target + ".part"
            try:
                written = 0
                deadline = time.monotonic() + ManualScraper.DOWNLOAD_TIMEOUT_S
                with urlopen(url, timeout=30) as response, open(tmp, "wb") as output:
                    while True:
                        chunk = response.read(16384)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > ManualScraper.MAX_MANUAL_BYTES or time.monotonic() > deadline:
                            PyUiLogger.get_logger().warning(f"ManualScraper: download too large or too slow for {rom_path}")
                            return False
                        output.write(chunk)
                if not self._is_pdf(tmp):
                    PyUiLogger.get_logger().warning(f"ManualScraper: invalid or incomplete PDF for {rom_path}")
                    return False
                os.replace(tmp, target)
                return True
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
        except Exception as error:
            PyUiLogger.get_logger().warning(f"ManualScraper: failed {rom_path}: {error}")
            return False

    def get_system_id(self, game_system):
        """ScreenScraper system id for a game system, or None when it has no match."""
        if game_system is None:
            return None
        return SsSystems.SYSTEM_IDS.get(game_system.system_name.upper())

    def get_manual_path_for_rom(self, game_system, rom_path, rom_name):
        """Return the system-level manual path in the ROM root containing this game."""
        rom_realpath = os.path.realpath(rom_path)
        matching_roots = []
        for system_path in getattr(game_system, "folder_paths", []):
            root = os.path.realpath(system_path)
            try:
                if os.path.commonpath((root, rom_realpath)) == root:
                    matching_roots.append(root)
            except ValueError:
                continue
        if not matching_roots:
            return None

        # A system can have multiple configured ROM roots; use the one containing this ROM.
        system_root = max(matching_roots, key=len)
        return os.path.join(system_root, "Manuals", rom_name + ".pdf")

    def has_manual_for_rom(self, game_system, rom_path, rom_name):
        path = self.get_manual_path_for_rom(game_system, rom_path, rom_name)
        return bool(path and os.path.isfile(path))

    def delete_manual_for_rom(self, game_system, rom_path, rom_name):
        path = self.get_manual_path_for_rom(game_system, rom_path, rom_name)
        if not path or not os.path.isfile(path):
            self._message(Language.label("manualScraperNoManualToDelete", "No manual exists for this game."), duration=2000)
            return False
        try:
            os.remove(path)
        except OSError as error:
            PyUiLogger.get_logger().warning(f"ManualScraper: could not delete {path}: {error}")
            self._message(Language.label("manualScraperDeleteFailed", "Could not delete the manual."), duration=2000)
            return False
        self._message(Language.label("manualScraperDeleted", "Manual deleted."), duration=2000)
        return True

    def _ensure_started(self):
        """Start the ScreenScraper session once; show a specific message on failure."""
        if self._client_started:
            return True
        try:
            self.client.start()
        except ScreenScraperError as error:
            self.client.stop(error.kind)
            key, default = ManualScraper.START_FAILED_MESSAGES.get(error.kind, ManualScraper.START_FAILED_MESSAGES[ScreenScraperError.NETWORK])
            self._message(Language.label(key, default), duration=2000)
            return False
        self._client_started = True
        return True

    def _prerequisites(self, game_system):
        """The ScreenScraper system id once Wi-Fi, account and system are fine, else None (user told)."""
        if not self._check_wifi():
            return None
        if not self._check_account():
            return None
        system_id = self.get_system_id(game_system)
        if system_id is None:
            self._message(Language.label(
                "manualScraperUnsupportedSystem", "This system is not supported by ScreenScraper."
            ), duration=2000)
        return system_id

    def prepare_manual_search(self, game_system):
        """Check prerequisites and start one authenticated session for the manual search flow.

        Raises ManualSearchAborted when the search cannot go on (the user was told why).
        """
        system_id = self._prerequisites(game_system)
        if system_id is None or self.client.stopped is not None or not self._ensure_started():
            raise ManualSearchAborted()
        return system_id

    def _search_failed(self, error):
        self.client.stop(error.kind)
        self._message(Language.label(
            "manualScraperSearchFailed", "Could not search ScreenScraper for manuals."
        ), duration=2000)
        raise ManualSearchAborted() from error

    def get_hash_manual_game(self, game_system, rom_path):
        """The ScreenScraperGame identified by ROM hash, or None when ScreenScraper does not know the ROM.

        Raises ManualSearchAborted when the search itself failed.
        """
        system_id = self.prepare_manual_search(game_system)
        try:
            return self.client.manual_game_by_hash(system_id, rom_path)
        except ScreenScraperError as error:
            self._search_failed(error)

    def get_manual_game_candidates(self, game_system, rom_path, rom_name, exclude_game_ids=None):
        """Title-search ScreenScraperGames with manuals, excluding already identified game IDs.

        An empty list means nothing matched. Raises ManualSearchAborted when the search failed.
        """
        system_id = self.prepare_manual_search(game_system)
        try:
            return self.client.manual_game_candidates(
                system_id, rom_name, exclude_game_ids=exclude_game_ids
            )
        except ScreenScraperError as error:
            self._search_failed(error)

    def get_sorted_manuals_for_game(self, game, rom_name):
        """Manuals of a ScreenScraperGame (None gives none), best region first:
        the ROM name's, then spruce's preferred one."""
        preferred_region = Device.get_device().get_system_config().get_preferred_region()
        rank = {key: i for i, key in enumerate(SsRegions().priorities(rom_name, preferred_region))}
        manuals = game.manuals if game is not None else []
        return sorted(manuals, key=lambda manual: rank.get(manual.get("region", ""), len(rank)))

    def _manual_label(self, manual) -> str:
        """Region (and language, when ScreenScraper gives one) of a manual record, for menus."""
        label = str(manual.get("region") or "Unknown region")
        language = manual.get("langue") or manual.get("language")
        return label + " - " + str(language) if language else label

    def get_region_labels(self, game, rom_name):
        """The distinct labels of a game's manuals, best region first."""
        return list(dict.fromkeys(
            self._manual_label(manual) for manual in self.get_sorted_manuals_for_game(game, rom_name)
        ))

    def get_manual_labels(self, manuals):
        """Menu labels for a list of manual records, in order; repeated labels get a number."""
        labels = []
        seen = {}
        for manual in manuals:
            label = self._manual_label(manual)
            seen[label] = seen.get(label, 0) + 1
            labels.append(label if seen[label] == 1 else f"{label} ({seen[label]})")
        return labels

    def download_manual_for_rom(self, game_system, rom_path, rom_name, selected_manual):
        """Download the selected ROM's manual into its system-level Manuals folder."""
        if self._prerequisites(game_system) is None:
            return

        target = self.get_manual_path_for_rom(game_system, rom_path, rom_name)
        if target is None:
            self._message(Language.label("manualScraperRomFolderNotFound", "Could not locate this system's ROM folder."), duration=2000)
            return
        if not self._ensure_started():
            return

        self._message(Language.label("manualScraperDownloading", "Downloading manual..."))
        result = self._download_one(rom_path, target, selected_manual)
        if result is True:
            self._message(Language.label("manualScraperOneComplete", "Manual downloaded successfully."), duration=2000)
        elif result == "missing":
            self._message(Language.label("manualScraperOneMissing", "No manual was found for this game."), duration=2000)
        elif self.client.stopped:
            self._message(Language.label("manualScraperStoppedByService", "ScreenScraper is unavailable."), duration=2000)
        else:
            self._message(Language.label("manualScraperOneFailed", "Could not download the manual."), duration=2000)
        return result

    # A manual that is bigger or slower than this is treated as a failed download
    MAX_MANUAL_BYTES = 128 * 1024 * 1024

    DOWNLOAD_TIMEOUT_S = 300

    START_FAILED_MESSAGES = {
        ScreenScraperError.LOGIN: ("manualScraperLoginRejected", "ScreenScraper rejected the login."),
        ScreenScraperError.QUOTA: ("manualScraperQuotaReached", "Today's ScreenScraper request limit has been reached."),
        ScreenScraperError.CLOSED: ("manualScraperClosed", "ScreenScraper is currently unavailable for this account."),
        ScreenScraperError.NETWORK: ("manualScraperNetworkError", "Could not connect to ScreenScraper."),
        ScreenScraperError.CLOCK: ("manualScraperClockError", "ScreenScraper's certificate was rejected; check the device date and time."),
    }
