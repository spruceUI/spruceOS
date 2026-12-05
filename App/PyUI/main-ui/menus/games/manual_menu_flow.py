"""The game menu's manual entries: pick a manual from ScreenScraper and download it, or delete it."""

import os

from controller.controller_inputs import ControllerInput
from display.display import Display
from menus.games.utils.rom_file_name_utils import RomFileNameUtils
from menus.games.utils.rom_info import RomInfo
from menus.language.language import Language
from menus.settings.list_of_options_selection_menu import ListOfOptionsSelectionMenu
from utils.scrapers.manual_scraper import ManualScraper, ManualSearchAborted, manual_label
from utils.scrapers.screenscraper import game_title
from utils.user_prompt import UserPrompt


class ManualMenuFlow:

    @staticmethod
    def can_download(rom_info: RomInfo) -> bool:
        """Whether the game menu offers manuals for this entry (a ROM on a supported system)."""
        return (not os.path.isdir(rom_info.rom_file_path)
                and ManualScraper.get_system_id(rom_info.game_system) is not None)

    @staticmethod
    def has_manual(rom_info: RomInfo) -> bool:
        return ManualScraper.has_manual_for_rom(
            rom_info.game_system, rom_info.rom_file_path, ManualMenuFlow._rom_name(rom_info)
        )

    @staticmethod
    def _rom_name(rom_info: RomInfo) -> str:
        return RomFileNameUtils.get_rom_name_without_extensions(
            rom_info.game_system, rom_info.rom_file_path
        )

    @staticmethod
    def _game_name(game) -> str:
        return game_title(game) or "Unknown game"

    def select_and_download(self, input, rom_info: RomInfo):
        """Search ScreenScraper for this ROM's manuals, let the user pick one, and download it."""
        if input != ControllerInput.A or os.path.isdir(rom_info.rom_file_path):
            return

        scraper = ManualScraper()
        rom_name = self._rom_name(rom_info)
        Display.display_message(Language.label(
            "loadingManualList", "Searching ScreenScraper manual records..."
        ))
        try:
            manual = self._choose_manual(scraper, rom_info, rom_name)
        except ManualSearchAborted:
            return  # the user was already told why (offline, not signed in, search failed, ...)
        if manual is not None:
            scraper.download_manual_for_rom(
                rom_info.game_system,
                rom_info.rom_file_path,
                rom_name,
                selected_manual=manual
            )

    def delete(self, input, rom_info: RomInfo):
        if input != ControllerInput.A or os.path.isdir(rom_info.rom_file_path):
            return

        rom_name = self._rom_name(rom_info)
        scraper = ManualScraper()
        manual_path = scraper.get_manual_path_for_rom(
            rom_info.game_system, rom_info.rom_file_path, rom_name
        )
        if not manual_path or not os.path.isfile(manual_path):
            return

        if UserPrompt.prompt_yes_no(
            Language.label("deleteManualTitle", "Delete manual"),
            [Language.label("deleteManualPrompt", "Delete the manual for this game?")]
        ):
            scraper.delete_manual_for_rom(rom_info.game_system, rom_info.rom_file_path, rom_name)

    def _choose_manual(self, scraper, rom_info: RomInfo, rom_name):
        """The manual record the user picked, or None when they backed out or nothing was found.

        Raises ManualSearchAborted when the search failed (the user was already told).
        """
        # First try an exact ROM identification. Keep the complete response so
        # the same game can be offered later without another lookup.
        hash_game = scraper.get_hash_manual_game(
            rom_info.game_system, rom_info.rom_file_path
        )
        hash_game_id = str(hash_game.get("id")) if isinstance(hash_game, dict) and hash_game.get("id") is not None else None
        hash_manuals = scraper.get_sorted_manuals_for_game(hash_game, rom_name)

        # A hash-identified game can be taken immediately, or the user can
        # continue to the broader title search.
        if hash_manuals:
            labels = scraper.get_manual_labels(hash_manuals)
            labels.append(Language.label("manualKeepSearching", "Keep searching..."))
            selected = ListOfOptionsSelectionMenu().get_selected_option_index(
                labels, self._game_name(hash_game), 0
            )
            if selected is None:
                return None
            if selected < len(hash_manuals):
                return hash_manuals[selected]

        # The title search excludes the hash result's ID. The saved hash result
        # is then prepended locally and marked, retaining its original media data.
        candidates = scraper.get_manual_game_candidates(
            rom_info.game_system,
            rom_info.rom_file_path,
            rom_name,
            exclude_game_ids=[hash_game_id] if hash_game_id else []
        )
        # Only offer the hash game again when it actually has manuals to pick from
        if hash_manuals:
            candidates.insert(0, hash_game)
        if not candidates:
            Display.display_message(Language.label(
                "manualScraperNoAlternatives", "No alternative game records with manuals were found."
            ), duration_ms=2000)
            return None

        labels = self._candidate_labels(scraper, candidates, hash_game_id, rom_name)
        while True:
            selected = ListOfOptionsSelectionMenu().get_selected_option_index(
                labels,
                Language.label("selectManualGameTitle", "Select ScreenScraper game"),
                0
            )
            if selected is None or not 0 <= selected < len(candidates):
                return None

            selected_game = candidates[selected]
            manuals = scraper.get_sorted_manuals_for_game(selected_game, rom_name)
            if not manuals:
                Display.display_message(Language.label(
                    "manualScraperNoManualsForGame", "No downloadable manuals are available for this game."
                ), duration_ms=2000)
                continue

            selected_manual = ListOfOptionsSelectionMenu().get_selected_option_index(
                scraper.get_manual_labels(manuals),
                self._game_name(selected_game),
                0
            )
            if selected_manual is None:
                # B from the region picker returns to the game-results list.
                continue
            if 0 <= selected_manual < len(manuals):
                return manuals[selected_manual]

    def _candidate_labels(self, scraper, candidates, hash_game_id, rom_name):
        labels = []
        for game in candidates:
            label = self._game_name(game)
            if hash_game_id is not None and str(game.get("id")) == hash_game_id:
                label = "* " + label
            regions = list(dict.fromkeys(
                manual_label(manual) for manual in scraper.get_sorted_manuals_for_game(game, rom_name)
            ))
            label += " [" + ", ".join(regions) + "]" if regions else " [No manual]"
            labels.append(label)
        # The ScreenScraper ID is only shown to tell apart entries that would look identical
        ambiguous = {label for label in labels if labels.count(label) > 1}
        return [
            label + " (ID " + str(game.get("id", "?")) + ")" if label in ambiguous else label
            for label, game in zip(labels, candidates)
        ]
