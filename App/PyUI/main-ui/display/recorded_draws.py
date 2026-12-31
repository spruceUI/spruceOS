import sdl2


class RecordedDraws:
    """Something drawn the same way frame after frame, such as the top bar: keeps the copies to
    the screen it came down to, and repeats those instead of working them out again.

    The last few are kept, for going back and forth between menus. All are forgotten when textures
    were freed: changing a theme setting or the fonts does that. The key is everything else it
    depends on, and must be hashable. What moves by itself is not kept: Display says so with
    cannot_repeat().

    remembers names the attributes of owner that drawing it sets, such as the bar's height: they
    are set again when it is repeated."""

    MOST_KEPT = 8

    def __init__(self, owner=None, remembers=()):
        self._owner = owner
        self._remembers = remembers
        self._kept = {}  # key -> (copies, draws, the owner's attributes)
        self._freed = None  # _textures_freed() when they were drawn
        self._copies = []
        self._repeatable = False

    def draw(self, key, render):
        """Repeat what was drawn for the same key, or else call render()."""
        from display.display import Display
        freed = self._textures_freed()
        if freed != self._freed:
            self._kept.clear()
            self._freed = freed
        kept = self._kept.get(key)
        if kept is not None:
            copies, draws, attributes = kept
            renderer = Display.renderer.renderer
            for texture, source, destination in copies:
                sdl2.SDL_RenderCopy(renderer, texture, source, destination)
            Display._frame_draws.extend(draws)
            for name, value in attributes:
                setattr(self._owner, name, value)
            return

        self._copies = []
        self._repeatable = True
        first = len(Display._frame_draws)
        Display.recording = self
        try:
            render()
        except BaseException:
            self._kept.clear()
            raise
        finally:
            Display.recording = None
        # Textures freed on the way (memory ran out) may be among the copies
        if self._repeatable and self._textures_freed() == freed:
            if len(self._kept) >= self.MOST_KEPT:
                del self._kept[next(iter(self._kept))]  # the oldest
            self._kept[key] = (self._copies, Display._frame_draws[first:],
                               [(name, getattr(self._owner, name)) for name in self._remembers])

    def _textures_freed(self):
        from display.display import Display
        return Display._image_texture_cache.times_cleared, Display._text_texture_cache.times_cleared

    def add_copy(self, texture, source, destination):
        self._copies.append((texture, source, destination))

    def cannot_repeat(self):
        self._repeatable = False
