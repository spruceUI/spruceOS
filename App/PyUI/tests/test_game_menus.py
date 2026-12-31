"""The game, system, app and main menus: what they list, launch, remember and offer."""
import contextlib
import os
import signal
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport
from tests.ui_support import HeadlessUi, OutOfInput

from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from display.font_purpose import FontPurpose
from display.resize_type import ResizeType
from games.utils.box_art_resizer import BoxArtResizer
from games.utils.game_system import GameSystem
from games.utils.rom_list_verifier import RomListVerifier
from menus.app.app_menu import AppMenu
from menus.app.app_menu_popup import AppMenuPopup
from menus.app.app_utils import AppUtils
from menus.app.box_art_scraper_menu import BoxArtScraperMenu
from menus.app.hidden_apps_manager import AppsManager
from menus.games.collections.collections_add_menu import CollectionsAddMenu
from menus.games.collections.collections_management_menu import CollectionsManagementMenu
from menus.games.collections_menu import CollectionsMenu
from menus.games.favorites_menu import FavoritesMenu
from menus.games.game_config_menu import GameConfigMenu
from menus.games.game_select_menu import GameSelectMenu
from menus.games.game_select_menu_popup import GameSelectMenuPopup
from menus.games.game_system_select_menu import GameSystemSelectMenu
from menus.games.game_system_select_menu_popup import GameSystemSelectMenuPopup
from menus.games.in_game_menu_listener import InGameMenuListener
from menus.games.in_game_menu_popup import InGameMenuPopup
from menus.games.just_games_menu import JustGamesMenu
from menus.games.manual_menu_flow import ManualMenuFlow
from menus.games.muos_game_system_config import MuosGameSystemConfig
from menus.games.recents_menu import RecentsMenu
from menus.games.recents_menu_gs import RecentsMenuGS
from menus.games.retroarch_in_game_menu_popup import RetroarchInGameMenuPopup
from menus.games.search_games_for_system_menu import SearchGamesForSystemMenu
from menus.games.searched_roms_menu import SearchedRomsMenu
from menus.games.utils.cheevos_cache_manager import CheevosCacheManager
from menus.games.utils.cheevos_progress import CheevosProgress
from menus.games.utils.collections_manager import CollectionsManager
from menus.games.utils.custom_gameswitcher_list_manager import CustomGameSwitcherListManager
from menus.games.utils.favorites_manager import FavoritesManager
from menus.games.utils.raproxy_cli import RaproxyCli
from menus.games.utils.recents_manager import RecentsManager
from menus.games.utils.rom_info import RomInfo
from menus.games.utils.rom_select_options_builder import RomSelectOptions, RomSelectOptionsBuilder
from menus.language.language import Language
from menus.main_menu import LazySettingsMenu, MainMenu
from menus.main_menu_popup import MainMenuPopup
from menus.menu_preloader import MenuPreloader
from menus.menu_rehearsal import MenuRehearsal
from menus.settings.list_of_options_selection_menu import ListOfOptionsSelectionMenu
from themes.theme import Theme
from utils.cfw_system_config import CfwSystemConfig
from utils.py_ui_config import PyUiConfig
from utils.py_ui_state import PyUiState
from utils.scrapers.box_art_source import BoxArtAccount, BoxArtAccountTexts
from utils.scrapers.manual_scraper import ManualSearchAborted
from views.selection import Selection
from views.text_list_view import TextListView
from views.view_type import ViewType

A, B, X, MENU = ControllerInput.A, ControllerInput.B, ControllerInput.X, ControllerInput.MENU
LEFT, RIGHT, L1, R1 = (ControllerInput.DPAD_LEFT, ControllerInput.DPAD_RIGHT, ControllerInput.L1, ControllerInput.R1)


class GameMenuTestCase(unittest.TestCase):
    def start(self, **kwargs):
        self.ui = HeadlessUi(self, **kwargs)
        self.patch(RomSelectOptions, "_impl", RomSelectOptionsBuilder())
        self.patch(RomSelectOptionsBuilder, "_user_doesnt_want_to_resize", True)
        return self.ui

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def system(self, name="GBA"):
        return self.ui.device.get_game_system_utils().get_game_system_by_name(name)

    def rom(self, name="Alpha.gba", system="GBA", display_name=None):
        return RomInfo(self.system(system), str(self.ui.roms / system / name), display_name)

    def names(self, entries):
        return [entry.get_primary_text() for entry in entries]

    def launched(self):
        """The file names of the games started."""
        return [os.path.basename(what[1]) for what in self.ui.device.launched if what[0] == "game"]

    def play(self, run, *buttons):
        """Run a screen with these presses, stopping it if it wants more."""
        self.ui.press(*buttons)
        try:
            return run()
        except OutOfInput:
            return "still open"

    def typed(self, text):
        """Every on-screen keyboard answers with this text."""
        for module in ("menus.main_menu_popup", "menus.games.game_select_menu_popup", "menus.app.box_art_scraper_menu",
                       "menus.games.game_system_select_menu_popup", "menus.games.collections.collections_add_menu"):
            patcher = mock.patch(module + ".OnScreenKeyboard")
            patcher.start().return_value.get_input.side_effect = text if callable(text) else lambda *a, **k: text
            self.addCleanup(patcher.stop)


