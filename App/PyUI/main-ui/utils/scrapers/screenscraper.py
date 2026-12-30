"""ScreenScraper API helpers for box art and manual lookup.

Box art uses ROM hashes only; manual lookup can fall back to title searches.
spruce's developer credentials come from ss.bin, which the release workflows write from GitHub
secrets. The user's own login is optional, and raises ScreenScraper's limits; it is kept in plain text, as Skyscraper and Scrappy keep it.
"""

import base64
import json
import os
import re
import subprocess
import ssl
import struct
import threading
import time
import zipfile
import zlib
from contextlib import contextmanager
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from utils.scrapers.ss_regions import SsRegions
from utils.scrapers.name_matcher import GameNameMatcher
from utils.logger import PyUiLogger
from utils.py_ui_config import PyUiConfig


class ScreenScraperError(Exception):
    # Why a run stops using ScreenScraper (its kind); the rest of the run uses libretro
    LOGIN = "login"        # user name/password (or our developer account) rejected
    QUOTA = "quota"        # today's request allowance is used up
    CLOSED = "closed"      # API closed, for everyone or for this kind of account
    NETWORK = "network"    # no connection to ScreenScraper
    CLOCK = "clock"        # TLS certificate rejected: almost always a wrong system clock

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind


class RomHasher:
    """Works out the hash ScreenScraper identifies a ROM by."""

    def hash(self, path: str):
        """(hash type, hash value, logical size, file name), or None."""

        try:
            if path.lower().endswith(".chd"):
                found = self._chd_hash(path)
                if found:
                    sha1, size = found
                    return "sha1", sha1, size, os.path.basename(path)
                return None

            if path.lower().endswith(".zip") and zipfile.is_zipfile(path):
                with zipfile.ZipFile(path) as z:
                    files = [i for i in z.infolist() if not i.is_dir()]
                if len(files) == 1:
                    member = files[0]
                    return (
                        "crc",
                        f"{member.CRC:08X}",
                        member.file_size,
                        os.path.basename(member.filename)
                    )

            size = os.path.getsize(path)
            if size > ScreenScraper.HASH_LIMIT:
                return None

            crc = 0
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    crc = zlib.crc32(chunk, crc)

            return "crc", f"{crc & 0xFFFFFFFF:08X}", size, os.path.basename(path)

        except (OSError, zipfile.BadZipFile):
            return None

    def _chd_hash(self, path: str):
        """Return (sha1, logical size) from CHD metadata, or None."""

        try:
            env = dict(os.environ)
            # armhf's chdman binary is v0.182 which not depend on libutf8proc2
            # arm64 one is v0.288

            result = subprocess.run(
                ["chdman", "info", "-i", path],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=10,
                env=env
            )
            if result.returncode != 0:
                PyUiLogger.get_logger().debug(
                    f"ScreenScraper: chdman exited with {result.returncode}: {result.stdout.strip()[:200]}"
                )
                return None

            output = result.stdout

            version = re.search(r"^\s*File Version:\s*(\d+)", output, re.MULTILINE)
            logical_size = re.search(
                r"^\s*Logical size:\s*([\d,]+)\s+bytes",
                output,
                re.MULTILINE
            )
            data_sha1 = re.search(
                r"^\s*Data SHA1:\s*([0-9a-f]{40})\s*$",
                output,
                re.MULTILINE | re.IGNORECASE
            )

            # CHD v3 and older only have the data SHA1 under "SHA1".
            if data_sha1 is None and version and int(version.group(1)) <= 3:
                data_sha1 = re.search(
                    r"^\s*SHA1:\s*([0-9a-f]{40})\s*$",
                    output,
                    re.MULTILINE | re.IGNORECASE
                )

            if not logical_size or not data_sha1:
                return None

            return (
                data_sha1.group(1).upper(),
                int(logical_size.group(1).replace(",", ""))
            )

        except (OSError, subprocess.SubprocessError, ValueError):
            return None


