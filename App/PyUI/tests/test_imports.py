"""Every PyUI module imports: catches a name that moved without its callers following."""
import importlib
import os
import unittest

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())


class ImportTest(unittest.TestCase):
    # Optional libraries some modules need that a test host may not have.
    OPTIONAL = {"PIL", "evdev"}
    SKIPPED_FILES = {"mainui.py"}  # imported by test_paths_and_config, which sets it up first

    def modules(self):
        root = TestSupport.MAIN_UI
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d != "__pycache__" and not d.startswith(".")]
            for name in sorted(files):
                if name.endswith(".py") and name not in self.SKIPPED_FILES:
                    relative = os.path.relpath(os.path.join(folder, name), root)[:-3]
                    yield relative.replace(os.sep, ".")

    def test_every_module_imports(self):
        imported = 0
        for module in self.modules():
            with self.subTest(module=module):
                try:
                    importlib.import_module(module)
                except ModuleNotFoundError as e:
                    if e.name not in self.OPTIONAL:
                        raise
                    continue
                except SystemExit:
                    pass
                imported += 1
        self.assertGreater(imported, 200)


if __name__ == "__main__":
    unittest.main()
