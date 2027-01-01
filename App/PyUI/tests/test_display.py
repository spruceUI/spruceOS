"""Drawing on the screen, the screensaver and the on-screen keyboard."""
import ctypes
import datetime
import struct
import os
import unittest
import zlib
from pathlib import Path
from unittest import mock

import sdl2

from tests.ui_support import HeadlessUi

from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.charge.charge_status import ChargeStatus
from display.display import Display, ImageTextureCache
from devices.wifi.wifi_status import WifiStatus
from display.font_purpose import FontPurpose
from display.next_frame import NextFrame
from display.on_screen_keyboard import OnScreenKeyboard
from display.recorded_draws import RecordedDraws
from display.render_mode import RenderMode
from display.resize_type import ResizeType
from display.screensaver import ScreenSaver
from menus.common.bottom_bar import BottomBar, BottomBarHint
from menus.common.top_bar import TopBar
from menus.language.language import Language
from themes.theme import Theme
from utils.scrapers.boxart_library import BoxArtLibrary

RED, GREEN, BLUE, BLACK, WHITE = (255, 0, 0), (0, 255, 0), (0, 0, 255), (0, 0, 0), (255, 255, 255)


class DisplayTestCase(unittest.TestCase):
    def start(self, **kwargs):
        self.ui = HeadlessUi(self, **kwargs)
        self.now = 1000.0
        return self.ui

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def device(self, **values):
        """Have the device answer its methods with these values."""
        for name, value in values.items():
            self.patch(self.ui.device, name, mock.Mock(return_value=value))

    def image(self, name, rows):
        """A PNG file of rows of (r, g, b) pixels."""
        raw = b"".join(b"\0" + b"".join(bytes(pixel) for pixel in row) for row in rows)

        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        path = self.ui.root / name
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", len(rows[0]), len(rows), 8, 2, 0, 0, 0))
                         + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
        return str(path)

    def gif(self, name="a.gif"):
        """A 1x1 GIF: a red frame, then a blue one."""
        frame = b"\x21\xf9\x04\x00\x14\x00\x00\x00" + b"\x2c" + struct.pack("<HHHHB", 0, 0, 1, 1, 0) + b"\x02\x02%s\x01\x00"
        data = (b"GIF89a" + struct.pack("<HHBBB", 1, 1, 0x80, 0, 0) + bytes(RED + BLUE) + frame % b"\x44"
                + frame % b"\x4c" + b"\x3b")
        path = self.ui.root / name
        path.write_bytes(data)
        return str(path)

    def fill(self, color):
        Display.render_box(color, 0, 0, self.ui.device.screen_width(), self.ui.device.screen_height())

    def pixels(self, width=640, height=480):
        """What has been drawn, as (r, g, b) at [y][x]."""
        buffer = (ctypes.c_uint8 * (width * height * 4))()
        failed = sdl2.SDL_RenderReadPixels(Display.renderer.renderer, sdl2.SDL_Rect(0, 0, width, height),
                                           sdl2.SDL_PIXELFORMAT_ARGB8888, buffer, width * 4)
        self.assertEqual(failed, 0, sdl2.SDL_GetError())
        return Pixels(bytes(buffer), width)

    def assertColour(self, actual, expected):
        """The canvas has 5 bits per colour, so nearly is as good as it gets."""
        for got, wanted in zip(actual, expected):
            self.assertAlmostEqual(got, wanted, delta=9, msg=f"{actual} is not {expected}")


class Pixels:
    def __init__(self, data, width):
        self.data, self.width = data, width

    def at(self, x, y):
        b, g, r = self.data[(y * self.width + x) * 4:][:3]
        return r, g, b

    def bounds(self, channel, over=128):
        """(left, top, right, bottom) of the pixels with more than that of "red", "green" or "blue"."""
        lit = self.data[{"blue": 0, "green": 1, "red": 2}[channel]::4].translate(
            bytes(value > over for value in range(256)))
        rows = [lit[start:start + self.width] for start in range(0, len(lit), self.width)]
        found = [(row.find(1), y, row.rfind(1)) for y, row in enumerate(rows) if 1 in row]
        if not found:
            return None
        return min(f[0] for f in found), found[0][1], max(f[2] for f in found) + 1, found[-1][1] + 1


