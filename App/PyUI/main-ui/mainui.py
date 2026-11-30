import argparse
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
from devices.device import Device
from devices.device_factory import initialize_device
from devices.miyoo.user_config import UserConfig
from menus.app.hidden_apps_manager import AppsManager
from menus.games.utils.collections_manager import CollectionsManager
from menus.games.utils.custom_gameswitcher_list_manager import CustomGameSwitcherListManager
from menus.games.utils.favorites_manager import FavoritesManager
from menus.games.utils.recents_manager import RecentsManager
from menus.language.language import Language
import sdl2

from menus.main_menu import MainMenu
from controller.controller import Controller
from display.display import Display
from themes.theme import Theme
from utils.cfw_system_config import CfwSystemConfig
from utils.config_copier import ConfigCopier
from utils.logger import PyUiLogger
from utils.py_ui_config import PyUiConfig
from utils.py_ui_state import PyUiState
from utils.time_logger import log_timing
from utils import audio_reopen_signal, shutdown



def parse_arguments():
    parser = argparse.ArgumentParser()
    parser.add_argument('-logDir', type=str, default='/mnt/SDCARD/pyui/logs/', help='Directory to store logs')
    parser.add_argument('-pyUiConfig', type=str, default='/mnt/SDCARD/Saves/pyui-config.json', help='Location of PyUI config')
    parser.add_argument('-device', type=str, default='MIYOO_FLIP', help='The device type (MIYOO_FLIP or TRIMUI_BRICK)')
    parser.add_argument('-cfwConfig', type=str, default=None, help='Path to the systems json config')
    parser.add_argument('-msgDisplay', type=str, default=None, help='A message to display and then exit')
    parser.add_argument('-msgDisplayTimeMs', type=str, default=None, help='How long to display the message')
    parser.add_argument('-msgDisplayRealtime', type=str, default=None, help='Reads from stdin to display messages')
    parser.add_argument('-msgDisplayRealtimePort', type=str, default=None, help='Reads from the passed in port to display messages')
    parser.add_argument('-optionListFile', type=str, default=None, help='Runs in a mode to just display a list of options')
    parser.add_argument('-optionListTitle', type=str, default=None, help='Title to display if option list is provided')
    parser.add_argument('-buttonListenerMode', type=str, default=None, help='Just run and output button presses')
    parser.add_argument('-startupInitOnly', type=str, default=None, help='Only run startup sequences for the device')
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

def warm_wifi_status():
    """Overlap the first blocking Wi-Fi status read with theme and display setup."""
    def read_status():
        try:
            Device.get_device().get_wifi_status()
        except Exception:
            PyUiLogger.get_logger().exception("Wi-Fi status warm-up failed")

    threading.Thread(target=read_status, name="WifiStatus", daemon=True).start()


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
    audio_reopen_signal.listen(Device.get_device().get_audio_system().audio_reopen)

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


def finish_startup():
    """Release the startup clock and warm optional data after the first frame."""
    threading.Thread(target=Device.get_device().set_cpu_normal, daemon=True).start()
    threading.Thread(target=run_first_frame_cmd, name="FirstFrameCmd", daemon=True).start()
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
    args = parse_arguments()
    # Keep startup quiet until the saved logging preference has been loaded.
    PyUiLogger.init(args.logDir, "PyUI", level=logging.WARNING)

    #log_renderer_info()

    with log_timing("Entire Startup initialization", PyUiLogger.get_logger()):    

        with log_timing("Config initialization", PyUiLogger.get_logger()):    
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

        if main_ui_mode:
            # Before the slow part of startup, so a power-off during it still gets the farewell.
            shutdown.listen()

        with log_timing("Device initialization", PyUiLogger.get_logger()):
            initialize_device(args.device, main_ui_mode)

        # TZ only lives in the environment, so the saved zone has to be put back
        # every launch. Do it before anything reads the clock, and before any
        # emulator is launched, since they inherit it from here.
        Device.get_device().restore_saved_timezone()

        PyUiState.init(Device.get_device().get_state_path())

        selected_theme = os.path.join(PyUiConfig.get("themeDir"), Device.get_device().get_system_config().get_theme())
        check_for_button_listener_mode(args)
        check_for_startup_init_only(args)

        # The Roms scan is SD-bound and the first Wi-Fi status read blocks; overlap both
        # with the display bring-up below. The helper modes and startupInitOnly (which
        # has exited by now) show no menu, so they skip both.
        if main_ui_mode:
            Device.get_device().get_game_system_utils().prefetch_active_systems()
            warm_wifi_status()

        defer_audio = main_ui_mode and Device.get_device().defer_startup_audio()
        with log_timing("Theme initialization", PyUiLogger.get_logger()):    
            Theme.init(
                selected_theme, Device.get_device().screen_width(), Device.get_device().screen_height(),
                setup_audio=not defer_audio,
            )

        with log_timing("Display initialization", PyUiLogger.get_logger()):    
            Display.init()
        if defer_audio:
            # Let the worker open audio while the menu draws, after SDL video is ready.
            Theme.init_audio(queue_click=True)
        with log_timing("Display Present", PyUiLogger.get_logger()):    
            Display.present()
        
        # A reinstall, an external sync or an interrupted apply leaves the files out of step with
        # the saved choice. Apply it now, then reload what was loaded from the old files.
        if main_ui_mode and os.path.isfile(os.path.join(selected_theme, "options", "manifest.json")):
            try:
                from menus.settings.theme.theme_options_apply import ThemeOptionsApply
                with log_timing("Theme options apply", PyUiLogger.get_logger()):
                    applied = ThemeOptionsApply.apply_with_progress(selected_theme)
                if applied:
                    Theme._asset_cache.clear()
                    Theme.set_theme_path(selected_theme, Device.get_device().screen_width(),
                                         Device.get_device().screen_height(), setup_audio=False)
                    Display.clear_cache()
                    Display._unload_bg_texture()
                    Display.restore_bg()
            except Exception:
                PyUiLogger.get_logger().exception("Theme options apply at startup failed")

        #2nd init is just to allow scaling if needed
        Theme.convert_theme_if_needed(selected_theme, Device.get_device().screen_width(), Device.get_device().screen_height())
        Controller.init()
        if main_ui_mode:
            shutdown.arm(Display.present_farewell, Controller.controller_interface.signal_wakeup_fd())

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
