"""Matching ROM names to titles, and fetching box art and manuals from ScreenScraper and libretro."""
import io
import json
import os
import ssl
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse

from tests.support import TestSupport
from tests.ui_support import HeadlessUi

TestSupport.use_pyui_config(unittest.TestCase())  # screenscraper reads the config when imported

from utils.progress_renderer import LoadingScreen, ProgressStyle
from controller.controller_inputs import ControllerInput
from games.utils.box_art_resizer import BoxArtResizer
from menus.games import game_select_menu_popup
from menus.games.utils.rom_select_options_builder import RomSelectOptions
from utils.ffmpeg_image_utils import FfmpegImageUtils
from utils.scrapers import box_art_scraper, manual_scraper, screenscraper
from utils.scrapers.box_art_scraper import BoxArtScraper
from utils.scrapers.box_art_source import BoxArtRequest, BoxArtSource
from utils.scrapers.box_art_sources import BoxArtSources, FallbackBoxArtSource
from utils.scrapers.boxart_library import BoxArtLibrary
from utils.scrapers.host_ping import HostPing
from utils.scrapers.image_downloader import ImageDownloader
from utils.scrapers.libretro_box_art_source import LibretroBoxArtSource
from utils.scrapers.libretro_systems import LibretroSystems
from utils.scrapers.manual_scraper import ManualScraper, ManualSearchAborted
from utils.scrapers.name_matcher import GameNameMatcher
from utils.scrapers.screenscraper import ScreenScraper, ScreenScraperError, ScreenScraperGame
from utils.scrapers.screenscraper_box_art_source import ScreenScraperBoxArtSource


class GameNameMatcherTest(unittest.TestCase):
    def setUp(self):
        self.matcher = GameNameMatcher()

    def test_normalize_drops_tags_and_separators(self):
        self.assertEqual(self.matcher.normalize_name("Super_Mario - Land, (USA) [!]"), "Super Mario Land")

    def test_edit_distance(self):
        for a, b, distance in (("", "abc", 3), ("abc", "", 3), ("kitten", "sitting", 3), ("same", "same", 0)):
            self.assertEqual(self.matcher.edit_distance(a, b), distance)

    def test_tokens_match(self):
        for a, b in (("zelda", "zelda"), ("dragon", "dragonball"), ("sonic", "sonik"), ("tetris", "tetriss")):
            self.assertTrue(self.matcher.tokens_match(a, b), (a, b))
        for a, b in (("ii", "iii"), ("mario", "wario world"), ("abc", "abd"), ("supermario", "superwario")):
            self.assertFalse(self.matcher.tokens_match(a, b), (a, b))

    def test_tokenize_expands_numbers_and_drops_stopwords(self):
        self.assertEqual(self.matcher.tokenize("The Sonic & 2"), {"sonic", "ii"})
        self.assertEqual(self.matcher.tokenize("ff 7"), {"final fantasy", "vii"})
        self.assertEqual(self.matcher.tokenize("dragonball"), {"dragonball", "drago", "nball"})

    def test_similarity_without_tokens_is_zero(self):
        for score in (self.matcher.weighted_similarity, self.matcher.f1_similarity):
            self.assertEqual(score(set(), {"a"}), 0.0)
            self.assertEqual(score({"a"}, set()), 0.0)
        self.assertEqual(self.matcher.f1_similarity({"abc"}, {"xyz"}), 0.0)

    def test_similarity_penalises_missing_and_extra_words(self):
        full = self.matcher.weighted_similarity({"sonic", "ii"}, {"sonic", "ii"})
        extra = self.matcher.weighted_similarity({"sonic", "ii"}, {"sonic", "ii", "blast"})
        missing = self.matcher.weighted_similarity({"sonic", "ii"}, {"sonic", "xx"})
        self.assertEqual(full, 1.0)
        self.assertGreater(full, extra)
        self.assertGreater(extra, missing)
        self.assertAlmostEqual(self.matcher.f1_similarity({"sonic"}, {"sonic", "blast"}), 2 / 3)

    def test_an_exact_title_wins(self):
        names = ["Sonic The Hedgehog 2 (USA)", "Sonic The Hedgehog (USA)"]
        self.assertEqual(self.matcher.find_best_match("sonic the hedgehog (Europe)", names), names[1])

    def test_a_close_title_is_found_and_a_distant_one_is_not(self):
        names = ["Tetris Attack (USA)", "Turok (USA)"]
        self.assertEqual(self.matcher.find_best_match("Tetris Atack", names), names[0])
        self.assertIsNone(self.matcher.find_best_match("Terranigma", names))
        self.assertIsNone(self.matcher.find_best_match("Wario Land", names))
        self.assertIsNone(self.matcher.find_best_match("Tetris", []))

    def test_equal_scores_go_to_the_region_then_the_shortest_name(self):
        # Two missing words keep the score under the early exit, so every candidate is compared.
        names = ["Alpha Beta Gamma Delta One (Japan)", "Alpha Beta Gamma Delta Two (USA)", "Alpha Beta Gamma Delta Six (UK)"]
        target = "Alpha Beta Gamma Delta Zzz"
        self.assertEqual(self.matcher.find_best_match(target, names), names[2])
        self.assertEqual(GameNameMatcher("JAPAN").find_best_match(target, names), names[0])