class ImageTest(DisplayTestCase):
    def setUp(self):
        self.start()
        self.fill(BLACK)

    def red_bounds(self):
        return self.pixels().bounds("red")

    def test_alignment(self):
        path = self.image("red.png", [[RED] * 20] * 10)
        for mode, corner in ((RenderMode.TOP_LEFT_ALIGNED, (100, 100)), (RenderMode.TOP_RIGHT_ALIGNED, (80, 100)),
                             (RenderMode.MIDDLE_CENTER_ALIGNED, (90, 95)), (RenderMode.BOTTOM_CENTER_ALIGNED, (90, 90)),
                             (RenderMode.BOTTOM_RIGHT_ALIGNED, (80, 90))):
            with self.subTest(mode=mode):
                self.fill(BLACK)
                self.assertEqual(Display.render_image(path, 100, 100, mode), (20, 10))
                self.assertEqual(self.red_bounds(), (*corner, corner[0] + 20, corner[1] + 10))
        self.fill(BLACK)
        Display.render_image_centered(path, 100, 100)
        self.assertEqual(self.red_bounds(), (90, 100, 110, 110))

    def test_fit_keeps_the_shape_and_zoom_fills(self):
        path = self.image("red.png", [[RED] * 20] * 10)
        for resize, size in ((ResizeType.FIT, (40, 20)), (ResizeType.ZOOM, (40, 40)), (ResizeType.NONE, (20, 10)),
                             (None, (40, 20))):
            for mode in (RenderMode.TOP_LEFT_ALIGNED, RenderMode.MIDDLE_CENTER_ALIGNED, RenderMode.BOTTOM_RIGHT_ALIGNED):
                with self.subTest(resize=resize, mode=mode):
                    self.fill(BLACK)
                    self.assertEqual(Display.render_image(path, 100, 100, mode, 40, 40, resize), size)
                    left, top, right, bottom = self.red_bounds()
                    self.assertEqual((right - left, bottom - top), size)

    def test_zoom_shows_the_side_it_is_aligned_to(self):
        path = self.image("three.png", [[RED] * 10 + [GREEN] * 10 + [BLUE] * 10] * 10)
        for mode, colour in ((RenderMode.TOP_LEFT_ALIGNED, RED), (RenderMode.TOP_CENTER_ALIGNED, GREEN),
                             (RenderMode.TOP_RIGHT_ALIGNED, BLUE)):
            self.fill(BLACK)
            Display.render_image(path, 100, 100, mode, 10, 10, ResizeType.ZOOM)
            left = {RenderMode.TOP_LEFT_ALIGNED: 100, RenderMode.TOP_CENTER_ALIGNED: 95, RenderMode.TOP_RIGHT_ALIGNED: 90}[mode]
            self.assertColour(self.pixels().at(left + 5, 105), colour)

    def test_scaled_size(self):
        size = Display._calculate_scaled_width_and_height
        self.assertEqual(size(20, 10, 40, None, ResizeType.FIT), (40, 20))
        self.assertEqual(size(20, 10, None, 40, ResizeType.FIT), (80, 40))
        self.assertEqual(size(20, 10, None, None, ResizeType.FIT), (20, 10))
        self.assertEqual(size(20, 10, 40, None, ResizeType.ZOOM), (20, 10))

    def test_cropping(self):
        path = self.image("two.png", [[GREEN] * 10 + [RED] * 20 + [GREEN] * 10] * 10)
        Display.render_image(path, 100, 100, RenderMode.TOP_CENTER_ALIGNED, crop_w=20)
        self.assertEqual(self.red_bounds(), (90, 100, 110, 110))
        self.assertIsNone(self.pixels().bounds("green"))
        Display.render_image(path, 0, 200, crop_w=900, crop_h=4)
        self.assertEqual(self.pixels().bounds("green"), (0, 200, 40, 204))

    def test_dimensions(self):
        path = self.image("red.png", [[RED] * 20] * 10)
        self.assertEqual(Display.get_image_dimensions(path), (20, 10))
        self.device(max_texture_width=8)
        self.assertEqual(Display.get_image_dimensions(path), (8, 10))
        self.assertEqual(Display.get_source_image_dimensions(path), (20, 10))
        for missing in (None, "missing.png"):
            self.assertEqual((Display.get_image_dimensions(missing), Display.get_source_image_dimensions(missing)),
                             ((0, 0), (0, 0)))

    def test_an_image_over_the_texture_limit_shows_its_middle(self):
        self.device(max_texture_width=10, max_texture_height=5)
        path = self.image("big.png", [[GREEN] * 10 + [RED] * 10 + [GREEN] * 10] * 20)
        self.assertEqual(Display.render_image(path, 100, 100), (10, 5))
        self.assertEqual(self.red_bounds(), (100, 100, 110, 105))
        self.assertEqual(Display.get_image_dimensions(path), (10, 5))

    def test_a_format_the_renderer_lacks_is_converted(self):
        self.device(might_require_surface_format_conversion=True)
        Display.supported_formats = {sdl2.SDL_PIXELFORMAT_ARGB1555}
        self.addCleanup(delattr, Display, "supported_formats")
        with mock.patch.object(sdl2, "SDL_ConvertSurfaceFormat", wraps=sdl2.SDL_ConvertSurfaceFormat) as convert:
            Display.render_image(self.image("red.png", [[RED] * 20] * 10), 100, 100)
        convert.assert_called_once()
        self.assertEqual(self.red_bounds(), (100, 100, 120, 110))

    def test_missing_images(self):
        self.assertEqual(Display.render_image(None, 0, 0), (0, 0))
        self.assertEqual(Display.render_image("missing.png", 0, 0), (0, 0))

    def test_a_damaged_image_does_not_empty_the_caches_on_every_frame(self):
        """Each frame it is on would otherwise load every other image and text again."""
        bad = self.ui.root / "bad.png"
        bad.write_text("not a picture")
        Display.render_image(str(bad), 0, 0)
        Display.render_image(self.image("red.png", [[RED]]), 0, 0)
        Display.render_image(str(bad), 0, 0)
        self.assertEqual(Display._image_texture_cache.size(), 1)
        Display.clear_image_cache()
        self.image("bad.png", [[RED]])  # replaced by a good one
        self.assertNotEqual(Display.render_image(str(bad), 0, 0), (0, 0))

    def test_a_texture_that_cannot_be_made(self):
        path = self.image("red.png", [[RED]])
        with mock.patch.object(sdl2, "SDL_CreateTextureFromSurface", return_value=None), \
                mock.patch.object(sdl2.sdlttf, "TTF_GetError", return_value=b"Texture dimensions are limited to 1x1"):
            self.assertEqual(Display.render_image(path, 0, 0), (0, 0))
        self.assertIn(path, Display._problematic_images)
        with mock.patch.object(sdl2, "SDL_CreateTextureFromSurface", return_value=None), \
                mock.patch.object(sdl2.sdlttf, "TTF_GetError", return_value=b"Out of memory"):
            other = self.image("other.png", [[RED]])
            self.assertEqual(Display.render_image(other, 0, 0), (0, 0))
        self.assertNotIn(other, Display._problematic_images)

    def test_cache(self):
        cache = ImageTextureCache()
        self.assertEqual((cache.size(), cache.get_texture("a")), (0, None))
        Display._image_texture_cache.clear_cache()
        Display.render_image(self.image("red.png", [[RED]]), 0, 0)
        Display.render_image(self.image("red.png", [[RED]]), 0, 0)
        self.assertEqual(Display._image_texture_cache.size(), 1)
        Display.clear_image_cache()
        self.assertEqual(Display._image_texture_cache.size(), 0)

    def out_of_memory_above(self, most):
        """Have no memory for a texture while this many images have one."""
        create = sdl2.SDL_CreateTextureFromSurface

        def create_if_room(renderer, surface):
            if Display._image_texture_cache.size() > most:
                sdl2.SDL_SetError(b"Out of memory")
                return None
            return create(renderer, surface)
        self.patch(sdl2, "SDL_CreateTextureFromSurface", create_if_room)

    def test_the_oldest_images_make_room(self):
        Display.clear_image_cache()
        paths = [self.image(f"{number}.png", [[RED] * 10] * 10) for number in range(9)]
        for path in paths[:8]:
            Display.render_image(path, 0, 0)
        Display.render_image(paths[0], 0, 0)  # used again, so no longer the oldest
        cleared = Display._image_texture_cache.times_cleared
        self.out_of_memory_above(5)
        self.assertEqual(Display.render_image(paths[8], 0, 0), (10, 10))
        # Two at a time, until it worked
        self.assertEqual(list(Display._image_texture_cache.cache), paths[5:8] + [paths[0], paths[8]])
        self.assertEqual(Display._image_texture_cache.times_cleared, cleared)

    def test_images_of_a_bar_drawn_again_are_not_freed(self):
        Display.clear_image_cache()
        bar, row, new = (self.image(f"{name}.png", [[RED] * 10] * 10) for name in ("bar", "row", "new"))
        recorded = Display.top_bar.recorded
        recorded.draw("key", lambda: Display.render_image(bar, 0, 0))
        Display.render_image(row, 0, 0)
        self.out_of_memory_above(1)
        Display.render_image(new, 0, 0)
        self.assertEqual(list(Display._image_texture_cache.cache), [bar, new])
        recorded.draw("key", self.fail)

    def test_the_caches_are_emptied_if_freeing_images_is_not_enough(self):
        Display.clear_image_cache()
        bar, new = (self.image(f"{name}.png", [[RED] * 10] * 10) for name in ("bar", "new"))
        recorded = Display.top_bar.recorded
        recorded.draw("key", lambda: Display.render_image(bar, 0, 0))
        self.out_of_memory_above(0)
        self.assertEqual(Display.render_image(new, 0, 0), (10, 10))
        self.assertEqual(list(Display._image_texture_cache.cache), [new])

    def test_scaling_a_texture_letterboxes_it(self):
        surface = Display.image_load(self.image("red.png", [[RED] * 20] * 10))
        texture = sdl2.SDL_CreateTextureFromSurface(Display.renderer.renderer, surface)
        scaled = Display.scale_texture_to_fit(texture, 100, 100)
        sdl2.SDL_RenderCopy(Display.renderer.renderer, scaled, None, sdl2.SDL_Rect(0, 0, 100, 100))
        for made in (texture, scaled):
            sdl2.SDL_DestroyTexture(made)
        sdl2.SDL_FreeSurface(surface)
        self.assertEqual(self.red_bounds(), (0, 25, 100, 75))


