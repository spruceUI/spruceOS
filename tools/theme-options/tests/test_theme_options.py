import importlib
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
import zlib
from unittest import mock

# tools/theme-options/tests -> repo root, then PyUI's main-ui folder (where the device code lives)
MAIN_UI = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                       "App", "PyUI", "main-ui")
if MAIN_UI not in sys.path:
    sys.path.insert(0, MAIN_UI)

from themes.theme_options import ThemeOptions as to  # noqa: E402

ROLES = ["text", "list", "selected", "accent", "dim", "bar"]
GRUVBOX = {"text": "#EBDBB2", "list": "#A89984", "selected": "#FABD2F",
           "accent": "#FE8019", "dim": "#665C54", "bar": "#3C3836"}
NORD = {"text": "#eceff4", "list": "#d8dee9", "selected": "#88c0d0",
        "accent": "#81a1c1", "dim": "#4c566a", "bar": "#3b4252"}
CONFIG_KEYS = {
    "title.color": "text",
    "list.color": "list",
    "grid.color": "dim",
    "screensaver.widgets[type=clock].color": "selected",
}


def hex_rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def manifest_dict():
    return {
        "formatVersion": 1,
        "variants": {"default": "consoles",
                     "list": [{"id": "consoles", "name": "Consoles"},
                              {"id": "controllers", "name": "Controllers"}]},
        "colors": {
            "roles": [{"id": r, "name": r.title()} for r in ROLES],
            "configKeys": CONFIG_KEYS,
            "igmKeys": {"colors.sel": {"role": "accent", "suffix": "FF"}},
            "defaultPalette": "Gruvbox",
            "palettes": [{"name": "Gruvbox", "colors": GRUVBOX},
                         {"name": "Nord", "colors": NORD}],
        },
    }


def tpl_bytes(w, h, entries, indexes, wide=False):
    """entries: (alpha, kind, src, target, t, r, g, b), t in thousandths."""
    out = b"PUT2" + struct.pack("<HHHH", w, h, len(entries), 1 if wide else 0)
    for e in entries:
        out += struct.pack("<BBHBHBBB", *e)
    raw = struct.pack("<%dH" % len(indexes), *indexes) if wide else bytes(indexes)
    return out + zlib.compress(raw)


