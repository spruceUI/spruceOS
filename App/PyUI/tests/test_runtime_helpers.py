"""Idle shutdown, the power-off and audio-reopen signals, in-process and hosted apps, the SDL
backend, the progress renderer, the ROM options builder and the ROM list's sort keys."""
import os
import shutil
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import sdl2

from tests.support import TestSupport
from tests.ui_support import HeadlessUi

TestSupport.use_pyui_config(unittest.TestCase())

from apps import native_app
from apps.script_app import ScriptApp
from display import sdl_backend
from display.display import Display
from menus.games.utils import roms_list_manager, rom_select_options_builder
from menus.games.utils.roms_list_manager import RomsListEntry
from themes.theme import Theme
from utils import audio_reopen_signal, consts, idle_shutdown, progress_renderer, realtime_message_network_listener, shutdown
from utils.progress_renderer import Progress, ProgressReading, ProgressRenderer
from utils.button_listener import ButtonListener


class IdleShutdownTest(unittest.TestCase):
    def setUp(self):
        self.events = []
        hook = TestSupport.temp_dir(self) / "long_task.sh"
        hook.write_text("")
        TestSupport.use_pyui_config(self, {"longTaskCmd": str(hook)})
        self.hook = str(hook)
        for target, value in (
                ("utils.idle_shutdown.subprocess.run", lambda args, **kw: self.events.append(("run", args[1:]))),
                ("controller.controller.Controller.hold_screensaver", lambda hold: self.events.append(("hold", hold)))):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def job(self):
        @idle_shutdown.PausesIdleShutdown()
        def scrape(value):
            self.events.append(("job", value))
            if value == "fail":
                raise RuntimeError(value)
            return value * 2
        return scrape

    def test_wraps_the_job_in_start_and_end(self):
        self.assertEqual(self.job()("ab"), "abab")
        name = self.events[0][1][2]
        self.assertTrue(name.endswith("scrape"))
        self.assertEqual(self.events, [("run", [self.hook, "start", name]), ("hold", True), ("job", "ab"),
                                       ("hold", False), ("run", [self.hook, "end", name])])

    def test_releases_when_the_job_fails(self):
        with self.assertRaises(RuntimeError):
            self.job()("fail")
        self.assertEqual([e[0] for e in self.events], ["run", "hold", "job", "hold", "run"])
        self.assertEqual(self.events[-1][1][1], "end")

    def test_without_a_hook_only_holds_the_screensaver(self):
        TestSupport.use_pyui_config(self, {"longTaskCmd": ""})
        self.job()("x")
        self.assertEqual(self.events, [("hold", True), ("job", "x"), ("hold", False)])

    def test_a_failing_hook_is_logged(self):
        with mock.patch("utils.idle_shutdown.subprocess.run", side_effect=OSError("no sh")), \
                self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            self.job()("x")


class ShutdownTest(unittest.TestCase):
    def setUp(self):
        self.shutdown = shutdown.ShutdownFarewell()

    def farewell(self):
        self.shown.append(threading.get_ident())
        raise SystemExit  # stands in for the shell killing PyUI

    def test_checkpoint_does_nothing_until_requested(self):
        self.shown = []
        self.shutdown.arm(self.farewell)
        self.shutdown.checkpoint()
        self.assertEqual(self.shown, [])

    def test_request_shows_the_farewell_on_the_ui_thread_once(self):
        self.shown = []
        self.shutdown.arm(self.farewell)
        self.shutdown._note_request(None, None)
        other = threading.Thread(target=self.shutdown.checkpoint)
        other.start()
        other.join()
        self.assertEqual(self.shown, [])  # not the UI thread
        with self.assertRaises(SystemExit):
            self.shutdown.checkpoint()
        self.assertEqual(self.shown, [threading.get_ident()])
        self.shutdown.checkpoint()  # the UI thread was released: never again
        self.assertEqual(len(self.shown), 1)

    def test_arm_after_the_request_shows_it_at_once(self):
        self.shown = []
        self.shutdown._note_request(None, None)
        with self.assertRaises(SystemExit):
            self.shutdown.arm(self.farewell)
        self.assertEqual(len(self.shown), 1)

    def test_a_failing_farewell_is_logged_then_waits(self):
        self.shutdown._note_request(None, None)
        self.shutdown._ui_thread = threading.get_ident()
        self.shutdown._show_farewell = mock.Mock(side_effect=RuntimeError("no display"))
        with mock.patch("utils.shutdown.signal.pause", side_effect=SystemExit, create=True), \
                self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"), self.assertRaises(SystemExit):
            self.shutdown.checkpoint()

    def test_listen_handles_sigurg(self):
        with mock.patch("utils.shutdown.signal.signal") as handler, \
                mock.patch.object(shutdown.signal, "SIGURG", 23, create=True):
            self.shutdown.listen()
        number, function = handler.call_args[0]
        self.assertEqual(number, 23)
        function(23, None)
        self.assertTrue(self.shutdown._requested)

    def test_a_system_without_the_signal(self):
        """The desktop version on Windows."""
        with mock.patch.object(shutdown, "signal", SimpleNamespace(signal=mock.Mock())) as signals:
            self.shutdown.listen()
        signals.signal.assert_not_called()

    def test_arm_sets_the_wakeup_fd(self):
        self.shown = []
        with mock.patch("utils.shutdown.signal.set_wakeup_fd") as set_fd:
            self.shutdown.arm(self.farewell, wakeup_fd=7)
        set_fd.assert_called_once_with(7, warn_on_full_buffer=False)

    def test_the_holder_hands_out_what_init_set(self):
        saved = shutdown.Shutdown.get_shutdown()
        self.addCleanup(shutdown.Shutdown.init, saved)
        self.assertIsInstance(saved, shutdown.ShutdownFarewell)  # ready before anyone calls init
        shutdown.Shutdown.init(self.shutdown)
        self.assertIs(shutdown.Shutdown.get_shutdown(), self.shutdown)


