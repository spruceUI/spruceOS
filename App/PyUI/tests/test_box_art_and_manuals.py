"""Matching ROM names to titles, and fetching box art and manuals from ScreenScraper and libretro."""
import io
import json
import os
import ssl
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())  # screenscraper reads the config when imported

from utils.progress_renderer import LoadingScreen, ProgressStyle
from controller.controller_inputs import ControllerInput
from games.utils.box_art_resizer import BoxArtResizer
from menus.games import game_select_menu_popup
from utils.scrapers import box_art_scraper, manual_scraper, screenscraper
from utils.scrapers.box_art_scraper import BoxArtScraper
from utils.scrapers.boxart_library import BoxArtLibrary
from utils.scrapers.manual_scraper import ManualScraper, ManualSearchAborted
from utils.scrapers.name_matcher import GameNameMatcher
from utils.scrapers.screenscraper import ScreenScraper, ScreenScraperError, ScreenScraperGame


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

    def test_start_needs_both_logins_and_a_user_record(self):
        self.answer({"response": {}})
        with self.assertRaises(ScreenScraperError):
            self.client.start()
        self.client.password = ""
        with self.assertRaises(ScreenScraperError):
            self.client.start()
        self.assertEqual(self.urlopen.call_count, 1)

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

    def test_a_search_needs_wifi_an_account_and_a_known_system(self):
        self.assertIsNotNone(self.scraper.prepare_manual_search(self.system))
        self.client.start.assert_called_once()
        self.device.is_wifi_enabled.return_value = False
        with self.assertRaises(ManualSearchAborted):
            self.scraper.prepare_manual_search(self.system)
        self.device.is_wifi_enabled.return_value = True
        with self.assertRaises(ManualSearchAborted):
            self.scraper.prepare_manual_search(SimpleNamespace(system_name="NOT_A_SYSTEM"))
        self.client.signed_in.return_value = False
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
        self.scraper.__dict__.update(
            roms_dir=str(self.roms), db_dir=str(folder), preferred_region="USA", name_matcher=GameNameMatcher("USA"), _cache={},
            _arcade_xml_cache=None, _folder_to_system=None, cancelled=False, _stop_reported=False,
            game_system_utils=mock.Mock(), screenscraper=mock.Mock(**{"ready.return_value": False}))
        self.db = folder
        self.image = str(folder / "a.png")
        self.device = TestSupport.use_device(self, mock.Mock(**{
            "get_game_images_folder_name.return_value": "Imgs", "get_boxart_large_resize_dimensions.return_value": (640, 480)}))

    def add_list(self, system, *names):
        (self.db / f"{system}_games.txt").write_text("\n".join(names), encoding="utf-8")

    def test_a_batch_skips_games_with_nowhere_to_save(self):
        self.scraper.__dict__.update(check_wifi=lambda: True, get_ra_alias=lambda system: "alias", download_boxart=mock.Mock(),
                                     **{name: mock.Mock() for name in ("start_screenscraper", "report_screenscraper_stop",
                                                                       "log_and_display_message", "_emit_boxart_scrape_progress")})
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

    def test_match_keeps_the_images_real_name(self):
        self.add_list("GB", "Tetris (World).png", "Zelda.png")
        self.assertEqual(self.scraper.find_image_name("GB", "tetris (Japan)"), "Tetris (World).png")
        self.assertIsNone(self.scraper.find_image_name("GB", "Pokemon Red"))
        self.assertIsNone(self.scraper.find_image_name("NES", "Tetris"))

    def test_arcade_names_come_from_the_mame_list(self):
        self.add_list("ARCADE", "Street Fighter II.png")
        self.assertIsNone(self.scraper.find_image_name("CPS1", "sf2"))
        self.scraper._arcade_xml_cache = None
        (self.db / "mame_names.xml").write_text(
            "<l><game><path>./sf2.zip</path><name>Street Fighter II</name></game><game><path>./x.zip</path></game></l>")
        self.assertEqual(self.scraper.find_image_name("CPS1", "sf2"), "Street Fighter II.png")
        self.assertIsNone(self.scraper.find_image_name("CPS1", "Street Fighter II"))

    def test_disc_arcade_games_may_match_by_title(self):
        self.add_list("NAOMI", "Crazy Taxi.png")
        self.assertEqual(self.scraper.find_image_name("NAOMI", "Crazy Taxi"), "Crazy Taxi.png")

    def test_libretro_falls_back_to_a_related_system(self):
        self.add_list("GBC", "Tetris DX.png")
        self.add_list("GB", "Alleyway.png")
        with mock.patch.object(self.scraper, "download_remote_image", return_value=True) as download:
            self.assertTrue(self.scraper.download_boxart("GB", "Tetris DX", self.image))
            download.assert_called_once_with("Nintendo - Game Boy Color", "Tetris DX.png", self.image)
            self.assertFalse(self.scraper.download_boxart("GB", "Unknown Game", self.image))
            self.assertFalse(self.scraper.download_boxart("NOT_A_SYSTEM", "Tetris DX", self.image))
            self.scraper.cancelled = True
            self.assertFalse(self.scraper.download_boxart("GB", "Tetris DX", self.image))

    def test_the_mirror_is_tried_when_libretro_fails(self):
        with mock.patch.object(self.scraper, "_download_file", side_effect=[False, True]) as download:
            self.assertTrue(self.scraper.download_remote_image("Nintendo - Game Boy", "A & B.png", self.image))
        first, second = (c.args[0] for c in download.call_args_list)
        self.assertEqual(first, "http://thumbnails.libretro.com/Nintendo%20-%20Game%20Boy/Named_Boxarts/A%20%26%20B.png")
        self.assertIn("/libretro-thumbnails/Nintendo_-_Game_Boy/master/Named_Boxarts/A%20%26%20B.png", second)

    def test_screenscraper_errors_stop_it_for_the_run(self):
        self.scraper.screenscraper.ready.return_value = True
        self.scraper.screenscraper.box_art_url.side_effect = ScreenScraperError("quota")
        self.assertFalse(self.scraper._download_from_screenscraper("GB", "a", "/r/a.gb", self.image))
        self.scraper.screenscraper.stop.assert_called_once_with("quota")

    def test_only_a_png_or_a_jpeg_is_an_image(self):
        path = self.db / "x"
        for head, expected in ((b"\x89PNG\r\n", True), (b"\xff\xd8\xff\xe0", True), (b"NOMEDIA", False), (b"", False)):
            path.write_bytes(head)
            self.assertIs(self.scraper._is_image(str(path)), expected)
        self.assertFalse(self.scraper._is_image(str(self.db / "gone")))

    def test_an_alternative_folder_name_is_mapped_to_its_system(self):
        self.scraper.game_system_utils.get_active_systems.return_value = [
            SimpleNamespace(system_name="GB", folder_paths=["/r/GB", "/r/Game Boy"])]
        self.assertEqual(self.scraper._resolve_canonical_system_name("Game Boy"), "GB")
        self.assertEqual(self.scraper._resolve_canonical_system_name("Other"), "Other")

    def test_every_related_system_has_a_libretro_name(self):
        for system, others in BoxArtScraper.CROSS_SYSTEM_FALLBACKS.items():
            for name in (system, *others):
                self.assertTrue(self.scraper.get_ra_alias(name), name)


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



class OptimizeArtProgressTest(unittest.TestCase):
    def test_progress_is_themed_only_when_the_theme_asks(self):
        with mock.patch.multiple(BoxArtResizer, scan_count=4, patched_count=1, total_count=2, create=True):
            style, lines = BoxArtResizer.optimize_art_update("/x/a.png", themed=False)
            self.assertEqual((style, lines[0]), (ProgressStyle.LEGACY, "Optimizing boxart a.png"))
            style, reading = BoxArtResizer.optimize_art_update("/x/a.png", themed=True)
            self.assertEqual((style, reading.percent, reading.loading_screen), (ProgressStyle.THEMED, 50, LoadingScreen.OPTIMIZE_ART))


if __name__ == "__main__":
    unittest.main()