class GameSelectTest(GameMenuTestCase):
    def test_choosing_a_game(self):
        self.start()
        self.assertEqual(self.play(lambda: GameSelectMenu().run_rom_selection(self.system()), "down", "a", "b"), B)
        self.assertEqual(self.launched(), ["Beta.gba"])
        self.assertEqual([os.path.basename(r.rom_file_path) for r in RecentsManager.get_recents()], ["Beta.gba"])
        self.assertLessEqual({"Alpha", "Beta", "Gamma"}, self.ui.seen_texts())

    def test_the_last_game_is_selected_again(self):
        self.start()
        self.play(lambda: GameSelectMenu().run_rom_selection(self.system()), "down", "down", "b")
        self.play(lambda: GameSelectMenu().run_rom_selection(self.system()), "a", "b")
        self.assertEqual(self.launched(), ["Gamma.gba"])

    def test_the_list_is_only_gone_through_again_when_it_changed(self):
        self.start()
        Theme.set_game_selection_view_type(ViewType.TEXT_ONLY)
        with mock.patch.object(TextListView, "set_options", autospec=True, side_effect=TextListView.set_options) as set_options:
            self.play(lambda: GameSelectMenu().run_rom_selection(self.system()), "down", "down", "up", "b")
            self.assertEqual(set_options.call_count, 1)  # by the view itself, as it is made
            # A game added meanwhile shows once X's menu has built the list again
            self.play(lambda: GameSelectMenu().run_rom_selection(self.system()),
                      "x", lambda: self.ui.add_rom("GBA", "Aardvark.gba"), "b", "b")
        self.assertGreater(set_options.call_count, 2)
        self.assertIn("Aardvark", self.names(set_options.call_args.args[1]))

    def test_folders(self):
        self.start(setup=lambda ui: ui.add_rom("GBA", "Hacks/Delta.gba"))
        menu = GameSelectMenu()
        self.assertEqual(self.play(lambda: menu.run_rom_selection(self.system()), "a", "a", "b", "b"), B)
        self.assertEqual(self.launched(), ["Delta.gba"])
        # Left inside the folder, PyUI opens it again.
        folder = str(self.ui.roms / "GBA" / "Hacks")
        PyUiState.set_last_game_selection("Game Boy Advance", "", folder)
        self.assertEqual(self.play(lambda: GameSelectMenu().run_rom_selection(self.system()), "a", "b", "b"), B)
        self.assertEqual(self.launched(), ["Delta.gba"] * 2)
        self.assertEqual(PyUiState.get_last_game_selection("Game Boy Advance"), (folder, ""))

    def test_a_folder_that_is_one_game(self):
        def setup(ui):
            ui.add_system("PSP", label="PSP", extlist="pbp|iso", subfolder_launch_file="EBOOT.PBP")
            ui.add_rom("PSP", "Homebrew/EBOOT.PBP")
        self.start(setup=setup)
        menu = GameSelectMenu()
        self.play(lambda: menu.run_rom_selection(self.system("PSP")), "a", "b")
        self.assertEqual(self.launched(), ["EBOOT.PBP"])
        self.assertEqual([os.path.basename(r.rom_file_path) for r in RecentsManager.get_recents()], ["Homebrew"])

    def test_a_folder_can_launch_a_file_named_after_the_folder(self):
        def setup(ui):
            ui.add_system("THUMBY", label="Thumby", extlist="py", subfolder_launch_file_extension=".py")
            ui.add_rom("THUMBY", "Tiny Game/Tiny Game.py")
        self.start(setup=setup)
        self.play(lambda: GameSelectMenu().run_rom_selection(self.system("THUMBY")), "a", "b")
        self.assertEqual(self.launched(), ["Tiny Game.py"])
        self.assertEqual([os.path.basename(r.rom_file_path) for r in RecentsManager.get_recents()], ["Tiny Game"])

    def test_folder_matching_launch_is_opt_in(self):
        def setup(ui):
            ui.add_system("THUMBY", label="Thumby", extlist="py")
            ui.add_rom("THUMBY", "Tiny Game/Tiny Game.py")
        self.start(setup=setup)
        self.play(lambda: GameSelectMenu().run_rom_selection(self.system("THUMBY")), "a", "b")
        self.assertEqual(self.launched(), [])
        self.assertEqual(RecentsManager.get_recents(), [])

    def test_opening_a_folder_does_not_make_it_a_recent_game(self):
        def setup(ui):
            ui.add_system("PSP", label="PSP", extlist="pbp|iso", subfolder_launch_file="EBOOT.PBP")
            ui.add_rom("PSP", "Racing/Fast.iso")
        self.start(setup=setup)
        self.play(lambda: GameSelectMenu().run_rom_selection(self.system("PSP")), "a", "b", "b")
        self.assertIn("Fast", self.ui.seen_texts())
        self.assertEqual(RecentsManager.get_recents(), [])

    def test_tabs_when_there_is_no_main_menu(self):
        self.start(theme={"skipMainMenu": True})
        for button, expected in (("l1", L1), ("r1", R1)):
            self.assertIs(self.play(lambda: GameSelectMenu().run_rom_selection(self.system()), "down", button), expected)
        self.assertEqual(os.path.basename(PyUiState.get_last_game_selection("Game Boy Advance")[0]), "Gamma.gba")

    def test_select_changes_the_view(self):
        self.start()
        Theme.set_game_selection_view_type(ViewType.TEXT_ONLY)
        self.play(lambda: GameSelectMenu().run_rom_selection(self.system()), "select", "b")
        self.assertIs(Theme.get_game_selection_view_type(), ViewType.TEXT_AND_IMAGE)
        Theme.set_game_selection_view_type(ViewType.CAROUSEL)
        GameSelectMenuPopup().toggle_view()
        self.assertIs(Theme.get_game_selection_view_type(), ViewType.TEXT_ONLY)

    def test_only_games_can_be_started_in_kid_mode(self):
        self.start()
        self.ui.config.set_kid_mode_enabled(True)
        menu = GameSelectMenu()
        self.assertEqual(self.play(lambda: menu.run_rom_selection(self.system()), "x", "menu", "select", "b", "a"), "still open")
        self.assertEqual(self.launched(), ["Alpha.gba"])
        entry = menu._get_rom_list()[0]
        self.assertEqual([hint.button for hint in menu._get_bottom_bar_hints(entry)], [A])
        self.assertEqual(menu._get_bottom_bar_hints(None), [])

    def test_hints(self):
        self.start(setup=lambda ui: ui.add_rom("GBA", "Hacks/Delta.gba"))
        menu = GameSelectMenu()
        menu.game_system, menu.subfolder = self.system(), None
        folder, game = menu._get_rom_list()[:2]
        self.assertEqual([hint.button for hint in menu._get_bottom_bar_hints(game)], [A, B, X])
        self.assertNotEqual(menu._get_bottom_bar_hints(folder)[0].label, menu._get_bottom_bar_hints(game)[0].label)
        self.assertEqual([hint.button for hint in menu._get_bottom_bar_hints(None)], [B])

    def test_the_options_and_popup_open_for_the_selected_game(self):
        self.start()
        menu = GameSelectMenu()
        with mock.patch("menus.games.game_config_menu.GameConfigMenu") as options:
            self.play(lambda: menu.run_rom_selection(self.system()), "down", "x", "b")
        self.assertEqual(os.path.basename(options.call_args.args[1].rom_file_path), "Beta.gba")
        self.assertIn(Language.add_favorite(), self.names(options.call_args.args[2]()))
        options.return_value.show_config.assert_called_once_with("Beta.gba")
        with mock.patch.object(GameSelectMenuPopup, "run_game_select_popup_menu") as popup:
            self.play(lambda: menu.run_rom_selection(self.system()), "menu", "b")
        self.assertEqual(os.path.basename(popup.call_args.args[0].rom_file_path), "Beta.gba")

    def test_a_game_that_appears_is_shown_and_the_selection_stays(self):
        self.start()
        menu = GameSelectMenu()
        generation = {"value": 0}
        self.patch(RomListVerifier, "generation", lambda: generation["value"])

        def changed():
            (self.ui.roms / "GBA" / "Beta.gba").unlink()
            self.ui.add_rom("GBA", "Aaa.gba")
            os.utime(self.ui.roms / "GBA", (1, 1))
            generation["value"] += 1
        self.play(lambda: menu.run_rom_selection(self.system()), "down", "down", "l2", changed, "a", "a", "b")
        self.assertIn("Aaa", self.ui.seen_texts())

    def test_the_selection_after_a_refresh(self):
        self.start()
        menu = GameSelectMenu()
        menu.game_system, menu.subfolder = self.system(), None
        entries = menu._get_rom_list()
        keep = menu._keep_selection_on_refresh
        self.assertIsNone(keep(entries, None))
        self.assertEqual(keep(entries[1:], Selection(entries[2], X, 2)).get_index(), 1)
        gone = keep(entries[:2], Selection(entries[2], X, 2))
        self.assertEqual((gone.get_index(), gone.get_selection()), (1, entries[1]))
        nothing = keep([], Selection(entries[2], X, 2))
        self.assertEqual((nothing.get_index(), nothing.get_selection()), (0, None))

    def test_what_is_selected_after_a_game_is_deleted(self):
        self.start()
        menu = GameSelectMenu()
        menu.game_system, menu.subfolder = self.system(), None
        entries = menu._get_rom_list()
        for index, expected in ((0, "Beta.gba"), (2, "Beta.gba")):
            menu._restore_selection_after_rom_deletion("Game Boy Advance", entries, index)
            self.assertEqual(os.path.basename(PyUiState.get_last_game_selection("Game Boy Advance")[0]), expected)
        PyUiState.set_in_game_selection_screen(True)
        menu._restore_selection_after_rom_deletion("Game Boy Advance", entries[:1], 0)
        self.assertEqual(PyUiState.get_last_game_selection("Game Boy Advance"), (None, ""))
        self.assertFalse(PyUiState.get_in_game_selection_screen())

    def test_games_for_another_device_are_left_out(self):
        self.start(setup=lambda ui: ui.add_system("GBA", label="Game Boy Advance", extlist="gba", devices=["NOT_THIS"]))
        menu = GameSelectMenu()
        menu.game_system, menu.subfolder = self.system(), None
        self.assertEqual(menu._build_rom_list(), [])
        self.assertEqual(len(menu._build_rom_list(verify_system=False)), 3)

    def test_the_system_of_a_path(self):
        self.start()
        menu = GameSelectMenu()
        self.assertEqual(menu._extract_game_system(str(self.ui.roms / "GBA" / "Alpha.gba")), "GBA")
        with self.assertLogs("pyui-tests", "ERROR"):
            self.assertIsNone(menu._extract_game_system(os.path.abspath("elsewhere/Alpha.gba")))
        self.assertEqual(menu._remove_extension("a.b.gba"), "a.b")
        self.assertTrue(menu._is_favorite([SimpleNamespace(rom_path="x")], "x"))
        self.assertFalse(menu._is_favorite([], "x"))
        self.ui.add_rom("GBA", "Alpha.gba", image=True)
        self.assertTrue(menu._get_image_path(self.rom()).endswith("Alpha.png"))

    def test_a_running_game_is_listened_to(self):
        self.start()
        process = mock.Mock()
        self.patch(self.ui.device, "run_game", mock.Mock(return_value=process))
        menu = GameSelectMenu()
        with mock.patch.object(menu.in_game_menu_listener, "game_launched") as launched:
            menu.run_game(self.rom())
        self.assertIs(launched.call_args.args[0], process)


