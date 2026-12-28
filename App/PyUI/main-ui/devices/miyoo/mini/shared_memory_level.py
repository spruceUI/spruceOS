import ctypes

from utils.logger import PyUiLogger


class SharedMemoryLevel:
    """An int that another program keeps in System V shared memory, such as keymon's volume."""

    SHM_RDONLY = 0o10000

    def __init__(self, key, index):
        self.key = key
        self.index = index
        self._values = None

    def attach(self):
        """False when the program that owns it is not running."""
        libc = ctypes.CDLL(None)
        libc.shmat.restype = ctypes.c_void_p
        shm_id = libc.shmget(self.key, 0, 0)
        if shm_id < 0:
            PyUiLogger.get_logger().warning(f"Shared memory {self.key:#x} not found")
            return False
        addr = libc.shmat(shm_id, None, self.SHM_RDONLY)
        if addr is None or addr == ctypes.c_void_p(-1).value:
            return False
        self._values = (ctypes.c_int * (self.index + 1)).from_address(addr)
        return True

    def read(self):
        return self._values[self.index]
