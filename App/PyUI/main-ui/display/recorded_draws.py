import ctypes
from collections import OrderedDict

import sdl2


class Recording:
    """What one drawing came down to: its copies to the screen, the draws Display noted for them,
    and what drawing it set on its owner."""

    def __init__(self):
        self.copies = []
        self.draws = []
        self.owner_state = {}
        self.repeatable = True

    def add_copy(self, texture, source, destination):
        self.copies.append((texture, source, destination))

    def cannot_repeat(self):
        self.repeatable = False

    def copy_to_screen(self):
        from display.display import Display
        renderer = Display.renderer.renderer
        for texture, source, destination in self.copies:
            sdl2.SDL_RenderCopy(renderer, texture, source, destination)

    def textures(self):
        """The addresses of the textures it copies."""
        return {ctypes.cast(texture, ctypes.c_void_p).value for texture, _, _ in self.copies}

    def area(self):
        """The rectangle around all of it."""
        if not self.copies:
            return sdl2.SDL_Rect(0, 0, 0, 0)
        rects = [destination for _, _, destination in self.copies]
        left, top = min(rect.x for rect in rects), min(rect.y for rect in rects)
        return sdl2.SDL_Rect(left, top, max(rect.x + rect.w for rect in rects) - left,
                             max(rect.y + rect.h for rect in rects) - top)


class RecordedDraws:
    """Something drawn the same way frame after frame, such as the top bar: keeps the copies to
    the screen it came down to, and repeats those instead of working them out again.

    The last few are kept, by key, as a bar goes back and forth between a few (the hints of two
    rows, the titles of two menus). All are worked out again once textures were freed: changing a
    theme setting or the fonts does that. The key is everything else it depends on. What moves by
    itself is not kept: Display says so with cannot_repeat()."""

    KEPT = 8

    def __init__(self, owner=None, sets=()):
        """sets: the attributes of owner that drawing it sets, for others to read."""
        self._owner = owner
        self._sets = sets
        self._kept = OrderedDict()  # key -> Recording, the one used last at the end
        self._freed = None
        self._last = None
        # The Recording that NextFrame has drawn already, if any
        self.drawn_ahead = None

    def draw(self, key, render):
        """Repeat an earlier draw that was for the same key, or else call render()."""
        from display.display import Display
        self._forget_if_freed()
        ahead, self.drawn_ahead = self.drawn_ahead, None
        recording = self._kept.get(key)
        if ahead is not None and ahead is not recording:
            Display.next_frame.uncover(ahead.area())

        if recording is None:
            self._last = self._record(key, render)
            return

        self._kept.move_to_end(key)
        self._last = recording
        if ahead is not recording:
            recording.copy_to_screen()
        Display._frame_draws.extend(recording.draws)
        for name, value in recording.owner_state.items():
            setattr(self._owner, name, value)

    def last(self):
        """The Recording of the last draw, or None if it can't be repeated."""
        self._forget_if_freed()
        return self._last

    def textures(self):
        """The addresses of the textures it may copy to the screen again."""
        self._forget_if_freed()
        return {texture for recording in self._kept.values() for texture in recording.textures()}

    def _record(self, key, render):
        from display.display import Display
        recording = Recording()
        first = len(Display._frame_draws)
        Display.recording = recording
        try:
            render()
        except BaseException:
            self._forget()
            raise
        finally:
            Display.recording = None
        # Textures freed on the way (memory ran out) may be among the copies
        if not recording.repeatable or self._textures_freed() != self._freed:
            return None
        recording.draws = Display._frame_draws[first:]
        recording.owner_state = {name: getattr(self._owner, name) for name in self._sets}
        self._kept[key] = recording
        if len(self._kept) > self.KEPT:
            self._kept.popitem(last=False)
        return recording

    def _forget(self):
        self._kept.clear()
        self._last = None

    def _forget_if_freed(self):
        freed = self._textures_freed()
        if freed != self._freed:
            self._forget()
            self._freed = freed

    def _textures_freed(self):
        from display.display import Display
        return Display._image_texture_cache.times_cleared, Display._text_texture_cache.times_cleared
