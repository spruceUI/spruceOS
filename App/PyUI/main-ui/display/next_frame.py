import ctypes

import sdl2

from devices.device import Device
from themes.theme import Theme


class NextFrame:
    """Draws the background and the bars of the next frame right after one is shown, while nobody
    waits for it. They are the same in most frames, and on a Miyoo Mini they take its GPU longer
    than everything else on the screen.

    It draws where the next frame goes, so it is only for a device that shows a copy of that
    (Device.keeps_back_buffer), and for a program that starts every frame with Display.clear():
    what the last frame left is gone. The menu does; it calls start()."""

    def __init__(self):
        self._started = False
        self._background = None  # address of the texture that is drawn already
        self._has_bars = False

    def start(self):
        # A popup menu is drawn over the frame before it
        self._started = Device.get_device().keeps_back_buffer() and not Device.get_device().supports_popup_menu()

    def is_drawn(self):
        """True from draw_ahead() to the next Display.clear()."""
        return self._background is not None

    def draw_ahead(self):
        """Call it once a frame is shown."""
        from display.display import Display
        self.forget()
        if not self._started or not self._draws_plain_background():
            return
        texture = Display.background_texture
        sdl2.SDL_RenderCopy(Display.renderer.renderer, texture, None, None)
        self._background = self._address(texture)
        bars = self._bars_to_draw()
        self._has_bars = bool(bars)
        for bar, recording in bars:
            recording.copy_to_screen()
            bar.drawn_ahead = recording
        # Or the GPU would only start with the next frame
        sdl2.SDL_RenderFlush(Display.renderer.renderer)

    def take_background(self):
        """For Display.clear(), before it draws anything: True if the background is there already."""
        from display.display import Display
        there = (self._background is not None and self._draws_plain_background()
                 and self._background == self._address(Display.background_texture)
                 and not Display._frame_draws  # something was drawn over it, for clear() to wipe
                 and not (self._has_bars and Theme.render_top_and_bottom_bar_last()))  # just set
        self._background = None
        if not there:
            self.forget()
        return there

    def uncover(self, area):
        """Put the background back where a bar was drawn ahead that is not wanted after all."""
        from display.display import Display
        texture = Display.background_texture
        # Replaces what is there, also where the background is see-through
        blend_mode = sdl2.SDL_BlendMode()
        sdl2.SDL_GetTextureBlendMode(texture, ctypes.byref(blend_mode))
        sdl2.SDL_SetTextureBlendMode(texture, sdl2.SDL_BLENDMODE_NONE)
        screen = sdl2.SDL_Rect(0, 0, Device.get_device().screen_width(), Device.get_device().screen_height())
        visible = sdl2.SDL_Rect()
        if sdl2.SDL_IntersectRect(area, screen, visible):
            sdl2.SDL_RenderCopy(Display.renderer.renderer, texture, visible, visible)
        sdl2.SDL_SetTextureBlendMode(texture, blend_mode)

    def forget(self):
        """What was drawn ahead is gone, or something else was drawn over it."""
        from display.display import Display
        self._background = None
        for bar in (Display.top_bar.recorded, Display.bottom_bar.recorded):
            bar.drawn_ahead = None

    def _draws_plain_background(self):
        """Whether Display.clear() copies background_texture straight to the back buffer."""
        from display.display import Display
        return (bool(Display.background_texture) and not Display.render_canvas and Display.bg_canvas is None
                and not Display.is_custom_theme_background and not Display._screensaver_active)

    def _bars_to_draw(self):
        from display.display import Display
        # Drawn last, they go over the rows. And uncover() needs a background as large as the screen.
        if Theme.render_top_and_bottom_bar_last() or not self._background_fits_screen():
            return []
        bars = [(bar, bar.last()) for bar in (Display.top_bar.recorded, Display.bottom_bar.recorded)]
        bars = [(bar, recording) for bar, recording in bars if recording is not None]
        # Uncovering one must not wipe the other
        if len(bars) == 2 and sdl2.SDL_HasIntersection(bars[0][1].area(), bars[1][1].area()):
            return []
        return bars

    def _background_fits_screen(self):
        from display.display import Display
        width, height = ctypes.c_int(), ctypes.c_int()
        sdl2.SDL_QueryTexture(Display.background_texture, None, None, ctypes.byref(width), ctypes.byref(height))
        return (width.value, height.value) == (Device.get_device().screen_width(), Device.get_device().screen_height())

    def _address(self, texture):
        return ctypes.cast(texture, ctypes.c_void_p).value if texture else None
