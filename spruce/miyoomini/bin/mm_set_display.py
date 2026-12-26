#!/mnt/SDCARD/spruce/bin/python/bin/python3.10
"""Set one of the Mini panel's colour settings: mm_set_display.py {brightness|contrast|saturation|hue} <0-20>

The shell's side of PyUI's MiyooMiniCommon._apply_lcd_csc. Unlike PyUI it never enables or
reconfigures the display, which leaves noise on screen: when the panel's settings can't be
read as things stand, it changes nothing and exits 1.
"""
import ctypes
import sys

# The MI_DISP_LcdParam_t field for each setting, and the lowest value (of 100) that stays readable.
SETTINGS = {
    "brightness": ("luma", 10),
    "contrast": ("contrast", 10),
    "saturation": ("saturation", 0),
    "hue": ("hue", 0),
}


class LcdParam(ctypes.Structure):
    """MI_DISP_LcdParam_t."""
    _fields_ = [(name, ctypes.c_uint32) for name in
                ("matrix", "luma", "contrast", "hue", "saturation", "sharpness")]


def load_libraries():
    # libmi_disp.so does not name the libraries it needs, so they go into the global table first.
    mi_sys = ctypes.CDLL("libmi_sys.so", mode=ctypes.RTLD_GLOBAL)
    for name in ("libmi_common.so", "libmi_panel.so"):
        try:
            ctypes.CDLL(name, mode=ctypes.RTLD_GLOBAL)
        except OSError:
            pass
    return mi_sys, ctypes.CDLL("libmi_disp.so", mode=ctypes.RTLD_GLOBAL)


def set_display(setting, level):
    field, floor = SETTINGS[setting]
    mi_sys, mi_disp = load_libraries()
    params = LcdParam()
    rc = mi_disp.MI_DISP_GetLcdParam(0, ctypes.byref(params))
    if rc != 0:
        mi_sys.MI_SYS_Init()
        rc = mi_disp.MI_DISP_GetLcdParam(0, ctypes.byref(params))
    if rc != 0:
        raise OSError(f"MI_DISP_GetLcdParam rc={rc}")
    setattr(params, field, max(floor, min(100, level * 5)))
    rc = mi_disp.MI_DISP_SetLcdParam(0, ctypes.byref(params))
    if rc != 0:
        raise OSError(f"MI_DISP_SetLcdParam rc={rc}")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in SETTINGS or not sys.argv[2].isdigit():
        sys.exit(f"Usage: {sys.argv[0]} {{{'|'.join(SETTINGS)}}} <0-20>")
    try:
        set_display(sys.argv[1], int(sys.argv[2]))
    except (OSError, AttributeError) as e:
        sys.exit(f"Could not set {sys.argv[1]}: {e}")
