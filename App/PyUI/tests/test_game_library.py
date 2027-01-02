"""ROM scanning, game systems, gamelist.xml, box art lookup and the saved game lists."""
import json
import os
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

from devices.miyoo.miyoo_games_file_parser import MiyooGamesFileParser
from devices.miyoo.user_config import UserConfig
from games.game_system_utils import GameSystemUtils
from games.utils.device_specific.miyoo_trim_game_system_utils import MiyooTrimGameSystemUtils
from games.utils.device_specific.muos_game_system_utils import MuosGameSystemUtils
from games.utils.game_system import GameSystem
from games.utils.rom_list_verifier import RomListVerifier
from games.utils.rom_utils import RomUtils
from menus.games.file_based_game_system_config import FileBasedGameSystemConfig
from menus.games.muos_game_system_config import MuosGameSystemConfig
from menus.games.utils import custom_gameswitcher_list_manager
from menus.games.utils.cheevos_cache_manager import CheevosCacheManager
from menus.games.utils.daijisho_theme_index import DaijishoThemeIndex
from menus.games.utils.raproxy_cli import RaproxyCli
from menus.games.utils.rom_extensions import RomFolders
from menus.games.utils.collections_manager import CollectionsManager
from menus.games.utils.custom_gameswitcher_list_manager import CustomGameSwitcherListManager
from menus.games.utils.favorites_manager import FavoritesManager
from menus.games.utils.miyoo_game_list import MiyooGameList
from menus.games.utils.recents_manager import RecentsManager
from menus.games.utils.rom_file_name_utils import RomFileNameUtils
from menus.games.utils.rom_info import RomInfo
from menus.games.utils.rom_select_options_builder import RomSelectOptionsBuilder
from menus.games.utils.roms_list_manager import RomsListManager
from menus.language.language import Language
from utils.cached_exists import CachedExists


