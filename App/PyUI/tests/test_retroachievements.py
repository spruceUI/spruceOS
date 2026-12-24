"""The RetroAchievements offline proxy CLI and the Cheevos game progress hand-off."""
import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

from menus.games.utils import cheevos_progress, raproxy_cli
from utils.progress_renderer import ProgressReading, ProgressStyle


class RaproxyCliTest(unittest.TestCase):
    def setUp(self):
        TestSupport.use_pyui_config(self, {"raproxyCliCmd": "raproxy"})
        saved = raproxy_cli.RaproxyCli._watched
        self.addCleanup(setattr, raproxy_cli.RaproxyCli, "_watched", saved)
        raproxy_cli.RaproxyCli._watched = None
        self.calls = []
        self.outputs = {}

        def run(args, **kwargs):
            self.calls.append(args)
            code, out = self.outputs.get(args[1], (0, ""))
            return SimpleNamespace(returncode=code, stdout=out, stderr="err")

        patcher = mock.patch.object(raproxy_cli.subprocess, "run", run)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_run_returns_stdout_or_none(self):
        self.outputs["status"] = (0, "fine\n")
        self.assertEqual(raproxy_cli.RaproxyCli().run("status"), "fine\n")
        self.assertEqual(self.calls[-1], ["raproxy", "status"])
        self.outputs["status"] = (2, "")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertIsNone(raproxy_cli.RaproxyCli().run("status"))
        TestSupport.use_pyui_config(self, {"raproxyCliCmd": ""})
        self.assertIsNone(raproxy_cli.RaproxyCli().run("status"))

    def test_run_logs_a_command_that_will_not_start(self):
        with mock.patch.object(raproxy_cli.subprocess, "run", side_effect=OSError("missing")), \
                self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.assertIsNone(raproxy_cli.RaproxyCli().run("status"))

    def test_run_json_takes_the_last_json_line(self):
        self.outputs["games"] = (0, 'log line\n{"a": 1}\nnot json\n')
        self.assertEqual(raproxy_cli.RaproxyCli().run_json("games"), {"a": 1})
        self.outputs["games"] = (0, "nothing\n")
        self.assertIsNone(raproxy_cli.RaproxyCli().run_json("games"))

    def test_enabled_needs_the_command_and_the_setting(self):
        with mock.patch.object(raproxy_cli.CfwSystemConfig, "get_selected_value", return_value="True") as selected:
            self.assertTrue(raproxy_cli.RaproxyCli().enabled())
        selected.assert_called_with("RetroAchievements Settings", "enableOfflineProxy")
        with mock.patch.object(raproxy_cli.CfwSystemConfig, "get_selected_value", return_value="False"):
            self.assertFalse(raproxy_cli.RaproxyCli().enabled())

    def test_rom_key(self):
        self.assertEqual(raproxy_cli.RaproxyCli().rom_key("/mnt/SDCARD/Roms/GB/game.gb"), "/GB/game.gb")
        self.assertEqual(raproxy_cli.RaproxyCli().rom_key("C:\\Roms\\GB\\game.gb"), "/GB/game.gb")

    def test_watched_folders_are_read_once_and_kept_in_step(self):
        folder = os.path.abspath("/roms/GB")
        self.outputs["watched-folders"] = (0, json.dumps([{"path": folder}, "junk"]))
        self.assertTrue(raproxy_cli.RaproxyCli().is_watched("/roms/GB"))
        self.assertFalse(raproxy_cli.RaproxyCli().is_watched("/roms/NES"))
        self.assertEqual(sum(1 for c in self.calls if c[1] == "watched-folders"), 1)
        self.assertTrue(raproxy_cli.RaproxyCli().unwatch_folder("/roms/GB"))
        self.assertFalse(raproxy_cli.RaproxyCli().is_watched("/roms/GB"))
        self.assertEqual(self.calls[-1], ["raproxy", "unwatch-folder", "--path", folder])

    def test_watch_folder_asks_first_when_told_to(self):
        self.outputs["watched-folders"] = (0, "[]")
        self.outputs["estimate-cache"] = (0, json.dumps({"needs_confirmation": True, "cached_now": 2,
                                                          "newly_queued": 3, "eta_minutes": 120}))
        with mock.patch("display.display.Display.display_message"), \
                mock.patch("utils.user_prompt.UserPrompt.prompt_yes_no", return_value=False) as prompt:
            self.assertFalse(raproxy_cli.RaproxyCli().watch_folder("/roms/NES", "Keep offline"))
        lines = prompt.call_args[0][1]
        self.assertEqual(lines[0], "Up to 5 games to cache.")
        self.assertEqual(lines[1], "This happens in the background over about 2 hours.")
        self.assertFalse(any(c[1] == "watch-folder" for c in self.calls))
        with mock.patch("display.display.Display.display_message"), \
                mock.patch("utils.user_prompt.UserPrompt.prompt_yes_no", return_value=True):
            self.assertTrue(raproxy_cli.RaproxyCli().watch_folder("/roms/NES", "Keep offline"))
        self.assertTrue(raproxy_cli.RaproxyCli().is_watched("/roms/NES"))

    def test_toggle_watch(self):
        self.outputs["watched-folders"] = (0, "[]")
        with mock.patch("display.display.Display.display_message"):
            raproxy_cli.RaproxyCli().toggle_watch("/roms/SNES", "t")
            self.assertTrue(raproxy_cli.RaproxyCli().is_watched("/roms/SNES"))
            raproxy_cli.RaproxyCli().toggle_watch("/roms/SNES", "t")
        self.assertFalse(raproxy_cli.RaproxyCli().is_watched("/roms/SNES"))

    def test_duration_text(self):
        self.assertEqual(raproxy_cli.RaproxyCli()._duration_text(45), "45 minutes")
        self.assertEqual(raproxy_cli.RaproxyCli()._duration_text(150), "2 hours")

    def test_progress_messages(self):
        self.assertEqual(raproxy_cli.RaproxyCli().build_raproxy_cache_legacy_message(1, 3), "Caching 1 of 3...")
        reading = raproxy_cli.RaproxyCli().build_raproxy_cache_reading(1, 4, "Zelda")
        self.assertIsInstance(reading, ProgressReading)
        self.assertEqual((reading.percent, reading.bottom_text), (25, "Zelda"))
        self.assertEqual(raproxy_cli.RaproxyCli().raproxy_cache_update(1, 4, True)[0], ProgressStyle.THEMED)
        self.assertEqual(raproxy_cli.RaproxyCli().raproxy_cache_update(1, 0, True), (ProgressStyle.LEGACY, "Caching 1 of 0..."))

    def smart_cache(self, status, lines):
        self.outputs["smart-cache-status"] = (0, json.dumps(status))
        process = mock.MagicMock()
        process.__enter__.return_value.stdout = io.StringIO("".join(lines))
        shown = []
        with mock.patch("display.display.Display.display_message", lambda text, *a, **k: shown.append(text)), \
                mock.patch.object(raproxy_cli.subprocess, "Popen", return_value=process) as popen, \
                mock.patch("utils.progress_renderer.ProgressRenderer.begin_progress_run", return_value=False):
            message = raproxy_cli.RaproxyCli().run_smart_cache("Cache")
        return message, shown, popen

    def test_smart_cache_reports_the_result(self):
        message, shown, popen = self.smart_cache({"total_candidates": 5}, [
            json.dumps({"type": "progress", "scanned": 2, "total": 5}) + "\n",
            "noise\n",
            json.dumps({"type": "result", "cached": 4, "queued": 1}) + "\n"])
        self.assertEqual(message, "Cached 4, 1 queued")
        self.assertIn("Caching 2 of 5...", shown)
        self.assertEqual(popen.call_args[0][0], ["raproxy", "run-smart-cache"])

    def test_smart_cache_without_a_result_returns_the_last_line(self):
        message, _, _ = self.smart_cache({"total_candidates": 5}, ["something went wrong\n"])
        self.assertEqual(message, "something went wrong")

    def test_smart_cache_with_nothing_to_do(self):
        with mock.patch("display.display.Display.display_message"):
            self.outputs["smart-cache-status"] = (0, json.dumps({"total_candidates": 0}))
            self.assertEqual(raproxy_cli.RaproxyCli().run_smart_cache("Cache"), "No recently played games found")


