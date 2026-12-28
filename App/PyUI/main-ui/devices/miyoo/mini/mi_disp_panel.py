import ctypes
import os
import time

from utils.logger import PyUiLogger


class MiDispCsc(ctypes.Structure):
    """MI_DISP_Csc_t. Every field 0-100; stock defaults are 50 except saturation at 40."""
    _fields_ = [
        ("eCscMatrix", ctypes.c_uint32),
        ("u32Luma", ctypes.c_uint32),
        ("u32Contrast", ctypes.c_uint32),
        ("u32Hue", ctypes.c_uint32),
        ("u32Saturation", ctypes.c_uint32),
    ]


class MiDispLcdParam(ctypes.Structure):
    """MI_DISP_LcdParam_t -- 24 bytes, six u32."""
    _fields_ = [
        ("stCsc", MiDispCsc),
        ("u32Sharpness", ctypes.c_uint32),
    ]


class MiDispSyncInfo(ctypes.Structure):
    """MI_DISP_SyncInfo_t. Read back and sent again untouched; only the size matters."""
    _fields_ = [
        ("bSynm", ctypes.c_uint8),
        ("bIop", ctypes.c_uint8),
        ("u8Intfb", ctypes.c_uint8),
        ("u16Vact", ctypes.c_uint16),
        ("u16Vbb", ctypes.c_uint16),
        ("u16Vfb", ctypes.c_uint16),
        ("u16Hact", ctypes.c_uint16),
        ("u16Hbb", ctypes.c_uint16),
        ("u16Hfb", ctypes.c_uint16),
        ("u16Hmid", ctypes.c_uint16),
        ("u16Bvact", ctypes.c_uint16),
        ("u16Bvbb", ctypes.c_uint16),
        ("u16Bvfb", ctypes.c_uint16),
        ("u16Hpw", ctypes.c_uint16),
        ("u16Vpw", ctypes.c_uint16),
        ("bIdv", ctypes.c_uint8),
        ("bIhs", ctypes.c_uint8),
        ("bIvs", ctypes.c_uint8),
        ("u32FrameRate", ctypes.c_uint32),
    ]


class MiDispPubAttr(ctypes.Structure):
    """MI_DISP_PubAttr_t."""
    _fields_ = [
        ("u32BgColor", ctypes.c_uint32),
        ("eIntfType", ctypes.c_uint32),
        ("eIntfSync", ctypes.c_uint32),
        ("stSyncInfo", MiDispSyncInfo),
    ]


