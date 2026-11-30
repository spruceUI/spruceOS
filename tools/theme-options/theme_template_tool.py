#!/usr/bin/env python3
"""Make theme options palette templates (.tpl) from a theme's PNGs.

Paint the images in the default palette. Every pixel whose colour is a role's default colour
(or a --shade of one) follows the palette; every other pixel stays as it is. Each template is
rendered back with the default palette and must equal its PNG exactly.

--colours lists a theme's colours (to choose roles from), and --check checks a whole theme
against the theme options contract.

Standard library only, Python 3.8+. See theme-options-authoring.md in this folder.
"""
import argparse
import array
import collections
import copy
import concurrent.futures
import concurrent.futures.process
import fnmatch
import json
import os
import re
import struct
import sys
import tempfile
import time
import zlib

# The device module is in App/PyUI/main-ui; the repo root is two levels above this tool's folder.
_MAIN_UI = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "App", "PyUI", "main-ui")
if _MAIN_UI not in sys.path:
    sys.path.insert(0, _MAIN_UI)
from themes.theme_options import ThemeOptions as to  # noqa: E402

TARGETS = {"white": 1, "black": 2}
_REMAKE = "re-save it as an 8-bit RGBA PNG (not interlaced)"


class ToolError(Exception):
    pass


# ------------------------------------------------------------------ PNG reader

def _add(a, b, n):
    """Bytewise (a + b) mod 256 of two n-byte big-endian ints, without carries between bytes."""
    low = int.from_bytes(b"\x7f" * n, "big")
    return ((a & low) + (b & low)) ^ ((a ^ b) & ~low & ((1 << (8 * n)) - 1))


def _unfilter(raw, width, height, bpp):
    stride = width * bpp
    out = bytearray()
    prev = bytes(stride)
    pos = 0
    for _ in range(height):
        kind = raw[pos]
        line = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        if kind == 1:  # Sub: per-channel prefix sum, by doubling
            x = int.from_bytes(line, "big")
            step = bpp
            while step < stride:
                x = _add(x, x >> (8 * step), stride)
                step *= 2
            line = bytearray(x.to_bytes(stride, "big"))
        elif kind == 2:  # Up
            line = bytearray(_add(int.from_bytes(line, "big"), int.from_bytes(prev, "big"), stride)
                             .to_bytes(stride, "big"))
        elif kind == 3:  # Average
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif kind == 4:  # Paeth
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif kind != 0:
            raise ToolError("bad PNG filter type %d" % kind)
        out += line
        prev = line
    return bytes(out)


def read_png(path, name=None):
    """(width, height, RGBA bytes) of a non-interlaced 8-bit greyscale, grey+alpha, RGB, RGBA or palette PNG.

    name names the file in errors (default: path).
    """
    name = path if name is None else name
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as err:
        raise ToolError("%s: can't read it: %s" % (name, err.strerror or err))
    return read_png_bytes(data, name)


