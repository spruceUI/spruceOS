import json
import os

from utils.logger import PyUiLogger


class LcdFrequency:
    # Shared with the shell helpers (miyoo_lcd_frequency.sh), which live beside it
    TABLE_PATH = "/mnt/SDCARD/spruce/scripts/platform/utils/miyoo/miyoo_lcd_frequency.json"
    _table = None

    @staticmethod
    def model(model_key):
        if LcdFrequency._table is None:
            try:
                with open(LcdFrequency.TABLE_PATH, "r") as f:
                    LcdFrequency._table = json.load(f)
            except Exception as e:
                PyUiLogger.get_logger().warning(f"Unable to read LCD frequency table: {e}")
                LcdFrequency._table = {}
                return None
        entry = LcdFrequency._table.get("models", {}).get(model_key)
        if entry is None:
            return None
        profile = LcdFrequency._table.get("profiles", {}).get(entry.get("profile"))
        if profile is None:
            return None
        return {**profile, **entry}

    @staticmethod
    def is_supported(model_key):
        entry = LcdFrequency.model(model_key)
        return entry is not None and os.path.exists(entry["period_node"])

    @staticmethod
    def options(model_key):
        if not LcdFrequency.is_supported(model_key):
            return []
        return [0] + sorted(int(hz) for hz in LcdFrequency.model(model_key)["frequencies"])

    @staticmethod
    def active_hz(model_key, selected):
        try:
            hz = int(selected)
        except (TypeError, ValueError):
            return 0
        if LcdFrequency.is_supported(model_key) and str(hz) in LcdFrequency.model(model_key)["frequencies"]:
            return hz
        return 0

    @staticmethod
    def raw_level(model_key, hz, level):
        entry = LcdFrequency.model(model_key)
        if not hz or entry is None:
            return None
        freq = entry["frequencies"].get(str(hz))
        if freq is None:
            return None
        level = max(0, min(10, int(level)))
        return freq["min"] + level * (freq["max"] - freq["min"]) // 10

    @staticmethod
    def period_value(model_key, hz):
        entry = LcdFrequency.model(model_key)
        if entry is None:
            return None
        if not hz:
            hz = entry["default_hz"]
        if entry["period_unit"] == "ns":
            return 1000000000 // hz
        return hz

    @staticmethod
    def write_period(model_key, hz):
        try:
            entry = LcdFrequency.model(model_key)
            if entry is None or not os.path.exists(entry["period_node"]):
                return
            with open(entry["period_node"], "w") as f:
                f.write(str(LcdFrequency.period_value(model_key, hz)))
        except Exception as e:
            PyUiLogger.get_logger().warning(f"Unable to write LCD frequency period: {e}")

    @staticmethod
    def label(hz):
        if hz == 0:
            from menus.language.language import Language
            return Language.get("lcdFrequencyDefault", "Default")
        if hz < 1000:
            return f"{hz} Hz"
        khz = f"{hz / 1000:.1f}"
        if khz.endswith(".0"):
            khz = khz[:-2]
        return f"{khz} kHz"
