import contextlib
import io
import json
import unittest
from pathlib import Path

from tests.support import TestSupport

import desktop
from devices.desktop import desktop_options, desktop_script
from devices.desktop.desktop_options import DesktopOptions
from devices.desktop.desktop_script import Capture, Press, ScriptError, Wait


class DesktopScriptTest(unittest.TestCase):
    def test_parses_buttons_shots_and_waits(self):
        steps = desktop_script.DesktopScript().parse_script(" Down, a ,, shot:games , wait:12, MENU")
        self.assertEqual(steps, [Press("DPAD_DOWN"), Press("A"), Capture("games"), Wait(12), Press("MENU")])

    def test_empty_script_has_no_steps(self):
        self.assertEqual(desktop_script.DesktopScript().parse_script(""), [])
        self.assertEqual(desktop_script.DesktopScript().parse_script(None), [])

    def test_every_button_round_trips(self):
        text = ",".join(desktop_script.DesktopScript.BUTTONS) + ",shot:x,wait:3"
        steps = desktop_script.DesktopScript().parse_script(text)
        self.assertEqual(desktop_script.DesktopScript().format_script(steps), text)
        self.assertEqual(desktop_script.DesktopScript().parse_script(desktop_script.DesktopScript().format_script(steps)), steps)

    def test_rejects_bad_tokens(self):
        for text in ("jump", "wait:0", "wait:x", "wait:", "shot:", "shot:a/b", "shot:a\\b"):
            with self.subTest(text=text), self.assertRaises(ScriptError):
                desktop_script.DesktopScript().parse_script(text)

    def test_script_error_is_a_value_error(self):
        self.assertTrue(issubclass(ScriptError, ValueError))