class ListMenusTest(GameMenuTestCase):
    """Favorites, Recents, the Game Switcher, Collections, searches and Kid Mode's list."""

    def test_favorites(self):
        self.start()
        FavoritesManager.add_favorite(self.rom("Gamma.gba"))
        FavoritesManager.add_favorite(self.rom("Beta.gba"))
        menu = FavoritesMenu()
        self.assertEqual(self.names(menu._get_rom_list()), ["Beta (GBA)", "Gamma (GBA)"])
        FavoritesManager.add_favorite(self.rom("Mario.nes", "FC"))
        sort = self.ui.row(menu.get_additional_menu_options(), Language.sort_favorites()).get_value()
        sort(X)
        self.assertEqual(self.names(menu._get_rom_list())[0], "Mario (FC)")
        sort(A)
        self.assertEqual(self.names(menu._get_rom_list()), ["Beta (GBA)", "Gamma (GBA)", "Mario (FC)"])
        self.play(menu.run_rom_selection, "down", "a", "b")
        self.assertEqual(self.launched(), ["Gamma.gba"])

    def test_favorites_with_nothing_in_them(self):
        self.start()
        self.assertEqual(self.play(FavoritesMenu().run_rom_selection, "a", "x", "menu", "b"), B)

    def test_recents(self):
        self.start()
        for rom in (self.rom("Alpha.gba", display_name="Alpha (GBA) (Game Boy Advance)"), self.rom("Mario.nes", "FC")):
            RecentsManager.add_game(rom)
        menu = RecentsMenu()
        self.assertEqual(self.names(menu._get_rom_list()), ["Mario (Famicom)", "Alpha (Game Boy Advance)"])
        self.assertEqual(menu.get_description(self.rom()), "Game Boy Advance")
        self.play(menu.run_rom_selection, "down", "a", "b")
        self.assertEqual(self.launched(), ["Alpha.gba"])
        self.assertEqual(self.names(menu._get_rom_list())[0], "Alpha (Game Boy Advance)")

    def test_only_the_last_thousand_recents_are_kept(self):
        self.start()
        games = [self.rom(f"{n}.gba") for n in range(3)]
        listed = mock.Mock()
        listed.get_games.return_value = games * 334
        with mock.patch.object(RecentsManager, "_recentsManager", listed):
            RecentsManager.add_game(games[0])
        self.assertEqual(listed.remove_game.call_count, 2)
        listed.get_games.return_value = games * 7
        with mock.patch.object(CustomGameSwitcherListManager, "_recentsManager", listed):
            CustomGameSwitcherListManager.add_game(games[0])
        self.assertEqual(listed.remove_game.call_count, 3)

    def test_the_game_switcher(self):
        self.start()
        for name in ("Alpha.gba", "Beta.gba", "Gamma.gba"):
            RecentsManager.add_game(self.rom(name))
        CustomGameSwitcherListManager.add_game(self.rom("Mario.nes", "FC"))
        self.ui.config.set_game_switcher_game_count(2)
        menu = RecentsMenuGS()
        self.ui.config.set_use_custom_gameswitcher_path(False)
        self.assertEqual(self.names(menu._get_rom_list()), ["Gamma (Game Boy Advance)", "Beta (Game Boy Advance)"])
        self.ui.config.set_use_custom_gameswitcher_path(True)
        self.assertEqual(self.names(menu._get_rom_list()), ["Mario (Famicom)"])
        self.assertFalse(menu.default_to_last_game_selection())
        Theme.set_view_type_for_game_switcher(ViewType.CAROUSEL)
        self.assertIs(menu.get_view_type(), ViewType.CAROUSEL)
        self.assertEqual(menu.get_game_select_use_vertical_carousel(), Theme.get_game_switcher_use_vertical_carousel())
        self.assertEqual(menu.get_set_top_bar_text_to_game_selection(),
                         Theme.get_set_top_bar_text_to_game_selection_for_game_switcher())
        for resize, full, expected in ((ResizeType.ZOOM, True, 1.0), (ResizeType.ZOOM, False, None), (ResizeType.FIT, True, None)):
            Theme.set_resize_type_for_game_switcher(resize)
            Theme.set_true_full_screen_game_switcher(full)
            self.assertIs(menu.full_screen_grid_resize_type(), resize)
            self.assertEqual(menu.get_image_resize_height_multiplier(), expected)
        self.play(menu.run_rom_selection, "a", "b")
        self.assertEqual(self.launched(), ["Mario.nes"])

    def test_no_game_switcher_list(self):
        self.start()
        with mock.patch.object(CustomGameSwitcherListManager, "_exists", False):
            CustomGameSwitcherListManager.add_game(self.rom())
            self.assertEqual(CustomGameSwitcherListManager.get_recents(), [])
            self.assertFalse(CustomGameSwitcherListManager.contains_game(self.rom()))
            self.assertFalse(CustomGameSwitcherListManager.remove_game(self.rom()))

    def test_collections(self):
        self.start()
        for name in ("Gamma.gba", "Alpha.gba"):
            CollectionsManager.add_game_to_collection("Best", self.rom(name))
        CollectionsManager.add_game_to_collection("Other", self.rom("Mario.nes", "FC"))
        menu = CollectionsMenu()
        names = self.names(menu._get_rom_list())
        self.assertEqual(sorted(names), ["Best", "Other"])
        moves = ["down"] * names.index("Best")
        self.assertEqual(self.play(menu.run_rom_selection, *moves, "menu", "a", "a", "b", "b"), B)
        self.assertEqual(self.launched(), ["Alpha.gba"])
        self.assertLessEqual({"Alpha (GBA)", "Gamma (GBA)"}, self.ui.seen_texts())
        # Left inside the collection, PyUI opens it again.
        PyUiState.set_last_game_selection("Collections", "Collection", "Best")
        self.assertEqual(self.play(CollectionsMenu().run_rom_selection, "a", "b", "b"), B)
        self.assertEqual(self.launched(), ["Alpha.gba"] * 2)
        self.assertEqual(PyUiState.get_last_game_selection("Collections"), ("Best", ""))

    def test_one_collection_alone(self):
        self.start()
        CollectionsManager.add_game_to_collection("Best", self.rom())
        menu = CollectionsMenu("Best")
        self.assertEqual(self.names(menu._get_rom_list()), ["Alpha (GBA)"])
        with mock.patch.object(GameSelectMenuPopup, "run_game_select_popup_menu") as popup:
            self.play(menu.run_rom_selection, "menu", "b")
        popup.assert_called_once()

    def test_x_on_a_collection(self):
        """It has no game settings and no file to delete, so the button does nothing and has no hint."""
        self.start()
        CollectionsManager.add_game_to_collection("Best", self.rom())
        menu = CollectionsMenu()
        self.assertEqual(self.play(menu.run_rom_selection, "x", "b"), B)
        self.assertEqual([hint.button for hint in menu._get_bottom_bar_hints(menu._get_rom_list()[0])], [A, B])

    def test_collection_images_may_come_from_a_folder_for_the_theme(self):
        self.start()
        CollectionsManager.add_game_to_collection("Best", self.rom())
        folder = Path(self.ui.device.get_collections_path())
        self.assertEqual(Path(CollectionsMenu()._get_rom_list()[0].get_image_path()), folder / "Imgs" / "Best.png")
        image = folder / self.ui.THEME / "Imgs" / "Best.png"
        image.parent.mkdir(parents=True)
        image.write_text("")
        self.assertEqual(Path(CollectionsMenu()._get_rom_list()[0].get_image_path()), image)

    def test_searches(self):
        def setup(ui):
            ui.add_rom("GBA", "Hacks/Alphabet.gba")
            ui.add_rom("GBA", "Alps/Other.gba")
        self.start(setup=setup)
        self.assertEqual(self.names(SearchedRomsMenu("ALP")._get_rom_list()), ["Alps", "Alphabet", "Alpha"])
        self.assertEqual(self.names(SearchedRomsMenu("MARIO")._get_rom_list()), ["Mario"])
        self.assertEqual(self.names(SearchGamesForSystemMenu(self.system(), "ALP")._get_rom_list()), ["Alps", "Alphabet", "Alpha"])
        self.assertEqual(SearchGamesForSystemMenu(self.system(), "MARIO")._get_rom_list(), [])
        self.assertEqual(self.play(SearchedRomsMenu("MARIO").run_rom_selection, "a", "b"), B)
        self.assertEqual(self.play(SearchGamesForSystemMenu(self.system(), "BETA").run_rom_selection, "a", "b"), B)
        self.assertEqual(self.launched(), ["Mario.nes", "Beta.gba"])
        self.assertLessEqual({"Game Search", "Game Boy Advance Search"}, self.ui.seen_texts())

    def test_kid_mode_lists_games_only(self):
        self.start(setup=lambda ui: ui.add_rom("GBA", "Hacks/Delta.gba"))
        menu = JustGamesMenu()
        self.assertEqual(sorted(self.names(menu._get_rom_list())), ["Alpha", "Beta", "Delta", "Gamma", "Mario"])
        self.assertFalse(menu.include_rom("Hacks", str(self.ui.roms / "GBA" / "Hacks")))
        self.play(menu.run_rom_selection, "a", "b")
        self.assertEqual(len(self.launched()), 1)

    def test_kid_mode_lists_the_games_in_folders(self):
        """The list has no folders to open, so it shows what is in them."""
        self.start(setup=lambda ui: ui.add_rom("GBA", "Hacks/Delta.gba"))
        self.assertIn("Delta", self.names(JustGamesMenu()._get_rom_list()))

    def test_screenshots_are_a_choice_per_list(self):
        self.start()
        from utils.consts import Consts
        for menu, screen in ((FavoritesMenu(), Consts.FAVORITES), (RecentsMenu(), Consts.RECENTS), (RecentsMenuGS(), Consts.GAME_SWITCHER),
                             (CollectionsMenu(), Consts.COLLECTIONS), (GameSelectMenu(), Consts.GAME_SELECT),
                             (JustGamesMenu(), Consts.GAME_SELECT), (SearchedRomsMenu(""), Consts.GAME_SELECT)):
            for wanted in (True, False):
                self.ui.config.set_use_savestate_screenshots(screen, wanted)
                self.assertEqual(menu.prefer_savestate_screenshot(), wanted)


class CollectionsEditTest(GameMenuTestCase):
    def test_adding_and_removing(self):
        self.start()
        CollectionsManager.add_game_to_collection("Best", self.rom("Beta.gba"))
        game = self.rom()
        menu = CollectionsManagementMenu(game)
        self.play(menu.show_menu, "a", "down", "a", "b")
        self.assertEqual(CollectionsManager.get_collections_containing_rom(game.rom_file_path), ["Best"])
        self.assertIn(Language.remove_from() + " Best", self.ui.seen_texts())
        self.play(menu.show_menu, "down", "a", "b")
        self.assertEqual(CollectionsManager.get_collections_containing_rom(game.rom_file_path), [])
        self.play(CollectionsAddMenu(game).show_menu, "b")

    def test_a_new_collection(self):
        self.start()
        for name, expected in (("", []), (None, []), ("Mine", ["Mine"])):
            self.typed(name)
            self.play(CollectionsAddMenu(self.rom()).show_menu, "a")
            self.assertEqual(CollectionsManager.get_collection_names(), expected)


