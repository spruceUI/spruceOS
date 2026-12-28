import fcntl
import os
import struct
import threading
import time

from controller.key_watcher_controller import DictKeyMappingProvider, KeyWatcherController
from utils.logger import PyUiLogger


class NamedPad:
    """A pad found by its evdev name (a proxy of it first), and its stick ranges."""

    # EVIOCGABS(code) = _IOR('E', 0x40 + code, struct input_absinfo), six s32s.
    EVIOCGABS_BASE = 0x80184540

    ABSINFO_FORMAT = "6i"

    def __init__(self, name, proxy_phys=None):
        """proxy_phys: the phys of a virtual pad that mirrors the real one while grabbing it."""
        self.name = name
        self.proxy_phys = proxy_phys

    def find_pad_node(self):
        """The pad is a USB device with no fixed by-path link: find it by name,
        preferring the proxy's virtual pad over the real one. The proxy creates
        its virtual pad before it grabs the real one, so the real pad is returned
        only while it is ungrabbed (proxy not started, restarting or given up);
        NamedPadKeyWatcher moves to the virtual pad once it appears."""
        try:
            entries = sorted(os.listdir("/sys/class/input"))
        except OSError:
            return None
        real = None
        for entry in entries:
            if not entry.startswith("event"):
                continue
            try:
                with open(f"/sys/class/input/{entry}/device/name") as f:
                    if f.read().strip() != self.name:
                        continue
            except OSError:
                continue
            try:
                with open(f"/sys/class/input/{entry}/device/phys") as f:
                    if f.read().strip() == self.proxy_phys:
                        return f"/dev/input/{entry}"
            except OSError:
                pass
            if real is None:
                real = f"/dev/input/{entry}"
        return real

    def is_proxy_node(self, node):
        try:
            with open(f"/sys/class/input/{os.path.basename(node)}/device/phys") as f:
                return f.read().strip() == self.proxy_phys
        except OSError:
            return False

    def wait_for_pad_node(self, tries=25, interval=0.2):
        """The pad sits behind the internal USB hub: give it a moment (~5 s) to
        enumerate before PyUI resolves its node and reads its axis ranges."""
        for _ in range(tries):
            node = self.find_pad_node()
            if node:
                return node
            time.sleep(interval)
        return None

    def read_abs_range(self, node, code):
        """(min, max) of an ABS axis, read from the kernel; None if unavailable."""
        if not node:
            return None
        try:
            fd = os.open(node, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            return None
        try:
            buf = bytearray(struct.calcsize(self.ABSINFO_FORMAT))
            fcntl.ioctl(fd, self.EVIOCGABS_BASE + code, buf)
            _value, minimum, maximum, _fuzz, _flat, _res = struct.unpack(self.ABSINFO_FORMAT, bytes(buf))
        except OSError:
            return None
        finally:
            os.close(fd)
        if maximum > minimum:
            return (minimum, maximum)
        return None


class PadStickRanges:
    """The rest position and deadzone of a pad's stick axes, from the ranges the kernel gives.

    The centre is the middle of the range and the deadzone a share of all of it, so a stick
    at rest never scrolls the menus. An axis whose range cannot be read is ignored.
    """

    def __init__(self, pad, stick_axes, deadzone_share=0.25):
        """stick_axes: ABS code -> Horizontal/VerticalStickAxis."""
        self.pad = pad
        self.stick_axes = stick_axes
        self.deadzone_share = deadzone_share
        self.ranges = {}  # code -> (axis, center, deadzone), for the axes whose range was read

    def load(self, node):
        """Reads the range of every stick axis not loaded yet. Ranges do not
        change when the pad re-enumerates, so each is read once."""
        loaded = []
        for code, axis in self.stick_axes.items():
            if code in self.ranges:
                continue
            rng = self.pad.read_abs_range(node, code)
            if rng is None:
                continue
            lo, hi = rng
            center = (lo + hi) // 2
            deadzone = max(1, int((hi - lo) * self.deadzone_share))
            self.ranges[code] = (axis, center, deadzone)
            loaded.append(f"{code}:{lo}..{hi} c{center} dz{deadzone}")
        if loaded:
            PyUiLogger.get_logger().info(f"{self.pad.name}: stick ranges from {node}: {', '.join(loaded)}")
        missing = [code for code in self.stick_axes if code not in self.ranges]
        if missing:
            PyUiLogger.get_logger().warning(f"{self.pad.name}: no range for stick axes {missing} at {node}, ignored")

    def get_mapped_events(self, key_event):
        stick = self.ranges.get(key_event.code)
        if stick is None:
            return None
        axis, center, deadzone = stick
        return axis.get_mapped_events(key_event.value - center, deadzone)


class RangedAxisKeyMappingProvider(DictKeyMappingProvider):
    """The dict for buttons and hats, plus stick axes measured by PadStickRanges."""

    EV_ABS = 3

    def __init__(self, key_mappings, stick_ranges):
        super().__init__(key_mappings)
        self.stick_ranges = stick_ranges

    def load_stick_ranges(self, node):
        self.stick_ranges.load(node)

    def get_mapped_events(self, key_event):
        mappings = self.key_mappings.get(key_event)
        if mappings is not None or key_event.event_type != self.EV_ABS:
            return mappings
        return self.stick_ranges.get_mapped_events(key_event)


class NamedPadKeyWatcher(KeyWatcherController):
    """KeyWatcherController that follows a USB pad by name.

    Its mapping provider also has reset(), to forget what is held, and load_stick_ranges(node).

    The pad re-enumerates on every wake (and can be late at boot), and its
    eventN can change if another USB input device took the number meanwhile.
    event_path is looked up by name each time it is read, so the base class's
    reopen after ENODEV/EIO finds the pad wherever it came back. The path
    given at construction is used only for the base constructor's first
    open; after that the pad is found by name only, so a stale eventN now
    held by another input device (a keyboard plugged in during sleep) is
    never opened. If the pad is missing when PyUI starts, the input thread
    waits for it instead of exiting. A follower thread moves to the proxy's
    virtual pad whenever it (re)appears while the real pad is held, since the
    proxy then grabs the real pad and its fd never sees another event.
    """

    _FD_SWAP_LOCK = threading.Lock()

    def __init__(self, pad, *args, **kwargs):
        self.pad = pad  # first: event_path, which the base constructor reads, needs it
        super().__init__(*args, **kwargs)
        threading.Thread(target=self._follow_proxy, daemon=True).start()

    def _follow_proxy(self):
        # Runs for good: every later proxy restart needs it again. One listdir
        # every 2 s while idle.
        while True:
            time.sleep(2.0)
            fd = self.fd
            if fd is None:
                continue  # poll_keyboard's own wait opens event_path (proxy first)
            try:
                node = self.pad.find_pad_node()
                if not node or not self.pad.is_proxy_node(node):
                    continue
                if os.fstat(fd).st_rdev == os.stat(node).st_rdev:
                    continue
                new = os.open(node, os.O_RDONLY)
            except OSError:
                continue
            PyUiLogger.get_logger().info(f"{self.pad.name}: moving to pad proxy at {node}")
            # The setter opens before closing and clears held keys, chord and
            # thumb state. Stick ranges stay: the virtual pad copies the real
            # pad's absinfo.
            self.fd = new
            try:
                os.write(self._signal_write_fd, b"\0")  # wake select() onto the new fd
            except OSError:
                pass

    @property
    def fd(self):
        return self.__dict__.get("_fd")

    @fd.setter
    def fd(self, value):
        # Every reopen (the base class's after ENODEV/EIO as well as the wait
        # below) closes the dead fd and forgets what was held: the release
        # events the kernel sends on disconnect never reach a dead fd, and a
        # stick or hat has none. The old fd is closed only after the new one
        # exists, so select() can never be handed a reused number. The base
        # constructor's first assignment (old is None) runs before lock exists.
        # The swap is atomic: the proxy follower and the input thread's reopen
        # may both assign, and must never both close the same old fd.
        with self._FD_SWAP_LOCK:
            old = self.__dict__.get("_fd")
            self.__dict__["_fd"] = value
        if old is None or value is None or old == value:
            return
        try:
            os.close(old)
        except OSError:
            pass
        lock = self.__dict__.get("lock")
        if lock is not None:
            with lock:
                self.held_controller_inputs.clear()
        self.mapping_provider.reset()

    @property
    def event_path(self):
        # "" makes os.open raise FileNotFoundError, which every caller
        # already treats as "not there yet, retry".
        return self.pad.find_pad_node() or getattr(self, "_fallback_path", None) or ""

    @event_path.setter
    def event_path(self, value):
        self._fallback_path = value

    def poll_keyboard(self):
        # This thread starts after the base constructor's open of the
        # construction-time path, so dropping the fallback here is race-free.
        self._fallback_path = ""
        if self.fd is None:
            logger = PyUiLogger.get_logger()
            logger.warning(f"{self.pad.name}: pad not open yet, waiting for it")
            while self.fd is None:
                path = self.event_path
                try:
                    if not path:
                        raise OSError("no pad node")
                    self.fd = os.open(path, os.O_RDONLY)
                except OSError:
                    time.sleep(1.0)
                    continue
            logger.info(f"{self.pad.name}: pad opened at {path}")
            with self.lock:
                self.held_controller_inputs.clear()
            self.mapping_provider.reset()
            node = self.pad.find_pad_node()
            if node:
                self.mapping_provider.load_stick_ranges(node)
        return super().poll_keyboard()

    def signal_wakeup_fd(self):
        # The base returns None while the pad is not open because its thread
        # would have exited; this one keeps waiting and then services the pipe.
        return self._signal_write_fd
