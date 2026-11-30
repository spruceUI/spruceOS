import concurrent.futures.process
import contextlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL_DIR = os.path.dirname(HERE)
TOOL = os.path.join(TOOL_DIR, "theme_template_tool.py")
for _p in (HERE, TOOL_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from test_theme_options import GRUVBOX, NORD, decode_png, hex_rgb, write  # noqa: E402 (puts main-ui on sys.path)
from test_theme_options import manifest_dict as shared_manifest  # noqa: E402

from themes.theme_options import ThemeOptions as to  # noqa: E402
import theme_template_tool as tool  # noqa: E402

ROLES = ["text", "list", "selected", "accent", "dim", "bar"]


def manifest_dict():
    """A copy safe to change: the shared one holds the GRUVBOX and NORD dicts themselves."""
    return json.loads(json.dumps(shared_manifest()))


def rgbs(palette):
    return [hex_rgb(palette[r]) for r in ROLES]


def mix(rgb, target, t):
    return to._resolve_entries([(255, 1, 0, target, t, 0, 0, 0)], [rgb])[0][:3]


def _filter_row(kind, line, prev, bpp):
    out = bytearray()
    for i, x in enumerate(line):
        a = line[i - bpp] if i >= bpp else 0
        b = prev[i]
        c = prev[i - bpp] if i >= bpp else 0
        if kind == 0:
            pred = 0
        elif kind == 1:
            pred = a
        elif kind == 2:
            pred = b
        elif kind == 3:
            pred = (a + b) // 2
        else:
            p = a + b - c
            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
            pred = a if pa <= pb and pa <= pc else b if pb <= pc else c
        out.append((x - pred) & 255)
    return bytes([kind]) + bytes(out)


def png_bytes(w, h, ctype, data, filters=(0,), plte=None, trns=None, depth=8, interlace=0):
    """A PNG of raw sample bytes, row y filtered with filters[y % len(filters)]."""
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    stride = w * bpp
    raw, prev = b"", bytes(stride)
    for y in range(h):
        line = data[y * stride:(y + 1) * stride]
        raw += _filter_row(filters[y % len(filters)], line, prev, bpp)
        prev = line
    out = b"\x89PNG\r\n\x1a\n" + to._png_chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, interlace))
    if plte is not None:
        out += to._png_chunk(b"PLTE", plte)
    if trns is not None:
        out += to._png_chunk(b"tRNS", trns)
    idat = zlib.compress(raw)
    # split IDAT in two, as encoders may
    return out + to._png_chunk(b"IDAT", idat[:5]) + to._png_chunk(b"IDAT", idat[5:]) + to._png_chunk(b"IEND", b"")


def rgba_png(w, h, pixels, filters=(0,)):
    return png_bytes(w, h, 6, b"".join(bytes(p) for p in pixels), filters)


class EncodeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def render(self, data, palette):
        path = os.path.join(self.tmp, "t.tpl")
        write(path, data, True)
        return decode_png(to.render_tpl(path, rgbs(palette)))

    def test_round_trip(self):
        pixels = [(10, 20, 30, 255), to.RoleMix(200, 3, 0, 0), to.RoleMix(255, 5, 1, 350),
                  to.RoleMix(128, 5, 2, 700), (10, 20, 30, 255), (0, 0, 0, 0)]
        data = to.encode_tpl(3, 2, pixels)
        self.assertEqual(struct.unpack_from("<HHHH", data, 4), (3, 2, 5, 0))  # deduped, 1-byte index
        for palette in (GRUVBOX, NORD):
            bar = hex_rgb(palette["bar"])
            expected = [(10, 20, 30, 255), hex_rgb(palette["accent"]) + (200,), mix(bar, 1, 350) + (255,),
                        mix(bar, 2, 700) + (128,), (10, 20, 30, 255), (0, 0, 0, 0)]
            self.assertEqual(self.render(data, palette), (3, 2, expected))

    def test_fixed_and_role_pixels_with_equal_numbers_stay_apart(self):
        data = to.encode_tpl(2, 1, [(255, 0, 0, 0), to.RoleMix(255, 0, 0, 0)])
        self.assertEqual(struct.unpack_from("<H", data, 8)[0], 2)
        self.assertEqual(self.render(data, GRUVBOX)[2], [(255, 0, 0, 0), hex_rgb(GRUVBOX["text"]) + (255,)])

    def test_more_than_256_entries_use_a_2_byte_index(self):
        pixels = [(i % 256, i // 256, 7, 255) for i in range(299)] + [to.RoleMix(255, 1, 0, 0)]
        data = to.encode_tpl(20, 15, pixels)
        self.assertEqual(struct.unpack_from("<HHHH", data, 4), (20, 15, 300, 1))
        expected = pixels[:-1] + [hex_rgb(NORD["list"]) + (255,)]
        self.assertEqual(self.render(data, NORD), (20, 15, expected))

    def test_wrong_pixel_count(self):
        with self.assertRaises(ValueError):
            to.encode_tpl(2, 2, [(0, 0, 0, 0)])


class ReadPngTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def read(self, data):
        path = os.path.join(self.tmp, "x.png")
        write(path, data, True)
        w, h, rgba = tool.read_png(path)
        return w, h, [tuple(rgba[i:i + 4]) for i in range(0, len(rgba), 4)]

    def test_rgba_every_filter(self):
        pixels = [((x * 37 + y * 11) % 256, (x * y * 7) % 256, (255 - x * 13) % 256, (y * 50 + x) % 256)
                  for y in range(5) for x in range(9)]
        for f in range(5):
            with self.subTest(filter=f):
                self.assertEqual(self.read(rgba_png(9, 5, pixels, (f,))), (9, 5, pixels))
        self.assertEqual(self.read(rgba_png(9, 5, pixels, (0, 1, 2, 3, 4))), (9, 5, pixels))

    def test_rgb(self):
        rgb = [((x * 40) % 256, y * 60, 200) for y in range(4) for x in range(7)]
        data = png_bytes(7, 4, 2, b"".join(bytes(p) for p in rgb), (4, 1, 3, 2))
        self.assertEqual(self.read(data), (7, 4, [p + (255,) for p in rgb]))
        keyed = png_bytes(7, 4, 2, b"".join(bytes(p) for p in rgb), trns=struct.pack(">HHH", 40, 0, 200))
        self.assertEqual(self.read(keyed)[2][:2], [(0, 0, 200, 255), (40, 0, 200, 0)])

    def test_grey_and_grey_alpha(self):
        self.assertEqual(self.read(png_bytes(3, 1, 0, bytes([0, 128, 255]), (1,))),
                         (3, 1, [(0, 0, 0, 255), (128, 128, 128, 255), (255, 255, 255, 255)]))
        self.assertEqual(self.read(png_bytes(3, 1, 0, bytes([0, 128, 255]), trns=struct.pack(">H", 128)))[2][1],
                         (128, 128, 128, 0))
        self.assertEqual(self.read(png_bytes(2, 2, 4, bytes([10, 20, 30, 40, 50, 60, 70, 80]), (3, 4))),
                         (2, 2, [(10, 10, 10, 20), (30, 30, 30, 40), (50, 50, 50, 60), (70, 70, 70, 80)]))

    def test_palette_with_trns(self):
        plte = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255])
        data = png_bytes(4, 1, 3, bytes([0, 1, 2, 1]), (2,), plte=plte, trns=bytes([0, 128]))
        self.assertEqual(self.read(data), (4, 1, [(255, 0, 0, 0), (0, 255, 0, 128), (0, 0, 255, 255), (0, 255, 0, 128)]))

    def test_palette_without_plte_or_with_an_index_past_it(self):
        for name, plte in {"no PLTE": None, "index past PLTE": bytes([255, 0, 0])}.items():
            with self.subTest(name):
                with self.assertRaisesRegex(tool.ToolError, "palette"):
                    self.read(png_bytes(2, 1, 3, bytes([0, 1]), plte=plte))

    def test_truncated_header_and_unreadable_file(self):
        data = (b"\x89PNG\r\n\x1a\n" + to._png_chunk(b"IHDR", b"\x00\x00\x00\x01")
                + to._png_chunk(b"IEND", b""))
        with self.assertRaisesRegex(tool.ToolError, "corrupt PNG header"):
            self.read(data)
        with self.assertRaisesRegex(tool.ToolError, "can't read it"):
            tool.read_png(os.path.join(self.tmp, "missing.png"))

    def test_unsupported_formats_say_how_to_fix(self):
        cases = {"16-bit": png_bytes(1, 1, 6, bytes(8), depth=16),
                 "interlaced": png_bytes(1, 1, 6, bytes(4), interlace=1),
                 "4-bit palette": png_bytes(1, 1, 3, bytes(1), plte=bytes(3), depth=4)}
        for name, data in cases.items():
            with self.subTest(name):
                with self.assertRaisesRegex(tool.ToolError, "8-bit RGBA"):
                    self.read(data)


