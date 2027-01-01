import os
import time
from devices.device import Device
from display.font_purpose import FontPurpose
from display.loaded_font import LoadedFont
from display.next_frame import NextFrame
from display.render_mode import RenderMode
from display.resize_type import ResizeType
from display.x_render_option import XRenderOption
from display.y_render_option import YRenderOption
from menus.common.bottom_bar import BottomBar
from menus.common.top_bar import TopBar
from menus.language.language import Language
import sdl2
from display.sdl_backend import SdlBackend, SdlBackendChoice
import sdl2.sdlttf
import sdl2.sdlimage
from themes.theme import Theme
from utils.logger import PyUiLogger
import ctypes

from utils.py_ui_config import PyUiConfig
from utils.time_logger import TimeLogger
from utils.shutdown import Shutdown

class CachedImageTexture:
    def __init__(self, texture, width, height):
        self.texture = texture
        self.width = width
        self.height = height

class GlyphAdvances(dict):
    # How far each character moves the pen in one font, measured the first time it is looked up
    def __init__(self, font):
        super().__init__()
        self.font = font

    def __missing__(self, char):
        advance = self[char] = Display._measure_glyph_advance(self.font, char)
        return advance

class FontCache(dict):
    """Open a purpose's font when it is first needed, keeping ownership in this cache."""

    def __init__(self, font_path=None):
        super().__init__()
        self.font_path = font_path

    def __missing__(self, purpose):
        font = Display._load_font(purpose, self.font_path)
        self[purpose] = font
        return font


