import json
import os
import re
import tempfile

from devices.utils.process_runner import ProcessRunner
from utils.logger import PyUiLogger


class StockSettings:
    """The Miyoo Minis' own settings file. Their keymon saves the volume in it on every press."""

    def __init__(self, path="/appconfigs/system.json"):
        self.path = path

    def volume(self):
        """The saved volume (0-20), or None when it can't be read."""
        if not os.path.exists(self.path):
            PyUiLogger.get_logger().warning(f"File not found: {self.path}")
            return None
        # keymon leaves stale bytes after the closing brace, so strict JSON fails on
        # every press; scan for `"vol" : number` instead.
        try:
            with open(self.path, "r", encoding="utf-8", errors="ignore") as f:
                m = re.search(r'"vol"\s*:\s*(\d+)', f.read())
            return int(m.group(1)) if m else None
        except Exception as e:
            PyUiLogger.get_logger().warning(f"Volume read failed for {self.path}: {e}")
            return None

    def set(self, key, value):
        path = self.path
        try:
            # Only proceed if file exists
            if not os.path.isfile(path):
                PyUiLogger.get_logger().warning(f"{path} does not exist, cannot store {key}")
                return

            # On the OG Mini and the V4 this file is empty, which sent every write
            # through the sed fallback below where there was nothing to match. Say
            # so rather than spawning a sed per setting on every boot to no effect.
            if os.path.getsize(path) == 0:
                PyUiLogger.get_logger().warning(f"{path} is empty, cannot store {key}")
                return

            # Load existing JSON (fail silently if invalid)
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)

            # Only update if it's a dict
            if not isinstance(data, dict):
                return

            data[key] = value

            # Atomic write back to same file
            dir_name = os.path.dirname(path) or "."
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=dir_name,
                delete=False
            ) as tmp:
                json.dump(data, tmp, indent=2)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp_path = tmp.name

            os.replace(tmp_path, path)

        except Exception:
            try:
                # Escape key for safety (basic)
                safe_key = key.replace('"', r'\"')

                # sed regex:
                # ("key"\s*:\s*)   -> capture key + colon + any whitespace
                # [^,}]*           -> match existing value (until , or })
                # replace with new value
                sed_expr = rf's/("{safe_key}"[[:space:]]*:[[:space:]]*)[^,}}]*/\1{value}/'

                ProcessRunner.run(
                    ["sed", "-i", "-r", sed_expr, path],
                    check=False,print=True
                )
            except Exception:
                pass
