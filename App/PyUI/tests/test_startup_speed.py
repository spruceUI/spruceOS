"""What keeps PyUI's startup short: the modules it does without, and the list of files read ahead."""
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

from menus.app.apps_list_manager import AppEntry
from menus.menu_preloader import MenuPreloader
from menus.games.utils.roms_list_manager import RomsListEntry
from devices.device_factory import DeviceFactory
from utils.prestart import Prestart
from utils.startup_files import StartupFiles


class StartupImportsTest(unittest.TestCase):
    # Slow to load on the handhelds. PySDL2's own imports are left out: a host's copy is not spruce's.
    SLOW = ("argparse", "dataclasses", "inspect", "typing", "logging.handlers", "pickle")

    def test_mainui_does_without_the_slow_modules(self):
        code = ("import sys; from unittest import mock\n"
                "slow = %r\n"
                "for name in slow: sys.modules.pop(name, None)\n"
                "for name in ('sdl2', 'sdl2.ext', 'sdl2.sdlttf', 'sdl2.sdlimage', 'sdl2.sdlmixer'): sys.modules[name] = mock.MagicMock()\n"
                "for name in slow: sys.modules.pop(name, None)\n"
                "import mainui, devices.device_common, audio.sdl2_audio_player\n"
                "print([name for name in slow if name in sys.modules])" % (self.SLOW,))
        result = subprocess.run([sys.executable, "-c", code], cwd=TestSupport.MAIN_UI, capture_output=True, text=True,
                                env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
        self.assertEqual(result.stdout.strip(), "[]", result.stderr)


class GameListImportsTest(unittest.TestCase):
    # What a game list, the first screen after every game, needs only once a button is pressed
    LATER = ("dataclasses", "urllib.request", "ssl", "email", "http.client", "concurrent.futures",
             "menus.games.game_config_menu", "menus.games.game_select_menu_popup", "menus.games.in_game_menu_listener",
             "menus.games.game_system_select_menu_popup", "utils.progress_renderer", "apps.script_app")

    def test_it_does_without_what_only_a_press_needs(self):
        code = ("import sys; from unittest import mock\n"
                "for name in ('sdl2', 'sdl2.ext', 'sdl2.sdlttf', 'sdl2.sdlimage', 'sdl2.sdlmixer'): sys.modules[name] = mock.MagicMock()\n"
                "for name in %r: sys.modules.pop(name, None)\n"
                "import mainui, menus.games.game_system_select_menu, views.image_list_view, views.text_list_view, views.grid_view\n"
                "print([name for name in %r if name in sys.modules])" % (self.LATER, self.LATER))
        result = subprocess.run([sys.executable, "-c", code], cwd=TestSupport.MAIN_UI, capture_output=True, text=True,
                                env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
        self.assertEqual(result.stdout.strip(), "[]", result.stderr)

    def test_all_of_it_is_loaded_right_after_the_first_frame(self):
        self.assertLessEqual({name for name in self.LATER if name.startswith("menus.")}, set(MenuPreloader.MODULES[:5]))


class FieldEqualityTest(unittest.TestCase):
    def test_equal_when_the_fields_are(self):
        self.assertEqual(AppEntry("a.sh"), AppEntry("a.sh", False))
        self.assertNotEqual(AppEntry("a.sh"), AppEntry("a.sh", True))
        self.assertNotEqual(AppEntry("a.sh"), ("a.sh", False))
        with self.assertRaises(TypeError):
            hash(AppEntry("a.sh"))

    def test_prints_its_fields(self):
        self.assertEqual(repr(RomsListEntry("/r/a.gb", "GB")),
                         "RomsListEntry(rom_file_path='/r/a.gb', game_system_name='GB', display_name=None)")


class PrestartTest(unittest.TestCase):
    def setUp(self):
        self.env_path = TestSupport.temp_dir(self) / "env"
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        read_end, self.pipe = os.pipe()
        self.addCleanup(os.close, self.pipe)
        self.launcher = os.fdopen(read_end, "rb")
        self.addCleanup(self.launcher.close)

    def test_a_normal_launch_does_not_wait(self):
        os.environ.pop(Prestart.ENV_VAR, None)
        meanwhile = mock.Mock()
        Prestart(pipe_fd=-1).wait(meanwhile)
        meanwhile.assert_not_called()

    def test_goes_on_with_the_launchers_environment(self):
        os.environ.update({Prestart.ENV_VAR: str(self.env_path), "EARLY_ONLY": "1", "BOTH": "early"})

        def launcher_writes(_):
            self.env_path.write_bytes(b"BOTH=a=b c\0NEW=1\0EMPTY=\0" + Prestart.ENV_VAR.encode() + b"=x\0")

        with mock.patch("utils.prestart.time.sleep", side_effect=launcher_writes) as sleep:
            Prestart(self.pipe).wait(lambda: self.assertFalse(self.env_path.exists()))
        sleep.assert_called_once()
        self.assertEqual(dict(os.environ), {"BOTH": "a=b c", "NEW": "1", "EMPTY": ""})
        self.assertEqual(self.launcher.readline(), b"started\n")


class EarlyImportTest(unittest.TestCase):
    def test_the_module_of_the_device_it_is_started_for(self):
        with mock.patch("devices.device_factory.importlib.import_module") as load:
            DeviceFactory().import_early(["mainui.py", "-device", "TRIMUI_BRICK", "-logDir", "/logs"])
        load.assert_called_once_with("devices.trimui.trim_ui_brick")

    def test_the_module_of_a_device_described_by_its_environment(self):
        with mock.patch("devices.device_factory.importlib.import_module") as load:
            DeviceFactory().import_early(["mainui.py", "-device", "ENV_VAR"])
        load.assert_called_once_with("devices.env.env_var_device")

    def test_nothing_for_another_device_or_none(self):
        with mock.patch("devices.device_factory.importlib.import_module") as load:
            for argv in (["mainui.py"], ["mainui.py", "-device"], ["mainui.py", "-device", "MIYOO_A30"], ["mainui.py", "-logDir", "TRIMUI_BRICK"]):
                DeviceFactory().import_early(argv)
        load.assert_not_called()

    def test_the_modules_exist(self):
        for module in DeviceFactory.EARLY_MODULES.values():
            self.assertTrue((TestSupport.MAIN_UI / (module.replace(".", "/") + ".py")).is_file(), module)


class StartupFilesTest(unittest.TestCase):
    def setUp(self):
        self.folder = TestSupport.temp_dir(self)
        self.list_path = self.folder / "list.txt"
        self.files = StartupFiles(str(self.list_path))
        self.maps = self.folder / "maps"
        self.maps.write_text("")
        self.files.MAPS = str(self.maps)

    def file(self, name, size=1):
        path = self.folder / name
        path.write_bytes(b"x" * size)
        return str(path)

    def loaded(self, *paths):
        modules = {str(i): SimpleNamespace(__file__=path) for i, path in enumerate(paths)}
        patcher = mock.patch("utils.startup_files.sys", SimpleNamespace(modules=modules))
        patcher.start()
        self.addCleanup(patcher.stop)

    def saved(self):
        return self.list_path.read_text(encoding="utf-8").splitlines()

    def test_lists_modules_once_and_only_files_worth_reading(self):
        small, large = self.file("a.pyc"), self.file("python", StartupFiles.MAX_BYTES + 1)
        self.loaded(small, small, large, None, str(self.folder / "gone.py"))
        self.files.save()
        self.assertEqual(self.saved(), [small])

    def test_the_compiled_file_is_what_python_reads(self):
        compiled, source = self.file("a.pyc"), self.file("a.py")
        with mock.patch("utils.startup_files.sys", SimpleNamespace(modules={"a": SimpleNamespace(__cached__=compiled, __file__=source)})):
            self.files.save()
        self.assertEqual(self.saved(), [compiled])

    def test_mapped_libraries(self):
        self.maps.write_text("7f00-7f01 r-xp 00000000 b3:04 12 /usr/lib/libc.so\n7f01-7f02 rw-p 00000000 00:00 0\n"
                             "7f02-7f03 rw-p 00000000 00:00 0 [heap]\n7f03-7f04 rw-s 00000000 00:05 9 /dev/mali0\n")
        self.assertEqual(self.files._mapped_files(), ["/usr/lib/libc.so"])
        self.files.MAPS = str(self.folder / "missing")
        self.assertEqual(self.files._mapped_files(), [])

    def test_written_only_for_a_new_file(self):
        first, second = self.file("a.pyc"), self.file("b.pyc")
        self.loaded(first, second)
        self.files.save()
        self.loaded(second)  # another menu came first
        with mock.patch.object(self.files, "_write") as write:
            self.files.save()
        write.assert_not_called()

    def test_a_new_file_joins_and_a_deleted_one_leaves(self):
        kept, new = self.file("a.pyc"), self.file("b.pyc")
        self.list_path.write_text(f"{self.folder / 'deleted.pyc'}\n{kept}\n")
        self.loaded(new)
        self.files.save()
        self.assertEqual(self.saved(), [kept, new])

    def test_no_list_was_asked_for(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(StartupFiles.ENV_VAR, None)
            files = StartupFiles()
        with mock.patch.object(files, "_loaded") as loaded:
            files.save()
        loaded.assert_not_called()

    def test_a_card_that_cannot_be_written(self):
        self.loaded(self.file("a.pyc"))
        self.files.list_path = str(self.folder / "missing" / "list.txt")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING"):
            self.files.save()


if __name__ == "__main__":
    unittest.main()