class ScreenScraperRequestTest(unittest.TestCase):
    def setUp(self):
        self.client = object.__new__(ScreenScraper)
        self.client.__dict__.update(devid="dev", devpassword="devpass", username="user", password="pa&ss", stopped=None,
                                    threads=1, _failures=0, _slots=screenscraper.threading.BoundedSemaphore(1),
                                    _stop_lock=screenscraper.threading.Lock(), hasher=mock.Mock())
        self.client.hasher.hash.return_value = ("crc", "ABCD", 10, "a.gb")
        self.urlopen = mock.patch.object(screenscraper, "urlopen").start()
        self.sleep = mock.patch.object(screenscraper.time, "sleep").start()
        self.addCleanup(mock.patch.stopall)

    def answer(self, *replies):
        self.urlopen.side_effect = [r if isinstance(r, Exception) else io.BytesIO(
            r if isinstance(r, bytes) else json.dumps(r).encode()) for r in replies]

    def http(self, code):
        error = HTTPError("http://x", code, "", {}, None)
        self.addCleanup(error.close)
        return error

    def query(self, call=-1):
        return {k: v[0] for k, v in parse_qs(urlparse(self.urlopen.call_args_list[call][0][0]).query).items()}

    def test_the_request_carries_both_logins_escaped(self):
        self.answer({"ok": 1})
        self.assertEqual(self.client._get("x.php", systemeid=9), {"ok": 1})
        query = self.query()
        self.assertEqual((query["devid"], query["ssid"], query["sspassword"], query["systemeid"], query["output"]),
                         ("dev", "user", "pa&ss", "9", "json"))

    def test_http_errors_that_stop_the_run(self):
        kinds = {403: "login", 430: "quota", 431: "quota", 401: "closed", 423: "closed", 426: "closed"}
        for code, kind in kinds.items():
            with self.subTest(code):
                self.answer(self.http(code))
                with self.assertRaises(ScreenScraperError) as raised:
                    self.client._get("x.php")
                self.assertEqual(raised.exception.kind, kind)

    def test_http_errors_that_mean_no_result(self):
        for code in (404, 500):
            self.answer(self.http(code))
            self.assertIsNone(self.client._get("x.php"))

    def test_a_busy_server_is_tried_again_then_given_up(self):
        self.answer(self.http(429), {"ok": 1})
        self.assertEqual(self.client._get("x.php"), {"ok": 1})
        self.answer(*[self.http(429) for _ in range(ScreenScraper.BUSY_RETRIES + 1)])
        self.assertIsNone(self.client._get("x.php"))
        self.assertEqual(self.sleep.call_count, 1 + ScreenScraper.BUSY_RETRIES)

    def test_a_rejected_certificate_means_a_wrong_clock(self):
        for reason, kind in ((ssl.SSLCertVerificationError("not yet valid"), "clock"), (OSError("down"), "network")):
            self.answer(URLError(reason))
            with self.assertRaises(ScreenScraperError) as raised:
                self.client._get("x.php")
            self.assertEqual(raised.exception.kind, kind)

    def test_only_several_bad_replies_in_a_row_stop_a_run_of_games(self):
        self.answer(b"not json", TimeoutError("slow"), {"ok": 1}, b"x", b"x", b"x")
        self.assertIsNone(self.client._get("x.php", per_game=True))
        self.assertIsNone(self.client._get("x.php", per_game=True))
        self.assertEqual(self.client._get("x.php", per_game=True), {"ok": 1})
        self.assertIsNone(self.client._get("x.php", per_game=True))
        self.assertIsNone(self.client._get("x.php", per_game=True))
        with self.assertRaises(ScreenScraperError):
            self.client._get("x.php", per_game=True)

    def test_start_uses_the_accounts_threads(self):
        for given, threads in ((4, 4), ("2", 2), (0, 1), (None, 1), ("many", 1)):
            with self.subTest(given):
                self.answer({"response": {"ssuser": {"maxthreads": given}}})
                self.client.start()
                self.assertEqual(self.client.threads, threads)

    def test_start_needs_the_developer_login_and_a_user_record(self):
        self.answer({"response": {}})
        with self.assertRaises(ScreenScraperError):
            self.client.start()
        self.client.devpassword = ""
        with self.assertRaises(ScreenScraperError):
            self.client.start()
        self.assertEqual(self.urlopen.call_count, 1)

    def test_without_an_account(self):
        self.client.username = self.client.password = ""
        self.client.threads = 4
        self.assertTrue(self.client.ready())
        # Nothing said about it counts as open.
        for reply in ({"response": {"serveurs": {"closefornomember": "0"}}}, {"response": {"serveurs": "x"}}, {"response": "x"}, {}):
            self.answer(reply)
            self.assertEqual((self.client.start(), self.client.threads), ({}, 1))
        self.answer({"response": {"jeu": {"medias": [{"type": "box-2D", "region": "us", "url": "http://ss/us?x=1"}]}}})
        self.assertTrue(self.client.box_art_url(9, "/r/a.gb", "Game", "USA", 1, 1))
        self.assertEqual(self.query()["devid"], "dev")
        self.assertFalse({"ssid", "sspassword"} & set(self.query()))

    def test_closed_for_users_without_an_account(self):
        self.client.username = ""
        for closed in ("1", 1):
            self.answer({"response": {"serveurs": {"closefornomember": closed}}})
            with self.assertRaises(ScreenScraperError) as raised:
                self.client.start()
            self.assertEqual(raised.exception.kind, ScreenScraperError.CLOSED)

    def test_stop_keeps_the_first_reason(self):
        self.assertTrue(self.client.ready())
        self.client.stop("quota")
        self.client.stop("network")
        self.assertEqual(self.client.stopped, "quota")
        self.assertFalse(self.client.ready())

    def test_box_art_url_takes_the_best_region(self):
        media = [{"type": "box-2D", "region": "jp", "url": "http://ss/jp?x=1"},
                 {"type": "box-2D", "region": "eu", "url": "http://ss/eu?x=1"},
                 {"type": "box-2D", "region": "us"}, {"type": "wheel", "region": "us", "url": "http://ss/w"}, "junk"]
        self.answer({"response": {"jeu": {"medias": media}}})
        url = self.client.box_art_url(9, "/r/a.gb", "Game (Europe)", "USA", 640, 480)
        self.assertEqual(url, "http://ss/eu?x=1&maxwidth=640&maxheight=480&outputformat=png")
        self.assertEqual((self.query()["crc"], self.query()["romtaille"]), ("ABCD", "10"))

    def test_no_box_art(self):
        for reply in ({"response": {"jeu": {"medias": []}}}, {"response": {"jeu": {"medias": "x"}}}, {"response": "x"}, {}):
            self.answer(reply)
            self.assertIsNone(self.client.box_art_url(9, "/r/a.gb", "Game", "USA", 1, 1))

    def test_nothing_is_asked_without_a_hash_or_once_cancelled(self):
        self.assertIsNone(self.client._game_by_hash(9, "/r/a.gb", cancelled=lambda: True))
        self.client.hasher.hash.return_value = None
        self.assertIsNone(self.client._game_by_hash(9, "/r/a.gb"))
        self.urlopen.assert_not_called()

    def game(self, game_id, name, system=9, manual=True):
        return {"id": game_id, "systeme": {"id": system}, "noms": [{"text": name}],
                "medias": [{"type": "manuel", "url": "http://m"}] if manual else []}

    def test_manual_candidates_are_filtered_and_ranked(self):
        self.answer({"response": {"jeux": [self.game(1, "Super Mario Kart"), self.game(2, "Super Mario Land 2"),
                                           self.game(3, "Super Mario Land", system=5), self.game(4, "Super Mario Land", manual=False),
                                           self.game(5, "Super Mario Land")]}},
                    {"response": {"jeux": {"jeu": self.game(6, "Super Mario Land 2")}}})
        found = self.client.manual_game_candidates(9, "Super Mario Land 2 (USA)", exclude_game_ids=[5])
        self.assertEqual([g.id for g in found], [2, 6, 1])
        self.assertEqual([self.query(0)["recherche"], self.query(1)["recherche"]], ["Super Mario Land 2", "Super Mario"])

    def test_a_short_title_is_searched_once(self):
        self.answer({"response": {}})
        self.assertEqual(self.client.manual_game_candidates(9, "Tetris (World)"), [])
        self.assertEqual(self.client.manual_game_candidates(9, "(USA)"), [])
        self.assertEqual(self.urlopen.call_count, 1)

    def test_saved_login(self):
        path = TestSupport.temp_dir(self) / "Saves" / "ss.json"
        with mock.patch.object(ScreenScraper, "USER_FILE", str(path)):
            ScreenScraper.sign_out()  # not signed in: nothing to remove
            ScreenScraper.save_login("me", "secret")
            client = ScreenScraper()
            self.assertEqual((client.username, client.password, client.signed_in()), ("me", "secret", True))
            ScreenScraper.sign_out()
            self.assertFalse(ScreenScraper().signed_in())


class ScreenScraperGameTest(unittest.TestCase):
    def test_names_and_title(self):
        game = ScreenScraperGame({"nom": {"text": "Main"}, "noms": [{"text": "Regional"}, {"text": ""}, "junk"]})
        self.assertEqual((game.names, game.title), (["Main", "Regional"], "Main"))

    def test_an_unexpected_record_is_empty(self):
        for record in (None, [], {"medias": "x", "noms": "x", "systeme": 5}):
            game = ScreenScraperGame(record)
            self.assertEqual((game.id, game.system_id, game.title, game.manuals), (None, None, "", []))

    def test_only_pdf_manuals(self):
        pdf = {"type": "manuel", "url": "u"}
        self.assertEqual(ScreenScraperGame({"medias": [
            pdf, {**pdf, "format": "PDF"}, {**pdf, "format": "cbz"}, {"type": "manuel"}, {"type": "box-2D", "url": "u"}]}).manuals,
            [pdf, {**pdf, "format": "PDF"}])