class DesktopOptionsTest(unittest.TestCase):
    def test_parse_resolution(self):
        self.assertEqual(desktop_options.DesktopResolution().parse("752X560"), (752, 560))
        for text in ("640", "0x480", "axb", "640x-1"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                desktop_options.DesktopResolution().parse(text)

    def test_defaults_point_at_this_checkout(self):
        root = desktop_options.DesktopOptions.SPRUCE_ROOT
        self.assertTrue((root / "App" / "PyUI" / "main-ui" / "mainui.py").is_file())
        self.assertEqual(desktop_options.DesktopOptions.DEFAULT_DATA_DIR, Path.home() / ".pyui-desktop")

    def test_from_environ_reads_flags_and_paths(self):
        folder = TestSupport.temp_dir(self)
        options = desktop_options.DesktopOptions.from_environ({
            "PYUI_DESKTOP_RES": "800x600", "PYUI_DESKTOP_SCALE": "2",
            "PYUI_DESKTOP_EXIT_AFTER_SCRIPT": "Yes", "PYUI_DESKTOP_SDCARD": str(folder / "card"),
            "PYUI_DESKTOP_DATA": str(folder / "data"), "PYUI_DESKTOP_THEME": "Dark"})
        self.assertEqual((options.width, options.height, options.scale, options.theme), (800, 600, 2, "Dark"))
        self.assertTrue(options.exit_after_script)
        self.assertFalse(options.headless)
        self.assertEqual(options.sdcard, (folder / "card").resolve())
        self.assertEqual(options.roms, (folder / "card").resolve() / "Roms")
        self.assertEqual(options.shots, (folder / "data").resolve() / "screenshots" / "800x600")
        self.assertIsNone(options.script_state)

    def test_headless_needs_a_script_and_runs_at_scale_one(self):
        with self.assertRaises(ValueError):
            desktop_options.DesktopOptions.from_environ({"PYUI_DESKTOP_HEADLESS": "1"})
        options = desktop_options.DesktopOptions.from_environ(
            {"PYUI_DESKTOP_HEADLESS": "true", "PYUI_DESKTOP_SCRIPT": "A", "PYUI_DESKTOP_SCALE": "3"})
        self.assertEqual((options.headless, options.scale, options.exit_after_script), (True, 1, True))
        with self.assertRaises(ValueError):
            desktop_options.DesktopOptions.from_environ({"PYUI_DESKTOP_SCALE": "0"})

    def test_from_environ_defaults(self):
        options = DesktopOptions.from_environ({})
        self.assertEqual((options.width, options.height, options.scale), (640, 480, 1))
        self.assertFalse(options.headless)
        self.assertEqual(options.sdcard, desktop_options.DesktopOptions.SPRUCE_ROOT)
        self.assertEqual(options.roms, desktop_options.DesktopOptions.SPRUCE_ROOT / "Roms")
        self.assertEqual(options.data, desktop_options.DesktopOptions.DEFAULT_DATA_DIR)
        self.assertEqual(options.shots, desktop_options.DesktopOptions.DEFAULT_DATA_DIR / "screenshots" / "640x480")
        self.assertIsNone(options.script_state)

    def test_from_environ_reads_every_variable(self):
        folder = TestSupport.temp_dir(self)
        options = DesktopOptions.from_environ({
            "PYUI_DESKTOP_RES": "1280x720",
            "PYUI_DESKTOP_SCALE": "2",
            "PYUI_DESKTOP_THEME": "Dark",
            "PYUI_DESKTOP_SCRIPT": "a,shot:x",
            "PYUI_DESKTOP_EXIT_AFTER_SCRIPT": "yes",
            "PYUI_DESKTOP_SDCARD": str(folder / "card"),
            "PYUI_DESKTOP_DATA": str(folder / "data"),
            "PYUI_DESKTOP_SCRIPT_STATE": str(folder / "state"),
        })
        self.assertEqual((options.width, options.height, options.scale), (1280, 720, 2))
        self.assertEqual(options.theme, "Dark")
        self.assertEqual(options.script, (Press("A"), Capture("x")))
        self.assertTrue(options.exit_after_script)
        self.assertEqual(options.sdcard, (folder / "card").resolve())
        self.assertEqual(options.roms, (folder / "card").resolve() / "Roms")
        self.assertEqual(options.shots, (folder / "data").resolve() / "screenshots" / "1280x720")
        self.assertEqual(options.script_state, (folder / "state").resolve())

    def test_headless_needs_a_script_and_forces_scale_one(self):
        with self.assertRaises(ValueError):
            DesktopOptions.from_environ({"PYUI_DESKTOP_HEADLESS": "1"})
        options = DesktopOptions.from_environ({"PYUI_DESKTOP_HEADLESS": "true", "PYUI_DESKTOP_SCRIPT": "a",
                                               "PYUI_DESKTOP_SCALE": "3"})
        self.assertTrue(options.headless and options.exit_after_script)
        self.assertEqual(options.scale, 1)

    def test_scale_must_be_positive(self):
        with self.assertRaises(ValueError):
            DesktopOptions.from_environ({"PYUI_DESKTOP_SCALE": "0"})


class DesktopLauncherTest(unittest.TestCase):
    def test_parse_arguments(self):
        args, rest = desktop.parse_arguments(["--res", "752x560", "--script", "a", "-msgDisplay", "Hi"])
        self.assertEqual(args.res, "752x560")
        self.assertEqual(rest, ["-msgDisplay", "Hi"])
        self.assertEqual(args.sdcard, desktop_options.DesktopOptions.SPRUCE_ROOT)
        self.assertEqual(args.data, desktop_options.DesktopOptions.DEFAULT_DATA_DIR)

    def test_parse_arguments_rejects_bad_input(self):
        for argv in (["--res", "big"], ["--script", "jump"], ["--headless"], ["--scale", "0"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                desktop.parse_arguments(argv)

    def test_desktop_environment(self):
        folder = TestSupport.temp_dir(self)
        args, _ = desktop.parse_arguments(["--sdcard", str(folder), "--data", str(folder / "d"),
                                           "--theme", "T", "--headless", "--script", "a"])
        env = desktop.desktop_environment(args)
        self.assertEqual(env["PYUI_DESKTOP_SDCARD"], str(folder.resolve()))
        self.assertEqual(env["PYUI_DESKTOP_THEME"], "T")
        self.assertEqual(env["PYUI_DESKTOP_HEADLESS"], "1")
        self.assertNotIn("PYUI_DESKTOP_ROMS", env)

    def test_without_cfw_scripts(self):
        value = {"aCmd": "x", "keep": [{"bCmd": 1, "c": 2}], "nested": {"dCmd": 3, "e": "f"}}
        self.assertEqual(desktop.without_cfw_scripts(value), {"keep": [{"c": 2}], "nested": {"e": "f"}})

    def test_on_desktop(self):
        sdcard, data = Path("/card"), Path("/data")
        self.assertEqual(desktop.on_desktop(desktop.SD_ROOT + "Saves/x.json", sdcard, data), str(data / "Saves/x.json"))
        self.assertEqual(desktop.on_desktop(desktop.SD_ROOT + "Roms/GB", sdcard, data), str(sdcard / "Roms/GB"))
        self.assertEqual(desktop.on_desktop("/other/path", sdcard, data), "/other/path")
        self.assertEqual(desktop.on_desktop(5, sdcard, data), 5)

    def _card(self):
        folder = TestSupport.temp_dir(self)
        sdcard, data = folder / "card", folder / "data"
        TestSupport.write_json(sdcard / "App" / "PyUI" / "py-ui-config.json", {
            "themeDir": desktop.SD_ROOT + "Themes/",
            "logDir": desktop.SD_ROOT + "Saves/logs",
            "rebootCmd": "reboot",
            "aboutEntries": [1],
            "cfwTasks": [2],
            "plain": 3,
            "cfwConfigPath": desktop.SD_ROOT + "Saves/cfw/settings.json",
        })
        TestSupport.write_json(sdcard / "Saves" / "cfw" / "settings.json",
                               {"menuOptions": {"A": {"x": {"changeCmd": "c", "selected": "1"}}}})
        return sdcard, data

    def test_prepare_pyui_config_moves_paths_and_drops_scripts(self):
        sdcard, data = self._card()
        path, returned = desktop.prepare_pyui_config(sdcard, data)
        config = json.loads(Path(path).read_text(encoding="utf-8"))
        self.assertEqual(returned, config)
        self.assertEqual(config["themeDir"], str(sdcard / "Themes/"))
        self.assertEqual(config["logDir"], str(data / "Saves/logs"))
        self.assertEqual(config["plain"], 3)
        for key in ("rebootCmd", "aboutEntries", "cfwTasks"):
            self.assertNotIn(key, config)

    def test_prepare_pyui_config_keeps_saved_settings_and_theme_override(self):
        sdcard, data = self._card()
        path = Path(desktop.prepare_pyui_config(sdcard, data)[0])
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["plain"] = 4
        path.write_text(json.dumps(saved), encoding="utf-8")
        desktop.prepare_pyui_config(sdcard, data, themes=str(sdcard / "MyThemes"))
        config = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(config["plain"], 4)
        self.assertTrue(config["themeDir"].startswith(str(sdcard / "MyThemes")))

    def test_prepare_pyui_config_picks_up_keys_added_since(self):
        sdcard, data = self._card()
        desktop.prepare_pyui_config(sdcard, data)
        shipped = sdcard / "App" / "PyUI" / "py-ui-config.json"
        TestSupport.write_json(shipped, {**json.loads(shipped.read_text(encoding="utf-8")), "newKey": 7})
        _, config = desktop.prepare_pyui_config(sdcard, data)
        self.assertEqual(config["newKey"], 7)

    def test_prepare_cfw_config(self):
        sdcard, data = self._card()
        _, pyui_config = desktop.prepare_pyui_config(sdcard, data)
        path = desktop.prepare_cfw_config(sdcard, data, pyui_config)
        self.assertEqual(Path(path), data / "Saves" / "cfw" / "settings.json")
        config = json.loads(Path(path).read_text(encoding="utf-8"))
        self.assertEqual(config, {"menuOptions": {"A": {"x": {"selected": "1"}}}})

    def test_prepare_cfw_config_without_one_on_the_card(self):
        folder = TestSupport.temp_dir(self)
        data = folder / "data"
        config = {"cfwConfigPath": str(data / "Saves" / "cfw.json")}
        self.assertIsNone(desktop.prepare_cfw_config(folder / "card", data, config))
        self.assertIsNone(desktop.prepare_cfw_config(folder / "card", data, {}))


if __name__ == "__main__":
    unittest.main()
