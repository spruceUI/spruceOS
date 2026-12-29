import json
import logging
import os
import subprocess

from utils.logger import PyUiLogger
from utils.py_ui_config import PyUiConfig

class CfwSystemConfig():
    _data = {}
    _config_path = None

    @classmethod
    def init(cls, config_path):
        cls._config_path = config_path
        cls.reload_config()

    @classmethod
    def reload_config(cls):
        try:
            if(cls._config_path is not None):
                with open(cls._config_path, 'r', encoding='utf-8') as f:
                    cls._data = json.load(f)
        except Exception:
            cls._data = {}

        level = cls.get_log_level()
        if level is not None:
            PyUiLogger.set_level(level)

    @classmethod
    def get_log_level(cls):
        setting = PyUiConfig.get_verbose_logging_setting()
        if setting is None:
            return None
        category, name = setting
        return logging.DEBUG if cls.get_selected_value(category, name) == "True" else logging.WARNING

    @classmethod
    def save_config(cls):
        """Save the current _data back to the JSON file, whole or not at all: it is staged
        beside the file and renamed over it, so a power cut or full card can't truncate it."""
        tmp_path = f"{cls._config_path}.tmp"
        try:
            with open(tmp_path, 'w', encoding='utf-8') as f:
                json.dump(cls._data, f, indent=4)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, cls._config_path)
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    @classmethod
    def get_categories(cls):
        """Return a list of all category names under menuOptions."""
        return list(cls._data.get('menuOptions', {}).keys())

    @classmethod
    def get_menu_options(cls, category):
        """Return the menu options. If category is given, return only that category."""
        menu_options = cls._data.get('menuOptions', {})
        if category:
            return menu_options.get(category, {})
        return menu_options

    @classmethod
    def get_menu_option(cls, category, name):
        """Return a specific menu option by category and name, or None if not found.

        name is an option's key, or for an option nested in a "subMenu" the path of keys
        to it: ("enableService", "signIn") is
        menuOptions[category].enableService.subMenu.options.signIn.
        """
        path = cls.option_path(name)
        option = cls._data.get('menuOptions', {}).get(category, {}).get(path[0])
        for key in path[1:]:
            if not isinstance(option, dict):
                return None
            option = cls.sub_menu_options(option).get(key)
        return option

    @staticmethod
    def option_path(name):
        """An option's name as a tuple of keys, whether given as one key or a path."""
        return tuple(name) if isinstance(name, (list, tuple)) else (name,)

    @staticmethod
    def sub_menu_options(option):
        """The options nested in an option's "subMenu", or {} when it has none."""
        sub_menu = option.get('subMenu')
        if not isinstance(sub_menu, dict):
            return {}
        options = sub_menu.get('options')
        return options if isinstance(options, dict) else {}


    @classmethod
    def set_menu_option(cls, category, name, selected_value):
        """
        Update a specific menu option's selected value by category and name (a key, or
        a path of keys for a nested option, as get_menu_option takes).
        """
        option = cls.get_menu_option(category, name)
        if option is not None:
            option['selected'] = selected_value

            cls.save_config()
            change_cmd = option.get('changeCmd')
            if change_cmd:
                try:
                    import shlex
                    command = shlex.split(change_cmd)
                    subprocess.run(command + [str(selected_value)], check=True)
                except subprocess.CalledProcessError as e:
                    PyUiLogger.get_logger().error(f"Command failed: {change_cmd} -> exit {e.returncode}")
                except Exception as e:
                    PyUiLogger.get_logger().error(f"Command failed: {change_cmd} -> {type(e).__name__}")
            cls.reload_config()
        else:
            # Optional: log or raise if not found
            pass
    @classmethod
    def get_selected_value(cls, category, name):
        """Return the selected value of a menu option, or None if not found."""
        option = cls.get_menu_option(category, name)
        if option:
            return option.get('selected')
        return None