class ScreenScraperGame:
    """One ScreenScraper game record, with the parts the manual search needs."""

    MANUAL_MEDIA_TYPES = ("manuel", "manual")

    def __init__(self, record: dict):
        self.record = record if isinstance(record, dict) else {}

    @property
    def id(self):
        return self.record.get("id")

    @property
    def system_id(self):
        system = self.record.get("systeme")
        return system.get("id") if isinstance(system, dict) else None

    @property
    def names(self) -> list:
        """Every title of the game: the main name first, then the regional ones."""
        names = []
        name = self.record.get("nom")
        if isinstance(name, dict):
            name = name.get("text") or name.get("nom")
        if isinstance(name, str) and name:
            names.append(name)
        regional = self.record.get("noms")
        if isinstance(regional, list):
            names.extend(item["text"] for item in regional
                         if isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"])
        return names

    @property
    def title(self) -> str:
        """The title to show for the game, or "" when it has none."""
        names = self.names
        return names[0] if names else ""

    @property
    def manuals(self) -> list:
        """The downloadable manual media records of the game."""
        media = self.record.get("medias", [])
        if not isinstance(media, list):
            return []
        return [
            item for item in media
            if isinstance(item, dict) and item.get("type") in self.MANUAL_MEDIA_TYPES and item.get("url")
            and str(item.get("format") or "pdf").lower() == "pdf"
        ]


class SsDevLogin:
    """PyUI's ScreenScraper developer login, kept in ss.bin beside this module."""

    FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ss.bin")

    # Not protection (the key ships beside it): only keeps the developer login out of plain-text
    # searches of release archives. The workflows encode it the same way.
    KEY = PyUiConfig.get_ss_dev_key().encode("utf-8")

    def load(self, path: str = None) -> dict:
        if not SsDevLogin.KEY:  # without the key ss.bin cannot be read: behave as if it was not there
            return {}
        try:
            with open(path or SsDevLogin.FILE, "rb") as f:
                raw = base64.b64decode(f.read())
            data = json.loads(bytes(b ^ SsDevLogin.KEY[i % len(SsDevLogin.KEY)] for i, b in enumerate(raw)))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def encode(self, credentials: dict) -> bytes:
        """ss.bin's contents for the developer login; load() reads it back."""
        if not SsDevLogin.KEY:
            raise ValueError("ssDevKey is not set in the PyUI config")
        raw = json.dumps(credentials).encode()
        return base64.b64encode(bytes(b ^ SsDevLogin.KEY[i % len(SsDevLogin.KEY)] for i, b in enumerate(raw)))


class ScreenScraper:
    def __init__(self):
        dev = SsDevLogin().load()
        user = self._load(ScreenScraper.USER_FILE)
        self.devid = str(dev.get("devid", ""))
        self.devpassword = str(dev.get("devpassword", ""))
        self.username = str(user.get("username", ""))
        self.password = str(user.get("password", ""))
        self.stopped = None  # set to a reason when this run gave up on ScreenScraper
        self.threads = 1
        self._slots = threading.BoundedSemaphore(1)
        self._stop_lock = threading.Lock()
        self._failures = 0
        self.hasher = RomHasher()

    def _load(self, path: str) -> dict:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}


    def has_dev_credentials(self) -> bool:
        return bool(self.devid and self.devpassword)

    def signed_in(self) -> bool:
        return bool(self.username and self.password)

    def ready(self) -> bool:
        return self.has_dev_credentials() and self.stopped is None

    # save_login and sign_out are static on purpose:
    # they only write or remove the saved login file (USER_FILE) and use no instance state, so
    # they need no ScreenScraper, whose constructor reads ss.bin and that same login file.
    @staticmethod
    def save_login(username: str, password: str):
        os.makedirs(os.path.dirname(ScreenScraper.USER_FILE), exist_ok=True)
        tmp = ScreenScraper.USER_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"username": username, "password": password}, f)
        os.replace(tmp, ScreenScraper.USER_FILE)

    @staticmethod
    def sign_out():
        try:
            os.remove(ScreenScraper.USER_FILE)
        except FileNotFoundError:
            pass

    def stop(self, kind: str):
        with self._stop_lock:
            if self.stopped is None:
                self.stopped = kind
                PyUiLogger.get_logger().warning(f"ScreenScraper: stopped for this run ({kind})")

    def _params(self, **extra) -> str:
        params = {
            "devid": self.devid,
            "devpassword": self.devpassword,
            "softname": ScreenScraper.SOFTNAME,
            "output": "json",
        }
        if self.signed_in():
            params.update(ssid=self.username, sspassword=self.password)
        params.update(extra)
        return urlencode(params)

    def _get(self, endpoint: str, per_game: bool = False, **params) -> Optional[dict]:
        """The decoded answer, or None when ScreenScraper does not know the game.

        per_game: a timeout or unreadable reply gives None for this game; only several in a row
        stop the run.
        """
        url = ScreenScraper.API + endpoint + "?" + self._params(**params)
        for attempt in range(ScreenScraper.BUSY_RETRIES + 1):
            try:
                with urlopen(url, timeout=ScreenScraper.TIMEOUT) as response:
                    body = response.read()
                data = json.loads(body.decode("utf-8", errors="replace"))
                with self._stop_lock:
                    self._failures = 0
                return data
            except HTTPError as e:
                if e.code == 404:
                    return None
                if e.code == 429:
                    # every thread the account allows is busy: wait, then give this game up
                    if attempt < ScreenScraper.BUSY_RETRIES:
                        time.sleep(2 + attempt)
                        continue
                    return None
                if e.code == 403:
                    raise ScreenScraperError(ScreenScraperError.LOGIN, f"HTTP {e.code}")
                if e.code in (430, 431):
                    raise ScreenScraperError(ScreenScraperError.QUOTA, f"HTTP {e.code}")
                if e.code in (401, 423, 426):
                    raise ScreenScraperError(ScreenScraperError.CLOSED, f"HTTP {e.code}")
                PyUiLogger.get_logger().info(f"ScreenScraper: {endpoint} HTTP {e.code}")
                return None
            except URLError as e:
                if isinstance(e.reason, ssl.SSLCertVerificationError):
                    raise ScreenScraperError(ScreenScraperError.CLOCK, str(e.reason))
                raise ScreenScraperError(ScreenScraperError.NETWORK, str(e.reason))
            except (OSError, ValueError) as e:
                if not per_game:
                    raise ScreenScraperError(ScreenScraperError.NETWORK, str(e))
                with self._stop_lock:
                    self._failures += 1
                    failures = self._failures
                if failures >= ScreenScraper.FAILURES_IN_A_ROW:
                    raise ScreenScraperError(ScreenScraperError.NETWORK, str(e))
                PyUiLogger.get_logger().info(f"ScreenScraper: {endpoint} failed ({e}), no result for this game")
                return None
        return None

    def account(self) -> dict:
        """ScreenScraper's ssuser record for the signed-in user; raises ScreenScraperError."""
        data = self._get("ssuserInfos.php")
        user = (data or {}).get("response", {}).get("ssuser")
        if not isinstance(user, dict):
            raise ScreenScraperError(ScreenScraperError.LOGIN, "no user record")
        return user

    def start(self) -> dict:
        """Check that ScreenScraper can be used and take the allowed thread count: the user's, or
        one without an account. Returns the user's record, {} without an account."""
        if not self.has_dev_credentials():
            raise ScreenScraperError(ScreenScraperError.LOGIN, "developer credentials are required")
        if self.signed_in():
            user = self.account()
        else:
            self._check_open_to_anyone()
            user = {}
        try:
            self.threads = max(1, int(user.get("maxthreads", 1)))
        except (TypeError, ValueError):
            self.threads = 1
        self._slots = threading.BoundedSemaphore(self.threads)
        return user

    def _check_open_to_anyone(self):
        """ScreenScraper turns away users without an account when it is busy."""
        response = (self._get("ssinfraInfos.php") or {}).get("response", {})
        servers = response.get("serveurs") if isinstance(response, dict) else None
        if isinstance(servers, dict) and str(servers.get("closefornomember")) == "1":
            raise ScreenScraperError(ScreenScraperError.CLOSED, "closed for users without an account")

    @contextmanager
    def slot(self):
        with self._slots:
            yield

    def _game_by_hash(self, system_id: int, rom_path: str, cancelled=None) -> Optional[dict]:
        """Identify a ROM by CRC/size and return the full game record, or None."""
        if cancelled is not None and cancelled():
            return None
        found = self.hasher.hash(rom_path)
        if not found:
            PyUiLogger.get_logger().debug("ScreenScraper: ROM hash unavailable")
            return None
        hash_type, hash_value, size, file_name = found
        PyUiLogger.get_logger().debug(
            f"ScreenScraper: hash lookup systemeid={system_id}, romnom={file_name!r}, "
            f"romtaille={size}, {hash_type}={hash_value}"
        )
        with self.slot():
            if self.stopped is not None or (cancelled is not None and cancelled()):
                return None
            data = self._get(
                "jeuInfos.php", per_game=True, romtype="rom", systemeid=system_id,
                romnom=file_name, romtaille=size, **{hash_type: hash_value}
            )
        response = (data or {}).get("response", {})
        game = response.get("jeu") if isinstance(response, dict) else None
        return game if isinstance(game, dict) else None

    def manual_game_by_hash(self, system_id: int, rom_path: str, cancelled=None) -> Optional[ScreenScraperGame]:
        """Identify a ROM by its hash and return the ScreenScraper game, or None."""
        record = self._game_by_hash(system_id, rom_path, cancelled)
        if record is None:
            PyUiLogger.get_logger().info("ScreenScraper: manual lookup will use title search")
            return None
        game = ScreenScraperGame(record)
        PyUiLogger.get_logger().info(f"ScreenScraper: manual hash identified game {game.id}")
        return game

    def manual_game_candidates(self, system_id: int, rom_name: str,
                               exclude_game_ids=None, cancelled=None) -> list:
        """Return title-matched ScreenScraperGames that have downloadable manuals, best match first."""
        matcher = GameNameMatcher()
        # Parenthesized and bracketed groups are ROM release metadata (region,
        # rerelease, revision, etc.), not part of the game title. Strip them for
        # both API search and local ranking so a rerelease can match its original.
        search_name = matcher.normalize_name(rom_name)
        if not search_name or (cancelled is not None and cancelled()):
            return []

        # ScreenScraper can omit a specific result for a long title query. Also
        # query the first two meaningful words so the user can see alternatives.
        words = [word for word in search_name.split()
                 if word.lower() not in matcher.STOPWORDS]
        queries = [search_name]
        broad_query = " ".join(words[:2])
        if len(words) > 2 and broad_query and broad_query.lower() != search_name.lower():
            queries.append(broad_query)

        games_by_id = {}
        excluded_ids = {str(value) for value in (exclude_game_ids or [])}
        for query in queries:
            with self.slot():
                if self.stopped is not None or (cancelled is not None and cancelled()):
                    return []
                data = self._get(
                    "jeuRecherche.php", per_game=True, systemeid=system_id, recherche=query
                )
            response = (data or {}).get("response", {})
            games = response.get("jeux", []) if isinstance(response, dict) else []
            if isinstance(games, dict):
                games = games.get("jeu", games)
            if isinstance(games, dict):
                games = [games]
            if not isinstance(games, list):
                continue
            for index, game in enumerate(games):
                if not isinstance(game, dict):
                    continue
                # Prefer the stable ScreenScraper ID, but keep anonymous records
                # distinct rather than accidentally overwriting them.
                key = str(game.get("id")) if game.get("id") is not None else (query, index)
                if game.get("id") is not None and str(game.get("id")) in excluded_ids:
                    continue
                games_by_id[key] = game

        target_tokens = matcher.tokenize(search_name)
        ranked = []
        for record in games_by_id.values():
            game = ScreenScraperGame(record)
            if game.system_id is not None and str(game.system_id) != str(system_id):
                continue
            if not game.manuals:
                continue

            alias_tokens = [
                tokens for tokens in (
                    matcher.tokenize(matcher.normalize_name(alias)) for alias in game.names
                ) if tokens
            ]
            if not alias_tokens:
                continue
            best_score = max(matcher.f1_similarity(target_tokens, tokens) for tokens in alias_tokens)

            # This is an explicit alternative picker, not an automatic identity
            # decision: retain lower-scoring title-search results for the user.
            ranked.append((best_score, game))

        ranked.sort(key=lambda item: -item[0])
        return [item[1] for item in ranked]

    def box_art_url(self, system_id: int, rom_path: str, rom_name: str, spruce_region,
                    max_width: int, max_height: int, cancelled=None) -> Optional[str]:
        """URL of the front box for a ROM, or None. Raises ScreenScraperError to stop the run.

        cancelled: checked once a thread is free, so a stopped run skips lookups still queued.
        """
        game = self._game_by_hash(system_id, rom_path, cancelled)
        if game is None:
            return None
        media = game.get("medias", [])
        if not isinstance(media, list):
            return None
        boxes = [m for m in media if isinstance(m, dict)
                 and m.get("type") == "box-2D" and m.get("url")]
        if not boxes:
            return None
        order = SsRegions().priorities(rom_name, spruce_region)
        rank = {key: i for i, key in enumerate(order)}
        boxes.sort(key=lambda m: rank.get(m.get("region", ""), len(rank)))
        return boxes[0]["url"] + "&" + urlencode(
            {"maxwidth": max_width, "maxheight": max_height, "outputformat": "png"})

    API = "https://api.screenscraper.fr/api2/"

    SOFTNAME = PyUiConfig.get_cfw_name()

    USER_FILE = PyUiConfig.get_ss_user_file()

    HASH_LIMIT = 64 * 1024 * 1024

    TIMEOUT = 20

    BUSY_RETRIES = 5

    FAILURES_IN_A_ROW = 3