class AudioReopenSignalTest(unittest.TestCase):
    def setUp(self):
        self.signal = audio_reopen_signal.AudioReopenSignal()
        if not hasattr(os, "set_blocking"):  # Windows before Python 3.12
            patcher = mock.patch.object(os, "set_blocking", lambda fd, blocking: None, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_listen_reopens_on_each_request_on_a_thread(self):
        reopened = []
        with mock.patch("utils.audio_reopen_signal.signal.signal") as handler, \
                mock.patch.object(audio_reopen_signal.signal, "SIGWINCH", 28, create=True):
            self.signal.listen(lambda: reopened.append(threading.current_thread().name))
            self.signal.listen(lambda: None)  # a second call is ignored
        self.assertEqual(handler.call_count, 1)
        number, function = handler.call_args[0]
        self.assertEqual(number, 28)
        function(28, None)
        deadline = time.monotonic() + 2
        while not reopened and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(reopened, ["AudioReopen"])

    def test_a_system_without_the_signal(self):
        """The desktop version on Windows."""
        with mock.patch.object(audio_reopen_signal, "signal", SimpleNamespace(signal=mock.Mock())) as signals:
            self.signal.listen(lambda: None)
        signals.signal.assert_not_called()

    def test_a_failing_reopen_is_logged_and_the_thread_keeps_serving(self):
        calls = []

        def reopen():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("busy")

        with mock.patch("utils.audio_reopen_signal.signal.signal") as handler, \
                mock.patch.object(audio_reopen_signal.signal, "SIGWINCH", 28, create=True), \
                self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            self.signal.listen(reopen)
            function = handler.call_args[0][1]
            function(28, None)
            deadline = time.monotonic() + 2
            while not calls and time.monotonic() < deadline:
                time.sleep(0.01)
        function(28, None)
        deadline = time.monotonic() + 2
        while len(calls) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(len(calls), 2)


class NativeAppTest(unittest.TestCase):
    def setUp(self):
        self.folder = TestSupport.temp_dir(self) / "MyApp"
        (self.folder / "myapp_pkg").mkdir(parents=True)
        (self.folder / "myapp_pkg" / "__init__.py").write_text("")
        (self.folder / "myapp_pkg" / "helper.py").write_text("VALUE = 'helped'\n")
        (self.folder / "myapp_entry.py").write_text(
            "import myapp_pkg.helper\n"
            "CALLS = []\n"
            "def start(**kwargs):\n"
            "    import builtins\n"
            "    builtins._pyui_test_native_call = (kwargs, myapp_pkg.helper.VALUE)\n"
            "def broken(**kwargs):\n"
            "    raise RuntimeError('app bug')\n")
        self.messages = []
        for target, value in (("apps.native_app.Display.clear_cache", lambda include_fonts=True: None),
                              ("apps.native_app.Display.display_message", lambda text, ms=0: self.messages.append(text)),
                              ("apps.native_app.Controller.clear_input_queue", lambda: None),
                              ("apps.native_app.NativeApp._trim_heap", lambda app: None)):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        import builtins
        self.addCleanup(lambda: builtins.__dict__.pop("_pyui_test_native_call", None))

    def test_runs_the_entry_point_then_unloads_the_app(self):
        import builtins
        native_app.NativeApp().run(str(self.folder), "myapp_entry:start", game_id=7)
        self.assertEqual(builtins._pyui_test_native_call, ({"game_id": 7}, "helped"))
        for name in ("myapp_entry", "myapp_pkg", "myapp_pkg.helper"):
            self.assertNotIn(name, sys.modules)
        self.assertNotIn(str(self.folder), sys.path)
        self.assertEqual(self.messages, [])

    def test_a_failing_app_shows_a_message_and_is_unloaded_too(self):
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            native_app.NativeApp().run(str(self.folder), "myapp_entry:broken")
        self.assertEqual(self.messages, ["The app stopped after an error."])
        self.assertNotIn("myapp_entry", sys.modules)
        self.assertNotIn(str(self.folder), sys.path)

    def test_comes_from(self):
        module = mock.Mock(__file__=os.path.join("/a", "b", "c.py"), __path__=None)
        self.assertTrue(native_app.NativeApp()._comes_from(module, os.path.join("/a", "b") + os.sep))
        self.assertFalse(native_app.NativeApp()._comes_from(module, os.path.join("/x") + os.sep))
        package = mock.Mock(__file__=None, __path__=[os.path.join("/a", "pkg")])
        self.assertTrue(native_app.NativeApp()._comes_from(package, os.path.join("/a") + os.sep))

    @unittest.skipUnless(sys.platform.startswith("linux"), "malloc_trim is looked up in the running C library")
    def test_trim_heap_never_raises(self):
        native_app.NativeApp()._trim_heap()


class ScriptAppTest(unittest.TestCase):
    class FakeListener:
        instances = []
        bind_error = None

        def __init__(self, port, hosted=False):
            self.port, self.hosted, self.stopped = port, hosted, False
            ScriptAppTest.FakeListener.instances.append(self)

        def bind(self):
            if ScriptAppTest.FakeListener.bind_error:
                raise ScriptAppTest.FakeListener.bind_error

        def stop(self):
            self.stopped = True

        def start(self, until):
            deadline = time.monotonic() + 10
            while not until() and time.monotonic() < deadline:
                time.sleep(0.01)

    def setUp(self):
        ScriptAppTest.FakeListener.instances = []
        ScriptAppTest.FakeListener.bind_error = None
        TestSupport.use_pyui_config(self, {"realtimeMessagePort": 50980})
        for target, value in (("apps.script_app.RealtimeMessageNetworkListener", ScriptAppTest.FakeListener),
                              ("apps.script_app.Controller.clear_input_queue", lambda: None)):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_run_command_returns_the_exit_status_with_the_hosted_flag_set(self):
        out = TestSupport.temp_dir(self) / "env.txt"
        code = f"import os; open({str(out)!r}, 'w').write(os.environ.get('PYUI_HOSTS_MESSAGES', '')); raise SystemExit(3)"
        self.assertEqual(ScriptApp().run_command([sys.executable, "-c", code]), 3)
        self.assertEqual(out.read_text(), "1")
        self.assertEqual(ScriptApp.HOSTED_ENV, "PYUI_HOSTS_MESSAGES")
        self.assertTrue(ScriptAppTest.FakeListener.instances[0].hosted)

    def test_without_a_port_nothing_runs(self):
        TestSupport.use_pyui_config(self, {"realtimeMessagePort": None})
        self.assertIsNone(ScriptApp().run_command([sys.executable, "-c", "raise SystemExit(1)"]))
        self.assertEqual(ScriptAppTest.FakeListener.instances, [])

    def test_a_taken_port_runs_nothing(self):
        ScriptAppTest.FakeListener.bind_error = OSError("in use")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            self.assertIsNone(ScriptApp().run_command([sys.executable, "-c", "raise SystemExit(1)"]))
        self.assertTrue(ScriptAppTest.FakeListener.instances[0].stopped)

    def test_run_goes_through_the_cfw_runner(self):
        runner = TestSupport.temp_dir(self) / "run_app_in_pyui.sh"
        runner.write_text("")
        TestSupport.use_pyui_config(self, {"realtimeMessagePort": 50980, "launchInPyUiCmd": str(runner)})
        with mock.patch.object(ScriptApp, "_host", return_value=0) as host, \
                mock.patch("menus.main_menu.MainMenu.check_for_boxart_resizing") as resize:
            self.assertTrue(ScriptApp().run("/apps/X", "launch.sh", "--flag"))
        self.assertEqual(host.call_args[0], (["sh", str(runner), "/apps/X", "launch.sh", "--flag"], "launch.sh"))
        resize.assert_called_once()

    def test_run_without_a_runner_or_a_port(self):
        TestSupport.use_pyui_config(self, {"launchInPyUiCmd": ""})
        self.assertFalse(ScriptApp().run("/apps/X", "launch.sh"))
        runner = TestSupport.temp_dir(self) / "runner.sh"
        runner.write_text("")
        TestSupport.use_pyui_config(self, {"launchInPyUiCmd": str(runner), "realtimeMessagePort": None})
        self.assertFalse(ScriptApp().run("/apps/X", "launch.sh"))

    def test_launcher_environment_is_the_parents(self):
        environ = b"A=1\0PATH=/bin\0BROKEN\0"
        with mock.patch("builtins.open", mock.mock_open(read_data=environ)):
            self.assertEqual(ScriptApp()._launcher_environment(), {"A": "1", "PATH": "/bin"})
        with mock.patch("builtins.open", side_effect=OSError()):
            self.assertEqual(ScriptApp()._launcher_environment(), dict(os.environ))


class SdlBackendTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(sdl_backend.SdlBackend.init, sdl_backend.SdlBackend.get_backend())
        sdl_backend.SdlBackend.init(None)
        self.addCleanup(sdl2.SDL_Quit)

    def choose(self):
        return sdl_backend.SdlBackendChoice().choose()

    def open_window(self):
        sdl_backend.SdlBackend.init(self.choose())
        backend = sdl_backend.SdlBackend.get_backend()
        backend.init()
        window = backend.Window("test", (64, 48), flags=sdl2.SDL_WINDOW_HIDDEN)
        renderer = backend.Renderer(window, flags=sdl2.SDL_RENDERER_SOFTWARE)
        return window, renderer

    def test_direct_backend_from_the_environment(self):
        with mock.patch.dict(os.environ, {"PYUI_SDL_BACKEND": "direct"}):
            window, renderer = self.open_window()
        self.assertEqual(sdl_backend.SdlBackend.get_backend().NAME, "direct")
        self.assertEqual(type(window).__module__, "display.sdl_backend_direct")
        self.assertIsNotNone(renderer)

    def test_ext_backend_from_the_environment(self):
        with mock.patch.dict(os.environ, {"PYUI_SDL_BACKEND": "ext"}):
            window, _ = self.open_window()
        self.assertEqual(sdl_backend.SdlBackend.get_backend().NAME, "ext")
        self.assertTrue(type(window).__module__.startswith("sdl2.ext"))

    def test_the_device_chooses_without_the_variable(self):
        TestSupport.use_device(self, mock.Mock(**{"get_sdl_backend.return_value": "direct"}))
        with mock.patch.dict(os.environ, {"PYUI_SDL_BACKEND": ""}):
            self.assertEqual(self.choose().NAME, "direct")

    def test_errors(self):
        with mock.patch.dict(os.environ, {"PYUI_SDL_BACKEND": "metal"}), self.assertRaises(ValueError):
            self.choose()
        TestSupport.use_device(self, None)
        with mock.patch.dict(os.environ, {"PYUI_SDL_BACKEND": ""}), self.assertRaises(RuntimeError):
            self.choose()

    def test_direct_backend_reports_sdl_errors(self):
        from display.sdl_backend_direct import SdlBackendDirect
        with mock.patch("display.sdl_backend_direct.sdl2.SDL_CreateWindow", return_value=None), \
                mock.patch("display.sdl_backend_direct.sdl2.SDL_GetError", return_value=b"no display"):
            with self.assertRaises(RuntimeError) as raised:
                SdlBackendDirect().Window("t", (8, 8), flags=0)
        self.assertIn("no display", str(raised.exception))

    def test_nothing_is_held_until_display_sets_it(self):
        self.assertIsNone(sdl_backend.SdlBackend.get_backend())


class ProgressRendererTest(unittest.TestCase):
    def test_one_shared_renderer(self):
        self.assertIsInstance(Progress.get_renderer(), ProgressRenderer)
        self.assertIs(Progress.get_renderer(), Progress.get_renderer())

    def test_the_holder_hands_out_what_init_set(self):
        self.addCleanup(Progress.init, Progress.get_renderer())
        renderer = ProgressRenderer()
        Progress.init(renderer)
        self.assertIs(Progress.get_renderer(), renderer)

    def test_percent_from_counts(self):
        percent = Progress.get_renderer().percent_from_counts
        self.assertEqual(percent(1, 4), 25)
        self.assertEqual(percent(9, 4), 100)
        for current, total in ((1, 0), (1, None), ("x", 4), (1, float("nan")), (1, -3)):
            with self.subTest(current=current, total=total):
                self.assertIsNone(percent(current, total))

    def test_reading_works_out_its_percent(self):
        self.assertEqual(ProgressReading("x", current=3, total=6).percent, 50)
        self.assertEqual(ProgressReading("x", percent=10, current=3, total=6).percent, 10)
        self.assertIsNone(ProgressReading("x", current=3, total=0).percent)

    def test_defaults(self):
        self.assertEqual(progress_renderer.ProgressRenderer.DEFAULT_LOADING_PREFIX, "app_loading")
        self.assertEqual(progress_renderer.ProgressRenderer._DEFAULT_PERCENT, {"x": 0.5, "y": 0.62})
        self.assertEqual((progress_renderer.ProgressRenderer._DEFAULT_PRIMARY_Y, progress_renderer.ProgressRenderer._DEFAULT_AUX_Y), (0.25, 0.8))


class RomSelectOptionsBuilderTest(unittest.TestCase):
    def test_one_shared_builder(self):
        Holder = rom_select_options_builder.RomSelectOptions
        first = Holder.get_builder()
        self.assertIsInstance(first, rom_select_options_builder.RomSelectOptionsBuilder)
        self.assertIs(Holder.get_builder(), first)

    def test_the_holder_hands_out_what_init_set(self):
        Holder = rom_select_options_builder.RomSelectOptions
        self.addCleanup(Holder.init, Holder.get_builder())
        builder = rom_select_options_builder.RomSelectOptionsBuilder()
        Holder.init(builder)
        self.assertIs(Holder.get_builder(), builder)

    def test_the_device_is_read_on_first_use(self):
        # The shared builder is made when the module loads, before any device exists.
        TestSupport.use_device(self, None)
        builder = rom_select_options_builder.RomSelectOptionsBuilder()
        roms = str(TestSupport.temp_dir(self))
        TestSupport.use_device(self, mock.Mock(**{"get_roms_dir.return_value": roms}))
        self.assertIs(builder.rom_utils, builder.rom_utils)
        self.assertEqual(builder.rom_utils.roms_path, roms)


class RomsListSortTest(unittest.TestCase):
    def test_sort_key_moves_articles_when_asked(self):
        with mock.patch("menus.games.utils.roms_list_manager.UserConfig.get_ignore_articles_when_sorting", return_value=True):
            self.assertEqual(roms_list_manager.RomNameSort().key_for("The Game"), "game, the")
            self.assertEqual(roms_list_manager.RomNameSort().key_for("An Apple"), "apple, an")
            self.assertEqual(roms_list_manager.RomNameSort().key_for("Theatre"), "theatre")
        with mock.patch("menus.games.utils.roms_list_manager.UserConfig.get_ignore_articles_when_sorting", return_value=False):
            self.assertEqual(roms_list_manager.RomNameSort().key_for("The Game"), "the game")

    def test_entry_sort_key(self):
        with mock.patch("menus.games.utils.roms_list_manager.UserConfig.get_ignore_articles_when_sorting", return_value=False):
            self.assertEqual(RomsListEntry("/r/GB/Zelda.gb", "GB").get_sort_key(), "zelda.gb")
            self.assertEqual(RomsListEntry("/r/GB/z.gb", "GB", "Alpha").get_sort_key(), "alpha")

    def test_resolved_path(self):
        folder = TestSupport.temp_dir(self)
        resolver = roms_list_manager.RomPathResolver()
        self.assertEqual(resolver.resolve(str(folder / "a" / ".." / "b.gb")), str((folder / "b.gb").resolve()))

    def test_resolved_paths_are_kept_for_every_list_and_capped(self):
        Resolver = roms_list_manager.RomPathResolver
        self.addCleanup(Resolver._resolved.clear)
        with mock.patch.object(roms_list_manager.Path, "resolve", return_value=Path("/resolved")) as resolve:
            Resolver().resolve("/x.gb")
            Resolver().resolve("/x.gb")
        resolve.assert_called_once()
        with mock.patch.object(Resolver, "MAX_KEPT", 2):
            for name in ("/a", "/b", "/c"):
                Resolver().resolve(name)
            self.assertLessEqual(len(Resolver._resolved), 2)


class ConstsTest(unittest.TestCase):
    def test_screen_names(self):
        self.assertEqual((consts.Consts.COLLECTIONS, consts.Consts.FAVORITES, consts.Consts.GAME_SELECT, consts.Consts.RECENTS, consts.Consts.GAME_SWITCHER),
                         ("Collections", "Favorites", "GameSelect", "Recents", "GameSwitcher"))


class LoadingScreenTest(unittest.TestCase):
    """Loading screens drawn with a theme's own art, or as a bar."""

    def start(self, loading=None, art=("app_loading_bg", *(f"app_loading_{n:02d}" for n in range(1, 6))), mode=None):
        theme = {} if loading is None else {"loadingScreens": loading}
        if mode is not None:
            theme["themedLoadingScreens"] = mode
        self.ui = HeadlessUi(self, theme=theme)
        self.skin = self.ui.theme_dir / "skin"
        for shipped in self.skin.glob("app_loading*"):
            shipped.rename(shipped.with_suffix(".hidden"))
            self.addCleanup(shipped.with_suffix(".hidden").rename, shipped)
        for name in art:
            shutil.copy(self.skin / "icon-folder.png", self.skin / f"{name}.png")
            self.addCleanup((self.skin / f"{name}.png").unlink)
        self.renderer = ProgressRenderer()
        return self.renderer

    def draw(self, **reading):
        self.renderer.render_progress(ProgressReading("Working", **reading))
        return [name for name in self.ui.images() if name.startswith(("app_loading", "spin"))]

    def test_each_part_of_the_way_has_its_frame(self):
        self.start(loading={})
        for percent, frame in ((0, 1), (24, 1), (25, 2), (50, 3), (89, 4), (90, 5), (100, 5)):
            self.assertEqual(self.draw(percent=percent), ["app_loading_bg.png", f"app_loading_{frame:02d}.png"])
        self.assertLessEqual({"Working", "100%"}, set(self.ui.texts()))
        self.assertEqual(self.draw(), ["app_loading_bg.png"])
        self.assertNotIn("%", "".join(self.ui.texts()))

    def test_lines_below(self):
        self.start(loading={})
        self.draw(percent=5, bottom_text="Below")
        self.assertIn("Below", self.ui.texts())
        self.draw(percent=5, show_percent=False, bottom_lines=("One", "", "Two"))
        self.assertLessEqual({"One", "Two"}, set(self.ui.texts()))
        self.assertNotIn("5%", self.ui.texts())

    def test_the_themes_percent(self):
        self.start(loading={"percent": {"x": 0.1, "y": 0.2, "color": "#FF0000", "fontSize": 0.1}})
        with mock.patch.object(Display, "render_text_using_font", return_value=(0, 0)) as text:
            self.draw(percent=5)
        self.assertIn(("5%", 64, 96, (255, 0, 0)), [call.args[1:5] for call in text.call_args_list])
        self.assertIs(self.renderer._custom_percent_font(48), self.renderer._custom_percent_font(48))
        with mock.patch.object(Theme, "get_font", return_value="gone.ttf"):
            self.assertIsNone(self.renderer._custom_percent_font(48))
        with mock.patch.object(Theme, "get_font", side_effect=OSError):
            self.assertIsNone(self.renderer._custom_percent_font(48))
        Theme._data["loadingScreens"]["percent"] = {"x": "wide", "fontSize": "big"}
        self.draw(percent=5)
        self.assertIn("5%", self.ui.texts())

    def test_when_the_art_is_used(self):
        self.start()
        self.assertEqual(self.draw(percent=5), [])
        self.assertIn("5%", self.ui.texts())
        Theme._data["themedLoadingScreens"] = "Always"
        self.assertTrue(self.draw(percent=5))
        for loading, themed in (({"useThemedArt": False}, False), ({"screens": {"optimizeArt": {"useThemedArt": False}}}, False),
                                ({"loadingPrefix": "gone"}, False), ({"loadingPrefix": ""}, False), ({}, True)):
            Theme._data["loadingScreens"] = loading
            self.assertEqual(bool(self.draw(percent=5, loading_screen="optimizeArt")), themed, loading)
        Theme._data["themedLoadingScreens"] = "Off"
        self.assertEqual(self.draw(percent=5), [])
        Theme._data["themedLoadingScreens"] = "nonsense"
        self.assertEqual(self.renderer.loading_mode(), progress_renderer.LoadingScreensMode.THEME_DEFAULT)

    def test_a_run_asks_once_whether_there_is_art(self):
        self.start(loading={})
        self.assertTrue(self.renderer.begin_progress_run("optimizeArt"))
        Theme._data["themedLoadingScreens"] = "Off"
        self.assertTrue(self.renderer.is_themed_loading_screen("optimizeArt"))
        self.assertFalse(self.renderer.begin_progress_run("optimizeArt"))

    def test_too_few_frames_are_no_art(self):
        self.start(loading={}, art=("app_loading_bg", "app_loading_01", "app_loading_02"))
        self.assertEqual(self.draw(percent=5), [])

    def test_art_by_another_name(self):
        self.start(loading={}, art=("spin_merged", *(f"spin_{n:02d}" for n in range(1, 6)), "other_bg"))
        self.assertEqual(self.renderer.detect_loading_prefix(), "spin")
        self.assertEqual(self.draw(percent=5), ["spin_01.png"])
        self.assertEqual(self.draw(), ["spin_merged.png"])
        self.assertIsNone(self.renderer.detect_loading_prefix(theme_path="gone"))
        self.assertIsNone(self.renderer.detect_loading_prefix(theme_path=str(self.ui.root)))
        self.assertIsNone(self.renderer.detect_loading_prefix(theme_obj=object()))

    def test_scanning(self):
        renderer = self.start(loading={})
        self.assertEqual(len(renderer.scan_loading_art("app_loading")["frames"]), 5)
        for prefix, options in ((None, {}), ("app_loading", {"theme_path": "gone"}), ("app_loading", {"theme_path": str(self.ui.root)}),
                                ("app_loading", {"theme_obj": object()})):
            self.assertFalse(renderer.art_is_usable(renderer.scan_loading_art(prefix, **options)))
        self.assertFalse(renderer.art_is_usable(None))
        self.assertFalse(renderer.has_complete_frame_set({}, None))

    def test_the_skin_folder(self):
        root = TestSupport.temp_dir(self)
        renderer = ProgressRenderer()
        self.assertIsNone(renderer._skin_folder(str(root), 640, 480))
        for name in ("skin", "skin_640_480", "skin_640x480", "chosen"):
            (root / name).mkdir()
            chooser = mock.Mock(_get_asset_folder=mock.Mock(return_value="chosen"))
            self.assertEqual(os.path.basename(renderer._skin_folder(str(root), 640, 480, chooser if name == "chosen" else None)), name)
        broken = mock.Mock(_get_asset_folder=mock.Mock(side_effect=OSError))
        self.assertEqual(os.path.basename(renderer._skin_folder(str(root), 640, 480, broken)), "skin_640x480")

    def test_choosing_a_frame(self):
        renderer = ProgressRenderer()
        frames = ["b", "a", "c"]
        for percent, expected in ((-5, "a"), (30, "b"), (500, "c"), (None, None), ("x", None), (float("nan"), None)):
            self.assertEqual(renderer.choose_frame({"frames": frames}, percent), expected)
        self.assertIsNone(renderer.choose_frame({"frames": ["a"]}, 5))
        self.assertIsNone(renderer.choose_frame({"frames": None}, 5))
        self.assertEqual([renderer.frame_thresholds(n) for n in (None, 1, 2, 9)], [(), (), (0, 25), (0, 25, 50, 75, 90)])

    def test_options_of_one_screen_win(self):
        resolve = ProgressRenderer().resolve_loading_options
        loading = {"loadingPrefix": "spin", "percent": {"x": 0.1, "y": 0.2}, "screens": {"a": {"loadingPrefix": "turn", "percent": {"y": 0.9}}, "b": 1}}
        for screen, prefix, y in ((None, "spin", 0.2), ("a", "turn", 0.9), ("b", "spin", 0.2)):
            options = resolve(loading, screen)
            self.assertEqual((options["loadingPrefix"], options["percent"], options["prefixDeclared"]), (prefix, {"x": 0.1, "y": y}, True))
        self.assertEqual(resolve(None), {"loadingPrefix": "app_loading", "useThemedArt": True, "percent": {"x": 0.5, "y": 0.62}, "prefixDeclared": False})
        self.assertEqual([ProgressRenderer().read_loading_config(data) for data in ({"loadingScreens": {"a": 1}}, {"loadingScreens": 1}, 5)],
                         [{"a": 1}, {}, {}])
        self.assertEqual([ProgressRenderer().theme_declares_loading(d) for d in ({"loadingScreens": {}}, {}, None)], [True, False, False])

    def test_the_bar(self):
        self.start(loading=None)
        for percent, lit in ((None, 0), (50, 5), (100, 10)):
            self.renderer.render_legacy_progress(ProgressReading("Working", percent=percent, bottom_text="Below"))
            fill = self.renderer.bar_colors()[0]
            boxes = self.ui.draws("box")
            self.assertAlmostEqual(len([box for box in boxes if fill in box]) / len(boxes), lit / 10, delta=0.1)
            self.assertLessEqual({"Working", "Below", f"{percent or 0}%"}, set(self.ui.texts()))

    def test_colours(self):
        renderer = self.start()
        self.assertEqual(renderer.dim_track((100, 200, 0)), (35, 70, 0))
        self.assertEqual(renderer.normalize_color([1, 2, 3]), (1, 2, 3))
        for bad in ((1, 2), (1, 2, 300)):
            with self.assertRaises(ValueError):
                renderer.normalize_color(bad)
        self.assertEqual(renderer._percent_color((1, 2, 3)), (1, 2, 3))
        self.assertEqual(renderer._percent_color((1, 2)), (255, 255, 255))
        self.assertEqual(renderer._percent_color(None), renderer.screen_text_color())
        with mock.patch.object(Theme, "text_color", side_effect=KeyError):
            self.assertEqual(renderer.bar_colors(), ((255, 255, 255), (128, 128, 128)))
            self.assertEqual(renderer._percent_color(None), (255, 255, 255))


class RealtimeListenerTest(unittest.TestCase):
    """The socket scripts send messages to. Linux keeps it in the abstract namespace; here it is a stand-in."""

    def setUp(self):
        self.ui = HeadlessUi(self)
        self.listener = realtime_message_network_listener.RealtimeMessageNetworkListener(50980, hosted=True)
        patcher = mock.patch.object(self.listener, "_write_to_file")
        self.written = patcher.start()
        self.addCleanup(patcher.stop)

    def serve(self, *connections):
        """Run it with these clients, then nobody until EXIT_APP or stop."""
        server = mock.Mock()
        waiting = list(connections)

        def accept():
            if waiting:
                return waiting.pop(0), ""
            for thread in self.listener.threads:
                thread.join(5)
            if self.listener.message_queue.empty():
                self.listener.stop_event.set()
            raise socket.timeout()
        server.accept.side_effect = accept
        with mock.patch.object(realtime_message_network_listener.socket, "AF_UNIX", 1, create=True), \
                mock.patch.object(realtime_message_network_listener.socket, "socket", return_value=server):
            self.listener.start()
        return server

    def client(self, *chunks):
        connection = mock.MagicMock()
        connection.recv.side_effect = [*chunks, b""]
        return connection

    def test_messages_are_shown(self):
        server = self.serve(self.client(b'{"cmd": "MESSAGE", "args"', b': ["Hello", "you"]}\n{"cmd":"EXIT_APP"}\n'))
        self.assertIn("Hello you", self.ui.seen_texts())
        server.bind.assert_called_once_with("\0" "50980")
        server.close.assert_called_once_with()
        self.written.assert_called_once_with("Listening on port 50980")

    def test_a_client_that_fails(self):
        connection = self.client()
        connection.recv.side_effect = OSError("gone")
        with self.assertLogs("pyui-tests", "ERROR"):
            self.serve(connection)

    def test_stopping(self):
        self.listener.server_socket = mock.Mock(**{"close.side_effect": OSError})
        self.listener.stop()
        self.assertTrue(self.listener.stop_event.is_set())
        self.listener.hosted = False
        with mock.patch.object(Display, "deinit_display") as deinit, self.assertRaises(SystemExit):
            self.listener.stop()
        deinit.assert_called_once_with()

    def test_it_ends_when_the_script_does(self):
        self.listener.server_socket = mock.Mock(**{"accept.side_effect": socket.timeout})
        self.listener.start(until=mock.Mock(side_effect=[False, True]))
        self.listener.stop_event.clear()
        self.listener.server_socket.accept.side_effect = KeyboardInterrupt
        self.listener.start()

    def test_the_bar_is_the_renderers(self):
        with mock.patch.object(ProgressRenderer, "render_percentage_bar") as bar:
            self.listener._render_percentage_bar(5)
        bar.assert_called_once_with(5)

    def test_what_it_listens_on_is_written_down(self):
        folder = TestSupport.temp_dir(self)
        listener = realtime_message_network_listener.RealtimeMessageNetworkListener(1)
        with mock.patch.object(realtime_message_network_listener, "__file__", str(folder / "a" / "b" / "c.py")):
            listener._write_to_file("text")
            self.assertEqual((folder / "realtime_message_network_listener.txt").read_text(), "text")
        with mock.patch.object(Path, "open", side_effect=OSError), self.assertLogs("pyui-tests", "ERROR"):
            listener._write_to_file("text")


class ButtonListenerTest(unittest.TestCase):
    def test_buttons_are_printed_until_it_is_ended(self):
        controller = mock.Mock(**{"get_input.side_effect": [None, KeyboardInterrupt]})
        TestSupport.use_device(self, mock.Mock(**{"get_controller_interface.return_value": controller}))
        with self.assertRaises(KeyboardInterrupt):
            ButtonListener().start()
        controller.print_key_state_changes.assert_called_once_with()

if __name__ == "__main__":
    unittest.main()
