#!/usr/bin/env python3
"""ermReader frontend for the SpruceOS PyUI framework.

A small file browser that lists folders and documents (PDF, EPUB, CBZ/CBR comics,
plain text), shows the last-read position
(read from ermReader's own state files), edits ermReader's global settings and
launches the `ermreader` binary on the chosen document.

Everything that touches PyUI is in the "PyUI adapter" section; everything
else is plain Python and can be tested without the framework.
"""

import json
import os
import shutil
import re
import sdl2
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import quote
from devices.device import Device

APP_DIR = Path(__file__).resolve().parent
SD_ROOT = Path(os.environ.get("ERMREADER_SD_ROOT", "/mnt/SDCARD"))
DATA_DIR = Path(os.environ.get("ERMREADER_DATA_DIR", SD_ROOT / "Saves/spruce/ermreader"))
BOOKS_DIR = SD_ROOT / "Roms/EBOOKS/"
FRONTEND_STATE = DATA_DIR / "frontend.json"
LOG_PATH = DATA_DIR / "frontend.log"

DEFAULT_START = BOOKS_DIR
PDF_EXT = {".pdf"}
COMIC_EXT = {".cbz", ".cbr"}              # fixed layout: one image per page
REFLOWABLE_EXT = {".epub", ".txt", ".log", ".md", ".markdown"}        # laid out by ermReader: page numbers depend on the
                                          # layout, and the reading font applies
DOC_EXT = PDF_EXT | COMIC_EXT | REFLOWABLE_EXT
ERMREADER_BIN = "ermreader"       # looked up in PATH


def is_reflowable(path) -> bool:
    return Path(path).suffix.lower() in REFLOWABLE_EXT

# Exit codes documented in the ermReader README.
EXIT_MESSAGES = {
    1: "Invalid command-line options",
    2: "Document not found",
    3: "Document is not readable",
    4: "Not a supported or valid document",
    5: "Document requires a password (not supported)",
    6: "Could not open the document",
    7: "SDL initialisation failed",
    8: "Display setup failed",
    9: "First page could not be rendered",
    10: "SDL event error",
    11: "Framebuffer resize failed",
}

def log(msg: str) -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%F %T')} {msg}\n")
    except OSError:
        pass

# --------------------------------------------------------------------------
# Atomic file write
# --------------------------------------------------------------------------
def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".tmp.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

# --------------------------------------------------------------------------
# ermReader state files (mirrors green.c)
# --------------------------------------------------------------------------
FRONTEND_DEFAULTS = {"fit": "width", "display_rotation": 0, "cache_mb": 32,
                     "last_dir": str(DEFAULT_START), "last_doc": "", "previews": True, "font": ""}

