import sdl2


class RecordedDraws:
    """Something drawn the same way frame after frame, such as the top bar: keeps the copies to
    the screen it came down to, and repeats those instead of working them out again.

    It is worked out again when its key changes, or when textures were freed: changing a theme
    setting or the fonts does that. The key is everything else it depends on. What moves by
    itself is not kept: Display says so with cannot_repeat()."""

    def __init__(self):
        self._key = None
        self._copies = []
        self._draws = []
        self._repeatable = False

    def draw(self, key, render):
        """Repeat the last draw if it was for the same key, or else call render()."""
        from display.display import Display
        freed = self._textures_freed()
        key = (key, freed)
        if key == self._key:
            renderer = Display.renderer.renderer
            for texture, source, destination in self._copies:
                sdl2.SDL_RenderCopy(renderer, texture, source, destination)
            Display._frame_draws.extend(self._draws)
            return

        self._key = None
        self._copies = []
        self._repeatable = True
        first = len(Display._frame_draws)
        Display.recording = self
        try:
            render()
        finally:
            Display.recording = None
        # Textures freed on the way (memory ran out) may be among the copies
        if self._repeatable and self._textures_freed() == freed:
            self._draws = Display._frame_draws[first:]
            self._key = key

    def _textures_freed(self):
        from display.display import Display
        return Display._image_texture_cache.times_cleared, Display._text_texture_cache.times_cleared

    def add_copy(self, texture, source, destination):
        self._copies.append((texture, source, destination))

    def cannot_repeat(self):
        self._repeatable = False