class CheevosProgressTest(unittest.TestCase):
    def setUp(self):
        folder = TestSupport.temp_dir(self)
        self.app_dir = folder / "App" / "Cheevos"
        self.app_dir.mkdir(parents=True)
        self.work_dir = folder / "work"
        self.saved_file = folder / "rom-identifications.json"
        self.use_cheevos_paths()
        patcher = mock.patch.object(cheevos_progress.CheevosCacheManager, "game_id_for_path", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def use_cheevos_paths(self):
        TestSupport.use_pyui_config(self, {"cheevosAppDir": str(self.app_dir),
                                           "cheevosIdentifyWorkDir": str(self.work_dir),
                                           "cheevosIdentificationsFile": str(self.saved_file)})

    def test_nothing_works_without_the_folders_configured(self):
        self.install({"pyuiEntry": "main:run", "gameProgress": 2})
        TestSupport.use_pyui_config(self, {"cheevosAppDir": None, "cheevosIdentifyWorkDir": None,
                                           "cheevosIdentificationsFile": None})
        self.assertFalse(cheevos_progress.CheevosProgress().available())
        self.assertIsNone(cheevos_progress.CheevosProgress()._saved_match("/roms/a.gb"))
        self.assertEqual(cheevos_progress.CheevosProgress().identify("/roms/a.gb"), {"status": "error", "reason": "unavailable"})

    def install(self, config, helper=True):
        (self.app_dir / "config.json").write_text(json.dumps(config) if not isinstance(config, str) else config)
        if helper:
            (self.app_dir / "identify-rom.sh").write_text("")

    def test_available_needs_the_entry_the_contract_and_the_helper(self):
        self.assertFalse(cheevos_progress.CheevosProgress().available())
        self.install({"pyuiEntry": "main:run", "gameProgress": 2})
        self.assertTrue(cheevos_progress.CheevosProgress().available())
        self.install({"pyuiEntry": "main:run", "gameProgress": 1})
        self.assertFalse(cheevos_progress.CheevosProgress().available())
        self.install({"pyuiEntry": "", "gameProgress": 2})
        self.assertFalse(cheevos_progress.CheevosProgress().available())
        self.install({"pyuiEntry": "main:run", "gameProgress": True})
        self.assertFalse(cheevos_progress.CheevosProgress().available())
        self.install("not json")
        self.assertFalse(cheevos_progress.CheevosProgress().available())
        os.remove(self.app_dir / "identify-rom.sh")
        self.install({"pyuiEntry": "main:run", "gameProgress": 2}, helper=False)
        self.assertFalse(cheevos_progress.CheevosProgress().available())

    def test_constants(self):
        self.assertEqual(cheevos_progress.CheevosProgress.IDENTIFY_CONTRACT, 2)
        self.assertEqual(cheevos_progress.CheevosProgress.SAVED_VERSIONS, (1, 2))
        self.assertEqual(cheevos_progress.CheevosProgress.VIRTUAL_GAME_ID_BASE, 1_000_000_000)

    def save(self, entries, version=2):
        self.saved_file.write_text(json.dumps({"version": version, "entries": entries}), encoding="utf-8")

    def test_saved_match(self):
        path = os.path.abspath("/roms/GB/game.gb")
        self.save({path: {"result": {"status": "matched", "game_id": 42}}})
        self.assertEqual(cheevos_progress.CheevosProgress()._saved_match("/roms/GB/game.gb"), 42)
        self.assertIsNone(cheevos_progress.CheevosProgress()._saved_match("/roms/GB/other.gb"))
        self.save({path: {"result": {"status": "matched", "game_id": 2_000_000_000}}})
        self.assertIsNone(cheevos_progress.CheevosProgress()._saved_match("/roms/GB/game.gb"))
        self.save({path: {"result": {"status": "matched", "game_id": 42}}}, version=9)
        self.assertIsNone(cheevos_progress.CheevosProgress()._saved_match("/roms/GB/game.gb"))
        self.save({path: {"result": {"status": "no_match"}}})
        self.assertIsNone(cheevos_progress.CheevosProgress()._saved_match("/roms/GB/game.gb"))

    def test_identify_uses_the_cache_then_the_saved_match_then_the_helper(self):
        with mock.patch.object(cheevos_progress.CheevosCacheManager, "game_id_for_path", return_value=7):
            self.assertEqual(cheevos_progress.CheevosProgress().identify("/x.gb"), {"status": "matched", "game_id": 7})
        path = os.path.abspath("/roms/a.gb")
        self.save({path: {"result": {"status": "matched", "game_id": 9}}})
        self.assertEqual(cheevos_progress.CheevosProgress().identify("/roms/a.gb"), {"status": "matched", "game_id": 9})
        with mock.patch.object(cheevos_progress.CheevosProgress, "_run_helper", return_value={"status": "no_match"}) as helper:
            self.assertEqual(cheevos_progress.CheevosProgress().identify("/roms/b.gb"), {"status": "no_match"})
        scratch = helper.call_args[0][1]
        self.assertTrue(scratch.startswith(str(self.work_dir)))
        self.assertFalse(os.path.exists(scratch))  # the scratch folder is removed afterwards

    def test_parse_result(self):
        parse = cheevos_progress.CheevosProgress()._parse_result
        self.assertEqual(parse('{"status": "matched", "game_id": 5}'), {"status": "matched", "game_id": 5})
        self.assertEqual(parse('{"status": "no_match"}'), {"status": "no_match"})
        self.assertEqual(parse('{"status": "error", "reason": "auth"}'), {"status": "error", "reason": "auth"})
        for output in ('{"status": "matched", "game_id": 0}', '{"status": "matched", "game_id": true}',
                       '[]', 'garbage', None, '{"status": "error"}'):
            with self.subTest(output=output):
                self.assertEqual(parse(output), {"status": "error", "reason": "unavailable"})

    def test_run_helper_when_it_will_not_start(self):
        with mock.patch.object(cheevos_progress.subprocess, "Popen", side_effect=OSError()):
            self.assertEqual(cheevos_progress.CheevosProgress()._run_helper("/a.gb", "/tmp/x"), {"status": "error", "reason": "unavailable"})

    def test_run_helper_reads_its_json(self):
        process = mock.Mock()
        process.poll.side_effect = [0, 0]
        process.communicate.return_value = ('{"status": "matched", "game_id": 3}', None)
        with mock.patch.object(cheevos_progress.subprocess, "Popen", return_value=process) as popen:
            self.assertEqual(cheevos_progress.CheevosProgress()._run_helper("/roms/a.gb", "/scratch"), {"status": "matched", "game_id": 3})
        args = popen.call_args[0][0]
        self.assertEqual(args[0], str(self.app_dir / "identify-rom.sh"))
        self.assertEqual(args[1:], ["--path", os.path.abspath("/roms/a.gb"), "--work-dir", "/scratch", "--json"])

    def run_helper_until(self, *, last_input=None, deadline_passed=False):
        process = mock.Mock(pid=4321)
        process.poll.return_value = None
        process.communicate.return_value = ("", None)
        times = iter([0, 1000] if deadline_passed else [0] + [1] * 10)
        with mock.patch.object(cheevos_progress.subprocess, "Popen", return_value=process), \
                mock.patch.object(cheevos_progress.Display, "display_message"), \
                mock.patch.object(cheevos_progress.Controller, "get_input"), \
                mock.patch.object(cheevos_progress.Controller, "last_input", return_value=last_input), \
                mock.patch.object(cheevos_progress.time, "monotonic", side_effect=lambda: next(times)), \
                mock.patch.object(cheevos_progress.os, "killpg", create=True) as killpg, \
                mock.patch.object(cheevos_progress.signal, "SIGKILL", 9, create=True):
            result = cheevos_progress.CheevosProgress()._run_helper("/roms/a.gb", "/scratch")
        return result, killpg

    def test_b_cancels_the_lookup_and_stops_the_helper(self):
        result, killpg = self.run_helper_until(last_input=cheevos_progress.ControllerInput.B)
        self.assertEqual(result, {"status": "cancelled"})
        killpg.assert_called_once_with(4321, cheevos_progress.signal.SIGTERM)

    def test_a_slow_lookup_times_out_and_stops_the_helper(self):
        result, killpg = self.run_helper_until(deadline_passed=True)
        self.assertEqual(result, {"status": "error", "reason": "timeout"})
        killpg.assert_called_once()

    def test_error_messages(self):
        self.assertIn("No known", cheevos_progress.CheevosProgress()._error_message({"status": "no_match"}))
        self.assertIn("Sign in", cheevos_progress.CheevosProgress()._error_message({"status": "error", "reason": "auth"}))
        self.assertIn("Update Cheevos", cheevos_progress.CheevosProgress()._error_message({}))

    def test_show_progress_opens_cheevos_for_the_game(self):
        self.install({"pyuiEntry": "main:run", "gameProgress": 2})
        with mock.patch.object(cheevos_progress.CheevosProgress, "identify", return_value={"status": "matched", "game_id": 11}), \
                mock.patch.object(cheevos_progress.NativeApp, "run") as run:
            cheevos_progress.CheevosProgress().show_progress(SimpleNamespace(rom_file_path="/roms/a.gb"))
        run.assert_called_once_with(str(self.app_dir), "main:run", game_id=11)

    def test_show_progress_explains_a_failure(self):
        shown = []
        with mock.patch.object(cheevos_progress.CheevosProgress, "identify", return_value={"status": "error", "reason": "offline"}), \
                mock.patch.object(cheevos_progress.Display, "display_message", lambda text, duration_ms=0: shown.append(text)), \
                mock.patch.object(cheevos_progress.NativeApp, "run") as run:
            cheevos_progress.CheevosProgress().show_progress(SimpleNamespace(rom_file_path="/roms/a.gb"))
        run.assert_not_called()
        self.assertEqual(shown, ["Connect to Wi-Fi to identify this game."])

    def test_show_progress_when_cancelled(self):
        with mock.patch.object(cheevos_progress.CheevosProgress, "identify", return_value={"status": "cancelled"}), \
                mock.patch.object(cheevos_progress.Display, "display_message") as shown:
            cheevos_progress.CheevosProgress().show_progress(SimpleNamespace(rom_file_path="/roms/a.gb"))
        shown.assert_not_called()


if __name__ == "__main__":
    unittest.main()