class ManualScraperTest(unittest.TestCase):
    def setUp(self):
        self.roms = TestSupport.temp_dir(self) / "GB"
        self.roms.mkdir()
        self.system = SimpleNamespace(system_name="gb", folder_paths=[str(self.roms)])
        self.rom = str(self.roms / "Hacks" / "a.gb")
        self.target = self.roms / "Manuals" / "a.pdf"
        self.scraper = ManualScraper()
        self.client = self.scraper._client = mock.Mock(stopped=None)
        self.messages = mock.patch.object(manual_scraper.Display, "display_message").start()
        self.urlopen = mock.patch.object(manual_scraper, "urlopen").start()
        self.addCleanup(mock.patch.stopall)
        self.device = TestSupport.use_device(self, mock.Mock())
        self.device.get_system_config.return_value.get_preferred_region.return_value = "EUROPE"

    def download(self, body):
        self.urlopen.side_effect = [io.BytesIO(body)] if isinstance(body, bytes) else body
        return self.scraper.download_manual_for_rom(self.system, self.rom, "a", {"url": "http://m"})

    def test_a_manual_goes_in_the_systems_folder(self):
        self.assertFalse(self.scraper.has_manual_for_rom(self.system, self.rom, "a"))
        self.assertIs(self.download(b"%PDF-1.4 body"), True)
        self.assertEqual(self.target.read_bytes(), b"%PDF-1.4 body")
        self.assertTrue(self.scraper.has_manual_for_rom(self.system, self.rom, "a"))

    def test_a_bad_download_leaves_nothing_behind(self):
        for body in (b"NOMEDIA", OSError("down")):
            self.assertIs(self.download(body), False)
        with mock.patch.object(ManualScraper, "MAX_MANUAL_BYTES", 5):
            self.assertIs(self.download(b"%PDF-1.4 too big"), False)
        self.assertEqual(list((self.roms / "Manuals").iterdir()), [])

    def test_no_url_means_no_manual(self):
        self.assertEqual(self.scraper.download_manual_for_rom(self.system, self.rom, "a", {}), "missing")

    def test_a_rom_outside_the_system_has_no_manual_path(self):
        self.assertIsNone(self.scraper.get_manual_path_for_rom(self.system, str(self.roms) + "C/a.gb", "a"))
        self.assertIsNone(self.scraper.download_manual_for_rom(self.system, str(self.roms.parent / "a.gb"), "a", {"url": "u"}))
        self.urlopen.assert_not_called()

    def test_delete(self):
        self.assertFalse(self.scraper.delete_manual_for_rom(self.system, self.rom, "a"))
        self.target.parent.mkdir()
        self.target.write_bytes(b"%PDF-")
        self.assertTrue(self.scraper.delete_manual_for_rom(self.system, self.rom, "a"))
        self.assertFalse(self.target.exists())

    def test_a_search_needs_wifi_the_developer_login_and_a_known_system(self):
        self.assertIsNotNone(self.scraper.prepare_manual_search(self.system))
        self.client.start.assert_called_once()
        self.device.is_wifi_enabled.return_value = False
        with self.assertRaises(ManualSearchAborted):
            self.scraper.prepare_manual_search(self.system)
        self.device.is_wifi_enabled.return_value = True
        with self.assertRaises(ManualSearchAborted):
            self.scraper.prepare_manual_search(SimpleNamespace(system_name="NOT_A_SYSTEM"))
        self.client.signed_in.return_value = False  # an account is optional
        self.assertIsNotNone(self.scraper.prepare_manual_search(self.system))
        self.client.has_dev_credentials.return_value = False
        with self.assertRaises(ManualSearchAborted):
            self.scraper.prepare_manual_search(self.system)

    def test_a_failed_search_stops_the_client_until_reset(self):
        self.client.manual_game_by_hash.side_effect = ScreenScraperError("quota")
        with self.assertRaises(ManualSearchAborted):
            self.scraper.get_hash_manual_game(self.system, self.rom)
        self.client.stop.assert_called_once_with("quota")
        self.scraper.reset()
        self.assertIsNone(self.scraper._client)

    def test_manuals_are_ordered_and_labelled_by_region(self):
        manuals = [{"region": "jp"}, {"region": "eu", "langue": "fr"}, {"region": "us"}, {"region": "eu", "langue": "fr"}, {}]
        ordered = self.scraper.get_sorted_manuals_for_game(SimpleNamespace(manuals=manuals), "Game (USA)")
        self.assertEqual([m.get("region") for m in ordered], ["us", "eu", "eu", "jp", None])
        self.assertEqual(self.scraper.get_manual_labels(ordered), ["us", "eu - fr", "eu - fr (2)", "jp", "Unknown region"])
        self.assertEqual(self.scraper.get_region_labels(SimpleNamespace(manuals=manuals), "Game"),
                         ["eu - fr", "us", "jp", "Unknown region"])
        self.assertEqual(self.scraper.get_sorted_manuals_for_game(None, "Game"), [])


class BoxArtScraperTest(unittest.TestCase):
    def setUp(self):
        folder = TestSupport.temp_dir(self)
        self.roms = folder / "Roms"
        self.scraper = object.__new__(BoxArtScraper)  # the constructor reads the device and the card
        self.scraper.__dict__.update(roms_dir=str(self.roms), _folder_to_system=None, cancelled=False,
                                     game_system_utils=mock.Mock(), source=mock.Mock(spec=BoxArtSource))
        self.image = str(folder / "a.png")
        self.device = TestSupport.use_device(self, mock.Mock(**{
            "get_game_images_folder_name.return_value": "Imgs", "get_boxart_large_resize_dimensions.return_value": (640, 480)}))

    def test_a_batch_skips_games_with_nowhere_to_save(self):
        self.scraper.__dict__.update(check_wifi=lambda: True, download_boxart=mock.Mock(),
                                     **{name: mock.Mock() for name in ("_show_notices", "log_and_display_message",
                                                                       "_emit_boxart_scrape_progress")})
        with mock.patch.object(box_art_scraper, "BoxArtResizer") as resizer, mock.patch.object(box_art_scraper, "Progress"):
            self.scraper.download_boxart_batch("GB", [("lost", None, "/lost.gb"), ("a", self.image, "/a.gb")])
        self.scraper.download_boxart.assert_called_once_with("GB", "a", self.image, "/a.gb")
        resizer.patch_boxart_list.assert_called_once_with([self.image])

    def test_picking_art_for_a_game_with_nowhere_to_save(self):
        game = SimpleNamespace(game_system=SimpleNamespace(system_name="GB", game_system_config=None), rom_file_path="/lost.gb")
        with mock.patch.multiple(game_select_menu_popup, Display=mock.DEFAULT, BoxArtScraper=mock.DEFAULT, BoxArtResizer=mock.DEFAULT,
                                 RomSelectOptions=mock.DEFAULT, RomFileNameUtils=mock.DEFAULT,
                                 ListOfOptionsSelectionMenu=mock.DEFAULT) as mocks:
            scraper = mocks["BoxArtScraper"].return_value
            scraper.get_image_list_for_system.return_value = ["a.png"]
            mocks["RomFileNameUtils"].get_rom_name_without_extensions.return_value = "lost"
            mocks["ListOfOptionsSelectionMenu"].return_value.get_selected_option_index.return_value = 0
            mocks["RomSelectOptions"].get_builder.return_value.get_default_image_path.return_value = None
            object.__new__(game_select_menu_popup.GameSelectMenuPopup).select_specific_boxart(ControllerInput.A, game)
        scraper.download_remote_image_for_system.assert_not_called()
        mocks["BoxArtResizer"].patch_boxart_list.assert_not_called()

    def test_an_alternative_folder_name_is_mapped_to_its_system(self):
        self.scraper.game_system_utils.get_active_systems.return_value = [
            SimpleNamespace(system_name="GB", folder_paths=["/r/GB", "/r/Game Boy"])]
        self.assertEqual(self.scraper._resolve_canonical_system_name("Game Boy"), "GB")
        self.assertEqual(self.scraper._resolve_canonical_system_name("Other"), "Other")

    def test_the_source_is_asked_for_the_art(self):
        self.scraper.source.download.return_value = True
        self.assertTrue(self.scraper.download_boxart("GB", "a", self.image, "/a.gb"))
        request = self.scraper.source.download.call_args.args[0]
        self.assertEqual((request.system_name, request.rom_name, request.image_path, request.rom_path),
                         ("GB", "a", self.image, "/a.gb"))
        self.assertFalse(request.cancelled())
        self.scraper.cancelled = True
        self.assertTrue(request.cancelled())
        self.assertFalse(self.scraper.download_boxart("GB", "a", self.image))
        self.scraper.source.download.assert_called_once()


