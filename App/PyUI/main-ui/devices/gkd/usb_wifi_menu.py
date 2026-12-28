import socket
from pathlib import Path
from menus.settings.wifi_menu import WifiMenu

from display.display import Display
from menus.language.language import Language
from utils.logger import PyUiLogger

class USBWifiMenu(WifiMenu):
    def __init__(self):
        super().__init__()

    def adapter_is_connected(self):
        interfaces = Path("/sys/class/net/")

        for i in interfaces.iterdir():
            if i.name.startswith("eth") or i.name.startswith("wlan"):
                return True

        return False

    def wired_address(self):
        """The IPv4 address of a wired adapter, or None."""
        try:
            import psutil
            for address in psutil.net_if_addrs().get("eth0") or []:
                if address.family == socket.AF_INET:
                    return address.address
        except Exception as e:
            PyUiLogger.get_logger().warning(f"Could not read the wired address: {e}")
        return None

    def show_wifi_menu(self):
        if self.adapter_is_connected():
            super().show_wifi_menu()
        else:
            message = Language.label("usbWifiAdapterNotConnected",
                    "USB adapter not connected.\n"
                    "Connect a compatible adapter to use WiFi.")
            Display.display_message(message, 5000)
