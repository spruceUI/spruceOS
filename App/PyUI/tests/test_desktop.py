import contextlib
import ctypes
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

import sdl2

from tests.ui_support import HeadlessUi

import desktop
from devices.desktop import desktop_options, desktop_script
from controller.controller_inputs import ControllerInput
from devices.desktop import desktop_controller_interface
from devices.desktop.desktop_controller_interface import DesktopControllerInterface, DesktopQuit, ScriptFinished
from devices.desktop.desktop_device import DesktopDevice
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


class DesktopRunTest(unittest.TestCase):
    """desktop.py starting PyUI again each time it ends, as spruce does. The runs themselves are made up."""

    def setUp(self):
        self.runs = []
        self.data = TestSupport.temp_dir(self)

    def supervise(self, codes, left=(), script="a,b", restart=True, headless=True, seconds=0):
        """Exit status of a run whose children end with these codes, leaving these script steps."""
        codes, left = list(codes), list(left)
        now = [0.0]

        def child(args, env):
            self.runs.append(dict(env))
            now[0] += seconds
            if left:
                Path(env["PYUI_DESKTOP_SCRIPT_STATE"]).write_text(left.pop(0))
            return codes.pop(0)

        env = {"PYUI_DESKTOP_SCRIPT": script, "PYUI_DESKTOP_HEADLESS": "1" if headless else "", "PYUI_DESKTOP_EXIT_AFTER_SCRIPT": "",
               "PYUI_DESKTOP_DATA": str(self.data), "PYUI_DESKTOP_THEME": "MINE"}
        with mock.patch.object(desktop, "run_child", child), mock.patch.object(desktop.time, "monotonic", lambda: now[0]), \
                contextlib.redirect_stderr(io.StringIO()) as self.errors:
            return desktop.supervise(["-x"], env, restart)

    def test_ending(self):
        for code, expected in ((desktop.STOPPED, 0), (1, 1), (130, 130)):
            self.assertEqual(self.supervise([code]), expected)

    def test_a_one_shot_mode_is_not_started_again(self):
        self.assertEqual((self.supervise([desktop.RESTART], restart=False), len(self.runs)), (0, 1))

    def test_the_next_run_plays_the_rest_of_the_script(self):
        self.assertEqual(self.supervise([desktop.RESTART, desktop.STOPPED], ["b"]), 0)
        self.assertEqual([run["PYUI_DESKTOP_SCRIPT"] for run in self.runs], ["a,b", "b"])
        self.assertEqual([run.get("PYUI_DESKTOP_THEME") for run in self.runs], ["MINE", None])  # the theme picked in PyUI stays

    def test_a_script_that_is_used_up_ends_a_headless_run(self):
        self.assertEqual((self.supervise([desktop.RESTART], [""]), len(self.runs)), (0, 1))

    def test_giving_up_on_a_pyui_that_only_ends(self):
        self.assertEqual((self.supervise([desktop.RESTART] * 9, headless=False), len(self.runs)), (1, 3))
        self.assertIn("giving up", self.errors.getvalue())
        del self.runs[:]
        self.assertEqual((self.supervise([desktop.RESTART] * 9 + [desktop.STOPPED], headless=False, seconds=3), len(self.runs)), (0, 10))

    def test_run_child(self):
        with mock.patch.object(desktop.subprocess, "Popen") as popen:
            popen.return_value.wait.side_effect = [7, KeyboardInterrupt(), 0]
            self.assertEqual((desktop.run_child(["-x"], {}), desktop.run_child([], {})), (7, 130))
        self.assertEqual(popen.call_args_list[0][0][0][-2:], [desktop.RUN_PYUI, "-x"])

    def test_the_arguments_for_pyui(self):
        with mock.patch.object(desktop, "supervise", return_value=5) as supervise, self.assertRaises(SystemExit) as ended:
            desktop.main(["--data", str(self.data), "--headless", "--script", "a", "-msgDisplay", "Hi"])
        args, env = supervise.call_args[0]
        self.assertEqual((ended.exception.code, supervise.call_args[1], env["SDL_AUDIODRIVER"]), (5, {"restart": False}, os.environ.get("SDL_AUDIODRIVER", "dummy")))
        self.assertEqual((args[:4], args[-2:]), (["-device", "DESKTOP", "-pyUiConfig", str(self.data / "Saves" / "pyui-config.json")], ["-msgDisplay", "Hi"]))
        config = json.loads((self.data / "Saves" / "pyui-config.json").read_text(encoding="utf-8"))
        self.assertTrue(Path(config["activityLogPath"]).is_file())
        with mock.patch.object(desktop, "run_pyui", side_effect=SystemExit) as run, self.assertRaises(SystemExit):
            desktop.main([desktop.RUN_PYUI, "-x"])
        run.assert_called_once_with(["-x"])

    def run_pyui(self, end, unplayed=()):
        import mainui
        from devices.miyoo.user_config import UserConfig
        for target, name in ((UserConfig, "FILEPATH"), (desktop.sys, "argv")):
            patcher = mock.patch.object(target, name, getattr(target, name))
            patcher.start()
            self.addCleanup(patcher.stop)
        TestSupport.use_device(self, SimpleNamespace(controller_interface=SimpleNamespace(unplayed=list(unplayed))))
        with mock.patch.object(mainui, "main", side_effect=end), mock.patch.object(desktop.os, "_exit") as ended, \
                mock.patch.dict(desktop.os.environ, PYUI_DESKTOP_DATA=str(self.data)), mock.patch.object(desktop.sys, "__stderr__", io.StringIO()):
            desktop.run_pyui(["-x"])
        return ended.call_args[0][0]

    def test_how_pyui_ended(self):
        for end, unplayed, code in ((SystemExit(), ["a"], desktop.RESTART), (DesktopQuit(), [], desktop.STOPPED), (ScriptFinished(), [], desktop.STOPPED),
                                    (DesktopQuit(), ["a"], 1), (KeyboardInterrupt(), [], 130)):
            self.assertEqual(self.run_pyui(end, unplayed), code)

    def test_a_whole_run(self):
        """The real PyUI on its shipped files, for as long as it takes to look at the first menu."""
        ended = subprocess.run([sys.executable, str(TestSupport.MAIN_UI / "desktop.py"), "--headless", "--data", str(self.data / "run"),
                                "--script", "wait:1,shot:home,right,shot:next"], capture_output=True, text=True, timeout=100)
        self.assertEqual(ended.returncode, 0, ended.stderr[-2000:])
        shots = sorted((self.data / "run" / "screenshots").rglob("*.png"))
        self.assertEqual([shot.name for shot in shots], ["home.png", "next.png"])
        self.assertNotEqual(shots[0].read_bytes(), shots[1].read_bytes())