class LibretroBoxArtSourceTest(unittest.TestCase):
    def setUp(self):
        self.db = TestSupport.temp_dir(self)
        self.image = str(self.db / "a.png")
        TestSupport.use_device(self, mock.Mock(**{"get_system_config.return_value.get_preferred_region.return_value": "USA"}))
        self.source = LibretroBoxArtSource()
        self.source.db_dir = str(self.db)
        self.source.downloader = mock.Mock(**{"download.return_value": True})

    def add_list(self, system, *names):
        (self.db / f"{system}_games.txt").write_text("\n".join(names), encoding="utf-8")

    def urls(self):
        return [call.args[0] for call in self.source.downloader.download.call_args_list]

    def test_match_keeps_the_images_real_name(self):
        self.add_list("GB", "Tetris (World).png", "Zelda.png")
        self.assertEqual(self.source.find_image_name("GB", "tetris (Japan)"), "Tetris (World).png")
        self.assertIsNone(self.source.find_image_name("GB", "Pokemon Red"))
        self.assertIsNone(self.source.find_image_name("NES", "Tetris"))

    def test_arcade_names_come_from_the_mame_list(self):
        self.add_list("ARCADE", "Street Fighter II.png")
        self.assertIsNone(self.source.find_image_name("CPS1", "sf2"))
        self.source._arcade_xml_cache = None
        (self.db / "mame_names.xml").write_text(
            "<l><game><path>./sf2.zip</path><name>Street Fighter II</name></game><game><path>./x.zip</path></game></l>")
        self.assertEqual(self.source.find_image_name("CPS1", "sf2"), "Street Fighter II.png")
        self.assertIsNone(self.source.find_image_name("CPS1", "Street Fighter II"))

    def test_disc_arcade_games_may_match_by_title(self):
        self.add_list("NAOMI", "Crazy Taxi.png")
        self.assertEqual(self.source.find_image_name("NAOMI", "Crazy Taxi"), "Crazy Taxi.png")

    def test_a_related_system_is_tried_too(self):
        self.add_list("GBC", "Tetris DX.png")
        self.add_list("GB", "Alleyway.png")
        self.assertTrue(self.source.download(BoxArtRequest("GB", "Tetris DX", self.image)))
        self.assertEqual(self.urls(), ["http://thumbnails.libretro.com/Nintendo%20-%20Game%20Boy%20Color/Named_Boxarts/Tetris%20DX.png"])
        self.assertFalse(self.source.download(BoxArtRequest("GB", "Unknown Game", self.image)))
        self.assertFalse(self.source.download(BoxArtRequest("NOT_A_SYSTEM", "Tetris DX", self.image)))
        self.assertEqual(len(self.urls()), 1)

    def test_the_mirror_is_tried_when_libretro_fails(self):
        self.source.downloader.download.side_effect = [False, True, False, False]
        self.assertTrue(self.source.download_named("GB", "A & B.png", self.image))
        first, second = self.urls()
        self.assertEqual(first, "http://thumbnails.libretro.com/Nintendo%20-%20Game%20Boy/Named_Boxarts/A%20%26%20B.png")
        self.assertIn("/libretro-thumbnails/Nintendo_-_Game_Boy/master/Named_Boxarts/A%20%26%20B.png", second)
        self.assertFalse(self.source.download_named("GB", "A & B.png", self.image))

    def test_either_server_will_do(self):
        for up, expected, told in (("thumbnails.libretro.com", True, 0), ("github.com", True, 1), (None, False, 2)):
            notify = mock.Mock()
            with mock.patch.object(HostPing, "reaches", side_effect=lambda host: host == up):
                self.assertEqual(self.source.reachable(notify), expected)
            self.assertEqual(notify.call_count, told)

    def test_the_list_of_art_for_a_system(self):
        self.assertIsNone(self.source.image_names("GBA"))
        self.add_list("GBA", "a.png", "b.png")
        self.assertEqual(self.source.image_names("GBA"), ["a.png", "b.png"])

    def test_every_related_system_has_a_libretro_name(self):
        for system, others in LibretroBoxArtSource.CROSS_SYSTEM_FALLBACKS.items():
            for name in (system, *others):
                self.assertTrue(LibretroSystems().name_for(name), name)


class ScreenScraperBoxArtSourceTest(unittest.TestCase):
    def setUp(self):
        TestSupport.use_device(self, mock.Mock(**{"get_boxart_large_resize_dimensions.return_value": (640, 480)}))
        self.source = ScreenScraperBoxArtSource()
        self.client = self.source.client = mock.MagicMock(stopped=None, username="me", threads=1)
        self.client.stop.side_effect = lambda kind: setattr(self.client, "stopped", kind)
        self.source.downloader = mock.Mock(**{"download.return_value": True})

    def download(self, system="GB", rom="/r/a.gb"):
        return self.source.download(BoxArtRequest(system, "a", "/a.png", rom))

    def test_a_game_is_looked_up_by_its_rom(self):
        self.client.box_art_url.return_value = "http://art"
        self.assertTrue(self.download())
        self.assertEqual(self.client.box_art_url.call_args.args[1:3], ("/r/a.gb", "a"))
        self.assertEqual(self.source.downloader.download.call_args.args[:2], ("http://art", "/a.png"))
        self.client.box_art_url.return_value = None
        self.assertFalse(self.download())
        self.client.box_art_url.reset_mock()
        self.assertFalse(self.download(rom=None))
        self.assertFalse(self.download(system="NOT_A_SYSTEM"))
        self.client.ready.return_value = False
        self.assertFalse(self.download())
        self.client.box_art_url.assert_not_called()

    def test_errors_stop_it_for_the_run(self):
        self.client.box_art_url.side_effect = ScreenScraperError("quota")
        self.assertFalse(self.download())
        self.client.stop.assert_called_once_with("quota")
        self.assertIn("limit is used up", self.source.take_notices()[0])
        self.assertEqual(self.source.take_notices(), [])

    def test_access_is_checked_at_the_start(self):
        self.client.has_dev_credentials.return_value = False
        self.source.start()
        self.client.start.assert_not_called()
        self.client.has_dev_credentials.return_value = True
        self.client.start.return_value = {}
        self.source.start()
        self.assertEqual(self.source.take_notices(), [])
        self.client.start.side_effect = ScreenScraperError(ScreenScraperError.LOGIN)
        self.source.start()
        self.assertIn("rejected the login", self.source.take_notices()[0])

    def test_without_an_account_it_stops_quietly(self):
        self.client.signed_in.return_value = False
        self.client.start.side_effect = ScreenScraperError(ScreenScraperError.CLOSED)
        self.source.start()
        self.client.stop.assert_called_once_with(ScreenScraperError.CLOSED)
        self.assertEqual(self.source.take_notices(), [])

    def test_it_is_only_reachable_when_it_can_be_used(self):
        for ready, answers, expected in ((True, True, True), (True, False, False), (False, True, False)):
            self.client.ready.return_value = ready
            with mock.patch.object(HostPing, "reaches", return_value=answers):
                self.assertIs(self.source.reachable(mock.Mock()), expected)

    def test_only_a_png_or_a_jpeg_is_an_image(self):
        folder = TestSupport.temp_dir(self)
        path = folder / "x"
        for head, expected in ((b"\x89PNG\r\n", True), (b"\xff\xd8\xff\xe0", True), (b"NOMEDIA", False), (b"", False)):
            path.write_bytes(head)
            self.assertIs(self.source._is_image(str(path)), expected)
        self.assertFalse(self.source._is_image(str(folder / "gone")))

    def test_accounts_need_the_developer_login(self):
        self.assertEqual(len(self.source.accounts()), 1)
        self.client.has_dev_credentials.return_value = False
        self.assertEqual(self.source.accounts(), [])

    def test_signing_in_and_out(self):
        account = self.source.accounts()[0]
        with mock.patch.object(ScreenScraper, "save_login") as save, mock.patch.object(ScreenScraper, "sign_out") as sign_out:
            for kind, expected in ((ScreenScraperError.LOGIN, "did not accept"), ("other", "Could not check")):
                self.client.account.side_effect = ScreenScraperError(kind)
                self.assertIn(expected, account.sign_in("me", "secret"))
            self.client.account.side_effect = None
            self.client.signed_in.return_value = False
            self.assertIn("did not accept", account.sign_in(" ", "secret"))
            save.assert_not_called()
            self.client.signed_in.return_value = True
            self.assertIsNone(account.sign_in(" me ", "secret"))
            save.assert_called_once_with("me", "secret")
            account.sign_out()
            sign_out.assert_called_once_with()


class PlainBoxArtSource(BoxArtSource):
    """Only what a source must have."""

    def reachable(self, notify):
        return True

    def supports(self, system_name):
        return True

    def download(self, request):
        return False