class GamePopupTest(GameMenuTestCase):
    def options(self, rom=None, **kwargs):
        return GameSelectMenuPopup().get_game_options(rom or self.rom(), **kwargs)

    def use(self, label, rom=None, pressed=A):
        self.ui.row(self.options(rom), label).get_value()(pressed)

    def test_lists_a_game_can_be_on(self):
        self.start()
        self.ui.config.set_use_custom_gameswitcher_path(True)
        labels = self.names(self.options())
        for add, remove, is_on in ((Language.add_favorite(), Language.remove_favorite(), FavoritesManager.is_favorite),
                                   (Language.add_gameswitcher_game(), Language.remove_gameswitcher_game(),
                                    CustomGameSwitcherListManager.contains_game)):
            self.assertIn(add, labels)
            self.use(add)
            self.assertTrue(is_on(self.rom()))
            self.use(remove)
            self.assertFalse(is_on(self.rom()))
        self.assertNotIn(Language.remove_recents(), labels)
        RecentsManager.add_game(self.rom())
        self.use(Language.remove_recents())
        self.assertFalse(RecentsManager.is_recent(self.rom()))
        with mock.patch("menus.games.game_select_menu_popup.CollectionsManagementMenu") as collections:
            self.use(Language.add_remove_collection())
        collections.return_value.show_menu.assert_called_once_with()

    def test_simple_mode_offers_less(self):
        self.start()
        self.assertLessEqual({Language.download_boxart(), Language.select_boxart()}, set(self.names(self.options())))
        self.ui.config.set_simple_mode_enabled(True)
        self.assertFalse({Language.download_boxart(), Language.select_boxart()} & set(self.names(self.options())))

    def test_manuals_and_achievements(self):
        self.start(config={"cacheCheevosCmd": "cache.sh"})
        with mock.patch("menus.games.game_select_menu_popup.ManualMenuFlow") as flow, \
                mock.patch.object(CheevosProgress, "available", return_value=True), \
                mock.patch.object(CheevosProgress, "show_progress") as progress, \
                mock.patch.object(PyUiConfig, "get_cache_cheevos_cmd", return_value="cache.sh"), \
                mock.patch.object(CfwSystemConfig, "get_selected_value", return_value="True"), \
                mock.patch.object(GameSelectMenuPopup, "cache_for_offline_cheevos") as cache:
            self.use("Download Manual")
            self.use("Delete manual")
            self.use("View achievement progress", pressed=X)
            progress.assert_not_called()
            self.use("View achievement progress")
            self.use("Cache Achievements")
        flow.return_value.select_and_download.assert_called_once_with(A)
        flow.return_value.delete.assert_called_once_with(A)
        progress.assert_called_once()
        cache.assert_called_once()

    def test_caching_achievements(self):
        self.start()
        popup = GameSelectMenuPopup()
        with mock.patch("menus.games.game_select_menu_popup.subprocess.run") as run, \
                mock.patch.object(CheevosCacheManager, "refresh") as refresh, mock.patch.object(Display, "display_message") as message:
            for result, expected in ((subprocess.CompletedProcess([], 0, "one\nCached 5\n", ""), "Cached 5"),
                                     (subprocess.CompletedProcess([], 1, "", "Broken\n"), "Broken"),
                                     (subprocess.CompletedProcess([], 1, "", ""), "No response")):
                run.return_value = result
                popup.cache_for_offline_cheevos(A, self.rom())
                self.assertEqual(message.call_args.args[0], expected)
            refresh.assert_called_once_with()
            run.side_effect = OSError("missing")
            with self.assertLogs("pyui-tests", "ERROR"):
                popup.cache_for_offline_cheevos(A, self.rom())
            self.assertEqual(message.call_args.args[0], "Failed")

    def test_a_random_game_comes_from_the_folders_too(self):
        self.start(setup=lambda ui: ui.add_rom("GBA", "Hacks/More/Delta.gba"))
        menu = GameSelectMenu()
        menu.game_system, menu.subfolder = self.system(), None
        popup = GameSelectMenuPopup()
        entries = menu._get_rom_list()
        with mock.patch("menus.games.game_select_menu_popup.random.choice", side_effect=lambda games: games[-1]) as choice:
            popup.launch_random_game(X, entries)
            choice.assert_not_called()
            popup.launch_random_game(A, entries)
        self.assertEqual(len(choice.call_args.args[0]), 4)
        self.assertEqual(self.launched(), ["Delta.gba"])
        popup.launch_random_game(A, [])
        self.assertIn("No valid ROMs available to launch.", self.ui.seen_texts())

    def test_box_art_for_one_game(self):
        self.start()
        with mock.patch("menus.games.game_select_menu_popup.BoxArtScraper") as scraper:
            self.use(Language.download_boxart(), pressed=X)
            scraper.assert_not_called()
            self.use(Language.download_boxart())
        system, images = scraper.return_value.download_boxart_batch.call_args.args
        self.assertEqual((system, images), ("GBA", [("Alpha", str(self.ui.roms / "GBA" / "Imgs" / "Alpha.png"),
                                                     str(self.ui.roms / "GBA" / "Alpha.gba"))]))

    def select_art(self, rom, picked=0, images=("Alpha.png", "Zeta.png")):
        with mock.patch("menus.games.game_select_menu_popup.BoxArtScraper") as scraper, \
                mock.patch.object(ListOfOptionsSelectionMenu, "get_selected_option_index", return_value=picked) as pick, \
                mock.patch.object(BoxArtResizer, "patch_boxart_list"):
            scraper.return_value.get_image_list_for_system.return_value = images
            GameSelectMenuPopup().select_specific_boxart(A, rom)
        return scraper.return_value.download_remote_image_for_system, pick

    def test_choosing_the_art_replaces_the_old(self):
        self.start(setup=None)
        self.ui.add_rom("GBA", "Alpha.gba", image=True)
        art = self.ui.roms / "GBA" / "Imgs" / "Alpha.png"
        download, _ = self.select_art(self.rom(), picked=None)
        download.assert_not_called()
        self.assertTrue(art.exists())
        download, _ = self.select_art(self.rom(), images=None)
        download.assert_not_called()
        download, _ = self.select_art(self.rom())
        download.assert_called_once_with("GBA", "Alpha.png", str(art))
        self.assertFalse(art.exists())

    def test_choosing_art_for_a_pico_8_cart_keeps_the_game(self):
        """A cart is a .png, and is its own picture until it has another."""
        self.start(setup=self.pico)
        self.select_art(self.rom("Celeste.p8.png", "PICO8"))
        self.assertTrue((self.ui.roms / "PICO8" / "Celeste.p8.png").exists())

    @staticmethod
    def pico(ui):
        ui.add_system("PICO8", label="PICO-8", extlist="png|p8")
        ui.add_rom("PICO8", "Celeste.p8.png")

    def test_no_wifi_no_art(self):
        self.start()
        with mock.patch("menus.games.game_select_menu_popup.BoxArtScraper") as scraper:
            scraper.return_value.check_wifi.return_value = False
            GameSelectMenuPopup().select_specific_boxart(A, self.rom())
            scraper.return_value.get_image_list_for_system.assert_not_called()

    def test_the_art_list_starts_near_the_games_name(self):
        find = GameSelectMenuPopup().find_index_for_boxart
        self.assertEqual(find("Beta Two", ["Alpha.png", "beta.png", "Beta Tw.png"]), 2)
        self.assertEqual(find("Zeta", ["Alpha.png"]), 0)

    def test_the_popup(self):
        self.start()
        popup = GameSelectMenuPopup()
        with mock.patch.object(popup, "execute_game_search") as search:
            self.play(lambda: popup.run_game_select_popup_menu(self.rom()), "a")
        search.assert_called_once()
        with mock.patch.object(popup, "toggle_view") as toggle:
            self.play(lambda: popup.run_game_select_popup_menu(self.rom()), "up", "a")
            toggle.assert_called_once_with()
            self.play(lambda: popup.run_game_select_popup_menu(self.rom()), "up", "b")
            toggle.assert_called_once_with()

    def test_search(self):
        self.start()
        popup = GameSelectMenuPopup()
        self.typed("beta")
        self.assertEqual(self.play(lambda: popup.execute_game_search(self.system(), A), "a", "b"), B)
        self.assertEqual(self.launched(), ["Beta.gba"])
        self.typed(None)
        self.assertIsNone(popup.execute_game_search(self.system(), A))


class GameConfigTest(GameMenuTestCase):
    OPTIONS = {
        "core": {"display": "Core", "options": ["one", "two", "three"], "selected": "one"},
        "speed": {"display": "Speed", "options": ["slow", "fast"], "selected": "slow", "dependsOn": {"core": "two"}},
        "elsewhere": {"display": "Elsewhere", "devices": ["NOT_THIS"], "options": ["x"], "selected": "x"},
    }

    def setUp(self):
        def setup(ui):
            ui.add_system("GBA", label="Game Boy Advance", extlist="gba", menuOptions=self.OPTIONS,
                          launchlist=[{"name": "Tool", "launch": "tool.sh"}, {"name": "Never", "launch": "x", "devices": ["NOT_THIS"]}])
        self.start(setup=setup)
        self.game = self.rom(display_name="Alpha")
        self.deleted = mock.Mock()
        self.menu = GameConfigMenu(self.game.game_system, self.game, lambda: [], on_rom_deleted=self.deleted)
        self.config = self.game.game_system.game_system_config

    def show(self, *buttons):
        return self.play(lambda: self.menu.show_config("Alpha.gba"), *buttons, "b")

    def selected(self, name="core", key="Alpha.gba"):
        self.config.reload_config()
        return self.config.get_effective_menu_selection(name, key)

    def test_options(self):
        self.show("down", "right")
        self.assertEqual(self.selected(), "two")
        texts = self.ui.seen_texts()
        self.assertLessEqual({"Tool", "Core", "Speed", "Game Boy Advance Configuration"}, texts)
        self.assertFalse({"Never", "Elsewhere"} & texts)
        self.show("down", "left", "left")
        self.assertEqual(self.selected(), "three")
        self.show("down", "right", "a", "down", "a")
        self.assertEqual(self.selected(), "two")
        self.assertIsNone(self.play(lambda: self.menu.get_selected_index("Core", ["one"]), "b"))

    def test_an_override_is_this_games_alone(self):
        self.show("down", "x", "right")
        self.assertEqual((self.selected(), self.selected(key="Beta.gba")), ("two", "one"))
        self.assertIn("Core*", self.ui.seen_texts())
        self.show("down", "x")
        self.assertEqual(self.selected(), "one")

    def test_overriding_everything_and_back(self):
        toggle = self.menu.toggle_overridable_entries
        toggle(RIGHT, "Alpha.gba", ["core", "speed"])
        self.assertFalse(self.config.contains_menu_override("core", "Alpha.gba"))
        for expected in (True, False):
            toggle(A, "Alpha.gba", ["core", "speed"])
            for name in ("core", "speed"):
                self.assertEqual(self.config.contains_menu_override(name, "Alpha.gba"), expected)

    def test_a_selected_value_no_longer_offered(self):
        update = mock.Mock()
        with self.assertLogs("pyui-tests", "ERROR"):
            self.menu.change_indexed_array_option("core", LEFT, "Alpha.gba", False, ["one", "two"], "gone", update, None, None)
        update.assert_called_once_with("core", "two")

    def test_hints(self):
        self.assertEqual([h.button for h in self.menu._get_bottom_bar_hints(SimpleNamespace(get_extra_data=lambda: "overridable"))], [A, B, X])
        self.assertEqual([h.button for h in self.menu._get_bottom_bar_hints(None)], [A, B])

    def test_simple_mode_has_none_of_it(self):
        self.ui.config.set_simple_mode_enabled(True)
        self.menu.gen_additional_game_options = lambda: GameSelectMenuPopup().get_game_options(self.game)
        self.show()
        self.assertFalse({"Tool", "Core", Language.delete_rom()} & self.ui.seen_texts())

    def test_a_launch_option_runs_its_script(self):
        self.menu.run_launch_option(RIGHT, {"launch": "tool.sh"})
        self.assertEqual(self.ui.device.launched, [])
        self.menu.run_launch_option(A, {"launch": "tool.sh"})
        kind, folder, command = self.ui.device.launched[0]
        self.assertEqual((kind, Path(folder)), ("app", self.ui.card / "Emu" / "GBA"))
        self.assertIn("tool.sh", command)
        self.assertIn("Alpha.gba", command)
        with mock.patch("menus.games.game_config_menu.ScriptApp") as script:
            self.menu.run_launch_option(A, {"launch": "tool.sh", "launchInPyUI": True})
        script.return_value.run.assert_called_once()
        self.assertEqual(len(self.ui.device.launched), 1)

    def test_deleting_the_game(self):
        self.ui.add_rom("GBA", "Alpha.gba", image=True)
        FavoritesManager.add_favorite(self.game)
        RecentsManager.add_game(self.game)
        CollectionsManager.add_game_to_collection("Best", self.game)
        self.menu.delete_rom(RIGHT)
        self.ui.press("b")
        self.menu.delete_rom(A)
        self.assertTrue(os.path.exists(self.game.rom_file_path))
        self.ui.press("a")
        with self.assertRaises(SystemExit):
            self.menu.delete_rom(A)
        self.assertFalse(os.path.exists(self.game.rom_file_path))
        self.assertFalse((self.ui.roms / "GBA" / "Imgs" / "Alpha.png").exists())
        self.assertFalse(FavoritesManager.is_favorite(self.game) or RecentsManager.is_recent(self.game))
        self.assertEqual(CollectionsManager.get_games_in_collection("Best"), [])
        self.deleted.assert_called_once_with()

    def test_deleting_a_folder(self):
        self.ui.add_rom("GBA", "Hacks/Delta.gba")
        folder = RomInfo(self.system(), str(self.ui.roms / "GBA" / "Hacks"), "Hacks")
        self.ui.press("a")
        with self.assertRaises(SystemExit):
            GameConfigMenu(folder.game_system, folder, lambda: []).delete_rom(A)
        self.assertFalse(os.path.exists(folder.rom_file_path))

    def test_deleting_the_box_art(self):
        self.ui.add_rom("GBA", "Alpha.gba", image=True)
        art = self.ui.roms / "GBA" / "Imgs" / "Alpha.png"
        self.ui.press("b")
        self.menu.delete_boxart(A)
        self.menu.delete_boxart(RIGHT)
        self.assertTrue(art.exists())
        self.ui.press("a")
        self.menu.delete_boxart(A)
        self.assertFalse(art.exists())
        self.assertTrue(os.path.exists(self.game.rom_file_path))

    def test_deleting_the_box_art_of_a_pico_8_cart_keeps_the_game(self):
        """A cart is a .png, and is its own picture until it has another."""
        GamePopupTest.pico(self.ui)
        game = self.rom("Celeste.p8.png", "PICO8", "Celeste")
        self.ui.press("a")
        with contextlib.suppress(FileNotFoundError):  # test_deleting_the_box_art is about that
            GameConfigMenu(game.game_system, game, lambda: []).delete_boxart(A)
        self.assertTrue(os.path.exists(game.rom_file_path))

    def test_deleting_the_box_art_keeps_the_save_state_picture(self):
        """It belongs to the save state: RetroArch shows it when loading one."""
        picture = self.ui.root / "state.png"
        picture.write_text("")
        self.patch(self.ui.device, "get_save_state_image", lambda rom: str(picture))
        self.ui.press("a")
        with contextlib.suppress(FileNotFoundError):  # test_deleting_the_box_art is about that
            self.menu.delete_boxart(A)
        self.assertTrue(picture.exists())

    def test_options_on_muos(self):
        """muOS's own systems have no config.json, so no options to offer."""
        system = GameSystem([str(self.ui.roms / "GBA")], "GBA", MuosGameSystemConfig("GBA", "Nintendo Game Boy Advance"))
        game = RomInfo(system, self.game.rom_file_path, "Alpha")
        self.play(lambda: GameConfigMenu(system, game, lambda: []).show_config("Alpha.gba"), "b")
        self.assertIn(Language.delete_rom(), self.ui.seen_texts())