class MiDispPanel:
    """The colours of a panel behind SigmaStar's MI display library, as the Miyoo Minis have.

    Only a process that has the display up can set them, so PyUI does it itself. Keep one for
    the life of the process: preparing the display disturbs the picture.
    """

    DISPLAY_DEVICE = "/dev/mi_disp"
    DISPLAY_CONTROL_NODE = "/proc/mi_modules/mi_disp/mi_disp0"
    # Colour balance channels. Never 0: that is a black screen with no way back
    # from the menu.
    MIN_CHANNEL_GAIN = 24
    MAX_CHANNEL_GAIN = 255

    def _clamp_channel(self, value):
        return int(max(self.MIN_CHANNEL_GAIN, min(self.MAX_CHANNEL_GAIN, round(value))))

    _mi_disp_lib = None
    _mi_disp_lib_tried = False
    _mi_sys_lib = None

    def _load_mi_disp(self):
        """
        The MI display library, or None.

        Lives in /customer/lib on the device, which the startup script already has
        on LD_LIBRARY_PATH. Loaded lazily and only attempted once.
        """
        if self._mi_disp_lib_tried:
            return self._mi_disp_lib

        self._mi_disp_lib_tried = True

        # libmi_disp.so does not carry its own dependencies -- loading it on its
        # own fails with "undefined symbol: MI_SYS_Mmap". Pull what it leans on
        # into the global symbol table first. They live in /config/lib, which the
        # startup script already puts on LD_LIBRARY_PATH.
        for dependency in ("libmi_sys.so", "libmi_common.so", "libmi_panel.so"):
            try:
                handle = ctypes.CDLL(dependency, mode=ctypes.RTLD_GLOBAL)
                if dependency == "libmi_sys.so":
                    self._mi_sys_lib = handle
                PyUiLogger.get_logger().info(f"Loaded MI dependency {dependency}")
            except Exception as e:
                PyUiLogger.get_logger().info(f"MI dependency {dependency} not loaded: {e}")

        for name in ("libmi_disp.so", "/config/lib/libmi_disp.so"):
            try:
                self._mi_disp_lib = ctypes.CDLL(name, mode=ctypes.RTLD_GLOBAL)
                PyUiLogger.get_logger().info(f"Loaded MI display library from {name}")
                return self._mi_disp_lib
            except Exception as e:
                PyUiLogger.get_logger().info(f"Could not load {name}: {e}")

        PyUiLogger.get_logger().warning("No MI display library available")
        return None

    # Observed on the V4 the first time the params are read back. Only used if
    # the read fails, so that a bad read costs the settings rather than the
    # picture.
    DEFAULT_CSC_MATRIX = 3
    DEFAULT_SHARPNESS = 0

    _last_csc = None
    _lcd_output_ready = None

    def _read_lcd_param(self, lib, params):
        try:
            return lib.MI_DISP_GetLcdParam(0, ctypes.byref(params))
        except Exception as e:
            PyUiLogger.get_logger().warning(f"MI_DISP_GetLcdParam unavailable: {e}")
            return -1

    def _prepare_lcd_output(self):
        """
        Get the display device into a state where the lcd params can be read
        and written, once per process and as early as we can manage.

        Getting there disturbs the picture, which is why it matters that this
        happens here rather than on every apply. It used to run on all four of
        the settings restored at startup and again on every change from the
        menu. That is where the fuzzy static during boot came from, the flash
        in the menus whenever a setting was applied, and -- since the
        screensaver only redraws once a minute -- a single garbage frame left
        sitting on screen underneath the clock rather than being replaced.

        Deliberately left where it is, on the first apply, rather than moved
        into device init to get it done before SDL takes the display. That was
        tried: the settings applied, but the device hung on shutdown, with the
        screen stuck on the fuzz and needing the battery pulled. Moving it back
        after SDL is up shut down cleanly again. Not chased further than that,
        since with the device handed back below there is no longer a reason to
        want it earlier.

        Escalates rather than reconfiguring up front, since the cheapest step
        that works is the one that disturbs least. Only the last of these
        touches the display at all:

          1. Just read the params. If the device is already up, nothing else
             is needed and nothing gets touched.
          2. MI_SYS_Init first. Every MI module wants this before it will
             answer, and nothing in PyUI had called it -- SDL's mmiyoo backend
             does its own, but through its own handle. This is the step worth
             hoping for: it costs nothing on screen.
          3. MI_DISP_Enable on its own.
          4. MI_DISP_SetPubAttr as an lcd output, then enable. This is the
             step the V4 actually needs, and the only one that touches the
             display. Note it runs after step 3, which matters: on its own
             MI_DISP_GetPubAttr comes back rc=31 and the struct would go out
             zeroed, taking the panel timings with it, but following an enable
             it returns rc=0 and the timings are read back and sent again
             untouched.
        """
        if self._lcd_output_ready is not None:
            return self._lcd_output_ready

        self._lcd_output_ready = False

        lib = self._load_mi_disp()
        if lib is None:
            return False

        params = MiDispLcdParam()

        rc = self._read_lcd_param(lib, params)
        if rc == 0:
            PyUiLogger.get_logger().info("MI display lcd params readable as is")
            self._lcd_output_ready = True
            return True

        if self._mi_sys_lib is not None:
            try:
                rc_sys = self._mi_sys_lib.MI_SYS_Init()
                rc = self._read_lcd_param(lib, params)
                PyUiLogger.get_logger().info(
                    f"MI_SYS_Init rc={rc_sys}, GetLcdParam rc={rc}")
                if rc == 0:
                    self._lcd_output_ready = True
                    return True
            except Exception as e:
                PyUiLogger.get_logger().info(f"MI_SYS_Init unavailable: {e}")

        try:
            rc_enable = lib.MI_DISP_Enable(0)
            rc = self._read_lcd_param(lib, params)
            PyUiLogger.get_logger().info(
                f"MI_DISP_Enable rc={rc_enable}, GetLcdParam rc={rc}")
            if rc == 0:
                self._lcd_output_ready = True
                return True

            attrs = MiDispPubAttr()
            rc_get = lib.MI_DISP_GetPubAttr(0, ctypes.byref(attrs))
            attrs.eIntfType = self.E_MI_DISP_INTF_LCD
            attrs.eIntfSync = self.E_MI_DISP_OUTPUT_USER
            rc_set = lib.MI_DISP_SetPubAttr(0, ctypes.byref(attrs))
            rc_enable = lib.MI_DISP_Enable(0)
            rc = self._read_lcd_param(lib, params)
            PyUiLogger.get_logger().info(
                f"MI_DISP GetPubAttr rc={rc_get} SetPubAttr rc={rc_set} "
                f"Enable rc={rc_enable}, GetLcdParam rc={rc}")
        except Exception as e:
            PyUiLogger.get_logger().warning(f"Could not enable MI display device: {e}")
            return False

        self._lcd_output_ready = rc == 0
        if not self._lcd_output_ready:
            PyUiLogger.get_logger().warning(
                "MI display lcd params unreadable, screen settings will not apply")
            return False

        self._release_display_if_params_survive(lib, params)
        return True

    def _release_display_if_params_survive(self, lib, params):
        """
        Hand the display device back if the lcd params can still be reached
        without it.

        Stock never has this device enabled. The bug report dump has DevStatus
        0 with no channels enabled, and everything worked that way: SDL's
        mmiyoo backend drives the panel through fb0 and gfx and leaves disp
        alone. Enabling it is a change that outlives the call -- it switches on
        a layer underneath an alpha blended osd (mi_fb0 reports ARGB8888 with
        Enable Alpha Blend=1) with nothing feeding it, so it scans out whatever
        was in that memory. That is the fuzz, and it is why the screensaver
        still showed it a minute after the one and only reconfigure.

        So put it back if we can. If the params can still be read and written
        with the device disabled then nothing was gained by holding it enabled,
        and the picture is left the way stock has it.

        Both directions get tested, not just the read: writing is what actually
        applies a setting, and it is the one that has to keep working. The
        write puts back exactly what was just read, so it changes nothing.
        """
        try:
            rc_disable = lib.MI_DISP_Disable(0)
            rc = self._read_lcd_param(lib, params)
            rc_write = lib.MI_DISP_SetLcdParam(0, ctypes.byref(params)) if rc == 0 else -1
        except Exception as e:
            PyUiLogger.get_logger().info(f"MI_DISP_Disable unavailable: {e}")
            return

        PyUiLogger.get_logger().info(
            f"MI_DISP_Disable rc={rc_disable}, GetLcdParam rc={rc}, "
            f"SetLcdParam rc={rc_write}")

        if rc == 0 and rc_write == 0:
            PyUiLogger.get_logger().info(
                "MI display params still reachable disabled, leaving it that way")
            return

        # Needed after all. Put it back and carry on, at the cost of the layer
        # underneath being whatever it is.
        try:
            rc_enable = lib.MI_DISP_Enable(0)
            rc = self._read_lcd_param(lib, params)
            PyUiLogger.get_logger().info(
                f"MI display params need it enabled, re-enabled rc={rc_enable}, "
                f"GetLcdParam rc={rc}")
        except Exception as e:
            PyUiLogger.get_logger().warning(f"Could not re-enable MI display device: {e}")

    def _apply_lcd_csc(self, luma, contrast, hue, saturation):
        """
        Drive brightness, contrast, hue and saturation through the LCD output's
        colour space conversion.

        This is a different block from the one the proc 'csc' command reaches.
        That one sits on the video path and does nothing to the menu, which is
        why every attempt through it failed no matter which matrix was used.
        This one is only reachable through the MI library, and only once
        _prepare_lcd_output has had the device up.

        Nothing below that line touches how the display is configured. Writing
        the csc coefficients on their own is not what disturbs the picture;
        reconfiguring the output is, so that is done once and not from here.

        All four values are 0-100. Luma and contrast keep a floor so the panel
        cannot be driven to something unreadable from the menu.
        """
        if not self._prepare_lcd_output():
            return False

        lib = self._load_mi_disp()
        if lib is None:
            return False

        wanted = (
            self._clamp_csc(luma, floor=10),
            self._clamp_csc(contrast, floor=10),
            self._clamp_csc(hue),
            self._clamp_csc(saturation),
        )

        # Every setting restored at startup calls through here, so without this
        # the same four values get written three times over on every boot.
        if self._last_csc == wanted:
            return True

        params = MiDispLcdParam()
        rc = self._read_lcd_param(lib, params)

        PyUiLogger.get_logger().info(
            f"MI_DISP_GetLcdParam rc={rc} matrix={params.stCsc.eCscMatrix} "
            f"luma={params.stCsc.u32Luma} contrast={params.stCsc.u32Contrast} "
            f"hue={params.stCsc.u32Hue} saturation={params.stCsc.u32Saturation} "
            f"sharpness={params.u32Sharpness}")

        if rc != 0:
            # The read came back empty, so the rest of the struct is zeroed and
            # writing it as is would clear the matrix along with everything else.
            # Fill in what the panel reported when the read did work.
            params.stCsc.eCscMatrix = self.DEFAULT_CSC_MATRIX
            params.u32Sharpness = self.DEFAULT_SHARPNESS
            PyUiLogger.get_logger().warning(
                f"MI_DISP_GetLcdParam failed rc={rc}, writing with matrix="
                f"{self.DEFAULT_CSC_MATRIX} sharpness={self.DEFAULT_SHARPNESS}")

        (params.stCsc.u32Luma,
         params.stCsc.u32Contrast,
         params.stCsc.u32Hue,
         params.stCsc.u32Saturation) = wanted

        try:
            rc = lib.MI_DISP_SetLcdParam(0, ctypes.byref(params))
        except Exception as e:
            PyUiLogger.get_logger().warning(f"MI_DISP_SetLcdParam unavailable: {e}")
            return False

        PyUiLogger.get_logger().info(
            f"MI_DISP_SetLcdParam rc={rc} luma={params.stCsc.u32Luma} "
            f"contrast={params.stCsc.u32Contrast} hue={params.stCsc.u32Hue} "
            f"saturation={params.stCsc.u32Saturation}")

        if rc == 0:
            self._last_csc = wanted
        return rc == 0

    def _clamp_csc(self, value, floor=0):
        return int(max(floor, min(100, round(value))))


    _display_fd = None

    def _ensure_display_device_open(self):
        """
        Hold the display device open so its control node stays alive.

        /proc/mi_modules/mi_disp/mi_disp0 only exists while something has
        /dev/mi_disp open. On stock firmware MainUI holds it; spruce kills MainUI
        and renders through the framebuffer, so nothing did, the node was never
        there, and every contrast and saturation write went nowhere.

        It has to stay open rather than being opened per write: closing the device
        takes the node away again, and the display instance the csc values were
        applied to goes with it, so anything written is immediately undone. This
        is the same state stock runs in, and why sprig's shell script works on the
        Flip -- something over there is already holding the device.
        """
        if self._display_fd is not None:
            return True

        try:
            fd = os.open(self.DISPLAY_DEVICE, os.O_RDWR)
        except Exception as e:
            PyUiLogger.get_logger().warning(f"Could not open {self.DISPLAY_DEVICE}: {e}")
            return False

        # Created by the driver's open handler, so it should already be there.
        for _ in range(20):
            if os.path.exists(self.DISPLAY_CONTROL_NODE):
                self._display_fd = fd
                PyUiLogger.get_logger().info(
                    f"Holding {self.DISPLAY_DEVICE} open so {self.DISPLAY_CONTROL_NODE} stays available")
                return True
            time.sleep(0.01)

        PyUiLogger.get_logger().warning(
            f"{self.DISPLAY_CONTROL_NODE} did not appear after opening {self.DISPLAY_DEVICE}")
        os.close(fd)
        return False

    def apply(self, config):
        """
        Push brightness, contrast, hue, saturation and colour balance at the
        display engine.

        Two separate paths, because the panel only listens to each for its own
        half. Brightness, contrast, hue and saturation go through the LCD
        output's colour space conversion, reachable only via the MI library.
        Colour balance goes through the colortemp command on the disp proc node,
        whose per channel values are gains with 128 as unity.

        Config values run 0-20 and both interfaces want a different scale, so
        each is converted at the point of use.
        """
        self._apply_lcd_csc(
            luma=config.brightness * 5,
            contrast=config.contrast * 5,
            hue=config.hue * 5,
            saturation=config.saturation * 5,
        )

        red = self._clamp_channel(config.get_disp_red())
        green = self._clamp_channel(config.get_disp_green())
        blue = self._clamp_channel(config.get_disp_blue())
        colortemp = f"colortemp 0 0 0 0 {blue} {green} {red}"

        if not self._ensure_display_device_open():
            return

        try:
            with open(self.DISPLAY_CONTROL_NODE, "w") as f:
                f.write(colortemp + "\n")
            PyUiLogger.get_logger().info(f"Applied colour balance: [{colortemp}]")
        except Exception as e:
            PyUiLogger.get_logger().warning(
                f"Could not apply colour balance [{colortemp}]: {e}")

    def forget_colours(self):
        """Call after another program had the display: the next apply writes them all again."""
        self._last_csc = None

    E_MI_DISP_INTF_LCD = 6

    E_MI_DISP_OUTPUT_USER = 32