class BoxArtSourcesTest(unittest.TestCase):
    def setUp(self):
        self.first, self.second = mock.Mock(spec=BoxArtSource), mock.Mock(spec=BoxArtSource)
        self.both = FallbackBoxArtSource([self.first, self.second])
        self.request = BoxArtRequest("GB", "a", "/a.png")

    def test_the_first_source_with_the_art_wins(self):
        self.assertTrue(self.both.download(self.request))
        self.second.download.assert_not_called()
        self.first.download.return_value = False
        self.assertTrue(self.both.download(self.request))
        self.second.download.assert_called_once_with(self.request)
        self.second.download.return_value = False
        self.assertFalse(self.both.download(self.request))

    def test_a_source_without_the_system_is_passed_over(self):
        self.first.supports.return_value = False
        self.assertTrue(self.both.supports("GB"))
        self.assertTrue(self.both.download(self.request))
        self.first.download.assert_not_called()

    def test_stopping_between_sources(self):
        self.request.cancelled = mock.Mock(side_effect=[False, True])
        self.first.download.return_value = False
        self.assertFalse(self.both.download(self.request))
        self.second.download.assert_not_called()

    def test_one_reachable_source_is_enough(self):
        for first, second, expected in ((True, False, True), (False, True, True), (False, False, False)):
            self.first.reachable.return_value, self.second.reachable.return_value = first, second
            self.assertEqual(self.both.reachable(mock.Mock()), expected)

    def test_a_source_that_is_down_is_told_only_when_all_are(self):
        self.first.reachable.side_effect = lambda notify: notify("first is down")
        for second, told in ((True, []), (False, ["first is down"])):
            self.second.reachable.return_value = second
            messages = []
            self.both.reachable(messages.append)
            self.assertEqual(messages, told)

    def test_a_named_image_comes_from_the_source_that_listed_it(self):
        self.first.image_names.return_value = None
        self.second.image_names.return_value = ["a.png"]
        self.assertEqual(self.both.image_names("GB"), ["a.png"])
        self.assertTrue(self.both.download_named("GB", "a.png", "/a.png"))
        self.first.download_named.assert_not_called()
        self.second.image_names.return_value = None
        self.assertIsNone(self.both.image_names("GB"))
        self.assertFalse(self.both.download_named("GB", "a.png", "/a.png"))

    def test_the_rest_is_gathered_from_all(self):
        self.first.take_notices.return_value, self.second.take_notices.return_value = ["one"], ["two"]
        self.first.accounts.return_value, self.second.accounts.return_value = [], ["account"]
        self.both.start()
        self.first.start.assert_called_once_with()
        self.second.start.assert_called_once_with()
        self.assertEqual((self.both.take_notices(), self.both.accounts()), (["one", "two"], ["account"]))

    def test_a_source_need_not_have_the_extras(self):
        source = PlainBoxArtSource()
        source.start()
        self.assertEqual((source.take_notices(), source.accounts(), source.image_names("GB"), source.download_named("GB", "a", "b")),
                         ([], [], None, False))
        self.assertFalse(source.preferred())

    def test_the_sources_can_be_swapped(self):
        TestSupport.use_device(self, mock.Mock())
        for signed_in, expected in ((False, [LibretroBoxArtSource, ScreenScraperBoxArtSource]),
                                    (True, [ScreenScraperBoxArtSource, LibretroBoxArtSource])):
            with mock.patch.object(ScreenScraper, "signed_in", return_value=signed_in):
                self.assertEqual([type(source) for source in BoxArtSources().create().sources], expected)
        with mock.patch.object(BoxArtSources, "ORDER", (PlainBoxArtSource,)):
            self.assertEqual([type(source) for source in BoxArtScraper().source.sources], [PlainBoxArtSource])

    def test_nothing_else_names_a_source(self):
        """AGENTS.md rule 9: the rest of PyUI uses BoxArtSource, so that the sources can be swapped."""
        main_ui = Path(box_art_scraper.__file__).resolve().parents[2]
        modules = [cls.__module__.rsplit(".", 1)[1] for cls in BoxArtSources.ORDER]
        may = {f"{module}.py" for module in modules} | {"box_art_sources.py"}
        private = (*modules, "box_art_url", "thumbnails.libretro.com")
        # The ScreenScraper client also finds the box art's address, for its source alone.
        found = [(path.name, name) for path in main_ui.rglob("*.py") if path.name not in may
                 for name in private if name in path.read_text(encoding="utf-8")]
        self.assertEqual(found, [("screenscraper.py", "box_art_url")])