class SystemSelectTest(GameMenuTestCase):
    def build(self, **menus):
        names = ("app_menu", "favorites_menu", "collections_menu", "recents_menu", "settings_menu")
        self.menus = {name: mock.Mock() for name in names}
        return GameSystemSelectMenu(SimpleNamespace(**self.menus))

    def test_choosing_a_system(self):
        self.start()
        menu = self.build()
        self.assertEqual(self.names(menu.systems_list), ["Famicom", "Game Boy Advance"])
        self.play(menu.run_system_selection, "right", "a", "a", "b", "b")
        self.assertEqual(len(self.launched()), 1)
        self.assertEqual(PyUiState.get_last_system_selection(), "Game Boy Advance")

    def test_back_in_the_system_after_a_game(self):
        self.start()
        PyUiState.set_last_system_selection("Game Boy Advance")
        PyUiState.set_in_game_selection_screen(True)
        menu = self.build()
        self.assertEqual(menu.selected.get_index(), 1)
        self.play(menu.run_system_selection, "a", "b", "b")
        self.assertEqual(self.launched(), ["Alpha.gba"])
        self.assertIsNone(PyUiState.get_in_game_selection_screen())

    def left_in(self, name, label):
        PyUiState.set("lastSystemName", name)
        PyUiState.set_last_system_selection(label)
        PyUiState.set_in_game_selection_screen(True)

    def test_after_a_game_its_list_does_not_wait_for_the_other_systems(self):
        self.start()
        self.play(self.build().run_system_selection, "right", "a", "a", "b", "b")
        self.assertEqual(PyUiState.get("lastSystemName"), "GBA")
        self.left_in("GBA", "Game Boy Advance")
        with mock.patch.object(GameSystemSelectMenu, "build_system_list", autospec=True,
                               side_effect=GameSystemSelectMenu.build_system_list) as build:
            menu = self.build()
            build.assert_not_called()
            self.play(menu.run_system_selection, "a", build.assert_not_called, "b", build.assert_called_once, "a", "b", "b")
            build.assert_called_once()
        self.assertEqual(self.launched(), ["Alpha.gba", "Alpha.gba"])
        self.assertEqual(menu.selected.get_index(), 1)
        self.assertIsNone(PyUiState.get_in_game_selection_screen())

    def test_the_system_left_may_be_gone_or_not_what_was_open(self):
        self.start()
        for name, label in (("GONE", "Game Boy Advance"), ("GBA", Language.recents()), (None, "Famicom")):
            with self.subTest(name=name, label=label):
                self.left_in(name, label)
                menu = self.build()
                self.assertIsNone(menu.last_system)
                self.assertEqual(self.names(menu.systems_list), ["Famicom", "Game Boy Advance"])
        self.left_in("GBA", "Game Boy Advance")
        PyUiState.set_in_game_selection_screen(False)
        self.assertIsNone(self.build().last_system)

    def test_a_single_system_is_judged_like_all_of_them(self):
        def setup(ui):
            ui.add_system("EMPTY", label="No games")
        self.start(setup=setup)
        utils = Device.get_device().get_game_system_utils()
        self.assertEqual([utils.get_active_system(system.system_name) for system in utils.get_active_systems()], utils.get_active_systems())
        for name in ("EMPTY", "NOT THERE"):
            self.assertIsNone(utils.get_active_system(name))

    def test_tabs(self):
        self.start(theme={"skipMainMenu": True})
        for button, expected in (("l1", L1), ("r1", R1)):
            self.assertIs(self.play(self.build().run_system_selection, button), expected)
            self.assertIs(self.play(self.build().run_system_selection, "a", button), expected)
            PyUiState.set_in_game_selection_screen(True)
            PyUiState.set_last_system_selection("Famicom")
            self.assertIs(self.play(self.build().run_system_selection, button), expected)
            PyUiState.set_in_game_selection_screen(False)
        self.assertEqual(self.play(self.build().run_system_selection, "b"), "still open")

    def test_counts(self):
        self.start()
        menu = self.build()
        texts = [entry.get_description() for entry in menu.systems_list]
        self.assertEqual(texts, ["Famicom - 1 game - System 1 of 2", "Game Boy Advance - 3 games - System 2 of 2"])

    def test_the_other_menus_in_the_list(self):
        self.start(theme={"skipMainMenu": True, "showExtrasInSystemSelectMenu": True, "recentsEnabled": True, "collectionsEnabled": True})
        menu = self.build()
        names = self.names(menu.systems_list)
        extras = {Language.recents(): ("recents_menu", "run_rom_selection"), Language.favorites(): ("favorites_menu", "run_rom_selection"),
                  Language.collections(): ("collections_menu", "run_rom_selection"), Language.apps(): ("app_menu", "run_app_selection"),
                  Language.settings(): ("settings_menu", "show_menu")}
        self.assertEqual(names[3:5], ["Famicom", "Game Boy Advance"])
        for label, (name, method) in extras.items():
            entry = self.ui.row(menu.systems_list, label)
            entry.get_value()(MENU)
            getattr(self.menus[name], method).assert_not_called()
            entry.get_value()(A)
            getattr(self.menus[name], method).assert_called_once_with()
        for setter in (Theme.set_recents_enabled, Theme.set_favorites_enabled, Theme.set_collections_enabled,
                       Theme.set_apps_enabled, Theme.set_settings_enabled):
            setter(False)
        self.assertEqual(self.names(self.build().systems_list), ["Famicom", "Game Boy Advance"])

    def test_icons_of_the_other_menus_may_come_from_the_system_icons(self):
        self.start()
        menu = self.build()
        with mock.patch.object(Theme, "get_system_icon", return_value=None), \
                mock.patch.object(Theme, "get_system_icon_selected", return_value=None):
            self.assertEqual((menu.get_main_menu_icon("apps", "own"), menu.get_main_menu_icon_selected("apps", "own")), ("own", "own"))
        with mock.patch.object(Theme, "get_system_icon", return_value="i"), \
                mock.patch.object(Theme, "get_system_icon_selected", return_value="s"):
            self.assertEqual((menu.get_main_menu_icon("apps", "own"), menu.get_main_menu_icon_selected("apps", "own")), ("i", "s"))

    def test_a_systems_icon(self):
        def setup(ui):
            ui.add_system("NES", label="Nintendo")
            ui.add_rom("NES", "a.rom")
        self.start(setup=setup)
        icon, chosen = self.ui.root / "icon.png", self.ui.root / "sel.png"
        icon.write_text("")

        def images(system, found):
            with mock.patch.object(Theme, "get_system_icon", side_effect=lambda name: str(icon) if name == found else None), \
                    mock.patch.object(Theme, "get_system_icon_selected", side_effect=lambda name: str(chosen) if name == found else None), \
                    mock.patch.object(Theme, "get_default_system_icon", return_value=None):
                return GameSystemSelectMenu.get_images(system)
        for found in ("icon", "gba", "game boy advance"):
            self.assertEqual(images(self.system(), found), (str(icon), str(icon)))
        chosen.write_text("")
        self.assertEqual(images(self.system(), "gba"), (str(icon), str(chosen)))
        self.assertEqual(images(self.system(), "none"), (None, None))
        self.assertEqual(images(self.system("NES"), "fc"), (str(icon), str(icon)))
        own = self.ui.card / "Emu" / "NES" / "icon.png"
        own.write_text("")
        self.assertEqual([Path(p) for p in images(self.system("NES"), "none")], [own, own])
        self.ui.add_system("BARE", label="Bare", icon=None)
        self.assertEqual(GameSystemSelectMenu.get_system_name_for_icon(self.system("BARE").game_system_config), "bare")

    def test_the_popup_opens_from_a_system(self):
        self.start()
        menu = self.build()
        with mock.patch.object(GameSystemSelectMenuPopup, "run_popup_menu_selection", return_value=None) as popup:
            self.play(menu.run_system_selection, "menu", "b")
        self.assertEqual(popup.call_args.args[0].display_name, "Famicom")
        self.assertEqual([hint.button for hint in menu._get_bottom_bar_hints(None)], [A, B])


