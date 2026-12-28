"""The CFW settings menu's generic keys: nested subMenu groups, info and action rows,
valueCmd / visibleCmd / actionCmd and confirm, and saving nested values."""
import json
import sys
import unittest
from unittest import mock

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

from controller.controller_inputs import ControllerInput
from devices.device import Device
from menus.language.language import Language
from menus.settings import settings_menu
from menus.settings.cfw_system_sub_menu import CfwSystemSubMenu
from utils.cfw_system_config import CfwSystemConfig

CATEGORY = "Network Settings"


class CfwSettingsMenuTest(unittest.TestCase):
    CONFIG = {"menuOptions": {CATEGORY: {
        "enableService": {
            "display": "Enable Service",
            "options": ["True", "False"],
            "selected": "False",
            "subMenu": {
                "display": "Service Configuration",
                "description": "Set the service up",
                "showWhen": "True",
                "options": {
                    "connection": {"display": "Connection", "type": "info", "valueCmd": "svc state"},
                    "address": {"display": "Address", "type": "info", "valueCmd": "svc ip", "visibleCmd": "svc running"},
                    "signIn": {"display": "Sign in", "type": "action", "actionCmd": "svc login",
                               "visibleCmd": "svc needs_login"},
                    "logOut": {"display": "Log out", "type": "action", "confirm": ["Log out of the service?"],
                               "actionCmd": "svc logout", "visibleCmd": "svc running"},
                },
            },
        },
    }}}

    class Top(settings_menu.SettingsMenu):
        def build_options_list(self):
            return self.build_options_list_from_config_menu_options(CATEGORY)

    def setUp(self):
        self.config_path = TestSupport.write_json(TestSupport.temp_dir(self) / "spruce-config.json", self.CONFIG)
        saved = (getattr(CfwSystemConfig, "_data", None), getattr(CfwSystemConfig, "_config_path", None))
        self.addCleanup(self.restore_config, saved)
        CfwSystemConfig.init(str(self.config_path))
        self.running = False
        self.commands_run = []
        self.actions = []
        values = self.values()
        for target in (Device, Language, settings_menu.SettingsMenu):
            for name, value in values.items():
                if name in vars(target) or (target is settings_menu.SettingsMenu and hasattr(target, name)):
                    patcher = mock.patch.object(target, name, value)
                    patcher.start()
                    self.addCleanup(patcher.stop)
        self.patch_run_command(lambda command: self.actions.append(command) or 0)

    @staticmethod
    def restore_config(saved):
        CfwSystemConfig._data, CfwSystemConfig._config_path = saved

    def values(self):
        test = self

        def fake_cmd_result(menu, cmd):
            cache = menu.__dict__.setdefault("_option_cmd_cache", {})
            if cmd not in cache:
                test.commands_run.append(cmd)
                sub = cmd.split()[-1]
                cache[cmd] = {
                    "state": (0, "Connected" if test.running else "Sign in required"),
                    "ip": (0, "100.64.0.1"),
                    "running": (0 if test.running else 1, ""),
                    "needs_login": (1 if test.running else 0, ""),
                }[sub]
            return cache[cmd]

        return {
            "supports_device": staticmethod(lambda devices: True),
            "menu_option_display": classmethod(lambda cls, d: d),
            "menu_option_description": classmethod(lambda cls, d: d),
            "menu_option_value": classmethod(lambda cls, v: "" if v is None else str(v)),
            "replace_dynamic_text_in_description": lambda menu, d: d,
            "option_cmd_result": fake_cmd_result,
        }

    def patch_run_command(self, fake):
        patcher = mock.patch.object(settings_menu.ScriptApp, "run_command", staticmethod(fake))
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def rows_view(rows):
        return [(r.get_primary_text(), r.get_value_text()) for r in rows]

    def test_submenu_row_shows_only_when_the_parent_matches(self):
        top = self.Top()
        self.assertNotIn("Service Configuration", [r.get_primary_text() for r in top.build_options_list()])
        CfwSystemConfig.get_menu_option(CATEGORY, "enableService")["selected"] = "True"
        names = [r.get_primary_text() for r in top.build_options_list()]
        index = names.index("Enable Service")
        self.assertEqual(names[index + 1], "Service Configuration")

    def test_rows_follow_the_commands(self):
        sub = CfwSystemSubMenu(CATEGORY, ("enableService",), "Service Configuration")
        self.assertEqual(sub.get_title(), "Service Configuration")
        rows = sub.build_options_list()
        self.assertEqual(self.rows_view(rows), [("Connection", "Sign in required"), ("Sign in", None)])
        count = len(self.commands_run)
        sub.build_options_list()
        self.assertEqual(len(self.commands_run), count, "commands ran again on a rebuild")

        rows[1].get_value()(ControllerInput.DPAD_LEFT)
        self.assertEqual(self.actions, [])
        self.running = True
        rows[1].get_value()(ControllerInput.A)
        self.assertEqual(self.actions[-1][-1], "login")
        rows = sub.build_options_list()
        self.assertEqual(self.rows_view(rows),
                         [("Connection", "Connected"), ("Address", "100.64.0.1"), ("Log out", None)])

    def test_confirm_before_an_action(self):
        self.running = True
        sub = CfwSystemSubMenu(CATEGORY, ("enableService",), "Service Configuration")
        rows = sub.build_options_list()
        sub.confirm_prompt = lambda title, lines: False
        rows[2].get_value()(ControllerInput.A)
        self.assertEqual(self.actions, [])
        sub.confirm_prompt = lambda title, lines: lines == ["Log out of the service?"]
        rows[2].get_value()(ControllerInput.A)
        self.assertEqual(self.actions[-1][-1], "logout")

    def test_nested_values_save_by_path(self):
        option = CfwSystemConfig.get_menu_option(CATEGORY, ("enableService", "signIn"))
        option["options"], option["selected"] = ["A", "B"], "A"
        CfwSystemConfig.set_menu_option(CATEGORY, ("enableService", "signIn"), "B")
        saved = json.loads(self.config_path.read_text())
        self.assertEqual(saved["menuOptions"][CATEGORY]["enableService"]["subMenu"]["options"]["signIn"]["selected"], "B")
        self.assertEqual(CfwSystemConfig.get_selected_value(CATEGORY, ("enableService", "signIn")), "B")
        self.assertEqual(CfwSystemConfig.get_selected_value(CATEGORY, "enableService"), "False")
        self.assertIsNone(CfwSystemConfig.get_menu_option(CATEGORY, ("nope", "x")))

    def test_a_failed_save_leaves_the_file_whole(self):
        before = self.config_path.read_text()
        failures = {
            "card full mid-write": mock.patch("utils.cfw_system_config.json.dump", side_effect=self.write_half),
            "rename failed": mock.patch("utils.cfw_system_config.os.replace", side_effect=OSError("I/O error")),
        }
        for reason, failure in failures.items():
            with self.subTest(reason):
                with failure, self.assertRaises(OSError):
                    CfwSystemConfig.save_config()
                self.assertEqual(self.config_path.read_text(), before)
                self.assertEqual([p.name for p in self.config_path.parent.iterdir()], [self.config_path.name])

    @staticmethod
    def write_half(data, file, **kwargs):
        file.write('{"menuOptions": {')
        raise OSError("No space left on device")