class GameLibraryTestCase(unittest.TestCase):
    """A card in a temporary folder, with the device that serves it."""

    def setUp(self):
        TestSupport.use_pyui_config(self)
        self.card = TestSupport.temp_dir(self)
        self.roms = self.card / "Roms"
        self.emus = self.card / "Emu"
        self.roms.mkdir()
        self.emus.mkdir()
        self.utils = MiyooTrimGameSystemUtils([str(self.roms)], str(self.emus))
        self.device = TestSupport.use_device(self, mock.Mock(**{
            "get_saves_dir.return_value": str(self.card / "Saves"),
            "get_roms_dir.return_value": str(self.roms),
            "supports_caching_rom_lists.return_value": True,
            "supports_qoi.return_value": True,
            "get_device_names.return_value": ["TEST_DEVICE"],
            "get_game_system_utils.return_value": self.utils,
            "get_game_images_folder_name.return_value": "Imgs",
            "get_save_state_image.return_value": None,
            "get_box_art_catalogue_dirs.return_value": [],
            "get_core_name_overrides.side_effect": lambda core: [core, core + "-64"],
        }))
        self.replace(UserConfig, "config", {})
        self.replace(Language, "_data", {})
        CachedExists.clear()
        self.addCleanup(CachedExists.clear)

    def replace(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def add_system(self, name, roms=(), **config):
        TestSupport.write_json(self.emus / name / "config.json", {"label": name, "extlist": "gb|zip", **config})
        for rom in roms:
            self.add_file(self.roms / name / rom)
        CachedExists.clear()
        return self.utils.get_game_system_by_name(name)

    def add_file(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        return str(path)

    def rom(self, system, name):
        return RomInfo(system, str(self.roms / system.system_name / name))


class GameSystemConfigTest(GameLibraryTestCase):
    def config(self, **data):
        TestSupport.write_json(self.emus / "GB" / "config.json", data)
        return FileBasedGameSystemConfig("GB", str(self.emus / "GB"))

    def test_extensions_are_lowercase_with_a_dot(self):
        self.assertEqual(self.config(extlist="GB|zip||7Z").get_extlist(), {".gb", ".zip", ".7z"})
        self.assertEqual(self.config(extlist=None).get_extlist(), set())
        self.assertEqual(self.config().get_extlist(), set())

    def test_defaults(self):
        config = self.config()
        self.assertEqual((config.get_brand(), config.get_type()), ("Other", "Unknown"))
        self.assertEqual((config.get_sort_order(), config.get_release_year()), (9999999, 9999999))
        self.assertTrue(config.scan_subfolders())
        self.assertEqual((config.get_ignore_list(), config.get_devices()), ([], []))

    def test_overrides_win_over_the_selection_and_are_saved(self):
        config = self.config(menuOptions={"Emulator": {"selected": "mgba"}})
        config.set_menu_override("Emulator", "a.gb", "gambatte")
        saved = FileBasedGameSystemConfig("GB", str(self.emus / "GB"))
        self.assertEqual(saved.get_effective_menu_selection("Emulator", "a.gb"), "gambatte")
        self.assertEqual(saved.get_effective_menu_selection("Emulator", "b.gb"), "mgba")
        self.assertEqual(saved.get_effective_menu_selection("Emulator"), "mgba")
        self.assertTrue(saved.contains_menu_override("Emulator", "a.gb"))

    def test_deleting_the_last_override_drops_the_empty_entry(self):
        config = self.config(menuOptions={"Emulator": {"selected": "mgba", "overrides": {"a.gb": "x"}}})
        config.delete_menu_override("Emulator", "missing.gb")
        self.assertTrue(config.contains_menu_override("Emulator", "a.gb"))
        config.delete_menu_override("Emulator", "a.gb")
        self.assertNotIn("overrides", config.get_menu_option("Emulator"))

    def test_an_unknown_option_changes_nothing(self):
        config = self.config(menuOptions={})
        config.set_menu_option("Nope", "x")
        config.set_menu_override("Nope", "a", "b")
        config.delete_menu_override("Nope", "a")
        self.assertIsNone(config.get_effective_menu_selection("Nope", "a"))
        self.assertFalse(config.contains_menu_override("Nope", "a"))
        self.assertEqual(config.get_menu_options(), {})

    def test_set_menu_option_is_saved(self):
        self.config(menuOptions={"Emulator": {"selected": "a"}}).set_menu_option("Emulator", "b")
        saved = FileBasedGameSystemConfig("GB", str(self.emus / "GB"))
        self.assertEqual(saved.get_effective_menu_selection("Emulator"), "b")


class RomUtilsTest(GameLibraryTestCase):
    def setUp(self):
        super().setUp()
        self.scheduled = {}
        self.replace(RomListVerifier, "schedule", lambda key, verify: self.scheduled.update({key: verify}))

    def names(self, paths):
        return sorted(os.path.basename(p) for p in paths)

    def test_finds_games_and_the_folders_that_hold_some(self):
        system = self.add_system("GB", ["a.gb", "B.GB", "notes.txt", ".hidden.gb", "Hacks/c.gb", "Imgs/a.zip"])
        (self.roms / "GB" / "Empty").mkdir()
        files, folders = RomUtils(str(self.roms)).get_roms(system)
        self.assertEqual(self.names(files), ["B.GB", "a.gb"])
        self.assertEqual(self.names(folders), ["Hacks"])

    def test_subfolders_are_skipped_when_the_system_says_so(self):
        system = self.add_system("GB", ["a.gb", "Hacks/c.gb"], scanSubfolders=False)
        self.assertEqual(RomUtils(str(self.roms)).get_roms(system)[1], [])

    def test_without_extensions_anything_but_metadata_counts(self):
        system = self.add_system("PORTS", ["game.sh", "gamelist.xml", "readme.txt", "x.db", "noext"], extlist="")
        self.assertEqual(self.names(RomUtils(str(self.roms)).get_roms(system)[0]), ["game.sh", "noext"])

    def test_ignored_files_are_left_out(self):
        system = self.add_system("ARCADE", ["neogeo.zip", "sf2.zip"], ignoreList=["neogeo.zip"])
        self.assertEqual(self.names(RomUtils(str(self.roms)).get_roms(system)[0]), ["sf2.zip"])

    def test_a_missing_folder_has_no_games(self):
        system = self.add_system("GB")
        self.assertEqual(RomUtils(str(self.roms)).get_roms(system, str(self.roms / "gone")), ([], []))

    def test_the_listing_is_read_back_from_disk(self):
        system = self.add_system("GB", ["a.gb"])
        RomUtils(str(self.roms)).get_roms(system)
        later = RomUtils(str(self.roms))
        with mock.patch.object(later, "_scan_directory") as scan:
            files, _ = later.get_roms(system)
        scan.assert_not_called()
        self.assertEqual(self.names(files), ["a.gb"])

    def test_a_new_folder_date_reads_the_folder_again(self):
        system = self.add_system("GB", ["a.gb"])
        utils = RomUtils(str(self.roms))
        utils.get_roms(system)
        self.add_file(self.roms / "GB" / "b.gb")
        os.utime(self.roms / "GB", (1, 1))
        self.assertEqual(self.names(utils.get_roms(system)[0]), ["a.gb", "b.gb"])

    def test_a_stale_listing_with_an_unchanged_date_is_corrected(self):
        """Archive tools put the folder's old date back after extracting into it."""
        system = self.add_system("GB", ["a.gb"])
        folder = self.roms / "GB"
        os.utime(folder, (1000, 1000))
        utils = RomUtils(str(self.roms))
        utils.get_roms(system)
        self.add_file(folder / "b.gb")
        os.utime(folder, (1000, 1000))
        self.assertEqual(self.names(utils.get_roms(system)[0]), ["a.gb"])
        verify, = self.scheduled.values()
        self.assertTrue(verify())
        self.assertEqual(self.names(utils.get_roms(system)[0]), ["a.gb", "b.gb"])
        self.assertFalse(verify())

    def test_a_date_that_moved_alone_is_not_a_change(self):
        system = self.add_system("GB", ["a.gb"])
        utils = RomUtils(str(self.roms))
        utils.get_roms(system)
        os.utime(self.roms / "GB", (5, 5))
        self.assertFalse(utils._verify_cached_listing(system, system.folder_paths[0]))
        self.assertFalse(utils._verify_cached_listing(system, str(self.roms / "gone")))

    def test_a_broken_cache_file_is_ignored(self):
        system = self.add_system("GB", ["a.gb"])
        utils = RomUtils(str(self.roms))
        utils.get_roms(system)
        cache_file = utils._get_cache_file(system.folder_paths[0])
        with open(cache_file, "w", encoding="utf-8") as f:
            f.write("{")
        self.assertEqual(self.names(RomUtils(str(self.roms)).get_roms(system)[0]), ["a.gb"])

    def test_no_cache_on_a_device_without_it(self):
        self.device.supports_caching_rom_lists.return_value = False
        system = self.add_system("GB", ["a.gb"])
        utils = RomUtils(str(self.roms))
        utils.get_roms(system)
        self.assertFalse(os.path.exists(utils.get_cache_dir()))
        self.assertEqual(utils._get_roms_cache, {})

    def test_has_roms(self):
        utils = RomUtils(str(self.roms))
        self.assertTrue(utils.has_roms(self.add_system("GB", ["Hacks/Deep/c.gb"])))
        self.assertFalse(utils.has_roms(self.add_system("GBC", ["readme.txt"])))
        self.assertFalse(utils.has_roms(self.add_system("NES", ["Hacks/c.gb"], scanSubfolders=False)))
        self.assertTrue(utils.has_roms(self.add_system("PORTS", ["game.sh"], extlist="")))
        self.assertFalse(utils.has_roms(self.add_system("MPV", ["x.txt", "skip.me"], extlist="", ignoreList=["skip.me"])))

    def test_has_roms_agrees_with_the_game_list(self):
        utils = RomUtils(str(self.roms))
        for name, files, expected in (("CPS1", ["neogeo.zip"], False), ("CPS2", ["._a.zip"], False),
                                      ("CPS3", ["neogeo.zip", "a.zip"], True)):
            with self.subTest(files):
                system = self.add_system(name, files, extlist="zip", ignoreList=["neogeo.zip"])
                self.assertEqual(utils.has_roms(system), expected)
                self.assertEqual(bool(utils.get_roms(system)[0]), expected)

    def test_muos_systems_have_roms_and_list_them(self):
        path = self.add_file(self.roms / "gb" / "a.gb")
        system = GameSystem([str(self.roms / "gb")], "gb", MuosGameSystemConfig("gb", "GB"))
        with mock.patch.object(MuosGameSystemConfig, "get_extlist", return_value={".gb"}):
            utils = RomUtils(str(self.roms))
            self.assertTrue(utils.has_roms(system))
            self.assertEqual(utils.get_roms(system)[0], [path])

    def test_gamelist_file_prefers_miyoos_and_follows_the_rom_folder(self):
        utils = RomUtils(str(self.roms))
        self.assertEqual(utils.get_miyoo_games_file("PPSSPP"), "")
        plain = self.add_file(self.roms / "PSP" / "gamelist.xml")
        self.assertEqual(utils.get_miyoo_games_file("PPSSPP"), plain)
        miyoo = self.add_file(self.roms / "PSP" / "miyoogamelist.xml")
        self.assertEqual(utils.get_miyoo_games_file("PPSSPP"), miyoo)


class RomListVerifierTest(unittest.TestCase):
    """The worker is a daemon thread for the whole process, so each check is waited for."""

    def setUp(self):
        patcher = mock.patch.object(RomListVerifier, "PAUSE_BETWEEN_CHECKS_SECONDS", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_check(self, verify):
        RomListVerifier.schedule(object(), verify)
        done = threading.Event()
        RomListVerifier.schedule(object(), lambda: done.set())
        self.assertTrue(done.wait(5))

    def test_the_generation_moves_only_on_a_change(self):
        before = RomListVerifier.generation()
        self.run_check(lambda: False)
        self.assertEqual(RomListVerifier.generation(), before)
        self.run_check(lambda: True)
        self.assertEqual(RomListVerifier.generation(), before + 1)

    def test_a_failing_check_is_logged_and_the_worker_goes_on(self):
        before = RomListVerifier.generation()
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.run_check(mock.Mock(side_effect=OSError("card gone")))
        self.assertEqual(RomListVerifier.generation(), before)

    def test_a_folder_already_waiting_is_not_queued_twice(self):
        release = threading.Event()
        started = threading.Event()
        RomListVerifier.schedule("blocker", lambda: (started.set(), release.wait(5))[0])
        self.assertTrue(started.wait(5))
        verify = mock.Mock(return_value=False)
        RomListVerifier.schedule("same", verify)
        RomListVerifier.schedule("same", verify)
        release.set()
        self.run_check(lambda: False)
        verify.assert_called_once()


class GameSystemTest(unittest.TestCase):
    def test_equal_when_the_folders_are(self):
        config = SimpleNamespace(system_name="GB")
        system = GameSystem(["/r/GB"], "Game Boy", config)
        self.assertEqual(system, GameSystem(("/r/GB",), "Other label", None))
        self.assertEqual(len({system, GameSystem(["/r/GB"], "x", None)}), 1)
        self.assertNotEqual(system, GameSystem(["/r/GBC"], "Game Boy", config))
        self.assertNotEqual(system, "GB")

    def test_the_system_name_is_not_the_folder_name(self):
        system = GameSystem(["/r/Game Boy"], "Game Boy", SimpleNamespace(system_name="GB"))
        self.assertEqual((system.folder_name, system.system_name), ("Game Boy", "GB"))


class PrefetchTest(unittest.TestCase):
    class Utils(GameSystemUtils):
        def __init__(self, results):
            self.results = results
            self.calls = 0

        def get_game_system_by_name(self, system_name):
            return None

        def get_active_systems(self):
            self.calls += 1
            return self.results.pop(0)

    def test_the_background_scan_is_used_once(self):
        utils = self.Utils([["first"], ["second"]])
        utils.prefetch_active_systems()
        self.assertEqual(utils.take_prefetched_active_systems(), ["first"])
        self.assertEqual(utils.take_prefetched_active_systems(), ["second"])
        self.assertEqual(utils.calls, 2)

    def test_a_scan_with_no_result_is_done_again(self):
        utils = self.Utils([None, ["again"]])
        utils.prefetch_active_systems()
        self.assertEqual(utils.take_prefetched_active_systems(), ["again"])


class ActiveSystemsTest(GameLibraryTestCase):
    def active(self):
        return [s.display_name for s in self.utils.get_active_systems()]

    def test_only_systems_with_games_that_this_device_supports(self):
        self.add_system("GB", ["a.gb"])
        self.add_system("GBC")
        self.add_system("PSP", ["a.zip"], devices=["OTHER_DEVICE"])
        self.add_system("NES", ["a.zip"], devices=["TEST_DEVICE"])
        self.add_file(self.emus / "BROKEN" / "config.json")
        self.assertEqual(sorted(self.active()), ["GB", "NES"])

    def test_show_all_lists_systems_with_no_games(self):
        self.add_system("GB")
        (self.roms / "GB").mkdir()
        CachedExists.clear()
        self.assertEqual(self.active(), [])
        UserConfig.config["showAllGameSystems"] = True
        self.assertEqual(self.active(), ["GB"])

    def test_required_files_need_one_of_each_group(self):
        have = self.add_file(self.card / "bios.bin")
        gone = str(self.card / "gone.bin")
        self.add_system("GB", ["a.gb"], requiredfiles=[[gone, have]])
        self.add_system("NES", ["a.gb"], requiredfiles=[[have], [gone]])
        self.assertEqual(self.active(), ["GB"])

    def test_sort_modes(self):
        self.add_system("A", ["a.gb"], sortOrder=2, label="Zebra", type="Handheld", brand="N", releaseYear=1999)
        self.add_system("B", ["a.gb"], sortOrder=1, label="Yak", type="Console", brand="S", releaseYear=1990)
        self.add_system("C", ["a.gb"], sortOrder=3, label="Ant", type="Handheld", brand="N", releaseYear=1989)
        self.assertEqual(self.active(), ["Yak", "Zebra", "Ant"])
        UserConfig.config["gameSystemSortMode"] = "Alphabetical"
        self.assertEqual(self.active(), ["Ant", "Yak", "Zebra"])
        UserConfig.config["gameSystemSortMode"] = "Custom"
        self.assertEqual(self.active(), ["Yak", "Ant", "Zebra"])
        UserConfig.config.update(gameSystemSortTypePrio=4, gameSystemSortNamePrio=1)
        self.assertEqual(self.active(), ["Ant", "Yak", "Zebra"])

    def test_alternative_folders_match_in_any_case_on_every_card(self):
        second = self.card / "Second"
        self.add_file(self.roms / "gb" / "a.gb")
        self.add_file(self.roms / "Game Boy" / "b.gb")
        self.add_file(second / "GB" / "c.gb")
        self.utils.roms_paths.append(str(second))
        system = self.add_system("GB", alternativeFolderNames=["game boy"])
        self.assertEqual(list(system.folder_paths), [
            str(self.roms / "gb"), str(self.roms / "Game Boy"), str(second / "GB")])

    def test_no_emulator_folder(self):
        self.assertEqual(MiyooTrimGameSystemUtils([str(self.roms)], str(self.card / "gone")).get_active_systems(), [])


class SaveStateImageTest(GameLibraryTestCase):
    def setUp(self):
        super().setUp()
        self.system = self.add_system("PICO", ["cart.p8.png"], extlist="p8|png")
        self.game = self.rom(self.system, "cart.p8.png")
        self.device.get_core_for_game.return_value = "fake08"

    def state(self, core, name="cart.p8", mtime=None):
        path = self.add_file(self.card / "Saves" / "states" / core / (name + ".state.auto.png"))
        if mtime:
            os.utime(path, (mtime, mtime))
        return path

    def test_none_when_there_is_no_state(self):
        self.assertIsNone(self.utils.get_save_state_image(self.game))

    def test_none_for_a_game_outside_a_roms_folder(self):
        game = RomInfo(self.system, os.path.join(os.sep, "elsewhere", "PICO", "cart.p8.png"))
        self.assertIsNone(self.utils.get_save_state_image(game))

    def test_the_newest_of_the_core_folders(self):
        self.state("FAKE-08", mtime=1000)
        newest = self.state("FAKE-08-64", mtime=2000)
        self.assertEqual(self.utils.get_save_state_image(self.game), newest)

    def test_arq_cores_use_their_core_save_folders(self):
        for core, folder in (
            ("arq_avr", "arqAVR"),
            ("arq_cmdr", "arqCMDR"),
            ("arq_dos", "arqDOS"),
            ("arq_m68k", "arqM68K"),
            ("arq_msx", "arqMSX"),
            ("arq_pce", "arqPCE"),
            ("arq_vb", "arqVB"),
            ("arq_z80", "arqZ80"),
        ):
            with self.subTest(core=core):
                self.device.get_core_for_game.return_value = core
                state = self.state(folder)
                self.assertEqual(self.utils.get_save_state_image(self.game), state)

    def test_the_name_without_any_extension_is_tried_too(self):
        path = self.state("FAKE-08", name="cart")
        self.assertEqual(self.utils.get_save_state_image(self.game), path)

    def test_the_game_switcher_folder_is_the_fallback(self):
        self.device.get_core_for_game.return_value = "unknown-core"
        path = self.state(".gameswitcher")
        self.assertEqual(self.utils.get_save_state_image(self.game), path)


class RomFileNameTest(unittest.TestCase):
    def test_strips_every_known_extension(self):
        system = SimpleNamespace(game_system_config=SimpleNamespace(get_extlist=lambda: {".p8", ".png"}))
        strip = RomFileNameUtils.get_rom_name_without_extensions
        self.assertEqual(strip(system, "/r/PICO/cart.p8.png"), "cart")
        self.assertEqual(strip(system, "/r/PICO/Dr. Mario.png"), "Dr. Mario")
        self.assertEqual(strip(None, "/r/PICO/cart.p8.png"), "cart.p8")

    def test_the_known_extensions_are_only_asked_for_when_one_may_be_left(self):
        config = mock.Mock(**{"get_extlist.return_value": {".gb"}})
        strip = RomFileNameUtils.get_rom_name_without_extensions
        self.assertEqual(strip(SimpleNamespace(game_system_config=config), "/r/GB/Tetris (World).gb"), "Tetris (World)")
        config.get_extlist.assert_not_called()


class MiyooGameListTest(unittest.TestCase):
    def game_list(self, xml):
        self.folder = TestSupport.temp_dir(self)
        path = self.folder / "gamelist.xml"
        path.write_text(xml, encoding="utf-8")
        return MiyooGameList(str(path))

    def test_looks_games_up_by_path_then_by_file_name(self):
        games = self.game_list(
            "<gameList><game id='1' source='x'><path>./Hacks/a.gb</path><name>In Hacks</name><image>./Imgs/a.png</image></game>"
            "<game><path>b.gb</path><name>Top</name></game></gameList>")
        self.assertEqual(games.get_by_file_path("/card/Roms/GB/Hacks/a.gb").name, "In Hacks")
        self.assertEqual(games.get_by_file_path("/card/Roms/GB/Hacks/a.gb").image,
                         os.path.join(str(self.folder), "Imgs/a.png"))
        self.assertIsNone(games.get_by_file_path("/card/Roms/GB/a.gb"))
        self.assertEqual(games.get_by_file_path("/card/Roms/GB/Other/b.gb").name, "Top")
        self.assertIsNone(games.get_by_file_path("/card/Roms/GB/Other/b.gb").image)
        self.assertIsNone(games.get_by_file_path("/elsewhere/b.gb"))

    def test_a_bare_ampersand_is_repaired_and_entities_are_kept(self):
        games = self.game_list("<gameList><game><path>a.gb</path><name>Tom & Jerry &amp; Co &#33;</name></game></gameList>")
        self.assertEqual(games.get_by_file_path("/Roms/GB/a.gb").name, "Tom & Jerry & Co !")

    def test_an_entry_without_a_path_is_skipped(self):
        games = self.game_list("<gameList><game><name>Lost</name></game><game><path>a.gb</path></game></gameList>")
        self.assertEqual(list(games.games_by_file_name), ["a.gb"])

    def test_a_missing_or_broken_file_is_an_empty_list(self):
        self.assertIsNone(MiyooGameList("").get_by_file_path("/Roms/GB/a.gb"))
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertEqual(self.game_list("<gameList><game>").games_by_file_name, {})


class MiyooGamesFileParserTest(unittest.TestCase):
    def test_keeps_existing_games_with_the_standard_launcher(self):
        folder = TestSupport.temp_dir(self)
        rom = folder / "a.gb"
        rom.write_text("")
        entry = {"label": "A", "launch": "/x/standard_launch.sh", "rompath": str(rom), "type": 5}
        lines = [entry, {**entry, "rompath": str(folder / "gone.gb")}, {**entry, "launch": "/x/other.sh"}]
        (folder / "favourite.json").write_text("\n\n".join(json.dumps(line) for line in lines) + "\nnot json\n")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            found = MiyooGamesFileParser(str(folder)).parse_favorites()
        self.assertEqual([(e.label, e.launch, e.rom_path, e.type) for e in found],
                         [("A", "/x/standard_launch.sh", str(rom), 5)])

    def test_no_file(self):
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertEqual(MiyooGamesFileParser(str(TestSupport.temp_dir(self))).parse_recents(), [])


class RomsListManagerTest(GameLibraryTestCase):
    def setUp(self):
        super().setUp()
        self.system = self.add_system("GB", ["a.gb", "b.gb", "c.gb"])
        self.file = self.card / "favorites.json"

    def names(self, manager):
        return [os.path.basename(g.rom_file_path) for g in manager.get_games()]

    def test_the_newest_game_is_first_and_never_twice(self):
        manager = RomsListManager(str(self.file))
        for name in ("a.gb", "b.gb", "a.gb"):
            manager.add_game(self.rom(self.system, name))
        self.assertEqual(self.names(manager), ["a.gb", "b.gb"])
        self.assertTrue(manager.is_on_list(self.rom(self.system, "a.gb")))
        self.assertEqual(self.names(RomsListManager(str(self.file))), ["a.gb", "b.gb"])

    def test_remove(self):
        manager = RomsListManager(str(self.file))
        manager.add_game(self.rom(self.system, "a.gb"))
        manager.remove_game(self.rom(self.system, "a.gb"))
        manager.remove_game(self.rom(self.system, "b.gb"))
        self.assertFalse(manager.is_on_list(self.rom(self.system, "a.gb")))
        self.assertEqual(json.loads(self.file.read_text()), [])

    def test_games_no_longer_on_the_card_are_dropped(self):
        manager = RomsListManager(str(self.file))
        manager.add_game(self.rom(self.system, "a.gb"))
        manager.add_game(self.rom(self.system, "b.gb"))
        (self.roms / "GB" / "a.gb").unlink()
        self.assertEqual(self.names(RomsListManager(str(self.file))), ["b.gb"])
        self.assertEqual(len(json.loads(self.file.read_text())), 1)

    def test_an_empty_file_is_repaired(self):
        self.file.write_text("")
        self.assertEqual(RomsListManager(str(self.file)).get_games(), [])
        self.assertEqual(json.loads(self.file.read_text()), [])
        self.assertFalse((self.card / "favorites.json.corrupt").exists())

    def test_an_unreadable_file_is_kept_aside(self):
        for contents in ('[{"rom_file_path": ', '{"not": "a list"}'):
            with self.subTest(contents):
                self.file.write_text(contents)
                with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
                    self.assertEqual(RomsListManager(str(self.file)).get_games(), [])
                self.assertEqual((self.card / "favorites.json.corrupt").read_text(), contents)
                self.assertEqual(json.loads(self.file.read_text()), [])

    def test_a_failed_save_keeps_the_old_file_and_leaves_no_temp_file(self):
        manager = RomsListManager(str(self.file))
        manager.add_game(self.rom(self.system, "a.gb"))
        before = self.file.read_text()
        with mock.patch("menus.games.utils.roms_list_manager.os.replace", side_effect=OSError("full")), \
                self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            manager.add_game(self.rom(self.system, "b.gb"))
        self.assertEqual(self.file.read_text(), before)
        self.assertEqual(list(self.card.glob("*.tmp")), [])

    def test_a_game_of_an_unknown_system_is_kept_but_not_shown(self):
        entry = {"rom_file_path": str(self.roms / "GB" / "a.gb"), "game_system_name": "GONE", "display_name": "A"}
        self.device.get_emu_folder_for.return_value = str(self.emus / "GONE")
        TestSupport.write_json(self.file, [entry])
        manager = RomsListManager(str(self.file))
        self.assertEqual(manager.get_games(), [])
        self.assertEqual(json.loads(self.file.read_text()), [entry])

    def test_sort_by_the_stored_or_the_shown_name(self):
        manager = RomsListManager(str(self.file))
        for name in ("b.gb", "c.gb", "a.gb"):
            manager.add_game(self.rom(self.system, name))
        manager.sort_alphabetically()
        self.assertEqual(self.names(manager), ["a.gb", "b.gb", "c.gb"])
        shown = {"a": "Zelda", "b": "Mario", "c": "Asterix"}
        manager.sort_alphabetically(lambda rom: shown[rom.display_name])
        self.assertEqual(self.names(manager), ["c.gb", "b.gb", "a.gb"])
        self.assertTrue(manager.is_on_list(self.rom(self.system, "b.gb")))


class SavedListsTest(GameLibraryTestCase):
    def setUp(self):
        super().setUp()
        self.system = self.add_system("GB", [f"{i:02}.gb" for i in range(22)])

    def names(self, games):
        return [os.path.basename(g.rom_file_path) for g in games]

    def test_favorites(self):
        self.replace(FavoritesManager, "_favoritesManager", None)
        FavoritesManager.initialize(str(self.card / "favorites.json"))
        game = self.rom(self.system, "01.gb")
        FavoritesManager.add_favorite(game)
        self.assertTrue(FavoritesManager.is_favorite(game))
        FavoritesManager.remove_favorite(game)
        self.assertEqual(FavoritesManager.get_favorites(), [])

    def test_recents_are_capped(self):
        games = [object() for _ in range(1002)]
        manager = mock.Mock(**{"get_games.return_value": games})
        self.replace(RecentsManager, "_recentsManager", manager)
        RecentsManager._init_event.set()
        RecentsManager.add_game("new")
        manager.add_game.assert_called_once_with("new")
        self.assertEqual([c.args[0] for c in manager.remove_game.call_args_list], games[1000:])

    def test_the_game_switcher_list_keeps_the_newest_twenty(self):
        TestSupport.use_pyui_config(self, {"gameSwitcherPath": str(self.card / "switcher.json")})
        self.replace(CustomGameSwitcherListManager, "_recentsManager", None)
        self.replace(CustomGameSwitcherListManager, "_exists", False)
        with mock.patch.object(custom_gameswitcher_list_manager.PyUiConfig, "get_gameswitcher_path",
                               return_value=str(self.card / "switcher.json")):
            CustomGameSwitcherListManager.initialize()
        for i in range(22):
            CustomGameSwitcherListManager.add_game(self.rom(self.system, f"{i:02}.gb"))
        self.assertEqual(self.names(CustomGameSwitcherListManager.get_recents()),
                         [f"{i:02}.gb" for i in range(21, 1, -1)])
        self.assertFalse(CustomGameSwitcherListManager.contains_game(self.rom(self.system, "00.gb")))

    def test_no_game_switcher_list_without_a_path(self):
        self.replace(CustomGameSwitcherListManager, "_exists", False)
        with mock.patch.object(custom_gameswitcher_list_manager.PyUiConfig, "get_gameswitcher_path", return_value=None):
            CustomGameSwitcherListManager.initialize()
        game = self.rom(self.system, "00.gb")
        CustomGameSwitcherListManager.add_game(game)
        self.assertEqual(CustomGameSwitcherListManager.get_recents(), [])
        self.assertFalse(CustomGameSwitcherListManager.contains_game(game))
        self.assertFalse(CustomGameSwitcherListManager.remove_game(game))


class CollectionsTest(GameLibraryTestCase):
    def setUp(self):
        super().setUp()
        self.system = self.add_system("GB", ["a.gb", "B.gb"])
        self.folder = self.card / "Collections"
        for name in ("_collections", "_collections_folder", "_game_system_utils"):
            self.replace_attribute(name)
        CollectionsManager.initialize(str(self.folder))
        self.a = self.rom(self.system, "a.gb")
        self.b = self.rom(self.system, "B.gb")

    def replace_attribute(self, name):
        patcher = mock.patch.object(CollectionsManager, name, None, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def saved(self):
        return json.loads((self.folder / "collections.json").read_text())

    def test_starts_with_an_empty_file(self):
        self.assertEqual(CollectionsManager.get_collection_names(), [])
        self.assertEqual(self.saved(), [])

    def test_create_once_then_delete(self):
        CollectionsManager.create_collection("Best")
        CollectionsManager.create_collection("Best")
        self.assertEqual(CollectionsManager.get_collection_names(), ["Best"])
        CollectionsManager.delete_collection("Best")
        self.assertEqual(self.saved(), [])

    def test_games_are_added_once_and_listed_by_file_name(self):
        for game in (self.b, self.a, self.b):
            CollectionsManager.add_game_to_collection("Best", game)
        games = CollectionsManager.get_games_in_collection("Best")
        self.assertEqual([os.path.basename(g.rom_file_path) for g in games], ["a.gb", "B.gb"])
        self.assertEqual(CollectionsManager.get_games_in_collection("Other"), [])

    def test_a_collection_goes_with_its_last_game(self):
        CollectionsManager.add_game_to_collection("Best", self.a)
        CollectionsManager.add_game_to_collection("Best", self.b)
        CollectionsManager.remove_from_collection("Best", self.a)
        self.assertEqual(CollectionsManager.get_collection_names(), ["Best"])
        CollectionsManager.remove_from_collection("Best", self.b)
        self.assertEqual(CollectionsManager.get_collection_names(), [])

    def test_removing_a_game_everywhere_keeps_collections_made_empty(self):
        CollectionsManager.create_collection("Made empty")
        CollectionsManager.add_game_to_collection("Only A", self.a)
        CollectionsManager.add_game_to_collection("Both", self.a)
        CollectionsManager.add_game_to_collection("Both", self.b)
        CollectionsManager.remove_game_from_collections(self.a)
        self.assertEqual(CollectionsManager.get_collection_names(), ["Made empty", "Both"])

    def test_which_collections_hold_a_game(self):
        CollectionsManager.add_game_to_collection("One", self.a)
        CollectionsManager.add_game_to_collection("Two", self.b)
        self.assertEqual(CollectionsManager.get_collections_containing_rom(self.a.rom_file_path), ["One"])
        self.assertEqual(CollectionsManager.get_collections_not_containing_rom(self.a.rom_file_path), ["Two"])

    def test_a_broken_file_reads_as_no_collections(self):
        (self.folder / "collections.json").write_text("{")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            CollectionsManager.load_from_file()
        self.assertEqual(CollectionsManager.get_collection_names(), [])


class RomImageAndNameTest(GameLibraryTestCase):
    def setUp(self):
        super().setUp()
        self.system = self.add_system("GB", ["Hacks/a.gb"])
        self.game = RomInfo(self.system, str(self.roms / "GB" / "Hacks" / "a.gb"))
        self.builder = RomSelectOptionsBuilder()
        self.replace(RomSelectOptionsBuilder, "_user_doesnt_want_to_resize", True)

    def image(self, *parts):
        path = self.add_file(self.card.joinpath(*parts))
        CachedExists.clear()
        return path

    def test_nothing_found(self):
        self.assertIsNone(self.builder.get_image_path(self.game))

    def test_each_place_wins_over_the_ones_before_it(self):
        """From the last resort to the first choice."""
        state = self.image("Saves", "state.png")
        self.device.get_save_state_image.return_value = state
        self.assertEqual(self.builder.get_image_path(self.game), state)
        for parts in (("Imgs", "GB", "Hacks", "a-thumb.png"),
                      ("Imgs", "GB", "Hacks", "a-image.png"),
                      ("Roms", "GB", "Imgs", "a-thumb.png"),
                      ("Roms", "GB", "Imgs", "a-image.png"),
                      ("Roms", "GB", "a.png"),
                      ("Imgs", "GB", "Hacks", "a.png"),
                      ("Roms", "GB", "Imgs", "a.jpg"),
                      ("Roms", "GB", "Imgs", "Hacks", "a.png"),
                      ("Roms", "GB", "Imgs", "a.qoi"),
                      ("Roms", "GB", "Imgs", "Hacks", "a.qoi")):
            path = self.image(*parts)
            self.assertEqual(self.builder.get_image_path(self.game), path)
        self.assertEqual(self.builder.get_image_path(self.game, prefer_savestate_screenshot=True), state)

    def test_the_gamelist_image_or_its_qoi_twin(self):
        art = self.card / "art" / "a.png"
        entry = SimpleNamespace(image=str(art), name="A")
        self.assertIsNone(self.builder.get_image_path(self.game, entry))
        twin = self.image("art", "a.qoi")
        self.assertEqual(self.builder.get_image_path(self.game, entry), twin)
        self.image("art", "a.png")
        self.assertEqual(self.builder.get_image_path(self.game, entry), str(art))

    def test_a_gamelist_entry_without_an_image(self):
        self.assertIsNone(self.builder.get_image_path(self.game, SimpleNamespace(image=None, name="A")))

    def test_qoi_is_not_used_on_a_device_without_it(self):
        self.device.supports_qoi.return_value = False
        self.image("Roms", "GB", "Imgs", "Hacks", "a.qoi")
        png = self.image("Roms", "GB", "Imgs", "Hacks", "a.png")
        self.assertEqual(self.builder.get_image_path(self.game), png)

    def test_the_devices_catalogue(self):
        self.device.get_box_art_catalogue_dirs.return_value = [str(self.card / "catalogue")]
        path = self.image("catalogue", "GB", "box", "a.png")
        self.assertEqual(self.builder.get_image_path(self.game), path)

    def test_a_cart_that_is_an_image_shows_itself(self):
        system = self.add_system("PICO", ["cart.p8.png"], extlist="png")
        game = RomInfo(system, str(self.roms / "PICO" / "cart.p8.png"), "Something else")
        with mock.patch.object(self.builder, "first_existing", return_value=None):
            self.assertEqual(self.builder.get_image_path(game), game.rom_file_path)

    def test_default_image_path(self):
        self.assertEqual(self.builder.get_default_image_path(self.system, self.game.rom_file_path),
                         str(self.roms / "GB" / "Imgs" / "a.png"))

    def test_a_game_outside_a_roms_folder_has_no_image(self):
        game = RomInfo(self.system, os.path.join(os.sep, "elsewhere", "GB", "a.gb"))
        self.assertIsNone(self.builder.get_default_image_path(self.system, game.rom_file_path))
        self.assertIsNone(self.builder.get_image_path(game))

    def test_name_from_the_gamelist_then_the_stored_one(self):
        stored = RomInfo(self.system, self.game.rom_file_path, "Stored")
        self.assertEqual(self.builder.resolve_display_name(stored), "Stored")
        self.assertEqual(self.builder.resolve_display_name(stored, SimpleNamespace(name="Scraped")), "Scraped")
        self.assertEqual(self.builder.resolve_display_name(stored, SimpleNamespace(name=None)), "Stored")

    def test_the_gamelist_is_read_again_only_when_it_changes(self):
        path = self.roms / "GB" / "gamelist.xml"
        path.write_text("<gameList><game><path>a.gb</path><name>Old</name></game></gameList>")
        os.utime(path, (1000, 1000))
        first = self.builder.get_game_list("GB")
        self.assertIs(self.builder.get_game_list("GB"), first)
        path.write_text("<gameList><game><path>a.gb</path><name>New</name></game></gameList>")
        os.utime(path, (2000, 2000))
        self.assertEqual(self.builder.get_game_list("GB").get_by_file_path("/Roms/GB/a.gb").name, "New")

    def test_rom_list_puts_folders_first_and_filters(self):
        self.add_file(self.roms / "GB" / "zelda.gb")
        self.add_file(self.roms / "GB" / "Alleyway.gb")
        self.replace(RomListVerifier, "schedule", lambda key, verify: None)
        entries = self.builder.build_rom_list(self.system)
        self.assertEqual([e.get_primary_text() for e in entries], ["Hacks", "Alleyway", "zelda"])
        self.assertEqual(self.builder.count_roms(self.system), 3)
        only_z = self.builder.build_rom_list(self.system, lambda file, path, name: name.startswith("z"))
        self.assertEqual([e.get_primary_text() for e in only_z], ["zelda"])


class CheevosCacheTest(GameLibraryTestCase):
    def setUp(self):
        super().setUp()
        for name, value in (("_entries", []), ("_rom_paths", set()), ("_started", False), ("_loaded", threading.Event())):
            self.replace(CheevosCacheManager, name, value)

    def games(self, *games, enabled=True):
        self.replace(RaproxyCli, "enabled", lambda cli: enabled)
        self.replace(RaproxyCli, "run_json", lambda cli, *args: list(games))

    def test_the_first_question_loads_it_once(self):
        self.games({"game_id": 7, "title": "Alleyway", "rom_path": "/GB/a.gb", "unlocks": 3}, {"title": "no id"}, "rubbish")
        system = self.add_system("GB", ["a.gb"])
        self.assertIsNone(CheevosCacheManager.game_id_for_path("/x/GB/a.gb"))
        self.assertTrue(CheevosCacheManager.is_cached(self.rom(system, "a.gb")))
        self.assertFalse(CheevosCacheManager.is_cached(self.rom(system, "b.gb")))
        entry, = CheevosCacheManager.get_cached()
        self.assertEqual((entry.game_id, entry.title, entry.unlocks), (7, "Alleyway", 3))
        self.assertEqual(CheevosCacheManager.game_id_for_path("/x/GB/a.gb"), 7)
        self.assertIsNone(CheevosCacheManager.game_id_for_path("/x/GB/b.gb"))
        self.assertFalse(CheevosCacheManager.is_pending(self.rom(system, "a.gb")))
        with mock.patch.object(CheevosCacheManager, "refresh") as refresh:
            CheevosCacheManager.initialize()
        refresh.assert_not_called()

    def test_two_games_for_one_file_are_no_answer(self):
        self.games({"game_id": 7, "rom_path": "/GB/a.gb"}, {"game_id": 8, "rom_path": "/GB/a.gb"})
        CheevosCacheManager.refresh()
        self.assertIsNone(CheevosCacheManager.game_id_for_path("/x/GB/a.gb"))

    def test_nothing_without_the_proxy(self):
        self.games({"game_id": 7}, enabled=False)
        CheevosCacheManager.refresh()
        self.assertEqual(CheevosCacheManager.get_cached(), [])


class DaijishoThemeTest(GameLibraryTestCase):
    def index(self, qoi=False):
        self.device.supports_qoi.return_value = qoi
        self.folder = self.card / "daijisho"
        path = TestSupport.write_json(self.folder / "index.json", {"defaultWallpaperFilename": "default.jpg", "wallpaperList": [
            {"matchPlatformShortname": "genesis", "filename": "md.png"}, {"matchPlatformUniqueId": "n64", "filename": "n64.jpg"},
            {"matchPlatformShortname": "snes", "filename": "snes.jpeg"}]})
        return DaijishoThemeIndex(str(path))

    def name(self, path):
        return os.path.relpath(path, self.folder)

    def test_names(self):
        index = self.index()
        images = self.device.get_image_utils.return_value
        self.assertEqual(self.name(index.get_file_name_for_system("md")), "md.png")
        images.convert_from_jpg_to_png.assert_not_called()
        self.assertEqual(self.name(index.get_file_name_for_system("n64")), "n64.png")
        self.assertEqual([self.name(path) for path in images.convert_from_jpg_to_png.call_args.args], ["n64.jpg", "n64.png"])
        self.assertEqual(self.name(index.get_file_name_for_system("sfc")), "snes.png")
        self.assertEqual(index.get_file_name_for_system("unknown"), index.get_default_filename())

    def test_an_image_converted_before_is_used(self):
        for qoi, name in ((False, "n64.png"), (True, "n64.qoi")):
            index = self.index(qoi)
            self.add_file(self.folder / name)
            CachedExists.clear()
            self.assertEqual(self.name(index.get_file_name_for_system("n64")), name)
        self.assertEqual(self.device.get_image_utils.return_value.mock_calls, [])

    def test_the_original_when_it_cannot_be_converted(self):
        images = self.device.get_image_utils.return_value
        images.convert_from_jpg_to_png.side_effect = images.convert_from_jpg_to_qoi.side_effect = OSError("no")
        for qoi in (False, True):
            with self.assertLogs("pyui-tests", "WARNING"):
                self.assertEqual(self.name(self.index(qoi).get_file_name_for_system("n64")), "n64.jpg")


class MuosSystemsTest(GameLibraryTestCase):
    def test_a_system(self):
        config = MuosGameSystemConfig("GBA", "Nintendo Game Boy Advance")
        self.assertEqual((config.get_label(), config.get_emu_folder(), str(config)),
                         ("GBA", "Nintendo Game Boy Advance", "MuosGameSystemConfig(system_name='Nintendo Game Boy Advance')"))
        self.assertEqual(config.get_extlist(), [".gba"])
        self.assertTrue(config.get_launch().endswith("muos_launch.sh"))
        self.assertEqual((config.get_icon(), config.get_icon_selected(), config.subfolder_launch_file(), config.get_selected_cpu(),
                          config.get_selected_core()), (None,) * 5)
        self.assertEqual((config.get_cpu_options(), config.get_core_options(), config.get_devices(), config.get_launchlist()), ([],) * 4)
        self.assertEqual(config.get_effective_menu_selection("core"), "core")
        for label, menu, retroarch in (("GBA", False, True), ("PSP", False, False), ("Ports", True, False)):
            config = MuosGameSystemConfig(label, label)
            self.assertEqual((config.run_in_game_menu(), config.uses_retroarch()), (menu, retroarch))

    def test_file_names(self):
        self.assertTrue(RomFolders.is_valid_file("PICO-8", "Celeste.P8.PNG"))
        self.assertFalse(RomFolders.is_valid_file("PICO-8", "a.gb"))
        self.assertEqual(RomFolders.get_extensions("unknown"), [])

    def test_systems_with_games(self):
        utils = MuosGameSystemUtils({"GB": "Nintendo Game Boy", "NES": "Nintendo NES - Famicom"}, str(self.roms), str(self.emus))
        for path in ("GB/a.gb", "NES/readme.txt", "Mine/a.gb", "Unknown/a.gb"):
            self.add_file(self.roms / path)
        TestSupport.write_json(self.emus / "Mine" / "config.json", {"label": "Mine", "extlist": "gb"})
        (self.emus / "Unknown").mkdir()  # no config.json in it
        self.assertEqual([system.display_name for system in utils.get_active_systems()], ["GB", "Mine"])
        self.assertEqual(utils.get_game_system_by_name("GB").display_name, "GB")
        self.assertEqual(MuosGameSystemUtils({}, "gone", "gone").get_active_systems(), [])


class SmallPartsTest(GameLibraryTestCase):
    def test_a_file_based_system(self):
        config = self.add_system("GB", launch="run.sh", ingamemenu=1, uses_retroarch=1, cpuOptions=["a"], selectedCpu="a").game_system_config
        self.assertEqual((config.get_launch(), config.run_in_game_menu(), config.uses_retroarch(), config.get_cpu_options(), config.get_selected_cpu()),
                         ("run.sh", True, True, ["a"], "a"))
        self.assertIn("GB", str(config))
        self.device.get_emu_folder_for.return_value = str(self.emus / "GB")
        self.assertEqual(self.utils.rom_utils._get_valid_suffix("GB"), {".gb", ".zip"})

    def test_a_gamelist_entry_prints_its_fields(self):
        self.add_file(self.roms / "GB" / "a.gb")
        xml = self.roms / "GB" / "gamelist.xml"
        xml.write_text("<gameList><game><path>./a.gb</path><name>Alleyway</name></game></gameList>")
        self.assertIn("Alleyway", repr(MiyooGameList(str(xml)).get_by_file_path("/card/Roms/GB/a.gb")))

    def test_favorites_as_paths(self):
        self.device.parse_favorites.return_value = [SimpleNamespace(rom_path=str(self.roms / "x" / ".." / "a.gb"))]
        self.assertEqual(RomSelectOptionsBuilder()._build_favorites_dict(), [os.path.realpath(self.roms / "a.gb")])

if __name__ == "__main__":
    unittest.main()
