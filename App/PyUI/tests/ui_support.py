"""The whole of PyUI, headless: a DesktopDevice on a small made-up SD card, the shipped SPRUCE
theme drawn by SDL's software renderer, and button presses played from a list.

    self.ui = HeadlessUi(self)
    self.ui.press("down", "a")
    SomeMenu().show_menu()
    self.assertIn("Display", self.ui.seen_texts())

A menu that asks for more input than was given ends the test with OutOfInput rather than hang,
so a test never waits for a person.
"""
import atexit
import copy
import json
import os
import shutil
import tempfile
import time
from collections import deque
from pathlib import Path
from unittest import mock

from tests.support import TestSupport

os.environ.setdefault("SDL_RENDER_DRIVER", "software")

import unittest

TestSupport.use_pyui_config(unittest.TestCase())

from audio.audio_player_none import AudioPlayerNone
from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from controller.controller_interface import ControllerInterface
from devices.desktop.desktop_device import DesktopDevice
from devices.desktop.desktop_options import DesktopOptions
from devices.desktop.desktop_script import DesktopScript
from devices.miyoo.user_config import UserConfig
from display.display import Display
from display.screensaver import ScreenSaver
from menus.app.hidden_apps_manager import AppsManager
from menus.games.utils.cheevos_cache_manager import CheevosCacheManager
from menus.games.utils.collections_manager import CollectionsManager
from menus.games.utils.custom_gameswitcher_list_manager import CustomGameSwitcherListManager
from menus.games.utils.favorites_manager import FavoritesManager
from menus.games.utils.recents_manager import RecentsManager
from menus.language.language import Language
from themes.theme import Theme
from utils.cached_exists import CachedExists
from utils.cfw_system_config import CfwSystemConfig
from utils.py_ui_state import PyUiState


class OutOfInput(AssertionError):
    """The code under test wanted another button press than the test gave it."""


class RecordingAudio(AudioPlayerNone):
    """An audio player that keeps a list of what it was asked to do."""

    def __init__(self):
        self.calls = []

    def audio_set_volume(self, volume):
        self.calls.append(("volume", volume))

    def audio_play_wav(self, file):
        self.calls.append(("play", os.path.basename(file)))

    def audio_loop_wav(self, file):
        self.calls.append(("loop_wav", os.path.basename(file)))

    def audio_loop_mp3(self, file):
        self.calls.append(("loop_mp3", os.path.basename(file)))

    def audio_stop_loop(self):
        self.calls.append(("stop",))

    def load_wav(self, file):
        self.calls.append(("load", os.path.basename(file)))


class ScriptedController(ControllerInterface):
    """Hands out queued buttons, then raises OutOfInput once the queue has stayed empty."""

    IDLE_READS = 40

    def __init__(self):
        self.queue = deque()
        self.idle_reads = 0
        self.held = False
        self.cached = False
        self.calls = []

    def init_controller(self):
        self.calls.append("init")

    def re_init_controller(self):
        self.calls.append("re_init")

    def close(self):
        self.calls.append("close")

    def still_held_down(self):
        return self.held

    def force_refresh(self):
        pass

    def get_input(self, timeout):
        if self.cached:  # Controller asks whether Menu is part of a combination: it is not
            return None
        while self.queue:
            step = self.queue.popleft()
            self.idle_reads = 0
            if callable(step):
                step()
                Controller._redraw_requested = True
                return None
            return step
        self.idle_reads += 1
        if self.idle_reads > self.IDLE_READS:
            raise OutOfInput("no button presses left")
        return None

    def has_pending_input(self):
        return bool(self.queue)

    def clear_input(self):
        pass

    def clear_input_queue(self):
        pass

    def cache_last_event(self):
        self.cached = True

    def restore_cached_event(self):
        self.cached = False

    def wake(self):
        pass


class HeadlessDevice(DesktopDevice):
    """DesktopDevice, keeping what it is asked to launch."""

    def __init__(self, options):
        self.audio = RecordingAudio()
        self.scripted = ScriptedController()
        self.launched = []
        super().__init__(options=options)

    def get_audio_system(self):
        return self.audio

    def get_controller_interface(self):
        return self.scripted

    def run_game(self, rom_info):
        self.launched.append(("game", rom_info.rom_file_path))
        return None

    def run_app(self, folder, launch):
        self.launched.append(("app", folder, launch))

    def run_cmd(self, args, dir=None, is_power_cmd=False):
        self.launched.append(("cmd", args))

    def exit_pyui(self):
        # The real one also tears SDL down; what matters here is that PyUI ends.
        raise SystemExit()