def read_png_bytes(data, path):
    """read_png for PNG bytes; path names the file in errors."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ToolError("%s: not a PNG" % path)
    pos, idat, plte, trns, header = 8, [], b"", None, None
    while pos + 8 <= len(data):
        (n,) = struct.unpack_from(">I", data, pos)
        kind = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + n]
        pos += 12 + n
        if kind == b"IHDR":
            if len(payload) < 13:
                raise ToolError("%s: corrupt PNG header" % path)
            header = struct.unpack(">IIBBBBB", payload[:13])
        elif kind == b"PLTE":
            plte = payload
        elif kind == b"tRNS":
            trns = payload
        elif kind == b"IDAT":
            idat.append(payload)
        elif kind == b"IEND":
            break
    if header is None:
        raise ToolError("%s: no PNG header" % path)
    w, h, depth, ctype, _comp, _filt, interlace = header
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if depth != 8 or interlace != 0 or channels is None:
        raise ToolError("%s: %d-bit colour type %d%s PNGs aren't supported; %s"
                        % (path, depth, ctype, ", interlaced," if interlace else "", _REMAKE))
    try:
        raw = zlib.decompress(b"".join(idat))
    except zlib.error:
        raise ToolError("%s: corrupt PNG data" % path)
    if len(raw) != h * (w * channels + 1):
        raise ToolError("%s: PNG data has the wrong size" % path)
    px = _unfilter(raw, w, h, channels)
    if ctype == 6:
        return w, h, px
    out = bytearray(w * h * 4)
    if ctype == 3:
        if not plte or max(px, default=0) >= len(plte) // 3:
            raise ToolError("%s: palette PNG with a missing or too short palette; %s" % (path, _REMAKE))
        tables = [bytearray(256) for _ in range(4)]
        for i in range(min(256, len(plte) // 3)):
            tables[0][i], tables[1][i], tables[2][i] = plte[3 * i:3 * i + 3]
            tables[3][i] = trns[i] if trns is not None and i < len(trns) else 255
        for c in range(4):
            out[c::4] = px.translate(bytes(tables[c]))
        return w, h, bytes(out)
    if ctype == 2:
        for c in range(3):
            out[c::4] = px[c::3]
        out[3::4] = b"\xff" * (w * h)
        key = bytes(trns[1::2]) if trns is not None and len(trns) == 6 else None
    else:  # greyscale, with or without alpha
        grey = px[0::channels]
        for c in range(3):
            out[c::4] = grey
        out[3::4] = px[1::2] if ctype == 4 else b"\xff" * (w * h)
        key = bytes(trns[1:2]) * 3 if ctype == 0 and trns is not None and len(trns) == 2 else None
    if key is not None:  # tRNS: pixels of this one colour are transparent
        for i in range(0, len(out), 4):
            if out[i:i + 3] == key:
                out[i + 3] = 0
    return w, h, bytes(out)


# ------------------------------------------------------------------- key colours

def _load_manifest(path, name=None):
    """The parsed manifest at path; name names it in errors (default: path)."""
    name = path if name is None else name
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as err:
        raise ToolError("can't read manifest %s: %s" % (name, getattr(err, "strerror", None) or err))
    if not isinstance(data, dict) or data.get("formatVersion") != to.FORMAT_VERSION:
        raise ToolError("%s isn't a formatVersion %d manifest" % (name, to.FORMAT_VERSION))
    return data


def _hex(rgb):
    return "#%02X%02X%02X" % rgb


# rgbs: the default palette's colour per role slot; mixes: {rgb: RoleMix with alpha 0} per role and shade;
# clashes: {rgb: "role a and role b share #RRGGBB"} for colours two keys share, which match nothing;
# labels: {"#RRGGBB": "role a"} for the other keys.
Keys = collections.namedtuple("Keys", "rgbs mixes clashes palette labels")


def key_colours(manifest, shades=()):
    """The Keys of the default palette's roles and of shades, a list of (role id, target, t).

    Two keys sharing a colour aren't an error here: only an image that uses that colour is.
    """
    slots = to._role_slots(manifest)
    if not any(slots):
        raise ToolError("the manifest has no colors.roles")
    default = to.default_selection(manifest)
    if default["palette"] is None:
        raise ToolError("the manifest's colors.defaultPalette isn't one of its palettes")
    rgbs = to._role_rgbs(manifest, default["colors"])
    keys = {}  # rgb -> (label, RoleMix)
    clashes = {}

    def add(label, mix, rgb):
        if rgb in keys:
            clashes.setdefault(rgb, [keys[rgb][0]]).append(label)
        else:
            keys[rgb] = (label, mix)

    for i, role in enumerate(slots):
        if role in default["colors"]:
            add("role %s" % role, to.RoleMix(0, i, 0, 0), rgbs[i])
    for role, target, t in dict.fromkeys(shades):  # the same --shade twice is one shade
        if role not in slots:
            raise ToolError("--shade: %r isn't a role" % role)
        i = slots.index(role)
        if role not in default["colors"]:
            raise ToolError("--shade: role %r has no colour in the default palette" % role)
        rgb = to._resolve_entries([(255, 1, i, target, t, 0, 0, 0)], rgbs)[0][:3]
        add("shade %s:%s:%d" % (role, "white" if target == 1 else "black", t), to.RoleMix(0, i, target, t), rgb)
    mixes = {rgb: mix for rgb, (_label, mix) in keys.items() if rgb not in clashes}
    clashes = {rgb: "%s share %s" % (" and ".join(labels), _hex(rgb)) for rgb, labels in clashes.items()}
    labels = {_hex(rgb): label for rgb, (label, _m) in keys.items() if rgb not in clashes}
    return Keys(rgbs, mixes, clashes, default["palette"], labels)


def make_template(path, keys, need_keys=True, name=None):
    """(template bytes, whether any pixel has a key colour) for one PNG, verified by rendering it back.

    The bytes are None when no pixel has a key colour, unless need_keys is false: then the
    template draws the image as it is. A pixel of a colour two keys share is an error.
    name names the PNG in errors (default: path).
    """
    name = path if name is None else name
    w, h, rgba = read_png(path, name)
    px = array.array("I")
    px.frombytes(rgba)
    lookup = {}
    found = False
    for v in set(px):
        r, g, b, a = v.to_bytes(4, sys.byteorder)
        if a and (r, g, b) in keys.clashes:
            raise ToolError("%s: ambiguous key colour in the default palette %r: %s, and this image uses it. "
                            "A pixel of a shared colour can't tell which to follow; make the default palette's "
                            "colours distinct (or drop the --shade)." % (name, keys.palette, keys.clashes[(r, g, b)]))
        mix = keys.mixes.get((r, g, b)) if a else None  # a fully transparent pixel stays as it is
        if mix is None:
            lookup[v] = (r, g, b, a)
        else:
            lookup[v] = mix._replace(alpha=a)
            found = True
    if not found and need_keys:
        return None, False
    data = to.encode_tpl(w, h, [lookup[v] for v in px])
    fd, tmp = tempfile.mkstemp(suffix=".tpl")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        rendered = read_png_bytes(to.render_tpl(tmp, keys.rgbs), name)
    finally:
        os.remove(tmp)
    if rendered != (w, h, rgba):
        raise ToolError("%s: the template doesn't render back to the PNG (a bug in this tool)" % name)
    return data, found


def _log_keys(keys, log, colours=True):
    """The colours to paint, so nobody computes a shade by hand; and the shared ones, which can't be used."""
    for colour, label in sorted(keys.labels.items(), key=lambda x: x[1]) if colours else ():
        log("key %s: %s" % (colour, label))
    for clash in keys.clashes.values():
        log("note: %s, so an image that uses that colour is an error" % clash)


# ------------------------------------------------------------------------ modes

def _write(path, data, dry_run):
    """'written' or 'unchanged'."""
    try:
        with open(path, "rb") as fh:
            if fh.read() == data:
                return "unchanged"
    except OSError:
        pass
    if not dry_run:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
    return "written"


