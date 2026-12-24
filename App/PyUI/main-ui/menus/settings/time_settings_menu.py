
import shlex
import subprocess
from controller.controller_inputs import ControllerInput
from devices.device import Device
from devices.miyoo.user_config import UserConfig
from menus.settings import settings_menu
from menus.settings.set_time_menu import SetTimeMenu
from utils.logger import PyUiLogger
from utils.py_ui_config import PyUiConfig
from views.grid_or_list_entry import GridOrListEntry


from menus.language.language import Language

class TimeSettingsMenu(settings_menu.SettingsMenu):
    def __init__(self):
        super().__init__()

    def set_timezone(self, input):
        if (ControllerInput.A == input):
            Device.get_device().prompt_timezone_update()

    def get_timezone_mode(self):
        system_config = Device.get_device().get_system_config()
        if hasattr(system_config, "get_timezone_mode"):
            return system_config.get_timezone_mode()
        return "manual"

    def change_timezone_mode_setting(self, input):
        if (ControllerInput.DPAD_LEFT == input or ControllerInput.DPAD_RIGHT == input or ControllerInput.A == input):
            system_config = Device.get_device().get_system_config()
            if not hasattr(system_config, "set_timezone_mode"):
                return
            if self.get_timezone_mode() == "auto":
                system_config.set_timezone_mode("manual")
            else:
                system_config.set_timezone_mode("auto")
                # Detect now rather than at the next network-up. The sync command
                # runs the same code networkservices.sh does, detached because
                # it talks to the network; PyUI picks the result up from the
                # shared config file.
                self.launch_sync_time("timezone detection")

    def launch_sync_time(self, purpose):
        """Start the CFW's time sync ("syncTimeCmd"), detached: it talks to the network."""
        cmd = PyUiConfig.get_sync_time_cmd()
        if not cmd:
            return
        try:
            subprocess.Popen(shlex.split(cmd))
        except Exception as e:
            PyUiLogger.get_logger().error(f"Failed to launch {purpose}: {e}")

    def change_24_hour_clock_setting(self, input):
        if (ControllerInput.DPAD_LEFT == input or ControllerInput.DPAD_RIGHT == input or ControllerInput.A == input):
            UserConfig.set_use_24_hour_clock(
                not UserConfig.use_24_hour_clock())


    def change_sync_time_via_network_setting(self, input):
        if (ControllerInput.DPAD_LEFT == input or ControllerInput.DPAD_RIGHT == input or ControllerInput.A == input):
            enabled = not UserConfig.sync_time_via_network()
            UserConfig.set_sync_time_via_network(enabled)
            if enabled:
                # Apply it here rather than leaving the clock wrong until the
                # next game exit, which is when networkservices.sh would
                # otherwise next run. Detached, because an NTP attempt can take
                # many seconds and the menu must not freeze on it. The script
                # re-reads the toggle and does nothing if the clock is already
                # right, so a stray launch is harmless.
                self.launch_sync_time("time sync")


    def change_am_pm_setting(self, input):
        if (ControllerInput.DPAD_LEFT == input or ControllerInput.DPAD_RIGHT == input or ControllerInput.A == input):
            UserConfig.set_show_am_pm(
                not UserConfig.show_am_pm())


    def set_time(self, input):
        if (ControllerInput.A == input):
            SetTimeMenu().show_menu()

    def get_current_timezone(self):
        system_config = Device.get_device().get_system_config()
        if hasattr(system_config, "get_timezone"):
            return system_config.get_timezone()
        return getattr(system_config, "timezone", None)


    def build_options_list(self):
        option_list = []


        option_list.append(
            GridOrListEntry(
                primary_text=Language.set_time_date(),
                value_text=None,
                image_path=None,
                image_path_selected=None,
                description=None,
                icon=None,
                value=self.set_time
            )
        )

        if(Device.get_device().supports_timezone_setting()):
            option_list.append(
                GridOrListEntry(
                    primary_text=Language.set_timezone(),
                    value_text="<    " + (self.get_current_timezone() or "") + "    >",
                    image_path=None,
                    image_path_selected=None,
                    description=None,
                    icon=None,
                    value=self.set_timezone
                )
            )
            if(Device.get_device().supports_automatic_timezone()):
                mode_auto = self.get_timezone_mode() == "auto"
                option_list.append(
                    GridOrListEntry(
                        primary_text=Language.get("timezoneMode", "Timezone mode"),
                        value_text="<    " + (Language.get("timezoneModeAuto", "Automatic") if mode_auto else Language.get("timezoneModeManual", "Manual")) + "    >",
                        image_path=None,
                        image_path_selected=None,
                        description=Language.get("timezoneModeDesc", "Automatic sets the zone from your network location when online; picking a zone above switches to Manual"),
                        icon=None,
                        value=self.change_timezone_mode_setting
                    )
                )
        else:
            PyUiLogger.get_logger().info("Timezone setting not supported on this Device.get_device().")

        # Only where there is a radio to sync over. Shown for every such device,
        # not just the ones with no RTC, because it is the user's call: turning
        # it off holds the clock wherever they set it, which is the point for
        # anyone timing in-game events off it.
        if(Device.get_device().supports_wifi()):
            option_list.append(
                GridOrListEntry(
                    primary_text=Language.sync_time_via_network(),
                    value_text="<    " +
                    Language.on_off_label(UserConfig.sync_time_via_network()) + "    >",
                    image_path=None,
                    image_path_selected=None,
                    description=None,
                    icon=None,
                    value=self.change_sync_time_via_network_setting
                )
            )

        option_list.append(
            GridOrListEntry(
                primary_text=Language.twenty_four_hour_clock(),
                value_text="<    " +
                 Language.on_off_label(UserConfig.use_24_hour_clock()) + "    >",
                 image_path=None,
                 image_path_selected=None,
                 description=None,
                 icon=None,
                 value=self.change_24_hour_clock_setting
            )
        )
        option_list.append(
                GridOrListEntry(
                    primary_text=Language.show_am_pm(),
                    value_text="<    " +
                    Language.on_off_label(UserConfig.show_am_pm()) + "    >",
                    image_path=None,
                    image_path_selected=None,
                    description=None,
                    icon=None,
                    value=self.change_am_pm_setting
               )
        )

        return option_list

