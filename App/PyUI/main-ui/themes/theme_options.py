"""Theme options: variants and color palettes applied in place (format v1).

Pure standard library so it runs on spruce's bundled Python, which has no Pillow.
See tools/theme-options/theme-options-format.md for the format.
"""
import array
import collections
import json
import os
import re
import struct
import sys
import zlib

try:
    from utils.logger import PyUiLogger
except Exception:  # standalone use (tests, tooling)
    PyUiLogger = None


class ThemeOptions:
    FORMAT_VERSION = 1
    MAGIC = b"PUT2"
    _ENTRY = struct.Struct("<BBHBHBBB")  # alpha, kind, src, target, t (thousandths), r, g, b

    _HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
    _SUFFIX_RE = re.compile(r"^[0-9A-Fa-f]{2}$")

    @staticmethod
    def _warn(msg):
        try:
            logger = PyUiLogger.get_logger() if PyUiLogger else None
            if logger:
                logger.warning(msg)
        except Exception:
            pass

    @staticmethod
    def _options_dir(theme_dir):
        return os.path.join(theme_dir, "options")

    @staticmethod
    def _read_json(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    @staticmethod
    def _write_atomic(path, data, sync=True):
        """Write bytes, or a str as UTF-8, to path via a temporary file."""
        if isinstance(data, str):
            data = data.encode("utf-8")
        tmp = path + ".tmp"
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(tmp, "wb") as fh:
            fh.write(data)
            if sync:
                fh.flush()
                os.fsync(fh.fileno())
        os.replace(tmp, path)

    @staticmethod
    def load_manifest(theme_dir):
        path = os.path.join(ThemeOptions._options_dir(theme_dir), "manifest.json")
        if not os.path.isfile(path):
            return None
        data = ThemeOptions._read_json(path)
        if not isinstance(data, dict):
            ThemeOptions._warn("theme options: unreadable manifest in %s" % theme_dir)
            return None
        if data.get("formatVersion") != ThemeOptions.FORMAT_VERSION:
            ThemeOptions._warn("theme options: unsupported formatVersion %r in %s" % (data.get("formatVersion"), theme_dir))
            return None
        return data

    # ---------------------------------------------------------------- selection

    @staticmethod
    def _colors_section(manifest):
        c = manifest.get("colors")
        return c if isinstance(c, dict) else {}

    @staticmethod
    def _items(value, key):
        """The objects in a manifest list whose key is a string; a value that isn't a list has none."""
        if not isinstance(value, list):
            return []
        return [x for x in value if isinstance(x, dict) and isinstance(x.get(key), str)]

    @staticmethod
    def roles(manifest):
        return ThemeOptions._items(ThemeOptions._colors_section(manifest).get("roles"), "id")

    @staticmethod
    def _role_slots(manifest):
        """The role id at each position of colors.roles, None where an entry has no string id.

        Template role indexes are positions in that list, so a bad entry keeps its slot.
        """
        value = ThemeOptions._colors_section(manifest).get("roles")
        if not isinstance(value, list):
            return []
        return [r["id"] if isinstance(r, dict) and isinstance(r.get("id"), str) else None for r in value]

    @staticmethod
    def _role_rgbs(manifest, colors):
        """The (r, g, b) at each role slot from colors ({role id: "#RRGGBB"}); black for a slot without one."""
        out = []
        for role in ThemeOptions._role_slots(manifest):
            c = colors.get(role, "#000000") if role else "#000000"
            out.append(tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)))
        return out

    @staticmethod
    def variants(manifest):
        v = manifest.get("variants")
        return ThemeOptions._items(v.get("list") if isinstance(v, dict) else None, "id")

    @staticmethod
    def _palettes(manifest):
        return [p for p in ThemeOptions._items(ThemeOptions._colors_section(manifest).get("palettes"), "name") if isinstance(p.get("colors"), dict)]

    @staticmethod
    def palette_names(manifest):
        return [p["name"] for p in ThemeOptions._palettes(manifest)]

    @staticmethod
    def display_name(item):
        """A role's or variant's name, or its id when it has none."""
        name = item.get("name")
        return name if isinstance(name, str) and name else item.get("id")

    @staticmethod
    def _role_ids(manifest):
        return [r["id"] for r in ThemeOptions.roles(manifest)]

    @staticmethod
    def _variant_ids(manifest):
        return [v["id"] for v in ThemeOptions.variants(manifest)]

    @staticmethod
    def palette_colors(manifest, name):
        for p in ThemeOptions._palettes(manifest):
            if p["name"] == name:
                return dict(p["colors"])
        return None

    @staticmethod
    def closest_palette(manifest, colors):
        """Name of the palette whose role colors equal the most entries of colors; ties go to the
        first in manifest order. None when no palette matches any role."""
        best, best_count = None, 0
        for p in ThemeOptions._palettes(manifest):
            count = 0
            for role in ThemeOptions._role_ids(manifest):
                a, b = p["colors"].get(role), colors.get(role)
                if isinstance(a, str) and isinstance(b, str) and a.upper() == b.upper():
                    count += 1
            if count > best_count:
                best, best_count = p["name"], count
        return best

    @staticmethod
    def clean_hex(value):
        """value uppercased when it is a "#RRGGBB" string, else None."""
        if isinstance(value, str) and ThemeOptions._HEX_RE.match(value):
            return value.upper()
        return None

    @staticmethod
    def _valid_palette(manifest, name):
        return name if name is not None and ThemeOptions.palette_colors(manifest, name) is not None else None

    @staticmethod
    def default_selection(manifest):
        v = manifest.get("variants")
        variant = v.get("default") if isinstance(v, dict) else None
        if not isinstance(variant, str):
            variant = None
        colors = ThemeOptions._colors_section(manifest)
        palette = ThemeOptions._valid_palette(manifest, colors.get("defaultPalette"))
        base = ThemeOptions.palette_colors(manifest, palette) or {}
        role_colors = {}
        for role in ThemeOptions._role_ids(manifest):
            value = ThemeOptions.clean_hex(base.get(role))
            if value:
                role_colors[role] = value
        return {"variant": variant, "palette": palette, "colors": role_colors}

    @staticmethod
    def normalize(manifest, sel):
        default = ThemeOptions.default_selection(manifest)
        if not isinstance(sel, dict):
            sel = {}
        variant = sel.get("variant")
        if variant not in ThemeOptions._variant_ids(manifest):
            variant = default["variant"]
        palette = ThemeOptions._valid_palette(manifest, sel.get("palette"))
        given = sel.get("colors") if isinstance(sel.get("colors"), dict) else {}
        role_colors = {}
        for role in ThemeOptions._role_ids(manifest):
            value = ThemeOptions.clean_hex(given.get(role)) or default["colors"].get(role)
            if value:
                role_colors[role] = value
        return {"variant": variant, "palette": palette, "colors": role_colors}

    @staticmethod
    def read_applied(theme_dir, manifest):
        data = ThemeOptions._read_json(os.path.join(ThemeOptions._options_dir(theme_dir), "applied.json"))
        if not isinstance(data, dict):
            return None
        return ThemeOptions.normalize(manifest, data)

    @staticmethod
    def read_selected(theme_dir, manifest):
        data = ThemeOptions._read_json(os.path.join(ThemeOptions._options_dir(theme_dir), "selected.json"))
        if isinstance(data, dict):
            return ThemeOptions.normalize(manifest, data)
        applied = ThemeOptions.read_applied(theme_dir, manifest)
        return applied if applied is not None else ThemeOptions.default_selection(manifest)

    @staticmethod
    def write_selected(theme_dir, manifest, sel):
        data = ThemeOptions.normalize(manifest, sel)
        ThemeOptions._write_atomic(os.path.join(ThemeOptions._options_dir(theme_dir), "selected.json"), json.dumps(data, indent=4))
        return data

    @staticmethod
    def needs_apply(theme_dir, manifest=None):
        if manifest is None:
            manifest = ThemeOptions.load_manifest(theme_dir)
        if manifest is None:
            return False
        if not os.path.isfile(os.path.join(ThemeOptions._options_dir(theme_dir), "selected.json")):
            return False
        return ThemeOptions.read_selected(theme_dir, manifest) != ThemeOptions.read_applied(theme_dir, manifest)

    # ---------------------------------------------------------------- templates

    @staticmethod
    def _png_chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)

    @staticmethod
    def _resolve_entries(raw, role_rgbs):
        """RGBA for each entry, resolved in order (a kind 2 entry mixes an earlier entry's RGB)."""
        out = []
        for n, (alpha, kind, src, target, t, r, g, b) in enumerate(raw):
            if kind == 0:
                out.append((r, g, b, alpha))
                continue
            if kind == 1:
                if src >= len(role_rgbs):
                    raise ValueError("role index %d out of range" % src)
                base = role_rgbs[src]
            elif kind == 2:
                if src >= n:
                    raise ValueError("entry %d mixes entry %d, which isn't earlier" % (n, src))
                base = out[src][:3]
            else:
                raise ValueError("bad entry kind %d" % kind)
            if target == 0:
                dest = base
            elif target == 1:
                dest = (255, 255, 255)
            elif target == 2:
                dest = (0, 0, 0)
            elif target == 3:
                dest = (r, g, b)
            else:
                raise ValueError("bad entry target %d" % target)
            amount = t / 1000
            mixed = tuple(max(0, min(255, round(base[i] + (dest[i] - base[i]) * amount))) for i in range(3))
            out.append(mixed + (alpha,))
        return out

    @staticmethod
    def render_rgba(path, role_rgbs):
        """(width, height, RGBA bytes) of one template filled with the given role colors."""
        with open(path, "rb") as fh:
            data = fh.read()
        if data[:4] != ThemeOptions.MAGIC:
            raise ValueError("not a template: %s" % path)
        if len(data) < 12:
            raise ValueError("truncated template header: %s" % path)
        w, h, n, flags = struct.unpack_from("<HHHH", data, 4)
        off = 12
        wide = bool(flags & 1)
        if not wide and n > 256:
            raise ValueError("too many entries for 1-byte index: %s" % path)
        if len(data) < off + n * ThemeOptions._ENTRY.size:
            raise ValueError("truncated template entry table: %s" % path)
        entries = ThemeOptions._resolve_entries([ThemeOptions._ENTRY.unpack_from(data, off + i * ThemeOptions._ENTRY.size) for i in range(n)], role_rgbs)
        try:
            idx = zlib.decompress(data[off + n * ThemeOptions._ENTRY.size:])
        except zlib.error:
            raise ValueError("corrupt template pixel data: %s" % path)
        if len(idx) != w * h * (2 if wide else 1):
            raise ValueError("template pixel data has the wrong size: %s" % path)
        if wide:
            idx = array.array("H", idx)
            if sys.byteorder == "big":
                idx.byteswap()
        top = max(idx) if idx else 0
        if top >= n:
            raise ValueError("pixel index %d out of range: %s" % (top, path))

        if wide:
            packed = [bytes(e) for e in entries]
            rgba = b"".join([packed[i] for i in idx])
        else:
            tables = [bytearray(256) for _ in range(4)]
            for i, e in enumerate(entries):
                for c in range(4):
                    tables[c][i] = e[c]
            buf = bytearray(w * h * 4)
            for c in range(4):
                buf[c::4] = idx.translate(bytes(tables[c]))
            rgba = bytes(buf)
        return w, h, rgba

    @staticmethod
    def render_tpl(path, role_rgbs):
        """Return RGBA PNG bytes for one template filled with the given role colors."""
        w, h, rgba = ThemeOptions.render_rgba(path, role_rgbs)
        stride = w * 4
        raw = b"".join(b"\x00" + rgba[y * stride:(y + 1) * stride] for y in range(h))
        return (b"\x89PNG\r\n\x1a\n"
                + ThemeOptions._png_chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                + ThemeOptions._png_chunk(b"IDAT", zlib.compress(raw, 6))
                + ThemeOptions._png_chunk(b"IEND", b""))

    # A template pixel drawn in a role's colour: role index `role` (its position in manifest.colors.roles)
    # mixed toward `target` (0 none, 1 white, 2 black) by `t` thousandths, with the given alpha.
    RoleMix = collections.namedtuple("RoleMix", "alpha role target t")

    @staticmethod
    def encode_tpl(width, height, pixels):
        """PUT2 template bytes for a width x height image, pixels in row order.

        Each pixel is a fixed colour (r, g, b, a) or a RoleMix. Equal pixels share one entry;
        the index is 2 bytes only when there are more than 256 entries.
        """
        if len(pixels) != width * height:
            raise ValueError("%d pixels for a %dx%d image" % (len(pixels), width, height))
        index = {}
        idx = [index.setdefault((p.__class__ is ThemeOptions.RoleMix, p), len(index)) for p in pixels]
        if len(index) > 0xFFFF:
            raise ValueError("too many colours for a template: %d" % len(index))
        table = b"".join(ThemeOptions._ENTRY.pack(p[0], 1, p[1], p[2], p[3], 0, 0, 0) if mix
                         else ThemeOptions._ENTRY.pack(p[3], 0, 0, 0, 0, p[0], p[1], p[2])
                         for mix, p in index)
        wide = len(index) > 256
        if wide:
            raw = array.array("H", idx)
            if sys.byteorder == "big":
                raw.byteswap()
            raw = raw.tobytes()
        else:
            raw = bytes(idx)
        return ThemeOptions.MAGIC + struct.pack("<HHHH", width, height, len(index), 1 if wide else 0) + table + zlib.compress(raw, 9)

    @staticmethod
    def swatch_png(colors, width, height):
        """RGBA PNG bytes of a width x height strip: one equal-width block per "#RRGGBB" in colors."""
        row = bytearray(b"\x00")
        for i, color in enumerate(colors):
            block = (i + 1) * width // len(colors) - i * width // len(colors)
            row += (bytes.fromhex(color[1:]) + b"\xff") * block
        return (b"\x89PNG\r\n\x1a\n"
                + ThemeOptions._png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
                + ThemeOptions._png_chunk(b"IDAT", zlib.compress(bytes(row) * height, 6))
                + ThemeOptions._png_chunk(b"IEND", b""))

    @staticmethod
    def swatch_file(colors, width, height, directory):
        """Path of the swatch_png strip for colors in directory, written the first time it's asked for.

        The name comes from the colors and size, so a strip is never stale.
        """
        key = "%s-%dx%d" % ("".join(c[1:].upper() for c in colors), width, height)
        import hashlib
        path = os.path.join(directory, "swatch-%s.png" % hashlib.sha1(key.encode("ascii")).hexdigest()[:16])
        if not os.path.exists(path):
            os.makedirs(directory, exist_ok=True)
            import tempfile
            fd, tmp = tempfile.mkstemp(prefix=".swatch-", suffix=".tmp", dir=directory)
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(ThemeOptions.swatch_png(colors, width, height))
                os.replace(tmp, path)
            except Exception:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
        return path

    # ------------------------------------------------------------- config patch

    _SEGMENT_RE = re.compile(r"(?:[^.\[]|\[[^\]]*\])+")
    _SELECTOR_RE = re.compile(r"^([^\[]+)(?:\[([^=\]]+)=([^\]]*)\])?$")

    @staticmethod
    def set_key_path(data, path, value):
        """Set a dotted path (with name[field=value] list selectors) in parsed JSON.

        A selector applies the rest of the path to every list item that is an object whose
        field equals the string value. The last key is set whenever its parent object exists;
        nothing else is created, and a missing parent is skipped. Returns True if anything was set.
        """
        segments = ThemeOptions._SEGMENT_RE.findall(path)
        if not segments:
            return False
        parsed = []
        for seg in segments:
            m = ThemeOptions._SELECTOR_RE.match(seg)
            if not m:
                return False
            parsed.append(m.groups())
        return ThemeOptions._set_parsed(data, parsed, value)

    @staticmethod
    def _set_parsed(cur, parsed, value):
        if not isinstance(cur, dict):
            return False
        name, field, match = parsed[0]
        if len(parsed) == 1:
            if field is not None:
                return False
            cur[name] = value
            return True
        child = cur.get(name)
        if field is None:
            return ThemeOptions._set_parsed(child, parsed[1:], value)
        if not isinstance(child, list):
            return False
        done = False
        for item in child:
            if isinstance(item, dict) and item.get(field) == match:
                done = ThemeOptions._set_parsed(item, parsed[1:], value) or done
        return done

    @staticmethod
    def _patch_keys(data, key_map, colors, igm=False):
        """configKeys values are role ids; igmKeys values are {"role": id, "suffix": "FF"}."""
        for path, spec in key_map.items():
            if igm:
                if not isinstance(spec, dict):
                    continue
                role = spec.get("role")
                color = colors.get(role) if isinstance(role, str) else None
                suffix = spec.get("suffix")
                if not color or not isinstance(suffix, str) or not ThemeOptions._SUFFIX_RE.match(suffix):
                    continue
                value = color + suffix
            else:
                value = colors.get(spec) if isinstance(spec, str) else None
            if value:
                ThemeOptions.set_key_path(data, path, value)

    @staticmethod
    def _patch_json_file(path, key_map, colors, igm=False):
        data = ThemeOptions._read_json(path)
        if not isinstance(data, dict):
            return False
        before = json.dumps(data, sort_keys=True)
        ThemeOptions._patch_keys(data, key_map, colors, igm)
        if json.dumps(data, sort_keys=True) == before:
            return False
        ThemeOptions._write_atomic(path, json.dumps(data, indent=4, ensure_ascii=False))
        return True

    # -------------------------------------------------------------------- apply

    @staticmethod
    def _safe_dest(theme_dir, rel):
        """Absolute destination under theme_dir, or None when rel escapes it."""
        if not rel or os.path.isabs(rel):
            return None
        norm = os.path.normpath(rel)
        if norm == ".." or norm.startswith(".." + os.sep) or os.path.isabs(norm):
            return None
        root = os.path.realpath(theme_dir)
        dest = os.path.realpath(os.path.join(theme_dir, norm))
        if os.path.commonpath([root, dest]) != root or dest == root:
            return None
        opts = os.path.join(root, "options")
        if dest == opts or dest.startswith(opts + os.sep):
            return None
        return os.path.join(theme_dir, norm)

    @staticmethod
    def _walk_files(base):
        out = []
        for dirpath, _dirs, files in os.walk(base):
            for name in files:
                full = os.path.join(dirpath, name)
                out.append((full, os.path.relpath(full, base)))
        out.sort(key=lambda x: x[1])
        return out

    @staticmethod
    def _copy_atomic(src, dest):
        # No per-file fsync: apply() flushes everything once with os.sync() before applied.json.
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        tmp = dest + ".tmp"
        import shutil
        shutil.copyfile(src, tmp)
        os.replace(tmp, dest)

    _SIZED_FILE_RE = re.compile(r"^config_(\d+x\d+)\.json$")
    _SIZED_DIR_RE = re.compile(r"^(?:skin|icons)_(\d+x\d+)$")

    @staticmethod
    def _sized(name):
        m = ThemeOptions._SIZED_FILE_RE.match(name) or ThemeOptions._SIZED_DIR_RE.match(name)
        return m.group(1) if m else None

    @staticmethod
    def _listdir(path):
        try:
            return os.listdir(path)
        except OSError:
            return []

    @staticmethod
    def shipped_sizes(theme_dir):
        """Sizes ("WxH") the theme ships its own files for under options/; PyUI's resized copies are the rest."""
        opts = ThemeOptions._options_dir(theme_dir)
        shipped = set()
        for name in ThemeOptions._listdir(os.path.join(opts, "templates")):
            m = ThemeOptions._SIZED_DIR_RE.match(name)
            if m and name.startswith("skin_"):
                shipped.add(m.group(1))
        vroot = os.path.join(opts, "variants")
        for vid in ThemeOptions._listdir(vroot):
            for name in ThemeOptions._listdir(os.path.join(vroot, vid)):
                size = ThemeOptions._sized(name)
                if size:
                    shipped.add(size)
        return shipped

    @staticmethod
    def _remove_resized_copies(theme_dir, config_replaced):
        """Delete top-level skin_WxH / icons_WxH of sizes the theme doesn't ship, and config_WxH.json too
        when this apply copied a new top-level config.json.

        PyUI made those once from the old files; it remakes them from the applied ones. A kept
        config_WxH.json already has the new colours (apply patched it) and holds the user's settings.
        Returns the number of paths deleted.
        """
        from themes.theme_reset import ThemeReset
        shipped = ThemeOptions.shipped_sizes(theme_dir)
        removed = 0
        for name in sorted(ThemeOptions._listdir(theme_dir)):
            size = ThemeOptions._sized(name)
            if size is None or size in shipped:
                continue
            if not config_replaced and ThemeOptions._SIZED_FILE_RE.match(name):
                continue
            full = os.path.join(theme_dir, name)
            try:
                if os.path.isdir(full) and not os.path.islink(full):
                    import shutil
                    shutil.rmtree(full)
                else:
                    os.remove(full)
            except OSError as err:
                ThemeOptions._warn("theme options: could not delete resized copy %r: %s" % (name, err))
                continue
            if ThemeOptions._SIZED_FILE_RE.match(name):
                ThemeReset(full).forget()
            removed += 1
        return removed

    @staticmethod
    def apply(theme_dir, progress=None):
        """Make the top-level theme files show selected.json. Returns the number of files written.

        applied.json is written last, so an interrupted apply runs again next time.
        The caller restarts PyUI afterwards.
        """
        from themes.theme_reset import ThemeReset
        manifest = ThemeOptions.load_manifest(theme_dir)
        if manifest is None:
            return 0
        sel = ThemeOptions.read_selected(theme_dir, manifest)
        applied = ThemeOptions.read_applied(theme_dir, manifest)
        opts = ThemeOptions._options_dir(theme_dir)

        # What applied.json says is already on disk need not be written again.
        same_variant = applied is not None and applied["variant"] == sel["variant"]
        same_colors = applied is not None and applied["colors"] == sel["colors"]

        variant_files = []
        if sel["variant"] and not same_variant:
            vdir = os.path.join(opts, "variants", sel["variant"])
            if os.path.isdir(vdir):
                variant_files = ThemeOptions._walk_files(vdir)
        tpl_dir = os.path.join(opts, "templates")
        templates = []
        if os.path.isdir(tpl_dir) and (not same_colors or variant_files):
            templates = [(full, rel) for full, rel in ThemeOptions._walk_files(tpl_dir) if rel.endswith(".tpl")]
        if same_colors:
            # A template output wins over a variant file at the same path, so re-render just those.
            # Case-insensitive, as on the card's FAT/exFAT.
            copied = {os.path.normpath(rel).lower() for _, rel in variant_files}
            templates = [t for t in templates if os.path.normpath(t[1][:-len(".tpl")]).lower() in copied]

        # Until this apply finishes, applied.json must not claim anything: an interrupted apply
        # leaves mixed files, and a missing applied.json makes the next apply do everything.
        try:
            os.remove(os.path.join(opts, "applied.json"))
        except FileNotFoundError:
            pass

        total = len(variant_files) + len(templates) + 1
        done = 0
        written = 0

        def tick():
            nonlocal done
            done += 1
            if progress:
                progress(done, total)

        config_replaced = False
        for src, rel in variant_files:
            dest = ThemeOptions._safe_dest(theme_dir, rel)
            if dest is None:
                ThemeOptions._warn("theme options: skipping unsafe variant path %r" % rel)
            else:
                ThemeOptions._copy_atomic(src, dest)
                written += 1
                name = os.path.normpath(rel)
                if name == "config.json" or ThemeOptions._SIZED_FILE_RE.match(name):
                    ThemeReset(dest).forget()
                config_replaced = config_replaced or os.path.normpath(rel) == "config.json"
            tick()

        role_rgbs = ThemeOptions._role_rgbs(manifest, sel["colors"])
        for src, rel in templates:
            dest = ThemeOptions._safe_dest(theme_dir, rel[:-len(".tpl")])
            if dest is None:
                ThemeOptions._warn("theme options: skipping unsafe template path %r" % rel)
            else:
                try:
                    png = ThemeOptions.render_tpl(src, role_rgbs)
                except (ValueError, OSError) as err:
                    ThemeOptions._warn("theme options: skipping template %r: %s" % (rel, err))
                else:
                    ThemeOptions._write_atomic(dest, png, sync=False)
                    written += 1
            tick()

        colors = ThemeOptions._colors_section(manifest)
        config_keys = colors.get("configKeys") if isinstance(colors.get("configKeys"), dict) else {}
        igm_keys = colors.get("igmKeys") if isinstance(colors.get("igmKeys"), dict) else {}
        if config_keys:
            for name in sorted(os.listdir(theme_dir)):
                if name.startswith("config") and name.endswith(".json"):
                    if ThemeOptions._patch_json_file(os.path.join(theme_dir, name), config_keys, sel["colors"]):
                        written += 1
        igm_path = os.path.join(theme_dir, "igm.json")
        if igm_keys and os.path.isfile(igm_path):
            if ThemeOptions._patch_json_file(igm_path, igm_keys, sel["colors"], igm=True):
                written += 1
        tick()

        written += ThemeOptions._remove_resized_copies(theme_dir, config_replaced)

        if hasattr(os, "sync"):
            os.sync()
        ThemeOptions._write_atomic(os.path.join(opts, "applied.json"), json.dumps(sel, indent=4))
        return written