class EnumEntryTest(unittest.TestCase):
    """Left and right on an enum row step its value, wrapping, and save it."""

    def setUp(self):
        self.saved = []
        self.menu = object.__new__(CfwSettingsMenuTest.Top)

    def entry(self, current):
        return self.menu.build_enum_entry("Resize", lambda: current, self.saved.append)

    def test_left_and_right_step_and_wrap(self):
        from display.resize_type import ResizeType
        entry = self.entry(ResizeType.FIT)
        self.assertEqual(entry.get_value_text(), "<    FIT    >")
        entry.get_value()(ControllerInput.DPAD_RIGHT)
        entry.get_value()(ControllerInput.DPAD_LEFT)
        entry.get_value()(ControllerInput.A)
        self.assertEqual(self.saved, [ResizeType.ZOOM, ResizeType.NONE])

    def test_view_type_row_skips_popup(self):
        from views.view_type import ViewType
        self.menu.change_view_type(ControllerInput.DPAD_RIGHT, lambda: ViewType.TEXT_ONLY, self.saved.append)
        self.menu.change_view_type(ControllerInput.DPAD_LEFT, lambda: ViewType.ICON_AND_DESC, self.saved.append)
        self.assertEqual(self.saved, [ViewType.CAROUSEL, ViewType.CAROUSEL])


class OptionCommandTest(unittest.TestCase):
    """valueCmd / visibleCmd really run, with their output and exit status."""

    def test_runs_the_command(self):
        menu = object.__new__(CfwSettingsMenuTest.Top)
        python = sys.executable.replace("\\", "/")
        status, output = menu.option_cmd_result(f'"{python}" -c "print(\'hello\'); raise SystemExit(3)"')
        self.assertEqual((status, output), (3, "hello"))

    def test_a_command_that_will_not_start(self):
        menu = object.__new__(CfwSettingsMenuTest.Top)
        with self.assertLogs(TestSupport.LOGGER_NAME, level="DEBUG"):
            status, _ = menu.option_cmd_result("no-such-command-pyui-test")
        self.assertNotEqual(status, 0)


if __name__ == "__main__":
    unittest.main()