class ImageTextureCache:
    def __init__(self):
        self.cache = {}  # the one used last at the end
        self.times_cleared = 0  # its textures are gone since

    def get_texture(self, texture_id) -> CachedImageTexture:
        entry = self.cache.pop(texture_id, None)
        if entry is not None:
            self.cache[texture_id] = entry
        return entry

    def add_texture(self, texture_id, surface, texture):
        self.cache[texture_id] = CachedImageTexture(texture, surface.contents.w, surface.contents.h)
        return True
    
    def clear_cache(self):
        for entry in self.cache.values():
            sdl2.SDL_DestroyTexture(entry.texture)
        self.cache.clear()
        self.times_cleared += 1

    def create_texture(self, surface):
        """A texture of the surface. While there is no memory for it, the oldest images make room.
        None if that was not enough, or not what was wrong."""
        pixels = surface.contents.w * surface.contents.h
        while True:
            texture = sdl2.SDL_CreateTextureFromSurface(Display.renderer.renderer, surface)
            if texture:
                return texture
            if b"Out of memory" not in (sdl2.SDL_GetError() or b""):
                return None
            freed = self.free_oldest(pixels, self._recorded_textures())
            if not freed:
                return None
            PyUiLogger.get_logger().info(f"Out of texture memory: freed the {freed} oldest images")

    def _recorded_textures(self):
        """The addresses of the textures that are drawn without asking a cache for them."""
        textures = Display.top_bar.recorded.textures() | Display.bottom_bar.recorded.textures()
        if Display.recording is not None:
            textures |= Display.recording.textures()
        return textures

    def free_oldest(self, pixels, in_use):
        """Free the images not used for the longest time, for room for one of this many pixels.
        in_use: the addresses of textures to leave alone. Returns how many were freed."""
        # More than asked for: the room has to be in one piece, and the next image needs some too
        wanted = max(2 * pixels, sum(entry.width * entry.height for entry in self.cache.values()) // 4)
        freed = 0
        for texture_id, entry in list(self.cache.items()):
            if wanted <= 0:
                break
            if ctypes.cast(entry.texture, ctypes.c_void_p).value in in_use:
                continue
            del self.cache[texture_id]
            sdl2.SDL_DestroyTexture(entry.texture)
            wanted -= entry.width * entry.height
            freed += 1
        return freed

    def size(self):
        return len(self.cache)

class CachedTextTexture:
    def __init__(self, texture, width, height):
        self.texture = texture
        self.width = width
        self.height = height

class TextTextureCache:
    def __init__(self):
        self.cache = {} 
        self.times_cleared = 0  # its textures are gone since

    def get_texture(self, texture_id, font, color) -> CachedTextTexture:
        return self.cache.get((texture_id, font, color))

    def add_texture(self, texture_id, font, color, surface, texture):
        self.cache[(texture_id, font, color)] = CachedTextTexture(texture, surface.contents.w, surface.contents.h)
        return True
    
    def clear_cache(self):
        for entry in self.cache.values():
            sdl2.SDL_DestroyTexture(entry.texture)
        self.cache.clear()
        self.times_cleared += 1
        
class Display:
    debug = False
    renderer = None
    fonts = {}
    fallback_fonts = []
    bg_canvas = None
    render_canvas = None
    bg_path = ""
    top_bar = TopBar()
    bottom_bar = BottomBar()
    window = None
    background_texture = None
    top_bar_text = None
    bottom_bar_text = None
    bottom_bar_hints = None
    _add_index_last_args = None
    is_custom_theme_background = None
    _glyph_cache = {}
    _glyph_is_provided = None
    _glyph_supports_32bit = False
    _text_sizes = {} # (font purpose, text, fallback font allowed) -> its size
    MAX_TEXT_SIZES = 2000
    _glyph_advances = {} # (font purpose, uses fallback font) -> GlyphAdvances of that font
    
    _last_frame_time = 0
    _after_present = []

    # The draw calls of the frame being drawn and of the one on screen. Comparing
    # them at present() tells a screen that changed from one drawn the same again,
    # which Controller.get_input stops redrawing so often once it has settled.
    _frame_draws = []
    _shown_draws = []
    _last_change_time = 0
    _last_present_time = 0
    _unchanged_frames = 0

    # The MenuRehearsal whose menu is being drawn: its frames are not shown
    rehearsal = None

    # The Recording of what is being drawn now, if it is kept
    recording = None

    # Draws the background and the bars ahead, on devices that can
    next_frame = NextFrame()

    _image_texture_cache = ImageTextureCache()
    _text_texture_cache = TextTextureCache()
    _screensaver_active = False
    _screensaver_lowered_cpu = False
    _screensaver_saved_lumination = None
    _screensaver_dimmed = False
    _problematic_images = set()  # Class-level set to track images that won't load properly
    _problematic_image_keywords = [
        "No such file or directory",
        "Text has zero width",
        "Texture dimensions are limited",
        "Corrupt PNG"
    ]

    frame_timer = 0    
    text_render_timer = 0
    image_render_timer = 0

    @classmethod
    def init(cls):
        cls._init_display()
        #Outside init_fonts as it should only ever be called once
        with TimeLogger().log_timing("sdl2.sdlttf.TTF_Init()", PyUiLogger.get_logger()):    
            if sdl2.sdlttf.TTF_Init() == -1:
                raise RuntimeError("Failed to initialize SDL_ttf")
            cls.init_fonts()


        if sdl2.sdlttf.dll.version_tuple >= (2, 0, 18):
            cls._glyph_is_provided = sdl2.sdlttf.TTF_GlyphIsProvided32
            cls._glyph_supports_32bit = True
        else:
            cls._glyph_is_provided = sdl2.sdlttf.TTF_GlyphIsProvided
            cls._glyph_supports_32bit = False


        if Device.get_device().uses_render_canvas():
            with TimeLogger().log_timing("sdl2 create render canvas", PyUiLogger.get_logger()):    
                cls.render_canvas = sdl2.SDL_CreateTexture(
                    cls.renderer.renderer,
                    sdl2.SDL_PIXELFORMAT_ARGB1555,
                    sdl2.SDL_TEXTUREACCESS_TARGET,
                    Device.get_device().screen_width(),
                    Device.get_device().screen_height()
                )
                cls.log_sdl_error_if_any()

            with TimeLogger().log_timing("sdl2.SDL_SetRenderTarget", PyUiLogger.get_logger()):    
                sdl2.SDL_SetRenderTarget(cls.renderer.renderer, cls.render_canvas)
                cls.log_sdl_error_if_any()
            with TimeLogger().log_timing("sdl2.SDL_SetRenderDrawBlendMode", PyUiLogger.get_logger()):    
                sdl2.SDL_SetRenderDrawBlendMode(cls.renderer.renderer, sdl2.SDL_BLENDMODE_BLEND)
                cls.log_sdl_error_if_any()
        else:
            from display.screen_capture import ScreenCapture
            ScreenCapture().ensure_canvas_for_screensaver()

        if(Device.get_device().might_require_surface_format_conversion()):
            info = sdl2.SDL_RendererInfo()
            sdl2.SDL_GetRendererInfo(cls.renderer.renderer, info)
            cls.supported_formats = set(info.texture_formats[:info.num_texture_formats])


        with TimeLogger().log_timing("restore_bg", PyUiLogger.get_logger()):    
            cls.restore_bg()

        with TimeLogger().log_timing("clear", PyUiLogger.get_logger()):    
            cls.clear("", force_top_and_bottom_bar=True)    

        if(False):
            Display.log_sdl_render_drivers()
            Display.log_current_renderer()

        #Debug prints
        if(False):
            scale_x = ctypes.c_float()
            scale_y = ctypes.c_float()
            sdl2.SDL_RenderGetScale(cls.renderer.renderer, ctypes.byref(scale_x), ctypes.byref(scale_y))
            PyUiLogger.get_logger().info(f"Renderer scale: {scale_x.value}, {scale_y.value}")

            window_w = ctypes.c_int()
            window_h = ctypes.c_int()
            drawable_w = ctypes.c_int()
            drawable_h = ctypes.c_int()

            sdl2.SDL_GetWindowSize(cls.window.window, ctypes.byref(window_w), ctypes.byref(window_h))
            sdl2.SDL_GL_GetDrawableSize(cls.window.window, ctypes.byref(drawable_w), ctypes.byref(drawable_h))

            PyUiLogger.get_logger().info(
                f"Window size: {window_w.value}x{window_h.value}, Drawable size: {drawable_w.value}x{drawable_h.value}"
            )

    @classmethod
    def log_sdl_render_drivers(cls):
        # Number of render drivers available
        num_drivers = sdl2.SDL_GetNumRenderDrivers()
        PyUiLogger.get_logger().info(f"SDL found {num_drivers} render drivers:")

        info = sdl2.SDL_RendererInfo()

        for i in range(num_drivers):
            sdl2.SDL_GetRenderDriverInfo(i, ctypes.byref(info))

            PyUiLogger.get_logger().info(f"Driver #{i}: {info.name.decode()}")
            PyUiLogger.get_logger().info(f"  Max texture size: {info.max_texture_width}x{info.max_texture_height}")

            # Log supported flags
            print("  Flags:", end=" ")
            flags = []
            if info.flags & sdl2.SDL_RENDERER_SOFTWARE: flags.append("SOFTWARE")
            if info.flags & sdl2.SDL_RENDERER_ACCELERATED: flags.append("ACCELERATED")
            if info.flags & sdl2.SDL_RENDERER_PRESENTVSYNC: flags.append("VSYNC")
            if info.flags & sdl2.SDL_RENDERER_TARGETTEXTURE: flags.append("TARGETTEXTURE")
            PyUiLogger.get_logger().info(", ".join(flags) if flags else "None")

            # Log supported texture formats
            PyUiLogger.get_logger().info("  Supported texture formats:")
            for j in range(info.num_texture_formats):
                fmt = info.texture_formats[j]
                name = sdl2.SDL_GetPixelFormatName(fmt).decode()
                PyUiLogger.get_logger().info(f"    - {name}")


    @classmethod
    def log_current_renderer(cls):
        info = sdl2.SDL_RendererInfo()
        sdl2.SDL_GetRendererInfo(cls.renderer.renderer, ctypes.byref(info))
        PyUiLogger.get_logger().info(f"SDL selected renderer: {info.name.decode()}")

    @classmethod
    def log_sdl_error_if_any(cls):
        err = sdl2.SDL_GetError()
        if err:  # Only log if not empty
            PyUiLogger.get_logger().info(f"sdl2.SDL_GetError() : {err}")

    @classmethod
    def init_fonts(cls):
        # Most screens use only a few purposes, and ASCII text needs no fallback.
        # In particular, do not open all 30 fonts before the first menu is shown.
        cls.fonts = FontCache()
        cls.fallback_fonts = FontCache(PyUiConfig.get_fallback_font())

    @classmethod
    def _init_display(cls):
        if SdlBackend.get_backend() is None:  # chosen once per process, re-inits keep it
            SdlBackend.init(SdlBackendChoice().choose())
        backend = SdlBackend.get_backend()
        with TimeLogger().log_timing(f"SDL video/events initialization ({backend.NAME})", PyUiLogger.get_logger()):
            backend.init()

        # After SDL initialization, never before: SDL_Init calls
        # SDL_GL_ResetAttributes and would wipe anything set earlier. Before
        # the window, because that is when the EGL config is chosen.
        if Device.get_device().wants_gles_context():
            sdl2.SDL_GL_SetAttribute(
                sdl2.SDL_GL_CONTEXT_PROFILE_MASK,
                sdl2.SDL_GL_CONTEXT_PROFILE_ES
            )
            PyUiLogger.get_logger().info("Requesting an OpenGL ES EGL config")

        with TimeLogger().log_timing("sdl2.SDL_DisplayMode", PyUiLogger.get_logger()):    
            display_mode = sdl2.SDL_DisplayMode()
            if sdl2.SDL_GetCurrentDisplayMode(0, display_mode) != 0:
                PyUiLogger.get_logger().error("Failed to get display mode, using fallback 640x480")
                width, height = Device.get_device().screen_width(), Device.get_device().screen_height()
            else:
                width, height = display_mode.w, display_mode.h
                #PyUiLogger.get_logger().info(f"Display size: {width}x{height}")

        with TimeLogger().log_timing("SDL window", PyUiLogger.get_logger()):
            cls.window = Device.get_device().create_window(width, height)
            cls.window.show()


        with TimeLogger().log_timing("SDL renderer", PyUiLogger.get_logger()):
            sdl2.SDL_SetHint(sdl2.SDL_HINT_RENDER_SCALE_QUALITY, b"2")
            cls.renderer = SdlBackend.get_backend().Renderer(cls.window, flags=sdl2.SDL_RENDERER_ACCELERATED)

    @classmethod
    def deinit_display(cls):
        if(Device.get_device().uses_deinit_v2()):
            cls.deinit_display_v2()
        else:
            cls.deinit_display_v1()

    @classmethod
    def deinit_display_v1(cls):
        cls._unload_bg_texture()
        cls._text_texture_cache.clear_cache()
        cls._image_texture_cache.clear_cache()
        if cls.render_canvas:
            sdl2.SDL_DestroyTexture(cls.render_canvas)
            cls.render_canvas = None
        if cls.bg_canvas:
            sdl2.SDL_DestroyTexture(cls.bg_canvas)
            cls.bg_canvas = None
        if cls.renderer is not None:
            cls.renderer.destroy()
            cls.renderer = None
        if cls.window is not None:
            cls.window.close()
            cls.window = None
        cls.deinit_fonts()
        cls.bg = None

        sdl2.SDL_Quit()

    @classmethod
    def deinit_display_v2(cls):
        cls._unload_bg_texture()
        cls._text_texture_cache.clear_cache()
        cls._image_texture_cache.clear_cache()
        if cls.render_canvas:
            sdl2.SDL_DestroyTexture(cls.render_canvas)
            cls.render_canvas = None

        if cls.bg_canvas:
            sdl2.SDL_DestroyTexture(cls.bg_canvas)
            cls.bg_canvas = None

        if cls.renderer:
            cls.renderer.destroy()
            cls.renderer = None

        if cls.window:
            cls.window.close()
            cls.window = None

        cls.deinit_fonts()

        sdl2.SDL_Quit()

        import gc
        gc.collect()

        import time
        time.sleep(0.1)
        cls.bg_path = None

    @classmethod
    def clear_text_cache(cls, include_fonts=True):
        cls._text_texture_cache.clear_cache()
        if include_fonts:
            cls.deinit_fonts()
            cls.init_fonts()

    @classmethod
    def clear_image_cache(cls):
        cls._problematic_images.clear()  # the files may have been replaced
        cls._image_texture_cache.clear_cache()

    @classmethod
    def clear_cache(cls, include_fonts=True):
        cls.clear_image_cache()
        cls.clear_text_cache(include_fonts)

    @classmethod
    def deinit_fonts(cls):
        for loaded_font in cls.fonts.values():
            sdl2.sdlttf.TTF_CloseFont(loaded_font.font)
        cls.fonts.clear()

        for loaded_font in cls.fallback_fonts.values():
            sdl2.sdlttf.TTF_CloseFont(loaded_font.font)
        cls.fallback_fonts.clear()
        
        cls._glyph_cache.clear()
        cls._glyph_advances.clear()
        cls._text_sizes.clear()

    @classmethod
    def reinitialize(cls, bg=None):
        cls.deinit_display()
        cls._unload_bg_texture()
        cls._init_display()
        cls.init_fonts()
        from display.screen_capture import ScreenCapture
        ScreenCapture().ensure_canvas_for_screensaver()
        cls.restore_bg(bg)
        cls.clear("")
        cls.present()


    @classmethod
    def _unload_bg_texture(cls):
        cls.next_frame.forget()
        if cls.background_texture:
            sdl2.SDL_DestroyTexture(cls.background_texture)
            cls.background_texture = None

    @classmethod
    def restore_bg(cls, bg=None):
        if(bg is not None):
            cls.set_new_bg(bg, is_custom_theme_background=True)
        else:
            cls.set_new_bg(Theme.background(), is_custom_theme_background=False)

    @classmethod
    def set_new_bg(cls, bg_path, is_custom_theme_background, retry=True):
        start = time.perf_counter()
        if(bg_path is not None and (bg_path != cls.bg_path or cls.background_texture is None)):
            cls._unload_bg_texture()
            cls.is_custom_theme_background = is_custom_theme_background
            cls.bg_path = bg_path
            surface = Display.image_load(cls.bg_path)
            if not surface:
                PyUiLogger.get_logger().error(f"Failed to load image: {cls.bg_path}")
                return

            cls.background_texture = cls._image_texture_cache.create_texture(surface)
            sdl2.SDL_FreeSurface(surface)

            if not cls.background_texture:
                if(retry):
                    PyUiLogger.get_logger().info("Retrying bg texture")
                    cls._text_texture_cache.clear_cache()
                    cls._image_texture_cache.clear_cache()
                    cls.bg_path = None
                    cls.set_new_bg(bg_path, is_custom_theme_background, retry=False)
                else:
                    PyUiLogger.get_logger().error("Failed to create bg texture")

        elif(bg_path is None):
            PyUiLogger.get_logger().error(f"Background path none")

        # Should this count to image rendering?
        elapsed_ms = (time.perf_counter() - start) * 1000
        cls.image_render_timer+= elapsed_ms

    @classmethod
    def set_page_bg(cls, page_bg):
        if cls._screensaver_active:
            return
        background = Theme.background(page_bg)
        if(background is not None and os.path.exists(background)):
            cls.set_new_bg(background, is_custom_theme_background=True)

    @classmethod
    def set_selected_tab(cls, tab):
        cls.top_bar.set_selected_tab(tab)

    @classmethod
    def _load_font(cls, font_purpose, font_path = None):
        if(font_path is None):
            font_path = Theme.get_font(font_purpose)
        font_size = Theme.get_font_size(font_purpose)

        font = sdl2.sdlttf.TTF_OpenFont(str(font_path).encode("utf-8"), font_size)
        if not font:
            raise RuntimeError(
                f"Could not load font {font_path} : {sdl2.sdlttf.TTF_GetError().decode('utf-8')}"
            )

        line_height = sdl2.sdlttf.TTF_FontHeight(font)
        surface = sdl2.sdlttf.TTF_RenderUTF8_Blended(font, "A".encode('utf-8'), sdl2.SDL_Color(0, 0, 0))
        if not surface:
            line_height = 0
        else:
            sdl2.SDL_FreeSurface(surface)

        return LoadedFont(font, line_height, font_path)

    @classmethod
    def lock_current_image(cls):
        PyUiLogger.get_logger().info("Locking current image as background")
        if cls.bg_canvas:
            sdl2.SDL_DestroyTexture(cls.bg_canvas)
            cls.bg_canvas = None
    
        cls.bg_canvas = cls.render_canvas
        cls.render_canvas = sdl2.SDL_CreateTexture(
            cls.renderer.renderer,
            sdl2.SDL_PIXELFORMAT_ARGB1555,
            sdl2.SDL_TEXTUREACCESS_TARGET,
            Device.get_device().screen_width(),
            Device.get_device().screen_height()
        )
        sdl2.SDL_SetRenderTarget(cls.renderer.renderer, cls.render_canvas)
        sdl2.SDL_RenderCopy(cls.renderer.sdlrenderer, cls.bg_canvas, None, None)

    @classmethod
    def unlock_current_image(cls):
        PyUiLogger.get_logger().warning("Unlocking current iamge as background")
        if cls.bg_canvas:
            sdl2.SDL_DestroyTexture(cls.bg_canvas)
            cls.bg_canvas = None

    @classmethod
    def clear(cls, 
              top_bar_text, 
              hide_top_bar_icons = False,
              bottom_bar_text = None,
              render_bottom_bar_icons_and_images = True,
              force_top_and_bottom_bar = False,
              bottom_bar_hints = None):
        cls.top_bar_text = top_bar_text
        background_is_there = cls.next_frame.take_background()
        cls._frame_draws.append(("clear", cls.bg_path, cls.is_custom_theme_background,
                                 cls.bg_canvas, cls.background_texture))
            
        if background_is_there:
            pass
        elif cls.is_custom_theme_background:
            #cls.render_image(cls.bg_path, Device.get_device().screen_width()//2, Device.get_device().screen_height()//2, RenderMode.MIDDLE_CENTER_ALIGNED, Device.get_device().screen_width(), Device.get_device().screen_height(), ResizeType.ZOOM)
            cls.render_image(cls.bg_path, 0, 0, RenderMode.TOP_LEFT_ALIGNED, Device.get_device().screen_width(), Device.get_device().screen_height(), ResizeType.ZOOM)
        elif cls.bg_canvas is not None:
            sdl2.SDL_RenderCopy(cls.renderer.sdlrenderer, cls.bg_canvas, None, None)
        elif cls.background_texture is not None:
            sdl2.SDL_RenderCopy(cls.renderer.sdlrenderer, cls.background_texture, None, None)
        else:
            PyUiLogger.get_logger().warning("No background texture to render")
            

        if not Theme.render_top_and_bottom_bar_last() or force_top_and_bottom_bar:
            cls.top_bar.render_top_bar(cls.top_bar_text,hide_top_bar_icons)
            cls.bottom_bar.render_bottom_bar(bottom_bar_text, render_bottom_bar_icons_and_images=render_bottom_bar_icons_and_images, bottom_bar_hints=bottom_bar_hints)
        cls.bottom_bar_text = bottom_bar_text
        cls.bottom_bar_hints = bottom_bar_hints

    @classmethod
    def _log(cls, msg):
        if cls.debug:
            PyUiLogger.get_logger().info(msg)

    @staticmethod
    def _calculate_scaled_width_and_height(orig_w, orig_h, target_width, target_height, resize_type):
        if resize_type == ResizeType.FIT:
            if target_width and target_height:
                scale = min(target_width / orig_w, target_height / orig_h)
            elif target_width:
                scale = target_width / orig_w
            elif target_height:
                scale = target_height / orig_h
            else:
                scale = 1.0
            render_w = int(orig_w * scale)
            render_h = int(orig_h * scale)

        elif resize_type == ResizeType.ZOOM:
            if target_width and target_height:
                scale = max(target_width / orig_w, target_height / orig_h)
                render_w = int(orig_w * scale)
                render_h = int(orig_h * scale)
            else:
                render_w = orig_w
                render_h = orig_h
        else:
            render_w = orig_w
            render_h = orig_h

        return render_w, render_h


    @classmethod
    def _render_surface_texture(cls, x, y, texture, w, h, render_mode: RenderMode, texture_id,
                                scale_width=None, scale_height=None, crop_w=None, crop_h=None,
                                resize_type=ResizeType.FIT):
        #If resize_type is none set it to fit for now,
        #Need to push this further up stream though
        if(resize_type is None):
            resize_type=ResizeType.FIT
        
        orig_w = w
        orig_h = h
        render_w, render_h = cls._calculate_scaled_width_and_height(orig_w, orig_h, scale_width, scale_height, resize_type)

        # Adjust position based on render mode
        adj_x = x
        adj_y = y
                
        if resize_type == ResizeType.ZOOM and scale_width and scale_height:
            src_w = int(scale_width * (orig_w / render_w))
            src_h = int(scale_height * (orig_h / render_h))

            if YRenderOption.CENTER == render_mode.y_mode:
                adj_y = y - (scale_height or render_h) // 2
                src_y = max(0, (orig_h - src_h) // 2)
            elif YRenderOption.BOTTOM == render_mode.y_mode:
                adj_y = y - (scale_height or render_h)
                src_y = max(0, (orig_h - src_h))
            elif(YRenderOption.TOP == render_mode.y_mode):
                src_y = 0
            else:
                src_y = max(0, (orig_h - src_h) // 2)

            if XRenderOption.CENTER == render_mode.x_mode:
                adj_x = x - (scale_width or render_w) // 2
                src_x = max(0, (orig_w - src_w) // 2)
            elif XRenderOption.RIGHT == render_mode.x_mode:
                adj_x = x - (scale_width or render_w)
                src_x = max(0, orig_w - src_w)
            elif(XRenderOption.LEFT == render_mode.x_mode):
                src_x = 0
            else:
                src_x = max(0, (orig_w - src_w) // 2)

            adj_x = int(adj_x)
            adj_y = int(adj_y)

            src_rect = sdl2.SDL_Rect(src_x, src_y, src_w, src_h)
            dst_rect = sdl2.SDL_Rect(adj_x, adj_y, scale_width, scale_height)

            sdl2.SDL_RenderCopy(cls.renderer.renderer, texture, src_rect, dst_rect)
            if cls.recording is not None:
                cls.recording.add_copy(texture, src_rect, dst_rect)

            return scale_width, scale_height
        else:
                
            if XRenderOption.CENTER == render_mode.x_mode:
                adj_x = x - (render_w) // 2
            elif XRenderOption.RIGHT == render_mode.x_mode:
                adj_x = x - (render_w)

            if YRenderOption.CENTER == render_mode.y_mode:
                adj_y = y - (render_h) // 2
            elif YRenderOption.BOTTOM == render_mode.y_mode:
                adj_y = y - (render_h)

            adj_x = int(adj_x)
            adj_y = int(adj_y)

            # Handle regular FIT or uncropped draw
            if crop_w is None and crop_h is None:
                rect = sdl2.SDL_Rect(adj_x, adj_y, render_w, render_h)
                sdl2.SDL_RenderCopy(cls.renderer.renderer, texture, None, rect)
                if cls.recording is not None:
                    cls.recording.add_copy(texture, None, rect)
            else:
                if crop_w is None or crop_w > orig_w:
                    crop_w = orig_w
                if crop_h is None or crop_h > orig_h:
                    crop_h = orig_h

                crop_x = 0
                if XRenderOption.CENTER == render_mode.x_mode and crop_w < orig_w:
                    crop_x = (orig_w - crop_w) // 2
                    adj_x = int(x - crop_w // 2)

                src_rect = sdl2.SDL_Rect(crop_x, 0, crop_w, crop_h)
                dst_rect = sdl2.SDL_Rect(adj_x, adj_y, crop_w, crop_h)
                sdl2.SDL_RenderCopy(cls.renderer.renderer, texture, src_rect, dst_rect)
                if cls.recording is not None:
                    cls.recording.add_copy(texture, src_rect, dst_rect)

            return render_w, render_h

    @classmethod
    def log_sdl_error_and_clear_cache_image(cls, image_path=None):
        err = sdl2.sdlttf.TTF_GetError()
        err_msg = err.decode('utf-8') if err else "Unknown error"
        PyUiLogger.get_logger().warning(f"SDL Error received on loading {image_path} : {err_msg}")
        
        if any(keyword in err_msg for keyword in cls._problematic_image_keywords):
            if(image_path is not None):
                cls._problematic_images.add(image_path)
                PyUiLogger.get_logger().warning(f"Marking as image to permanently stop trying to load: {image_path}")
            
            return False
        else:
            PyUiLogger.get_logger().warning(f"Clearing cache : {err_msg}")
            cls._text_texture_cache.clear_cache()
            cls._image_texture_cache.clear_cache()
            return True


    @classmethod
    def log_sdl_error_and_clear_cache_text(cls, text,purpose):
        err = sdl2.sdlttf.TTF_GetError()
        err_msg = err.decode('utf-8') if err else "Unknown error"
        
        if not (any(keyword in err_msg for keyword in cls._problematic_image_keywords)):
            PyUiLogger.get_logger().warning(f"SDL Error received on loading {text} w/ purpose {purpose}")
            PyUiLogger.get_logger().warning(f"Clearing cache : {err_msg}")
            cls._text_texture_cache.clear_cache()
            cls._image_texture_cache.clear_cache()
            return True
        
        return False
    
    @classmethod
    def _font_has_glyph(cls, font, char):
        codepoint = ord(char)

        # Get a hashable key from the SDL font pointer.
        font_address = ctypes.cast(font, ctypes.c_void_p).value
        key = (font_address, codepoint)

        cached = cls._glyph_cache.get(key)
        if cached is not None:
            return cached

        if codepoint > 0xFFFF and not cls._glyph_supports_32bit:
            result = False
        else:
            result = bool(cls._glyph_is_provided(font, codepoint))

        cls._glyph_cache[key] = result
        return result

    @classmethod
    def requires_fallback_font(cls, text, purpose):
        if not text or text.isascii():
            return False
        primary_font = cls.fonts[purpose]
        if all(
            cls._font_has_glyph(primary_font.font, char)
            for char in text
        ):
            return False
        else:
            return True

    @classmethod
    def render_text(cls, text, x, y, color, purpose: FontPurpose,
                    render_mode=RenderMode.TOP_LEFT_ALIGNED,
                    crop_w=None, crop_h=None, alpha=None, allow_fallback_font_for_missing_glyphs=True):
        #with log_timing("Display.render_text", PyUiLogger.get_logger()):    
            if cls.rehearsal is not None:
                cls.rehearsal.checkpoint()
            cls._frame_draws.append(("text", text, x, y, color, purpose, render_mode,
                                     crop_w, crop_h, alpha, allow_fallback_font_for_missing_glyphs))
            start = time.perf_counter()

            primary_font = cls.fonts[purpose]
            # Don't allow fallback -> Just render normally
            if(not allow_fallback_font_for_missing_glyphs or not cls.requires_fallback_font(text, purpose)):
                w,h = cls.render_text_using_font(primary_font, text,x,y,color,purpose,render_mode,crop_w,crop_h,alpha)
            else:
                fallback_font = cls.fallback_fonts[purpose]
                w,h = cls.render_text_using_font(fallback_font, text,x,y,color,purpose,render_mode,crop_w,crop_h,alpha)
            
            elapsed_ms = (time.perf_counter() - start) * 1000
            cls.text_render_timer += elapsed_ms
            return w,h
    
    @classmethod
    def render_text_using_font(cls, loaded_font, text, x, y, color, purpose: FontPurpose, render_mode=RenderMode.TOP_LEFT_ALIGNED,
                    crop_w=None, crop_h=None, alpha=None):
        cache : CachedImageTexture = cls._text_texture_cache.get_texture(text, purpose, color)
        if cache is None:  # one that has a texture was split before that was made
            text = Display.split_message(text, purpose, clip_to_device_width=False)[0]
            if(text is None or len(text) == 0):
                return 0, 0
            cache = cls._text_texture_cache.get_texture(text, purpose, color)
        cached = True
        texture_w = None
        texture_h = None
        if cache and alpha is None:
            texture = cache.texture
            texture_w = cache.width
            texture_h = cache.height
        else:
            sdl_color = sdl2.SDL_Color(color[0], color[1], color[2])
            surface = sdl2.sdlttf.TTF_RenderUTF8_Blended(loaded_font.font, text.encode('utf-8'), sdl_color)
            if not surface:
                if not cls.log_sdl_error_and_clear_cache_text(text,purpose):
                    return 0, 0
                surface = sdl2.sdlttf.TTF_RenderUTF8_Blended(loaded_font.font, text.encode('utf-8'), sdl_color)
                if not surface:
                    PyUiLogger.get_logger().error(f"Failed to render text surface for {text}: {sdl2.sdlttf.TTF_GetError().decode('utf-8')}")
                    return 0, 0

            texture = cls._image_texture_cache.create_texture(surface)
            if not texture:
                if not cls.log_sdl_error_and_clear_cache_text(text,purpose):
                    sdl2.SDL_FreeSurface(surface)
                    return 0, 0
                texture = sdl2.SDL_CreateTextureFromSurface(cls.renderer.renderer, surface)
                if not texture:
                    err = sdl2.sdlttf.TTF_GetError()
                    err_msg = err.decode('utf-8') if err else "Unknown error"
                    PyUiLogger.get_logger().error(f"Failed to create texture from surface {text}: {sdl2.sdlttf.TTF_GetError().decode('utf-8')} : {err_msg}")
                    PyUiLogger.get_logger().error(f"Surface w,h: {surface.contents.w},{surface.contents.h}")
                    sdl2.SDL_FreeSurface(surface)
                    return 0, 0

            if(alpha is not None):
                if cls.recording is not None:
                    cls.recording.cannot_repeat()  # its texture is not kept
                sdl2.SDL_SetTextureBlendMode(texture, sdl2.SDL_BLENDMODE_BLEND)
                sdl2.SDL_SetTextureAlphaMod(texture, alpha)
                w,h = cls._render_surface_texture(
                        x=x,
                        y=y, 
                        texture=texture, 
                        w=surface.contents.w, 
                        h=surface.contents.h,
                        render_mode=render_mode, 
                        texture_id=text, 
                        crop_w=crop_w, 
                        crop_h=crop_h)
                sdl2.SDL_DestroyTexture(texture)
                sdl2.SDL_FreeSurface(surface)
                return w,h
            else:
                cached = cls._text_texture_cache.add_texture(text, purpose, color, surface, texture)
                texture_w = surface.contents.w
                texture_h = surface.contents.h
                sdl2.SDL_FreeSurface(surface)


        w,h = cls._render_surface_texture(
                x=x,
                y=y, 
                texture=texture, 
                w=texture_w, 
                h=texture_h,
                render_mode=render_mode, 
                texture_id=text, 
                crop_w=crop_w, 
                crop_h=crop_h)
        
        if not cached:
            sdl2.SDL_DestroyTexture(texture)
    

        return w,h

    @classmethod
    def render_scrolling_text(cls, text, x, y, color, purpose: FontPurpose,
                              render_mode=RenderMode.MIDDLE_LEFT_ALIGNED,
                              viewport_width=None, scroll_offset=0):
        """Draw a scrolling line from one cached text texture inside a fixed viewport.

        The original text texture is reused for every frame. SDL_RenderCopy draws
        the visible portions of at most two repetitions; no per-frame text strings
        or textures are created.
        """
        if not text or viewport_width is None or viewport_width <= 0:
            return cls.render_text(text, x, y, color, purpose, render_mode)

        if cls.recording is not None:
            cls.recording.cannot_repeat()
        text = cls.split_message(text, purpose, clip_to_device_width=False)[0]
        if not text:
            return 0, 0

        loaded_font = (
            cls.fallback_fonts[purpose]
            if cls.requires_fallback_font(text, purpose)
            else cls.fonts[purpose]
        )
        cached = cls._text_texture_cache.get_texture(text, purpose, color)
        if cached is None:
            sdl_color = sdl2.SDL_Color(color[0], color[1], color[2])
            surface = sdl2.sdlttf.TTF_RenderUTF8_Blended(
                loaded_font.font, text.encode("utf-8"), sdl_color
            )
            if not surface:
                PyUiLogger.get_logger().error(
                    f"Failed to render scrolling text surface for {text}: "
                    f"{sdl2.sdlttf.TTF_GetError().decode('utf-8')}"
                )
                return 0, 0

            texture = cls._image_texture_cache.create_texture(surface)
            if not texture:
                PyUiLogger.get_logger().error(
                    f"Failed to create scrolling text texture for {text}: "
                    f"{sdl2.SDL_GetError().decode('utf-8')}"
                )
                sdl2.SDL_FreeSurface(surface)
                return 0, 0

            cls._text_texture_cache.add_texture(text, purpose, color, surface, texture)
            texture_width = surface.contents.w
            texture_height = surface.contents.h
            sdl2.SDL_FreeSurface(surface)
        else:
            texture = cached.texture
            texture_width = cached.width
            texture_height = cached.height

        if render_mode.x_mode == XRenderOption.CENTER:
            viewport_left = int(x - viewport_width // 2)
            text_left = viewport_left + (viewport_width - texture_width) // 2
        elif render_mode.x_mode == XRenderOption.RIGHT:
            viewport_left = int(x - viewport_width)
            text_left = viewport_left + viewport_width - texture_width
        else:
            viewport_left = int(x)
            text_left = viewport_left

        if render_mode.y_mode == YRenderOption.CENTER:
            text_top = int(y - texture_height // 2)
        elif render_mode.y_mode == YRenderOption.BOTTOM:
            text_top = int(y - texture_height)
        else:
            text_top = int(y)

        space_width, _ = cls.get_space_dimensions(purpose)
        gap_width = max(space_width * 8, viewport_width - texture_width)
        period = texture_width + gap_width
        offset = int(scroll_offset) % period
        first_left = text_left - offset
        viewport_right = viewport_left + viewport_width

        cls._frame_draws.append((
            "scroll_text", text, x, y, color, purpose, render_mode,
            viewport_width, int(scroll_offset)
        ))

        for copy_left in (first_left, first_left + period):
            visible_left = max(viewport_left, copy_left)
            visible_right = min(viewport_right, copy_left + texture_width)
            if visible_right <= visible_left:
                continue

            visible_width = visible_right - visible_left
            source_rect = sdl2.SDL_Rect(
                visible_left - copy_left, 0, visible_width, texture_height
            )
            destination_rect = sdl2.SDL_Rect(
                visible_left, text_top, visible_width, texture_height
            )
            if sdl2.SDL_RenderCopy(
                cls.renderer.renderer, texture, source_rect, destination_rect
            ) != 0:
                PyUiLogger.get_logger().warning(
                    f"Could not draw scrolling text: {sdl2.SDL_GetError().decode('utf-8')}"
                )

        return texture_width, texture_height

    @classmethod
    def render_text_centered(cls, text, x, y, color, purpose: FontPurpose):
        return cls.render_text(text, x, y, color, purpose, RenderMode.TOP_CENTER_ALIGNED)

    @classmethod
    def image_load(cls, image_path):
        #PyUiLogger.get_logger().info(f"Loading {image_path}")
        return sdl2.sdlimage.IMG_Load(image_path.encode("utf-8"))

    @classmethod
    def get_source_image_dimensions(cls, img):
        if img is None:
            return 0, 0

        surface = cls.image_load(img)
        if not surface:
            return 0, 0

        width, height = surface.contents.w, surface.contents.h
        sdl2.SDL_FreeSurface(surface)
        return width, height

    @classmethod
    def _fit_to_max_texture_size(cls, width, height):
        device = Device.get_device()
        return min(width, device.max_texture_width()), min(height, device.max_texture_height())

    @classmethod
    def crop_surface_to_max_texture_size(cls, surface, image_path):
        """Center-crop a surface to the device's max texture size. Frees the surface passed in."""
        width, height = surface.contents.w, surface.contents.h
        crop_w, crop_h = cls._fit_to_max_texture_size(width, height)
        if crop_w == width and crop_h == height:
            return surface

        pixel_format = surface.contents.format.contents
        cropped = sdl2.SDL_CreateRGBSurfaceWithFormat(0, crop_w, crop_h, pixel_format.BitsPerPixel, pixel_format.format)
        if cropped:
            # Blending would mix the source pixels with the new surface's contents; copy them as they are
            sdl2.SDL_SetSurfaceBlendMode(surface, sdl2.SDL_BLENDMODE_NONE)
            src_rect = sdl2.SDL_Rect((width - crop_w) // 2, (height - crop_h) // 2, crop_w, crop_h)
            sdl2.SDL_BlitSurface(surface, src_rect, cropped, None)
            PyUiLogger.get_logger().info(f"Cropped {image_path} from {width} x {height} to {crop_w} x {crop_h} to fit the texture limit")
        else:
            PyUiLogger.get_logger().error(f"Could not create a cropped surface for {image_path}: {sdl2.SDL_GetError().decode()}")

        sdl2.SDL_FreeSurface(surface)
        return cropped

    @classmethod
    def _load_render_surface(cls, image_path):
        surface = cls.convert_surface_to_safe_format(cls.image_load(image_path))
        if not surface:
            return None
        return cls.crop_surface_to_max_texture_size(surface, image_path)
    
    @classmethod
    def convert_surface_to_safe_format(cls, surface):
        if(Device.get_device().might_require_surface_format_conversion() and surface):
            surface_format = surface.contents.format.contents.format
            if surface_format not in cls.supported_formats:
                # Convert to safe format
                converted_surface = sdl2.SDL_ConvertSurfaceFormat(
                    surface, sdl2.SDL_PIXELFORMAT_ARGB1555, 0
                )
                sdl2.SDL_FreeSurface(surface)
                surface = converted_surface

        return surface
                     
    @classmethod
    def render_image(cls, image_path: str, x: int, y: int, render_mode=RenderMode.TOP_LEFT_ALIGNED, target_width=None, target_height=None, resize_type=None, crop_w=None, crop_h=None):        
        #with log_timing("Display.render_image", PyUiLogger.get_logger()):    
            if cls.rehearsal is not None:
                cls.rehearsal.checkpoint()
            cls._frame_draws.append(("image", image_path, x, y, render_mode, target_width,
                                     target_height, resize_type, crop_w, crop_h))
            start = time.perf_counter()
            if(image_path is None or image_path in cls._problematic_images):
                return 0, 0

            cache : CachedImageTexture = cls._image_texture_cache.get_texture(image_path)
            cached = True
            texture_w = None
            texture_h = None
            if cache:
                texture = cache.texture
                texture_w = cache.width
                texture_h = cache.height
            else:
                surface = cls._load_render_surface(image_path)
                if not surface:
                    if not cls.log_sdl_error_and_clear_cache_image(image_path):
                        elapsed_ms = (time.perf_counter() - start) * 1000
                        cls.image_render_timer+= elapsed_ms
                        return 0,0
                    surface = cls._load_render_surface(image_path)
                    if not surface:
                        # Freeing memory did not help, so it is the image: do not empty the caches for it every frame
                        PyUiLogger.get_logger().error(f"Failed to load image, not trying it again: {image_path}")
                        cls._problematic_images.add(image_path)
                        elapsed_ms = (time.perf_counter() - start) * 1000
                        cls.image_render_timer+= elapsed_ms
                        return 0, 0



                texture = cls._image_texture_cache.create_texture(surface)

                surface_width = surface.contents.w
                surface_height = surface.contents.h

                if not texture:
                    if not cls.log_sdl_error_and_clear_cache_image(image_path):
                        sdl2.SDL_FreeSurface(surface)
                        elapsed_ms = (time.perf_counter() - start) * 1000
                        cls.image_render_timer+= elapsed_ms
                        elapsed_ms = (time.perf_counter() - start) * 1000
                        cls.image_render_timer+= elapsed_ms
                        return 0,0

                    texture = sdl2.SDL_CreateTextureFromSurface(cls.renderer.renderer, surface)
                    if not texture:
                        sdl2.SDL_FreeSurface(surface)
                        PyUiLogger.get_logger().info(f"{image_path} : {surface_width} x {surface_height}")
                        PyUiLogger.get_logger().error("Failed to create texture from surface")
                        cls._text_texture_cache.clear_cache()
                        cls._image_texture_cache.clear_cache()
                        elapsed_ms = (time.perf_counter() - start) * 1000
                        cls.image_render_timer+= elapsed_ms
                        return 0, 0

                sdl2.SDL_SetTextureBlendMode(texture, sdl2.SDL_BLENDMODE_BLEND)
                cached = cls._image_texture_cache.add_texture(image_path,surface, texture)
                texture_w = surface.contents.w
                texture_h = surface.contents.h
                sdl2.SDL_FreeSurface(surface)

            final_w,final_h = cls._render_surface_texture(x=x, 
                                            y=y, 
                                            texture=texture, 
                                            w=texture_w, 
                                            h=texture_h,
                                            render_mode=render_mode, 
                                            scale_width=target_width, 
                                            scale_height=target_height,
                                            resize_type=resize_type, 
                                            texture_id=image_path,
                                            crop_w=crop_w, crop_h=crop_h)
            
            if(not cached):
                sdl2.SDL_DestroyTexture(texture)
                PyUiLogger.get_logger().info(f"Destroyed {image_path}. Image cache size is {cls._image_texture_cache.size()}");


            elapsed_ms = (time.perf_counter() - start) * 1000
            cls.image_render_timer+= elapsed_ms
            return final_w,final_h

    @classmethod
    def render_image_centered(cls, image_path: str, x: int, y: int, target_width=None, target_height=None):
        return cls.render_image(image_path, x, y, RenderMode.TOP_CENTER_ALIGNED, target_width, target_height)

    @classmethod
    def render_box(cls, color, x, y, w, h):
        cls._frame_draws.append(("box", color, x, y, w, h))
        if cls.recording is not None:
            cls.recording.cannot_repeat()
        sdl2.SDL_SetRenderDrawColor(cls.renderer.renderer, color[0], color[1], color[2], 255)
        rect = sdl2.SDL_Rect(x, y, w, h)
        sdl2.SDL_RenderFillRect(cls.renderer.renderer, rect)


    @classmethod
    def get_line_height(cls, purpose: FontPurpose):
        return cls.fonts[purpose].line_height

    @classmethod
    def scale_texture_to_fit(cls, src_texture: sdl2.SDL_Texture, target_width: int, target_height: int) -> sdl2.SDL_Texture:
        width = sdl2.c_int()
        height = sdl2.c_int()
        sdl2.SDL_QueryTexture(src_texture, None, None, width, height)

        src_w = width.value
        src_h = height.value

        scale = min(target_width / src_w, target_height / src_h)
        new_width = int(src_w * scale)
        new_height = int(src_h * scale)

        offset_x = (target_width - new_width) // 2
        offset_y = (target_height - new_height) // 2

        scaled_texture = sdl2.SDL_CreateTexture(
            cls.renderer.sdlrenderer,
            sdl2.SDL_PIXELFORMAT_ARGB1555,
            sdl2.SDL_TEXTUREACCESS_TARGET,
            target_width,
            target_height
        )

        if not scaled_texture:
            raise RuntimeError("Failed to create scaled texture")

        old_target = sdl2.SDL_GetRenderTarget(cls.renderer.sdlrenderer)

        sdl2.SDL_SetTextureBlendMode(src_texture, sdl2.SDL_BLENDMODE_BLEND)
        sdl2.SDL_SetTextureBlendMode(scaled_texture, sdl2.SDL_BLENDMODE_BLEND)

        sdl2.SDL_SetRenderTarget(cls.renderer.sdlrenderer, scaled_texture)
        sdl2.SDL_SetRenderDrawColor(cls.renderer.sdlrenderer, 0, 0, 0, 0)
        sdl2.SDL_RenderClear(cls.renderer.sdlrenderer)

        dest_rect = sdl2.SDL_Rect(offset_x, offset_y, new_width, new_height)
        sdl2.SDL_RenderCopy(cls.renderer.sdlrenderer, src_texture, None, dest_rect)

        sdl2.SDL_SetRenderTarget(cls.renderer.sdlrenderer, old_target)
        return scaled_texture

    FADE_DURATION_MS = 96  # 0.25 seconds

    @classmethod
    def fade_transition(cls, texture1, texture2):
        renderer = cls.renderer.renderer

        # Get renderer output size (window size)
        width = ctypes.c_int()
        height = ctypes.c_int()
        sdl2.SDL_GetRendererOutputSize(renderer, width, height)

        # Create an intermediate render target texture
        render_target = sdl2.SDL_CreateTexture(
            renderer,
            sdl2.SDL_PIXELFORMAT_ARGB1555,
            sdl2.SDL_TEXTUREACCESS_TARGET,
            width.value, height.value
        )

        # Enable blending on both target and texture2
        sdl2.SDL_SetTextureBlendMode(texture2, sdl2.SDL_BLENDMODE_BLEND)
        sdl2.SDL_SetTextureBlendMode(render_target, sdl2.SDL_BLENDMODE_BLEND)

        TARGET_FRAME_MS = 16
        start_time = sdl2.SDL_GetTicks()

        while True:
            frame_start = sdl2.SDL_GetTicks()

            now = sdl2.SDL_GetTicks()
            elapsed = now - start_time
            alpha = int(255 * (elapsed / cls.FADE_DURATION_MS))
            if alpha > 255:
                alpha = 255

            sdl2.SDL_SetTextureAlphaMod(texture2, alpha)

            # Set render target to the intermediate texture
            sdl2.SDL_SetRenderTarget(renderer, render_target)

            # Composite both images into the target
            sdl2.SDL_RenderClear(renderer)
            sdl2.SDL_RenderCopy(renderer, texture1, None, None)
            sdl2.SDL_RenderCopy(renderer, texture2, None, None)

            # Set render target back to default (the screen)
            sdl2.SDL_SetRenderTarget(renderer, None)

            # Draw final composited texture to the screen
            sdl2.SDL_RenderClear(renderer)
            sdl2.SDL_RenderCopy(renderer, render_target, None, None)
            sdl2.SDL_RenderPresent(renderer)

            if alpha == 255:
                break

            # Frame pacing
            #frame_time = sdl2.SDL_GetTicks() - frame_start
            #delay = TARGET_FRAME_MS - frame_time
            #if delay > 0:
            #    sdl2.SDL_Delay(delay)

        # Cleanup render target (optional, good practice)
        sdl2.SDL_DestroyTexture(render_target)


    @classmethod
    def rotate_canvas(cls) -> sdl2.SDL_Texture:
        """
        Rotates a texture by a given angle (supports 90, 180, 270) without scaling.
        Returns a new texture with dimensions swapped if needed.
        """
        # Query source texture size
        w = sdl2.c_int()
        h = sdl2.c_int()
        query_texture_result = sdl2.SDL_QueryTexture(cls.render_canvas, None, None, w, h)
        
        if query_texture_result != 0:
            # Destroy the old texture if it exists
            if cls.render_canvas:
                sdl2.SDL_DestroyTexture(cls.render_canvas)
                cls.render_canvas = None

            # Decide default size (fallback to current display size)
            width, height = Device.get_device().screen_width(), Device.get_device().screen_height()

            cls.render_canvas = sdl2.SDL_CreateTexture(
                cls.renderer.sdlrenderer,
                sdl2.SDL_PIXELFORMAT_ARGB1555,
                sdl2.SDL_TEXTUREACCESS_TARGET,
                width,
                height
            )
            if not cls.render_canvas:
                PyUiLogger.get_logger().error("Failed to recreate render_canvas: " + sdl2.SDL_GetError().decode())
                return None        
            
        src_w, src_h = w.value, h.value

        # Determine new target size after rotation
        angle_mod = Device.get_device().screen_rotation() % 360
        if angle_mod in (90, 270):
            new_w, new_h = src_h, src_w
        else:
            new_w, new_h = src_w, src_h

        # Create a new target texture
        rotated_texture = sdl2.SDL_CreateTexture(
            cls.renderer.sdlrenderer,
            sdl2.SDL_PIXELFORMAT_ARGB1555,
            sdl2.SDL_TEXTUREACCESS_TARGET,
            new_w,
            new_h
        )
        if not rotated_texture:
            PyUiLogger.get_logger().error(f"new_w = {new_w}, new_h = {new_h}")
            PyUiLogger.get_logger().error("Failed to create target texture: " + sdl2.SDL_GetError().decode())
            return None

        # Set render target
        sdl2.SDL_SetRenderTarget(cls.renderer.sdlrenderer, rotated_texture)
        
        # Clear it
        sdl2.SDL_SetRenderDrawColor(cls.renderer.sdlrenderer, 0, 0, 0, 0)
        sdl2.SDL_RenderClear(cls.renderer.sdlrenderer)

        # Destination rectangle uses **original texture size** (no scaling)
        dst_rect = sdl2.SDL_Rect(
            (new_w - src_w) // 2,  # center horizontally
            (new_h - src_h) // 2,  # center vertically
            src_w,
            src_h
        )

        # Center of rotation inside the dst_rect
        center = sdl2.SDL_Point(src_w // 2, src_h // 2)

        # Render with rotation
        sdl2.SDL_RenderCopyEx(
            cls.renderer.sdlrenderer,
            cls.render_canvas,
            None,
            dst_rect,
            Device.get_device().screen_rotation(),
            center,
            sdl2.SDL_FLIP_NONE
        )

        # Reset render target
        sdl2.SDL_SetRenderTarget(cls.renderer.sdlrenderer, None)

        return rotated_texture


    start = 0
    @classmethod
    def present(cls, fade=False):
            Shutdown.get_shutdown().checkpoint()
            if cls.next_frame.is_drawn() and not cls._frame_draws:
                return  # nothing was drawn since the last frame, and that is not there any more
            present_start = time.perf_counter()

            if Theme.render_top_and_bottom_bar_last():
                cls.top_bar.render_top_bar(cls.top_bar_text)
                cls.bottom_bar.render_bottom_bar(cls.bottom_bar_text, bottom_bar_hints=cls.bottom_bar_hints)
                if cls._add_index_last_args is not None:
                    cls.add_index_text(*cls._add_index_last_args)
                    cls._add_index_last_args = None
                cls.bottom_bar_text = None
                cls.bottom_bar_hints = None

            if cls.rehearsal is not None:
                cls.rehearsal.frame_drawn()

            cls._copy_canvas_to_window(fade)
            cls.pace_frame()
            cls.renderer.present()
            sdl2.SDL_SetRenderTarget(cls.renderer.renderer, cls.render_canvas)
            cls._frame_presented()
            elapsed_ms = (time.perf_counter() - cls.start) * 1000
            present_elapsed_ms = (time.perf_counter() - present_start) * 1000
            #PyUiLogger.get_logger().info(f"frametime was {elapsed_ms:.1f} mS")
            #PyUiLogger.get_logger().info(f"frametime without sdl2 {elapsed_ms - present_elapsed_ms - cls.text_render_timer - cls.image_render_timer:.1f} mS")

            cls.frame_timer = 0
            cls.text_render_timer = 0
            cls.image_render_timer = 0

            Device.get_device().post_present_operations()
            cls.next_frame.draw_ahead()
            cls.start = time.perf_counter()

    @classmethod
    def _copy_canvas_to_window(cls, fade=False):
        sdl2.SDL_SetRenderTarget(cls.renderer.renderer, None)
        if not cls.render_canvas and Device.get_device().screen_rotation() == 0:
            return  # there was no memory for one: it was all drawn to the window

        if Device.get_device().should_scale_screen():
            scaled_canvas = cls.scale_texture_to_fit(cls.render_canvas, Device.get_device().output_screen_width(), Device.get_device().output_screen_height())
            sdl2.SDL_RenderCopy(cls.renderer.sdlrenderer, scaled_canvas, None, None)
            sdl2.SDL_DestroyTexture(scaled_canvas)
        elif(0 == Device.get_device().screen_rotation()):
            if(fade):
                cls.fade_transition(cls.bg_canvas, cls.render_canvas)
            else:
                sdl2.SDL_RenderCopy(cls.renderer.sdlrenderer, cls.render_canvas, None, None)
        else:
            rotated_texture = cls.rotate_canvas()
            if(rotated_texture is not None):
                sdl2.SDL_RenderCopy(cls.renderer.sdlrenderer, rotated_texture, None, None)
                sdl2.SDL_DestroyTexture(rotated_texture)  # free GPU memory
        # Deliberately NOT resetting the render target to the canvas here: on SDL's
        # opengl+wayland driver, switching the target away from the window before the swap
        # stops the buffer from being committed, so the compositor never maps the window.
        # Each caller presents first and resets to the canvas after presenting.

    @classmethod
    def present_farewell(cls):
        """The shutdown screen in the message writer's layout, presented at once: no
        menu bars, no frame pacing, no post-present work."""
        cls.rehearsal = None
        renderer = cls.renderer.renderer
        sdl2.SDL_SetRenderTarget(renderer, cls.render_canvas)
        sdl2.SDL_SetRenderDrawColor(renderer, 0, 0, 0, 255)
        sdl2.SDL_RenderClear(renderer)
        if cls.background_texture is not None:
            sdl2.SDL_RenderCopy(renderer, cls.background_texture, None, None)
        cls.render_image_and_text(
            image_path=Theme.get_shutdown_image(),
            text=Language.label("poweringOff", "Powering off..."),
            height_percent=33,
            image_y_percent=10,
            text_y_percent=60,
        )
        cls._copy_canvas_to_window()
        cls.renderer.present()
        sdl2.SDL_SetRenderTarget(cls.renderer.renderer, cls.render_canvas)

    @classmethod
    def render_image_and_text(cls, image_path, text, height_percent, image_y_percent, text_y_percent):
        """An image centred above a message, as percentages of the usable height. Draws
        only: no clear, no present."""
        padding = cls.get_top_bar_height()
        usable_height = cls.get_usable_screen_height()
        image_height = int(usable_height * (height_percent / 100))
        image_y = int(image_y_percent / 100 * usable_height) + padding
        text_y = int(text_y_percent / 100 * usable_height) + padding
        lines = cls.split_message(text, FontPurpose.LIST, clip_to_device_width=True)

        # A message too long for the space under text_y would run into the bottom bar:
        # start it higher, and shrink the image if the text then reaches it.
        _, line_h = Display.get_text_dimensions(FontPurpose.LIST, "W")
        line_step = line_h + int(5 * Device.get_device().screen_height() / 480)
        text_h = (len(lines) - 1) * line_step + line_h if lines else 0
        text_bottom = min(padding + usable_height, Device.get_device().screen_height())
        if text_y + text_h > text_bottom:
            text_y = max(padding, text_bottom - text_h)
            gap = int(10 * Device.get_device().screen_height() / 480)
            image_height = min(image_height, text_y - gap - image_y)

        if image_height > 0:
            cls.render_image(
                image_path,
                Device.get_device().screen_width() // 2,
                image_y,
                RenderMode.TOP_CENTER_ALIGNED,
                Device.get_device().screen_width(),
                image_height
            )
        cls.write_message_multiline_starting_height_specified(lines, text_y)

    @classmethod
    def after_next_present(cls, callback):
        """Run callback once on the UI thread after the next completed frame."""
        cls._after_present.append(callback)

    @classmethod
    def _frame_presented(cls):
        now = time.monotonic()
        if cls._frame_draws != cls._shown_draws:
            cls._screen_changed(now)
        else:
            cls._unchanged_frames += 1
        cls._shown_draws, cls._frame_draws = cls._frame_draws, []
        cls._last_present_time = now
        callbacks, cls._after_present = cls._after_present, []
        for callback in callbacks:
            callback()

    @classmethod
    def _screen_changed(cls, now=None):
        # Restarts the wait before Controller.get_input lets the screen go idle.
        cls._last_change_time = time.monotonic() if now is None else now
        cls._unchanged_frames = 0

    @classmethod
    def last_change_time(cls):
        """When a presented frame last differed from the one before it (time.monotonic())."""
        return cls._last_change_time

    @classmethod
    def last_present_time(cls):
        """When the last frame was presented (time.monotonic())."""
        return cls._last_present_time

    @classmethod
    def unchanged_frames(cls):
        """How many frames in a row have been presented the same as the one before."""
        return cls._unchanged_frames

    @classmethod
    def pace_frame(cls):
        frequency = sdl2.SDL_GetPerformanceFrequency()
        frame_time = frequency / 60
        now = sdl2.SDL_GetPerformanceCounter()

        target = cls._last_frame_time + frame_time
        remaining = (target - now) / frequency
        target_remaining_for_high_perf_wait = 0.002

        if remaining > target_remaining_for_high_perf_wait:
            sdl2.SDL_Delay(int((remaining - target_remaining_for_high_perf_wait) * 1000))

        while (now := sdl2.SDL_GetPerformanceCounter()) < target:
            pass

        cls._last_frame_time = now
        
    @classmethod
    def blank_screen(cls):
        if cls._screensaver_active:
            return
        cls._screensaver_active = True
        from display.screensaver import ScreenSaver
        # The layout editor may have left a copy of an older screen behind
        ScreenSaver.clear_cache()
        ScreenSaver.render()

        # Sitting on a still screensaver there is nothing left to do, so let the
        # device idle down. Rendering first means ScreenSaver knows by now whether
        # the background animates; gif and box art are left alone because they
        # carry on doing real work.
        if Theme.get_screensaver_low_power() and not ScreenSaver.is_animating():
            try:
                Device.get_device().set_cpu_low_power()
                cls._screensaver_lowered_cpu = True
            except Exception as e:
                PyUiLogger.get_logger().warning(f"Could not lower CPU for screensaver: {e}")

        if Theme.get_screensaver_dim_backlight() and not ScreenSaver.is_animating():
            try:
                cls._screensaver_dimmed = Device.get_device().dim_backlight_for_screensaver()
            except Exception as e:
                PyUiLogger.get_logger().warning(f"Could not dim backlight for screensaver: {e}")

    @classmethod
    def restore_from_blank(cls):
        if not cls._screensaver_active:
            return

        if cls._screensaver_dimmed:
            cls._screensaver_dimmed = False
            try:
                Device.get_device().restore_backlight_after_screensaver()
            except Exception as e:
                PyUiLogger.get_logger().warning(f"Could not restore backlight after screensaver: {e}")

        # Before anything redraws, so waking up doesn't happen at idle clocks.
        if cls._screensaver_lowered_cpu:
            cls._screensaver_lowered_cpu = False
            try:
                Device.get_device().set_cpu_normal()
            except Exception as e:
                PyUiLogger.get_logger().warning(f"Could not restore CPU after screensaver: {e}")

        cls._screensaver_active = False

    #TODO make default false and fix everywhere
    @classmethod
    def get_top_bar_height(cls, force_include_top_bar = True):
        return 0 if Theme.ignore_top_and_bottom_bar_for_layout() and not force_include_top_bar else cls.top_bar.get_top_bar_height()

    @classmethod
    def get_bottom_bar_height(cls):
        return 0 if Theme.ignore_top_and_bottom_bar_for_layout() else cls.bottom_bar.get_bottom_bar_height()

    @classmethod
    def get_usable_screen_height(cls, force_include_top_bar = False):
        return Device.get_device().screen_height() if Theme.ignore_top_and_bottom_bar_for_layout() and not force_include_top_bar else Device.get_device().screen_height() - cls.get_bottom_bar_height() - cls.get_top_bar_height()

    @classmethod
    def get_center_of_usable_screen_height(cls, force_include_top_bar = False):
        return ((Device.get_device().screen_height() - cls.get_bottom_bar_height() - cls.get_top_bar_height(force_include_top_bar)) // 2) + cls.get_top_bar_height(force_include_top_bar)

    @classmethod
    def get_image_dimensions(cls, img):
        if img is None:
            return 0, 0

        # Reuse dimensions from the image texture cache if available
        cached = cls._image_texture_cache.get_texture(img)
        if cached is not None:
            return cached.width, cached.height

        # Fall back to loading the image if it isn't cached; report the size it will be drawn at
        width, height = cls.get_source_image_dimensions(img)
        return cls._fit_to_max_texture_size(width, height)

    @classmethod
    def get_space_dimensions(cls, font_purpose=FontPurpose.LIST):
        """
        Returns the width and height of a space character for the given font.
        """
        return cls.get_text_dimensions(font_purpose, " ")
    
    @classmethod
    def get_text_dimensions(cls, purpose, text="A", allow_fallback_font_for_missing_glyphs=True):
        key = (purpose, text, allow_fallback_font_for_missing_glyphs)
        size = cls._text_sizes.get(key)
        if size is None:
            fonts = cls.fonts
            if allow_fallback_font_for_missing_glyphs and cls.requires_fallback_font(text, purpose):
                fonts = cls.fallback_fonts
            size = cls.get_text_dimensions_using_font(fonts[purpose].font, text)
            if len(cls._text_sizes) >= cls.MAX_TEXT_SIZES:
                cls._text_sizes.clear()
            cls._text_sizes[key] = size
        return size

    @classmethod
    def get_text_dimensions_using_font(cls, font, text):
        if isinstance(font, LoadedFont):
            font = font.font

        w = sdl2.Sint32()
        h = sdl2.Sint32()
        sdl2.sdlttf.TTF_SizeUTF8(font, text.encode('utf-8'), w, h)
        return int(w.value * Device.get_device().get_text_width_measurement_multiplier()), Device.get_device().fix_device_font_height_calc_issues(h.value)

    # Text widths from each character's advance, which is measured once per font: much
    # cheaper than TTF_SizeUTF8 for every string. Kerning is left out, so widths come out
    # up to a few pixels wider than TTF_SizeUTF8's; use get_text_dimensions where exact
    # widths matter.
    @classmethod
    def get_text_width_from_glyphs(cls, purpose, text):
        width = sum(map(cls._get_glyph_advances(purpose, text).__getitem__, text))
        return int(width * Device.get_device().get_text_width_measurement_multiplier())

    @classmethod
    def count_chars_that_fit(cls, purpose, text, max_width):
        advances = cls._get_glyph_advances(purpose, text)
        max_width /= Device.get_device().get_text_width_measurement_multiplier()
        width = 0
        for index, char in enumerate(text):
            width += advances[char]
            if width > max_width:
                return index
        return len(text)

    @classmethod
    def _get_glyph_advances(cls, purpose, text=""):
        fallback = bool(text) and cls.requires_fallback_font(text, purpose)
        font = (cls.fallback_fonts if fallback else cls.fonts)[purpose].font
        key = (purpose, fallback)
        advances = cls._glyph_advances.get(key)
        if advances is None or advances.font is not font:
            advances = cls._glyph_advances[key] = GlyphAdvances(font)
        return advances

    @classmethod
    def _measure_glyph_advance(cls, font, char):
        codepoint = ord(char)
        minx, maxx, miny, maxy, advance = (ctypes.c_int() for _ in range(5))
        metrics = [ctypes.byref(value) for value in (minx, maxx, miny, maxy, advance)]
        failed = True
        if cls._glyph_supports_32bit:
            try:
                failed = sdl2.sdlttf.TTF_GlyphMetrics32(font, codepoint, *metrics)
            except RuntimeError: # PySDL2's stand-in for a function this SDL_ttf lacks
                pass
        if failed and codepoint <= 0xFFFF:
            failed = sdl2.sdlttf.TTF_GlyphMetrics(font, codepoint, *metrics)
        if failed:
            w = sdl2.Sint32()
            h = sdl2.Sint32()
            sdl2.sdlttf.TTF_SizeUTF8(font, char.encode('utf-8'), w, h)
            return w.value
        return advance.value


    @classmethod
    def add_index_text(cls, index, total, force_include_index = False, letter = None):
        cls._add_index_last_args = (index, total, force_include_index, letter)
        if(force_include_index or Theme.show_index_text()):
            y_padding = max(5, cls.get_bottom_bar_height() // 4)
            y_value = Device.get_device().screen_height() - y_padding
            x_padding = 10

            x_offset = Device.get_device().screen_width() - x_padding
            total_text_w, _ = cls.render_text(
                str(total),
                x_offset,
                y_value,
                Theme.text_color(FontPurpose.LIST_TOTAL),
                FontPurpose.LIST_TOTAL,
                RenderMode.BOTTOM_RIGHT_ALIGNED
            )

            x_offset -= total_text_w
            index_text_w, index_text_h = cls.render_text(
                str(index).zfill(len(str(total))) + "/",
                x_offset,
                y_value,
                Theme.text_color(FontPurpose.LIST_INDEX),
                FontPurpose.LIST_INDEX,
                RenderMode.BOTTOM_RIGHT_ALIGNED
            )

            x_offset -= index_text_w  + x_padding
            if(letter is not None):
                cls.render_text(
                    letter,
                    x_offset,
                    y_value,
                    Theme.text_color(FontPurpose.LIST_INDEX),
                    FontPurpose.LIST_INDEX,
                    RenderMode.BOTTOM_RIGHT_ALIGNED
                )


    @classmethod
    def get_font_baseline_offset(cls, purpose):
        # Pixels from a text texture's bottom up to its baseline, where the
        # bottoms of capital glyphs sit. (TTF_FontDescent is not this: it is
        # signed, and includes how far descenders reach below the baseline.)
        try:
            font = cls.fonts[purpose].font
            return int(sdl2.sdlttf.TTF_FontHeight(font) - sdl2.sdlttf.TTF_FontAscent(font))
        except Exception:
            return 0

    @classmethod
    def get_current_top_bar_title(cls):
        return cls.top_bar.get_current_title()

    @classmethod
    def volume_changed(cls, vol):
        cls.top_bar.volume_changed(vol)
        # Called from the volume key watcher's thread: show the change now, not
        # at the next frame of a screen that is waiting for input.
        from controller.controller import Controller
        Controller.request_redraw()

    @classmethod
    def is_text_too_long(cls, line: str, font_purpose, clip_to_device_width) -> bool:
        try:
            if(Device.get_device().get_guaranteed_safe_max_text_char_count() >= len(line)):
                return False
            max_width = Device.get_device().max_texture_width()
            if(clip_to_device_width):
                max_width = min(max_width, Device.get_device().screen_width())
            max_width = max_width - int(10 * Device.get_device().screen_height()/480)
            # Text well within the limit by its glyph estimate needs no exact (slower) measurement
            if(Display.get_text_width_from_glyphs(font_purpose, line) <= max_width * 0.9):
                return False
            text_w, text_h = Display.get_text_dimensions(font_purpose, line)
            return text_w > max_width
        except Exception as e:
            PyUiLogger.get_logger().warning(f"Error checking text length: {e}")
            return False

    @classmethod
    def split_message(cls, message: str, font_purpose, clip_to_device_width) -> list[str]:
        if not message:
            return [""]

        # Convert anything that's not a string to string
        if not isinstance(message, str):
            message = str(message)
            
        # First split on explicit newlines
        raw_lines = message.split("\n")
        final_lines = []

        for raw_line in raw_lines:
            # If the line is empty (because of "\n\n"), preserve it
            if raw_line.strip() == "":
                final_lines.append("")
                continue

            # If line fits as-is, keep it
            if not cls.is_text_too_long(raw_line, font_purpose, clip_to_device_width):
                final_lines.append(raw_line)
                continue

            # Otherwise word-wrap this raw_line
            words = raw_line.split()
            current_line = ""

            for word in words:
                tentative_line = (current_line + " " + word).strip()

                # If adding this word makes the line too long, start a new one
                if current_line and cls.is_text_too_long(tentative_line, font_purpose, clip_to_device_width):
                    final_lines.append(current_line)
                    current_line = word
                else:
                    current_line = tentative_line

            if current_line:
                final_lines.append(current_line)

        return final_lines



    @classmethod
    def display_message_multiline(cls, split_message, duration_ms=0,
                                  render_bottom_bar_icons_and_images=True):
        Display.clear("", render_bottom_bar_icons_and_images=render_bottom_bar_icons_and_images)
        cls.write_message_multiline(split_message, Device.get_device().screen_height()//2)
        Display.present()
        # Sleep for the specified duration in milliseconds
        time.sleep(duration_ms / 1000)
        # The message ends here: whatever comes next is drawn at full rate.
        cls._screen_changed()

    @classmethod
    def write_message_multiline(cls,split_message, middle_height):
        text_w,text_h = Display.get_text_dimensions(FontPurpose.LIST, "W")

        height_per_line = text_h + int(5 * Device.get_device().screen_height()/480)
        starting_height = middle_height - (len(split_message) * height_per_line)//2

        for i, line in enumerate(split_message):
            Display.render_text_centered(f"{line}",Device.get_device().screen_width()//2, starting_height + i * height_per_line,
                                         Theme.text_color(FontPurpose.LIST), purpose=FontPurpose.LIST)


    @classmethod
    def write_message_multiline_starting_height_specified(cls,split_message, starting_height):
        text_w,text_h = Display.get_text_dimensions(FontPurpose.LIST, "W")

        height_per_line = text_h + int(5 * Device.get_device().screen_height()/480)

        for i, line in enumerate(split_message):
            Display.render_text_centered(f"{line}",Device.get_device().screen_width()//2, starting_height + i * height_per_line,
                                         Theme.text_color(FontPurpose.LIST), purpose=FontPurpose.LIST)


    @classmethod
    def display_message(cls, message, duration_ms=0,
                        render_bottom_bar_icons_and_images=True):
        split_message = Display.split_message(message, FontPurpose.LIST,clip_to_device_width=True)
        cls.display_message_multiline(
            split_message,
            duration_ms,
            render_bottom_bar_icons_and_images=render_bottom_bar_icons_and_images,
        )
        
    @classmethod
    def display_image(cls, image_path, duration_ms=0,
                      render_bottom_bar_icons_and_images=True):
        Display.clear("", render_bottom_bar_icons_and_images=render_bottom_bar_icons_and_images)
        Display.render_image(image_path,Device.get_device().screen_width()//2,Device.get_device().screen_height()//2,RenderMode.MIDDLE_CENTER_ALIGNED)
        Display.present()
        # Sleep for the specified duration in milliseconds
        time.sleep(duration_ms / 1000)
        # The image ends here: whatever comes next is drawn at full rate.
        cls._screen_changed()
