"""Identify the selected ROM, then hand off to Cheevos for that game's progress."""

import json
import os
import signal
import subprocess
import tempfile
import time

from apps.native_app import NativeApp
from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from display.display import Display
from menus.games.utils.cheevos_cache_manager import CheevosCacheManager
from menus.language.language import Language
from utils.py_ui_config import PyUiConfig

class CheevosProgress:
    # The Cheevos app's folder ("cheevosAppDir" in py-ui-config.json), and its headless helper
    # there: saved path matches, then RAOfflineProxy's hasher and RA.
    IDENTIFY_SCRIPT_NAME = "identify-rom.sh"

    # config.json "gameProgress": 1 opens a game (its "pyuiEntry" takes game_id); 2 also ships
    # identify-rom.sh.
    IDENTIFY_CONTRACT = 2

    # The helper's scratch folder is "cheevosIdentifyWorkDir".
    IDENTIFY_TIMEOUT = 60

    # Cheevos writes the helper's results to "cheevosIdentificationsFile"; Spruce reads only its
    # matches, so a game identified before opens without starting the helper.
    SAVED_VERSIONS = (1, 2)

    SAVED_MAX_BYTES = 256 * 1024

    # Above this, RA's ID is virtual (a hash it hasn't marked compatible); the helper decodes it.
    VIRTUAL_GAME_ID_BASE = 1_000_000_000

    @staticmethod
    def _config():
        """Cheevos's config.json, or None when it is missing or malformed."""
        app_dir = PyUiConfig.get_cheevos_app_dir()
        if not app_dir:
            return None
        try:
            with open(os.path.join(app_dir, "config.json")) as source:
                config = json.load(source)
        except (OSError, ValueError):
            return None
        return config if isinstance(config, dict) else None

    @staticmethod
    def _entry(config):
        """Cheevos's entry point inside PyUI (apps/native_app.py), or None."""
        entry = config.get("pyuiEntry") if config is not None else None
        return entry if isinstance(entry, str) and entry else None

    @staticmethod
    def available():
        """Require a Cheevos package that ships the identification helper and opens one game."""
        config = CheevosProgress._config()
        return (
            CheevosProgress._entry(config) is not None
            and type(config.get("gameProgress")) is int
            and config["gameProgress"] >= CheevosProgress.IDENTIFY_CONTRACT
            and os.path.isfile(os.path.join(PyUiConfig.get_cheevos_app_dir(), CheevosProgress.IDENTIFY_SCRIPT_NAME))
        )

    @staticmethod
    def _stop(process):
        """Stop the helper's whole process group without leaving an orphaned lookup."""
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
        except ProcessLookupError:
            process.communicate()

    @staticmethod
    def identify(path):
        """Trust Spruce's loaded mapping, then Cheevos's saved matches; the helper does the rest."""
        game_id = CheevosCacheManager.game_id_for_path(path)
        if not (type(game_id) is int and game_id > 0):
            game_id = CheevosProgress._saved_match(path)
        if type(game_id) is int and game_id > 0:
            return {"status": "matched", "game_id": game_id}
        return CheevosProgress._identify_with_helper(path)

    @staticmethod
    def _saved_match(path):
        """Read the match Cheevos saved for this path; misses and saving stay with the helper."""
        saved_identifications = PyUiConfig.get_cheevos_identifications_file()
        if not saved_identifications:
            return None
        try:
            if os.path.getsize(saved_identifications) > CheevosProgress.SAVED_MAX_BYTES:
                return None
            with open(saved_identifications, encoding="utf-8") as source:
                saved = json.load(source)
            if saved["version"] not in CheevosProgress.SAVED_VERSIONS:
                return None
            result = saved["entries"][os.path.abspath(path)]["result"]
            if result["status"] != "matched":
                return None
            game_id = result["game_id"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if type(game_id) is int and 0 < game_id <= CheevosProgress.VIRTUAL_GAME_ID_BASE:
            return game_id
        return None

    @staticmethod
    def _identify_with_helper(path):
        """Own the helper's scratch so cancellation also cleans up after a forced kill."""
        work_dir = PyUiConfig.get_cheevos_identify_work_dir()
        if not work_dir:
            return {"status": "error", "reason": "unavailable"}
        try:
            os.makedirs(work_dir, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="lookup-", dir=work_dir) as scratch:
                return CheevosProgress._run_helper(path, scratch)
        except OSError:
            return {"status": "error", "reason": "unavailable"}

    @staticmethod
    def _parse_result(output):
        """Accept only the helper's documented results; anything else is a failed lookup."""
        try:
            result = json.loads(output)
        except (TypeError, ValueError):
            result = None
        if not isinstance(result, dict):
            return {"status": "error", "reason": "unavailable"}
        status, game_id = result.get("status"), result.get("game_id")
        if status == "matched" and type(game_id) is int and game_id > 0:
            return {"status": "matched", "game_id": game_id}
        if status == "no_match":
            return {"status": "no_match"}
        if status == "error" and isinstance(result.get("reason"), str):
            return {"status": "error", "reason": result["reason"]}
        return {"status": "error", "reason": "unavailable"}

    @staticmethod
    def _run_helper(path, scratch):
        """Keep Spruce responsive while resolving a ROM; B aborts before any handoff."""
        try:
            process = subprocess.Popen(
                [os.path.join(PyUiConfig.get_cheevos_app_dir(), CheevosProgress.IDENTIFY_SCRIPT_NAME), "--path", os.path.abspath(path), "--work-dir", scratch, "--json"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                start_new_session=True,
            )
        except OSError:
            return {"status": "error", "reason": "unavailable"}
        deadline = time.monotonic() + CheevosProgress.IDENTIFY_TIMEOUT
        try:
            while process.poll() is None:
                Display.display_message(
                    Language.label("checkingGameAchievements", "Checking RetroAchievements...")
                )
                Controller.get_input(timeout=0.08)
                if Controller.last_input() == ControllerInput.B:
                    return {"status": "cancelled"}
                if time.monotonic() >= deadline:
                    return {"status": "error", "reason": "timeout"}
            output, _ = process.communicate()
            # The helper's JSON keeps its reason whatever its exit status; a crash has none.
            return CheevosProgress._parse_result(output)
        except OSError:
            return {"status": "error", "reason": "unavailable"}
        finally:
            if process.poll() is None:
                CheevosProgress._stop(process)

    @staticmethod
    def _error_message(result):
        """Translate stable resolver outcomes without exposing backend error strings."""
        if result.get("status") == "no_match":
            return Language.label(
                "noGameAchievementsMatch", "No known RetroAchievements game matches this ROM's hash."
            )
        messages = {
            "auth": (
                "gameAchievementsLogin",
                "Sign in to RetroAchievements in Spruce or RetroArch first.",
            ),
            "offline": ("gameAchievementsOffline", "Connect to Wi-Fi to identify this game."),
            "network": (
                "gameAchievementsNetwork",
                "RetroAchievements is unavailable. Try again later.",
            ),
            "rate_limited": (
                "gameAchievementsRateLimited",
                "RetroAchievements asked to wait. Try again later.",
            ),
            "hash": ("gameAchievementsHash", "Couldn't identify this ROM format or read its contents."),
            "file": ("gameAchievementsFile", "This ROM file is unavailable."),
            "timeout": ("gameAchievementsTimeout", "Game identification timed out. Try again later."),
            "response": (
                "gameAchievementsResponse",
                "RetroAchievements returned an unexpected response.",
            ),
            "dependency": (
                "gameAchievementsDependency",
                "Game identification needs a compatible RAOfflineProxy.",
            ),
        }
        key, fallback = messages.get(
            result.get("reason"),
            (
                "gameAchievementsUnavailable",
                "Game identification is unavailable. Update Cheevos and try again.",
            ),
        )
        return Language.label(key, fallback)

    @staticmethod
    def show_progress(rom_info):
        """Launch Cheevos only after the resolver returns a valid RA game ID."""
        result = CheevosProgress.identify(rom_info.rom_file_path)
        if result.get("status") == "cancelled":
            return
        game_id = result.get("game_id")
        if result.get("status") != "matched" or type(game_id) is not int or game_id <= 0:
            Display.display_message(CheevosProgress._error_message(result), duration_ms=3500)
            return
        entry = CheevosProgress._entry(CheevosProgress._config())
        if entry is None:
            Display.display_message(CheevosProgress._error_message({}), duration_ms=3500)
            return
        # Inside PyUI, like the Apps menu; B comes back to this game menu.
        NativeApp().run(PyUiConfig.get_cheevos_app_dir(), entry, game_id=game_id)