class SystemPopupTest(GameMenuTestCase):
    def test_menus(self):
        self.start(theme={"skipMainMenu": True})
        popup = GameSystemSelectMenuPopup()
        path = "menus.games.game_system_select_menu_popup."
        for index, target in enumerate(("RecentsMenu.run_rom_selection", "FavoritesMenu.run_rom_selection",
                                        "CollectionsMenu.run_rom_selection", "AppMenu.run_app_selection")):
            with mock.patch(path + target) as opened:
                self.play(lambda: popup.run_popup_menu_selection(self.system()), *["down"] * index, "b")
                opened.assert_not_called()
                self.play(lambda: popup.run_popup_menu_selection(self.system()), *["down"] * index, "a")
                opened.assert_called_once_with()
        with mock.patch("menus.settings.basic_settings_menu.BasicSettingsMenu.show_menu") as opened:
            popup.open_settings(X)
            opened.assert_not_called()
            popup.open_settings(A)
            opened.assert_called_once_with()

    def test_searches(self):
        self.start()
        popup = GameSystemSelectMenuPopup()
        self.typed("a")
        self.play(lambda: popup.run_popup_menu_selection(self.system()), "a", "a", "b")
        self.play(lambda: popup.run_popup_menu_selection(self.system()), "down", "a", "a", "b")
        self.assertEqual(len(self.launched()), 2)
        self.typed(None)
        self.assertIsNone(popup.execute_game_search(self.system(), A))
        self.assertIsNone(popup.all_system_game_search(A))

    def test_missing_box_art(self):
        self.start()
        self.ui.add_rom("GBA", "Beta.gba", image=True)
        with mock.patch("menus.games.game_system_select_menu_popup.BoxArtScraper") as scraper:
            GameSystemSelectMenuPopup().download_boxart(X, self.system())
            scraper.assert_not_called()
            GameSystemSelectMenuPopup().download_boxart(A, self.system())
        system, images = scraper.return_value.download_boxart_batch.call_args.args
        self.assertEqual((system, [name for name, _, _ in images]), ("GBA", ["Alpha", "Gamma"]))

    def test_keeping_a_system_offline(self):
        self.start()
        popup = GameSystemSelectMenuPopup()
        watched = set()
        with mock.patch.object(RaproxyCli, "enabled", return_value=True), \
                mock.patch.object(RaproxyCli, "is_watched", side_effect=watched.__contains__), \
                mock.patch.object(RaproxyCli, "watch_folder", side_effect=lambda path, title: watched.add(path)), \
                mock.patch.object(RaproxyCli, "unwatch_folder", side_effect=watched.discard):
            popup.toggle_system_offline(X, self.system())
            self.assertEqual(watched, set())
            self.play(lambda: popup.run_popup_menu_selection(self.system()), "up", "a")
            self.assertEqual(watched, set(self.system().folder_paths))
            self.play(lambda: popup.run_popup_menu_selection(self.system()), "up", "a")
            self.assertEqual(watched, set())


class AppMenuTest(GameMenuTestCase):
    def test_running_an_app(self):
        self.start()
        self.play(AppMenu().run_app_selection, "down", "down", "a", "b")
        kind, folder, launch = self.ui.device.launched[0]
        self.assertEqual((kind, Path(folder).name, Path(launch).name), ("app", "Files", "launch.sh"))
        self.assertEqual(PyUiState.get_last_app_selection(), "Files")
        self.assertLessEqual({"Files", "Music", "Boxart Scraper", "Activity Tracker"}, self.ui.seen_texts())

    def test_apps_that_stay_in_pyui(self):
        self.start()
        app = SimpleNamespace(get_launch=lambda: "x.sh", get_folder=lambda: "folder", get_pyui_entry=lambda: "app:main",
                              get_launch_in_pyui=lambda: True)
        with mock.patch("menus.app.app_menu.NativeApp") as native, mock.patch("menus.app.app_menu.ScriptApp") as script:
            AppMenu().handle_app_selection(app)
            native.return_value.run.assert_called_once_with("folder", "app:main")
            app.get_pyui_entry = lambda: None
            AppMenu().handle_app_selection(app)
            script.return_value.run.assert_called_once_with("folder", "x.sh")
            self.assertEqual(self.ui.device.launched, [])
            script.return_value.run.return_value = False
            AppMenu().handle_app_selection(app)
        self.assertEqual(self.ui.device.launched, [("app", "folder", "x.sh")])

    def test_which_apps_are_listed(self):
        def setup(ui):
            ui.add_app("Elsewhere", devices=["NOT_THIS"])
            ui.add_app("Advanced", hideInSimpleMode=True)
        self.start(setup=setup)
        self.play(AppMenu().run_app_selection, "b")
        self.assertIn("Advanced", self.ui.texts())
        self.assertNotIn("Elsewhere", self.ui.texts())
        self.ui.config.set_simple_mode_enabled(True)
        self.play(AppMenu().run_app_selection, "b")
        self.assertFalse({"Advanced", "Boxart Scraper", "Activity Tracker"} & set(self.ui.texts()))

    def test_hiding_an_app(self):
        self.start()
        music = next(app for app in self.ui.device.get_app_finder().get_apps() if app.get_label() == "Music")
        PyUiState.set_last_app_selection("Music")
        menu = AppMenu()
        self.play(menu.run_app_selection, "menu", "a", "b")
        self.assertTrue(AppsManager.is_hidden(music))
        self.assertNotIn("Music", self.ui.texts())
        self.play(menu.run_app_selection, "menu", "down", "a", "b")
        self.assertTrue(menu.show_all_apps)
        self.assertIn(Language.hidden_app_label("Music"), self.ui.texts())
        AppMenuPopup(True).toggle_hiding_app(music, X)
        self.assertTrue(AppsManager.is_hidden(music))
        AppMenuPopup(True).toggle_hiding_app(music, A)
        self.assertFalse(AppsManager.is_hidden(music))

    def test_the_popup_with_no_app(self):
        self.start()
        self.assertFalse(self.play(lambda: AppMenuPopup(True).run_app_menu_popup(None), "a"))
        self.assertTrue(self.play(lambda: AppMenuPopup(True).run_app_menu_popup(None), "b"))

    def test_l1_and_r1_change_the_tab(self):
        self.start(theme={"skipMainMenu": True})
        for button, expected in (("l1", L1), ("r1", R1)):
            with self.subTest(button=button):
                self.assertIs(self.play(AppMenu().run_app_selection, button), expected)
        self.assertEqual([hint.button for hint in AppMenu()._get_bottom_bar_hints(None)], [A])

    def test_an_apps_icon(self):
        self.start()
        folder = self.ui.card / "App" / "Files"
        for name, given in (("icon.png", "gone.png"), ("own.png", "own.png")):
            (folder / name).write_text("")
            self.assertEqual(Path(AppUtils.get_icon(str(folder), given)), folder / name)
        self.assertEqual(AppUtils.get_icon(None, str(folder / "own.png")), str(folder / "own.png"))
        with mock.patch.object(Theme, "get_app_icon", return_value=str(folder / "icon.png")):
            with mock.patch.object(Theme, "get_cfw_default_icon") as default:  # slow, so only without one
                self.assertEqual(AppUtils.get_icon(str(folder), "own.png"), str(folder / "icon.png"))
            default.assert_not_called()
        self.assertIsNone(AppUtils.get_icon(None, "never.png"))

    def test_an_app_with_no_icon_or_description(self):
        def setup(ui):
            TestSupport.write_json(ui.card / "App" / "Plain" / "config.json", {"label": "Plain", "launch": "launch.sh"})
        self.start(setup=setup)
        self.play(AppMenu().run_app_selection, "b")
        self.assertIn("Plain", self.ui.seen_texts())


class BoxArtScraperMenuTest(GameMenuTestCase):
    TEXTS = BoxArtAccountTexts(sign_in="Sign in to Art", sign_out="Art: me (sign out)", username_prompt="name", password_prompt="password",
                               checking="Checking...", signed_in="Signed in as me.", sign_out_title="Sign out of Art",
                               sign_out_prompt=["Sign out me?", "Really?"])

    def setUp(self):
        self.start()
        self.account = mock.Mock(spec=BoxArtAccount, **{"is_signed_in.return_value": False, "texts.return_value": self.TEXTS})
        patcher = mock.patch("menus.app.box_art_scraper_menu.BoxArtSources")
        self.accounts = patcher.start().return_value.create.return_value.accounts
        self.accounts.return_value = [self.account]
        self.addCleanup(patcher.stop)

    def test_choices(self):
        menu = BoxArtScraperMenu()
        with mock.patch("menus.app.box_art_scraper_menu.BoxArtScraper") as art, mock.patch.object(menu, "sign_in") as sign_in, \
                mock.patch.object(menu, "sign_out") as sign_out:
            self.play(menu.run, "a", "down", "a", "b")
            art.return_value.scrape_boxart.assert_called_once_with()
            sign_in.assert_called_once_with(self.account)
            self.account.is_signed_in.return_value = True
            self.play(menu.run, "down", "a", "b")
            sign_out.assert_called_once_with(self.account)
        self.assertIn("Art: me (sign out)", self.ui.seen_texts())

    def test_without_accounts_there_is_only_the_download(self):
        self.accounts.return_value = []
        self.play(BoxArtScraperMenu().run, "b")
        self.assertIn("Download missing box art", self.ui.seen_texts())
        self.assertNotIn("Sign in to Art", self.ui.seen_texts())

    def sign_in(self, *answers, wifi=True):
        self.device_wifi = self.patch(self.ui.device, "is_wifi_enabled", lambda: wifi)
        answers = list(answers)
        self.typed(lambda *a, **k: answers.pop(0))
        BoxArtScraperMenu().sign_in(self.account)
        return self.ui.texts()

    def test_signing_in(self):
        self.assertIn("Wifi must be connected", self.sign_in(wifi=False))
        self.sign_in(None)
        self.sign_in("me", "")
        self.account.sign_in.assert_not_called()
        self.account.sign_in.return_value = None
        self.assertIn("Signed in as me.", self.sign_in("me", "secret"))
        self.account.sign_in.assert_called_once_with("me", "secret")

    def test_a_login_that_is_refused(self):
        self.account.sign_in.return_value = "Wrong password"
        self.assertIn("Wrong password", self.sign_in("me", "secret"))

    def test_signing_out(self):
        self.ui.press("b", "a")
        BoxArtScraperMenu().sign_out(self.account)
        self.account.sign_out.assert_not_called()
        self.assertLessEqual({"Sign out me?", "Really?"}, self.ui.seen_texts())
        BoxArtScraperMenu().sign_out(self.account)
        self.account.sign_out.assert_called_once_with()


