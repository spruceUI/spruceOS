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
from menus.games.utils.roms_list_manager import RomsListEntry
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
