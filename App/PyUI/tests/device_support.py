"""Any device model PyUI knows, built on a made-up filesystem: the /sys, /proc, /dev, /mnt and
other paths a device reads and writes are folders in a temporary directory, commands are
recorded rather than run, and threads are recorded rather than started.

    self.host = FakeHost(self)
    device = self.host.build("MIYOO_FLIP")
    self.host.write("/sys/class/power_supply/battery/capacity", "80")
    self.assertEqual(self.host.read_fresh(device, "get_battery_percent"), 80)
"""
import builtins
import ctypes
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
from types import SimpleNamespace
from unittest import mock

from tests.support import TestSupport

import fcntl  # after tests.support, which stands in for it off Linux

from controller.controller import Controller
from devices.aislpc.aislpc_device import AislpcPanelCalibration
from devices.darkmoss.darkmoss_common import DarkmossPanelCalibration
from devices.device import Device
from devices.device_factory import DeviceFactory
from devices.miyoo.mini.axp_test_methods import AxpTestMehthods
from devices.miyoo.mini.miyoo_mini_common import MiyooMiniCommon
from devices.miyoo.mini.og_mini_methods import OgMiniMethods
from utils.cached_exists import CachedExists
from utils.throttle import Throttle


class FakeHost:
    """The system around a device. Everything it replaces is put back when test_case ends."""

    PREFIXES = ("/sys/", "/proc/", "/dev/", "/etc/", "/mnt/", "/media/", "/userdata/", "/usr/trimui/", "/usr/miyoo/",
                "/usr/local/bin/", "/usr/bin/", "/usr/share/zoneinfo/", "/opt/muos/", "/customer/", "/config/", "/appconfigs/",
                "/storage/", "/home/ark/", "/tmp/")
    # What the ENV_VAR device cannot start without, as a launcher script would set it.
    ENV_VAR_DEVICE = {
        "SYSTEM_CFG_PATH": "/mnt/SDCARD/Saves/env-system.json", "PYUI_DEVICE_NAMES": "MODEL, FAMILY",
        "DEFAULT_CFG_PATH": str(TestSupport.MAIN_UI / "devices" / "miyoo" / "flip" / "flip-system.json"),
        "ROMS_PATH": "/mnt/SDCARD/Roms/", "FAVORITES_PATH": "/mnt/SDCARD/Saves/pyui-favorites.json",
        "RECENTS_PATH": "/mnt/SDCARD/Saves/pyui-recents.json", "APPS_CONFIG_PATH": "/mnt/SDCARD/Saves/pyui-apps.json",
        "COLLECTIONS_PATH": "/mnt/SDCARD/Collections/", "STATE_PATH": "/mnt/SDCARD/Saves/pyui-state.json",
        "SCREEN_WIDTH": "640", "SCREEN_HEIGHT": "480", "SCREEN_ROTATION": "0",
        "CONTROLLER_EVENT_PATH": "/dev/input/event5", "CONTROLLER_KEY_MAPPINGS": json.dumps([
            {"type": 1, "code": 300 + i, "value": value, "results": [{"input": name, "state": state}]}
            for i, name in enumerate(("A", "B", "X", "Y", "L1", "R1", "L2", "R2", "START", "SELECT", "MENU",
                                      "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT"))
            for value, state in ((1, "PRESS"), (0, "RELEASE"))]),
       
        "CONTROLLER_EVENT_FORMAT": "llHHi", "ROM_SETUP": "MIYOO",
    }

    # Files every device in use has, or a plausible value for each device's own.
    FILES = {
        "/dev/disp": "", "/proc/meminfo": "MemFree: 1024000 kB\nMemAvailable: 2048000 kB\n",
        "/sys/power/state": "", "/sys/power/mem_sleep": "", "/sys/class/gpio/export": "",
        "/sys/class/power_supply/battery/capacity": "50\n", "/sys/class/power_supply/battery/status": "Discharging\n",
        "/sys/class/power_supply/ac/online": "0\n", "/sys/class/power_supply/usb/online": "0\n",
        "/sys/class/power_supply/charger/online": "0\n",
        "/sys/class/power_supply/axp2202-battery/capacity": "50\n", "/sys/class/power_supply/axp2202-battery/status": "Discharging\n",
        "/sys/class/power_supply/axp2202-usb/online": "0\n",
        "/sys/class/backlight/backlight/brightness": "", "/sys/class/backlight/backlight/bl_power": "0",
        **{f"/sys/devices/virtual/disp/disp/attr/{name}": "" for name in
           ("enhance", "enhance_bright", "enhance_contrast", "enhance_saturation", "color_temperature", "lcdbl")},
        "/opt/muos/device/config/battery/capacity": "/sys/class/power_supply/battery/capacity",
    }

    def __init__(self, test_case):
        self.test_case = test_case
        self.root = str(TestSupport.temp_dir(test_case))
        self.commands = []  # what was run, in order
        self.runs = []  # subprocess.run() calls: args, cwd, env and input
        self.typed = []  # what was written to commands' standard input
        self.answers = {}
        self.threads = []
        self.sleeps = []
        self.ioctls = []
        self.open_fds = set()
        # Libraries by name. None is the C library, whose shared memory holds the Mini Flip's volume.
        self.keymon_volume = (ctypes.c_int * 7)()
        libc = mock.Mock()
        libc.shmat.return_value = ctypes.addressof(self.keymon_volume)
        libc.shmget.return_value = 1
        self.libraries = {None: libc}
        self._start()

    # ---- the filesystem ----

    def map(self, path):
        """Where a device path is really kept; any other path is returned as it is."""
        if isinstance(path, (int, bytes)):
            return path
        text = re.sub("^[A-Za-z]:(?=/)", "", os.fspath(path).replace("\\", "/"))  # abspath() adds a drive on Windows
        if not (text + "/").startswith(self.PREFIXES) or self._is_real(text):
            return path
        return self.root + text

    @staticmethod
    def _is_real(text):
        # On Linux the tests' own folders are in /tmp too, and Python's in /usr.
        own = tempfile.gettempdir().replace("\\", "/") + "/pyui-"
        return text.startswith((own, "/dev/null", "/etc/mime", "/proc/self"))

    def write(self, device_path, text=""):
        path = self.root + device_path
        self._real["makedirs"](os.path.dirname(path), exist_ok=True)
        with self._real_open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return path

    def read(self, device_path):
        with self._real_open(self.root + device_path, encoding="utf-8") as f:
            return f.read()

    def has(self, device_path):
        return self._real_exists(self.root + device_path)

    def folder(self, device_path):
        self._real["makedirs"](self.root + device_path, exist_ok=True)
        return self.root + device_path

    # ---- what is replaced ----

    ONE_PATH = ("stat", "lstat", "listdir", "scandir", "mkdir", "makedirs", "remove", "unlink", "rmdir", "utime", "chmod", "access")
    TWO_PATHS = ("replace", "rename")

    def _patch(self, target, name, value, **kwargs):
        patcher = mock.patch.object(target, name, value, **kwargs)
        patcher.start()
        self.test_case.addCleanup(patcher.stop)

    def _start(self):
        self._real_open, self._real_exists = builtins.open, os.path.exists
        self._real = {name: getattr(os, name) for name in ("open",) + self.ONE_PATH + self.TWO_PATHS}
        real_open = self._real_open
        mapped_open = lambda path, *args, **kwargs: real_open(self.map(path), *args, **kwargs)
        self._patch(builtins, "open", mapped_open)
        self._patch(io, "open", mapped_open)
        for name in self.ONE_PATH:
            self._patch(os, name, self._mapped(self._real[name], 1))
        for name in self.TWO_PATHS:
            self._patch(os, name, self._mapped(self._real[name], 2))
        for name in ("exists", "lexists", "isfile", "isdir", "islink", "getmtime", "getsize", "realpath"):
            self._patch(os.path, name, self._mapped(getattr(os.path, name), 1))
        # It deletes through an os.unlink of its own, so it gets the real folder.
        temporary = tempfile.NamedTemporaryFile
        self._patch(tempfile, "NamedTemporaryFile",
                    lambda *args, dir=None, **kwargs: temporary(*args, dir=dir and self.map(dir), **kwargs))
        self._patch(subprocess, "run", self._run)
        self._patch(subprocess, "Popen", self._popen)
        self._patch(threading, "Thread", self._thread)
        self._patch(ctypes, "CDLL", self._library)
        self._patch(time, "sleep", self.sleeps.append)
        if not hasattr(time, "tzset"):
            self._patch(time, "tzset", lambda: None, create=True)
        # The desktop device keeps its files in the home folder: never the real one.
        environ = mock.patch.dict(os.environ, {**self.ENV_VAR_DEVICE, "HOME": self.root, "USERPROFILE": self.root})
        environ.start()
        self.test_case.addCleanup(environ.stop)
        # The muOS and ROCKNIX devices find their files, and keep their settings, beside the script that was started.
        for name in ("muos/muos-system.json", "muos/frontend.sh", "rocknix/rgds-system.json"):
            shutil.copyfile(TestSupport.MAIN_UI / "devices" / name, os.path.join(self.folder("/PyUI/main-ui/devices/" + name.split("/")[0]), name.split("/")[1]))
        self._patch(sys, "path", [self.root + "/PyUI/main-ui"] + sys.path)
        for owner, name in ((Device, "_impl"), (Controller, "controller_interface")):
            self._patch(owner, name, getattr(owner, name, None), create=not hasattr(owner, name))
        self._patch(Controller, "additional_button_watchers", [], create=True)
        # What a class remembers from one launch to the next.
        self._patch(CachedExists, "_dir_cache", {})
        for name in ("_mi_disp_lib", "_mi_disp_lib_tried", "_mi_sys_lib", "_last_csc", "_lcd_output_ready"):
            self._patch(MiyooMiniCommon, name, getattr(MiyooMiniCommon, name))
        for calibration in (AislpcPanelCalibration, DarkmossPanelCalibration):
            self._patch(calibration, "_panel", None)
        self._real_close = os.close
        self._patch(os, "open", self._open_fd)
        self._patch(os, "close", self._close_fd)
        self.test_case.addCleanup(self._close_all)
        self._patch(fcntl, "ioctl", lambda fd, request, *args: self.ioctls.append((request,) + args), create=True)
        if not hasattr(os, "set_blocking"):
            self._patch(os, "set_blocking", lambda fd, blocking: None, create=True)
        for folder in ("/mnt/SDCARD/Saves", "/tmp", "/userdata", "/config", "/mnt/UDISK", "/sys/class/net", "/storage/.cache"):
            self.folder(folder)
        for path, text in self.FILES.items():
            self.write(path, text)

    def _open_fd(self, path, *args, **kwargs):
        fd = self._real["open"](self.map(path), *args, **kwargs)
        if str(path).startswith("/dev/"):  # other files are closed through file objects
            self.open_fds.add(fd)
        return fd

    def _close_fd(self, fd):
        self.open_fds.discard(fd)
        self._real_close(fd)

    def _close_all(self):
        for fd in self.open_fds:
            self._real_close(fd)

    def _mapped(self, function, paths):
        def call(*args, **kwargs):
            args = [self.map(arg) if i < paths else arg for i, arg in enumerate(args)]
            return function(*args, **kwargs)
        call.__name__ = getattr(function, "__name__", "call")
        return call

    # ---- libraries, commands and threads ----

    def _library(self, name, *args, **kwargs):
        if name not in self.libraries:
            raise OSError(f"{name}: cannot open shared object file")
        return self.libraries[name]

    def _answer(self, args):
        self.commands.append(args if isinstance(args, str) else [str(arg) for arg in args])
        line = args if isinstance(args, str) else " ".join(str(arg) for arg in args)
        for start, answer in self.answers.items():
            if line.startswith(start):
                if isinstance(answer, BaseException):
                    raise answer
                return answer
        return ""

    def _run(self, args, *rest, check=False, **kwargs):
        self.runs.append(SimpleNamespace(args=args, **{name: kwargs.get(name) for name in ("cwd", "env", "input")}))
        answer = self._answer(args)
        code, out = answer if isinstance(answer, tuple) else (0, answer)
        if check and code:
            raise subprocess.CalledProcessError(code, args)
        text = kwargs.get("text") or kwargs.get("universal_newlines") or kwargs.get("encoding")
        return SimpleNamespace(args=args, returncode=code, stdout=out if text else out.encode(), stderr="" if text else b"")

    def _popen(self, args, *rest, **kwargs):
        self._answer(args)
        process = mock.MagicMock(returncode=0)
        process.wait.return_value = process.poll.return_value = 0
        process.communicate.return_value = ("", "")
        process.stdin.write.side_effect = self.typed.append
        process.stdout.__iter__.return_value = iter(())
        process.stdout.readline.return_value = ""
        return process

    def _thread(self, group=None, target=None, name=None, args=(), kwargs=None, daemon=None):
        thread = mock.Mock(target=target, args=args, daemon=daemon)
        thread.start.side_effect = lambda: self.threads.append(thread)
        return thread

    def stdin(self):
        """What has been typed into commands since the last call."""
        text = "".join(self.typed)
        del self.typed[:]
        return text

    def ran(self, *start):
        """Whether a recorded command begins with these words."""
        return any(isinstance(c, list) and c[:len(start)] == list(start) for c in self.commands)

    # ---- the device ----

    def build(self, name, main_ui_mode=True, **files):
        DeviceFactory().initialize_device(name, main_ui_mode)
        device = Device.get_device()
        self.forget(device)
        return device

    @classmethod
    def forget(cls, *owners):
        """Empty the @Throttle caches of these objects' classes, so the next read is a real one."""
        for owner in owners:
            for klass in (owner if isinstance(owner, type) else type(owner)).__mro__:
                for value in klass.__dict__.values():
                    function = getattr(value, "__func__", value)
                    cls._forget_function(function)

    @staticmethod
    def _forget_function(function):
        if isinstance(function, types.FunctionType) and hasattr(function, "force_refresh"):
            cells = dict(zip(function.__code__.co_freevars, function.__closure__))
            cells["has_result"].cell_contents[0] = False
            cells["refreshing"].cell_contents[0] = False

    def read_fresh(self, device, name, *args):
        """device.name(*args) as it is now, not as it was cached."""
        self.forget(device, AxpTestMehthods, OgMiniMethods)
        return getattr(device, name)(*args)