def _files(base):
    out = []
    for dirpath, _dirs, names in os.walk(base):
        for name in names:
            out.append(os.path.relpath(os.path.join(dirpath, name), base))
    return out


def _variant_rels(theme_dir):
    """Every variant's file paths, normalised and lower case (the card's FAT/exFAT ignores case)."""
    vroot = os.path.join(theme_dir, "options", "variants")
    out = set()
    for vid in sorted(to._listdir(vroot)):
        if os.path.isdir(os.path.join(vroot, vid)):
            out.update(os.path.normpath(r).lower() for r in _files(os.path.join(vroot, vid)))
    return out


def _excluded(rel, excludes):
    """Whether a theme-relative path matches an --exclude glob (fnmatch, case-insensitive, / separators)."""
    rel = rel.replace(os.sep, "/").lower()
    return any(fnmatch.fnmatchcase(rel, pat.lower()) for pat in excludes)


def _scan(theme_dir, excludes=()):
    """The PNGs a theme run looks at: (rels, excluded rels, {size: its top-level folders} of unshipped sizes,
    notes for the --exclude globs that matched nothing).

    rels are every PNG under the top-level skin*/ and icons*/ of shipped (or unsized) folders, sorted.
    """
    shipped = to.shipped_sizes(theme_dir)
    rels, excluded = [], []
    unshipped = {}  # size -> its top-level folders
    try:
        tops = sorted(os.listdir(theme_dir))
    except OSError as err:
        raise ToolError("can't list the theme folder %s: %s" % (theme_dir, err))
    for top in tops:
        if not top.startswith(("skin", "icons")) or not os.path.isdir(os.path.join(theme_dir, top)):
            continue
        size = to._sized(top)
        if size and size not in shipped:
            # A template there would mark the size as shipped and freeze PyUI's scaled copy.
            unshipped.setdefault(size, []).append(top + "/")
            continue
        for r in _files(os.path.join(theme_dir, top)):
            if r.lower().endswith(".png"):
                rel = os.path.join(top, r)
                (excluded if _excluded(rel, excludes) else rels).append(rel)
    notes = ["note: --exclude %r matched nothing" % pat for pat in dict.fromkeys(excludes)
             if not any(_excluded(rel, [pat]) for rel in excluded)]
    return sorted(rels), sorted(excluded), unshipped, notes


def _log_unshipped(unshipped, log):
    for size, tops in sorted(unshipped.items()):
        log("note: %s isn't a size the theme ships, so %s look%s like PyUI's scaled cop%s and get%s no templates; "
            "delete %s, or mark %s as shipped first (tools/theme-options/theme-options-authoring.md, Screen sizes)"
            % (size, " and ".join(tops), "s" if len(tops) == 1 else "", "y" if len(tops) == 1 else "ies",
               "s" if len(tops) == 1 else "", "it" if len(tops) == 1 else "them", size))


def run_theme(theme_dir, shades=(), dry_run=False, log=print, excludes=()):
    """Make templates for a theme's skin*/ and icons*/ PNGs. Returns {status: [rel, ...]}."""
    opts = os.path.join(theme_dir, "options")
    keys = key_colours(_load_manifest(os.path.join(opts, "manifest.json"), "options/manifest.json"), shades)
    _log_keys(keys, log, colours=dry_run)
    variant_rels = _variant_rels(theme_dir)
    result = {"written": [], "unchanged": [], "skipped": [], "noRoleColours": [], "stale": [], "errors": [],
              "unshippedSizes": [], "excluded": [], "notes": []}
    rels, excluded, unshipped, notes = _scan(theme_dir, excludes)
    result["unshippedSizes"] = sorted(unshipped)
    _log_unshipped(unshipped, log)
    for note in notes:
        result["notes"].append(note)
        log(note)
    for rel in excluded:
        result["excluded"].append(rel)
        if os.path.exists(os.path.join(opts, "templates", rel + ".tpl")):
            result["stale"].append(rel)
            log("stale: %s is excluded but options/templates/%s.tpl exists (not deleted)" % (rel, rel))
    verb = "would write" if dry_run else "wrote"
    for rel in rels:
        tpl = os.path.join(opts, "templates", rel + ".tpl")
        if os.path.normpath(rel).lower() in variant_rels:
            result["skipped"].append(rel)
            log("skipped %s: it's a variant file, and a template at that path would override every variant's file"
                % rel)
            if os.path.exists(tpl):
                result["stale"].append(rel)
                log("stale: options/templates/%s.tpl overrides every variant's %s; delete it" % (rel, rel))
            continue
        try:
            data, _found = make_template(os.path.join(theme_dir, rel), keys, name=rel.replace(os.sep, "/"))
        except ToolError as err:
            result["errors"].append({"path": rel, "message": str(err)})
            log("error: %s" % err)
            continue
        if data is None:
            result["noRoleColours"].append(rel)
            if os.path.exists(tpl):
                result["stale"].append(rel)
                log("stale: %s has no role colours but options/templates/%s.tpl exists (not deleted)" % (rel, rel))
            continue
        status = _write(tpl, data, dry_run)
        result[status].append(rel)
        if status == "written":
            log("%s options/templates/%s.tpl" % (verb, rel))
    result["stale"].sort()
    log("%s %d, unchanged %d, skipped %d (variant files), %d without role colours, %d stale templates, "
        "%d errors, %d unshipped sizes skipped, %d excluded" % (
            verb, len(result["written"]), len(result["unchanged"]), len(result["skipped"]),
            len(result["noRoleColours"]), len(result["stale"]), len(result["errors"]),
            len(result["unshippedSizes"]), len(result["excluded"])))
    return result


