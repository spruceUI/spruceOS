

from collections import OrderedDict, deque
import errno
import os
import select
import struct
import threading
import time

from controller.controller_interface import ControllerInterface
from controller.key_state import KeyState
from controller.key_watcher_controller_dataclasses import InputResult, KeyEvent
from utils.logger import PyUiLogger


class KeyMappingProvider:
    def get_mapped_events(self, key_event):
        """
        Return a list of mapped events for a KeyEvent,
        or None / empty list if unmapped.
        """
        raise NotImplementedError

class DictKeyMappingProvider:
    def __init__(self, key_mappings):
        self.key_mappings = key_mappings

    def reset(self):
        """Forgets what is held: nothing here, but a provider that remembers it extends this."""

    def get_mapped_events(self, key_event):
        return self.key_mappings.get(key_event)


class HorizontalStickAxis:
    """One stick's X axis: pushed left the value goes negative, pushed right positive."""

    def __init__(self, left, right):
        self.left = left
        self.right = right

    def get_mapped_events(self, value, deadzone):
        """PRESS the direction the stick is pushed past the deadzone and RELEASE the
        other; RELEASE both when centred. The opposite direction is released on
        every press because a fast flick can cross the axis between two samples
        without a reading inside the deadzone."""
        if value < -deadzone:
            return [InputResult(self.right, KeyState.RELEASE), InputResult(self.left, KeyState.PRESS)]
        if value > deadzone:
            return [InputResult(self.left, KeyState.RELEASE), InputResult(self.right, KeyState.PRESS)]
        return [InputResult(self.left, KeyState.RELEASE), InputResult(self.right, KeyState.RELEASE)]


class VerticalStickAxis:
    """One stick's Y axis: pushed up the value goes negative, pushed down positive."""

    def __init__(self, up, down):
        self.up = up
        self.down = down

    def get_mapped_events(self, value, deadzone):
        if value < -deadzone:
            return [InputResult(self.down, KeyState.RELEASE), InputResult(self.up, KeyState.PRESS)]
        if value > deadzone:
            return [InputResult(self.up, KeyState.RELEASE), InputResult(self.down, KeyState.PRESS)]
        return [InputResult(self.up, KeyState.RELEASE), InputResult(self.down, KeyState.RELEASE)]


class AxisKeyMappingProvider(DictKeyMappingProvider):
    """The dict for buttons, plus stick_axes: ABS code -> Horizontal/VerticalStickAxis."""
    EV_ABS = 3

    def __init__(self, key_mappings, stick_axes, deadzone):
        super().__init__(key_mappings)
        self.stick_axes = stick_axes
        self.deadzone = deadzone

    def get_mapped_events(self, key_event):
        mappings = self.key_mappings.get(key_event)
        if mappings is not None or key_event.event_type != self.EV_ABS:
            return mappings
        axis = self.stick_axes.get(key_event.code)
        if axis is None:
            return None
        return axis.get_mapped_events(key_event.value, self.deadzone)