class DesktopInputTest(unittest.TestCase):
    """The keyboard, a gamepad and scripts, through SDL's own event queue."""

    def setUp(self):
        with mock.patch.dict(os.environ, SDL_VIDEODRIVER="dummy"):
            sdl2.SDL_InitSubSystem(sdl2.SDL_INIT_VIDEO)
        self.addCleanup(sdl2.SDL_QuitSubSystem, sdl2.SDL_INIT_VIDEO)
        for name, value in (("SDL_NumJoysticks", lambda: 0),):
            patcher = mock.patch.object(sdl2, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.captured = []

    def input(self, *script, **kwargs):
        controller = DesktopControllerInterface(script, self.captured.append, **kwargs)
        controller.clear_input_queue()
        return controller

    def key(self, scancode, kind=sdl2.SDL_KEYDOWN, repeat=0):
        event = sdl2.SDL_Event()
        event.type = kind
        event.key.keysym.scancode, event.key.repeat = scancode, repeat
        sdl2.SDL_PushEvent(ctypes.byref(event))

    def button(self, button):
        event = sdl2.SDL_Event()
        event.type = sdl2.SDL_CONTROLLERBUTTONDOWN
        event.cbutton.button = button
        sdl2.SDL_PushEvent(ctypes.byref(event))

    def test_keys(self):
        controller = self.input()
        for scancode, expected in DesktopControllerInterface.KEYBOARD.items():
            self.key(scancode)
            self.assertEqual(controller.get_input(50), expected)
        self.key(sdl2.SDL_SCANCODE_UP, repeat=1)
        self.key(sdl2.SDL_SCANCODE_T)
        self.key(sdl2.SDL_SCANCODE_UP, kind=sdl2.SDL_KEYUP)
        self.assertEqual([controller.get_input(5) for _ in range(4)], [None] * 4)

    def test_every_button_has_a_key_and_the_gamepads_too(self):
        everything = {ControllerInput[name] for name in desktop_script.DesktopScript.BUTTONS.values()}
        self.assertLessEqual(everything, set(DesktopControllerInterface.KEYBOARD.values()))
        controller = self.input()
        for button, expected in DesktopControllerInterface.GAMEPAD.items():
            self.button(button)
            self.assertEqual(controller.get_input(50), expected)
        self.button(99)
        self.assertIsNone(controller.get_input(50))

    def test_quitting_and_screenshots(self):
        controller = self.input()
        self.key(sdl2.SDL_SCANCODE_F8)
        self.assertIsNone(controller.get_input(50))
        self.assertEqual(len(self.captured), 1)
        self.key(sdl2.SDL_SCANCODE_ESCAPE)
        with self.assertRaises(DesktopQuit):
            controller.get_input(50)
        event = sdl2.SDL_Event()
        event.type = sdl2.SDL_QUIT
        sdl2.SDL_PushEvent(ctypes.byref(event))
        with self.assertRaises(DesktopQuit):
            controller.get_input(50)

    def test_what_is_held(self):
        controller = self.input()
        self.assertFalse(controller.still_held_down())
        keys = [0] * 512
        with mock.patch.object(sdl2, "SDL_GetKeyboardState", lambda _: keys), mock.patch.object(sdl2, "SDL_GameControllerGetButton", return_value=1) as pad, \
                mock.patch.object(sdl2, "SDL_GameControllerClose"):
            self.key(sdl2.SDL_SCANCODE_UP)
            controller.get_input(50)
            self.assertFalse(controller.still_held_down())
            keys[sdl2.SDL_SCANCODE_UP] = 1
            self.assertTrue(controller.still_held_down())
            self.button(sdl2.SDL_CONTROLLER_BUTTON_A)
            controller.get_input(50)
            self.assertFalse(controller.still_held_down())  # the gamepad has gone
            controller._gamepad = object()
            self.assertTrue(controller.still_held_down())
            pad.return_value = 0
            self.assertFalse(controller.still_held_down())
            controller.close()

    def test_a_gamepad_is_opened_when_there_is_one(self):
        controller = self.input()
        with mock.patch.multiple(sdl2, SDL_NumJoysticks=lambda: 2, SDL_IsGameController=lambda index: index == 1,
                                 SDL_GameControllerOpen=lambda index: f"pad {index}", SDL_GameControllerName=lambda pad: b"Pad",
                                 SDL_GameControllerClose=mock.DEFAULT) as replaced:
            event = sdl2.SDL_Event()
            event.type = sdl2.SDL_CONTROLLERDEVICEADDED
            sdl2.SDL_PushEvent(ctypes.byref(event))
            controller.get_input(50)
            self.assertEqual(controller._gamepad, "pad 1")
            controller.re_init_controller()
            replaced["SDL_GameControllerClose"].assert_called_once_with("pad 1")
            self.assertEqual(controller._gamepad, "pad 1")
            with mock.patch.object(sdl2, "SDL_WasInit", return_value=0), mock.patch.object(controller, "init_controller") as init:
                controller.get_input(1)  # SDL was closed for an app
            init.assert_called_once()

    def test_waking_and_clearing(self):
        controller = self.input()
        controller.wake()
        self.assertIsNone(controller.get_input(5000))  # at once: the test would take five seconds otherwise
        self.key(sdl2.SDL_SCANCODE_UP)
        controller.clear_input_queue()
        self.assertIsNone(controller.get_input(1))
        controller.clear_input()

    def test_a_script(self):
        progress = []
        controller = self.input(Press("DPAD_DOWN"), Capture("one"), Wait(2), Press("A"), exit_when_script_ends=True,
                                on_script_progress=lambda steps: progress.append(len(steps)))
        self.key(sdl2.SDL_SCANCODE_UP)  # ignored while a script plays
        with mock.patch.object(desktop_controller_interface.time, "sleep"), mock.patch("controller.controller.Controller.request_redraw") as redraw:
            self.assertEqual(controller.get_input(5), ControllerInput.DPAD_DOWN)
            controller.cache_last_event()
            self.assertIsNone(controller.get_input(5))  # is Menu part of a combination? No.
            controller.restore_cached_event()
            self.assertEqual([controller.get_input(5) for _ in range(3)], [None, None, ControllerInput.A])
            self.assertEqual((self.captured, redraw.call_count, progress, controller.unplayed), (["one"], 2, [3, 2, 2, 1, 0], []))
            controller.wake()
            self.assertFalse(controller.still_held_down())
            with self.assertRaises(ScriptFinished):
                controller.get_input(5)

    def test_live_input_after_a_script(self):
        controller = self.input(Press("A"))
        self.assertEqual(controller.get_input(5), ControllerInput.A)
        self.assertIsNone(controller.get_input(5))
        self.key(sdl2.SDL_SCANCODE_X)
        self.assertEqual(controller.get_input(50), ControllerInput.A)


class DesktopDeviceTest(unittest.TestCase):
    def setUp(self):
        self.ui = HeadlessUi(self)
        options = self.ui.device.options
        self.device = DesktopDevice(options=options)

    def test_nothing_on_the_host_is_run(self):
        with mock.patch.object(subprocess, "run") as run, mock.patch.object(subprocess, "Popen") as popen:
            self.device.run_cmd(["rm"])
            self.device.run_app("/x", "launch.sh")
            self.device.run_game(SimpleNamespace(rom_file_path="/x.gba"))
            for name in ("launch_stock_os_menu", "perform_startup_tasks", "sleep", "set_cpu_normal", "set_cpu_low_power", "sync_hw_clock",
                         "calibrate_sticks", "perform_sdcard_ro_check"):
                getattr(self.device, name)()
            self.device.startup_init(include_wifi=True)
            self.device.special_input(ControllerInput.VOLUME_UP, 1)
        self.assertFalse(run.called or popen.called)

    def test_answers(self):
        self.assertEqual((self.device.output_screen_width(), self.device.output_screen_height(), self.device.power_off_cmd(), self.device.reboot_cmd(),
                          self.device.get_secondary_roms_dirs(), self.device.parse_favorites(), self.device.parse_recents()), (640, 480, None, None, [], [], []))
        self.assertEqual(self.device.get_emu_folder_for("GBA"), str(self.ui.card / "Emu" / "GBA"))
        self.assertIsNone(self.device.map_digital_input(1) or self.device.map_analog_input(1, 1))

    def test_powering_off_quits(self):
        with self.assertRaises(DesktopQuit):
            self.device.power_off()
        with mock.patch.object(self.device, "exit_pyui") as leave:
            self.device.reboot()
        leave.assert_called_once()

    def test_screenshots(self):
        self.device.save_screenshot("one")
        path = self.ui.root / "two.png"
        self.assertEqual(self.device.take_snapshot(path), path)
        for shot in (self.ui.root / "shots" / "one.png", path):
            self.assertEqual(shot.read_bytes()[:4], b"\x89PNG")

    def test_a_scripts_progress_is_written_for_the_next_run(self):
        self.device.options = SimpleNamespace(script=(Press("A"), Press("B")), exit_after_script=False, script_state=self.ui.root / "state")
        controller = self.device.get_controller_interface()
        self.assertIs(self.device.get_controller_interface(), controller)
        self.assertEqual(controller.get_input(5), ControllerInput.A)
        self.assertEqual((self.ui.root / "state").read_text(), "b")


if __name__ == "__main__":
    unittest.main()