class HeadlessUi:
    # Classes that keep their state on themselves: put back when a test finishes.
    STATE = (AppsManager, CachedExists, CfwSystemConfig, CheevosCacheManager, CollectionsManager, Controller,
             CustomGameSwitcherListManager, Display, FavoritesManager, Language, PyUiState, RecentsManager,
             ScreenSaver, Theme, UserConfig)
    THEME = "SPRUCE"
    BUTTONS = {token: ControllerInput[name] for token, name in DesktopScript.BUTTONS.items()}
    _theme_dir = None

    def __init__(self, test_case, width=640, height=480, config=None, theme=None, cfw_config=None, setup=None):
        """config overrides py-ui-config.json, theme overrides the theme's config.json, cfw_config
        is the CFW's settings file, setup(card) may add files to the card before PyUI starts."""
        self.test_case = test_case
        self.root = TestSupport.temp_dir(test_case)
        self.card = self.root / "card"
        self.data = self.root / "data"
        self.roms = self.card / "Roms"
        self._save_state()
        self._build_card()
        if setup is not None:
            setup(self)
        self.theme_dir = self._fresh_theme(theme)
        settings = json.loads(TestSupport.SHIPPED_PYUI_CONFIG.read_text(encoding="utf-8"))
        settings = {key: value for key, value in settings.items()
                    if not key.endswith("Cmd") and not str(value).startswith("/")}
        settings.update(themeDir=os.path.join(self.theme_dir.parent, ""), aboutEntries=[],
                        fallbackFontPath=str(self.theme_dir / "nunwen.ttf"),
                        timezoneDir=str(self.root / "zoneinfo"),
                        gameSwitcherPath=str(self.data / "Saves" / "gameswitcher.json"),
                        activityLogPath=str(self.data / "Saves" / "activity.jsonl"),
                        sharedSystemConfig=str(self.data / "Saves" / "shared-system.json"))
        settings.update(config or {})
        self.config_path = TestSupport.use_pyui_config(test_case, base=settings)
        UserConfig.FILEPATH = str(self.data / "Saves" / "pyui-common.json")
        UserConfig.reload_config()
        self.cfw_config_path = TestSupport.write_json(self.data / "Saves" / "cfw.json", cfw_config or {})
        CfwSystemConfig.init(str(self.cfw_config_path))
        TestSupport.logger().setLevel("DEBUG")
        Language.init()
        self.device = HeadlessDevice(DesktopOptions(
            width=width, height=height, headless=True, theme=self.THEME, sdcard=self.card, roms=self.roms,
            data=self.data, shots=self.root / "shots"))
        TestSupport.use_device(test_case, self.device)
        PyUiState.init(self.device.get_state_path())
        test_case.addCleanup(PyUiState.writer.flush)  # before its folder goes
        Theme.init(str(self.theme_dir), width, height)
        # No waiting for the next 60th of a second, and none for messages to be read.
        self._patch(mock.patch.object(Display, "pace_frame"))
        # Below zero, so that it is over at once however coarse the host's clock is.
        self._patch(mock.patch.multiple(Controller, SETTLING_FRAME_SECONDS=-1e-6, PRESSED_FRAME_SECONDS=-1e-6))
        self.sleeps = []
        self._patch(mock.patch("time.sleep", self.sleeps.append))
        self.frames = []
        self._keep_frames()
        Display.init()
        test_case.addCleanup(self._close_display)
        Controller.init()
        # Idle from now, not from when PyUI was imported: the screensaver would take the first button.
        Controller.screensaver_input_tracking_time = time.monotonic()
        self._init_managers()
        self.config = self.device.get_system_config()

    # ---- Driving it ---------------------------------------------------------------

    def press(self, *buttons):
        """Queue buttons ("down", "a"...). A function among them is called when its turn comes."""
        self.device.scripted.queue.extend(
            button if callable(button) or isinstance(button, ControllerInput) else self.BUTTONS[button]
            for button in buttons)
        self.device.scripted.idle_reads = 0

    @property
    def unplayed(self):
        return list(self.device.scripted.queue)

    def texts(self):
        """The texts on the frame on screen now."""
        return self.frames[-1] if self.frames else []

    def seen_texts(self):
        """Every text of every frame shown so far."""
        return {text for frame in self.frames for text in frame}

    def draws(self, kind):
        """The draw calls of one kind ("text", "image", "box"...) of the frame on screen."""
        return [draw[1:] for draw in Display._shown_draws if draw[0] == kind]

    def images(self):
        """The file names of the images on the frame on screen now."""
        return [os.path.basename(draw[0]) for draw in self.draws("image") if draw[0]]

    @staticmethod
    def rows(options):
        """A menu's rows as {label: value text}."""
        return {option.get_primary_text(): option.get_value_text() for option in options}

    @staticmethod
    def row(options, label):
        """The row with that label."""
        for option in options:
            if option.get_primary_text() == label:
                return option
        raise AssertionError(f"no row {label!r} in {[o.get_primary_text() for o in options]}")

    # ---- Setting it up --------------------------------------------------------------

    def add_rom(self, system, name, image=False, text="rom"):
        """A ROM (name may have folders in it), and a box art image for it if asked."""
        path = self.roms / system / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        if image:
            art = self.roms / system / "Imgs" / (Path(name).stem + ".png")
            art.parent.mkdir(exist_ok=True)
            shutil.copy(self.theme_dir / "skin" / "icon-folder.png", art)
        return path

    def add_system(self, name, **config):
        folder = self.card / "Emu" / name
        settings = {"label": name, "icon": "icon.png", "iconsel": "icon.png", "launch": "launch.sh",
                    "extlist": "rom|zip", "launchlist": [], "menuOptions": {}, "brand": "Nintendo",
                    "type": "handheld", "releaseYear": 1990, "sortOrder": 10}
        settings.update(config)
        TestSupport.write_json(folder / "config.json", settings)
        (folder / "launch.sh").write_text("#!/bin/sh\n")
        return folder

    def add_app(self, name, **config):
        settings = {"label": name, "icon": "", "launch": "launch.sh", "description": f"About {name}"}
        settings.update(config)
        TestSupport.write_json(self.card / "App" / name / "config.json", settings)

    def _build_card(self):
        for folder in ("App", "Emu", "Roms"):
            (self.card / folder).mkdir(parents=True)
        self.add_system("GBA", label="Game Boy Advance", extlist="gba|zip", releaseYear=2001, sortOrder=20)
        self.add_system("FC", label="Famicom", extlist="nes|zip", type="console", releaseYear=1983)
        for name in ("Alpha.gba", "Beta.gba", "Gamma.gba"):
            self.add_rom("GBA", name)
        self.add_rom("FC", "Mario.nes")
        self.add_app("Files")
        self.add_app("Music")

    @classmethod
    def _fresh_theme(cls, overrides):
        """The shipped theme's 640x480 files, copied once, with its config.json as shipped."""
        source = TestSupport.PYUI_DIR.parents[1] / "Themes" / cls.THEME
        if cls._theme_dir is None:
            root = Path(tempfile.mkdtemp(prefix="pyui-theme-"))
            atexit.register(shutil.rmtree, root, ignore_errors=True)
            cls._theme_dir = root / cls.THEME
            cls._theme_dir.mkdir()
            for folder in ("skin", "icons"):
                shutil.copytree(source / folder, cls._theme_dir / folder)
            shutil.copy(source / "nunwen.ttf", cls._theme_dir)
        for path in cls._theme_dir.glob("config*.json"):
            path.unlink()
        config = json.loads((source / "config.json").read_text(encoding="utf-8"))
        config.update(overrides or {})
        TestSupport.write_json(cls._theme_dir / "config.json", config)
        return cls._theme_dir

    def _init_managers(self):
        FavoritesManager.initialize(self.device.get_favorites_path())
        RecentsManager.initialize(self.device.get_recents_path())
        CustomGameSwitcherListManager.initialize()
        CollectionsManager.initialize(self.device.get_collections_path())
        AppsManager.initialize(self.device.get_apps_config_path())

    # ---- Leaving nothing behind -------------------------------------------------------

    def _patch(self, patcher):
        patcher.start()
        self.test_case.addCleanup(patcher.stop)

    def _keep_frames(self):
        presented = Display._frame_presented

        def keep():
            self.frames.append([str(draw[1]) for draw in Display._frame_draws if draw[0] in ("text", "scroll_text")])
            presented()
        self._patch(mock.patch.object(Display, "_frame_presented", keep))

    def _save_state(self):
        for cls in self.STATE:
            saved = {}
            for name, value in vars(cls).items():
                if name.startswith("__") or callable(value) or isinstance(value, (staticmethod, classmethod, property)):
                    continue
                saved[name] = copy.copy(value) if isinstance(value, (dict, list, set)) else value
            self.test_case.addCleanup(self._restore_state, cls, saved)

    @staticmethod
    def _restore_state(cls, saved):
        for name, value in saved.items():
            setattr(cls, name, value)

    @staticmethod
    def _close_display():
        Display.deinit_display()
