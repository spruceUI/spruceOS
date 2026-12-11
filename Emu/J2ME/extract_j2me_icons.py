"""Extract embedded icons from J2ME .jar games into the Imgs artwork folders.

Run from the J2ME X-menu ("Extract jar icons", see extract_j2me_icons.sh),
not from PyUI: resolving artwork in the game list must never read jars, so
extraction is a one-time, user-triggered pass over the SD card instead.

Standalone on purpose (no PyUI imports): it runs as a child process under
the device python, which is not guaranteed to ship Pillow. Icon selection
is pure stdlib zipfile reading; tiny PNG icons are enlarged with a small
stdlib PNG codec, and Pillow is used opportunistically when present so
non-PNG icons (jpg/bmp/webp, and gif first frames) can be transcoded to
PNG instead of being written as-is.

For every .jar under each J2ME rom folder (canonical "J2ME" plus the
alternative folder names java/midp/mobile when present), the extracted
icon is written to <romroot>/Imgs/<subfolders>/<rom base name>.<ext>,
mirroring how the game list looks artwork up. A jar whose game already
has any artwork file (mirrored or flat in Imgs) is skipped, so existing
pictures are never overwritten. .kjx/.jad are out of scope.
"""

import binascii
import io
import os
import struct
import sys
import zipfile
import zlib

try:
    from PIL import Image as _PILImage
except ImportError:  # device python may not ship Pillow
    _PILImage = None

MANIFEST_ENTRY = "META-INF/MANIFEST.MF"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Raster formats accepted as a manifest-declared icon (SDL_image sniffs
# content when displaying). .gif is only written out when Pillow can
# transcode it to PNG; see _write_extracted_icon.
ALLOWED_ICON_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")

# Conventional root-level PNG names tried, in order, when the manifest
# yields no usable icon. Matching among root entries is case-insensitive.
CONVENTIONAL_ROOT_ICON_NAMES = (
    "icon.png",
    "icons.png",
    "midlet-icon.png",
    "logo.png",
)

ARTWORK_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".qoi")

# Alternative rom folder names for the J2ME system (Emu/J2ME/config.json).
SYSTEM_FOLDER_NAMES = ("J2ME", "java", "midp", "mobile")

# Tiny icons get enlarged this many times (nearest-neighbour) when below
# the size threshold, so they stay readable instead of being stretched
# smooth by the display pipeline.
UPSCALE_FACTOR = 3
UPSCALE_BELOW = 256


def _decode_manifest(raw_bytes):
    """Unwrap JAR continuation lines at the byte level, then decode UTF-8.

    JAR wrapping happens on octets, so a multi-byte character may be split
    across a continuation boundary; unfolding bytes first keeps it intact.
    """
    logical = []
    for physical in raw_bytes.splitlines():
        if physical.startswith(b" ") and logical and logical[-1] != b"":
            logical[-1] += physical[1:]
        else:
            logical.append(physical)
    return b"\n".join(logical).decode("utf-8", errors="replace")


def parse_first_midlet_icon(manifest_text):
    """Icon path declared for the first MIDlet, or None.

    ``manifest_text`` must already be unfolded by ``_decode_manifest``.
    The icon normally lives in the second field of MIDlet-1
    (``name,icon,class``); a standalone MIDlet-Icon attribute is also
    accepted when the first MIDlet's icon field is empty. Keys are matched
    case-insensitively and only the main manifest section (before the
    first blank line) is read.
    """
    attributes = {}
    for line in manifest_text.splitlines():
        if line == "":
            break
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key = key.strip().lower()
        if key not in attributes:
            attributes[key] = value.strip()

    icon = None
    midlet_1 = attributes.get("midlet-1")
    if midlet_1:
        parts = [part.strip() for part in midlet_1.split(",")]
        if len(parts) >= 2 and parts[1]:
            icon = parts[1]
    if not icon:
        icon = attributes.get("midlet-icon") or None
    if not icon:
        return None

    icon = icon.strip().strip('"')
    while icon.startswith("/"):
        icon = icon[1:]
    while icon.startswith("./"):
        icon = icon[2:]
    return icon or None


def _root_entry_name(filename):
    """Entry name when it sits in the jar root, else None."""
    name = filename[1:] if filename.startswith("/") else filename
    if not name or "/" in name:
        return None
    return name


def _read_entry(archive, entry_name):
    """Entry bytes, or None when unreadable or empty. Never raises."""
    try:
        return archive.read(entry_name) or None
    except Exception:
        return None