class TextTest(DisplayTestCase):
    def test_a_text_is_measured_once(self):
        self.start()
        size = Display.get_text_dimensions(FontPurpose.LIST, "Alpha")
        with mock.patch.object(Display, "get_text_dimensions_using_font", return_value=(1, 2)) as measure:
            self.assertEqual(Display.get_text_dimensions(FontPurpose.LIST, "Alpha"), size)
            measure.assert_not_called()
            Display.clear_text_cache()
            Display.deinit_fonts()
            Display.init_fonts()
            self.assertEqual(Display.get_text_dimensions(FontPurpose.LIST, "Alpha"), (1, 2))
            with mock.patch.object(Display, "MAX_TEXT_SIZES", 3):
                for number in range(9):
                    Display.get_text_dimensions(FontPurpose.LIST, str(number))
                    self.assertLessEqual(len(Display._text_sizes), 3)

    def setUp(self):
        self.start()
        self.fill(BLACK)

    def lit(self):
        return self.pixels().bounds("red", 100)

    def test_text_is_drawn_and_measured(self):
        width, height = Display.render_text("Hello", 100, 100, WHITE, FontPurpose.LIST)
        self.assertEqual((width, height), Display.get_text_dimensions(FontPurpose.LIST, "Hello"))
        left, top, right, bottom = self.lit()
        self.assertGreaterEqual((left, top), (100, 100))
        self.assertLessEqual(right, 100 + width)
        self.assertLessEqual(bottom, 100 + height)
        self.assertEqual(Display.get_line_height(FontPurpose.LIST), height)

    def test_text_with_a_texture_is_not_split_again(self):
        size = Display.render_text("Hello", 0, 0, WHITE, FontPurpose.LIST)
        with mock.patch.object(Display, "split_message") as split:
            self.assertEqual(Display.render_text("Hello", 0, 0, WHITE, FontPurpose.LIST), size)
        split.assert_not_called()

    def test_nothing_to_draw(self):
        for text in ("", None):
            self.assertEqual(Display.render_text(text, 0, 0, WHITE, FontPurpose.LIST), (0, 0))
            self.assertEqual(Display.render_scrolling_text(text, 0, 0, WHITE, FontPurpose.LIST, viewport_width=10), (0, 0))

    def test_text_is_cached_unless_faded(self):
        Display.clear_text_cache()
        for alpha in (None, None, 100):
            Display.render_text("Hi", 0, 0, WHITE, FontPurpose.LIST, alpha=alpha)
        Display.render_text("Hi", 0, 0, RED, FontPurpose.LIST)
        self.assertEqual(len(Display._text_texture_cache.cache), 2)
        Display.clear_cache(include_fonts=False)
        self.assertEqual(len(Display._text_texture_cache.cache), 0)
        self.assertIn(FontPurpose.LIST, Display.fonts)
        Display.clear_cache()
        self.assertNotIn(FontPurpose.LIST, Display.fonts)

    def test_text_that_cannot_be_drawn(self):
        for error in (b"Text has zero width", b"Out of memory"):
            with mock.patch.object(sdl2.sdlttf, "TTF_RenderUTF8_Blended", return_value=None), \
                    mock.patch.object(sdl2.sdlttf, "TTF_GetError", return_value=error):
                self.assertEqual(Display.render_text("new", 0, 0, WHITE, FontPurpose.LIST), (0, 0))
                self.assertEqual(Display.render_scrolling_text("new", 0, 0, WHITE, FontPurpose.LIST, viewport_width=9), (0, 0))
            with mock.patch.object(sdl2, "SDL_CreateTextureFromSurface", return_value=None), \
                    mock.patch.object(sdl2.sdlttf, "TTF_GetError", return_value=error):
                self.assertEqual(Display.render_text("new", 0, 0, WHITE, FontPurpose.LIST), (0, 0))
                self.assertEqual(Display.render_scrolling_text("new", 0, 0, WHITE, FontPurpose.LIST, viewport_width=9), (0, 0))

    def test_scrolling_text_stays_in_its_window(self):
        for mode, left in ((RenderMode.MIDDLE_LEFT_ALIGNED, 200), (RenderMode.MIDDLE_CENTER_ALIGNED, 150),
                           (RenderMode.MIDDLE_RIGHT_ALIGNED, 100)):
            for offset in (0, 60):
                self.fill(BLACK)
                Display.render_scrolling_text("W" * 40, 200, 200, WHITE, FontPurpose.LIST, mode, 100, offset)
                bounds = self.lit()
                self.assertGreaterEqual(bounds[0], left)
                self.assertLessEqual(bounds[2], left + 100)

    def test_scrolling_text_comes_round_again(self):
        def shot(offset):
            self.fill(BLACK)
            Display.render_scrolling_text("Round", 0, 0, WHITE, FontPurpose.LIST, RenderMode.TOP_LEFT_ALIGNED, 300, offset)
            return self.pixels().data
        self.assertEqual(shot(0), shot(300))
        self.assertNotEqual(shot(0), shot(50))

    def test_scrolling_text_without_a_window_is_plain(self):
        Display.render_scrolling_text("Hi", 0, 0, WHITE, FontPurpose.LIST)
        self.assertEqual(Display._frame_draws[-1][0], "text")

    def test_a_character_the_font_lacks_uses_the_fallback_font(self):
        self.assertFalse(Display.requires_fallback_font("Aé", FontPurpose.LIST))
        self.assertTrue(Display.requires_fallback_font("Aก", FontPurpose.LIST))
        self.assertFalse(Display.requires_fallback_font("", FontPurpose.LIST))
        Display.render_text("ก", 0, 0, WHITE, FontPurpose.LIST)
        self.assertIn(FontPurpose.LIST, Display.fallback_fonts)
        self.patch(Display, "_glyph_supports_32bit", False)
        Display._glyph_cache.clear()
        self.assertTrue(Display.requires_fallback_font("🎮", FontPurpose.LIST))

    def test_glyph_widths_are_close_to_the_real_ones(self):
        for text in ("Hello world", "漢字", "กข"):
            exact, _ = Display.get_text_dimensions(FontPurpose.LIST, text)
            self.assertAlmostEqual(Display.get_text_width_from_glyphs(FontPurpose.LIST, text), exact, delta=6)
        width = Display.get_text_width_from_glyphs(FontPurpose.LIST, "Hello")
        self.assertEqual(Display.count_chars_that_fit(FontPurpose.LIST, "Hello world", width), 5)
        self.assertEqual(Display.count_chars_that_fit(FontPurpose.LIST, "Hello", 1000), 5)

    def test_a_glyph_without_metrics_is_measured_as_text(self):
        font = Display.fonts[FontPurpose.LIST].font
        advance = Display._measure_glyph_advance(font, "A")
        with mock.patch.object(sdl2.sdlttf, "TTF_GlyphMetrics", return_value=-1), \
                mock.patch.object(sdl2.sdlttf, "TTF_GlyphMetrics32", side_effect=RuntimeError):
            self.assertAlmostEqual(Display._measure_glyph_advance(font, "A"), advance, delta=2)

    def test_a_space_is_measured_in_the_font_asked_for(self):
        """As its docstring says: scrolling text in another font size would otherwise get a wrong gap."""
        Display.get_space_dimensions(FontPurpose.LIST)
        self.assertEqual(Display.get_space_dimensions(FontPurpose.GRID_MULTI_ROW),
                         Display.get_text_dimensions(FontPurpose.GRID_MULTI_ROW, " "))

    def test_baseline(self):
        self.assertGreater(Display.get_font_baseline_offset(FontPurpose.LIST), 0)
        self.assertEqual(Display.get_font_baseline_offset("none"), 0)

    def test_an_unreadable_font(self):
        with self.assertRaises(RuntimeError):
            Display._load_font(FontPurpose.LIST, "missing.ttf")

    def test_messages_wrap(self):
        long = "word " * 60
        lines = Display.split_message(long, FontPurpose.LIST, clip_to_device_width=True)
        self.assertGreater(len(lines), 2)
        self.assertEqual(" ".join(lines).split(), long.split())
        for line in lines:
            self.assertLessEqual(Display.get_text_dimensions(FontPurpose.LIST, line)[0], 630)
        self.assertEqual(Display.split_message("a\n\nb", FontPurpose.LIST, True), ["a", "", "b"])
        self.assertEqual(Display.split_message(12, FontPurpose.LIST, True), ["12"])
        self.assertEqual(Display.split_message(None, FontPurpose.LIST, True), [""])

    def test_a_text_that_cannot_be_measured_is_not_too_long(self):
        with mock.patch.object(Display, "get_text_width_from_glyphs", side_effect=ValueError):
            self.assertFalse(Display.is_text_too_long("x" * 100, FontPurpose.LIST, True))


