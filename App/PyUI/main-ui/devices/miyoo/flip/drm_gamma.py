"""The red, green and blue gains of a DRM panel, through its display controller's gamma table.

The CFW's scripts run this file too, for when PyUI is not up: drm_gamma.py RED GREEN BLUE.
So it imports nothing of PyUI's.
"""
import ctypes
import os
import sys


class DrmResources(ctypes.Structure):
    """drmModeRes, as far as the CRTCs."""
    _fields_ = [
        ("count_fbs", ctypes.c_int),
        ("fbs", ctypes.POINTER(ctypes.c_uint32)),
        ("count_crtcs", ctypes.c_int),
        ("crtcs", ctypes.POINTER(ctypes.c_uint32)),
    ]


class DrmCrtc(ctypes.Structure):
    """drmModeCrtc, as far as mode_valid."""
    _fields_ = [(name, ctypes.c_uint32) for name in ("crtc_id", "buffer_id", "x", "y", "width", "height")] + [
        ("mode_valid", ctypes.c_int),
    ]


class DrmObjectProperties(ctypes.Structure):
    """drmModeObjectProperties."""
    _fields_ = [
        ("count_props", ctypes.c_uint32),
        ("props", ctypes.POINTER(ctypes.c_uint32)),
        ("prop_values", ctypes.POINTER(ctypes.c_uint64)),
    ]


class DrmProperty(ctypes.Structure):
    """drmModePropertyRes, as far as the name."""
    _fields_ = [("prop_id", ctypes.c_uint32), ("flags", ctypes.c_uint32), ("name", ctypes.c_char * 32)]


class DrmColorLut(ctypes.Structure):
    """struct drm_color_lut."""
    _fields_ = [(name, ctypes.c_uint16) for name in ("red", "green", "blue", "reserved")]