def _manifest_icon(archive, names_by_lower):
    """(bytes, extension) of the first MIDlet's manifest icon, or None.

    Every unusable step (no manifest, no declared icon, unsupported
    extension, missing/unreadable entry) returns None so the caller falls
    through to the root fallback.
    """
    manifest_name = names_by_lower.get(MANIFEST_ENTRY.lower())
    if manifest_name is None:
        return None
    raw_manifest = _read_entry(archive, manifest_name)
    if not raw_manifest:
        return None
    icon_path = parse_first_midlet_icon(_decode_manifest(raw_manifest))
    if not icon_path:
        return None
    extension = os.path.splitext(icon_path)[1].lower()
    if extension not in ALLOWED_ICON_EXTENSIONS:
        return None
    entry_name = names_by_lower.get(icon_path.lower())
    if entry_name is None:
        return None
    data = _read_entry(archive, entry_name)
    if not data:
        return None
    return data, extension


def _root_fallback_icon(archive, infos):
    """(bytes, ".png") from conventional root names, then the largest root
    PNG, or None. PNG-only.
    """
    root_png_infos = []
    root_png_by_lower = {}
    for info in infos:
        root_name = _root_entry_name(info.filename)
        if root_name is None or not root_name.lower().endswith(".png"):
            continue
        root_png_infos.append(info)
        root_png_by_lower.setdefault(root_name.lower(), info)

    for conventional_name in CONVENTIONAL_ROOT_ICON_NAMES:
        info = root_png_by_lower.get(conventional_name)
        if info is None:
            continue
        data = _read_entry(archive, info.filename)
        if data:
            return data, ".png"

    for info in sorted(
        root_png_infos,
        key=lambda info: (-info.file_size, info.filename.lower(), info.filename),
    ):
        data = _read_entry(archive, info.filename)
        if data:
            return data, ".png"

    return None