BAR = hex_rgb(GRUVBOX["bar"])
TEXT = hex_rgb(GRUVBOX["text"])


class ThemeModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.theme = os.path.join(self.tmp, "T")
        self.opts = os.path.join(self.theme, "options")
        write(os.path.join(self.opts, "manifest.json"), manifest_dict())
        self.pixels = [TEXT + (255,), TEXT + (128,), TEXT + (0,), mix(BAR, 1, 350) + (255,),
                       (1, 2, 3, 255), BAR + (255,)]
        write(os.path.join(self.theme, "skin", "a.png"), rgba_png(3, 2, self.pixels, (0, 4)), True)
        write(os.path.join(self.theme, "icons", "plain.png"), rgba_png(1, 1, [(1, 2, 3, 255)]), True)
        write(os.path.join(self.opts, "templates", "icons", "plain.png.tpl"), b"OLD", True)
        write(os.path.join(self.theme, "skin_640x480", "v.png"), rgba_png(1, 1, [TEXT + (255,)]), True)
        write(os.path.join(self.opts, "variants", "consoles", "skin_640x480", "V.png"), b"x", True)
        write(os.path.join(self.theme, "other", "o.png"), rgba_png(1, 1, [TEXT + (255,)]), True)
        self.log = []

    def run_tool(self, shades=(("bar", 1, 350),), dry_run=False):
        return tool.run_theme(self.theme, shades, dry_run, log=self.log.append)

    def render(self, rel, palette):
        return decode_png(to.render_tpl(os.path.join(self.opts, "templates", rel + ".tpl"), rgbs(palette)))[2]

    def test_roles_shades_alpha_and_other_palettes(self):
        result = self.run_tool()
        self.assertEqual(result["written"], [os.path.join("skin", "a.png")])
        self.assertEqual(self.render(os.path.join("skin", "a.png"), GRUVBOX), self.pixels)
        nord_text, nord_bar = hex_rgb(NORD["text"]), hex_rgb(NORD["bar"])
        self.assertEqual(self.render(os.path.join("skin", "a.png"), NORD),
                         [nord_text + (255,), nord_text + (128,), TEXT + (0,), mix(nord_bar, 1, 350) + (255,),
                          (1, 2, 3, 255), nord_bar + (255,)])

    def test_without_the_shade_its_pixels_stay_fixed(self):
        self.run_tool(shades=())
        self.assertEqual(self.render(os.path.join("skin", "a.png"), NORD)[3], mix(BAR, 1, 350) + (255,))

    def test_stale_variant_and_unchanged(self):
        result = self.run_tool()
        plain = os.path.join("icons", "plain.png")
        self.assertEqual(result["noRoleColours"], [plain])
        self.assertEqual(result["stale"], [plain])
        with open(os.path.join(self.opts, "templates", plain + ".tpl"), "rb") as fh:
            self.assertEqual(fh.read(), b"OLD")  # reported, not deleted
        # a variant file (matched case-insensitively) gets no template; other/ isn't a skin or icons folder
        self.assertEqual(result["skipped"], [os.path.join("skin_640x480", "v.png")])
        self.assertFalse(os.path.exists(os.path.join(self.opts, "templates", "skin_640x480")))
        self.assertFalse(os.path.exists(os.path.join(self.opts, "templates", "other")))
        self.assertTrue(any("override every variant" in line for line in self.log))
        again = self.run_tool()
        self.assertEqual((again["written"], again["unchanged"]), ([], [os.path.join("skin", "a.png")]))

    def test_existing_template_at_a_variant_path_is_reported(self):
        tpl = os.path.join(self.opts, "templates", "skin_640x480", "v.png.tpl")
        write(tpl, b"OLD", True)
        result = self.run_tool()
        self.assertEqual(result["stale"], [os.path.join("icons", "plain.png"), os.path.join("skin_640x480", "v.png")])
        self.assertTrue(os.path.exists(tpl))
        self.assertTrue(any("overrides every variant's" in line and "delete it" in line for line in self.log))

    def test_folders_of_an_unshipped_size_get_no_templates(self):
        for top in ("skin_800x600", "icons_800x600"):
            write(os.path.join(self.theme, top, "s.png"), rgba_png(1, 1, [TEXT + (255,)]), True)
        result = self.run_tool()
        self.assertEqual(result["unshippedSizes"], ["800x600"])
        self.assertEqual(result["written"], [os.path.join("skin", "a.png")])
        self.assertFalse(os.path.exists(os.path.join(self.opts, "templates", "skin_800x600")))
        self.assertFalse(os.path.exists(os.path.join(self.opts, "templates", "icons_800x600")))
        notes = [line for line in self.log if "800x600 isn't a size the theme ships" in line]
        self.assertEqual(len(notes), 1)
        self.assertIn("icons_800x600/", notes[0])

    def test_folders_of_a_shipped_size_are_processed(self):
        for top in ("skin_800x600", "icons_800x600"):
            write(os.path.join(self.theme, top, "s.png"), rgba_png(1, 1, [TEXT + (255,)]), True)
        # marked as shipped the way the guide says: a template of that size
        write(os.path.join(self.opts, "templates", "skin_800x600", "mark.png.tpl"),
              to.encode_tpl(1, 1, [(0, 0, 0, 0)]), True)
        result = self.run_tool()
        self.assertEqual(result["unshippedSizes"], [])
        self.assertEqual(sorted(result["written"]), sorted([os.path.join("icons_800x600", "s.png"),
                                                            os.path.join("skin", "a.png"),
                                                            os.path.join("skin_800x600", "s.png")]))

    def test_dry_run_lists_the_key_colours(self):
        self.run_tool(dry_run=True)
        self.assertIn("key %s: shade bar:white:350" % ("#%02X%02X%02X" % mix(BAR, 1, 350)), self.log)
        self.assertIn("key %s: role text" % GRUVBOX["text"], self.log)

    def test_shared_default_colour_is_an_error_only_where_an_image_uses_it(self):
        m = manifest_dict()
        m["colors"]["palettes"][0]["colors"]["list"] = GRUVBOX["selected"]
        write(os.path.join(self.opts, "manifest.json"), m)
        result = self.run_tool()
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["written"], [os.path.join("skin", "a.png")])
        self.assertTrue(any("role list and role selected share" in line for line in self.log))
        write(os.path.join(self.theme, "skin", "b.png"), rgba_png(1, 1, [hex_rgb(GRUVBOX["selected"]) + (255,)]), True)
        result = self.run_tool()
        self.assertEqual([e["path"] for e in result["errors"]], [os.path.join("skin", "b.png")])
        self.assertTrue(result["errors"][0]["message"].startswith("skin/b.png: ambiguous key colour"))
        self.assertTrue(any("role list and role selected share" in line and "distinct" in line and "b.png" in line
                            for line in self.log))

    def test_dry_run_writes_nothing(self):
        result = self.run_tool(dry_run=True)
        self.assertEqual(result["written"], [os.path.join("skin", "a.png")])
        self.assertFalse(os.path.exists(os.path.join(self.opts, "templates", "skin")))
        self.assertIn("would write 1", self.log[-1])

    def test_bad_png_is_reported_and_the_rest_still_made(self):
        write(os.path.join(self.theme, "skin", "b.png"), png_bytes(1, 1, 6, bytes(8), depth=16), True)
        result = self.run_tool()
        self.assertEqual(result["errors"], [{"path": os.path.join("skin", "b.png"),
                                             "message": "skin/b.png: 16-bit colour type 6 PNGs aren't supported; "
                                                        "re-save it as an 8-bit RGBA PNG (not interlaced)"}])
        self.assertEqual(result["written"], [os.path.join("skin", "a.png")])
        self.assertIn("error: " + result["errors"][0]["message"], self.log)

    def test_verification_failure_is_loud(self):
        wrong = to.swatch_png(["#000000"], 3, 2)
        with mock.patch.object(tool.to, "render_tpl", return_value=wrong):
            result = self.run_tool()
        self.assertEqual([e["path"] for e in result["errors"]], [os.path.join("skin", "a.png")])
        self.assertTrue(any("doesn't render back" in line for line in self.log))