class ScreenTest(DisplayTestCase):
    def test_messages_are_shown_for_a_while(self):
        self.start()
        Display.display_message("one two", 250)
        self.assertIn("one two", self.ui.texts())
        self.assertEqual(self.ui.sleeps[-1], 0.25)
        Display.display_message_multiline(["up", "down"], 0)
        rows = {draw[0]: draw[2] for draw in self.ui.draws("text")}
        self.assertLess(rows["up"], 240)
        self.assertLess(rows["up"], rows["down"])

    def test_an_image_is_shown_for_a_while(self):
        self.start()
        Display.display_image(self.image("red.png", [[RED] * 10] * 10), 1000)
        self.assertEqual(self.ui.sleeps[-1], 1)
        self.assertColour(self.pixels().at(320, 240), RED)

    def test_the_shutdown_screen(self):
        self.start()
        frames = len(self.ui.frames)
        Display.present_farewell()
        self.assertEqual(len(self.ui.frames), frames)
        self.assertIn("Powering off...", [draw[1] for draw in Display._frame_draws if draw[0] == "text"])

    def test_image_and_text_make_room_for_a_long_message(self):
        self.start()
        art = self.image("red.png", [[RED] * 10] * 10)

        def layout(text):
            Display._frame_draws.clear()
            Display.render_image_and_text(art, text, 33, 10, 60)
            image = [d for d in Display._frame_draws if d[0] == "image"]
            return image and image[0][6], [d[3] for d in Display._frame_draws if d[0] == "text"]
        height, (top,) = layout("short")
        self.assertEqual(height, int(Display.get_usable_screen_height() * 0.33))
        small, tops = layout("\n".join("abcdefg"))
        self.assertLess(small, height)
        self.assertLess(tops[0], top)
        none, tops = layout("\n".join("x" * 30))
        self.assertEqual((none, tops[0]), ([], Display.get_top_bar_height()))

    def test_backgrounds(self):
        self.start()
        red = self.image("red.png", [[RED] * 640] * 480)
        Display.set_new_bg(red, True)
        Display.clear("T")
        self.assertColour(self.pixels().at(320, 240), RED)
        Display.restore_bg()
        self.assertEqual(Display.bg_path, Theme.background())
        Display.restore_bg(red)
        self.assertEqual(Display.bg_path, red)
        texture = Display.background_texture
        Display.set_new_bg(None, True)
        self.assertIs(Display.background_texture, texture)
        with self.assertLogs("pyui-tests", "ERROR"):
            Display.set_new_bg("missing.png", True)

    def test_a_background_texture_is_tried_twice(self):
        self.start()
        red = self.image("red.png", [[RED]])
        made = sdl2.SDL_CreateTextureFromSurface
        for results, kept in (([None, made], True), ([None, None], False)):
            answers = iter(results)
            Display._unload_bg_texture()
            with mock.patch.object(sdl2, "SDL_CreateTextureFromSurface",
                                   side_effect=lambda *args: (lambda f: f and f(*args))(next(answers))):
                Display.set_new_bg(red, False)
            self.assertEqual(bool(Display.background_texture), kept)
        with self.assertLogs("pyui-tests", "WARNING"):
            Display.clear("")

    def test_a_page_may_have_its_own_background(self):
        self.start()
        red = self.image("red.png", [[RED]])
        with mock.patch.object(Theme, "background", return_value=red):
            with mock.patch.object(Display, "_screensaver_active", True):
                Display.set_page_bg("apps")
            self.assertNotEqual(Display.bg_path, red)
            Display.set_page_bg("apps")
        self.assertEqual(Display.bg_path, red)

    def test_a_popup_keeps_the_screen_below_it(self):
        self.start()
        self.fill(RED)
        Display.lock_current_image()
        self.fill(BLACK)
        Display.clear("", force_top_and_bottom_bar=False)
        self.assertColour(self.pixels().at(320, 240), RED)
        Display.unlock_current_image()
        self.assertIsNone(Display.bg_canvas)

    def test_reinitialize_starts_over_with_the_same_picture(self):
        self.start()
        renderer = Display.renderer
        Display.reinitialize()
        self.assertIsNot(Display.renderer, renderer)
        self.assertEqual(Display.bg_path, Theme.background())
        self.assertIsNotNone(Display.background_texture)

    def test_a_device_without_a_canvas_is_set_up_once(self):
        self.start()
        Display.deinit_display()
        self.device(uses_render_canvas=False)
        with mock.patch.object(Display, "_init_display", wraps=Display._init_display) as init_display:
            Display.init()
        init_display.assert_called_once_with()
        self.assertIsNone(Display.render_canvas)
        self.assertIsNotNone(Display.background_texture)
        self.fill(RED)
        self.assertColour(self.pixels().at(320, 240), RED)
        Display.present()

    def test_the_current_screen_screensaver_gets_its_canvas_at_the_first_start(self):
        self.start()
        Display.deinit_display()
        self.device(uses_render_canvas=False)
        with mock.patch.object(Theme, "get_screensaver_bg_image", return_value=ScreenSaver.SCREEN_SENTINEL):
            Display.init()
        self.assertTrue(Display.render_canvas)

    def test_closing_the_display(self):
        for version in (1, 2):
            with self.subTest(version=version):
                self.start()
                self.device(uses_deinit_v2=version == 2)
                Display.lock_current_image()
                Display.deinit_display()
                self.assertEqual((Display.renderer, Display.window, Display.render_canvas, Display.bg_canvas), (None,) * 4)
                self.assertEqual(len(Display.fonts), 0)
                if version == 2:
                    self.assertIsNone(Display.bg_path)

    def test_the_renderer_is_described_in_the_log(self):
        self.start()
        with self.assertLogs("pyui-tests", "INFO") as logs, mock.patch("builtins.print"):
            Display.log_current_renderer()
            Display.log_sdl_render_drivers()
        self.assertIn("SDL selected renderer: software", "\n".join(logs.output))
        self.assertIn("Supported texture formats", "\n".join(logs.output))
        self.patch(Display, "debug", True)
        with self.assertLogs("pyui-tests", "INFO"):
            Display._log("hello")

    def test_a_rotated_screen(self):
        self.start()
        self.fill(BLACK)
        Display.render_box(RED, 0, 0, 100, 50)
        for angle, corner, size in ((90, (430, 0), (480, 640)), (180, (540, 430), (640, 480)), (270, (0, 540), (480, 640))):
            with self.subTest(angle=angle):
                self.device(screen_rotation=angle)
                turned = Display.rotate_canvas()
                width, height = ctypes.c_int(), ctypes.c_int()
                sdl2.SDL_QueryTexture(turned, None, None, width, height)
                self.assertEqual((width.value, height.value), size)
                sdl2.SDL_SetRenderTarget(Display.renderer.renderer, turned)
                bounds = self.pixels(*size).bounds("red")
                self.assertEqual(bounds[:2], corner)
                sdl2.SDL_SetRenderTarget(Display.renderer.renderer, Display.render_canvas)
                sdl2.SDL_DestroyTexture(turned)
        Display.present()

    def test_a_lost_canvas_is_made_again(self):
        self.start()
        self.device(screen_rotation=90)
        Display.render_canvas = None
        Display.rotate_canvas()
        self.assertTrue(Display.render_canvas)
        turned = Display.rotate_canvas()
        self.assertTrue(turned)
        sdl2.SDL_DestroyTexture(turned)

    def test_without_a_canvas_nothing_is_copied(self):
        self.start()
        self.patch(Display, "render_canvas", None)
        with mock.patch.object(sdl2, "SDL_RenderCopy") as copy:
            Display._copy_canvas_to_window()
        copy.assert_not_called()

    def test_a_scaled_screen(self):
        self.start()
        self.device(should_scale_screen=True, output_screen_width=320, output_screen_height=240)
        with mock.patch.object(Display, "scale_texture_to_fit", wraps=Display.scale_texture_to_fit) as scale:
            Display.present()
        scale.assert_called_once_with(Display.render_canvas, 320, 240)

    def test_fading(self):
        self.start()
        Display.lock_current_image()
        ticks = iter(range(0, 1000, 20))
        with mock.patch.object(sdl2, "SDL_GetTicks", side_effect=lambda: next(ticks)):
            Display.present(fade=True)
        self.assertGreater(next(ticks), Display.FADE_DURATION_MS)

    def test_bars_may_be_drawn_last(self):
        self.start(theme={"renderTopAndBottomBarLast": True})
        Display._frame_draws.clear()
        Display.clear("Title", bottom_bar_text="Below")
        self.assertFalse(any(d[0] == "text" for d in Display._frame_draws))
        Display.add_index_text(1, 9)
        Display.present()
        self.assertLessEqual({"Title", "1/", "9"}, set(self.ui.texts()))
        self.assertIsNone(Display.bottom_bar_text)
        self.assertEqual(Display.get_current_top_bar_title(), "Title")

    def test_index_text(self):
        self.start(theme={"showIndexText": False})
        Display._frame_draws.clear()
        Display.add_index_text(3, 100)
        self.assertEqual(Display._frame_draws, [])
        Display.add_index_text(3, 100, force_include_index=True, letter="Q")
        self.assertEqual([d[1] for d in Display._frame_draws], ["100", "003/", "Q"])

    def test_bars_count_unless_the_theme_ignores_them(self):
        self.start()
        top, bottom = Display.get_top_bar_height(), Display.get_bottom_bar_height()
        self.assertGreater(min(top, bottom), 0)
        self.assertEqual(Display.get_usable_screen_height(), 480 - top - bottom)
        self.assertEqual(Display.get_center_of_usable_screen_height(), (480 - bottom - top) // 2 + top)
        Theme._data["ignoreTopAndBottomBarForLayout"] = True
        self.assertEqual((Display.get_top_bar_height(False), Display.get_top_bar_height(), Display.get_bottom_bar_height(),
                          Display.get_usable_screen_height(), Display.get_center_of_usable_screen_height()),
                         (0, top, 0, 480, 240))

    def test_a_frame_that_shows_the_same_is_noticed(self):
        self.start()
        Display.display_message("a")
        changed = Display.last_change_time()
        for expected in (0, 1, 2):
            Display.clear("Same")
            Display.present()
            self.assertEqual(Display.unchanged_frames(), expected)
        self.assertGreaterEqual(Display.last_change_time(), changed)
        self.assertGreaterEqual(Display.last_present_time(), Display.last_change_time())

    def test_something_to_do_after_the_next_frame(self):
        self.start()
        done = []
        Display.after_next_present(lambda: done.append(1))
        self.assertEqual(done, [])
        Display.present()
        Display.present()
        self.assertEqual(done, [1])

    def test_volume_shows_at_once(self):
        self.start()
        with mock.patch.object(Controller, "request_redraw") as redraw:
            Display.volume_changed(5)
        redraw.assert_called_once_with()

    def test_the_selected_tab_is_passed_on(self):
        self.start()
        with mock.patch.object(Display.top_bar, "set_selected_tab") as tab:
            Display.set_selected_tab("Game")
        tab.assert_called_once_with("Game")


class PaceFrameTest(unittest.TestCase):
    def test_waits_out_the_rest_of_a_60th_of_a_second(self):
        self.now = 1_000_000
        self.delays = []

        def counter():
            self.now += 100
            return self.now

        def delay(ms):
            self.delays.append(ms)
            self.now += ms * 1000
        with mock.patch.multiple(sdl2, SDL_GetPerformanceFrequency=lambda: 1_000_000, SDL_GetPerformanceCounter=counter,
                                 SDL_Delay=delay), mock.patch.object(Display, "_last_frame_time", 1_000_000):
            Display.pace_frame()
            self.assertGreaterEqual(Display._last_frame_time, 1_000_000 + 16_666)
            self.assertLess(Display._last_frame_time, 1_000_000 + 17_000)
        self.assertEqual(self.delays, [14])


class ScreenSaverTest(DisplayTestCase):
    def start(self, **settings):
        settings.setdefault("overlayOpacity", 0)
        super().start(theme={"screensaver": settings})
        self.addCleanup(BoxArtLibrary.reset)
        self.addCleanup(ScreenSaver.clear_cache)

    def test_a_plain_colour(self):
        self.start(bgColor="#FF0000", widgets=[])
        ScreenSaver.render()
        self.assertColour(self.pixels().at(5, 5), RED)
        self.assertIsNone(ScreenSaver.seconds_until_next_render())
        self.assertFalse(ScreenSaver.is_animating())

    def test_an_overlay_darkens_the_background(self):
        self.start(bgColor="#FF0000", widgets=[], overlayOpacity=0.5)
        ScreenSaver.render()
        self.assertColour(self.pixels().at(5, 5), (128, 0, 0))

    def test_an_image(self):
        self.start(widgets=[])
        Theme._data["screensaver"]["bgImage"] = self.image("red.png", [[RED] * 8] * 8)
        with mock.patch.object(Display, "image_load", wraps=Display.image_load) as load:
            ScreenSaver.render()
            ScreenSaver.render()
        load.assert_called_once()
        self.assertColour(self.pixels().at(600, 400), RED)

    def test_blur_softens_the_image(self):
        self.start(widgets=[])
        rows = [[RED] * 8 + [BLUE] * 8] * 16
        surface = Display.image_load(self.image("two.png", rows))
        before = ctypes.string_at(surface.contents.pixels, surface.contents.pitch * 16)
        blurred = ScreenSaver._apply_blur(surface, 3)
        self.assertEqual((blurred.contents.w, blurred.contents.h), (16, 16))
        after = ctypes.string_at(blurred.contents.pixels, blurred.contents.pitch * 16)
        sdl2.SDL_FreeSurface(blurred)
        self.assertTrue(after != before, "the pixels are still what they were")

    def split_screen(self, **settings):
        """A menu that is red on the left and blue from x = 320 on."""
        self.start(widgets=[], bgImage=ScreenSaver.SCREEN_SENTINEL, bgColor="#00FF00", **settings)
        self.fill(RED)
        Display.render_box(BLUE, 320, 0, 320, 480)

    def test_the_current_screen(self):
        self.split_screen(blur=0)
        Display.blank_screen()
        self.addCleanup(Display.restore_from_blank)
        self.assertColour(self.pixels().at(318, 200), RED)
        self.assertColour(self.pixels().at(322, 200), BLUE)
        self.assertFalse(ScreenSaver.is_animating())

    def test_the_current_screen_is_blurred_once(self):
        self.split_screen(blur=10)
        ScreenSaver.render()
        first = self.pixels()
        red, green, blue = first.at(320, 200)
        self.assertTrue(60 < red < 200 and 60 < blue < 200 and green < 10, (red, green, blue))
        self.assertColour(first.at(100, 200), RED)
        self.assertColour(first.at(500, 200), BLUE)
        self.fill(WHITE)
        ScreenSaver.render()
        self.assertEqual(self.pixels().data, first.data)

    def test_the_screen_is_copied_anew_each_time_it_starts(self):
        self.split_screen(blur=4)
        ScreenSaver.render()
        self.fill(WHITE)
        Display.blank_screen()
        self.addCleanup(Display.restore_from_blank)
        self.assertColour(self.pixels().at(100, 200), WHITE)

    def test_a_copy_does_not_outlive_its_renderer(self):
        self.split_screen(blur=4)
        ScreenSaver.render()
        Display.reinitialize()
        self.fill(WHITE)
        ScreenSaver.render()
        self.assertColour(self.pixels().at(100, 200), WHITE)
        Display.reinitialize()
        ScreenSaver.clear_cache()

    def test_only_the_current_screen_needs_a_canvas_after_a_game(self):
        self.start(widgets=[])
        Display.reinitialize()
        self.assertIsNone(Display.render_canvas)
        Theme._data["screensaver"]["bgImage"] = ScreenSaver.SCREEN_SENTINEL
        with self.assertLogs("pyui-tests", "ERROR"):
            ScreenSaver.render()
        self.assertTrue(Display.render_canvas)
        Display.reinitialize()
        self.assertTrue(Display.render_canvas)

    def test_a_screen_that_cannot_be_copied(self):
        self.split_screen(blur=4)
        with mock.patch.object(sdl2, "SDL_CreateTexture", return_value=None) as create, \
                self.assertLogs("pyui-tests", "ERROR"):
            ScreenSaver.render()
            tries = create.call_count
            ScreenSaver.render()
        self.assertEqual(create.call_count, tries)
        self.assertColour(self.pixels().at(100, 200), GREEN)

    def test_images_that_do_not_load(self):
        self.start(bgColor="#0000FF", widgets=[])
        bad = self.ui.root / "bad.png"
        bad.write_text("x")
        Theme._data["screensaver"]["bgImage"] = str(bad)
        ScreenSaver.render()
        self.assertColour(self.pixels().at(5, 5), BLUE)
        Theme._data["screensaver"]["bgImage"] = self.image("red.png", [[RED]])
        with mock.patch.object(sdl2, "SDL_CreateTextureFromSurface", return_value=None), \
                self.assertLogs("pyui-tests", "ERROR"):
            ScreenSaver.render()
        self.assertColour(self.pixels().at(5, 5), BLUE)
        bad_gif = self.ui.root / "bad.gif"
        bad_gif.write_text("x")
        Theme._data["screensaver"]["bgImage"] = str(bad_gif)
        ScreenSaver.render()
        self.assertColour(self.pixels().at(5, 5), BLUE)

    def test_a_gif_moves(self):
        self.start(widgets=[])
        Theme._data["screensaver"]["bgImage"] = self.gif()
        with mock.patch("display.screensaver.time.monotonic", side_effect=lambda: self.now):
            ScreenSaver.render()
            self.assertColour(self.pixels().at(5, 5), RED)
            self.assertTrue(ScreenSaver.is_animating())
            self.assertAlmostEqual(ScreenSaver.seconds_until_next_render(), 0.2, places=3)
            ScreenSaver.render_if_needed()
            self.assertColour(self.pixels().at(5, 5), RED)
            self.now += 1
            ScreenSaver.render_if_needed()
            self.assertColour(self.pixels().at(5, 5), BLUE)

    def test_gif_frames_are_converted_in_a_copy(self):
        self.start(widgets=[])
        self.device(might_require_surface_format_conversion=True)
        Display.supported_formats = {sdl2.SDL_PIXELFORMAT_ARGB1555}
        self.addCleanup(delattr, Display, "supported_formats")
        Theme._data["screensaver"]["bgImage"] = self.gif()
        ScreenSaver.render()
        self.assertColour(self.pixels().at(5, 5), RED)

    def test_a_gif_frame_that_fails_does_not_stop_the_clock(self):
        self.start(bgColor="#00FF00", widgets=[])
        Theme._data["screensaver"]["bgImage"] = self.gif()
        with mock.patch.object(ScreenSaver, "_texture_from_borrowed_surface", return_value=None), \
                self.assertLogs("pyui-tests", "ERROR"):
            ScreenSaver.render()
        self.assertColour(self.pixels().at(5, 5), GREEN)
        self.assertGreater(ScreenSaver.seconds_until_next_render(), 0)

    def test_box_art_takes_turns(self):
        self.start(bgColor="#00FF00", bgImage=ScreenSaver.BOXART_SENTINEL, boxartIntervalSec=15, widgets=[])
        bad = self.ui.root / "bad.png"
        bad.write_text("x")
        art = iter([self.image("red.png", [[RED]]), str(bad), self.image("blue.png", [[BLUE]])])
        with mock.patch.multiple(BoxArtLibrary, ensure_scanned=mock.DEFAULT, discard=mock.DEFAULT,
                                 next_image=lambda: next(art), is_scanning=lambda: False) as library, \
                mock.patch("display.screensaver.time.monotonic", side_effect=lambda: self.now):
            ScreenSaver.render()
            self.assertColour(self.pixels().at(320, 240), RED)
            self.assertColour(self.pixels().at(5, 5), GREEN)
            self.now += 14
            ScreenSaver.render()
            self.assertColour(self.pixels().at(320, 240), RED)
            self.now += 1
            ScreenSaver.render()
            self.assertColour(self.pixels().at(320, 240), BLUE)
        library["discard"].assert_called_once_with(str(bad))

    def test_no_box_art_yet(self):
        self.start(bgImage=ScreenSaver.BOXART_SENTINEL, widgets=[])
        with mock.patch.multiple(BoxArtLibrary, ensure_scanned=mock.DEFAULT, next_image=lambda: None,
                                 is_scanning=lambda: True):
            ScreenSaver.render()
        self.assertAlmostEqual(ScreenSaver.seconds_until_next_render(), 1, delta=0.5)

    def test_the_theme_may_bring_a_background(self):
        self.start()
        theme = self.ui.root / "theme"
        theme.mkdir()
        (theme / "own.png").write_text("")
        with mock.patch.object(Theme, "_path", str(theme)):
            self.assertEqual(ScreenSaver._get_bg_image(""), "")
            self.assertEqual(ScreenSaver._get_bg_image("own.png"), str(theme / "own.png"))
            for name in ("screensaver.png", "screensaver.gif"):
                (theme / name).write_text("")
                self.assertEqual(ScreenSaver._get_bg_image("missing.png"), str(theme / name))

    def drawn_texts(self, *widgets, **settings):
        self.start(widgets=list(widgets), **settings)
        texts = []
        real = ScreenSaver._draw_text.__func__

        def draw(text, *args, **kwargs):
            texts.append((text, args[2]))
            real(ScreenSaver, text, *args, **kwargs)
        self.patch(ScreenSaver, "_draw_text", draw)
        self.device(get_battery_percent=80, get_charge_status=ChargeStatus.DISCONNECTED)
        ScreenSaver.render()
        return texts

    def test_text_widgets(self):
        texts = self.drawn_texts({"type": "text", "value": "Hi", "color": "#010203"}, {"type": "text"}, {"type": "clock"},
                                 {"type": "date"}, {"type": "battery"}, {"type": "text", "value": "no", "enabled": False})
        self.assertEqual(texts[0], ("Hi", (1, 2, 3)))
        self.assertRegex(texts[1][0], r"^\d\d?:\d\d")
        self.assertIn(str(datetime.datetime.now().day), texts[2][0])
        self.assertEqual(texts[3][0], "80%")
        self.assertEqual(len(texts), 4)
        self.assertLessEqual(ScreenSaver.seconds_until_next_render(), 60)

    def test_widgets_can_be_switched_off(self):
        self.assertEqual(self.drawn_texts({"type": "clock"}, {"type": "date"}, {"type": "battery"}, showClock=False,
                                          showDate=False, showBattery=False), [])

    def test_battery_colours_and_blocks(self):
        self.drawn_texts()
        for percent, status, style, expected in (
                (9, ChargeStatus.CHARGING, "percent", ("+9%", (255, 80, 80))),
                (30, ChargeStatus.DISCONNECTED, "percent", ("30%", (255, 200, 80))),
                (60, ChargeStatus.DISCONNECTED, "blocks", ("[|||  ] 60%", WHITE))):
            self.device(get_battery_percent=percent, get_charge_status=status)
            with mock.patch.object(ScreenSaver, "_draw_text") as draw:
                ScreenSaver._render_widget({"type": "battery", "style": style}, 640, 480, Display)
            self.assertEqual((draw.call_args.args[0], draw.call_args.args[3]), expected)

    def test_drawn_batteries_fill_up(self):
        self.start(widgets=[])
        for style in ("bar", "pill", "segments"):
            lit = []
            for percent in (0, 50, 100):
                self.device(get_battery_percent=percent, get_charge_status=ChargeStatus.DISCONNECTED)
                self.fill(BLACK)
                ScreenSaver._render_widget({"type": "battery", "style": style}, 640, 480, Display)
                pixels = self.pixels()
                lit.append(sum(pixels.at(x, 240) != BLACK for x in range(200, 440)))
            with self.subTest(style=style):
                self.assertLess(lit[0], lit[1])
                self.assertLess(lit[1], lit[2])

    def test_analog_clock(self):
        self.start(widgets=[])
        self.fill(BLACK)
        three = datetime.datetime(2024, 1, 1, 3, 0)
        with mock.patch("display.screensaver.datetime.datetime") as clock:
            clock.now.return_value = three
            ScreenSaver._render_widget({"type": "clock", "style": "analog", "fontSize": 100}, 640, 480, Display)
        pixels = self.pixels()
        self.assertEqual(pixels.bounds("red", 0), (220, 140, 420, 340))
        self.assertColour(pixels.at(360, 240), WHITE)  # the hour hand, at 3
        self.assertColour(pixels.at(320, 180), WHITE)  # the minute hand, at 12
        self.assertColour(pixels.at(280, 240), BLACK)
        self.assertColour(pixels.at(320, 300), BLACK)

    def test_text_that_cannot_be_drawn_is_left_out(self):
        self.start(widgets=[])
        with mock.patch.object(ScreenSaver, "_get_widget_font", return_value=None):
            ScreenSaver._draw_text("x", 0, 0, WHITE, 12, Display)
        self.fill(BLACK)
        ScreenSaver._draw_text("x", 100, 100, WHITE, 40, Display, center=False)
        self.assertGreaterEqual(self.pixels().bounds("red", 0)[0], 100)
        with mock.patch.object(sdl2, "SDL_CreateTextureFromSurface", return_value=None):
            ScreenSaver._draw_text("x", 0, 0, WHITE, 12, Display)

    def test_a_widget_may_have_its_own_font(self):
        self.start(widgets=[])
        self.assertEqual(ScreenSaver._get_widget_font({"font": "nunwen.ttf"}), str(Path(self.ui.theme_dir) / "nunwen.ttf"))
        self.assertEqual(ScreenSaver._get_widget_font({"font": "gone.ttf"}), Theme.get_font(FontPurpose.LIST))
        with mock.patch.object(Theme, "get_font", return_value="gone.ttf"):
            self.assertIsNone(ScreenSaver._get_widget_font(None))

    def test_a_failed_render_waits_before_the_next(self):
        self.start(widgets=[{"type": "clock"}], bgColor="rubbish")
        with self.assertLogs("pyui-tests", "ERROR"):
            ScreenSaver.render()
        self.assertGreater(ScreenSaver.seconds_until_next_render(), 0)

    def test_it_follows_the_screen(self):
        self.start(widgets=[])
        self.device(screen_rotation=90)
        ScreenSaver.render()
        self.device(should_scale_screen=True, output_screen_width=320, output_screen_height=240)
        ScreenSaver.render()

    def test_the_device_rests_while_it_is_still(self):
        self.start(widgets=[])
        calls = mock.Mock()
        calls.dim_backlight_for_screensaver.return_value = True
        for name in ("set_cpu_low_power", "set_cpu_normal", "dim_backlight_for_screensaver",
                     "restore_backlight_after_screensaver"):
            self.patch(self.ui.device, name, getattr(calls, name))
        Display.blank_screen()
        Display.blank_screen()
        self.assertEqual([c[0] for c in calls.method_calls], ["set_cpu_low_power", "dim_backlight_for_screensaver"])
        calls.reset_mock()
        Display.restore_from_blank()
        Display.restore_from_blank()
        self.assertEqual([c[0] for c in calls.method_calls], ["restore_backlight_after_screensaver", "set_cpu_normal"])
        for name in ("set_cpu_low_power", "set_cpu_normal", "dim_backlight_for_screensaver",
                     "restore_backlight_after_screensaver"):
            getattr(calls, name).side_effect = OSError("no")
        Display.blank_screen()
        Display._screensaver_dimmed = Display._screensaver_lowered_cpu = True
        Display.restore_from_blank()
        self.assertFalse(Display._screensaver_active)

    def test_an_animation_keeps_the_device_awake(self):
        self.start(widgets=[])
        Theme._data["screensaver"]["bgImage"] = self.gif()
        with mock.patch.object(self.ui.device, "set_cpu_low_power") as rest:
            Display.blank_screen()
        rest.assert_not_called()
        Display.restore_from_blank()


class KeyboardTest(DisplayTestCase):
    def type(self, *buttons, text=""):
        self.ui.press(*buttons)
        return OnScreenKeyboard().get_input("Name", text)

    def test_typing(self):
        self.start()
        self.assertEqual(self.type("down", "down", "a", "right", "a", "start"), "qw")
        self.assertLessEqual({"Keyboard", "Name", "qw", "z"}, self.ui.seen_texts())
        self.assertIsNone(Controller.touch_navigation_view)

    def test_edges_wrap(self):
        self.start()
        self.assertEqual(self.type("left", "a", "right", "a", "start"), "=`")
        self.assertEqual(self.type("up", "a", "down", "a", "start"), " `")

    def test_shift_is_for_one_letter_and_caps_for_all(self):
        self.start()
        self.assertEqual(self.type("down", "down", "l1", "a", "a", "start"), "Qq")
        self.assertEqual(self.type("down", "down", "r1", "a", "a", "r1", "a", "start"), "QQq")
        self.assertEqual(self.type("down", "down", "r1", "l1", "l1", "a", "start"), "q")

    def test_the_keys_with_symbols(self):
        self.start()
        caps = ("down", "down", "down", "a", "right", "a", "a", "left", "a", "right", "a")
        self.assertEqual(self.type(*caps, "start"), "AAa")
        shift = ("up", "up", "a", "right", "right", "a", "a")
        self.assertEqual(self.type(*shift, "start"), "Zz")
        self.assertEqual(self.type("down", "down", "down", "left", "a", "start", text="ab"), "a")
        self.assertEqual(self.type("up", "up", "left", "a", text="done"), "done")

    def test_leaving_without_text(self):
        self.start()
        self.assertIsNone(self.type("select", text="ab"))
        self.assertIsNone(self.type("b", "b", "b", text="ab"))

    def test_touch(self):
        self.start()
        keyboard = OnScreenKeyboard()
        self.assertIsNone(keyboard.touch_key_position_at((1, 1)))  # not drawn yet

        def at(row, column):
            return (keyboard.touch_key_x_pad + keyboard.touch_key_x_offset * column + 3,
                    keyboard.touch_key_y + keyboard.touch_key_height * row + 3)

        def finger(row, column):
            return lambda: Controller.set_touch_point(*at(row, column))
        self.ui.press(finger(2, 4), ControllerInput.TOUCH_TAP, finger(3, 1), ControllerInput.TOUCH_DRAG, "a",
                      finger(4, 12), ControllerInput.TOUCH_TAP)
        self.assertEqual(keyboard.get_input(None), "ta")
        self.assertEqual(keyboard.selected, 4 * 13 + 12)
        self.assertEqual((keyboard.touch_index_at(at(1, 2)), keyboard.touch_drag_index_at(at(1, 2))), (15, 15))
        self.assertEqual([keyboard.touch_follows_finger_from_anywhere(p) for p in (at(0, 0), (1, 1), None)],
                         [True, False, False])
        self.assertEqual([keyboard.touch_uses_dpad_swipe(p) for p in (at(0, 0), (1, 1))], [False, True])
        self.assertIsNone(keyboard.touch_tap_input(at(0, 0)))
        self.assertEqual(keyboard.touch_swipe_sensitivity(), 2)
        self.assertEqual([keyboard.touch_swipe_direction(*d) for d in ((9, 0), (-9, 0), (0, 9), (0, -9))],
                         [ControllerInput.DPAD_RIGHT, ControllerInput.DPAD_LEFT, ControllerInput.DPAD_DOWN,
                          ControllerInput.DPAD_UP])

    def test_a_long_text_shows_its_end(self):
        self.start()
        keyboard = OnScreenKeyboard()
        keyboard.entered_text = "0123456789" * 20
        shown = keyboard._entry_display_text(200)
        self.assertTrue(shown.startswith("...") and shown.endswith("789"))
        self.assertLessEqual(Display.get_text_dimensions(FontPurpose.ON_SCREEN_KEYBOARD, shown)[0], 200)
        self.assertEqual(keyboard._entry_display_text(1), "...")
        keyboard.entered_text = "ab"
        self.assertEqual(keyboard._entry_display_text(200), "ab")


class TopBarIconsTest(unittest.TestCase):
    """The icons at the right of the top bar."""

    def icons(self, **device):
        ui = HeadlessUi(self)
        for name, value in device.items():
            setattr(ui.device, name, lambda value=value: value)
        if "supports_volume" in device:
            Display.top_bar.volume_changed(35)
        Display.clear("Games")
        Display.present()
        return ui

    def test_wifi_and_bluetooth(self):
        nothing = set(self.icons().images())
        for status in (WifiStatus.GREAT, WifiStatus.OFF):
            ui = self.icons(supports_wifi=True, is_wifi_enabled=True, get_wifi_status=status, get_bluetooth_status="audio")
            shown = set(ui.images()) - nothing
            self.assertIn(os.path.basename(Theme.get_wifi_icon(status)), shown)
            self.assertIn(os.path.basename(Theme.get_bluetooth_icon("audio")), shown)

    def test_the_volume_shows_for_three_seconds_after_a_change(self):
        ui = self.icons(supports_volume=True)
        indicator = os.path.basename(Theme.get_volume_indicator(7))
        self.assertIn(indicator, ui.images())
        Display.top_bar.volume_changed_time -= 4
        Display.clear("Games")
        Display.present()
        self.assertNotIn(indicator, ui.images())
        self.assertNotIn(indicator, self.icons(supports_volume=False).images())


class BarsTest(unittest.TestCase):
    """The bars are only worked out again when something they show has changed."""
    HINTS = [BottomBarHint(ControllerInput.A, "Open"), BottomBarHint(ControllerInput.B, "Back")]

    def start(self, **kwargs):
        self.ui = HeadlessUi(self, **kwargs)
        self.answers = {"supports_wifi": True, "is_wifi_enabled": True, "get_wifi_status": WifiStatus.GREAT, "supports_volume": True,
                        "get_bluetooth_status": "off", "get_battery_percent": 50, "get_charge_status": ChargeStatus.DISCONNECTED}
        for name in self.answers:
            setattr(self.ui.device, name, lambda name=name: self.answers[name])
        patcher = mock.patch.object(TopBar, "get_current_time_hhmm", return_value="10:00")
        self.clock = patcher.start()
        self.addCleanup(patcher.stop)
        Display.top_bar, Display.bottom_bar = TopBar(), BottomBar()

    def frame(self, title="Games", hints=HINTS, **kwargs):
        """Everything one clear() copies to the screen, and the draws it notes down."""
        copies = []
        copy = sdl2.SDL_RenderCopy

        def spy(renderer, texture, source, destination):
            copies.append((ctypes.cast(texture, ctypes.c_void_p).value,
                           *((rect.x, rect.y, rect.w, rect.h) if rect else None for rect in (source, destination))))
            return copy(renderer, texture, source, destination)
        Display._frame_draws = []
        with mock.patch.object(sdl2, "SDL_RenderCopy", spy):
            Display.clear(title, bottom_bar_hints=hints, **kwargs)
        return copies, Display._frame_draws

    def times_worked_out(self, *args, **kwargs):
        """How many of the two bars a frame works out."""
        with mock.patch.object(TopBar, "_work_out_top_bar", autospec=True, side_effect=TopBar._work_out_top_bar) as top, \
                mock.patch.object(BottomBar, "_work_out_bottom_bar", autospec=True, side_effect=BottomBar._work_out_bottom_bar) as bottom:
            self.frame(*args, **kwargs)
        return top.call_count + bottom.call_count

    def settle(self, *args, **kwargs):
        # Twice: the bottom bar is laid out with the height it had the frame before
        self.frame(*args, **kwargs)
        self.frame(*args, **kwargs)

    def assert_as_if_worked_out(self, *args, **kwargs):
        reused = self.frame(*args, **kwargs)
        for bar in (Display.top_bar, Display.bottom_bar):
            bar.recorded = RecordedDraws(bar, bar.recorded._sets)
        self.assertEqual(reused, self.frame(*args, **kwargs))

    def test_the_same_bars_are_not_worked_out_again(self):
        self.start()
        self.settle()
        self.assertEqual(self.times_worked_out(), 0)
        self.assertGreater(len(self.frame()[0]), 8)
        self.assert_as_if_worked_out()

    def test_what_they_show_is_never_old(self):
        def answer(**answers):
            return lambda: self.answers.update(answers)
        changes = {
            "battery": answer(get_battery_percent=20), "charging": answer(get_charge_status=ChargeStatus.CHARGING),
            "wifi": answer(get_wifi_status=WifiStatus.BAD), "wifi off": answer(is_wifi_enabled=False),
            "bluetooth": answer(get_bluetooth_status="audio"), "volume": lambda: Display.top_bar.volume_changed(35),
            "clock": lambda: setattr(self.clock, "return_value", "10:01"),
            "a theme setting": lambda: Theme.set_display_battery_percent(not Theme.display_battery_percent()),
            "the clock setting": lambda: Theme.set_show_clock(False),
            "the buttons setting": lambda: Theme.set_show_bottom_bar_buttons("Off"),
            "fonts": Display.clear_text_cache, "images": Display.clear_image_cache,
        }
        for name, change in changes.items():
            with self.subTest(name):
                self.start()
                self.settle()
                before = self.frame()[1]
                change()
                self.settle()
                if name not in ("fonts", "images"):
                    self.assertNotEqual(self.frame()[1], before)
                self.assert_as_if_worked_out()

    def test_the_bottom_bar_is_laid_out_with_the_heights_so_far(self):
        for change in ({"back_icon_h": 90}, {"bottom_bar_h": 90}):
            self.start()
            self.settle()
            vars(Display.bottom_bar).update(change)
            self.assertEqual(self.times_worked_out(), 1)

    def test_the_volume_goes_away(self):
        self.start()
        self.settle()
        before = self.frame()
        Display.top_bar.volume_changed(35)
        self.assertNotEqual(self.frame(), before)
        Display.top_bar.volume_changed_time -= 4
        self.assertEqual(self.frame(), before)

    def test_another_screen_and_back(self):
        self.start()
        self.settle()
        games = self.frame()
        for other in ({"title": "Apps"}, {"hints": self.HINTS[:1]}, {"hide_top_bar_icons": True}, {"bottom_bar_text": "Hello"},
                      {"render_bottom_bar_icons_and_images": False}):
            with self.subTest(other):
                self.settle(**other)
                self.assertNotEqual(self.frame(**other)[1], games[1])
                self.assert_as_if_worked_out(**other)
                self.settle()
                self.assertEqual(self.frame(), games)

    def test_the_bars_of_the_last_few_screens_are_kept(self):
        self.start()
        screens = [{"title": "Home", "hints": self.HINTS[:1]}, {"title": "Games"}, {"title": "GB", "hide_top_bar_icons": True}]
        for screen in screens * 2:
            self.settle(**screen)
        for screen in screens * 2:
            with self.subTest(screen):
                self.assertEqual(self.times_worked_out(**screen), 0)
                state = {name: getattr(bar, name) for bar in (Display.top_bar, Display.bottom_bar) for name in bar.recorded._sets}
                self.assertEqual(Display.get_current_top_bar_title(), screen["title"])
                self.assert_as_if_worked_out(**screen)
                for bar in (Display.top_bar, Display.bottom_bar):
                    for name in bar.recorded._sets:
                        self.assertEqual(getattr(bar, name), state[name], name)
                for other in screens:  # assert_as_if_worked_out forgot them
                    self.settle(**other)

    def test_a_long_title_starts_over_after_another_screen(self):
        self.start()
        title = "A title that is much too long for the bar it is in " * 3
        self.settle("Games")
        self.settle(title)
        start = self.frame(title)[0]
        Display.top_bar.title_scroll_amount = 5
        self.assertNotEqual(self.frame(title)[0], start)
        self.assertEqual(self.times_worked_out("Games"), 0)
        self.assertEqual(self.frame(title)[0], start)

    def test_the_language(self):
        for theme in ({"skipMainMenu": True, "showBottomBarButtons": "On"}, {"showBottomBarButtons": "Contextual"}):
            with self.subTest(theme):
                self.start(theme=theme)
                hints = self.HINTS if theme.get("skipMainMenu") else None
                self.settle(hints=hints)
                before = self.frame(hints=hints)[1]
                with mock.patch.object(Language, "label", side_effect=lambda key, default: "xx " + default), \
                        mock.patch.object(Language, "games", return_value="Spiele"):
                    self.settle(hints=hints)
                    self.assertNotEqual(self.frame(hints=hints)[1], before)
                    self.assert_as_if_worked_out(hints=hints)

    def test_the_selected_tab(self):
        self.start(theme={"skipMainMenu": True})
        self.settle()
        before = self.frame()[1]
        Display.set_selected_tab("App")
        self.assertNotEqual(self.frame()[1], before)
        self.assert_as_if_worked_out()

    def test_a_scrolling_title_keeps_moving(self):
        self.start()
        title = "A title that is much too long for the bar it is in " * 3
        self.settle(title)
        before = self.frame(title)[0]
        Display.top_bar.title_scroll_started -= 2
        Display.top_bar.title_scroll_last_update -= 2
        self.assertNotEqual(self.frame(title)[0], before)

    def test_only_what_is_still_there_next_time_is_kept(self):
        self.start()
        color = (1, 2, 3)
        for name, render in {
            "text with an alpha": lambda: Display.render_text("A", 0, 0, color, FontPurpose.LIST, alpha=100),
            "box": lambda: Display.render_box(color, 0, 0, 5, 5),
            "textures freed while drawing": lambda: (Display.render_text("A", 0, 0, color, FontPurpose.LIST), Display.clear_text_cache()),
        }.items():
            with self.subTest(name):
                recorded, calls = RecordedDraws(), []
                for _ in range(2):
                    recorded.draw("key", lambda: (calls.append(1), render()))
                self.assertEqual(len(calls), 2)

    def test_the_last_few_are_kept(self):
        self.start()
        self.settle()
        self.settle("Apps", self.HINTS[:1])
        self.assertEqual(self.times_worked_out(), 0)
        self.assertEqual(self.times_worked_out("Apps", self.HINTS[:1]), 0)
        for number in range(RecordedDraws.KEPT):
            self.settle(f"Title {number}")
        self.assertEqual(self.times_worked_out("Apps", self.HINTS[:1]), 2 - 1)  # only the title was used up

    def test_a_repeated_one_sets_what_others_read_of_it(self):
        self.start()
        owner, recorded = mock.Mock(size=0), None
        recorded = RecordedDraws(owner, ("size",))
        for size in (10, 20):
            recorded.draw(size, lambda: setattr(owner, "size", size))
        recorded.draw(10, self.fail)
        self.assertEqual(owner.size, 10)

    def test_one_that_was_broken_off_is_not_kept(self):
        self.start()
        recorded = RecordedDraws()
        recorded.draw("key", lambda: None)
        with self.assertRaises(ValueError):
            recorded.draw("other", mock.Mock(side_effect=ValueError))
        self.assertIsNone(Display.recording)
        for key in ("other", "key"):
            render = mock.Mock()
            recorded.draw(key, render)
            render.assert_called_once_with()


class NextFrameTest(DisplayTestCase):
    """With the background and the bars drawn ahead, every frame shown is the same as without."""
    HINTS = [BottomBarHint(ControllerInput.A, "Open"), BottomBarHint(ControllerInput.B, "Back")]

    def start(self, ahead=True, **kwargs):
        super().start(**kwargs)
        self.device(keeps_back_buffer=ahead, supports_popup_menu=False)
        self.patch(TopBar, "get_current_time_hhmm", mock.Mock(return_value="10:00"))
        Display.top_bar, Display.bottom_bar = TopBar(), BottomBar()
        # As on the Mini, whose SDL has no memory for a canvas
        sdl2.SDL_SetRenderTarget(Display.renderer.renderer, None)
        sdl2.SDL_DestroyTexture(Display.render_canvas)
        Display.render_canvas = None
        self.patch(Display, "next_frame", NextFrame())
        Display.next_frame.start()
        self.shown = []
        present = Display.renderer.present
        self.patch(Display.renderer, "present", lambda: (self.shown.append(self.pixels().data), present()))

    def frame(self, title="Games", hints=HINTS, row="A row", **kwargs):
        Display.clear(title, bottom_bar_hints=hints, **kwargs)
        for y in (5, 200):  # the first is where the top bar is
            Display.render_text(row, 100, y, WHITE, FontPurpose.LIST)
        Display.present()

    def assert_shows_the_same(self, *steps, **kwargs):
        # A theme's images behind the bars cover what is wrong below them
        for bar_images in (True, False):
            with self.subTest(bar_images=bar_images):
                self.compare_frames(steps, bar_images, kwargs)

    def compare_frames(self, steps, bar_images, kwargs):
        shown = []
        for ahead in (True, False):
            self.start(ahead, **kwargs)
            if not bar_images:
                for name in ("get_title_bar_bg", "bottom_bar_bg"):
                    self.patch(Theme, name, mock.Mock(return_value=None))
            for step in steps:
                step()
            self.assertEqual(Display.next_frame.is_drawn(), ahead)
            shown.append(self.shown)
            self.doCleanups()  # so that both start from the same
        self.assertGreaterEqual(len(shown[0]), 2)
        # Lists of large bytes: a diff of them would take minutes
        self.assertTrue(shown[0] == shown[1])

    def test_it_is_only_used_where_it_can_be(self):
        self.start()
        for buffer, popups, used in ((True, False, True), (False, False, False), (True, True, False)):
            with self.subTest(buffer=buffer, popups=popups):
                self.device(keeps_back_buffer=buffer, supports_popup_menu=popups)
                Display.next_frame.start()
                self.frame()
                self.assertEqual(Display.next_frame.is_drawn(), used)

    def test_it_is_not_used_before_the_menu_starts_it(self):
        self.start()
        Display.next_frame = NextFrame()
        self.frame()
        self.assertFalse(Display.next_frame.is_drawn())

    def test_it_is_not_used_with_a_canvas(self):
        self.start()
        self.patch(Display, "render_canvas", Display.background_texture)
        Display.next_frame.draw_ahead()
        self.assertFalse(Display.next_frame.is_drawn())

    def test_the_next_frame_does_not_draw_them_again(self):
        self.start()
        self.frame()
        self.frame()
        with mock.patch.object(sdl2, "SDL_RenderCopy") as copy:
            Display.clear("Games", bottom_bar_hints=self.HINTS)
        copy.assert_not_called()

    def test_the_same_frames_are_shown(self):
        self.assert_shows_the_same(self.frame, self.frame, lambda: self.frame(row="Another"), self.frame)

    def test_a_bar_that_changed(self):
        self.assert_shows_the_same(
            self.frame, lambda: self.frame("A"), lambda: self.frame("A longer title"), lambda: self.frame(hints=[]),
            lambda: self.frame("", self.HINTS[:1]), self.frame,
            lambda: self.frame(render_bottom_bar_icons_and_images=False), self.frame)

    def test_bars_drawn_over_the_rows(self):
        self.assert_shows_the_same(self.frame, self.frame, theme={"renderTopAndBottomBarLast": True})
        self.assert_shows_the_same(
            self.frame, self.frame, lambda: Theme.set_render_top_and_bottom_bar_last(True), self.frame, self.frame)

    def test_textures_freed_in_between(self):
        for free in (Display.clear_text_cache, Display.clear_image_cache):
            self.assert_shows_the_same(self.frame, self.frame, free, self.frame, self.frame)

    def test_another_background(self):
        def change():
            Display.set_new_bg(self.image("red.png", [[RED] * 640] * 480), is_custom_theme_background=False)
        self.assert_shows_the_same(self.frame, change, self.frame, self.frame)
        self.assert_shows_the_same(self.frame, lambda: self.fill(BLUE), self.frame)

    def test_showing_the_same_frame_again_leaves_it_there(self):
        self.start()
        self.frame()
        Display.present()  # as UserPrompt does after its message
        self.assertEqual(len(self.shown), 1)
        self.frame()
        self.assertTrue(self.shown[0] == self.shown[1])

    def test_a_screensaver_leaves_nothing_of_it(self):
        self.start()
        self.frame()
        with mock.patch.object(Display, "_screensaver_active", True):
            self.assertFalse(Display.next_frame.take_background())
        self.assertFalse(Display.next_frame.is_drawn())
        self.assertIsNone(Display.top_bar.recorded.drawn_ahead)


if __name__ == "__main__":
    unittest.main()