# ------------------------------------------------------------------- colour listing

_COLOUR_RE = re.compile(r"^#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?$")


def _json_colours(value, path=""):
    """(key path, value) of every "#RRGGBB" / "#RRGGBBAA" string in parsed JSON, in the manifest's path
    syntax. A list item is reached only when it's an object with a string "type" (name[type=value]);
    a key the syntax can't spell (".", "[" or "]" in it) is skipped."""
    out = []
    if isinstance(value, dict):
        for key, child in value.items():
            if not key or any(c in key for c in ".[]"):
                continue
            sub = path + "." + key if path else key
            if isinstance(child, list):
                for item in child:
                    kind = item.get("type") if isinstance(item, dict) else None
                    if isinstance(kind, str) and kind and not any(c in kind for c in "]="):
                        out += _json_colours(item, "%s[type=%s]" % (sub, kind))
            elif isinstance(child, str):
                if _COLOUR_RE.match(child):
                    out.append((sub, child))
            else:
                out += _json_colours(child, sub)
    return list(dict.fromkeys(out))  # two items of one type give the same path


def _image_colours(item):
    """({(r, g, b): pixel count} of a PNG's pixels with alpha > 0, None), or (None, error message).

    item is (path, the name for errors).
    """
    try:
        _w, _h, rgba = read_png(*item)
    except ToolError as err:
        return None, str(err)
    px = array.array("I")
    px.frombytes(rgba)
    per = collections.Counter()
    for v, n in collections.Counter(px).items():
        r, g, b, a = v.to_bytes(4, sys.byteorder)
        if a:
            per[(r, g, b)] += n
    return dict(per), None


_POOL_MIN = 8  # fewer images aren't worth starting worker processes for