class KeyColourTests(unittest.TestCase):
    def test_two_roles_with_one_colour_match_nothing(self):
        m = manifest_dict()
        m["colors"]["palettes"][0]["colors"]["list"] = GRUVBOX["selected"]
        keys = tool.key_colours(m)
        rgb = hex_rgb(GRUVBOX["selected"])
        self.assertEqual(keys.clashes, {rgb: "role list and role selected share %s" % GRUVBOX["selected"]})
        self.assertNotIn(rgb, keys.mixes)
        self.assertIn(hex_rgb(GRUVBOX["text"]), keys.mixes)

    def test_shade_equal_to_a_role_or_shade(self):
        m = manifest_dict()
        m["colors"]["palettes"][0]["colors"]["dim"] = "#%02X%02X%02X" % mix(BAR, 2, 400)
        self.assertEqual(list(tool.key_colours(m, [("bar", 2, 400)]).clashes.values()),
                         ["role dim and shade bar:black:400 share %s" % m["colors"]["palettes"][0]["colors"]["dim"]])
        clashes = tool.key_colours(manifest_dict(), [("bar", 1, 350), ("bar", 2, 0)]).clashes
        self.assertIn("role bar and shade bar:black:0", list(clashes.values())[0])

    def test_the_same_shade_twice_is_one_shade(self):
        keys = tool.key_colours(manifest_dict(), [("bar", 1, 350), ("bar", 1, 350)])
        self.assertEqual(keys.clashes, {})
        self.assertEqual(keys.mixes[mix(BAR, 1, 350)], to.RoleMix(0, ROLES.index("bar"), 1, 350))

    def test_unknown_shade_role(self):
        with self.assertRaisesRegex(tool.ToolError, "'nope' isn't a role"):
            tool.key_colours(manifest_dict(), [("nope", 1, 350)])

    def test_no_roles_or_default_palette(self):
        m = manifest_dict()
        m["colors"]["roles"] = []
        with self.assertRaisesRegex(tool.ToolError, "no colors.roles"):
            tool.key_colours(m)
        m = manifest_dict()
        m["colors"]["defaultPalette"] = "Missing"
        with self.assertRaisesRegex(tool.ToolError, "defaultPalette"):
            tool.key_colours(m)


class ExcludeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.theme = os.path.join(self.tmp, "T")
        self.opts = os.path.join(self.theme, "options")
        write(os.path.join(self.opts, "manifest.json"), manifest_dict())
        for rel in ("skin/a.png", "icons/consoles/gb.png", "icons/consoles/nes.png"):
            write(os.path.join(self.theme, rel), rgba_png(1, 1, [TEXT + (255,)]), True)
        self.log = []

    def test_theme_mode_skips_excluded_images_case_insensitively(self):
        result = tool.run_theme(self.theme, log=self.log.append, excludes=["ICONS/Consoles/*"])
        self.assertEqual(result["written"], [os.path.join("skin", "a.png")])
        self.assertEqual(result["excluded"], [os.path.join("icons", "consoles", "gb.png"),
                                              os.path.join("icons", "consoles", "nes.png")])
        self.assertFalse(os.path.exists(os.path.join(self.opts, "templates", "icons")))
        self.assertIn("2 excluded", self.log[-1])

    def test_a_glob_that_matches_nothing_is_noted(self):
        result = tool.run_theme(self.theme, log=self.log.append, excludes=["icons/consoles/"])
        self.assertEqual(result["notes"], ["note: --exclude 'icons/consoles/' matched nothing"])
        self.assertIn("note: --exclude 'icons/consoles/' matched nothing", self.log)

    def test_an_excluded_image_with_a_template_is_stale_and_kept(self):
        tpl = os.path.join(self.opts, "templates", "icons", "consoles", "gb.png.tpl")
        write(tpl, b"OLD", True)
        result = tool.run_theme(self.theme, log=self.log.append, excludes=["icons/consoles/*"])
        self.assertEqual(result["stale"], [os.path.join("icons", "consoles", "gb.png")])
        self.assertTrue(os.path.exists(tpl))
        self.assertTrue(any("is excluded but" in line for line in self.log))


class ColourListTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.theme = os.path.join(self.tmp, "T")
        write(os.path.join(self.theme, "skin", "a.png"),
              rgba_png(4, 1, [TEXT + (255,), TEXT + (128,), (9, 9, 9, 0), BAR + (255,)]), True)
        write(os.path.join(self.theme, "icons", "b.png"), rgba_png(2, 1, [TEXT + (255,), (1, 2, 3, 255)]), True)
        write(os.path.join(self.theme, "other", "c.png"), rgba_png(1, 1, [(7, 7, 7, 255)]), True)
        write(os.path.join(self.theme, "config.json"), {
            "title": {"color": "#EBDBB2", "font": "x.ttf"},
            "list": {"color": "#a89984", "size": "#12"},
            "screensaver": {"widgets": [{"type": "clock", "color": "#FABD2F"}, {"color": "#000000"},
                                        "#111111", {"type": "clock", "color": "#FABD2F"}]},
            "odd.key": "#222222"})
        write(os.path.join(self.theme, "igm.json"), {"colors": {"sel": "#FE8019FF"}})

    def test_without_a_manifest(self):
        report = tool.list_colours(self.theme)
        self.assertEqual(report["images"], 2)
        self.assertEqual([(c["colour"], c["pixels"], c["images"], c["keysTo"]) for c in report["colours"]],
                         [(GRUVBOX["text"], 3, 2, None), ("#010203", 1, 1, None), (GRUVBOX["bar"], 1, 1, None)])
        self.assertEqual(report["colours"][0]["samples"], ["icons/b.png", "skin/a.png"])
        self.assertEqual([(c["file"], c["path"], c["value"]) for c in report["configColours"]],
                         [("config.json", "title.color", "#EBDBB2"), ("config.json", "list.color", "#a89984"),
                          ("config.json", "screensaver.widgets[type=clock].color", "#FABD2F"),
                          ("igm.json", "colors.sel", "#FE8019FF")])

    def test_paths_resolve_with_the_manifest_path_syntax(self):
        data = to._read_json(os.path.join(self.theme, "config.json"))
        for c in tool.list_colours(self.theme)["configColours"][:3]:
            self.assertTrue(to.set_key_path(data, c["path"], "#ABCDEF"), c["path"])

    def test_with_a_manifest_says_what_each_colour_keys_to(self):
        m = manifest_dict()
        m["colors"]["configKeys"] = {"title.color": "text"}
        m["colors"]["igmKeys"] = {"colors.sel": {"role": "accent", "suffix": "FF"}}
        write(os.path.join(self.theme, "options", "manifest.json"), m)
        report = tool.list_colours(self.theme, shades=[("bar", 1, 350)])
        keyed = {c["colour"]: c["keysTo"] for c in report["colours"]}
        self.assertEqual(keyed, {GRUVBOX["text"]: "role text", "#010203": None, GRUVBOX["bar"]: "role bar"})
        self.assertEqual([c["keysTo"] for c in report["configColours"]], ["role text", None, None, "role accent"])

    def test_an_unreadable_image_is_an_error(self):
        write(os.path.join(self.theme, "skin", "bad.png"), png_bytes(1, 1, 6, bytes(8), depth=16), True)
        report = tool.list_colours(self.theme)
        self.assertEqual([e["path"] for e in report["errors"]], ["skin/bad.png"])
        self.assertEqual(report["images"], 2)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(tool.main(["--colours", self.theme]), 1)
        self.assertIn("error: ", out.getvalue())
        self.assertIn("8-bit RGBA", out.getvalue())

    def test_a_glob_that_matches_nothing_is_noted(self):
        report = tool.list_colours(self.theme, excludes=["icons/", "icons/*"])
        self.assertEqual(report["notes"], ["note: --exclude 'icons/' matched nothing"])

    def add_images(self, n):
        for i in range(n):
            write(os.path.join(self.theme, "icons", "more", "%d.png" % i), rgba_png(1, 1, [(i, 0, 0, 255)]), True)

    def test_worker_processes_give_the_same_report(self):
        self.add_images(8)
        with mock.patch.object(tool.os, "cpu_count", return_value=1):
            alone = tool.list_colours(self.theme, limit=0)
        with mock.patch.object(tool.os, "cpu_count", return_value=4):
            pooled = tool.list_colours(self.theme, limit=0)
        self.assertEqual(pooled, alone)
        self.assertEqual(alone["images"], 10)

    def test_worker_processes_only_for_8_images_and_several_cpus(self):
        with mock.patch.object(tool.concurrent.futures, "ProcessPoolExecutor") as pool:
            pool.return_value.__enter__.return_value.map.side_effect = lambda f, items, chunksize: map(f, items)
            with mock.patch.object(tool.os, "cpu_count", return_value=4):
                tool.list_colours(self.theme)  # 2 images
                self.add_images(5)
                tool.list_colours(self.theme)  # 7 images
                self.assertFalse(pool.called)
                self.add_images(6)
                tool.list_colours(self.theme)  # 8 images
                pool.assert_called_once_with(max_workers=4)
            self.add_images(20)
            with mock.patch.object(tool.os, "cpu_count", return_value=1):
                tool.list_colours(self.theme)
            with mock.patch.object(tool.os, "cpu_count", return_value=64):
                tool.list_colours(self.theme)  # 22 images
            self.assertEqual(pool.call_args_list[-1], mock.call(max_workers=22))
            self.assertEqual(pool.call_count, 2)

    def test_workers_that_cant_start_fall_back_to_this_process(self):
        self.add_images(8)
        with mock.patch.object(tool.os, "cpu_count", return_value=1):
            alone = tool.list_colours(self.theme, limit=0)
        broken = concurrent.futures.process.BrokenProcessPool("a worker died")
        for failure in (OSError("sem_open denied"), NotImplementedError(), broken):
            with self.subTest(failure=failure):
                with mock.patch.object(tool.os, "cpu_count", return_value=4):
                    with mock.patch.object(tool.concurrent.futures, "ProcessPoolExecutor", side_effect=failure):
                        self.assertEqual(tool.list_colours(self.theme, limit=0), alone)
                    with mock.patch.object(tool.concurrent.futures, "ProcessPoolExecutor") as pool:
                        pool.return_value.__enter__.return_value.map.side_effect = failure
                        self.assertEqual(tool.list_colours(self.theme, limit=0), alone)

    def test_messages_name_theme_relative_paths(self):
        write(os.path.join(self.theme, "skin", "bad.png"), b"nope", True)
        report = tool.list_colours(self.theme)
        self.assertEqual(report["errors"], [{"path": "skin/bad.png", "message": "skin/bad.png: not a PNG"}])
        write(os.path.join(self.theme, "options", "manifest.json"), b"{", True)
        self.assertTrue(tool.list_colours(self.theme)["notes"][0].startswith(
            "note: colours aren't matched to roles: can't read manifest options/manifest.json:"))

    def test_limit_and_exclude(self):
        report = tool.list_colours(self.theme, limit=1, excludes=["icons/*"])
        self.assertEqual((report["images"], report["distinct"], len(report["colours"])), (1, 2, 1))
        self.assertEqual(report["excluded"], [os.path.join("icons", "b.png")])
        self.assertEqual(len(tool.list_colours(self.theme, limit=0)["colours"]), 3)

    def test_cli_text_and_json(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(tool.main(["--colours", self.theme, "--limit", "2"]), 0)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "3 distinct colours in 2 images (0 excluded), most pixels first:")
        self.assertTrue(lines[1].startswith(GRUVBOX["text"]))
        self.assertIn("... 1 more", lines[3])
        self.assertIn("screensaver.widgets[type=clock].color", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(tool.main(["--colors", self.theme, "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue())["distinct"], 3)


ACCENT = hex_rgb(GRUVBOX["accent"])


class CheckTests(unittest.TestCase):
    """A clean theme passes; each test breaks one thing."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.theme = os.path.join(self.tmp, "T")
        self.opts = os.path.join(self.theme, "options")
        self.manifest = manifest_dict()
        write(os.path.join(self.opts, "manifest.json"), self.manifest)
        write(os.path.join(self.opts, "applied.json"), to.default_selection(self.manifest))
        self.config = {"title": {"color": GRUVBOX["text"]}, "list": {"color": GRUVBOX["list"].lower()},
                       "grid": {"color": GRUVBOX["dim"]},
                       "screensaver": {"widgets": [{"type": "clock", "color": GRUVBOX["selected"]}]}}
        write(os.path.join(self.theme, "config.json"), self.config)
        write(os.path.join(self.theme, "igm.json"), {"colors": {"sel": GRUVBOX["accent"] + "FF"}})
        self.png = rgba_png(2, 1, [TEXT + (255,), (1, 2, 3, 255)])
        write(os.path.join(self.theme, "skin", "a.png"), self.png, True)
        self.tpl = os.path.join(self.opts, "templates", "skin", "a.png.tpl")
        write(self.tpl, tool.make_template(os.path.join(self.theme, "skin", "a.png"), tool.key_colours(self.manifest))[0],
              True)
        for vid, colour in (("consoles", (5, 5, 5, 255)), ("controllers", (6, 6, 6, 255))):
            write(os.path.join(self.opts, "variants", vid, "icons", "gb.png"), rgba_png(1, 1, [colour]), True)
        os.makedirs(os.path.join(self.theme, "icons"))
        shutil.copy(os.path.join(self.opts, "variants", "consoles", "icons", "gb.png"),
                    os.path.join(self.theme, "icons", "gb.png"))

    def check(self):
        return tool.check_theme(self.theme)

    def assertFinding(self, level, where, text):
        findings = self.check()
        self.assertTrue(any(f[0] == level and f[1] == where and text in f[2] for f in findings), findings)

    def set_manifest(self, change):
        change(self.manifest)
        write(os.path.join(self.opts, "manifest.json"), self.manifest)

    def test_clean_theme_passes(self):
        self.assertEqual(self.check(), [])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(tool.main(["--check", self.theme]), 0)
        self.assertTrue(out.getvalue().startswith("0 errors, 0 warnings ("))

    def test_cli_exit_code_lines_and_json(self):
        os.remove(os.path.join(self.opts, "applied.json"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(tool.main(["--check", self.theme]), 1)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "error: options/applied.json: missing; ship it with the defaults")
        self.assertTrue(lines[-1].startswith("1 errors, 0 warnings"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(tool.main(["--check", self.theme, "--json"]), 1)
        report = json.loads(out.getvalue())
        self.assertEqual((report["errors"], report["warnings"]), (1, 0))
        self.assertEqual(report["findings"][0]["path"], "options/applied.json")
        self.assertEqual(sorted(report), ["errors", "findings", "warnings"])  # no timing: runs print the same
        again = io.StringIO()
        with contextlib.redirect_stdout(again):
            tool.main(["--check", self.theme, "--json"])
        self.assertEqual(again.getvalue(), out.getvalue())

    # manifest

    def test_manifest_missing_unreadable_or_another_version(self):
        write(os.path.join(self.opts, "manifest.json"), b"{nope", True)
        self.assertFinding("error", "options/manifest.json", "isn't valid JSON")
        self.set_manifest(lambda m: m.update(formatVersion=2))
        self.assertFinding("error", "options/manifest.json", "formatVersion 1")
        os.remove(os.path.join(self.opts, "manifest.json"))
        self.assertEqual(self.check(), [("error", "options/manifest.json", "missing")])

    def test_roles(self):
        self.set_manifest(lambda m: m["colors"]["roles"].append({"id": "text"}))
        self.assertFinding("error", "options/manifest.json", "role id 'text' is used twice")
        self.set_manifest(lambda m: m["colors"].update(roles={"text": "Text"}))
        self.assertFinding("error", "options/manifest.json", "colors.roles isn't a non-empty list")
        self.set_manifest(lambda m: m["colors"].update(roles=[{"id": "text", "name": 3}]))
        self.assertFinding("error", "options/manifest.json", "name isn't a string")

    def test_palettes(self):
        self.set_manifest(lambda m: m["colors"]["palettes"][1]["colors"].pop("dim"))
        self.assertFinding("error", "options/manifest.json", "palette 'Nord': role 'dim' isn't a #RRGGBB")
        self.set_manifest(lambda m: m["colors"]["palettes"][1]["colors"].update(dim="#12345"))
        self.assertFinding("error", "options/manifest.json", "palette 'Nord': role 'dim' isn't a #RRGGBB")
        self.set_manifest(lambda m: m["colors"]["palettes"][1].update(name="Gruvbox"))
        self.assertFinding("error", "options/manifest.json", "palette name 'Gruvbox' is used twice")

    def test_default_palette(self):
        self.set_manifest(lambda m: m["colors"].update(defaultPalette="Missing"))
        self.assertFinding("error", "options/manifest.json", "defaultPalette 'Missing' isn't one of the palettes")

    def test_variants(self):
        self.set_manifest(lambda m: m["variants"]["list"].append({"id": "consoles"}))
        self.assertFinding("error", "options/manifest.json", "variant id 'consoles' is used twice")
        self.set_manifest(lambda m: m["variants"].update(default="nope"))
        self.assertFinding("error", "options/manifest.json", "variants.default 'nope'")
        self.set_manifest(lambda m: m["variants"].update(list="consoles"))
        self.assertFinding("error", "options/manifest.json", "variants.list isn't a non-empty list")

    # applied.json and selected.json

    def test_applied_must_hold_the_defaults(self):
        nord = to.default_selection(self.manifest)
        nord.update(palette="Nord", colors=dict((r, NORD[r].upper()) for r in ROLES))
        write(os.path.join(self.opts, "applied.json"), nord)
        self.assertFinding("error", "options/applied.json", "doesn't hold the defaults")

    def test_selected_is_a_warning(self):
        write(os.path.join(self.opts, "selected.json"), to.default_selection(self.manifest))
        self.assertEqual(self.check(), [("warning", "options/selected.json", "a user's choice: never ship it")])

    # key maps

    def test_config_key_that_resolves_nowhere_is_a_warning(self):
        self.set_manifest(lambda m: m["colors"]["configKeys"].update({"hint.color": "text"}))
        self.assertEqual(self.check(), [("warning", "config.json", "colors.configKeys 'hint.color' resolves nowhere "
                                                                   "(a parent is missing), so the device skips it")])

    def test_config_key_missing_under_its_parent(self):
        self.set_manifest(lambda m: m["colors"]["configKeys"].update({"title.size": "text"}))
        self.assertFinding("error", "config.json", "the key is missing")

    def test_config_value_must_be_the_default_colour(self):
        self.config["screensaver"]["widgets"][0]["color"] = "#000000"
        write(os.path.join(self.theme, "config.json"), self.config)
        self.assertFinding("error", "config.json", "screensaver.widgets[type=clock].color' is '#000000', not the "
                                                   "default palette's %s" % GRUVBOX["selected"])

    def test_shipped_size_config_is_checked_too(self):
        write(os.path.join(self.opts, "templates", "skin_800x600", "m.png.tpl"), to.encode_tpl(1, 1, [(0, 0, 0, 0)]),
              True)
        write(os.path.join(self.theme, "skin_800x600", "m.png"), rgba_png(1, 1, [(0, 0, 0, 0)]), True)
        write(os.path.join(self.theme, "config_800x600.json"), {"title": {"color": "#000000"}})
        self.assertFinding("error", "config_800x600.json", "'title.color' is '#000000'")

    def test_unknown_role_and_bad_suffix(self):
        self.set_manifest(lambda m: m["colors"]["configKeys"].update({"title.color": "nope"}))
        self.assertFinding("error", "options/manifest.json", "'nope' isn't a role")
        self.set_manifest(lambda m: m["colors"]["igmKeys"].update({"colors.sel": {"role": "accent", "suffix": "F"}}))
        self.assertFinding("error", "options/manifest.json", "suffix 'F' isn't two hex digits")

    def test_igm_value_with_its_suffix(self):
        write(os.path.join(self.theme, "igm.json"), {"colors": {"sel": GRUVBOX["accent"] + "80"}})
        self.assertFinding("error", "igm.json", "not the default palette's %sFF" % GRUVBOX["accent"])

    # templates

    def test_template_that_doesnt_decode(self):
        write(self.tpl, b"PUT2junk", True)
        self.assertFinding("error", "options/templates/skin/a.png.tpl", "can't be decoded")

    def test_check_messages_name_theme_relative_paths(self):
        write(self.tpl, b"JUNKjunkjunk", True)
        self.assertIn(("error", "options/templates/skin/a.png.tpl",
                       "can't be decoded: not a template: options/templates/skin/a.png.tpl"), self.check())
        write(self.tpl, to.encode_tpl(1, 1, [(0, 0, 0, 0)]), True)
        write(os.path.join(self.theme, "skin", "a.png"), b"nope", True)
        self.assertIn(("error", "skin/a.png", "skin/a.png: not a PNG"), self.check())
        self.assertFalse(any(self.tmp in f[2] for f in self.check()))

    def test_template_role_index_out_of_range(self):
        write(self.tpl, to.encode_tpl(1, 1, [to.RoleMix(255, 9, 0, 0)]), True)
        self.assertFinding("error", "options/templates/skin/a.png.tpl", "role index 9 out of range")

    def test_template_output_path_unsafe_or_missing(self):
        write(os.path.join(self.opts, "templates", "options", "x.png.tpl"), b"x", True)
        self.assertFinding("error", "options/templates/options/x.png.tpl", "outside the theme or under options/")
        os.remove(os.path.join(self.theme, "skin", "a.png"))
        self.assertFinding("error", "options/templates/skin/a.png.tpl", "the top-level skin/a.png doesn't exist")

    def test_stale_template(self):
        write(os.path.join(self.theme, "skin", "a.png"), rgba_png(2, 1, [TEXT + (255,), (1, 2, 4, 255)]), True)
        self.assertFinding("error", "options/templates/skin/a.png.tpl", "stale template")
        self.assertFinding("error", "options/templates/skin/a.png.tpl", "1 of 2 pixels differ")

    def test_template_at_a_variant_path(self):
        write(os.path.join(self.opts, "templates", "icons", "GB.png.tpl"),
              to.encode_tpl(1, 1, [(5, 5, 5, 255)]), True)
        self.assertEqual(self.check(), [("warning", "options/templates/icons/GB.png.tpl",
                                         "it's at a variant file's path, so it overrides every variant's file")])

    def test_template_of_an_unshipped_size(self):
        write(os.path.join(self.opts, "templates", "icons_800x600", "x.png.tpl"),
              to.encode_tpl(1, 1, [(5, 5, 5, 255)]), True)
        write(os.path.join(self.theme, "icons_800x600", "x.png"), rgba_png(1, 1, [(5, 5, 5, 255)]), True)
        self.assertFinding("error", "options/templates/icons_800x600/x.png.tpl", "renders this and then deletes it")

    # variants

    def test_variant_missing_a_file(self):
        write(os.path.join(self.opts, "variants", "consoles", "icons", "nes.png"), b"x", True)
        write(os.path.join(self.theme, "icons", "nes.png"), b"x", True)
        self.assertEqual(self.check(), [("error", "options/variants/controllers/icons/nes.png",
                                         "missing: other variants have it, so the previous variant's file would "
                                         "stay")])

    def test_variant_paths_match_case_insensitively(self):
        os.rename(os.path.join(self.opts, "variants", "controllers", "icons", "gb.png"),
                  os.path.join(self.opts, "variants", "controllers", "icons", "GB.png"))
        self.assertEqual(self.check(), [])

    def test_default_variant_must_equal_the_top_level(self):
        write(os.path.join(self.theme, "icons", "gb.png"), rgba_png(1, 1, [(6, 6, 6, 255)]), True)
        self.assertFinding("error", "options/variants/consoles/icons/gb.png", "differs from the top-level")

    # sizes

    def test_top_level_copies_of_unshipped_sizes(self):
        write(os.path.join(self.theme, "skin_800x600", "a.png"), self.png, True)
        write(os.path.join(self.theme, "config_800x600.json"), self.config)
        findings = self.check()
        self.assertEqual([f[:2] for f in findings], [("warning", "config_800x600.json"), ("warning", "skin_800x600/")])
        self.assertIn("only deleted when a variant replaces config.json", findings[0][2])
        self.assertNotIn("apply deletes it", findings[0][2])
        self.assertIn("apply deletes it", findings[1][2])

    def test_shipped_size_config_where_a_key_resolves_nowhere(self):
        write(os.path.join(self.opts, "templates", "skin_800x600", "m.png.tpl"), to.encode_tpl(1, 1, [(0, 0, 0, 0)]),
              True)
        write(os.path.join(self.theme, "skin_800x600", "m.png"), rgba_png(1, 1, [(0, 0, 0, 0)]), True)
        sized = json.loads(json.dumps(self.config))
        del sized["screensaver"]
        write(os.path.join(self.theme, "config_800x600.json"), sized)
        self.assertEqual(self.check(), [("warning", "config_800x600.json",
                                         "colors.configKeys 'screensaver.widgets[type=clock].color' resolves nowhere "
                                         "(a parent is missing), so the device skips it")])

    def test_every_item_a_selector_reaches_is_checked(self):
        self.config["screensaver"]["widgets"].append({"type": "clock", "color": "#000000"})
        write(os.path.join(self.theme, "config.json"), self.config)
        findings = self.check()
        self.assertEqual(len(findings), 1)
        self.assertIn("is '#000000'", findings[0][2])

    def test_variant_config_and_igm_where_a_key_resolves_nowhere(self):
        for vid in ("consoles", "controllers"):
            write(os.path.join(self.opts, "variants", vid, "config.json"), self.config)
            write(os.path.join(self.opts, "variants", vid, "igm.json"), {"colors": {"sel": GRUVBOX["accent"] + "FF"}})
        write(os.path.join(self.opts, "variants", "controllers", "config.json"), {"title": {"color": "#000000"}})
        write(os.path.join(self.opts, "variants", "controllers", "igm.json"), {"other": {}})
        self.assertEqual([f for f in self.check() if f[1].startswith("options/variants/controllers/")
                          and f[0] == "warning"],
                         [("warning", "options/variants/controllers/config.json",
                           "colors.configKeys 'list.color' resolves nowhere (a parent is missing), so this variant "
                           "never recolours it"),
                          ("warning", "options/variants/controllers/config.json",
                           "colors.configKeys 'grid.color' resolves nowhere (a parent is missing), so this variant "
                           "never recolours it"),
                          ("warning", "options/variants/controllers/config.json",
                           "colors.configKeys 'screensaver.widgets[type=clock].color' resolves nowhere (a parent is "
                           "missing), so this variant never recolours it"),
                          ("warning", "options/variants/controllers/igm.json",
                           "colors.igmKeys 'colors.sel' resolves nowhere (a parent is missing), so this variant "
                           "never recolours it")])
        # a variant's colour values needn't be the defaults: apply patches them
        self.assertEqual([f for f in self.check() if not f[1].startswith("options/variants/controllers/")], [])


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_help_from_any_cwd(self):
        out = subprocess.run([sys.executable, TOOL, "--help"], cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("--shade", out.stdout)

    def test_single_file_mode(self):
        manifest = os.path.join(self.tmp, "manifest.json")
        write(manifest, manifest_dict())
        src = os.path.join(self.tmp, "x.png")
        write(src, rgba_png(2, 1, [BAR + (255,), (9, 9, 9, 255)]), True)
        out = os.path.join(self.tmp, "out", "x.png.tpl")
        with mock.patch("builtins.print"):
            self.assertEqual(tool.main(["--in", src, "--out", out, "--manifest", manifest, "--dry-run"]), 0)
            self.assertFalse(os.path.exists(out))
            self.assertEqual(tool.main(["--in", src, "--out", out, "--manifest", manifest]), 0)
        self.assertEqual(decode_png(to.render_tpl(out, rgbs(NORD)))[2], [hex_rgb(NORD["bar"]) + (255,), (9, 9, 9, 255)])

    def test_single_file_mode_without_role_colours_draws_the_image_as_it_is(self):
        manifest = os.path.join(self.tmp, "manifest.json")
        write(manifest, manifest_dict())
        src = os.path.join(self.tmp, "x.png")
        write(src, rgba_png(1, 1, [(9, 9, 9, 255)]), True)
        out = os.path.join(self.tmp, "x.png.tpl")
        with mock.patch("builtins.print") as printed:
            self.assertEqual(tool.main(["--in", src, "--out", out, "--manifest", manifest]), 0)
        self.assertIn("draws it as it is", printed.call_args_list[0][0][0])
        self.assertEqual(decode_png(to.render_tpl(out, rgbs(NORD)))[2], [(9, 9, 9, 255)])

    def test_theme_run_json_goes_to_stdout_and_the_log_to_stderr(self):
        write(os.path.join(self.tmp, "T", "options", "manifest.json"), manifest_dict())
        write(os.path.join(self.tmp, "T", "skin", "x.png"), rgba_png(1, 1, [BAR + (255,)]), True)
        out = subprocess.run([sys.executable, TOOL, os.path.join(self.tmp, "T"), "--json"], capture_output=True,
                             text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["written"], [os.path.join("skin", "x.png")])
        self.assertIn("wrote 1", out.stderr)

    def test_json_error_goes_to_stdout(self):
        out = subprocess.run([sys.executable, TOOL, os.path.join(self.tmp, "missing"), "--json"], capture_output=True,
                             text=True)
        self.assertEqual(out.returncode, 1)
        self.assertIn("can't read manifest", json.loads(out.stdout)["error"])

    def test_exclude_and_limit_only_where_they_apply(self):
        for args in (["--check", self.tmp, "--exclude", "x"], ["--in", "a", "--out", "b", "--manifest", "c",
                                                                "--exclude", "x"],
                     ["--check", self.tmp, "--limit", "3"], [self.tmp, "--limit", "3"],
                     ["--in", "a", "--out", "b", "--manifest", "c", "--json"]):
            with self.subTest(args):
                out = subprocess.run([sys.executable, TOOL] + args, capture_output=True, text=True)
                self.assertEqual(out.returncode, 2)
                self.assertIn("only works with", out.stderr)

    def test_one_mode_at_a_time(self):
        out = subprocess.run([sys.executable, TOOL, "--check", self.tmp, "--colours", self.tmp],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 2)
        self.assertIn("give one of", out.stderr)

    def test_ambiguity_exits_with_an_error(self):
        m = manifest_dict()
        m["colors"]["palettes"][0]["colors"]["list"] = GRUVBOX["selected"]
        write(os.path.join(self.tmp, "T", "options", "manifest.json"), m)
        write(os.path.join(self.tmp, "T", "skin", "x.png"), rgba_png(1, 1, [hex_rgb(GRUVBOX["selected"]) + (255,)]), True)
        out = subprocess.run([sys.executable, TOOL, os.path.join(self.tmp, "T")], capture_output=True, text=True)
        self.assertEqual(out.returncode, 1)
        self.assertIn("make the default palette's colours distinct", out.stdout)


if __name__ == "__main__":
    unittest.main()
