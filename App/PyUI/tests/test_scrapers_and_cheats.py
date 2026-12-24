"""Region choice, ScreenScraper helpers, box art progress messages and the cheat downloader."""
import os
import unittest
import zipfile
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())  # screenscraper reads the config when imported

from utils import cheat_downloader
from utils.cheat_downloader import CheatDownloader
from utils.progress_renderer import ProgressReading, ProgressStyle
from utils.scrapers import box_art_scraper, manual_scraper, screenscraper, ss_regions, ss_systems
from utils.scrapers.screenscraper import RomHasher, ScreenScraperError


class RegionTest(unittest.TestCase):
    def test_key_for_spruce(self):
        cases = {"USA": "us", "EUROPE": "eu", "eu": "eu", "JAPAN": "jp", "jpn": "jp", "WORLD": "wor",
                 "wor": "wor", "Brazil": "us", None: "us", 5: "us"}
        for value, key in cases.items():
            with self.subTest(value=value):
                self.assertEqual(ss_regions.SsRegions().key_for_spruce(value), key)

    def test_regions_in_name(self):
        self.assertEqual(ss_regions.SsRegions().regions_in_name("Game (USA, Europe) (Rev 1) (Japan)"), ["us", "eu", "jp"])
        self.assertEqual(ss_regions.SsRegions().regions_in_name("Game (New Zealand, usa, USA)"), ["nz", "us"])
        self.assertEqual(ss_regions.SsRegions().regions_in_name("Game"), [])

    def test_priorities_put_the_name_first_then_spruce_then_the_rest(self):
        order = ss_regions.SsRegions().priorities("Game (Japan)", "EUROPE")
        self.assertEqual(order[:4], ["jp", "eu", "wor", "uk"])
        self.assertEqual(len(order), len(set(order)))
        self.assertEqual(set(ss_regions.SsRegions.DEFAULT) - set(order), set())

    def test_tables(self):
        self.assertEqual(set(ss_regions.SsRegions.FIRST), {"us", "eu", "jp", "wor"})
        self.assertEqual(ss_regions.SsRegions.NAME_REGIONS["united kingdom"], "uk")