class KeyWatcherController(ControllerInterface):

    def __init__(self, event_path, mapping_provider, event_format='llHHI'):
        """
        :param event_path: Path to /dev/input/eventX
        :param repeat_interval: Time between repeats (seconds)
        """
        self.event_path = event_path
        self.mapping_provider = mapping_provider
        self.held_controller_inputs = OrderedDict()
        self.input_queue = deque()
        self.event_format = event_format
        self.event_size = struct.calcsize(self.event_format)

        try:
            self.fd = os.open(self.event_path, os.O_RDONLY)
        except OSError as e:
            PyUiLogger.get_logger().warning(f"Could not open {self.event_path}: {e}")
            self.fd = None
        
        self.last_held_input = None
        self.lock = threading.Lock()  # add a lock
        # Signalled when a key is queued (or wake() is called), so get_input can
        # sleep until then instead of returning at once or polling.
        self.input_ready = threading.Condition(self.lock)
        self.woken = False
        # For signal_wakeup_fd(): poll_keyboard wakes get_input() when a signal
        # arrives, since a signal handler must not take the lock.
        self._signal_read_fd, self._signal_write_fd = os.pipe()
        os.set_blocking(self._signal_read_fd, False)
        os.set_blocking(self._signal_write_fd, False)
        self.input_polling_thread = threading.Thread(target=self.poll_keyboard, daemon=True)
        self.input_polling_thread.start()
        self.print_key_changes = False

    def print_key_state_changes(self):
        self.print_key_changes = True

    def still_held_down(self):
        
        with self.lock:
            if(self.last_held_input is None):
                return False
            elif(self.last_held_input in self.held_controller_inputs):
                return True
            else:
                return False


    def last_input(self):
        return self.last_held_input

    def clear_input(self):
        # Drain what is queued without waiting for more (a held key keeps coming
        # back, hence the cap).
        count = 0
        while(count < 50 and self.get_input(0) is not None):
            count += 1

    def cache_last_event(self):
        self.cached_input = self.last_held_input
        self.clear_input()

    def restore_cached_event(self):
        self.last_held_input = self.cached_input
        
    def read_event(self, fd):
        """Read exactly one input_event from fd (blocking)."""
        buf = b''
        while len(buf) < self.event_size:
            try:
                chunk = os.read(fd, self.event_size - len(buf))
            except BlockingIOError:
                continue
            if not chunk:
                PyUiLogger.get_logger().debug("EOF or no data read from fd")
                return None
            buf += chunk

        event = struct.unpack(self.event_format, buf)
        return event


    def poll_keyboard(self):
        logger = PyUiLogger.get_logger()
        if self.fd is None:
            logger.error("File descriptor is None, cannot poll keyboard.")
            return
            
        while True:
            now = time.time()
            try:

                try:
                    ready, _, _ = select.select([self.fd, self._signal_read_fd], [], [])
                    if self._signal_read_fd in ready:
                        os.read(self._signal_read_fd, 4096)
                        self.wake()
                    if self.fd not in ready:
                        continue
                    data = os.read(self.fd, self.event_size)
                except OSError as e:
                    if e.errno == errno.EINTR:
                        continue

                    if e.errno in (errno.EBADF, errno.ENODEV, errno.EIO):
                        logger.error(
                            "Keyboard device became unavailable (errno=%d), retrying in 1s",
                            e.errno,
                        )
                        # The device is gone (e.g. a USB pad re-enumerated after
                        # resume), so its releases will never arrive: drop what
                        # it had held or those keys stay "held" forever.
                        with self.lock:
                            self.held_controller_inputs.clear()
                        time.sleep(1.0)  
                        try:
                            fd_tmp = os.open(self.event_path, os.O_RDONLY)
                            if fd_tmp is not None and fd_tmp > 0:
                                old_fd = self.fd
                                self.fd = fd_tmp
                                # Close the dead fd only once replaced, so a failed
                                # reopen never leaves self.fd naming a reused number.
                                if old_fd is not None and old_fd != fd_tmp:
                                    try:
                                        os.close(old_fd)
                                    except OSError:
                                        pass
                        except OSError as e:
                            pass
                        continue
                    else:
                        logger.exception("Unexpected OSError while reading input")
                        return

                if len(data) != self.event_size:
                    logger.error("Short read: got %d bytes, expected %d", len(data), self.event_size)
                    continue

                tv_sec, tv_usec, event_type, code, value = struct.unpack(self.event_format, data)

                key_event = KeyEvent(event_type, code, value)

                mapped_events = self.mapping_provider.get_mapped_events(key_event)
                if mapped_events:
                    for mapped_event in mapped_events:
                        if mapped_event.key_state == KeyState.PRESS:
                            with self.lock:
                                self.key_change(mapped_event.controller_input,"PRESS")
                                if mapped_event.controller_input not in self.held_controller_inputs:
                                    self.input_queue.append(mapped_event.controller_input)
                                self.held_controller_inputs[mapped_event.controller_input] = now
                                self.input_ready.notify_all()
                        elif mapped_event.key_state == KeyState.RELEASE:
                            with self.lock:
                                self.key_change(mapped_event.controller_input,"RELEASE")
                            self.held_controller_inputs.pop(mapped_event.controller_input, None)
                else:
                    #logger.error("No mapping for event: %s", key_event)
                    pass

            except Exception as e:
                logger.exception("Error processing input: %s", e)

    def key_change(self, controller_input, direction):
        if not self.print_key_changes:
            return
        # Check if the event matches the current held state
        if direction == "PRESS" and controller_input not in self.held_controller_inputs:
            print(f"KEY,{controller_input},{direction}")
        elif direction == "RELEASE" and controller_input in self.held_controller_inputs:
            print(f"KEY,{controller_input},{direction}")

    def get_input(self, timeoutInMilliseconds):
        # Sleeps until a key arrives, wake() is called or the timeout passes. It
        # used to poll every 5 ms, which made every call take at least that long,
        # and then not to wait at all, which made every wait spin a core.
        deadline = time.monotonic() + max(timeoutInMilliseconds, 0) / 1000.0
        with self.input_ready:
            while True:
                # First, check the event queue
                if self.input_queue:
                    value = self.input_queue.popleft()
                    if isinstance(value, tuple):
                        controller_input, touch_point = value
                        from controller.controller import Controller
                        Controller.set_touch_point(*touch_point)
                        value = controller_input
                    self.last_held_input = value
                    return value

                # Fallback: return the first currently held key
                if self.held_controller_inputs:
                    value = next(iter(self.held_controller_inputs))
                    self.last_held_input = value
                    return value

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break  # a wake is kept for the next call that waits
                if self.woken:
                    self.woken = False
                    break
                self.input_ready.wait(remaining)

        self.last_held_input = None
        return None

    def wake(self):
        with self.input_ready:
            self.woken = True
            self.input_ready.notify_all()

    def has_pending_input(self):
        return bool(self.input_queue)

    def signal_wakeup_fd(self):
        return self._signal_write_fd if self.fd is not None else None

    
    def clear_input_queue(self):
        with self.lock:
            self.input_queue.clear()
            self.held_controller_inputs.clear()

    def inject_input(self, controller_input):
        # A press with no matching hold: it is delivered once by get_input and
        # never shows up in still_held_down.
        with self.lock:
            self.input_queue.append(controller_input)
            self.input_ready.notify_all()

    def inject_touch_input(self, controller_input, point):
        with self.lock:
            self.input_queue.append((controller_input, point))
            self.input_ready.notify_all()

    def init_controller(self):
        pass
    
    def re_init_controller(self):
        pass
    
    def close(self):
        pass

    def force_refresh(self):
        pass

    # Constants for Linux input
    KEY_PRESS = 1

    KEY_RELEASE = 0

    KEY_REPEAT = 2