class DrmGamma:
    DEVICE = "/dev/dri/card0"
    LIBRARY = "libdrm.so.2"
    CLIENT_CAP_ATOMIC = 3
    OBJECT_CRTC = 0xCCCCCCCC

    # The gain that leaves a colour as it is. Never 0: with all three there the screen is black.
    NEUTRAL = 128
    MIN_GAIN = 24
    MAX_GAIN = 255

    def _load_library(self):
        drm = ctypes.CDLL(self.LIBRARY, use_errno=True)
        # The rest take ints and return one. Pointers would be cut to 32 bits without these.
        for name, result in (("drmModeGetResources", DrmResources), ("drmModeGetCrtc", DrmCrtc),
                             ("drmModeObjectGetProperties", DrmObjectProperties), ("drmModeGetProperty", DrmProperty)):
            getattr(drm, name).restype = ctypes.POINTER(result)
        for name in ("drmModeFreeResources", "drmModeFreeCrtc", "drmModeFreeObjectProperties",
                     "drmModeFreeProperty", "drmModeAtomicFree"):
            getattr(drm, name).argtypes = [ctypes.c_void_p]
            getattr(drm, name).restype = None
        drm.drmSetClientCap.argtypes = [ctypes.c_int, ctypes.c_uint64, ctypes.c_uint64]
        drm.drmModeObjectGetProperties.argtypes = [ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32]
        drm.drmModeCreatePropertyBlob.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t,
                                                  ctypes.POINTER(ctypes.c_uint32)]
        drm.drmModeAtomicAlloc.restype = ctypes.c_void_p
        drm.drmModeAtomicAddProperty.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint64]
        drm.drmModeAtomicCommit.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
        return drm

    def _failed(self, name):
        error = ctypes.get_errno()
        return OSError(error, f"{name}: {os.strerror(error)}")

    def _is_active(self, drm, fd, crtc_id):
        crtc = drm.drmModeGetCrtc(fd, crtc_id)
        if not crtc:
            return False
        active = bool(crtc.contents.mode_valid)
        drm.drmModeFreeCrtc(crtc)
        return active

    def _gamma_property(self, drm, fd, crtc_id):
        """(id of the CRTC's gamma table property, entries in the table), or None without one."""
        properties = drm.drmModeObjectGetProperties(fd, crtc_id, self.OBJECT_CRTC)
        if not properties:
            return None
        found = {}
        for index in range(properties.contents.count_props):
            prop = drm.drmModeGetProperty(fd, properties.contents.props[index])
            if prop:
                found[prop.contents.name] = (prop.contents.prop_id, properties.contents.prop_values[index])
                drm.drmModeFreeProperty(prop)
        drm.drmModeFreeObjectProperties(properties)
        if b"GAMMA_LUT" not in found or found.get(b"GAMMA_LUT_SIZE", (0, 0))[1] < 2:
            return None
        return found[b"GAMMA_LUT"][0], found[b"GAMMA_LUT_SIZE"][1]

    def _targets(self, drm, fd):
        """(CRTC, its gamma property, entries) of each CRTC showing something."""
        resources = drm.drmModeGetResources(fd)
        if not resources:
            raise self._failed("drmModeGetResources")
        crtcs = [resources.contents.crtcs[index] for index in range(resources.contents.count_crtcs)]
        drm.drmModeFreeResources(resources)
        targets = []
        for crtc_id in crtcs:
            gamma = self._gamma_property(drm, fd, crtc_id) if self._is_active(drm, fd, crtc_id) else None
            if gamma is not None:
                targets.append((crtc_id, *gamma))
        if not targets:
            raise OSError("no active display with a gamma table")
        return targets

    def table(self, gains, entries):
        """The gamma table that scales each colour by its gain. One above neutral clips at white."""
        gains = [max(self.MIN_GAIN, min(self.MAX_GAIN, int(gain))) for gain in gains]
        lut = (DrmColorLut * entries)()
        for index in range(entries):
            level = index * 65535 / (entries - 1)
            lut[index] = DrmColorLut(*(min(65535, round(level * gain / self.NEUTRAL)) for gain in gains), 0)
        return lut

    def _commit(self, drm, fd, crtc_id, property_id, lut):
        blob = ctypes.c_uint32(0)
        if drm.drmModeCreatePropertyBlob(fd, lut, ctypes.sizeof(lut), ctypes.byref(blob)) != 0:
            raise self._failed("drmModeCreatePropertyBlob")
        request = drm.drmModeAtomicAlloc()
        try:
            if not request or drm.drmModeAtomicAddProperty(request, crtc_id, property_id, blob.value) < 0:
                raise self._failed("drmModeAtomicAddProperty")
            if drm.drmModeAtomicCommit(fd, request, 0, None) != 0:
                raise self._failed("drmModeAtomicCommit")
        finally:
            if request:
                drm.drmModeAtomicFree(request)
            # The display keeps its own reference to the table.
            drm.drmModeDestroyPropertyBlob(fd, blob.value)

    def apply(self, red, green, blue):
        """Raises OSError when the display can't do it, AttributeError when its library can't."""
        drm = self._load_library()
        fd = os.open(self.DEVICE, os.O_RDWR)
        try:
            if drm.drmSetClientCap(fd, self.CLIENT_CAP_ATOMIC, 1) != 0:
                raise self._failed("drmSetClientCap")
            for crtc_id, property_id, entries in self._targets(drm, fd):
                self._commit(drm, fd, crtc_id, property_id, self.table((red, green, blue), entries))
        finally:
            os.close(fd)


if __name__ == "__main__":
    if len(sys.argv) != 4 or not all(arg.isdigit() for arg in sys.argv[1:]):
        sys.exit(f"Usage: {sys.argv[0]} <red> <green> <blue>, each 0-255, {DrmGamma.NEUTRAL} for no change")
    try:
        DrmGamma().apply(*map(int, sys.argv[1:]))
    except (OSError, AttributeError) as e:
        sys.exit(f"Could not set the display's gamma table: {e}")