class MenuRehearsalTest(GameMenuTestCase):
    def setUp(self):
        self.patch(MenuPreloader, "finished", True)
        self.patch(MenuRehearsal, "IDLE_SECONDS", -1)

    def drawn_text(self, text):
        return any(text == key[0] for key in Display._text_texture_cache.cache)

    def test_home_prepares_its_menus_without_showing_them(self):
        self.start()
        self.patch(PyUiState, "_data", {})
        self.assertEqual(self.play(MainMenu().run_main_menu_selection), "still open")
        for text in ("Files", "Game Boy Advance", Language.power_off()):  # Apps, Games, Settings
            self.assertTrue(self.drawn_text(text), text)
            self.assertNotIn(text, self.ui.seen_texts())
        self.assertIsNone(Display.rehearsal)
        self.assertEqual(PyUiState._data, {})
        self.assertGreater(Display.unchanged_frames(), 2)  # it does not look as if Home changed

    def test_a_menu_opens_as_usual_afterwards(self):
        self.start()
        menu = MainMenu()
        idle = [lambda: None] * 8
        steps = {"App": "Files", "Game": "Game Boy Advance", "Setting": Language.power_off()}
        order = [option.get_value() for option in menu.build_options()]
        buttons = []
        for name in order:
            if name in steps:
                buttons += ["a", lambda text=steps[name]: self.assertIn(text, self.ui.texts()), "b"]
            buttons.append("right")
        self.assertEqual(self.play(menu.run_main_menu_selection, *idle, *buttons), "still open")

    def test_what_is_prepared(self):
        self.start()
        self.patch(PyUiState, "_data", {})
        self.assertEqual(len(MainMenu().build_rehearsal()._waiting), 3)
        PyUiState._data["inGameSelectionScreen"] = True  # opening Games would go on to a system's games
        self.assertEqual(len(MainMenu().build_rehearsal()._waiting), 2)
        Theme.set_apps_enabled(False)
        self.assertEqual(len(MainMenu().build_rehearsal()._waiting), 1)

    def test_only_while_the_user_is_idle(self):
        self.start()
        Display._screen_changed()
        opened = mock.Mock()
        for target, name, value in ((MenuPreloader, "finished", False), (Controller, "last_controller_input", A),
                                    (MenuRehearsal, "IDLE_SECONDS", 1000)):
            with mock.patch.object(target, name, value):
                MenuRehearsal([opened]).continue_if_idle()
        opened.assert_not_called()
        rehearsal = MenuRehearsal([opened])
        for _ in range(3):
            rehearsal.continue_if_idle()
        opened.assert_called_once_with()

    def test_a_button_ends_it_and_it_starts_again_later(self):
        self.start()
        drawn = []

        def menu():
            for text in ("one", "two", "three"):
                Display.render_text(text, 0, 0, (0, 0, 0), FontPurpose.LIST)
                drawn.append(text)
                if len(drawn) == 1:
                    self.ui.press("a")
            Display.present()
            drawn.append("shown")
        frames = len(self.ui.frames)
        rehearsal = MenuRehearsal([menu])
        Controller.last_input_time = 0
        rehearsal.continue_if_idle()
        self.assertEqual(drawn, ["one"])
        self.assertEqual(self.ui.unplayed, [A])  # still there for Home, which must not take it for an old one
        self.assertTrue(Controller.get_input())
        Controller.clear_last_input()
        rehearsal.continue_if_idle()
        self.assertEqual(drawn, ["one", "one", "two", "three"])
        self.assertEqual(len(self.ui.frames), frames)

    def test_a_menu_that_fails_is_left_alone(self):
        self.start()
        opened = mock.Mock(side_effect=ValueError("broken"))
        rehearsal = MenuRehearsal([opened])
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            rehearsal.continue_if_idle()
        rehearsal.continue_if_idle()
        opened.assert_called_once_with()
        self.assertIsNone(Display.rehearsal)

    def test_the_farewell_is_shown_even_then(self):
        self.start()
        Display.rehearsal = mock.Mock()
        Display.present_farewell()
        self.assertIsNone(Display.rehearsal)


class MainMenuTest(GameMenuTestCase):
    MENUS = {"Game": ("system_select_menu", "run_system_selection"), "App": ("app_menu", "run_app_selection"),
             "Favorite": ("favorites_menu", "run_rom_selection"), "Collection": ("collections_menu", "run_rom_selection"),
             "Recent": ("recents_menu", "run_rom_selection"), "Setting": ("settings_menu", "show_menu")}

    EVERYTHING = {"recentsEnabled": True, "collectionsEnabled": True, "favoritesEnabled": True}

    def menu_with_stand_ins(self):
        menu = MainMenu()
        for name, _ in self.MENUS.values():
            setattr(menu, name, mock.Mock())
        return menu

    def test_the_menus(self):
        self.start()
        menu = MainMenu()
        self.assertIsInstance(menu.settings_menu, LazySettingsMenu)
        for name, kind in (("app_menu", AppMenu), ("favorites_menu", FavoritesMenu), ("collections_menu", CollectionsMenu),
                           ("recents_menu", RecentsMenu), ("system_select_menu", GameSystemSelectMenu), ("popup_menu", MainMenuPopup)):
            self.assertIsInstance(getattr(menu, name), kind)
            self.assertIs(getattr(menu, name), getattr(menu, name))

    def test_settings_are_made_once(self):
        self.start()
        lazy = LazySettingsMenu()
        with mock.patch("menus.settings.basic_settings_menu.BasicSettingsMenu") as settings:
            lazy.show_menu()
            lazy.show_menu()
        settings.assert_called_once_with()
        self.assertEqual(settings.return_value.show_menu.call_count, 2)

    def test_what_is_built_at_startup(self):
        self.start()
        for selection, theme, expected in (("Game", {}, True), (None, {}, False), (None, {"skipMainMenu": True}, True),
                                           ("App", {"skipMainMenu": True}, False), ("Setting", {"mergeMainMenuAndGameMenu": True}, False)):
            Theme._data.pop("skipMainMenu", None)
            Theme._data.pop("mergeMainMenuAndGameMenu", None)
            Theme._data.update(theme)
            PyUiState.set_last_main_menu_selection(selection)
            menu = MainMenu()
            menu.build_startup_menu()
            self.assertEqual("system_select_menu" in vars(menu), expected, (selection, theme))
        self.ui.config.set_kid_mode_enabled(True)
        PyUiState.set_last_main_menu_selection("Game")
        menu = MainMenu()
        menu.build_startup_menu()
        self.assertNotIn("system_select_menu", vars(menu))

    def test_options(self):
        self.start(theme=self.EVERYTHING)
        options = MainMenu().build_options()
        self.assertEqual({option.get_value() for option in options}, set(self.MENUS))
        for setter in (Theme.set_recents_enabled, Theme.set_favorites_enabled, Theme.set_collections_enabled,
                       Theme.set_apps_enabled, Theme.set_settings_enabled):
            setter(False)
        self.assertEqual([option.get_value() for option in MainMenu().build_options()], ["Game"])
        order = MainMenu().reorder_options([Language.settings(), Language.games()], options)
        self.assertEqual([option.get_value() for option in order[:2]], ["Setting", "Game"])

    def test_each_option_opens_its_menu(self):
        self.start()
        menu = self.menu_with_stand_ins()
        for value, (name, method) in self.MENUS.items():
            opened = getattr(getattr(menu, name), method)
            opened.side_effect = lambda value=value: self.assertEqual(
                PyUiState.get_last_main_menu_selection(), None if value == "Setting" else value)
            menu.launch_selection(value)
            opened.assert_called_once_with()
            self.assertIsNone(PyUiState.get_last_main_menu_selection())
        menu.launch_selection(None)

    def test_running_it(self):
        self.start()
        menu = self.menu_with_stand_ins()
        menu.popup_menu = mock.Mock()
        first = menu.build_options()[0].get_value()
        name, method = self.MENUS[first]
        self.assertEqual(self.play(menu.run_main_menu_selection, "a", "menu"), "still open")
        getattr(getattr(menu, name), method).assert_called_once_with()
        menu.popup_menu.run_popup_menu_selection.assert_called_once_with()
        self.assertEqual([hint.button for hint in menu._get_bottom_bar_hints(None)], [A])

    def test_the_menu_a_game_was_started_from_opens_first(self):
        self.start()
        menu = self.menu_with_stand_ins()
        PyUiState.set_last_main_menu_selection("Favorite")
        self.play(menu.run_main_menu_selection)
        menu.favorites_menu.run_rom_selection.assert_called_once_with()

    def test_the_tabs(self):
        self.start(theme={"skipMainMenu": True})
        menu = self.menu_with_stand_ins()
        opened = []

        def tab(name, *answers):
            answers = list(answers)

            def show():
                opened.append(name)
                if not answers:
                    raise OutOfInput()
                return answers.pop(0)
            return show
        menu.system_select_menu.run_system_selection.side_effect = tab("Game", R1, L1)
        menu.app_menu.run_app_selection.side_effect = tab("App", R1, L1)
        menu.settings_menu.show_menu.side_effect = tab("Setting", R1, L1)
        with self.assertRaises(OutOfInput):
            menu.run_main_menu_selection()
        self.assertEqual(opened, ["Game", "App", "Setting", "Game", "Setting", "App", "Game"])

    def test_kid_mode_only_ever_shows_games(self):
        self.start()
        self.ui.config.set_kid_mode_enabled(True)
        CollectionsManager.add_game_to_collection("Best", self.rom())
        menu = MainMenu()
        for chosen, kind in (("Favorites", FavoritesMenu), ("Recents", RecentsMenu), ("Collection:Best", CollectionsMenu),
                             ("", JustGamesMenu), (None, JustGamesMenu)):
            self.patch(self.ui.config, "kid_mode_list", lambda chosen=chosen: chosen)
            self.assertIsInstance(menu.game_selection_only_menu(), kind)
        shown = mock.Mock()
        shown.run_rom_selection.side_effect = [B, None, OutOfInput()]
        with mock.patch.object(menu, "game_selection_only_menu", return_value=shown), \
                mock.patch.object(Path, "unlink"), self.assertRaises(OutOfInput):
            menu.run_main_menu_selection()
        self.assertEqual(shown.run_rom_selection.call_count, 3)

    def test_triggers_left_by_the_scripts(self):
        self.start()
        root = self.ui.root / "a" / "b"
        root.mkdir(parents=True)
        for trigger, check, target in (("pyui_gs_trigger", MainMenu().check_for_gameswitcher, "menus.games.recents_menu_gs.RecentsMenuGS.run_rom_selection"),
                                       ("pyui_resize_boxart_trigger", MainMenu.check_for_boxart_resizing, "games.utils.box_art_resizer.BoxArtResizer.process_rom_folders")):
            with mock.patch("menus.main_menu.__file__", str(root / "c" / "main_menu.py")), mock.patch(target) as run:
                check()
                run.assert_not_called()
                (self.ui.root / "a" / trigger).write_text("")
                check()
                run.assert_called_once_with()
                self.assertFalse((self.ui.root / "a" / trigger).exists())
        self.assertFalse(Controller.gs_triggered)

    def test_the_popup(self):
        self.start()
        popup = MainMenuPopup()
        for setter in (Theme.set_recents_enabled, Theme.set_favorites_enabled, Theme.set_collections_enabled):
            setter(False)
        path = "menus.main_menu_popup."
        for index, target in ((2, "RecentsMenu"), (3, "FavoritesMenu"), (4, "CollectionsMenu")):
            with mock.patch(f"{path}{target}.run_rom_selection") as opened:
                self.play(popup.run_popup_menu_selection, *["down"] * index, "b")
                opened.assert_not_called()
                self.play(popup.run_popup_menu_selection, *["down"] * index, "a")
                opened.assert_called_once_with()
        with mock.patch("menus.settings.basic_settings_menu.BasicSettingsMenu.show_menu") as opened:
            self.play(popup.run_popup_menu_selection, "down", "a")
            opened.assert_called_once_with()
        self.typed("mario")
        self.play(popup.run_popup_menu_selection, "a", "a", "b")
        self.assertEqual(self.launched(), ["Mario.nes"])