class BoxArtLibraryTest(unittest.TestCase):
    def setUp(self):
        for name, value in (("_images", []), ("_order", []), ("_position", 0), ("_scan_started", True), ("_scan_complete", False)):
            patcher = mock.patch.object(BoxArtLibrary, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def ready(self, *images):
        BoxArtLibrary._images = list(images)
        BoxArtLibrary._scan_complete = True

    def test_nothing_until_the_scan_ends(self):
        self.assertTrue(BoxArtLibrary.is_scanning())
        self.assertIsNone(BoxArtLibrary.next_image())
        self.ready()
        self.assertFalse(BoxArtLibrary.is_scanning())
        self.assertIsNone(BoxArtLibrary.next_image())

    def test_every_image_shows_before_one_repeats(self):
        self.ready("a", "b", "c")
        self.assertEqual({BoxArtLibrary.next_image() for _ in range(3)}, {"a", "b", "c"})
        self.assertEqual({BoxArtLibrary.next_image() for _ in range(3)}, {"a", "b", "c"})

    def test_a_discarded_image_is_not_shown_again_and_none_is_skipped(self):
        self.ready("a", "b", "c")
        first = BoxArtLibrary.next_image()
        BoxArtLibrary.discard(first)
        BoxArtLibrary.discard("not there")
        rest = {"a", "b", "c"} - {first}
        self.assertEqual({BoxArtLibrary.next_image() for _ in range(2)}, rest)
        self.assertEqual({BoxArtLibrary.next_image() for _ in range(2)}, rest)

    def test_the_scan_takes_images_from_the_imgs_folders_only(self):
        roms = TestSupport.temp_dir(self)
        for name in ("GB/Imgs/a.PNG", "GB/Imgs/Hacks/b.qoi", "GB/Imgs/._c.png", "GB/Imgs/d.txt", "GB/Imgs_small/e.png", "GB/f.png"):
            (roms / name).parent.mkdir(parents=True, exist_ok=True)
            (roms / name).write_text("")
        TestSupport.use_device(self, mock.Mock(**{"get_game_images_folder_name.return_value": "Imgs",
                                                  "get_roms_dirs.return_value": [str(roms), str(roms / "gone")]}))
        BoxArtLibrary._scan()
        self.assertEqual(sorted(os.path.basename(p) for p in BoxArtLibrary._images), ["a.PNG", "b.qoi"])


class BoxArtResizerTest(unittest.TestCase):
    class ImageTool:
        """Stands in for ffmpeg: files hold their size as text."""

        def shrink_image_if_needed(self, source, target, width, height):
            if int(Path(source).read_text()) <= width:
                return False
            Path(target).write_text(str(width))
            return True

        def convert_from_png_to_qoi(self, png, qoi=None):
            Path(qoi or os.path.splitext(png)[0] + ".qoi").write_text(Path(png).read_text())

    def setUp(self):
        self.system = TestSupport.temp_dir(self) / "GB"
        (self.system / "Imgs").mkdir(parents=True)
        self.device = TestSupport.use_device(self, mock.Mock(**{
            "get_image_utils.return_value": self.ImageTool(), "get_boxart_small_resize_dimensions.return_value": (200, 200),
            "get_boxart_medium_resize_dimensions.return_value": (400, 300), "get_boxart_large_resize_dimensions.return_value": (640, 480)}))
        self.renderer = mock.Mock(**{"is_themed_loading_screen.return_value": False})
        for patcher in (mock.patch("games.utils.box_art_resizer.Progress.get_renderer", return_value=self.renderer),
                        mock.patch("games.utils.box_art_resizer.Display")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def art(self, size, name="a.png"):
        path = self.system / "Imgs" / name
        path.write_text(str(size))
        return path

    def files(self):
        return {str(p.relative_to(self.system)).replace(os.sep, "/"): p.read_text() for p in self.system.rglob("*") if p.is_file()}

    def test_a_large_image_becomes_three_sizes_and_the_original_goes(self):
        BoxArtResizer.patch_boxart_list([str(self.art(1000))])
        self.assertEqual(self.files(), {"Imgs/a.qoi": "640", "Imgs_med/a.qoi": "400", "Imgs_small/a.qoi": "200"})
        self.assertEqual((BoxArtResizer.total_count, BoxArtResizer.patched_count), (1, 1))

    def test_a_small_image_is_only_converted(self):
        BoxArtResizer.patch_boxart_list([str(self.art(150))])
        self.assertEqual(self.files(), {"Imgs/a.qoi": "150"})

    def test_an_optimized_image_is_left_alone(self):
        (self.system / "Imgs" / "a.qoi").write_text("done")
        path = self.art(1000)
        BoxArtResizer.patch_boxart_list([str(path)])
        self.assertEqual(self.files(), {"Imgs/a.png": "1000", "Imgs/a.qoi": "done"})
        self.assertEqual(BoxArtResizer.total_count, 0)

    def test_the_original_stays_when_it_cannot_be_converted(self):
        path = self.art(1000)
        with mock.patch.object(self.ImageTool, "shrink_image_if_needed", side_effect=OSError("no ffmpeg")):
            BoxArtResizer.patch_boxart_list([str(path)])
        self.assertEqual(self.files(), {"Imgs/a.png": "1000"})

    def test_equal_sizes_get_no_folder_of_their_own(self):
        self.device.get_boxart_small_resize_dimensions.return_value = (400, 300)
        (self.system / "Imgs_small").mkdir()
        BoxArtResizer.create_interim_folders(str(self.art(1000)))
        self.assertTrue((self.system / "Imgs_med").exists())
        BoxArtResizer.clear_interim_folders([str(self.art(1000))])
        self.assertFalse((self.system / "Imgs_small").exists())

    def test_candidates_are_images_not_yet_optimized(self):
        self.art(1, "a.png"), self.art(1, "b.JPG"), self.art(1, "c.png"), self.art(1, "c.qoi"), self.art(1, "d.txt")
        self.assertEqual(BoxArtResizer._candidate_images_in(str(self.system.parent)), 2)
        self.assertEqual(BoxArtResizer._candidate_images_in(str(self.system / "gone")), 0)


    def optimize_all(self, on_image=None):
        """process_rom_folders() over this system's folder; what it told the user."""
        second = TestSupport.temp_dir(self) / "missing"
        self.device.get_roms_dirs.return_value = [str(self.system.parent), str(second)]
        real = BoxArtResizer.process_image
        with mock.patch.object(BoxArtResizer, "monitor_for_input"), mock.patch("games.utils.box_art_resizer.Display.display_message") as message, \
                mock.patch("controller.controller.Controller.hold_screensaver"), \
                mock.patch.object(BoxArtResizer, "process_image", side_effect=lambda path: (real(path), on_image and on_image())):
            BoxArtResizer.process_rom_folders()
        return [call[0][0] for call in message.call_args_list]

    def test_every_system_is_searched(self):
        self.art(1000)
        self.art(150, "b.jpg")
        self.art(1, "notes.txt")
        (self.system.parent / "NES").mkdir()
        (self.system.parent / "file.txt").write_text("")
        self.assertEqual(self.optimize_all()[-1], "All boxart is optimized")
        self.assertEqual(self.files(), {"Imgs/a.qoi": "640", "Imgs_med/a.qoi": "400", "Imgs_small/a.qoi": "200", "Imgs/b.qoi": "150", "Imgs/notes.txt": "1"})
        self.assertEqual((BoxArtResizer.total_count, BoxArtResizer.scan_count, BoxArtResizer.patched_count), (2, 2, 2))

    def test_stopping_the_search(self):
        self.art(1000, "a.png")
        self.art(1000, "b.png")
        messages = self.optimize_all(on_image=lambda: setattr(BoxArtResizer, "_aborted", True))
        self.assertEqual((messages[-1], BoxArtResizer.patched_count), ("Aborting boxart patching", 1))
        self.assertEqual(len([name for name in self.files() if name.endswith(".png")]), 1)

    def test_art_of_games_in_folders_is_optimized_too(self):
        # The menus look for the art of Roms/GB/Hacks/a.gb in Imgs/Hacks.
        (self.system / "Imgs" / "Hacks").mkdir()
        self.art(1000, "Hacks/a.png")
        self.optimize_all()
        self.assertEqual(self.files(), {"Imgs/Hacks/a.qoi": "640", "Imgs_med/Hacks/a.qoi": "400", "Imgs_small/Hacks/a.qoi": "200"})

    def test_b_is_watched_for(self):
        presses = [None, ControllerInput.A, ControllerInput.B]
        BoxArtResizer._monitoring, BoxArtResizer._aborted = True, False
        with mock.patch("games.utils.box_art_resizer.Controller") as controls:
            controls.get_input.side_effect = lambda: presses[0] is not None or presses.pop(0)
            controls.last_input.side_effect = lambda: presses.pop(0)
            BoxArtResizer.monitor_for_input()
        self.assertEqual((BoxArtResizer._aborted, BoxArtResizer._monitoring, presses), (True, False, []))


class OptimizeArtProgressTest(unittest.TestCase):
    def test_progress_is_themed_only_when_the_theme_asks(self):
        with mock.patch.multiple(BoxArtResizer, scan_count=4, patched_count=1, total_count=2, create=True):
            style, lines = BoxArtResizer.optimize_art_update("/x/a.png", themed=False)
            self.assertEqual((style, lines[0]), (ProgressStyle.LEGACY, "Optimizing boxart a.png"))
            style, reading = BoxArtResizer.optimize_art_update("/x/a.png", themed=True)
            self.assertEqual((style, reading.percent, reading.loading_screen), (ProgressStyle.THEMED, 50, LoadingScreen.OPTIMIZE_ART))


class BoxArtRunTest(unittest.TestCase):
    """The scraper on a card, with the network left out."""

    def setUp(self):
        self.ui = HeadlessUi(self)
        self.scraper = BoxArtScraper()
        self.source = self.scraper.source = mock.Mock(spec=BoxArtSource, **{"take_notices.return_value": []})
        for name in ("patch_boxart_list",):
            patcher = mock.patch.object(BoxArtResizer, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def replace(self, name, value):
        patcher = mock.patch.object(self.scraper, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def test_ping(self):
        with mock.patch("utils.scrapers.host_ping.subprocess.call", side_effect=[0, 1]) as call:
            self.assertEqual([HostPing().reaches("a", 3, 4), HostPing().reaches("a")], [True, False])
        self.assertEqual(call.call_args_list[0].args[0], ["ping", "-c", "3", "-W", "4", "a"])
        for online in (True, False):
            with mock.patch.object(HostPing, "reaches", return_value=online):
                self.assertEqual(self.scraper.is_wifi_connected(), online)
        self.assertIn("Cloudflare ping failed; device is offline. Aborting.", self.ui.seen_texts())

    def test_a_run_needs_wifi_and_a_source(self):
        with mock.patch.object(self.ui.device, "is_wifi_enabled", return_value=False):
            self.assertFalse(self.scraper.check_wifi())
            self.source.reachable.assert_not_called()
        with mock.patch.object(self.ui.device, "is_wifi_enabled", return_value=True):
            for reachable in (True, False):
                self.source.reachable.return_value = reachable
                self.assertEqual(self.scraper.check_wifi(), reachable)

    def tasks(self, system="GBA"):
        return [(task[2], task[3]) for task in self.scraper.get_scrape_tasks_for_system(system)]

    def test_only_games_without_art_are_scraped(self):
        self.ui.add_rom("GBA", "Beta.gba", image=True)
        self.ui.add_rom("GBA", "Hacks/Delta.gba")
        self.ui.add_rom("GBA", "readme.txt")
        self.assertEqual(sorted(self.tasks()), [("", "Alpha.gba"), ("", "Gamma.gba"), ("Hacks", "Delta.gba")])
        with mock.patch.object(self.scraper, "_get_supported_extensions", return_value=[]):
            self.assertEqual(self.tasks(), [])
        self.source.supports.return_value = False
        self.assertEqual(self.tasks(), [])

    def test_extensions(self):
        self.assertEqual(self.scraper._get_supported_extensions("GBA"), {".gba", ".zip"})
        with mock.patch.object(self.scraper.game_system_utils, "get_game_system_by_name", return_value=None):
            self.assertEqual(self.scraper._get_supported_extensions("GBA"), [])

    def test_a_run(self):
        self.replace("check_wifi", lambda: True)
        self.replace("_cancel_pressed", lambda: False)
        self.replace("download_boxart", lambda system, name, image, rom: {"Alpha": True, "Beta": False}[name] if name in ("Alpha", "Beta") else 1 / 0)
        self.scraper.scrape_boxart(max_workers=1)
        self.patch_boxart_list.assert_called_once_with([str(self.ui.roms / "GBA" / "Imgs" / "Alpha.png")])
        self.assertIn("Scraping complete!", self.ui.texts())
        self.assertIn("Scraping box art... (4/4). Found 1 so far.", self.ui.seen_texts())

    def test_no_run_without_wifi(self):
        self.replace("check_wifi", lambda: False)
        run = self.replace("run_scraper_tasks", mock.Mock())
        self.scraper.scrape_boxart()
        self.scraper.download_boxart_batch("GBA", [])
        run.assert_not_called()

    def test_stopping_a_run(self):
        self.replace("_cancel_pressed", lambda: True)
        # A download takes a moment, so that B is seen before the last of them.
        self.replace("download_boxart", lambda *args: not threading.Event().wait(0.01))
        self.scraper.run_scraper_tasks(1, [("GBA", str(self.ui.roms / "GBA" / "Imgs"), "", f"{n}.gba", "") for n in range(200)])
        self.assertIn("Scraping stopped.", self.ui.texts())
        self.assertLess(len(self.patch_boxart_list.call_args.args[0]), 200)
        self.scraper.cancelled = True
        self.assertIsNone(self.scraper.process_rom("GBA", "", "", "a.gba"))

    def test_b_stops_it(self):
        for pressed, expected in (("b", True), ("a", False)):
            self.ui.press(pressed)
            self.assertEqual(BoxArtScraper._cancel_pressed(), expected)

    def test_art_is_saved_where_the_menu_looks_for_it(self):
        """The menu strips every known extension: Celeste.p8.png shows Imgs/Celeste.png."""
        self.ui.add_system("PICO8", label="PICO-8", extlist="p8|png|splore")
        rom = self.ui.add_rom("PICO8", "Celeste.p8.png")
        self.replace("download_boxart", lambda *args: True)
        saved = self.scraper.process_rom(*self.scraper.get_scrape_tasks_for_system("PICO8")[0])
        system = self.ui.device.get_game_system_utils().get_game_system_by_name("PICO8")
        self.assertEqual(saved, RomSelectOptions.get_builder().get_default_image_path(system, str(rom)))

    def test_a_batch_with_nothing_to_do(self):
        self.replace("check_wifi", lambda: True)
        self.scraper.download_boxart_batch("GBA", [])
        self.assertIn("No roms are missing boxart for GBA.", self.ui.seen_texts())
        self.source.supports.return_value = False
        self.scraper.download_boxart_batch("GBA", [("a", "b")])
        self.assertTrue(any("Remote system name not found" in text for text in self.ui.seen_texts()))
        self.patch_boxart_list.assert_not_called()

    def test_the_list_of_art_for_a_system(self):
        self.source.image_names.return_value = None
        self.assertIsNone(self.scraper.get_image_list_for_system("GBA"))
        self.assertIn("Image list file not found for GBA.", self.ui.seen_texts())
        self.source.image_names.return_value = ["a.png"]
        self.assertEqual(self.scraper.get_image_list_for_system("GBA"), ["a.png"])

    def test_what_a_source_has_to_say_is_shown(self):
        self.replace("check_wifi", lambda: True)
        self.source.download.return_value = False
        self.source.take_notices.side_effect = [["Source stopped"], []]
        self.scraper.download_boxart_batch("GBA", [("a", "/a.png", "/a.gba"), ("b", "/b.png", "/b.gba")])
        self.source.start.assert_called_once_with()
        self.assertIn("Source stopped", self.ui.seen_texts())
        # One game is not worth checking the source's account for.
        self.source.take_notices.side_effect = None
        self.scraper.download_boxart_batch("GBA", [("a", "/a.png", "/a.gba")])
        self.source.start.assert_called_once_with()

    def test_choosing_art_by_name(self):
        self.scraper.download_remote_image_for_system("GBA", "a.png", "/x/a.png")
        self.source.download_named.assert_called_once_with("GBA", "a.png", "/x/a.png")

    def test_a_download_replaces_the_art_only_when_it_is_whole(self):
        target = self.ui.root / "art.png"
        target.write_bytes(b"old")

        def get(answer, accept=None):
            with mock.patch("urllib.request.urlopen", **answer):
                return ImageDownloader().download("http://x", str(target), lambda: self.scraper.cancelled, accept)
        with self.assertLogs("pyui-tests", "ERROR"):
            self.assertFalse(get({"side_effect": OSError("down")}))
        self.assertFalse(get({"return_value": io.BytesIO(b"new")}, accept=lambda path: False))
        self.scraper.cancelled = True
        self.assertFalse(get({"return_value": io.BytesIO(b"new")}))
        self.scraper.cancelled = False
        self.assertEqual(target.read_bytes(), b"old")
        self.assertTrue(get({"return_value": io.BytesIO(b"new" * 9000)}))
        self.assertEqual(target.read_bytes(), b"new" * 9000)
        self.assertFalse((self.ui.root / "art.png.part").exists())

    def test_the_library_is_scanned_once(self):
        state = {name: getattr(BoxArtLibrary, name) for name in ("_images", "_order", "_position", "_scan_started", "_scan_complete")}
        self.addCleanup(lambda: [setattr(BoxArtLibrary, name, value) for name, value in state.items()])
        BoxArtLibrary._scan_started = False
        with mock.patch("utils.scrapers.boxart_library.threading.Thread") as thread:
            BoxArtLibrary.ensure_scanned()
            BoxArtLibrary.ensure_scanned()
        thread.assert_called_once()

    def test_optimizing_is_stopped_with_b(self):
        with mock.patch.object(BoxArtResizer, "process_rom_folders") as process:
            BoxArtResizer.patch_boxart()
        process.assert_called_once_with()
        with mock.patch.object(BoxArtResizer, "_monitoring", True), mock.patch.object(BoxArtResizer, "_aborted", False):
            self.ui.press("a", "b")
            BoxArtResizer.monitor_for_input()
            self.assertTrue(BoxArtResizer._aborted)


class ManualByHashTest(unittest.TestCase):
    def test_a_game_known_by_its_hash(self):
        client = object.__new__(ScreenScraper)
        with mock.patch.object(ScreenScraper, "_game_by_hash", return_value={"id": "7"}):
            self.assertEqual(str(client.manual_game_by_hash(1, "a.gb").id), "7")
        with mock.patch.object(ScreenScraper, "_game_by_hash", return_value=None):
            self.assertIsNone(client.manual_game_by_hash(1, "a.gb"))

    def test_a_title_search(self):
        scraper = object.__new__(ManualScraper)
        with mock.patch.object(ManualScraper, "client", mock.Mock()), mock.patch.object(ManualScraper, "prepare_manual_search", return_value=9):
            self.assertIs(scraper.get_manual_game_candidates("system", "a.gb", "a", ["1"]), scraper.client.manual_game_candidates.return_value)
            scraper.client.manual_game_candidates.assert_called_once_with(9, "a", exclude_game_ids=["1"])
            scraper.client.manual_game_candidates.side_effect = ScreenScraperError("no")
            with mock.patch.object(ManualScraper, "_search_failed", side_effect=ManualSearchAborted), self.assertRaises(ManualSearchAborted):
                scraper.get_manual_game_candidates("system", "a.gb", "a")


class FfmpegImageUtilsTest(unittest.TestCase):
    """What ffmpeg is asked to do. It writes the last argument, as the real one does."""

    def setUp(self):
        self.folder = TestSupport.temp_dir(self)
        self.source = str(self.folder / "in.png")
        self.target = str(self.folder / "out.png")
        Path(self.source).write_bytes(b"in")
        self.utils = FfmpegImageUtils()
        self.commands = []
        self.size, self.fails = "800x600", False
        patcher = mock.patch("utils.ffmpeg_image_utils.subprocess.run", self.run_ffmpeg)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_ffmpeg(self, command, check=False, **kwargs):
        self.commands.append(command)
        if command[-1] == "-" or command[-2] == "-i":  # asked about an image
            source = command[command.index("-i") + 1]
            text = f"Input #0, png_pipe, from '{source}':\n  Stream #0:0: Video: png, rgba(pc), {self.size}, 25 fps\n"
            return SimpleNamespace(returncode=0, stdout="", stderr=text)
        Path(command[-1]).write_bytes(b"half" if self.fails else b"done")
        if self.fails:
            raise subprocess.CalledProcessError(1, command)

    def scale(self):
        return next(command[command.index("-vf") + 1] for command in self.commands if "-vf" in command)

    def left(self):
        return sorted(path.name for path in self.folder.iterdir())

    def test_conversions(self):
        self.utils.convert_from_jpg_to_png("a.jpg", self.target)
        self.utils.convert_from_jpg_to_qoi("a.jpg", self.target)
        for command in self.commands:
            self.assertEqual(command, ["ffmpeg", "-y", "-i", "a.jpg", self.target])
        self.fails = True
        with self.assertLogs("pyui-tests", "ERROR"):
            self.utils.convert_from_jpg_to_png("a.jpg", self.target)

    def test_a_png_to_qoi(self):
        self.assertIsNone(self.utils.convert_from_png_to_qoi("a.QOI"))
        self.assertEqual(self.utils.convert_from_png_to_qoi(self.source), str(self.folder / "in.qoi"))
        with self.assertLogs("pyui-tests", "WARNING"):
            self.assertEqual(self.utils.convert_from_png_to_qoi("a.jpg", self.target), self.target)

    def test_a_plain_colour(self):
        self.utils.create_solid_color_image(self.target, 255, 0, 16, 4, 2)
        self.assertIn("color=c=0xff0010:s=4x2,format=rgba", self.commands[0])
        self.fails = True
        with self.assertLogs("pyui-tests", "ERROR"):
            self.utils.create_solid_color_image(self.target, 0, 0, 0, 1, 1)

    def test_an_images_size(self):
        self.assertEqual(self.utils.get_image_dimensions(self.source), (800, 600))
        self.assertEqual(self.utils.get_image_dimensions_ffmpeg(self.source), (800, 600))
        self.size = "?"
        self.assertEqual(self.utils.get_image_dimensions(self.source), (0, 0))
        self.assertEqual(self.utils.get_image_dimensions_ffmpeg(self.source), (sys.maxsize, sys.maxsize))
        with mock.patch("utils.ffmpeg_image_utils.subprocess.run", side_effect=OSError("missing")), self.assertLogs("pyui-tests", "ERROR"):
            self.assertEqual(self.utils.get_image_dimensions(self.source), (0, 0))
            self.assertEqual(self.utils.get_image_dimensions_ffmpeg(self.source), (sys.maxsize, sys.maxsize))

    def test_a_size_in_the_path_is_not_the_images(self):
        """ffmpeg prints the path before the size, and theme folders are named by size."""
        path = "/Themes/X/skin_1024x768/a.png"
        self.assertEqual(self.utils.get_image_dimensions(path), (800, 600))
        self.assertEqual(self.utils.get_image_dimensions_ffmpeg(path), (800, 600))

    def test_shrinking(self):
        self.assertFalse(self.utils.shrink_image_if_needed(self.source, self.target, 800, 600))
        self.assertEqual(self.left(), ["in.png"])
        self.assertTrue(self.utils.shrink_image_if_needed(self.source, self.target, 400, 600))
        self.assertIn("force_original_aspect_ratio=decrease", self.scale())
        self.assertEqual(self.left(), ["in.png", "out.png"])
        self.fails = True
        with self.assertLogs("pyui-tests", "ERROR"):
            self.utils.shrink_image_if_needed(self.source, self.target, 400, 600)
        self.assertEqual((self.left(), Path(self.target).read_bytes()), (["in.png", "out.png"], b"done"))

    def test_resizing(self):
        for size, bounds, options, expected in (
                ("800x600", (400, 400), {}, "scale=400:300"), ("80x60", (400, 400), {}, "scale=400:300"),
                ("800x600", (400, 400), {"preserve_aspect_ratio": False}, "scale=400:400"),
                ("800x600", (400, 400), {"target_alpha_channel": 0.5}, "scale=400:300,format=rgba,colorchannelmixer=aa=0.5")):
            self.size = size
            self.commands.clear()
            self.utils.resize_image(self.source, self.target, *bounds, **options)
            self.assertEqual(self.scale(), expected)
            self.assertEqual(self.left(), ["in.png", "out.png"])

    def test_a_long_thin_image_keeps_a_pixel(self):
        """ffmpeg reads a size of 0 as "the source's", so the image would not shrink at all."""
        self.size = "1000x2"
        self.utils.resize_image(self.source, self.target, 100, 100)
        self.assertEqual(self.scale(), "scale=100:1")

    def test_a_leftover_temporary_file_does_not_stop_a_resize(self):
        """Without -y, ffmpeg asks before it writes over a file, or fails."""
        for options in ({}, {"target_alpha_channel": 0.5}):
            with self.subTest(options=options):
                self.commands.clear()
                self.utils.resize_image(self.source, self.target, 400, 400, **options)
                self.assertIn("-y", self.commands[-1])

    def test_an_image_of_the_right_size_is_copied(self):
        self.utils.resize_image(self.source, self.target, 800, 600)
        self.assertEqual(Path(self.target).read_bytes(), b"in")
        self.utils.resize_image(self.source, self.source, 800, 600)
        self.assertEqual(Path(self.source).read_bytes(), b"in")

    def test_a_failed_resize_leaves_nothing(self):
        self.size = "?"
        with self.assertLogs("pyui-tests", "WARNING"):
            self.utils.resize_image(self.source, self.target, 1, 1)
        self.size, self.fails = "800x600", True
        with self.assertLogs("pyui-tests", "ERROR"):
            self.utils.resize_image(self.source, self.target, 400, 400)
        with mock.patch("shutil.move", side_effect=OSError("full")), self.assertLogs("pyui-tests", "ERROR"):
            self.fails = False
            self.utils.resize_image(self.source, self.target, 400, 400)
        self.assertEqual(self.left(), ["in.png"])


class PilImageUtilsTest(unittest.TestCase):
    """The same for Pillow, which PyUI's own Python may not have: a stand-in keeps what was saved."""

    class Picture:
        def __init__(self, size, saved, mode="RGB"):
            self.size, self.saved, self.mode = size, saved, mode
            self.width, self.height = size

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def resize(self, size, method=None):
            return type(self)(size, self.saved, self.mode)

        def convert(self, mode):
            return type(self)(self.size, self.saved, mode)

        def getchannel(self, name):
            return SimpleNamespace(point=lambda change: change(255))

        def putalpha(self, alpha):
            self.mode = (self.mode, alpha)

        def save(self, path, format=None):
            self.saved.append((path, format, self.size, self.mode))

    def setUp(self):
        self.saved = []
        self.size = (800, 600)
        self.image = SimpleNamespace(LANCZOS=1, open=mock.Mock(side_effect=lambda path: self.Picture(self.size, self.saved)),
                                     new=lambda mode, size, colour: self.Picture(size, self.saved, (mode, colour)))
        sys.modules.pop("utils.pil_image_utils", None)
        with mock.patch.dict(sys.modules, {"PIL": SimpleNamespace(Image=self.image)}):
            from utils.pil_image_utils import PilImageUtils
        self.addCleanup(sys.modules.pop, "utils.pil_image_utils", None)
        self.utils = PilImageUtils()

    def test_conversions(self):
        self.utils.convert_from_jpg_to_png("a.jpg", "a.png")
        self.utils.convert_from_jpg_to_qoi("a.jpg", "a.qoi")
        self.assertIsNone(self.utils.convert_from_png_to_qoi("a.qoi"))
        self.assertEqual(self.utils.convert_from_png_to_qoi("a.png"), "a.qoi")
        with self.assertLogs("pyui-tests", "WARNING"):
            self.assertEqual(self.utils.convert_from_png_to_qoi("a.jpg", "b.qoi"), "b.qoi")
        self.assertEqual(self.saved, [("a.png", "PNG", (800, 600), "RGB"), ("a.qoi", "QOI", (800, 600), "RGB"),
                                      ("a.qoi", "QOI", (800, 600), "RGBA"), ("b.qoi", "QOI", (800, 600), "RGBA")])

    def test_sizes(self):
        self.assertEqual(self.utils.get_image_dimensions("a.png"), (800, 600))
        self.assertFalse(self.utils.shrink_image_if_needed("a", "b", 800, 600))
        self.assertTrue(self.utils.shrink_image_if_needed("a", "b", 400, 400))
        self.assertTrue(self.utils.shrink_image_if_needed("a", "b", 800, 300))
        self.utils.resize_image("a", "b", 1600, 1600)
        self.utils.resize_image("a", "b", 1600, 300)
        self.assertEqual([size for _, _, size, _ in self.saved], [(400, 300), (400, 300), (1600, 1200), (400, 300)])
        self.image.open.side_effect = OSError("bad")
        with self.assertLogs("pyui-tests", "WARNING"):
            self.assertEqual(self.utils.get_image_dimensions("a.png"), (0, 0))

    def test_a_plain_colour(self):
        self.utils.create_solid_color_image("a.png", 1, 2, 3, 4, 5)
        self.assertEqual(self.saved, [("a.png", None, (4, 5), ("RGBA", (1, 2, 3, 255)))])
        with mock.patch.object(self.Picture, "save", side_effect=OSError("full")), self.assertLogs("pyui-tests", "ERROR"):
            self.utils.create_solid_color_image("a.png", 1, 2, 3, 4, 5)

    def test_resizing_takes_what_theme_patching_passes(self):
        """ImageUtils declares both options, and DefaultThemePatcher uses them."""
        self.utils.resize_image("a", "b", 400, 400, preserve_aspect_ratio=False, target_alpha_channel=0.5)
        self.assertEqual(self.saved[0][2:], ((400, 400), ("RGBA", 127)))

if __name__ == "__main__":
    unittest.main()