def decode_png(data):
    """Tiny RGBA decoder, filter type 0 only. Returns (w, h, [(r,g,b,a), ...])."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, w, h = 8, b"", 0, 0
    while pos < len(data):
        (n,) = struct.unpack_from(">I", data, pos)
        kind = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + n]
        (crc,) = struct.unpack_from(">I", data, pos + 8 + n)
        assert crc == zlib.crc32(kind + payload) & 0xFFFFFFFF
        if kind == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", payload[:10])
            assert (depth, ctype) == (8, 6)
        elif kind == b"IDAT":
            idat += payload
        pos += 12 + n
    raw = zlib.decompress(idat)
    px = []
    for y in range(h):
        row = raw[y * (w * 4 + 1):(y + 1) * (w * 4 + 1)]
        assert row[0] == 0
        px += [tuple(row[1 + i * 4:5 + i * 4]) for i in range(w)]
    return w, h, px


def write(path, data, binary=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb" if binary else "w") as fh:
        fh.write(data if binary else json.dumps(data))


class ThemeFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # os.sync() flushes the whole machine; keep tests fast
        patcher = mock.patch.object(os, "sync", create=True)
        self.sync = patcher.start()
        self.addCleanup(patcher.stop)
        self.theme = os.path.join(self.tmp, "Example")
        self.opts = os.path.join(self.theme, "options")
        self.manifest = manifest_dict()
        write(os.path.join(self.opts, "manifest.json"), self.manifest)
        write(os.path.join(self.opts, "variants", "consoles", "icons", "a.png"), b"CONSOLES", True)
        write(os.path.join(self.opts, "variants", "controllers", "icons", "a.png"), b"CONTROLLERS", True)
        write(os.path.join(self.opts, "applied.json"),
              {"variant": "consoles", "palette": "Gruvbox", "colors": GRUVBOX})
        entries = [
            (255, 0, 0, 0, 0, 10, 20, 30),        # 0 fixed
            (200, 1, 3, 0, 1000, 0, 0, 0),        # 1 accent, no target
            (255, 1, 1, 1, 350, 0, 0, 0),         # 2 list toward white
            (128, 1, 1, 2, 500, 0, 0, 0),         # 3 list toward black
            (255, 1, 0, 3, 400, 255, 0, 0),       # 4 text toward fixed red
        ]
        write(os.path.join(self.opts, "templates", "skin", "t.png.tpl"),
              tpl_bytes(4, 4, entries, [i % 5 for i in range(16)]), True)
        wide = [(255, 0, 0, 0, 0, i % 256, i // 256, 7) for i in range(300)]
        write(os.path.join(self.opts, "templates", "skin", "wide.png.tpl"),
              tpl_bytes(2, 2, wide, [0, 299, 256, 1], wide=True), True)
        # 640x480 is shipped (a templates folder of that size), so its config is the theme's own
        os.makedirs(os.path.join(self.opts, "templates", "skin_640x480"))
        write(os.path.join(self.theme, "config.json"), {
            "title": {"color": "#000000", "size": 3},
            "list": {"color": "#000000", "selectedcolor": "#123456"},
            "screensaver": {"widgets": [{"type": "clock", "color": "#111111", "x": 1},
                                        {"type": "date", "color": "#222222"}]},
            "other": 5})
        write(os.path.join(self.theme, "config_640x480.json"),
              {"title": {"color": "#000000"}, "list": {"color": "#000000"}})
        write(os.path.join(self.theme, "igm.json"), {"colors": {"sel": "#00000080", "keep": "#FFFFFF"}})
        self.manifest = to.load_manifest(self.theme)

    def read(self, rel):
        with open(os.path.join(self.theme, rel), "r", encoding="utf-8") as fh:
            return json.load(fh)

    def select(self, **kw):
        sel = {"variant": "controllers", "palette": "Nord", "colors": NORD}
        sel.update(kw)
        to.write_selected(self.theme, self.manifest, sel)


class ManifestTests(ThemeFixture):
    def test_no_manifest(self):
        os.remove(os.path.join(self.opts, "manifest.json"))
        self.assertIsNone(to.load_manifest(self.theme))
        self.assertFalse(to.needs_apply(self.theme))

    def test_unknown_format_version(self):
        self.manifest["formatVersion"] = 2
        write(os.path.join(self.opts, "manifest.json"), self.manifest)
        self.assertIsNone(to.load_manifest(self.theme))

    def test_unreadable_manifest(self):
        with open(os.path.join(self.opts, "manifest.json"), "w") as fh:
            fh.write("{nope")
        self.assertIsNone(to.load_manifest(self.theme))

    def test_default_selection(self):
        self.assertEqual(to.default_selection(self.manifest),
                         {"variant": "consoles", "palette": "Gruvbox", "colors": GRUVBOX})

    def test_normalize(self):
        got = to.normalize(self.manifest, {"variant": "nope", "palette": "Missing",
                                           "colors": {"bar": "#aabbcc", "bogus": "#000000", "text": "red"}})
        self.assertEqual(got["variant"], "consoles")
        self.assertIsNone(got["palette"])
        self.assertEqual(got["colors"]["bar"], "#AABBCC")
        self.assertEqual(got["colors"]["text"], GRUVBOX["text"])
        self.assertNotIn("bogus", got["colors"])
        self.assertEqual(list(got["colors"]), ROLES)

    def test_palette_colors(self):
        self.assertEqual(to.palette_colors(self.manifest, "Nord"), NORD)
        self.assertIsNone(to.palette_colors(self.manifest, "Nope"))

    def test_closest_palette(self):
        edited = dict(NORD, text="#123456")
        self.assertEqual(to.closest_palette(self.manifest, edited), "Nord")
        self.assertEqual(to.closest_palette(self.manifest, dict(GRUVBOX, bar="#000000")), "Gruvbox")
        self.assertIsNone(to.closest_palette(self.manifest, {r: "#000000" for r in ROLES}))
        tie = {r: (GRUVBOX if i < 3 else NORD)[r] for i, r in enumerate(ROLES)}
        self.assertEqual(to.closest_palette(self.manifest, tie), "Gruvbox")

    def test_read_selected_falls_back(self):
        self.assertEqual(to.read_selected(self.theme, self.manifest)["variant"], "consoles")
        self.select()
        self.assertEqual(to.read_selected(self.theme, self.manifest)["palette"], "Nord")
        os.remove(os.path.join(self.opts, "applied.json"))
        os.remove(os.path.join(self.opts, "selected.json"))
        self.assertEqual(to.read_selected(self.theme, self.manifest), to.default_selection(self.manifest))
        self.assertIsNone(to.read_applied(self.theme, self.manifest))


class RenderTests(ThemeFixture):
    def rgbs(self, colors):
        return [hex_rgb(colors[r]) for r in ROLES]

    def test_render_exact(self):
        w, h, px = decode_png(to.render_tpl(os.path.join(self.opts, "templates", "skin", "t.png.tpl"),
                                            self.rgbs(GRUVBOX)))
        self.assertEqual((w, h), (4, 4))
        lst, text, acc = hex_rgb(GRUVBOX["list"]), hex_rgb(GRUVBOX["text"]), hex_rgb(GRUVBOX["accent"])
        mix = lambda a, b, t: round(a + (b - a) * (t / 1000))
        self.assertEqual(px[0], (10, 20, 30, 255))
        self.assertEqual(px[1], acc + (200,))
        self.assertEqual(px[2], tuple(mix(lst[i], 255, 350) for i in range(3)) + (255,))
        self.assertEqual(px[3], tuple(mix(lst[i], 0, 500) for i in range(3)) + (128,))
        self.assertEqual(px[4], tuple(mix(text[i], (255, 0, 0)[i], 400) for i in range(3)) + (255,))
        self.assertEqual(px[5], px[0])

    def test_render_rgba_is_render_tpl_without_the_png(self):
        path = os.path.join(self.opts, "templates", "skin", "t.png.tpl")
        w, h, rgba = to.render_rgba(path, self.rgbs(NORD))
        self.assertEqual(decode_png(to.render_tpl(path, self.rgbs(NORD))),
                         (w, h, [tuple(rgba[i:i + 4]) for i in range(0, len(rgba), 4)]))
        wide = os.path.join(self.tmp, "w.tpl")
        write(wide, to.encode_tpl(20, 15, [(i % 256, i // 256, 7, 255) for i in range(300)]), True)
        w, h, rgba = to.render_rgba(wide, [])
        self.assertEqual(decode_png(to.render_tpl(wide, []))[2], [tuple(rgba[i:i + 4]) for i in range(0, len(rgba), 4)])

    def test_role_rgbs_per_slot(self):
        m = manifest_dict()
        m["colors"]["roles"].insert(1, {"name": "no id"})
        self.assertEqual(to._role_rgbs(m, {"text": "#010203", "list": "#0A0B0C"}),
                         [(1, 2, 3), (0, 0, 0), (10, 11, 12)] + [(0, 0, 0)] * 4)

    def test_mix_rounding_literal(self):
        # 100 + (255 - 100) * 0.35 = 154.25 -> 154
        entries = [(255, 1, 0, 1, 350, 0, 0, 0)]
        path = os.path.join(self.tmp, "m.tpl")
        write(path, tpl_bytes(1, 1, entries, [0]), True)
        _, _, px = decode_png(to.render_tpl(path, [(100, 100, 100)]))
        self.assertEqual(px[0], (154, 154, 154, 255))

    def test_mix_uses_builtin_round(self):
        # Half to even: 1 * 0.5 = 0.5 -> 0, 3 * 0.5 = 1.5 -> 2.
        entries = [(255, 1, 0, 2, 500, 0, 0, 0), (255, 1, 0, 1, 1, 0, 0, 0)]
        path = os.path.join(self.tmp, "m.tpl")
        write(path, tpl_bytes(2, 1, entries, [0, 1]), True)
        _, _, px = decode_png(to.render_tpl(path, [(1, 2, 3)]))
        self.assertEqual(px[0][:3], (0, 1, 2))
        self.assertEqual(px[1][:3], (round(1 + 254 * 0.001), round(2 + 253 * 0.001), round(3 + 252 * 0.001)))

    def test_shades_literal(self):
        # four kind-1 shades of one role, and a kind-2 shade of the fourth (toward black again)
        entries = [(255, 1, 0, 1, 350, 0, 0, 0), (255, 1, 0, 2, 400, 0, 0, 0), (255, 1, 0, 2, 450, 0, 0, 0),
                   (255, 1, 0, 2, 700, 0, 0, 0), (255, 2, 3, 2, 500, 0, 0, 0)]
        path = os.path.join(self.tmp, "m.tpl")
        write(path, tpl_bytes(5, 1, entries, [0, 1, 2, 3, 4]), True)
        expected = {
            "#504945": [(141, 137, 134), (48, 44, 41), (44, 40, 38), (24, 22, 21), (12, 11, 10)],
            "#3B4252": [(128, 132, 143), (35, 40, 49), (32, 36, 45), (18, 20, 25), (9, 10, 12)],
            "#3C3836": [(128, 126, 124), (36, 34, 32), (33, 31, 30), (18, 17, 16), (9, 8, 8)],
        }
        for bar, want in expected.items():
            _, _, px = decode_png(to.render_tpl(path, [hex_rgb(bar)]))
            self.assertEqual([p[:3] for p in px], want, bar)

    def test_kind2_two_step_rounding(self):
        bar = hex_rgb("#504945")
        entries = [(255, 1, 5, 2, 700, 0, 0, 0),     # 0 bar toward black (dark)
                   (90, 2, 0, 2, 500, 0, 0, 0),      # 1 entry 0 toward black again, own alpha
                   (255, 2, 0, 0, 0, 0, 0, 0)]       # 2 entry 0 itself
        path = os.path.join(self.tmp, "m.tpl")
        write(path, tpl_bytes(3, 1, entries, [0, 1, 2]), True)
        _, _, px = decode_png(to.render_tpl(path, [(0, 0, 0)] * 5 + [bar]))
        dark = tuple(round(c + (0 - c) * 0.7) for c in bar)
        self.assertEqual(px[0], dark + (255,))
        self.assertEqual(px[1], tuple(round(c + (0 - c) * 0.5) for c in dark) + (90,))
        self.assertEqual(px[2], dark + (255,))

    def test_kind2_needs_earlier_source(self):
        path = os.path.join(self.tmp, "m.tpl")
        for entries in ([(255, 2, 0, 2, 500, 0, 0, 0)],
                        [(255, 0, 0, 0, 0, 1, 2, 3), (255, 2, 2, 2, 500, 0, 0, 0), (255, 0, 0, 0, 0, 1, 2, 3)]):
            write(path, tpl_bytes(1, 1, entries, [0]), True)
            with self.assertRaises(ValueError):
                to.render_tpl(path, [(1, 2, 3)])

    def test_u16_index(self):
        _, _, px = decode_png(to.render_tpl(os.path.join(self.opts, "templates", "skin", "wide.png.tpl"),
                                            self.rgbs(GRUVBOX)))
        self.assertEqual(px, [(0, 0, 7, 255), (43, 1, 7, 255), (0, 1, 7, 255), (1, 0, 7, 255)])

    def test_bad_templates(self):
        p = os.path.join(self.tmp, "bad.tpl")
        write(p, b"NOPE" + bytes(20), True)
        with self.assertRaises(ValueError):
            to.render_tpl(p, self.rgbs(GRUVBOX))
        for entry in [(255, 7, 0, 0, 0, 0, 0, 0), (255, 1, 0, 9, 0, 0, 0, 0), (255, 1, 9, 0, 0, 0, 0, 0)]:
            write(p, tpl_bytes(1, 1, [entry], [0]), True)
            with self.assertRaises(ValueError):
                to.render_tpl(p, self.rgbs(GRUVBOX))

    def test_corrupt_templates_raise_value_error(self):
        p = os.path.join(self.tmp, "c.tpl")
        good = tpl_bytes(2, 2, [(255, 0, 0, 0, 0, 1, 2, 3)], [0, 0, 0, 0])
        cases = {
            "short header": b"PUT2\x01",
            "short entries": good[:20],
            "bad zlib": good[:22] + b"garbage",
            "wrong length": tpl_bytes(2, 2, [(255, 0, 0, 0, 0, 1, 2, 3)], [0, 0, 0]),
            "too many u8 entries": tpl_bytes(1, 1, [(255, 0, 0, 0, 0, 1, 2, 3)] * 257, [0]),
        }
        for name, blob in cases.items():
            write(p, blob, True)
            with self.assertRaises(ValueError, msg=name):
                to.render_tpl(p, self.rgbs(GRUVBOX))


class SwatchTests(ThemeFixture):
    def test_swatch_blocks_are_role_colors(self):
        colors = [GRUVBOX[r] for r in ROLES]
        w, h, px = decode_png(to.swatch_png(colors, 18, 3))
        self.assertEqual((w, h), (18, 3))
        for y in range(h):
            for x in range(w):
                self.assertEqual(px[y * w + x], hex_rgb(colors[x // 3]) + (255,), (x, y))
        self.assertEqual(decode_png(to.swatch_png(colors, 20, 2))[:2], (20, 2))  # blocks don't divide evenly

    def test_swatch_file_is_written_once_per_colors_and_size(self):
        colors = [GRUVBOX[r] for r in ROLES]
        d = os.path.join(self.tmp, "swatches")
        path = to.swatch_file(colors, 12, 2, d)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), to.swatch_png(colors, 12, 2))
        os.utime(path, (0, 0))
        self.assertEqual(to.swatch_file(colors, 12, 2, d), path)
        self.assertEqual(os.stat(path).st_mtime, 0)  # not written again
        self.assertNotEqual(to.swatch_file(colors, 12, 3, d), path)
        self.assertNotEqual(to.swatch_file(["#000000"] + colors[1:], 12, 2, d), path)


def import_with_stubs(name, stubs):
    """Module name imported fresh with each module in stubs a MagicMock, so menus load without SDL."""
    with mock.patch.dict(sys.modules, {s: mock.MagicMock() for s in stubs}):
        sys.modules.pop(name, None)
        return importlib.import_module(name)


class PaletteSwatchMenuTests(ThemeFixture):
    def setUp(self):
        super().setUp()
        self.menu_mod = import_with_stubs("menus.settings.theme.theme_options_colors_menu", [
            "display.display", "display.on_screen_keyboard", "menus.common.bottom_bar",
            "menus.common.rgb_picker", "menus.language.language",
            "menus.settings.list_of_options_selection_menu", "menus.settings.theme.theme_options_apply",
            "themes.theme", "utils.logger", "views.grid_or_list_entry", "views.view_creator"])
        self.menu_mod.Theme.get_list_game_select_img_width.return_value = 60
        self.menu = object.__new__(self.menu_mod.ThemeOptionsColorsMenu)
        self.menu.manifest = {"colors": {"roles": [{"id": r} for r in ROLES],
                                         "palettes": [{"name": "Gruvbox", "colors": GRUVBOX}]}}
        self.menu.roles = to.roles(self.menu.manifest)

    def test_swatch_is_role_strip_at_list_image_width(self):
        self.menu_mod.ThemeOptionsColorsMenu._SWATCH_DIR = os.path.join(self.tmp, "swatches")
        with open(self.menu._swatch("Gruvbox"), "rb") as fh:
            self.assertEqual(fh.read(), to.swatch_png([GRUVBOX[r] for r in ROLES], 60, 15))

    def test_unwritable_swatch_dir_shows_no_preview_and_isnt_retried(self):
        blocker = os.path.join(self.tmp, "not-a-dir")
        write(blocker, b"", True)
        self.menu_mod.ThemeOptionsColorsMenu._SWATCH_DIR = os.path.join(blocker, "swatches")
        with mock.patch.object(to, "swatch_file", wraps=to.swatch_file) as swatch_file:
            self.assertIsNone(self.menu._swatch("Gruvbox"))
            self.assertIsNone(self.menu._swatch("Gruvbox"))
        self.assertEqual(swatch_file.call_count, 1)
        self.assertEqual(self.menu_mod.PyUiLogger.get_logger().exception.call_count, 1)

    def test_image_area_narrower_than_roles_shows_no_preview(self):
        self.menu_mod.ThemeOptionsColorsMenu._SWATCH_DIR = os.path.join(self.tmp, "swatches")
        for width in (0, len(ROLES) - 1):
            self.menu_mod.Theme.get_list_game_select_img_width.return_value = width
            self.assertIsNone(self.menu._swatch("Gruvbox"))
        self.assertFalse(os.path.exists(self.menu_mod.ThemeOptionsColorsMenu._SWATCH_DIR))


class OptionListViewTypeTests(unittest.TestCase):
    def pick(self, **kwargs):
        mod = import_with_stubs("menus.settings.list_of_options_selection_menu",
                                ["views.grid_or_list_entry", "views.view_creator"])
        view = mod.ViewCreator.create_view.return_value
        view.get_selection.return_value.get_input.return_value = mod.ControllerInput.B
        self.assertIsNone(mod.ListOfOptionsSelectionMenu().get_selected_option_index(["a", "b"], "T", **kwargs))
        entries = [c.kwargs for c in mod.GridOrListEntry.call_args_list]
        return mod.ViewCreator.create_view.call_args.kwargs["view_type"], mod.ViewType, entries

    def test_text_only_without_image_func(self):
        view_type, ViewType, entries = self.pick()
        self.assertEqual(view_type, ViewType.TEXT_ONLY)
        self.assertEqual([e["image_path_searcher"] for e in entries], [None, None])

    def test_text_and_image_with_image_func(self):
        view_type, ViewType, entries = self.pick(image_func=lambda opt: "/img/" + opt)
        self.assertEqual(view_type, ViewType.TEXT_AND_IMAGE)
        self.assertEqual([e["image_path_searcher"](e["value"]) for e in entries], ["/img/a", "/img/b"])


class SetKeyPathTests(unittest.TestCase):
    def test_selector_and_plain(self):
        d = {"a": {"b": 1}, "w": [{"type": "clock", "c": 1}, {"type": "date", "c": 2}]}
        self.assertTrue(to.set_key_path(d, "w[type=date].c", 9))
        self.assertEqual(d["w"][1]["c"], 9)
        self.assertEqual(d["w"][0]["c"], 1)
        self.assertTrue(to.set_key_path(d, "a.b", 5))
        self.assertEqual(d["a"]["b"], 5)

    def test_selector_applies_to_every_match(self):
        d = {"w": [{"type": "clock", "c": 1}, "str", {"type": "date"}, {"type": "clock"}, {"type": 1}]}
        self.assertTrue(to.set_key_path(d, "w[type=clock].c", 9))
        self.assertEqual(d["w"], [{"type": "clock", "c": 9}, "str", {"type": "date"},
                                  {"type": "clock", "c": 9}, {"type": 1}])

    def test_numeric_field_does_not_match_string(self):
        d = {"w": [{"type": 1, "c": 0}]}
        self.assertFalse(to.set_key_path(d, "w[type=1].c", 9))
        self.assertEqual(d["w"][0]["c"], 0)

    def test_last_key_created_missing_parent_skipped(self):
        d = {"a": {}, "w": [{"type": "clock"}, {"type": "clock", "x": {}}]}
        self.assertTrue(to.set_key_path(d, "a.new", 1))
        self.assertEqual(d["a"], {"new": 1})
        self.assertTrue(to.set_key_path(d, "w[type=clock].x.y", 2))
        self.assertEqual(d["w"], [{"type": "clock"}, {"type": "clock", "x": {"y": 2}}])
        self.assertFalse(to.set_key_path(d, "nope.y", 3))
        self.assertNotIn("nope", d)

    def test_missing_creates_nothing(self):
        d = {"a": {"b": 1}, "w": [{"type": "clock"}], "s": "str"}
        before = json.dumps(d)
        for path in ("x.y", "w[type=nope].c", "q[type=clock].c", "s.c", "a.b.c", "w.c", "w[type=clock]"):
            self.assertFalse(to.set_key_path(d, path, "v"), path)
        self.assertEqual(json.dumps(d), before)


class ApplyTests(ThemeFixture):
    def test_needs_apply_transitions(self):
        self.assertFalse(to.needs_apply(self.theme))
        self.select(variant="consoles", palette="Gruvbox", colors=GRUVBOX)
        self.assertFalse(to.needs_apply(self.theme))
        self.select()
        self.assertTrue(to.needs_apply(self.theme, self.manifest))
        to.apply(self.theme)
        self.assertFalse(to.needs_apply(self.theme))

    def test_missing_applied_counts_as_differ(self):
        self.select(variant="consoles", palette="Gruvbox", colors=GRUVBOX)
        os.remove(os.path.join(self.opts, "applied.json"))
        self.assertTrue(to.needs_apply(self.theme))

    def test_apply_end_to_end(self):
        self.select()
        calls = []
        count = to.apply(self.theme, progress=lambda d, t: calls.append((d, t)))
        with open(os.path.join(self.theme, "icons", "a.png"), "rb") as fh:
            self.assertEqual(fh.read(), b"CONTROLLERS")
        with open(os.path.join(self.theme, "skin", "t.png"), "rb") as fh:
            _, _, px = decode_png(fh.read())
        self.assertEqual(px[1], hex_rgb(NORD["accent"]) + (200,))
        self.assertTrue(os.path.isfile(os.path.join(self.theme, "skin", "wide.png")))
        c = self.read("config.json")
        self.assertEqual(c["title"]["color"], NORD["text"].upper())
        self.assertEqual(c["list"]["color"], NORD["list"].upper())
        self.assertEqual(c["list"]["selectedcolor"], "#123456")
        self.assertEqual(c["title"]["size"], 3)
        self.assertEqual(c["other"], 5)
        self.assertEqual(c["screensaver"]["widgets"][0]["color"], NORD["selected"].upper())
        self.assertEqual(c["screensaver"]["widgets"][0]["x"], 1)
        self.assertEqual(c["screensaver"]["widgets"][1]["color"], "#222222")
        self.assertNotIn("grid", c)
        self.assertNotIn("grid", self.read("config_640x480.json"))
        self.assertEqual(self.read("config_640x480.json")["list"]["color"], NORD["list"].upper())
        igm = self.read("igm.json")
        self.assertEqual(igm["colors"], {"sel": NORD["accent"].upper() + "FF", "keep": "#FFFFFF"})
        applied = self.read("options/applied.json")
        self.assertEqual(applied, to.read_selected(self.theme, self.manifest))
        self.assertEqual(applied["variant"], "controllers")
        # 1 variant file + 2 templates + 1 config unit
        self.assertEqual(calls, [(1, 4), (2, 4), (3, 4), (4, 4)])
        self.assertEqual(count, 1 + 2 + 3)
        leftovers = [f for _, _, fs in os.walk(self.theme) for f in fs if f.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_unchanged_config_not_rewritten(self):
        self.select()
        to.apply(self.theme)
        self.select(variant="consoles")
        self.select()
        with mock.patch.object(to, "_write_atomic", wraps=to._write_atomic) as w:
            os.remove(os.path.join(self.opts, "applied.json"))
            to.apply(self.theme)
        targets = [os.path.basename(c.args[0]) for c in w.call_args_list]
        self.assertNotIn("config.json", targets)
        self.assertNotIn("igm.json", targets)

    def test_igm_key_needs_known_role(self):
        self.manifest["colors"]["igmKeys"] = {"colors.sel": "accent", "colors.keep": {"role": "nope"}}
        write(os.path.join(self.opts, "manifest.json"), self.manifest)
        self.select()
        to.apply(self.theme)
        self.assertEqual(self.read("igm.json")["colors"], {"sel": "#00000080", "keep": "#FFFFFF"})

    def test_igm_key_needs_two_hex_digit_suffix(self):
        self.manifest["colors"]["igmKeys"] = {"colors.sel": {"role": "accent"},
                                              "colors.keep": {"role": "accent", "suffix": "F"},
                                              "colors.x": {"role": "accent", "suffix": "GG"},
                                              "colors.y": {"role": "accent", "suffix": 255},
                                              "colors.ok": {"role": "accent", "suffix": "80"}}
        write(os.path.join(self.opts, "manifest.json"), self.manifest)
        self.select()
        to.apply(self.theme)
        self.assertEqual(self.read("igm.json")["colors"],
                         {"sel": "#00000080", "keep": "#FFFFFF", "ok": NORD["accent"].upper() + "80"})

    def test_resized_delete_error_does_not_abort(self):
        self.resized_fixture()
        self.select()
        real = shutil.rmtree

        def locked(path, *a, **kw):
            if path.endswith("skin_800x600"):
                raise PermissionError("read-only")
            return real(path, *a, **kw)
        with mock.patch.object(shutil, "rmtree", side_effect=locked):
            count = to.apply(self.theme)
        self.assertTrue(os.path.isdir(os.path.join(self.theme, "skin_800x600")))
        self.assertFalse(os.path.exists(os.path.join(self.theme, "icons_800x600")))
        self.assertTrue(os.path.exists(os.path.join(self.theme, "config_800x600.json")))
        self.assertEqual(count, 1 + 3 + 5 + 1)
        self.assertFalse(to.needs_apply(self.theme))

    def resized_fixture(self):
        for rel in ("config_800x600.json", "config_1024x768.json"):
            write(os.path.join(self.theme, rel), {"title": {"color": "#000000"}, "userKey": 7})
        for rel in ("skin_800x600", "icons_800x600", "skin_640_480", "bg_800x600", "skin_1024x768",
                    "icons_720x720"):
            write(os.path.join(self.theme, rel, "a.png"), b"OLD", True)
        write(os.path.join(self.opts, "templates", "skin_1024x768", "x.png.tpl"),
              tpl_bytes(1, 1, [(255, 0, 0, 0, 0, 1, 2, 3)], [0]), True)
        write(os.path.join(self.opts, "variants", "consoles", "icons_720x720", "a.png"), b"V", True)

    def assert_resized_cleaned(self, config_deleted=False):
        gone = ["skin_800x600", "icons_800x600"]
        kept = ["skin_640_480", "bg_800x600", "config_1024x768.json", "skin_1024x768", "icons_720x720",
                "config_640x480.json", "config.json", "skin"]
        (gone if config_deleted else kept).append("config_800x600.json")
        for rel in gone:
            self.assertFalse(os.path.lexists(os.path.join(self.theme, rel)), rel)
        for rel in kept:
            self.assertTrue(os.path.exists(os.path.join(self.theme, rel)), rel)

    def test_resized_copies_deleted(self):
        self.resized_fixture()
        self.select()
        count = to.apply(self.theme)
        self.assert_resized_cleaned()
        # 1 variant + 3 templates + 5 patched JSON files + 2 deleted folders
        self.assertEqual(count, 1 + 3 + 5 + 2)

    def test_resized_copies_deleted_on_palette_only_apply(self):
        self.resized_fixture()
        self.select(variant="consoles")
        to.apply(self.theme)
        self.assert_resized_cleaned()
        cfg = self.read("config_800x600.json")
        self.assertEqual(cfg["userKey"], 7)
        self.assertEqual(cfg["title"]["color"], NORD["text"].upper())

    def test_resized_config_deleted_when_variant_ships_config(self):
        self.resized_fixture()
        write(os.path.join(self.opts, "variants", "controllers", "config.json"), {"title": {"color": "#000000"}})
        self.select()
        to.apply(self.theme)
        self.assert_resized_cleaned(config_deleted=True)

    def test_shipped_sizes(self):
        self.resized_fixture()
        write(os.path.join(self.opts, "variants", "controllers", "config_1280x720.json"), {})
        # templates/icons_* doesn't count; only templates/skin_* does
        os.makedirs(os.path.join(self.opts, "templates", "icons_320x240"))
        self.assertEqual(to.shipped_sizes(self.theme), {"640x480", "1024x768", "720x720", "1280x720"})
        self.assertEqual(to.shipped_sizes(os.path.join(self.tmp, "missing")), set())

    def test_resized_symlink_unlinked_not_followed(self):
        outside = os.path.join(self.tmp, "outside")
        write(os.path.join(outside, "keep.png"), b"K", True)
        os.symlink(outside, os.path.join(self.theme, "skin_800x600"))
        self.select()
        to.apply(self.theme)
        self.assertFalse(os.path.lexists(os.path.join(self.theme, "skin_800x600")))
        self.assertTrue(os.path.isfile(os.path.join(outside, "keep.png")))

    def test_palette_only_change_skips_variant_files(self):
        self.select(variant="consoles")
        with mock.patch.object(to, "_copy_atomic") as copy:
            to.apply(self.theme)
        copy.assert_not_called()
        self.assertEqual(self.read("options/applied.json")["palette"], "Nord")
        self.assertTrue(os.path.isfile(os.path.join(self.theme, "skin", "t.png")))
        self.assertEqual(self.read("config.json")["title"]["color"], NORD["text"].upper())

    def test_variant_only_change_skips_templates(self):
        self.select(palette="Gruvbox", colors=GRUVBOX)
        with mock.patch.object(to, "render_tpl") as render:
            to.apply(self.theme)
        render.assert_not_called()
        with open(os.path.join(self.theme, "icons", "a.png"), "rb") as fh:
            self.assertEqual(fh.read(), b"CONTROLLERS")
        self.assertFalse(to.needs_apply(self.theme))

    def test_template_wins_over_variant_file_on_variant_only_change(self):
        write(os.path.join(self.opts, "variants", "controllers", "skin", "t.png"), b"VARIANT", True)
        self.select(palette="Gruvbox", colors=GRUVBOX)
        with mock.patch.object(to, "render_tpl", wraps=to.render_tpl) as render:
            to.apply(self.theme)
        self.assertEqual([c.args[0] for c in render.call_args_list],
                         [os.path.join(self.opts, "templates", "skin", "t.png.tpl")])
        with open(os.path.join(self.theme, "skin", "t.png"), "rb") as fh:
            w, h, _px = decode_png(fh.read())
        self.assertEqual((w, h), (4, 4))

    def test_template_output_match_ignores_case(self):
        write(os.path.join(self.opts, "variants", "controllers", "skin", "T.PNG"), b"VARIANT", True)
        self.select(palette="Gruvbox", colors=GRUVBOX)
        with mock.patch.object(to, "render_tpl", wraps=to.render_tpl) as render:
            to.apply(self.theme)
        self.assertEqual([c.args[0] for c in render.call_args_list],
                         [os.path.join(self.opts, "templates", "skin", "t.png.tpl")])

    def test_undecodable_template_leaves_variant_file(self):
        write(os.path.join(self.opts, "variants", "controllers", "skin", "bad.png"), b"VARIANT", True)
        write(os.path.join(self.opts, "templates", "skin", "bad.png.tpl"), b"PUT2junk", True)
        self.select(palette="Gruvbox", colors=GRUVBOX)
        to.apply(self.theme)
        with open(os.path.join(self.theme, "skin", "bad.png"), "rb") as fh:
            self.assertEqual(fh.read(), b"VARIANT")

    def test_template_wins_over_variant_file_when_colors_change(self):
        write(os.path.join(self.opts, "variants", "controllers", "skin", "t.png"), b"VARIANT", True)
        self.select()
        to.apply(self.theme)
        with open(os.path.join(self.theme, "skin", "t.png"), "rb") as fh:
            self.assertEqual(decode_png(fh.read())[:2], (4, 4))

    def test_sync_once_before_applied(self):
        self.select()
        to.apply(self.theme)
        self.sync.assert_called_once_with()

    def test_first_apply_without_applied_does_everything(self):
        os.remove(os.path.join(self.opts, "applied.json"))
        self.select(variant="consoles", palette="Gruvbox", colors=GRUVBOX)
        count = to.apply(self.theme)
        self.assertEqual(count, 1 + 2 + 3)
        self.assertTrue(os.path.isfile(os.path.join(self.theme, "skin", "t.png")))
        self.assertFalse(to.needs_apply(self.theme))

    def test_corrupt_template_is_skipped(self):
        write(os.path.join(self.opts, "templates", "skin", "bad.png.tpl"), b"PUT2junk", True)
        self.select()
        to.apply(self.theme)
        self.assertTrue(os.path.isfile(os.path.join(self.theme, "skin", "t.png")))
        self.assertTrue(os.path.isfile(os.path.join(self.theme, "skin", "wide.png")))
        self.assertFalse(os.path.exists(os.path.join(self.theme, "skin", "bad.png")))
        self.assertFalse(to.needs_apply(self.theme))

    def test_unreadable_template_is_skipped(self):
        real = to.render_tpl

        def flaky(path, rgbs):
            if path.endswith("wide.png.tpl"):
                raise OSError("io")
            return real(path, rgbs)
        self.select()
        with mock.patch.object(to, "render_tpl", side_effect=flaky):
            to.apply(self.theme)
        self.assertTrue(os.path.isfile(os.path.join(self.theme, "skin", "t.png")))
        self.assertFalse(os.path.exists(os.path.join(self.theme, "skin", "wide.png")))
        self.assertFalse(to.needs_apply(self.theme))

    def test_interrupt_then_reselect_original_repairs(self):
        self.select()
        with mock.patch.object(to, "render_tpl", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                to.apply(self.theme)
        self.assertFalse(os.path.exists(os.path.join(self.opts, "applied.json")))
        self.assertTrue(to.needs_apply(self.theme))
        self.select(variant="consoles", palette="Gruvbox", colors=GRUVBOX)
        self.assertTrue(to.needs_apply(self.theme))
        to.apply(self.theme)
        with open(os.path.join(self.theme, "icons", "a.png"), "rb") as fh:
            self.assertEqual(fh.read(), b"CONSOLES")
        self.assertTrue(os.path.isfile(os.path.join(self.theme, "skin", "t.png")))
        self.assertFalse(to.needs_apply(self.theme))

    def test_interrupted_apply_reruns(self):
        self.select()
        with mock.patch.object(to, "render_tpl", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                to.apply(self.theme)
        self.assertFalse(os.path.exists(os.path.join(self.opts, "applied.json")))
        self.assertTrue(to.needs_apply(self.theme))
        to.apply(self.theme)
        self.assertFalse(to.needs_apply(self.theme))

    def test_path_traversal_skipped(self):
        self.assertIsNone(to._safe_dest(self.theme, "../evil.png"))
        self.assertIsNone(to._safe_dest(self.theme, "a/../../evil.png"))
        self.assertIsNone(to._safe_dest(self.theme, os.path.abspath(os.path.join(self.tmp, "evil.png"))))
        self.assertIsNone(to._safe_dest(self.theme, ""))
        for rel in ("options/manifest.json", "options/applied.json", "options/selected.json", "options"):
            self.assertIsNone(to._safe_dest(self.theme, rel))
        self.assertIsNotNone(to._safe_dest(self.theme, "options2/x.png"))
        self.assertEqual(to._safe_dest(self.theme, "icons/../skin/a.png"), os.path.join(self.theme, "skin", "a.png"))
        # a variant file name that resolves outside through a symlinked dir is skipped
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.theme, "linked"))
        write(os.path.join(self.opts, "variants", "controllers", "linked", "x.png"), b"X", True)
        self.select()
        to.apply(self.theme)
        self.assertEqual(os.listdir(outside), [])


class MalformedManifestTests(ThemeFixture):
    """Fields of the wrong type are treated as absent, never raised on."""

    def use(self, mutate):
        data = manifest_dict()
        mutate(data)
        write(os.path.join(self.opts, "manifest.json"), data)
        self.manifest = to.load_manifest(self.theme)
        self.assertIsNotNone(self.manifest)

    def run_engine(self):
        sel = to.normalize(self.manifest, {"variant": 3, "palette": ["Nord"], "colors": {"text": 5}})
        to.write_selected(self.theme, self.manifest, sel)
        to.needs_apply(self.theme, self.manifest)
        to.apply(self.theme)
        self.assertFalse(to.needs_apply(self.theme))
        return sel

    def test_colors_not_a_dict(self):
        for bad in (["x"], "x", 5):
            with self.subTest(bad=bad):
                self.use(lambda d: d.__setitem__("colors", bad))
                self.assertEqual(to.roles(self.manifest), [])
                self.assertEqual(to.palette_names(self.manifest), [])
                self.assertEqual(self.run_engine()["colors"], {})

    def test_lists_not_lists(self):
        for bad in (5, "abc", {"id": "text"}, None):
            with self.subTest(bad=bad):
                def mutate(d):
                    d["colors"]["roles"] = bad
                    d["colors"]["palettes"] = bad
                    d["variants"]["list"] = bad
                self.use(mutate)
                self.assertEqual(to.roles(self.manifest), [])
                self.assertEqual(to.variants(self.manifest), [])
                self.assertEqual(to.palette_names(self.manifest), [])
                self.assertIsNone(to.palette_colors(self.manifest, "Nord"))
                self.assertIsNone(to.closest_palette(self.manifest, NORD))
                self.run_engine()

    def test_non_string_ids_and_names_skipped(self):
        def mutate(d):
            d["variants"] = {"default": 3, "list": [{"id": 3}, {"id": "consoles", "name": 7}, "x"]}
            d["colors"]["roles"] = [{"id": 1}, {"id": ["text"]}, {"id": "text", "name": None}, 4]
            d["colors"]["palettes"] = [{"name": 2, "colors": NORD}, {"name": "Bad", "colors": 5},
                                       {"name": "Nord", "colors": NORD}]
            d["colors"]["defaultPalette"] = ["Nord"]
        self.use(mutate)
        self.assertEqual(to.variants(self.manifest), [{"id": "consoles", "name": 7}])
        self.assertEqual([r["id"] for r in to.roles(self.manifest)], ["text"])
        self.assertEqual(to.palette_names(self.manifest), ["Nord"])
        self.assertEqual(to.display_name(to.variants(self.manifest)[0]), "consoles")
        self.assertEqual(to.display_name(to.roles(self.manifest)[0]), "text")
        self.assertEqual(to.default_selection(self.manifest), {"variant": None, "palette": None, "colors": {}})
        self.run_engine()

    def test_bad_key_specs_skipped(self):
        def mutate(d):
            d["colors"]["configKeys"] = {"title.color": ["text"], "list.color": "list"}
            d["colors"]["igmKeys"] = {"colors.sel": {"role": ["accent"], "suffix": "FF"}}
        self.use(mutate)
        self.select()
        to.apply(self.theme)
        self.assertEqual(self.read("config.json")["title"]["color"], "#000000")
        self.assertEqual(self.read("config.json")["list"]["color"], NORD["list"].upper())
        self.assertEqual(self.read("igm.json")["colors"]["sel"], "#00000080")

    def test_bad_role_keeps_its_template_slot(self):
        def mutate(d):
            d["colors"]["roles"] = [{"name": "x"}, {"id": "accent"}]
            d["colors"]["configKeys"] = {}
        self.use(mutate)
        write(os.path.join(self.opts, "templates", "skin", "slot.png.tpl"),
              tpl_bytes(1, 1, [(255, 1, 1, 0, 0, 0, 0, 0)], [0]), True)
        self.select(colors={"accent": "#12AB34"})
        to.apply(self.theme)
        with open(os.path.join(self.theme, "skin", "slot.png"), "rb") as fh:
            self.assertEqual(decode_png(fh.read())[2], [(0x12, 0xAB, 0x34, 255)])

    def test_display_name(self):
        self.assertEqual(to.display_name({"id": "a", "name": "A"}), "A")
        self.assertEqual(to.display_name({"id": "a", "name": ""}), "a")
        self.assertEqual(to.display_name({"id": "a"}), "a")


class ImageRescaleTests(unittest.TestCase):
    """PyUI remakes the resized image folders apply deleted, keeping config_WxH.json."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.theme = os.path.join(self.tmp, "Example")
        write(os.path.join(self.theme, "options", "manifest.json"), manifest_dict())
        write(os.path.join(self.theme, "skin", "a.png"), b"A", True)
        write(os.path.join(self.theme, "icons", "b.png"), b"B", True)
        write(os.path.join(self.theme, "config.json"), {"title": {"color": "#000000"}})
        self.cfg = os.path.join(self.theme, "config_800x600.json")
        write(self.cfg, {"title": {"color": "#000000"}, "userKey": 7})

    def test_scale_theme_images_only_keeps_config(self):
        from themes.default_theme_patcher import DefaultThemePatcher

        def resize(src, dest, w, h, preserve_aspect_ratio=True):
            shutil.copyfile(src, dest)
        fake_display = mock.MagicMock()
        with mock.patch.dict(sys.modules, {"display.display": mock.MagicMock(Display=fake_display)}), \
                mock.patch("themes.default_theme_patcher.PyUiLogger"), \
                mock.patch("themes.default_theme_patcher.Device") as dev:
            utils = dev.get_device.return_value.get_image_utils.return_value
            utils.get_image_dimensions.return_value = (640, 480)
            utils.resize_image.side_effect = resize
            DefaultThemePatcher.scale_theme(self.theme, 640, 480, 800, 600, images_only=True)
        self.assertTrue(os.path.isfile(os.path.join(self.theme, "skin_800x600", "a.png")))
        self.assertTrue(os.path.isfile(os.path.join(self.theme, "icons_800x600", "b.png")))
        with open(self.cfg) as fh:
            self.assertEqual(json.load(fh)["userKey"], 7)

    def convert(self, makes_folders=True, apply_options=None, apply=None):
        from themes.theme import Theme

        def patch(path, w, h, images_only=False):
            if makes_folders:
                for base in ("skin", "icons"):
                    os.makedirs(os.path.join(path, "%s_%dx%d" % (base, w, h)), exist_ok=True)
            return True
        apply = apply or mock.MagicMock(return_value=False)
        stub = mock.MagicMock()
        stub.ThemeOptionsApply.apply_with_progress = apply
        kwargs = {} if apply_options is None else {"apply_options": apply_options}
        with mock.patch("themes.theme.ThemePatcher.patch_theme", side_effect=patch) as pt, \
                mock.patch("themes.theme.Device") as dev, \
                mock.patch("themes.theme.PyUiLogger") as logger, \
                mock.patch.dict(sys.modules, {"menus.settings.theme.theme_options_apply": stub}):
            Theme.convert_theme_if_needed(self.theme, 800, 600, **kwargs)
        self.logger = logger
        self.apply = apply
        return pt, dev.get_device.return_value.exit_pyui

    def test_convert_applies_options_then_restarts(self):
        pt, exit_pyui = self.convert(apply_options=True, apply=mock.MagicMock(return_value=True))
        self.apply.assert_called_once_with(self.theme)
        exit_pyui.assert_called_once_with()
        pt.assert_not_called()

    def test_convert_continues_when_options_not_applied(self):
        pt, exit_pyui = self.convert(apply_options=True)
        self.apply.assert_called_once_with(self.theme)
        pt.assert_called_once_with(self.theme, 800, 600, images_only=True)

    def test_convert_does_not_apply_options_by_default(self):
        self.convert()
        self.apply.assert_not_called()

    def test_convert_does_not_apply_options_without_manifest(self):
        os.remove(os.path.join(self.theme, "options", "manifest.json"))
        self.convert(apply_options=True)
        self.apply.assert_not_called()

    def test_convert_logs_and_continues_when_apply_raises(self):
        pt, exit_pyui = self.convert(apply_options=True, apply=mock.MagicMock(side_effect=RuntimeError("x")))
        self.logger.get_logger.return_value.exception.assert_called_once()
        pt.assert_called_once_with(self.theme, 800, 600, images_only=True)

    def test_convert_rescales_missing_images_only(self):
        pt, exit_pyui = self.convert()
        pt.assert_called_once_with(self.theme, 800, 600, images_only=True)
        exit_pyui.assert_called_once_with()

    def test_convert_rescales_when_only_icons_missing(self):
        os.makedirs(os.path.join(self.theme, "skin_800x600"))
        pt, exit_pyui = self.convert()
        pt.assert_called_once_with(self.theme, 800, 600, images_only=True)
        exit_pyui.assert_called_once_with()

    def test_convert_no_restart_when_nothing_was_made(self):
        # e.g. skin/background is already the target width: the patcher scales nothing
        pt, exit_pyui = self.convert(makes_folders=False)
        pt.assert_called_once_with(self.theme, 800, 600, images_only=True)
        exit_pyui.assert_not_called()

    def test_convert_skips_when_not_needed(self):
        cases = {
            "folders exist": lambda: [os.makedirs(os.path.join(self.theme, d))
                                      for d in ("skin_800x600", "icons_800x600")],
            "no manifest": lambda: os.remove(os.path.join(self.theme, "options", "manifest.json")),
            "shipped": lambda: os.makedirs(os.path.join(self.theme, "options", "templates", "skin_800x600")),
            "no skin": lambda: shutil.rmtree(os.path.join(self.theme, "skin")),
        }
        for name, prep in cases.items():
            with self.subTest(name):
                self.setUp()
                prep()
                pt, exit_pyui = self.convert()
                pt.assert_not_called()
                exit_pyui.assert_not_called()


if __name__ == "__main__":
    unittest.main()