class ScreenScraperHelpersTest(unittest.TestCase):
    def test_error_kinds(self):
        kinds = (screenscraper.ScreenScraperError.LOGIN, screenscraper.ScreenScraperError.QUOTA, screenscraper.ScreenScraperError.CLOSED, screenscraper.ScreenScraperError.NETWORK, screenscraper.ScreenScraperError.CLOCK)
        self.assertEqual(kinds, ("login", "quota", "closed", "network", "clock"))
        error = ScreenScraperError(screenscraper.ScreenScraperError.QUOTA, "HTTP 430")
        self.assertEqual((error.kind, str(error)), ("quota", "quota: HTTP 430"))
        self.assertEqual(str(ScreenScraperError(screenscraper.ScreenScraperError.LOGIN)), "login")

    def test_settings(self):
        self.assertEqual(screenscraper.ScreenScraper.API, "https://api.screenscraper.fr/api2/")
        self.assertEqual(screenscraper.ScreenScraper.HASH_LIMIT, 64 * 1024 * 1024)
        self.assertEqual(os.path.basename(screenscraper.ScreenScraper.DEV_FILE), "ss.bin")
        self.assertTrue(screenscraper.ScreenScraper.SOFTNAME)

    def test_developer_login_round_trips(self):
        if not screenscraper.ScreenScraper.DEV_KEY:
            self.skipTest("ssDevKey is not set in py-ui-config.json")
        path = TestSupport.temp_dir(self) / "ss.bin"
        credentials = {"devid": "someone", "devpassword": "secret"}
        path.write_bytes(screenscraper.ScreenScraper._encode_dev(credentials))
        self.assertNotIn(b"secret", path.read_bytes())
        self.assertEqual(screenscraper.ScreenScraper._load_dev(str(path)), credentials)

    def test_load_dev_without_a_readable_file(self):
        folder = TestSupport.temp_dir(self)
        self.assertEqual(screenscraper.ScreenScraper._load_dev(str(folder / "missing.bin")), {})
        (folder / "junk.bin").write_bytes(b"!!not base64!!")
        self.assertEqual(screenscraper.ScreenScraper._load_dev(str(folder / "junk.bin")), {})

    def test_hash_of_a_plain_rom_is_its_crc(self):
        path = TestSupport.temp_dir(self) / "game.gb"
        path.write_bytes(b"abc" * 10)
        self.assertEqual(RomHasher().hash(str(path)), ("crc", "48B1FC81", 30, "game.gb"))

    def test_hash_of_a_one_file_zip_is_the_member_crc(self):
        folder = TestSupport.temp_dir(self)
        with zipfile.ZipFile(folder / "game.zip", "w") as z:
            z.writestr("inner.gb", b"abc" * 10)
        self.assertEqual(RomHasher().hash(str(folder / "game.zip")), ("crc", "48B1FC81", 30, "inner.gb"))

    def test_hash_of_a_missing_file(self):
        self.assertIsNone(RomHasher().hash(str(TestSupport.temp_dir(self) / "none.gb")))

    def test_chd_hash_is_read_from_chdman(self):
        output = "File Version: 5\nLogical size: 1,024 bytes\nData SHA1: " + "ab" * 20 + "\n"
        with mock.patch("subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=output)):
            self.assertEqual(RomHasher().hash("game.chd"), ("sha1", "AB" * 20, 1024, "game.chd"))
        with mock.patch("subprocess.run", side_effect=OSError()):
            self.assertIsNone(RomHasher().hash("game.chd"))

    def test_system_ids(self):
        self.assertIsInstance(ss_systems.SsSystems.SYSTEM_IDS, dict)
        self.assertGreater(len(ss_systems.SsSystems.SYSTEM_IDS), 10)
        self.assertTrue(all(isinstance(v, int) for v in ss_systems.SsSystems.SYSTEM_IDS.values()))

    def test_manual_scraper_start_failure_messages(self):
        messages = manual_scraper.ManualScraper.START_FAILED_MESSAGES
        self.assertEqual(set(messages), {"login", "quota", "closed", "network", "clock"})
        self.assertTrue(all(len(v) == 2 for v in messages.values()))
        self.assertGreater(manual_scraper.ManualScraper.MAX_MANUAL_BYTES, 0)
        self.assertGreater(manual_scraper.ManualScraper.DOWNLOAD_TIMEOUT_S, 0)


class BoxArtProgressTest(unittest.TestCase):
    def setUp(self):
        # The messages need no device: skip the constructor, which reads the device's folders.
        self.scraper = object.__new__(box_art_scraper.BoxArtScraper)

    def test_legacy_messages(self):
        self.assertEqual(self.scraper.build_boxart_scrape_legacy_message(2, 5), "Scraping box art... (2/5)")
        self.assertEqual(self.scraper.build_boxart_scrape_legacy_message(2, 5, 1),
                         "Scraping box art... (2/5). Found 1 so far.")

    def test_count_line(self):
        self.assertEqual(self.scraper.build_boxart_scrape_count_line(2, 5), "2 / 5 checked")
        self.assertEqual(self.scraper.build_boxart_scrape_count_line(2, 5, 1), "2 / 5 checked \u00b7 1 found")

    def test_themed_reading_has_a_real_percent(self):
        reading = self.scraper.build_boxart_scrape_reading(1, 4, 0)
        self.assertIsInstance(reading, ProgressReading)
        self.assertEqual(reading.percent, 25)
        self.assertEqual(reading.bottom_lines, ("1 / 4 checked \u00b7 0 found",))

    def test_update_falls_back_to_legacy_text(self):
        self.assertEqual(self.scraper.boxart_scrape_update(1, 4, False)[0], ProgressStyle.LEGACY)
        self.assertEqual(self.scraper.boxart_scrape_update(1, 4, True)[0], ProgressStyle.THEMED)
        kind, payload = self.scraper.boxart_scrape_update(1, 0, True)
        self.assertEqual((kind, payload), (ProgressStyle.LEGACY, "Scraping box art... (1/0)"))


class CheatMatchingTest(unittest.TestCase):
    def test_title_key(self):
        self.assertEqual(cheat_downloader.CheatDownloader.title_key("The Legend of Zelda II (USA) [!]"),
                         cheat_downloader.CheatDownloader.title_key("Legend of Zelda 2, The"))
        self.assertEqual(cheat_downloader.CheatDownloader.title_key("Solar Striker"), cheat_downloader.CheatDownloader.title_key("SolarStriker"))
        self.assertEqual(cheat_downloader.CheatDownloader.title_key("Tom & Jerry"), "tomjerry")
        self.assertEqual(cheat_downloader.CheatDownloader.title_key("(Beta)"), "")

    def test_match_prefers_the_region_and_avoids_pre_release(self):
        index = cheat_downloader.CheatDownloader.cheat_index(["Tetris (Japan)", "Tetris (USA)", "Tetris (Beta) (USA)",
                                              "Tetris (Europe)"])
        self.assertEqual(cheat_downloader.CheatDownloader.match_cheat("Tetris", index, "USA"), "Tetris (USA)")
        self.assertEqual(cheat_downloader.CheatDownloader.match_cheat("Tetris (Japan)", index, "USA"), "Tetris (Japan)")
        self.assertEqual(cheat_downloader.CheatDownloader.match_cheat("Tetris", index, "EUROPE"), "Tetris (Europe)")

    def test_pre_release_only_when_nothing_else(self):
        index = cheat_downloader.CheatDownloader.cheat_index(["Game (Proto)"])
        self.assertEqual(cheat_downloader.CheatDownloader.match_cheat("Game (USA)", index, "USA"), "Game (Proto)")

    def test_subtitle_match_only_when_unambiguous(self):
        index = cheat_downloader.CheatDownloader.cheat_index(["Kwirk - He's A-maze-ing! (USA)"])
        self.assertEqual(cheat_downloader.CheatDownloader.match_cheat("Kwirk (USA)", index, "USA"), "Kwirk - He's A-maze-ing! (USA)")
        index = cheat_downloader.CheatDownloader.cheat_index(["Mega - One (USA)", "Mega - Two (USA)"])
        self.assertIsNone(cheat_downloader.CheatDownloader.match_cheat("Mega (USA)", index, "USA"))

    def test_no_match(self):
        index = cheat_downloader.CheatDownloader.cheat_index(["Tetris (USA)"])
        self.assertIsNone(cheat_downloader.CheatDownloader.match_cheat("Pong", index, "USA"))
        self.assertIsNone(cheat_downloader.CheatDownloader.match_cheat("(USA)", index, "USA"))

    def test_region_words(self):
        self.assertEqual(cheat_downloader.CheatDownloader._REGION_WORDS["us"], "usa")
        self.assertEqual(cheat_downloader.CheatDownloader._REGION_WORDS["uk"], "uk")
        self.assertEqual(cheat_downloader.CheatDownloader._REGION_WORDS["nz"], "new zealand")
        self.assertEqual(set(cheat_downloader.CheatDownloader._REGION_WORDS), set(ss_regions.SsRegions.NAME_REGIONS.values()))

    def test_tables(self):
        self.assertTrue(cheat_downloader.CheatDownloader.CHEATS_URL.endswith("/cheats.zip"))
        self.assertEqual(cheat_downloader.CheatDownloader.CHEAT_FOLDERS["NDSI"], "Nintendo - Nintendo DS")
        self.assertTrue(cheat_downloader.CheatDownloader.NOT_CHEATS.search("Game (Rumble).cht"))

    def test_progress_messages(self):
        mb = 1024 * 1024
        self.assertEqual(cheat_downloader.CheatDownloader.build_cheats_download_legacy_message(3, 0), "Downloading cheats... 3 / ? MB")
        self.assertEqual(cheat_downloader.CheatDownloader.build_cheats_download_legacy_message(3, 10 * mb), "Downloading cheats... 3 / 10 MB")
        self.assertEqual(cheat_downloader.CheatDownloader.build_cheats_download_bottom_text(1, 2 * mb), "1 / 2 MB")
        self.assertEqual(cheat_downloader.CheatDownloader.build_cheats_download_reading(mb, 4 * mb).percent, 25)
        self.assertEqual(cheat_downloader.CheatDownloader.cheats_download_update(mb, 0, True)[0], ProgressStyle.LEGACY)
        self.assertEqual(cheat_downloader.CheatDownloader.cheats_download_update(mb, 2 * mb, True)[0], ProgressStyle.THEMED)


class CheatDownloaderRunTest(unittest.TestCase):
    """CheatDownloader.run() end to end, with a cached cheats.zip and no network."""

    def setUp(self):
        TestSupport.use_pyui_config(self, {"longTaskCmd": ""})
        folder = TestSupport.temp_dir(self)
        self.cheats_dir = folder / "cheats"
        self.zip_path = folder / "Saves" / "cheats.zip"
        self.roms = folder / "Roms" / "GB"
        self.roms.mkdir(parents=True)
        for name in ("Tetris (USA).gb", "Pong (USA).gb", "Kept (USA).gb", ".hidden.gb", "notes.txt"):
            (self.roms / name).write_bytes(b"x")
        self.zip_path.parent.mkdir(parents=True)
        with zipfile.ZipFile(self.zip_path, "w") as z:
            z.writestr("Nintendo - Game Boy/Tetris (USA).cht", b"tetris cheats")
            z.writestr("Nintendo - Game Boy/Tetris (USA) (Rumble).cht", b"rumble")
            z.writestr("Nintendo - Game Boy/Kept (USA).cht", b"new")
        (self.cheats_dir / "Nintendo - Game Boy").mkdir(parents=True)
        (self.cheats_dir / "Nintendo - Game Boy" / "Kept (USA).cht").write_bytes(b"mine")

        system = SimpleNamespace(system_name="GB", display_name="Game Boy", folder_paths=[str(self.roms)],
                                 game_system_config=SimpleNamespace(get_extlist=lambda: [".GB"]))
        device = mock.Mock()
        device.is_wifi_enabled.return_value = False
        device.get_game_images_folder_name.return_value = "Imgs"
        device.get_system_config.return_value.get_preferred_region.return_value = "USA"
        device.get_game_system_utils.return_value.get_active_systems.return_value = [system]
        TestSupport.use_device(self, device)
        self.messages = []
        for target, value in (("utils.cheat_downloader.Display.display_message", lambda text, ms=0: self.messages.append(text)),
                              ("controller.controller.Controller.hold_screensaver", lambda hold: None)):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        scraper = mock.Mock()
        scraper.get_ra_alias.side_effect = lambda name: "Nintendo - Game Boy" if name == "GB" else None
        patcher = mock.patch("utils.cheat_downloader.BoxArtScraper", return_value=scraper)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(CheatDownloader, "_cancel_pressed", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.use_folders()

    def use_folders(self):
        TestSupport.use_pyui_config(self, {"cheatsDir": str(self.cheats_dir), "cheatsZipPath": str(self.zip_path)})

    def test_does_nothing_without_the_folders_configured(self):
        TestSupport.use_pyui_config(self, {"cheatsDir": None, "cheatsZipPath": None})
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            CheatDownloader().run()
        self.assertEqual(self.messages[-1], "Cheat downloads are not available.")

    def test_writes_matches_and_keeps_existing_cheats(self):
        CheatDownloader().run()
        folder = self.cheats_dir / "Nintendo - Game Boy"
        self.assertEqual((folder / "Tetris (USA).cht").read_bytes(), b"tetris cheats")
        self.assertEqual((folder / "Kept (USA).cht").read_bytes(), b"mine")
        self.assertFalse((folder / "Pong (USA).cht").exists())
        self.assertEqual(self.messages[-1], "Cheats added for 1 games. 1 already had cheats.")

    def test_without_a_zip_and_no_wifi(self):
        os.remove(self.zip_path)
        CheatDownloader().run()
        self.assertIn("Could not download", self.messages[-1])


if __name__ == "__main__":
    unittest.main()