class InGameTest(GameMenuTestCase):
    def process(self, polls):
        return SimpleNamespace(poll=mock.Mock(side_effect=[None] * polls + [0, 0]), pid=1)

    def test_the_popup(self):
        self.start()
        self.assertFalse(self.play(InGameMenuPopup().run_in_game_menu, "a"))
        self.assertTrue(self.play(InGameMenuPopup().run_in_game_menu, "b"))

    def test_the_retroarch_popup(self):
        self.start()
        popup = RetroarchInGameMenuPopup()
        with mock.patch("menus.games.retroarch_in_game_menu_popup.socket.socket") as opened:
            send = opened.return_value.__enter__.return_value.sendto
            for index, (command, goes_on) in enumerate(((b"SAVE_STATE", True), (b"LOAD_STATE", True), (b"FAST_FORWARD_HOLD", True),
                                                        (b"MENU_TOGGLE", True), (b"QUIT", False))):
                send.reset_mock()
                self.assertEqual(self.play(popup.run_in_game_menu, *["down"] * index, "a"), goes_on)
                self.assertEqual([call.args for call in send.call_args_list],
                                 [(b"PAUSE_TOGGLE", ("127.0.0.1", 55355)), (command, ("127.0.0.1", 55355))])
            send.reset_mock()
            self.assertTrue(self.play(popup.run_in_game_menu, "b"))
            self.assertEqual([call.args[0] for call in send.call_args_list], [b"PAUSE_TOGGLE"])
            send.reset_mock()
            for action in (popup.save_state, popup.load_state, popup.fast_forward, popup.ra_menu, popup.exit_game):
                self.assertTrue(action(B))
            send.assert_not_called()

    def listen(self, pressed, held=False, in_menu=True, retroarch=False, goes_on=True):
        """What was done to the game when a button was pressed while it ran."""
        self.ui.device.scripted.held = held
        self.patch(self.ui.device.scripted, "IDLE_READS", float("inf"))
        config = SimpleNamespace(run_in_game_menu=lambda: in_menu, uses_retroarch=lambda: retroarch)
        game = SimpleNamespace(game_system=SimpleNamespace(game_system_config=config))
        listener = InGameMenuListener()
        done = []
        times = iter(range(0, 10000))
        for popup in (listener.popup_menu, listener.ra_popup_menu):
            self.patch(popup, "run_in_game_menu", lambda: done.append("menu") or goes_on)
        self.patch(listener.ra_popup_menu, "send_cmd_to_ra", done.append)
        self.patch(self.ui.device, "take_snapshot", lambda path: None)
        self.ui.press(pressed)
        names = {19: "STOP", 18: "CONT", signal.SIGTERM: "TERM"}
        with mock.patch.object(signal, "SIGSTOP", 19, create=True), mock.patch.object(signal, "SIGCONT", 18, create=True), \
                mock.patch.object(listener, "send_signal", side_effect=lambda process, sig: done.append(names[sig])), \
                mock.patch("menus.games.in_game_menu_listener.time") as clock:
            clock.time.side_effect = lambda: next(times) * 0.1
            listener.game_launched(self.process(3), game)
        self.assertFalse(Controller._game_running)
        return done

    def test_menu_opens_the_in_game_menu(self):
        self.start()
        self.assertEqual(self.listen("menu"), ["STOP", "menu", "CONT"])
        self.assertEqual(self.listen("menu", goes_on=False), ["STOP", "menu", "CONT", "TERM"])
        self.assertEqual(self.listen("menu", retroarch=True), [b"PAUSE_TOGGLE", "menu", "CONT"])
        for ignored in (dict(pressed="a"), dict(pressed="menu", in_menu=False), dict(pressed="menu", held=True)):
            self.assertEqual(self.listen(**ignored), [], ignored)

    def signal(self, running, sig=signal.SIGTERM):
        child, parent = mock.Mock(), mock.Mock()
        parent.children.return_value = [child]
        for process in (child, parent):
            process.is_running.return_value = running
        psutil = SimpleNamespace(Process=mock.Mock(return_value=parent))
        clock = iter(range(0, 100))
        with mock.patch.dict("sys.modules", psutil=psutil), \
                mock.patch("menus.games.in_game_menu_listener.time.time", side_effect=lambda: next(clock)):
            InGameMenuListener().send_signal(SimpleNamespace(pid=7), sig)
        child.send_signal.assert_called_once_with(sig)
        parent.send_signal.assert_called_once_with(sig)
        return child.kill.called, parent.kill.called

    def test_a_game_that_does_not_stop_is_killed(self):
        self.start()
        self.assertEqual(self.signal(running=True), (True, True))
        self.assertEqual(self.signal(running=False), (False, False))
        self.assertEqual(self.signal(running=True, sig=18), (False, False))
        with mock.patch.dict("sys.modules", psutil=None), self.assertLogs("pyui-tests", "ERROR"):
            InGameMenuListener().send_signal(SimpleNamespace(pid=7), 18)


class ManualFlowTest(GameMenuTestCase):
    def setUp(self):
        self.start()
        self.scraper = mock.Mock()
        with mock.patch("menus.games.manual_menu_flow.ManualScraper", return_value=self.scraper):
            self.flow = ManualMenuFlow(self.rom())
        self.scraper.get_hash_manual_game.return_value = None
        self.scraper.get_manual_game_candidates.return_value = []
        self.scraper.get_sorted_manuals_for_game.side_effect = lambda game, name: list(game.manuals) if game else []
        self.scraper.get_manual_labels.side_effect = lambda manuals: [f"label {manual}" for manual in manuals]
        self.scraper.get_region_labels.side_effect = lambda game, name: game.regions

    def game(self, number, title, *manuals, regions=("eu",)):
        return SimpleNamespace(id=number, title=title, manuals=manuals, regions=list(regions) if manuals else [])

    def pick(self, *choices):
        """What is downloaded when these rows are chosen, and the lists that were shown."""
        self.scraper.download_manual_for_rom.reset_mock()
        shown = []
        choices = list(choices)

        def choose(menu, labels, title, index=0, *args):
            shown.append(labels)
            return choices.pop(0)
        with mock.patch.object(ListOfOptionsSelectionMenu, "get_selected_option_index", choose):
            self.flow.select_and_download(A)
        self.assertEqual(choices, [])
        call = self.scraper.download_manual_for_rom.call_args
        return call and call.kwargs["selected_manual"], shown

    def test_a_game_known_by_its_hash(self):
        self.scraper.get_hash_manual_game.return_value = self.game(1, "Alpha", "eu", "us")
        self.assertEqual(self.pick(1), ("us", [["label eu", "label us", "Keep searching..."]]))
        self.assertEqual(self.pick(None)[0], None)
        self.scraper.get_manual_game_candidates.return_value = [self.game(2, "Beta", "jp")]
        manual, shown = self.pick(2, 1, 0)
        self.assertEqual(manual, "jp")
        self.assertEqual(shown[1], ["* Alpha [eu]", "Beta [eu]"])
        self.assertEqual(self.scraper.get_manual_game_candidates.call_args.kwargs["exclude_game_ids"], ["1"])

    def test_a_game_found_by_its_title(self):
        games = [self.game(1, "Alpha", "eu"), self.game(2, "Alpha", "us"), self.game(None, None)]
        self.scraper.get_manual_game_candidates.return_value = games
        manual, shown = self.pick(2, 0, None, 1, 0)
        self.assertEqual(manual, "us")
        self.assertEqual(shown[0], ["Alpha [eu] (ID 1)", "Alpha [eu] (ID 2)", "Unknown game [No manual]"])
        self.assertIn("No downloadable manuals are available for this game.", self.ui.seen_texts())
        self.assertIsNone(self.pick(None)[0])

    def test_nothing_found(self):
        self.assertEqual(self.pick(), (None, []))
        self.assertIn("No alternative game records with manuals were found.", self.ui.seen_texts())
        self.scraper.get_hash_manual_game.side_effect = ManualSearchAborted()
        self.assertEqual(self.pick(), (None, []))

    def test_deleting(self):
        manual = self.ui.root / "manual.pdf"
        self.scraper.get_manual_path_for_rom.return_value = str(manual)
        self.flow.delete(A)
        manual.write_text("")
        self.flow.delete(X)
        self.ui.press("b", "a")
        self.flow.delete(A)
        self.scraper.delete_manual_for_rom.assert_not_called()
        self.flow.delete(A)
        self.scraper.delete_manual_for_rom.assert_called_once()

    def test_what_is_offered(self):
        self.assertEqual(self.flow.rom_name, "Alpha")
        self.assertTrue(self.flow.can_download())
        self.scraper.get_system_id.return_value = None
        self.assertFalse(self.flow.can_download())
        self.assertIs(self.flow.has_manual(), self.scraper.has_manual_for_rom.return_value)
        self.flow.select_and_download(X)
        self.scraper.reset.assert_not_called()


if __name__ == "__main__":
    unittest.main()