def load_frontend_state() -> dict:
    state = dict(FRONTEND_DEFAULTS)
    try:
        data = json.loads(FRONTEND_STATE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for k, default in FRONTEND_DEFAULTS.items():
                if type(data.get(k)) is type(default):
                    state[k] = data[k]
    except (OSError, ValueError):
        pass
    return state

def save_frontend_state(state: dict) -> None:
    try:
        atomic_write(FRONTEND_STATE, json.dumps(state, indent=2))
    except OSError as e:
        log(f"cannot save frontend state: {e}")

def path_to_uri(path: str) -> str:
    """Same escaping as PathToURI() in green.c: keep [A-Za-z0-9-._~/]."""
    return "file:" + quote(path, safe="/-._~")

def _fnv(text: str, basis: int, prime: int) -> int:
    h = basis
    for b in text.encode("utf-8"):
        h ^= b
        h = (h * prime) & 0xFFFFFFFFFFFFFFFF
    return h


def state_file_for(doc_path: str) -> Path:
    uri = path_to_uri(os.path.realpath(doc_path))
    h1 = _fnv(uri, 14695981039346656037, 1099511628211)
    h2 = _fnv(uri, 7809847782465536322, 14029467366897019727)
    return DATA_DIR / "documents" / f"{h1:016x}{h2:016x}.state"


def _parse_state(doc_path: str):
    """ermReader's saved state for a document, or None if absent/invalid.
    Format "ERMREADER 4": "page count scale x y rotation fit", where count is the
    page count of the layout the page refers to (what makes the page proportional
    for reflowable documents). Same checks as LoadDocumentState() in green.c."""
    try:
        uri = path_to_uri(os.path.realpath(doc_path))
        lines = state_file_for(doc_path).read_text(encoding="utf-8").split("\n")
        if lines[0] != "ERMREADER 4" or lines[1] != uri or lines[3:] != [""]:
            return None
        f = lines[2].split()
        if len(f) != 7:
            return None
        st = {"page": int(f[0]), "count": int(f[1]), "scale": float(f[2]),
              "x": int(f[3]), "y": int(f[4]), "rotation": int(f[5]), "fit": int(f[6])}
        if st["count"] < 1 or not 1 <= st["page"] <= st["count"] \
                or not 0 < st["scale"] < float("inf") \
                or not 0 <= st["rotation"] <= 3 or not 0 <= st["fit"] <= 3:
            return None
        return st
    except (OSError, ValueError, IndexError):
        return None


def progress_label(path):
    """'p.12' for fixed-layout documents (PDF, comics), '42%' for reflowable ones
    (EPUB, text), whose page numbers depend on the layout."""
    st = _parse_state(str(path))
    if not st:
        return None
    if is_reflowable(path):
        c = st["count"]
        return f"{round(100 * (st['page'] - 1) / (c - 1)) if c > 1 else 0}%"
    return f"p.{st['page']}"

# --------------------------------------------------------------------------
# Directory listing
# --------------------------------------------------------------------------
def natural_key(name: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def list_directory(directory: Path):
    """Return [(name, path, is_dir)] with folders first; hidden files skipped."""
    dirs, files = [], []
    try:
        with os.scandir(directory) as it:
            for e in it:
                if e.name.startswith("."):
                    continue
                try:
                    if e.is_dir():
                        dirs.append((e.name, Path(e.path), True))
                    elif e.is_file() and Path(e.name).suffix.lower() in DOC_EXT:
                        files.append((e.name, Path(e.path), False))
                except OSError:
                    continue
    except OSError as e:
        log(f"cannot list {directory}: {e}")
    key = lambda t: natural_key(t[0])
    return sorted(dirs, key=key) + sorted(files, key=key)


# --------------------------------------------------------------------------
# Launching ermreader
# --------------------------------------------------------------------------

def build_env() -> dict:
    env = dict(os.environ)
    env["ERMREADER_DATA_DIR"] = str(DATA_DIR)
    return env

def find_binary():
    """The ermreader binary, from PATH."""
    return shutil.which(ERMREADER_BIN)

def get_page_count(doc_path: str):
    """Page count via `ermreader -page-count`, or None (old binary, unreadable document...)."""
    binary = find_binary()
    if not binary:
        return None
    try:
        out = subprocess.run([binary, "-page-count", doc_path], env=build_env(),
                             capture_output=True, text=True, timeout=10)
        text = out.stdout.strip()
        if out.returncode == 0 and text.isdigit() and int(text) >= 1:
            return int(text)
    except (OSError, subprocess.SubprocessError) as e:
        log(f"page count failed: {e}")
    return None

def run_reader(doc: str, state: dict):
    """Run ermreader on `doc`. Returns an error string, or None on success."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    device = Device.get_device()
    device_name = device.get_device_name()
    video_driver = sdl2.SDL_GetCurrentVideoDriver()
    pre-cmd = "SDL_VIDEODRIVER=mmiyoo SDL_MMIYOO_DOUBLE_BUFFER=1" if video_driver == "mmiyoo" else ""
    cmd = f"{pre-cmd} ERMREADER_DATA_DIR=\"{str(DATA_DIR)}\" {ERMREADER_BIN} \"{doc}\""
    log("run: " + cmd)
    device.run_app(str(BOOKS_DIR), cmd)
    return None


# --------------------------------------------------------------------------
# Thumbnails: `ermreader -export=...` run one at a time in the background
# --------------------------------------------------------------------------
THUMB_DIR = DATA_DIR / "thumbs"
DEFAULT_THUMB_SIZE = (320, 320)
THUMB_CACHE_MB = 8


def thumb_path_for(doc_path: str, size=DEFAULT_THUMB_SIZE):
    """Cache file for a document; the name changes with the file's size/mtime and the box size."""
    try:
        st = os.stat(doc_path)
    except OSError:
        return None
    uri = path_to_uri(os.path.realpath(doc_path))
    h = _fnv(uri, 14695981039346656037, 1099511628211)
    return THUMB_DIR / f"{h:016x}-{st.st_size}-{int(st.st_mtime)}-{size[0]}x{size[1]}.png"


class ThumbnailWorker:
    """Renders first-page previews with at most one ermreader process at a time."""

    def __init__(self, size=DEFAULT_THUMB_SIZE):
        self.size = size
        self.proc = None
        self.current = None      # doc path being rendered
        self.wanted = []         # doc paths still to render, in priority order
        self.failed = set()      # doc paths that failed this session (never retried)

    def cached(self, doc_path: str):
        p = thumb_path_for(doc_path, self.size)
        return p if p and p.is_file() else None

    def want(self, doc_paths) -> None:
        """Replace the queue: the newest selection always has priority."""
        self.wanted = [p for p in doc_paths
                       if p != self.current and p not in self.failed and not self.cached(p)]

    def is_pending(self, doc_path: str) -> bool:
        return doc_path == self.current or doc_path in self.wanted

    def poll(self):
        """Advance the worker. Returns the doc path that just finished (or failed), else None."""
        finished = None
        if self.proc is not None and self.proc.poll() is not None:
            finished = self.current
            if self.proc.returncode != 0:
                self.failed.add(self.current)
                log(f"thumbnail failed ({self.proc.returncode}): {self.current}")
            self.proc, self.current = None, None
        if self.proc is None and self.wanted:
            self._start(self.wanted.pop(0))
        return finished

    def _start(self, doc_path: str) -> None:
        binary, out = find_binary(), thumb_path_for(doc_path, self.size)
        if not binary or not out:
            self.failed.add(doc_path)
            return
        try:
            THUMB_DIR.mkdir(parents=True, exist_ok=True)
            for old in THUMB_DIR.glob(out.name.split("-")[0] + "-*"):  # superseded versions
                old.unlink(missing_ok=True)
            self.proc = subprocess.Popen(
                [binary, f"-export={out}", f"-export-size={self.size[0]}x{self.size[1]}",
                 f"-cache={THUMB_CACHE_MB}", doc_path],
                env=build_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.current = doc_path
        except OSError as e:
            log(f"cannot start thumbnail render: {e}")
            self.failed.add(doc_path)

    def stop(self) -> None:
        """Cancel everything (used before the reader takes the screen)."""
        self.wanted = []
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            if self.current:
                p = thumb_path_for(self.current, self.size)
                if p:
                    Path(str(p) + ".part").unlink(missing_ok=True)
        self.proc, self.current = None, None


# ==========================================================================
# PyUI adapter: the lists are PyUI's own views, created through ViewCreator
# (views/view_creator.py), so fonts, backgrounds, bars, touch support and
# scrolling of long names all come from the framework.
# ==========================================================================
PLACEHOLDER = APP_DIR / "res" / "placeholder.png"


def _pyui():
    from controller.controller import Controller
    from controller.controller_inputs import ControllerInput
    from display.display import Display
    from menus.common.bottom_bar import BottomBarHint
    from themes.theme import Theme
    from views.grid_or_list_entry import GridOrListEntry
    from views.view_creator import ViewCreator
    from views.view_type import ViewType
    return Controller, ControllerInput, Display, BottomBarHint, Theme, GridOrListEntry, ViewCreator, ViewType


class UI:
    def __init__(self):
        (self.Controller, self.Input, self.Display, self.BottomBarHint, self.Theme,
         self.Entry, self.ViewCreator, self.ViewType) = _pyui()

    def preview_size(self):
        """Thumbnail box = the image box ViewCreator gives TEXT_AND_IMAGE lists."""
        try:
            mode = self.Theme.text_and_image_list_view_mode()
            w = self.Theme.get_list_game_select_img_width()
            if mode in ("TEXT_BELOW_IMAGE", "TEXT_ABOVE_IMAGE"):
                h = self.Theme.get_img_height_for_top_bottom_view()
            else:
                h = self.Theme.get_list_game_select_img_height()
            return (max(16, min(1024, int(w))), max(16, min(1024, int(h))))
        except Exception as e:  # theme API differences must not break the app
            log(f"cannot read preview size from theme: {e}")
            return DEFAULT_THUMB_SIZE

    def make_view(self, kind, entries, title, selected, hints):
        view = self.ViewCreator.create_view(
            view_type=kind, options=entries, top_bar_text=title,
            selected_index=max(0, min(selected, len(entries) - 1)) if entries else 0,
            allow_scrolling_text=True)
        pairs = [(self.Input.A if k == "A" else self.Input.B if k == "B"
                  else self.Input.X if k == "X" else self.Input.Y, label) for k, label in hints]
        view.set_bottom_bar_hints_provider(lambda _: [self.BottomBarHint(i, t) for i, t in pairs])
        return view

    def message(self, lines):
        self.Display.display_message_multiline(list(lines), 0)
        self.Controller.wait_for_input([self.Input.A, self.Input.B])

    # --- display hand-over while the reader runs ---------------------------
    def release_display(self):
        for name in ("deinit_display", "deinit", "quit", "close"):
            fn = getattr(self.Display, name, None)
            if callable(fn):
                try:
                    fn()
                    log(f"released display via Display.{name}")
                    return name
                except Exception as e:
                    log(f"Display.{name} failed: {e}")
        log("WARNING: no Display release method found; the reader may not get the screen")
        return None

    def restore_display(self, released):
        if not released:
            return
        for name in ("reinitialize", "reinit_display", "init_display", "init"):
            fn = getattr(self.Display, name, None)
            if callable(fn):
                try:
                    fn()
                    log(f"restored display via Display.{name}")
                    return
                except Exception as e:
                    log(f"Display.{name} failed: {e}")
        log("WARNING: could not restore the display")


# --------------------------------------------------------------------------
# Screens
# --------------------------------------------------------------------------
def open_document(ui: UI, doc: Path, state: dict, worker: ThumbnailWorker) -> None:
    worker.stop()  # free CPU and memory for the reader
    state["last_doc"] = str(doc)
    save_frontend_state(state)
    released = ui.release_display()
    try:
        error = run_reader(str(doc), state)
    finally:
        ui.restore_display(released)
    if error:
        ui.message([error, doc.name])


def resume_path(state: dict):
    last = state.get("last_doc", "")
    return Path(last) if last and Path(last).is_file() else None


def doc_entry(ui: UI, path: Path, label: str, worker: ThumbnailWorker,
              previews: bool, pinned: bool = False):
    progress = progress_label(path)
    extra = {"path": path, "dir": False, "pinned": pinned}
    value = ("continue:" if pinned else "") + str(path)
    if previews:
        # ImageListView draws no value_text: put the progress in the name.
        entry = ui.Entry(primary_text=f"{label} ({progress})" if progress else label,
                         value=value, extra_data=extra)
        entry.image_path = str(worker.cached(str(path)) or PLACEHOLDER)
    else:
        entry = ui.Entry(primary_text=label, value_text=progress, value=value, extra_data=extra)
    return entry


def build_entries(ui: UI, directory: Path, worker: ThumbnailWorker, previews: bool, resume):
    """Entries for one directory, built once per directory (not per frame).
    A pinned "Continue" entry comes first when there is a last-read document.
    Returns (entries, {document path: [entries showing it]})."""
    entries, by_path = [], {}

    def add(entry, path):
        entries.append(entry)
        by_path.setdefault(str(path), []).append(entry)

    if resume:
        add(doc_entry(ui, resume, f"Continue: {resume.name}", worker, previews, pinned=True), resume)
    for name, path, is_dir in list_directory(directory):
        if is_dir:
            entries.append(ui.Entry(primary_text=name + "/", value=str(path),
                                    extra_data={"path": path, "dir": True, "pinned": False}))
        else:
            add(doc_entry(ui, path, name, worker, previews), path)
    return entries, by_path


def browser(ui: UI, state: dict) -> None:
    I = ui.Input
    worker = ThumbnailWorker(ui.preview_size())
    directory = Path(state["last_dir"])
    if not directory.is_dir():
        directory = DEFAULT_START
    selected = 0   # on launch the pinned "Continue" entry (if any) is highlighted
    entries, by_path, view, rebuild = [], {}, None, True
    try:
        while True:
            previews = state["previews"]
            if rebuild:
                worker.stop()
                resume = resume_path(state)
                entries, by_path = build_entries(ui, directory, worker, previews, resume)
                hints = [("A", "Open"), ("B", "Back"), ("X", "Exit")]
                kind = ui.ViewType.TEXT_AND_IMAGE if previews else ui.ViewType.ICON_AND_DESC
                try:
                    title = str(directory.relative_to(SD_ROOT))
                except ValueError:
                    title = str(directory)
                view = ui.make_view(kind, entries, "Reader" if title == "." else title,
                                    selected, hints)
                rebuild = False

            sel = view.get_selection([I.A, I.X])   # also renders; idle ticks give input=None
            inp, entry = sel.get_input(), sel.get_selection()
            if sel.get_index() is not None:
                selected = sel.get_index()

            if previews and entries:
                near = [selected, selected + 1, selected - 1, selected + 2]
                want = [str(entries[i].get_extra_data()["path"]) for i in near
                        if 0 <= i < len(entries) and not entries[i].get_extra_data()["dir"]]
                worker.want(list(dict.fromkeys(want)))
                done = worker.poll()
                if done and done in by_path:
                    thumb = worker.cached(done)
                    if thumb:  # the view reads image_path on every render
                        for e in by_path[done]:
                            e.image_path = str(thumb)
            if inp is None:
                continue

            first_real = 1 if resume_path(state) else 0   # index of the first non-pinned entry
            data = entry.get_extra_data() if entry is not None else None
            if inp == I.B:
                if directory != SD_ROOT and directory.parent != directory:
                    prev = directory
                    directory = directory.parent
                    state["last_dir"] = str(directory)
                    names = [e[1] for e in list_directory(directory)]
                    selected = first_real + (names.index(prev) if prev in names else 0)
                    rebuild = True
                else:
                    save_frontend_state(state)
                    return
            elif inp == I.A and data is not None:
                if data["dir"]:
                    directory, selected, rebuild = data["path"], first_real, True
                    state["last_dir"] = str(directory)
                else:
                    open_document(ui, data["path"], state, worker)
                    rebuild = True  # refresh the page markers and the Continue entry
            elif inp == I.X:
                save_frontend_state(state)
                return
    finally:
        worker.stop()


def main() -> None:
    ui = UI()
    state = load_frontend_state()
    try:
        browser(ui, state)
    finally:
        save_frontend_state(state)


if __name__ == "__main__":
    main()