def extract_icon_bytes(jar_path):
    """(icon_bytes, extension) for the jar's embedded icon, or None.

    Selection order:
    1. The first MIDlet's manifest icon (any allowed raster extension,
       any path in the jar).
    2. Conventional root PNG names (CONVENTIONAL_ROOT_ICON_NAMES, in
       order, case-insensitive).
    3. The largest root PNG by uncompressed entry size; ties are broken
       by entry name ascending.

    A manifest icon that is missing, unsupported, empty or unreadable
    falls through to the root fallback instead of failing. Any other
    failure (not a zip, unreadable jar) returns None.
    """
    try:
        if not zipfile.is_zipfile(jar_path):
            return None
        with zipfile.ZipFile(jar_path) as archive:
            infos = [info for info in archive.infolist() if not info.is_dir()]
            names_by_lower = {}
            for info in infos:
                names_by_lower.setdefault(info.filename.lower(), info.filename)
            icon = _manifest_icon(archive, names_by_lower)
            if icon is not None:
                return icon
            return _root_fallback_icon(archive, infos)
    except Exception:
        return None


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_png_rgba(data):
    """Decode a non-interlaced 8/16-bit (or sub-byte palette/gray) PNG to
    (width, height, rgba_bytes), or None when unsupported. Stdlib only, so
    tiny icons can be enlarged without Pillow."""
    if not data.startswith(PNG_SIGNATURE):
        return None
    try:
        pos = len(PNG_SIGNATURE)
        width = height = bitdepth = colortype = interlace = None
        palette = None
        trns = b""
        idat = bytearray()
        while pos + 8 <= len(data):
            length = struct.unpack(">I", data[pos:pos + 4])[0]
            tag = data[pos + 4:pos + 8]
            chunk = data[pos + 8:pos + 8 + length]
            if len(chunk) < length:
                return None
            if tag == b"IHDR":
                (width, height, bitdepth, colortype, _compression,
                 _filter, interlace) = struct.unpack(">IIBBBBB", chunk[:13])
            elif tag == b"PLTE":
                palette = [tuple(chunk[i:i + 3]) for i in range(0, len(chunk) - 2, 3)]
            elif tag == b"tRNS":
                trns = chunk
            elif tag == b"IDAT":
                idat.extend(chunk)
            elif tag == b"IEND":
                break
            pos += 12 + length
        channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colortype)
        if not width or not height or interlace or channels is None:
            return None
        if colortype == 3 and not palette:
            return None
        raw = zlib.decompress(bytes(idat))

        bits_per_pixel = channels * bitdepth
        row_bytes = (width * bits_per_pixel + 7) // 8
        filter_bpp = max(1, (bits_per_pixel + 7) // 8)
        rows = []
        previous = bytearray(row_bytes)
        offset = 0
        for _y in range(height):
            if offset + 1 + row_bytes > len(raw):
                return None
            filter_type = raw[offset]
            offset += 1
            current = bytearray(raw[offset:offset + row_bytes])
            offset += row_bytes
            for x in range(row_bytes):
                a = current[x - filter_bpp] if x >= filter_bpp else 0
                b = previous[x]
                c = previous[x - filter_bpp] if x >= filter_bpp else 0
                if filter_type == 0:
                    pass
                elif filter_type == 1:
                    current[x] = (current[x] + a) & 0xFF
                elif filter_type == 2:
                    current[x] = (current[x] + b) & 0xFF
                elif filter_type == 3:
                    current[x] = (current[x] + (a + b) // 2) & 0xFF
                elif filter_type == 4:
                    current[x] = (current[x] + _paeth(a, b, c)) & 0xFF
                else:
                    return None
            rows.append(current)
            previous = current

        max_subbyte = (1 << bitdepth) - 1 if bitdepth < 8 else 255

        def samples(row, x):
            if bitdepth == 8:
                start = x * channels
                return row[start:start + channels]
            if bitdepth == 16:
                start = x * channels * 2
                return bytes(row[start + 2 * i] for i in range(channels))
            bitpos = x * bitdepth
            value = (row[bitpos // 8] >> (8 - bitdepth - (bitpos % 8))) & max_subbyte
            return (value,)

        rgba = bytearray(width * height * 4)
        for y in range(height):
            row = rows[y]
            for x in range(width):
                s = samples(row, x)
                out = (y * width + x) * 4
                if colortype == 3:
                    if bitdepth < 8:
                        bitpos = x * bitdepth
                        index = (row[bitpos // 8]
                                 >> (8 - bitdepth - (bitpos % 8))) & max_subbyte
                    else:
                        index = s[0]
                    if index >= len(palette):
                        return None
                    rgba[out:out + 3] = bytes(palette[index])
                    rgba[out + 3] = trns[index] if index < len(trns) else 255
                elif colortype == 0:
                    value = s[0] if bitdepth >= 8 else s[0] * 255 // max_subbyte
                    rgba[out:out + 4] = bytes((value, value, value, 255))
                elif colortype == 2:
                    rgba[out:out + 4] = bytes((s[0], s[1], s[2], 255))
                elif colortype == 4:
                    rgba[out:out + 4] = bytes((s[0], s[0], s[0], s[1]))
                else:  # colortype == 6
                    rgba[out:out + 4] = bytes(s[:4])
        return width, height, bytes(rgba)
    except Exception:
        return None


def _png_chunk(tag, payload):
    crc = binascii.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def _encode_png_rgba(width, height, rgba):
    stride = width * 4
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(rgba[y * stride:(y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (PNG_SIGNATURE + _png_chunk(b"IHDR", ihdr)
            + _png_chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + _png_chunk(b"IEND", b""))


def _upscale_rgba(width, height, rgba, factor):
    if factor == 1:
        return width, height, rgba
    out_w, out_h = width * factor, height * factor
    out = bytearray(out_w * out_h * 4)
    src_stride = width * 4
    dst_stride = out_w * 4
    for sy in range(height):
        expanded = bytearray()
        for x in range(width):
            pixel = rgba[sy * src_stride + x * 4:sy * src_stride + x * 4 + 4]
            expanded.extend(pixel * factor)
        for dy in range(factor):
            start = (sy * factor + dy) * dst_stride
            out[start:start + dst_stride] = expanded
    return out_w, out_h, bytes(out)


def _write_extracted_icon(data, extension, dest_base):
    """Write the icon as <dest_base>.<ext>, enlarging tiny images, and
    return the written path (or None when nothing usable was written).

    Pillow (when available) transcodes any format to PNG after a
    nearest-neighbour enlargement of tiny icons. Without Pillow, PNGs go
    through the stdlib codec above with the same enlargement, other
    raster formats are written as-is (the display sniffs content), and
    gif is skipped because artwork discovery does not look for .gif.
    """
    if _PILImage is not None:
        try:
            with _PILImage.open(io.BytesIO(data)) as image:
                image.load()
                image = image.convert("RGBA")
                if max(image.size) < UPSCALE_BELOW:
                    image = image.resize(
                        (image.width * UPSCALE_FACTOR,
                         image.height * UPSCALE_FACTOR),
                        _PILImage.NEAREST,
                    )
                dest = dest_base + ".png"
                image.save(dest, "PNG")
                return dest
        except Exception:
            pass

    decoded = _decode_png_rgba(data) if data.startswith(PNG_SIGNATURE) else None
    if decoded is not None:
        width, height, rgba = decoded
        factor = UPSCALE_FACTOR if max(width, height) < UPSCALE_BELOW else 1
        width, height, rgba = _upscale_rgba(width, height, rgba, factor)
        dest = dest_base + ".png"
        with open(dest, "wb") as f:
            f.write(_encode_png_rgba(width, height, rgba))
        return dest

    if extension == ".gif":
        return None
    dest = dest_base + extension
    with open(dest, "wb") as f:
        f.write(data)
    return dest


def _rom_base_name(filename):
    """Rom filename without its known extensions, mirroring
    RomFileNameUtils.get_rom_name_without_extensions for the J2ME extlist."""
    base = filename
    while True:
        root, ext = os.path.splitext(base)
        if ext.lower() in (".jar", ".kjx"):
            base = root
        else:
            return base


def _dir_has_artwork(directory, base_name):
    try:
        names = os.listdir(directory)
    except OSError:
        return False
    wanted = base_name.lower()
    for name in names:
        stem, ext = os.path.splitext(name.lower())
        if stem == wanted and ext in ARTWORK_EXTENSIONS:
            return True
    return False


def process_jar(jar_path, rom_root):
    """Extract one jar's icon into <rom_root>/Imgs mirroring its subfolder.

    Returns "written", "skipped-existing", "no-icon" or "failed". Never
    overwrites an existing artwork file, mirrored or flat.
    """
    relative = os.path.relpath(jar_path, rom_root)
    rel_dir = os.path.dirname(relative)
    base_name = _rom_base_name(os.path.basename(jar_path))

    imgs_root = os.path.join(rom_root, "Imgs")
    mirrored_dir = os.path.join(imgs_root, rel_dir) if rel_dir else imgs_root
    if (_dir_has_artwork(mirrored_dir, base_name)
            or _dir_has_artwork(imgs_root, base_name)):
        return "skipped-existing"

    extracted = extract_icon_bytes(jar_path)
    if extracted is None:
        return "no-icon"
    data, extension = extracted

    os.makedirs(mirrored_dir, exist_ok=True)
    try:
        written = _write_extracted_icon(
            data, extension, os.path.join(mirrored_dir, base_name))
    except Exception:
        return "failed"
    return "written" if written else "failed"


def _rom_roots(selected_path):
    """Rom folders to scan: the selected game's folder (alt folders
    included), plus any other J2ME folder names that exist alongside it."""
    roots = []
    seen = set()

    def add(path):
        path = os.path.normpath(path)
        if path.lower() not in seen and os.path.isdir(path):
            seen.add(path.lower())
            roots.append(path)

    parent = "/mnt/SDCARD/Roms"
    if selected_path:
        parts = os.path.normpath(selected_path).split(os.sep)
        for i, part in enumerate(parts):
            if part.lower() == "roms" and i + 1 < len(parts):
                derived = os.sep.join(parts[:i + 2])
                add(derived)
                parent = os.sep.join(parts[:i + 1]) or os.sep
                break
    for name in SYSTEM_FOLDER_NAMES:
        add(os.path.join(parent, name))
    return roots


def main(argv):
    selected = argv[1] if len(argv) > 1 else ""
    roots = _rom_roots(selected)
    counts = {"written": 0, "skipped-existing": 0, "no-icon": 0, "failed": 0}
    for rom_root in roots:
        for dirpath, dirs, files in os.walk(rom_root):
            if os.path.normpath(dirpath) == os.path.normpath(rom_root):
                dirs[:] = [d for d in dirs if d.lower() != "imgs"]
            for filename in sorted(files):
                if not filename.lower().endswith(".jar"):
                    continue
                try:
                    result = process_jar(os.path.join(dirpath, filename), rom_root)
                except Exception:
                    result = "failed"
                counts[result] = counts.get(result, 0) + 1
    print(
        "jar icons: {written} extracted, {skipped-existing} already had "
        "artwork, {no-icon} without a usable icon, {failed} failed".format(**counts)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
