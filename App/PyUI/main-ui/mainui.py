import gc
if __name__ == "__main__":
    # Startup allocates a lot and frees little, so collecting garbage during it is wasted
    # time. finish_startup turns it back on, or main() in the helper modes. Not when an app
    # imports this module: nothing would turn it on again.
    gc.disable()
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
from types import SimpleNamespace
from devices.device import Device
from devices.device_factory import DeviceFactory, initialize_device  # noqa: F401  (apps import mainui.initialize_device)
from devices.miyoo.user_config import UserConfig
from menus.app.hidden_apps_manager import AppsManager
from menus.games.utils.collections_manager import CollectionsManager
from menus.games.utils.custom_gameswitcher_list_manager import CustomGameSwitcherListManager
from menus.games.utils.favorites_manager import FavoritesManager
from menus.games.utils.recents_manager import RecentsManager
from menus.language.language import Language
import sdl2

from menus.main_menu import MainMenu
from menus.menu_preloader import MenuPreloader
from controller.controller import Controller
from display.display import Display
from themes.theme import Theme
from utils.cfw_system_config import CfwSystemConfig
from utils.config_copier import ConfigCopier
from utils.logger import PyUiLogger
from utils.prestart import Prestart
from utils.py_ui_config import PyUiConfig
from utils.py_ui_state import PyUiState
from utils.time_logger import TimeLogger
from utils.audio_reopen_signal import AudioReopenSignal
from utils.shutdown import Shutdown
from utils.startup_files import StartupFiles
from utils.ui_thread_priority import UiThreadPriority



# name: (default, required, help). The CFW's launcher (and desktop.py) always passes the required ones.
ARGUMENTS = {
    'logDir': (None, True, 'Directory to store logs'),
    'pyUiConfig': (None, True, 'Location of PyUI config'),
    'device': ('MIYOO_FLIP', False, 'The device type (MIYOO_FLIP or TRIMUI_BRICK)'),
    'cfwConfig': (None, False, 'Path to the systems json config'),
    'msgDisplay': (None, False, 'A message to display and then exit'),
    'msgDisplayTimeMs': (None, False, 'How long to display the message'),
    'msgDisplayRealtime': (None, False, 'Reads from stdin to display messages'),
    'msgDisplayRealtimePort': (None, False, 'Reads from the passed in port to display messages'),
    'optionListFile': (None, False, 'Runs in a mode to just display a list of options'),
    'optionListTitle': (None, False, 'Title to display if option list is provided'),
    'buttonListenerMode': (None, False, 'Just run and output button presses'),
    'startupInitOnly': (None, False, 'Only run startup sequences for the device'),
}


def parse_plain_arguments(argv):
    """The arguments when they are all plain "-name value" pairs, as the launcher passes them;
    None for anything else, which is left to argparse. Loading argparse on every launch is slow."""
    values = {name: default for name, (default, _, _) in ARGUMENTS.items()}
    if len(argv) % 2:
        return None
    for option, value in zip(argv[::2], argv[1::2]):
        if option[:1] != '-' or option[1:] not in ARGUMENTS or value.startswith('-'):
            return None
        values[option[1:]] = value
    if any(required and values[name] is None for name, (_, required, _) in ARGUMENTS.items()):
        return None
    return SimpleNamespace(**values)


def parse_arguments():
    args = parse_plain_arguments(sys.argv[1:])
    if args is not None:
        return args
    import argparse
    parser = argparse.ArgumentParser()
    for name, (default, required, description) in ARGUMENTS.items():
        parser.add_argument('-' + name, type=str, default=default, required=required, help=description)
    return parser.parse_args()

def log_renderer_info():
    num = sdl2.SDL_GetNumRenderDrivers()
    for i in range(num):
        info = sdl2.SDL_RendererInfo()
        sdl2.SDL_GetRenderDriverInfo(i, info)
        PyUiLogger.get_logger().info(f"Found Renderer {i}: {info.name.decode()}")

    num = sdl2.SDL_GetNumVideoDrivers()
    for i in range(num):
        PyUiLogger.get_logger().info(f"Found Video Decoder {i}: {sdl2.SDL_GetVideoDriver(i).decode()}")

def background_startup():
    FavoritesManager.initialize(Device.get_device().get_favorites_path())
    RecentsManager.initialize(Device.get_device().get_recents_path())
    CustomGameSwitcherListManager.initialize()
    CollectionsManager.initialize(Device.get_device().get_collections_path())
    AppsManager.initialize(Device.get_device().get_apps_config_path())

def start_first_status_reads():
    """Read what the top bar shows beside theme and display setup. Of these, the first frame only
    waits for the battery."""
    device = Device.get_device()
    threading.Thread(target=device.begin_first_status_reads(), name="RadioStatus", daemon=True).start()
    threading.Thread(target=device.read_first_battery_status, name="BatteryStatus", daemon=True).start()


