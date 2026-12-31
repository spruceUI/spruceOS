"""The menus loaded in the background after the first frame: which ones, and that it is safe."""
import ast
import unittest
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

from menus.menu_preloader import MenuPreloader


class PyUiImports:
    """What PyUI's modules import from each other, read from their source."""

    FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)

    def path(self, module):
        return TestSupport.MAIN_UI / (module.replace(".", "/") + ".py")

    def modules(self):
        root = TestSupport.MAIN_UI
        return [".".join(path.relative_to(root).with_suffix("").parts) for path in root.rglob("*.py")]

    def on_load(self, module):
        return self._imports(module, lambda node, inside: not inside)

    def on_demand(self, module):
        return self._imports(module, lambda node, inside: inside)

    def _imports(self, module, wanted):
        names = set()

        def visit(node, inside):
            for child in ast.iter_child_nodes(node):
                if wanted(child, inside):
                    if isinstance(child, ast.Import):
                        names.update(alias.name for alias in child.names)
                    elif isinstance(child, ast.ImportFrom):
                        names.add(child.module)
                        names.update(f"{child.module}.{alias.name}" for alias in child.names)
                visit(child, inside or isinstance(child, self.FUNCTIONS))

        visit(ast.parse(self.path(module).read_text(encoding="utf-8")), False)
        return sorted(name for name in names if self.path(name).is_file())

    def loaded_with(self, modules):
        loaded, waiting = set(), list(modules)
        while waiting:
            module = waiting.pop()
            if module not in loaded:
                loaded.add(module)
                waiting.extend(self.on_load(module))
        return loaded

    def cycle(self):
        """The first import cycle found, as a list of modules; None when there is none."""
        done = set()

        def visit(module, path):
            if module in path:
                return path[path.index(module):] + [module]
            if module in done:
                return None
            for imported in self.on_load(module):
                found = visit(imported, path + [module])
                if found:
                    return found
            done.add(module)
            return None

        return next(filter(None, (visit(module, []) for module in self.modules())), None)


class MenuPreloaderTest(unittest.TestCase):
    # Loaded on demand for good: one-off work, not a menu someone waits for.
    NOT_PRELOADED = {"games.utils.box_art_resizer"}

    def test_the_modules_exist(self):
        for module in MenuPreloader.MODULES:
            self.assertTrue(PyUiImports().path(module).is_file(), module)

    def test_every_menu_and_view_opened_on_demand_is_preloaded(self):
        imports = PyUiImports()
        preloaded = imports.loaded_with(("mainui",) + MenuPreloader.MODULES)
        for module in ("menus.main_menu", "views.view_creator", "menus.settings.settings_menu", "menus.games.roms_menu_common"):
            self.assertEqual(set(imports.on_demand(module)) - preloaded - self.NOT_PRELOADED, set(), module)

    def test_no_import_cycles(self):
        # In a cycle, a menu opened during the preload could get a half-loaded module.
        self.assertIsNone(PyUiImports().cycle())

    def setUp(self):
        patcher = mock.patch.object(MenuPreloader, "finished", False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_loads_each_in_order(self):
        with mock.patch("menus.menu_preloader.importlib.import_module") as load:
            load.side_effect = lambda module: self.assertFalse(MenuPreloader.finished)
            MenuPreloader().preload()
        self.assertTrue(MenuPreloader.finished)
        self.assertEqual([call.args[0] for call in load.call_args_list], list(MenuPreloader.MODULES))

    def test_goes_on_after_one_that_fails(self):
        def load(module):
            if module == MenuPreloader.MODULES[0]:
                raise ImportError("damaged file")

        with mock.patch("menus.menu_preloader.importlib.import_module", side_effect=load) as load_module:
            with self.assertLogs(TestSupport.LOGGER_NAME, level="WARNING") as logs:
                MenuPreloader().preload()
        self.assertEqual(load_module.call_count, len(MenuPreloader.MODULES))
        self.assertTrue(MenuPreloader.finished)
        self.assertIn(MenuPreloader.MODULES[0], logs.output[0])


if __name__ == "__main__":
    unittest.main()