def _map_images(func, items):
    """func over items, in order; in worker processes when there are enough images and several CPUs,
    and in this process when workers can't be started."""
    cpus = os.cpu_count() or 1
    if len(items) >= _POOL_MIN and cpus > 1:
        try:
            with concurrent.futures.ProcessPoolExecutor(max_workers=min(cpus, len(items))) as pool:
                return list(pool.map(func, items, chunksize=max(1, len(items) // (4 * cpus))))
        except (OSError, ImportError, NotImplementedError, concurrent.futures.process.BrokenProcessPool):
            pass
    return [func(item) for item in items]


def list_colours(theme_dir, shades=(), excludes=(), limit=50):
    """The colours of the PNGs a theme run would process, and the colour strings of config.json and igm.json.

    A dict: "images", "excluded", "unshippedSizes", "distinct", "colours" (at most limit, 0 = all, most pixels
    first: "colour", "pixels", "images", "samples", "keysTo"), "configColours" ("file", "path", "value",
    "keysTo"), "errors" ("path", "message": images that can't be read) and "notes".
    """
    notes, errors = [], []
    labels, clashes, manifest = {}, {}, None
    mpath = os.path.join(theme_dir, "options", "manifest.json")
    if os.path.isfile(mpath):
        try:
            manifest = _load_manifest(mpath, "options/manifest.json")
            keys = key_colours(manifest, shades)
            labels = keys.labels
            clashes = {_hex(rgb): text for rgb, text in keys.clashes.items()}
        except ToolError as err:
            notes.append("note: colours aren't matched to roles: %s" % err)
    variant_rels = _variant_rels(theme_dir)
    rels, excluded, unshipped, exclude_notes = _scan(theme_dir, excludes)
    _log_unshipped(unshipped, notes.append)
    notes += exclude_notes
    rels = [rel for rel in rels if os.path.normpath(rel).lower() not in variant_rels]
    pixels = collections.Counter()
    images = collections.Counter()
    samples = collections.defaultdict(list)
    count = 0
    for rel, (per, err) in zip(rels, _map_images(_image_colours, [(os.path.join(theme_dir, r), r.replace(os.sep, "/"))
                                                           for r in rels])):
        if per is None:
            errors.append({"path": rel.replace(os.sep, "/"), "message": err})
            continue
        count += 1
        for rgb, n in per.items():
            pixels[rgb] += n
            images[rgb] += 1
            if len(samples[rgb]) < 3:
                samples[rgb].append(rel.replace(os.sep, "/"))
    order = sorted(pixels, key=lambda rgb: (-pixels[rgb], rgb))
    shown = order if not limit else order[:limit]
    colours = []
    for rgb in shown:
        h = _hex(rgb)
        colours.append({"colour": h, "pixels": pixels[rgb], "images": images[rgb], "samples": samples[rgb],
                        "keysTo": labels.get(h) or ("ambiguous: %s" % clashes[h] if h in clashes else None)})
    colors = to._colors_section(manifest) if manifest else {}
    config_colours = []
    for name, map_key in (("config.json", "configKeys"), ("igm.json", "igmKeys")):
        data = to._read_json(os.path.join(theme_dir, name))
        key_map = colors.get(map_key) if isinstance(colors.get(map_key), dict) else {}
        for path, value in _json_colours(data) if isinstance(data, dict) else ():
            spec = key_map.get(path)
            role = spec.get("role") if isinstance(spec, dict) else spec
            config_colours.append({"file": name, "path": path, "value": value,
                                   "keysTo": "role %s" % role if isinstance(role, str) else None})
    return {"images": count, "excluded": excluded, "unshippedSizes": sorted(unshipped), "distinct": len(order),
            "colours": colours, "configColours": config_colours, "errors": errors, "notes": notes}


def _print_colours(report, out=print):
    for note in report["notes"]:
        out(note)
    for err in report["errors"]:
        out("error: %s" % err["message"])
    out("%d distinct colours in %d images (%d excluded), most pixels first:"
        % (report["distinct"], report["images"], len(report["excluded"])))
    for c in report["colours"]:
        out("%s  %9d px  %5d images  %se.g. %s" % (c["colour"], c["pixels"], c["images"],
                                                   "-> %-24s " % c["keysTo"] if c["keysTo"] else "",
                                                   ", ".join(c["samples"])))
    rest = report["distinct"] - len(report["colours"])
    if rest:
        out("... %d more (--limit 0 lists all)" % rest)
    out("%d colour values in config.json and igm.json:" % len(report["configColours"]))
    for c in report["configColours"]:
        out(("%-11s %-45s %-10s%s" % (c["file"], c["path"], c["value"],
                                      "  -> %s" % c["keysTo"] if c["keysTo"] else "")).rstrip())


# ------------------------------------------------------------------- check

_SET = object()  # what set_key_path writes into a copy, to find where it wrote
_MISSING = object()  # a key that didn't exist before


def _valid_path(path):
    """Whether set_key_path can parse a key path (its last segment can't be a list selector)."""
    matches = [to._SELECTOR_RE.match(seg) for seg in to._SEGMENT_RE.findall(path)] if isinstance(path, str) else []
    return bool(matches) and all(matches) and matches[-1].group(2) is None


def _old_values(old, new):
    """The values of old at every place new holds _SET (_MISSING where old had no such key).

    new is a copy of old in which set_key_path set keys, so both have the same shape otherwise.
    """
    if new is _SET:
        return [old]
    out = []
    if isinstance(new, dict):
        for key, child in new.items():
            out += _old_values(old.get(key, _MISSING) if isinstance(old, dict) else _MISSING, child)
    elif isinstance(new, list):
        for before, child in zip(old if isinstance(old, list) else [], new):
            out += _old_values(before, child)
    return out


def _reached(data, path):
    """The current values at every place the device's set_key_path sets path in data; [] when it sets nothing."""
    changed = copy.deepcopy(data)
    if not to.set_key_path(changed, path, _SET):
        return []
    return _old_values(data, changed)


def _check_manifest(m, add):
    """Contract checks of a formatVersion 1 manifest. Returns whether its colors section is usable."""
    where = "options/manifest.json"
    if "colors" not in m and "variants" not in m:
        add("warning", where, "it has neither colors nor variants, so it changes nothing")
    colors_ok = False
    if "colors" in m:
        c = m["colors"]
        if not isinstance(c, dict):
            add("error", where, "colors isn't an object")
            c = {}
        roles = c.get("roles")
        ids = []
        if not isinstance(roles, list) or not roles:
            add("error", where, "colors.roles isn't a non-empty list")
        else:
            for i, r in enumerate(roles):
                if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not r["id"]:
                    add("error", where, "colors.roles[%d] has no string id" % i)
                    continue
                if "name" in r and not isinstance(r["name"], str):
                    add("error", where, "colors.roles[%d] (%s): name isn't a string" % (i, r["id"]))
                if r["id"] in ids:
                    add("error", where, "role id %r is used twice" % r["id"])
                ids.append(r["id"])
        palettes = c.get("palettes")
        names = []
        if not isinstance(palettes, list) or not palettes:
            add("error", where, "colors.palettes isn't a non-empty list")
        else:
            for i, p in enumerate(palettes):
                if not isinstance(p, dict) or not isinstance(p.get("name"), str) or not p["name"]:
                    add("error", where, "colors.palettes[%d] has no string name" % i)
                    continue
                if p["name"] in names:
                    add("error", where, "palette name %r is used twice" % p["name"])
                names.append(p["name"])
                if not isinstance(p.get("colors"), dict):
                    add("error", where, "palette %r: colors isn't an object" % p["name"])
                    continue
                for role in ids:
                    if not to.clean_hex(p["colors"].get(role)):
                        add("error", where, "palette %r: role %r isn't a #RRGGBB colour (got %r)"
                            % (p["name"], role, p["colors"].get(role)))
        if c.get("defaultPalette") not in names or not isinstance(c.get("defaultPalette"), str):
            add("error", where, "colors.defaultPalette %r isn't one of the palettes" % (c.get("defaultPalette"),))
        for key in ("configKeys", "igmKeys"):
            if key in c and not isinstance(c[key], dict):
                add("error", where, "colors.%s isn't an object" % key)
        colors_ok = bool(ids)
    if "variants" in m:
        v = m["variants"]
        if not isinstance(v, dict):
            add("error", where, "variants isn't an object")
            v = {}
        vlist = v.get("list")
        ids = []
        if not isinstance(vlist, list) or not vlist:
            add("error", where, "variants.list isn't a non-empty list")
        else:
            for i, item in enumerate(vlist):
                if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
                    add("error", where, "variants.list[%d] has no string id" % i)
                    continue
                if "name" in item and not isinstance(item["name"], str):
                    add("error", where, "variants.list[%d] (%s): name isn't a string" % (i, item["id"]))
                if item["id"] in ids:
                    add("error", where, "variant id %r is used twice" % item["id"])
                ids.append(item["id"])
        if v.get("default") not in ids or not isinstance(v.get("default"), str):
            add("error", where, "variants.default %r isn't one of variants.list" % (v.get("default"),))
    return colors_ok


def _key_maps(manifest, add):
    """[(map key, path, role, suffix)] of the valid configKeys and igmKeys entries; the rest are errors."""
    colors = to._colors_section(manifest)
    role_ids = set(to._role_ids(manifest))
    out = []
    for map_key, igm in (("configKeys", False), ("igmKeys", True)):
        key_map = colors.get(map_key)
        for path, spec in key_map.items() if isinstance(key_map, dict) else ():
            label = "colors.%s %r" % (map_key, path)
            if igm and not isinstance(spec, dict):
                add("error", "options/manifest.json", "%s isn't {\"role\": ..., \"suffix\": ...}" % label)
                continue
            role, suffix = (spec.get("role"), spec.get("suffix")) if igm else (spec, "")
            if not isinstance(role, str) or role not in role_ids:
                add("error", "options/manifest.json", "%s: %r isn't a role" % (label, role))
            elif igm and (not isinstance(suffix, str) or not to._SUFFIX_RE.match(suffix)):
                add("error", "options/manifest.json", "%s: suffix %r isn't two hex digits" % (label, suffix))
            elif not _valid_path(path):
                add("error", "options/manifest.json", "%s isn't a valid key path" % label)
            else:
                out.append((map_key, path, role, suffix))
    return out


def _json_files(folder, names, where, add):
    """{name: parsed object} of the files in folder; one that isn't a JSON object is an error."""
    out = {}
    for name in names:
        data = to._read_json(os.path.join(folder, name))
        if not isinstance(data, dict):
            add("error", where + name, "isn't a JSON object, so apply can't patch it")
        else:
            out[name] = data
    return out


def _configs(folder, names):
    return [n for n in names if n.startswith("config") and n.endswith(".json")
            and os.path.isfile(os.path.join(folder, n))]


def _check_keys(theme_dir, manifest, default, add):
    entries = _key_maps(manifest, add)
    shipped = to.shipped_sizes(theme_dir)
    configs = [n for n in _configs(theme_dir, sorted(to._listdir(theme_dir)))
               if n == "config.json" or (to._sized(n) and to._sized(n) in shipped)]
    igm = os.path.isfile(os.path.join(theme_dir, "igm.json"))
    if any(e[0] == "igmKeys" for e in entries) and not igm:
        add("warning", "igm.json", "colors.igmKeys is set but there's no igm.json")
    files = {"configKeys": _json_files(theme_dir, configs, "", add) if any(e[0] == "configKeys" for e in entries)
             else {},
             "igmKeys": _json_files(theme_dir, ["igm.json"], "", add) if igm and any(e[0] == "igmKeys" for e in entries)
             else {}}
    for map_key, path, role, suffix in entries:
        label = "colors.%s %r" % (map_key, path)
        want = default["colors"].get(role)
        for name, data in files[map_key].items():
            reached = _reached(data, path)
            if not reached:
                add("warning", name, "%s resolves nowhere (a parent is missing), so the device skips it" % label)
            for value in reached:
                if value is _MISSING:
                    add("error", name, "%s: the key is missing; apply adds it, so the shipped file doesn't "
                                       "show the default palette" % label)
                elif want and (not isinstance(value, str) or value.upper() != (want + suffix).upper()):
                    add("error", name, "%s is %r, not the default palette's %s%s (role %s)"
                        % (label, value, want, suffix, role))
    # A variant's config*.json and igm.json replace the top-level ones before apply patches them.
    vroot = os.path.join(theme_dir, "options", "variants")
    for vid in to._variant_ids(manifest):
        vdir = os.path.join(vroot, vid)
        where = "options/variants/%s/" % vid
        names = sorted(to._listdir(vdir))
        vfiles = {"configKeys": _json_files(vdir, _configs(vdir, names), where, add),
                  "igmKeys": _json_files(vdir, ["igm.json"], where, add) if "igm.json" in names else {}}
        for map_key, path, role, suffix in entries:
            for name, data in vfiles[map_key].items():
                if not _reached(data, path):
                    add("warning", where + name, "colors.%s %r resolves nowhere (a parent is missing), so this "
                                                 "variant never recolours it" % (map_key, path))


def _check_templates(theme_dir, manifest, default, add):
    tdir = os.path.join(theme_dir, "options", "templates")
    role_rgbs = to._role_rgbs(manifest, default["colors"])
    variant_rels = _variant_rels(theme_dir)
    shipped = to.shipped_sizes(theme_dir)
    for full, rel in to._walk_files(tdir):
        where = "options/templates/" + rel.replace(os.sep, "/")
        if not rel.endswith(".tpl"):
            add("warning", where, "isn't a .tpl, so apply ignores it")
            continue
        out_rel = rel[:-len(".tpl")]
        dest = to._safe_dest(theme_dir, out_rel)
        if dest is None:
            add("error", where, "its output path is outside the theme or under options/")
            continue
        size = to._sized(os.path.normpath(out_rel).split(os.sep)[0])
        if size and size not in shipped:
            add("error", where, "%s isn't a shipped size, so apply renders this and then deletes it" % size)
        if os.path.normpath(out_rel).lower() in variant_rels:
            add("warning", where, "it's at a variant file's path, so it overrides every variant's file")
        try:
            got = to.render_rgba(full, role_rgbs)
        except (ValueError, OSError) as err:
            add("error", where, "can't be decoded: %s" % str(err).replace(full, where))
            continue
        if not os.path.isfile(dest):
            add("error", where, "the top-level %s doesn't exist, so apply adds a file the shipped theme lacks"
                % out_rel.replace(os.sep, "/"))
            continue
        try:
            top = read_png(dest, out_rel.replace(os.sep, "/"))
        except ToolError as err:
            add("error", out_rel.replace(os.sep, "/"), str(err))
            continue
        if got != top:
            if got[:2] != top[:2]:
                detail = "it is %dx%d, the PNG %dx%d" % (got[0], got[1], top[0], top[1])
            else:
                a, b = array.array("I", got[2]), array.array("I", top[2])
                detail = "%d of %d pixels differ" % (sum(1 for x, y in zip(a, b) if x != y), len(a))
            add("error", where, "stale template: rendering it with the default palette doesn't give the "
                                "top-level %s (%s); run the tool again" % (out_rel.replace(os.sep, "/"), detail))


def _check_variants(theme_dir, manifest, add):
    vroot = os.path.join(theme_dir, "options", "variants")
    ids = to._variant_ids(manifest)
    if not ids:
        if os.path.isdir(vroot):
            add("warning", "options/variants", "the manifest has no variants, so apply never copies these")
        return
    for name in sorted(to._listdir(vroot)):
        if name not in ids and os.path.isdir(os.path.join(vroot, name)):
            add("warning", "options/variants/%s" % name, "isn't a variant in the manifest, so apply never copies it")
    files = {}
    for vid in ids:
        vdir = os.path.join(vroot, vid)
        files[vid] = {}
        if not os.path.isdir(vdir):
            add("error", "options/variants/%s" % vid, "the variant's folder is missing")
            continue
        for full, rel in to._walk_files(vdir):
            files[vid][os.path.normpath(rel).lower()] = (full, rel)
    every = set()
    for f in files.values():
        every.update(f)
    for vid in ids:
        for key in sorted(every - set(files[vid])):
            other = next(f[key][1] for f in files.values() if key in f)
            add("error", "options/variants/%s/%s" % (vid, other.replace(os.sep, "/")),
                "missing: other variants have it, so the previous variant's file would stay")
        for key, (full, rel) in sorted(files[vid].items()):
            if to._safe_dest(theme_dir, rel) is None:
                add("error", "options/variants/%s/%s" % (vid, rel.replace(os.sep, "/")),
                    "its path is outside the theme or under options/")
    default = to.default_selection(manifest)["variant"]
    for key, (full, rel) in sorted(files.get(default, {}).items()):
        top = os.path.join(theme_dir, rel)
        where = "options/variants/%s/%s" % (default, rel.replace(os.sep, "/"))
        try:
            with open(full, "rb") as a, open(top, "rb") as b:
                same = a.read() == b.read()
        except OSError:
            add("error", where, "the top-level %s is missing; it must show the default variant"
                % rel.replace(os.sep, "/"))
            continue
        if not same:
            add("error", where, "differs from the top-level %s, which must show the default variant"
                % rel.replace(os.sep, "/"))


def check_theme(theme_dir):
    """[(level, theme-relative path, message)] of everything in a theme that breaks the theme options contract."""
    findings = []

    def add(level, where, message):
        findings.append((level, where, message))

    opts = os.path.join(theme_dir, "options")
    mpath = os.path.join(opts, "manifest.json")
    if not os.path.isfile(mpath):
        add("error", "options/manifest.json", "missing")
        return findings
    try:
        with open(mpath, "r", encoding="utf-8") as fh:
            manifest = json.load(fh)
    except (OSError, ValueError) as err:
        add("error", "options/manifest.json", "isn't valid JSON: %s" % err)
        return findings
    if not isinstance(manifest, dict) or manifest.get("formatVersion") != to.FORMAT_VERSION:
        add("error", "options/manifest.json", "isn't a formatVersion %d object, so the device ignores the theme's "
                                              "options" % to.FORMAT_VERSION)
        return findings
    colors_ok = _check_manifest(manifest, add)
    default = to.default_selection(manifest)

    apath = os.path.join(opts, "applied.json")
    if not os.path.isfile(apath):
        add("error", "options/applied.json", "missing; ship it with the defaults")
    else:
        applied = to._read_json(apath)
        if not isinstance(applied, dict):
            add("error", "options/applied.json", "isn't a JSON object")
        elif to.normalize(manifest, applied) != default:
            add("error", "options/applied.json", "doesn't hold the defaults %s, so the device would think the "
                                                 "shipped files show something else" % json.dumps(default))
    if os.path.exists(os.path.join(opts, "selected.json")):
        add("warning", "options/selected.json", "a user's choice: never ship it")

    if colors_ok:
        _check_keys(theme_dir, manifest, default, add)
    if os.path.isdir(os.path.join(opts, "templates")):
        _check_templates(theme_dir, manifest, default, add)
    _check_variants(theme_dir, manifest, add)

    shipped = to.shipped_sizes(theme_dir)
    for name in sorted(to._listdir(theme_dir)):
        size = to._sized(name)
        if size and size not in shipped:
            if os.path.isdir(os.path.join(theme_dir, name)):
                add("warning", name + "/", "%s isn't a shipped size, so this looks like PyUI's scaled copy; apply "
                                           "deletes it. Delete it before shipping, or mark the size as shipped" % size)
            else:
                add("warning", name, "%s isn't a shipped size, so this looks like PyUI's copy; it holds a stale scale "
                                     "of config.json and is only deleted when a variant replaces config.json. Delete "
                                     "it before shipping" % size)
    return findings


def _shade(text):
    parts = text.split(":")
    if len(parts) != 3 or parts[1] not in TARGETS or not parts[2].isdigit() or not 1 <= int(parts[2]) <= 1000:
        raise argparse.ArgumentTypeError("expected ROLE:white|black:T with T from 1 to 1000, e.g. bar:white:350")
    return parts[0], TARGETS[parts[1]], int(parts[2])


def _limit(text):
    if not text.isdigit():
        raise argparse.ArgumentTypeError("expected a whole number (0 = all)")
    return int(text)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Make theme options palette templates from PNGs painted in the default palette. "
                    "A pixel whose colour is a role's default colour, or a --shade of one, follows the "
                    "palette; every other pixel stays fixed.")
    ap.add_argument("theme_dir", nargs="?", metavar="THEME_DIR",
                    help="theme folder: make options/templates/ for every PNG under skin*/ and icons*/")
    ap.add_argument("--shade", action="append", type=_shade, default=[], metavar="ROLE:white|black:T",
                    help="also key the role's default colour mixed toward white or black by T thousandths "
                         "(repeatable), e.g. bar:white:350")
    ap.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                    help="theme mode and --colours: skip PNGs whose theme-relative path matches GLOB "
                         "(fnmatch, case-insensitive; repeatable), e.g. 'icons/consoles/*'")
    ap.add_argument("--colours", "--colors", dest="colours", metavar="THEME_DIR",
                    help="list every colour of the PNGs a theme run would process, most pixels first, and "
                         "the colour values in config.json and igm.json with their key paths; works "
                         "without options/manifest.json")
    ap.add_argument("--limit", type=_limit, metavar="N",
                    help="--colours: list at most N image colours (default 50; 0 = all)")
    ap.add_argument("--check", metavar="THEME_DIR",
                    help="check a theme against the theme options contract; exit 1 on any error")
    ap.add_argument("--json", action="store_true",
                    help="print the report (theme run, --colours or --check) as one JSON object")
    ap.add_argument("--in", dest="in_png", metavar="PNG", help="single-file mode: the PNG to convert")
    ap.add_argument("--out", metavar="TPL", help="single-file mode: the template to write")
    ap.add_argument("--manifest", metavar="PATH", help="single-file mode: the theme's options/manifest.json")
    ap.add_argument("--dry-run", action="store_true",
                    help="list the key colours and what would be written; write nothing")
    args = ap.parse_args(argv)
    modes = [m for m in (args.theme_dir, args.colours, args.check, args.in_png or args.out or args.manifest) if m]
    if len(modes) > 1:
        ap.error("give one of THEME_DIR, --colours, --check, or --in/--out/--manifest")
    if args.exclude and not (args.theme_dir or args.colours):
        ap.error("--exclude only works with THEME_DIR or --colours")
    if args.limit is not None and not args.colours:
        ap.error("--limit only works with --colours")
    if args.json and not (args.theme_dir or args.colours or args.check):
        ap.error("--json only works with THEME_DIR, --colours or --check")
    try:
        if args.check:
            start = time.time()
            findings = check_theme(args.check)
            errors = sum(1 for f in findings if f[0] == "error")
            seconds = time.time() - start
            if args.json:
                print(json.dumps({"errors": errors, "warnings": len(findings) - errors,
                                  "findings": [{"level": lv, "path": p, "message": m} for lv, p, m in findings]},
                                 indent=2))
            else:
                for level, where, message in findings:
                    print("%s: %s: %s" % (level, where, message))
                print("%d errors, %d warnings (%.1fs)" % (errors, len(findings) - errors, seconds))
            return 1 if errors else 0
        if args.colours:
            report = list_colours(args.colours, args.shade, args.exclude, 50 if args.limit is None else args.limit)
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                _print_colours(report)
            return 1 if report["errors"] else 0
        if args.in_png or args.out or args.manifest:
            if not (args.in_png and args.out and args.manifest):
                ap.error("single-file mode needs --in, --out and --manifest, and no THEME_DIR")
            keys = key_colours(_load_manifest(args.manifest), args.shade)
            _log_keys(keys, print, colours=args.dry_run)
            data, found = make_template(args.in_png, keys, need_keys=False)
            if not found:
                print("note: %s has no pixel of a role or shade colour, so its template draws it as it is"
                      % args.in_png)
            status = _write(args.out, data, args.dry_run)
            print("%s %s" % ("would write" if args.dry_run and status == "written" else status, args.out))
            return 0
        if not args.theme_dir:
            ap.error("give a THEME_DIR, --colours, --check, or --in, --out and --manifest")
        log = (lambda line: print(line, file=sys.stderr)) if args.json else print
        result = run_theme(args.theme_dir, args.shade, args.dry_run, log, args.exclude)
        if args.json:
            print(json.dumps(result, indent=2))
        return 1 if result["errors"] else 0
    except ToolError as err:
        if args.json:
            print(json.dumps({"error": str(err)}, indent=2))
        else:
            print("error: %s" % err, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