def start_background_threads():
    startup_thread = threading.Thread(target=Device.get_device().perform_startup_tasks)
    startup_thread.start()

    # Background favorites/recents init thread
    background_thread = threading.Thread(target=background_startup)
    background_thread.start()

    # Follows the USB audio route for as long as the menu runs
    audio_route_thread = threading.Thread(target=Device.get_device().watch_audio_route, name="AudioRoute", daemon=True)
    audio_route_thread.start()

    # Asking the device scripts whether to close idle audio runs a script, so not here
    threading.Thread(target=Device.get_device().apply_audio_idle_release, name="AudioIdle", daemon=True).start()

    # spruce asks for a reopen of the audio output with SIGWINCH (a new route, the A30 waking)
    AudioReopenSignal().listen(Device.get_device().get_audio_system().audio_reopen)

def run_first_frame_cmd():
    """Let the CFW start work it held back so it would not compete with PyUI's startup."""
    cmd = PyUiConfig.get_first_frame_cmd()
    if not cmd or not os.path.exists(cmd):
        return
    try:
        # Its own session, so it outlives this PyUI when a game launch follows at once
        subprocess.Popen([cmd], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        PyUiLogger.get_logger().warning(f"Could not run the first frame command {cmd}: {e}")


def save_startup_files_and_preload_menus():
    # In this order: the list is of what the first frame needed, which the preload adds to.
    StartupFiles().save()
    MenuPreloader().preload()


def finish_startup():
    """Release the startup clock and warm optional data after the first frame."""
    # What startup made stays for as long as PyUI runs: keep later collections off it.
    gc.freeze()
    gc.enable()
    threading.Thread(target=Device.get_device().set_cpu_normal, daemon=True).start()
    threading.Thread(target=run_first_frame_cmd, name="FirstFrameCmd", daemon=True).start()
    if not MainMenu().opens_on_games():
        Device.get_device().get_game_system_utils().prefetch_active_systems()
    threading.Thread(target=save_startup_files_and_preload_menus, name="MenuPreload", daemon=True).start()
    from menus.games.utils.cheevos_cache_manager import CheevosCacheManager
    CheevosCacheManager.initialize()


def verify_config_exists(config_path):
    # Determine the directory where this script resides
    script_dir = Path(__file__).resolve().parent
    source = script_dir / 'config.json'

    ConfigCopier.ensure_config(config_path, source)

def check_for_msg_display(args):
    if(args.msgDisplay):
        duration = 2000
        if(args.msgDisplayTimeMs):
            try:
                duration = int(args.msgDisplayTimeMs)
            except Exception as e:
                PyUiLogger.get_logger().error(f"Error parsing message duration: ", exc_info=True)

        try:
            Display.display_message(Language.shell_message(args.msgDisplay), duration)
        except Exception as e:
            PyUiLogger.get_logger().error(f"Error displaying message: ", exc_info=True)

        sys.exit(0)

def check_for_option_list_file(args):
    if(args.optionListFile):
        from option_select_ui import OptionSelectUI
        OptionSelectUI.display_option_list(args.optionListTitle,args.optionListFile, True)

def check_for_msg_display_realtime(args):
    if(args.msgDisplayRealtime):
        try:
            for line in sys.stdin:
                PyUiLogger.get_logger().info(f"Waiting on next message")
                message = line.strip()
                PyUiLogger.get_logger().info(f"Received Message : {message}")
                if message == "EXIT_APP":
                    break

                if message.startswith("RENDER_IMAGE:"):
                    option_list_file = message[len("RENDER_IMAGE:"):].strip()
                    PyUiLogger.get_logger().info(f"Rendering image from path: {option_list_file}")
                    Display.display_image(option_list_file)
                elif message.startswith("OPTION_LIST:"):
                    option_list_file = message[len("OPTION_LIST:"):].strip()
                    PyUiLogger.get_logger().info(f"Option list file: {option_list_file}")
                    from option_select_ui import OptionSelectUI
                    OptionSelectUI.display_option_list("",option_list_file, False)
                else:
                    Display.display_message(Language.shell_message(message))
                    
        except Exception as e:
            PyUiLogger.get_logger().error("Error processing messages: ", exc_info=True)
        PyUiLogger.get_logger().info(f"Exitting...")
        sys.exit(0)

def check_for_msg_display_socket_based(args):
    if(args.msgDisplayRealtimePort):
        from utils.realtime_message_network_listener import RealtimeMessageNetworkListener
        RealtimeMessageNetworkListener(args.msgDisplayRealtimePort).start()

def check_for_button_listener_mode(args):
    if(args.buttonListenerMode):
        from utils.button_listener import ButtonListener
        print("Running in button listener mode")
        ButtonListener().start()

def check_for_startup_init_only(args):
    if(args.startupInitOnly):
        print("Running in startup init only mode")
        Device.get_device().startup_init(include_wifi=False)
        sys.exit(0)

def main():
    Prestart().wait(meanwhile=lambda: DeviceFactory().import_early(sys.argv))
    args = parse_arguments()
    # Keep startup quiet until the saved logging preference has been loaded.
    PyUiLogger.init(args.logDir, "PyUI", level=logging.WARNING)

    #log_renderer_info()

    with TimeLogger().log_timing("Entire Startup initialization", PyUiLogger.get_logger()):    

        with TimeLogger().log_timing("Config initialization", PyUiLogger.get_logger()):    
            verify_config_exists(args.pyUiConfig)
            PyUiConfig.init(args.pyUiConfig)
            UserConfig.reload_config()
            CfwSystemConfig.init(args.cfwConfig)
            PyUiLogger.set_level(CfwSystemConfig.get_log_level() or logging.DEBUG)
            PyUiLogger.get_logger().info(f"{args}")
            Language.init()

        main_ui_mode = True

        if(args.msgDisplayRealtime or args.msgDisplay or args.msgDisplayRealtimePort or args.optionListFile or args.buttonListenerMode):
            main_ui_mode = False
            gc.enable()

        if main_ui_mode:
            # Before the slow part of startup, so a power-off during it still gets the farewell.
            Shutdown.get_shutdown().listen()

        with TimeLogger().log_timing("Device initialization", PyUiLogger.get_logger()):
            DeviceFactory().initialize_device(args.device, main_ui_mode)

        # TZ only lives in the environment, so the saved zone has to be put back
        # every launch. Do it before anything reads the clock, and before any
        # emulator is launched, since they inherit it from here.
        Device.get_device().restore_saved_timezone()

        PyUiState.init(Device.get_device().get_state_path())

        selected_theme = os.path.join(PyUiConfig.get("themeDir"), Device.get_device().get_system_config().get_theme())
        check_for_button_listener_mode(args)
        check_for_startup_init_only(args)

        # The helper modes and startupInitOnly (which has exited by now) show no menu, so
        # they skip this and the Roms scan below.
        if main_ui_mode:
            start_first_status_reads()

        defer_audio = main_ui_mode and Device.get_device().defer_startup_audio()
        with TimeLogger().log_timing("Theme initialization", PyUiLogger.get_logger()):    
            Theme.init(
                selected_theme, Device.get_device().screen_width(), Device.get_device().screen_height(),
                setup_audio=not defer_audio,
            )

        # Overlaps the SD-bound Roms scan with the display bring-up when the first screen shows
        # it. Otherwise it would only hold up that screen's own reads: see finish_startup.
        if main_ui_mode and MainMenu().opens_on_games():
            Device.get_device().get_game_system_utils().prefetch_active_systems()

        with TimeLogger().log_timing("Display initialization", PyUiLogger.get_logger()):    
            Display.init()
        if defer_audio:
            # Let the worker open audio while the menu draws, after SDL video is ready.
            Theme.init_audio(queue_click=True)
        with TimeLogger().log_timing("Display Present", PyUiLogger.get_logger()):    
            Display.present()
        
        #2nd init is just to allow scaling if needed
        Theme.convert_theme_if_needed(selected_theme, Device.get_device().screen_width(), Device.get_device().screen_height(),
                                      apply_options=main_ui_mode)
        Controller.init()
        if main_ui_mode:
            Shutdown.get_shutdown().arm(Display.present_farewell, Controller.controller_interface.signal_wakeup_fd())

        Device.get_device().perform_sdcard_ro_check()

        check_for_msg_display(args)
        check_for_msg_display_realtime(args)
        check_for_msg_display_socket_based(args)
        check_for_option_list_file(args)

    main_menu = MainMenu()
    main_menu.build_startup_menu()

    start_background_threads()
    # Keep the startup clock through the first visible frame. Optional proxy
    # reads can then run while the user is at Home, rather than competing with it.
    Display.after_next_present(finish_startup)
    Display.next_frame.start()
    UiThreadPriority().raise_current_thread()
    keep_running = True
    PyUiLogger.get_logger().info("Entering main loop")
    while(keep_running):
        try:
            main_menu.run_main_menu_selection()
        except Exception as e:
            PyUiLogger.get_logger().exception("Unhandled exception occurred")
            PyUiState.clear()
            sys.exit()

def sigterm_handler(signum, frame):
    PyUiLogger.get_logger().info(f"Received SIGTERM (Signal {signum}). Shutting down...")
    sys.exit() # Exit gracefully

def exit_without_teardown():
    """Joins non-daemon threads and flushes the log, then skips the interpreter teardown that
    sys.exit() would add: 0.25 s on the Mini Plus, paid before every app or game starts.
    No other exit hooks run, including the one that stops idle ThreadPoolExecutor workers:
    shut an executor down before exiting (a with-block does), or the join waits forever."""
    main_thread = threading.main_thread()
    for thread in threading.enumerate():
        if thread is not main_thread and not thread.daemon:
            thread.join()
    PyUiState.writer.flush()
    logging.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)

if __name__ == "__main__":
    signal.signal(signal.SIGTERM, sigterm_handler)
    try:
        main()
    except SystemExit:
        # Every exit is a sys.exit() (always status 0); other exceptions keep their traceback.
        pass
    exit_without_teardown()
