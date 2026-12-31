import sdl2

from devices.device import Device
from display.display import Display
from themes.theme import Theme
from utils.logger import PyUiLogger


class ScreenCapture:
    """A blurred copy of what the menu last drew, taken from Display's canvas.

    It stays a texture throughout: not every SDL port can read pixels back (the Miyoo Mini's cannot).
    """

    def __init__(self):
        self._texture = None
        # The renderer the copy was taken with. Its textures go when it does.
        self._renderer = None

    def draw(self, blur):
        """Draw the copy over the whole canvas, taking it first if there is none. False if it could not be taken."""
        if self._renderer is not Display.renderer:
            # Set even if taking it fails: by the next try the canvas shows the screensaver itself
            self._texture = self._take(blur)
            self._renderer = Display.renderer
        if not self._texture:
            return False
        return sdl2.SDL_RenderCopy(Display.renderer.sdlrenderer, self._texture, None, None) == 0

    def free(self):
        if self._texture and self._renderer is Display.renderer:
            sdl2.SDL_DestroyTexture(self._texture)
        self._texture = None
        self._renderer = None

    def ensure_canvas_for_screensaver(self):
        """Have the menu drawn on a canvas if the screensaver will need to copy it."""
        from display.screensaver import ScreenSaver
        if Theme.get_screensaver_bg_image() == ScreenSaver.SCREEN_SENTINEL:
            self.ensure_canvas()

    def ensure_canvas(self):
        """Have the menu drawn on a canvas. After Display.reinitialize(), and always on a device
        without a render canvas, it goes straight to the window, which leaves nothing to copy from. True if there was one already."""
        if Display.render_canvas:
            return True
        renderer = Display.renderer.sdlrenderer
        device = Device.get_device()
        Display.render_canvas = self._create_target(renderer, device.screen_width(), device.screen_height())
        if Display.render_canvas:
            sdl2.SDL_SetRenderTarget(renderer, Display.render_canvas)
            sdl2.SDL_SetRenderDrawColor(renderer, 0, 0, 0, 255)
            sdl2.SDL_RenderClear(renderer)
        return False

    def _take(self, blur):
        if not self.ensure_canvas():
            PyUiLogger.get_logger().error("Could not copy the screen: it was drawn without a canvas")
            return None
        renderer = Display.renderer.sdlrenderer
        width, height = sdl2.c_int(), sdl2.c_int()
        sdl2.SDL_QueryTexture(Display.render_canvas, None, None, width, height)
        width, height = width.value, height.value
        current = self._create_target(renderer, width, height)
        spare = self._create_target(renderer, width, height)
        try:
            if not current or not spare or sdl2.SDL_SetRenderTarget(renderer, current) != 0:
                PyUiLogger.get_logger().error(f"Could not copy the screen: {sdl2.SDL_GetError().decode()}")
                return None
            # Over black, as the canvas may have see-through pixels
            sdl2.SDL_SetRenderDrawColor(renderer, 0, 0, 0, 255)
            sdl2.SDL_RenderClear(renderer)
            sdl2.SDL_RenderCopy(renderer, Display.render_canvas, None, None)
            for x, y in self._blur_steps(blur):
                self._average_with_moved_copy(renderer, current, spare, x, y, width, height)
                current, spare = spare, current
            taken, current = current, None
            return taken
        finally:
            sdl2.SDL_SetRenderTarget(renderer, Display.render_canvas)
            for texture in (current, spare):
                if texture:
                    sdl2.SDL_DestroyTexture(texture)

    def _create_target(self, renderer, width, height):
        # The canvas's own 16 bits would lose some brightness at every step of the blur
        for pixel_format in (sdl2.SDL_PIXELFORMAT_ARGB8888, sdl2.SDL_PIXELFORMAT_ARGB1555):
            texture = sdl2.SDL_CreateTexture(renderer, pixel_format, sdl2.SDL_TEXTUREACCESS_TARGET, width, height)
            if texture:
                sdl2.SDL_SetTextureBlendMode(texture, sdl2.SDL_BLENDMODE_BLEND)
                return texture
        return None

    def _blur_steps(self, radius):
        """How far to move the copy at each step, as ScreenSaver._apply_blur does for image files."""
        steps = []
        side = 1
        width = 2 * radius + 1
        while width > 1:
            shift = width // 2
            steps += [(side * shift, 0), (0, side * shift)]
            side = -side  # or the image as a whole would move
            width -= shift
        return steps

    def _average_with_moved_copy(self, renderer, source, target, x, y, width, height):
        sdl2.SDL_SetRenderTarget(renderer, target)
        sdl2.SDL_RenderCopy(renderer, source, None, None)
        moved_w, moved_h = width - abs(x), height - abs(y)
        sdl2.SDL_SetTextureAlphaMod(source, 128)
        sdl2.SDL_RenderCopy(renderer, source, sdl2.SDL_Rect(max(-x, 0), max(-y, 0), moved_w, moved_h),
                            sdl2.SDL_Rect(max(x, 0), max(y, 0), moved_w, moved_h))
        sdl2.SDL_SetTextureAlphaMod(source, 255)
