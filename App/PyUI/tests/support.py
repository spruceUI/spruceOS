"""Shared setup for PyUI's unit tests: run them from App/PyUI with

    python -m unittest discover -s tests -t .

They need only the standard library and PySDL2 (which PyUI itself needs), and run on the
desktop as well as on a Linux host.
"""
import json
import logging
import os
import shutil
import sys
import tempfile
import types
import unittest
import warnings
from pathlib import Path

if str(Path(__file__).resolve().parents[1] / "main-ui") not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "main-ui"))

# No window or sound card: SDL's dummy drivers.
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
# The one warning allowed: pysdl2-dll's notice, on import, of which SDL2 it uses.
with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message="Using SDL2 binaries from pysdl2-dll", category=UserWarning)
    import sdl2  # noqa: F401


class _LinuxOnlyModules:
    """fcntl and termios exist only on Unix. Device modules import them at the top; the
    tests never call them, so on other hosts a stand-in lets the modules load."""

    @staticmethod
    def _unavailable(*args, **kwargs):
        raise OSError("not available on this host")

    @classmethod
    def _stub_attribute(cls, attr):
        if attr.startswith("__"):
            raise AttributeError(attr)
        return cls._unavailable if attr.islower() else 0

    @classmethod
    def install(cls):
        if not hasattr(os, "O_NONBLOCK"):  # Linux's value; only used as an open() flag
            os.O_NONBLOCK = 0o4000
        for name in ("fcntl", "termios"):
            try:
                __import__(name)
            except ImportError:
                module = types.ModuleType(name)
                module.__getattr__ = cls._stub_attribute
                sys.modules[name] = module


_LinuxOnlyModules.install()


class _WarningsFailTests:
    """Fails any test during which a warning is shown, its tearDown and cleanups included.

    An "error" filter is not enough: a ResourceWarning comes from a destructor, where Python
    prints the exception and carries on. A test that expects a warning catches it with assertWarns."""

    _shown = []
    _show = staticmethod(warnings.showwarning)
    _run = unittest.TestCase.run

    @classmethod
    def _record(cls, message, category, filename, lineno, file=None, line=None):
        cls._shown.append(f"{filename}:{lineno}: {category.__name__}: {message}")
        cls._show(message, category, filename, lineno, file, line)

    @classmethod
    def _check(cls, test_case):
        shown, cls._shown[:] = list(cls._shown), []
        if shown:
            test_case.fail("warnings are not allowed (App/PyUI/AGENTS.md, rule 6):\n" + "\n".join(shown))

    @classmethod
    def install(cls):
        def run(test_case, result=None):
            test_case.addCleanup(cls._check, test_case)  # Added first, so it runs last
            with warnings.catch_warnings():
                warnings.simplefilter("always")
                return cls._run(test_case, result)

        warnings.showwarning = cls._record
        unittest.TestCase.run = run


_WarningsFailTests.install()


class TestSupport:
    """Fixtures shared by the test modules."""

    LOGGER_NAME = "pyui-tests"
    PYUI_DIR = Path(__file__).resolve().parents[1]
    MAIN_UI = PYUI_DIR / "main-ui"
    SHIPPED_PYUI_CONFIG = PYUI_DIR / "py-ui-config.json"

    @classmethod
    def logger(cls):
        """PyUI's logger, as a plain logging.Logger the tests can watch with assertLogs."""
        from utils.logger import PyUiLogger
        logger = logging.getLogger(cls.LOGGER_NAME)
        logger.setLevel(logging.DEBUG)
        if not logger.handlers:
            logger.addHandler(logging.NullHandler())
        PyUiLogger._logger = logger
        return logger

    @classmethod
    def temp_dir(cls, test_case):
        """A folder removed when test_case finishes."""
        path = Path(tempfile.mkdtemp(prefix="pyui-test-"))
        test_case.addCleanup(shutil.rmtree, path, ignore_errors=True)
        return path

    @classmethod
    def use_pyui_config(cls, test_case, overrides=None, base=None):
        """PyUiConfig loaded from a copy of the shipped py-ui-config.json (or base, a dict),
        with overrides applied, restored when test_case finishes."""
        from utils.py_ui_config import PyUiConfig
        cls.logger()
        saved = (PyUiConfig._data, PyUiConfig._config_path, PyUiConfig._current_dir)
        test_case.addCleanup(cls._restore_pyui_config, saved)
        folder = cls.temp_dir(test_case)
        path = folder / "py-ui-config.json"
        data = dict(base) if base is not None else json.loads(cls.SHIPPED_PYUI_CONFIG.read_text(encoding="utf-8"))
        data.update(overrides or {})
        path.write_text(json.dumps(data), encoding="utf-8")
        PyUiConfig.init(str(path))
        return path

    @staticmethod
    def _restore_pyui_config(saved):
        from utils.py_ui_config import PyUiConfig
        PyUiConfig._data, PyUiConfig._config_path, PyUiConfig._current_dir = saved

    @classmethod
    def use_device(cls, test_case, device):
        """Device.get_device() returns device until test_case finishes."""
        from devices.device import Device
        previous = Device._impl
        Device.init(device)
        test_case.addCleanup(Device.init, previous)
        return device

    @staticmethod
    def write_json(path, data):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return path


TestSupport.logger()
