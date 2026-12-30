from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
import os
import time
from typing import List, Optional

from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from games.utils.box_art_resizer import BoxArtResizer
from menus.games.utils.rom_file_name_utils import RomFileNameUtils
from menus.language.language import Language
from utils.scrapers.box_art_source import BoxArtRequest, BoxArtSource
from utils.scrapers.box_art_sources import BoxArtSources
from utils.scrapers.host_ping import HostPing
from utils.idle_shutdown import PausesIdleShutdown
from utils.logger import PyUiLogger
from utils.progress_renderer import (
    ProgressReading,
    LoadingScreen,
    ProgressStyle,
    Progress,
)


class BoxArtScraper:
    """Downloads missing box art: finds the games without any, runs the downloads and shows progress.

    Where the art comes from is up to its BoxArtSource, the only thing it knows of a provider.
    """

    def __init__(self, source: Optional[BoxArtSource] = None):
        self.roms_dir = Device.get_device().get_roms_dir()
        self.game_system_utils = Device.get_device().get_game_system_utils()
        self._folder_to_system = None  # Lazy map: on-disk ROM folder name -> canonical system name
        self.source = source or BoxArtSources().create()
        self.cancelled = False

    # ==========================================================
    # Helper Methods
    # ==========================================================

    def log_and_display_message(self, msg: str):
        PyUiLogger.get_logger().info(msg)
        Display.display_message(msg)

    def _emit_boxart_scrape_progress(self, count, total, found=None):
        """One decision point for both scrape loops' progress messages."""
        themed = Progress.get_renderer().is_themed_loading_screen(LoadingScreen.BOXART_SCRAPE)
        kind, payload = self.boxart_scrape_update(count, total, themed, found)
        Progress.get_renderer().emit_progress(kind, payload, self.log_and_display_message)

    def is_wifi_connected(self) -> bool:
        """Check network connectivity by pinging Cloudflare."""
        if HostPing().reaches("1.1.1.1", count=3, timeout=2):
            PyUiLogger.get_logger().info("Cloudflare ping successful; device is online.")
            return True
        else:
            self.log_and_display_message(Language.label("cloudflareOfflineAborting", "Cloudflare ping failed; device is offline. Aborting."))
            return False

    def _resolve_canonical_system_name(self, folder_name: str) -> str:
        """Map an on-disk ROM folder name (which may be an alternativeFolderName)
        to its canonical system name. All alias/extension/list lookups are keyed
        by the canonical name, so alternative folders must be resolved first.
        Falls back to the folder name itself if no active system claims it."""
        if self._folder_to_system is None:
            self._folder_to_system = {}
            for system in self.game_system_utils.get_active_systems():
                for path in system.folder_paths:
                    self._folder_to_system[os.path.basename(path)] = system.system_name
        return self._folder_to_system.get(folder_name, folder_name)

    def _get_supported_extensions(self, sys_name: str) -> list[str]:
        """Get extensions from Emu config.json."""
        game_system = self.game_system_utils.get_game_system_by_name(sys_name)
        if(game_system is None):
            return []
        else:
            return game_system.game_system_config.get_extlist()

    def _get_image_name(self, sys_name: str, rom_file: str) -> str:
        """The name the menus look for the ROM's box art under (Celeste.p8.png shows Celeste.png)."""
        return RomFileNameUtils.get_rom_name_without_extensions(
            self.game_system_utils.get_game_system_by_name(sys_name), rom_file)

    def get_image_list_for_system(self, sys_name: str) -> Optional[List[str]]:
        """All the art there is for a system, to pick from, or None (the user has been told)."""
        image_list = self.source.image_names(sys_name)
        if image_list is None:
            self.log_and_display_message(
                Language.label("imageListNotFound", "Image list file not found for {system}.").replace("{system}", sys_name)
            )
            time.sleep(2)
        return image_list

    # ==========================================================
    # Main Scraper Logic
    # ==========================================================
    
    # Function to process a single ROM file
    def process_rom(self, sys_name, sys_imgs_dir, relative_path, file, rom_path=None):

        if self.cancelled:
           return None
        # Create subfolder structure inside Imgs to mirror ROM folder structure
        target_img_dir = os.path.join(sys_imgs_dir, relative_path)
        if not os.path.exists(target_img_dir):
            os.makedirs(target_img_dir, exist_ok=True)

        rom_name = self._get_image_name(sys_name, file)
        image_path = os.path.join(target_img_dir, f"{rom_name}.png")

        if self.download_boxart(sys_name, rom_name, image_path, rom_path):
            return image_path
        else:
            return None
        
    def download_boxart(self, sys_name: str, rom_file_name: str, image_path: str, rom_path: str = None) -> bool:
        if self.cancelled:
            return False
        return self.source.download(BoxArtRequest(sys_name, rom_file_name, image_path, rom_path, lambda: self.cancelled))

    def _show_notices(self) -> None:
        for notice in self.source.take_notices():
            self.log_and_display_message(notice)
            time.sleep(3)

    def download_remote_image_for_system(self, sys_name: str, remote_image_name: str, image_path: str):
        return self.source.download_named(sys_name, remote_image_name, image_path)

    @PausesIdleShutdown()
    def download_boxart_batch(
        self,
        sys_name: str,
        roms_and_paths: list[tuple[str, str]],
        max_workers: int = 8,
    ):
        """
        Run download_boxart() concurrently for a batch of ROMs.

        roms_and_paths: list of (rom_file_name, image_path) or (rom_file_name, image_path, rom_path);
        some sources can only identify a game by its ROM.
        """
        if(not self.check_wifi()):
            return
        Progress.get_renderer().begin_progress_run(LoadingScreen.BOXART_SCRAPE)  # gate cached for one run only
        if len(roms_and_paths) > 1:
            self.source.start()
            self._show_notices()

        self.log_and_display_message(Language.label("scrapingBoxartPatient", "Scraping box art. Please be patient, especially with large libraries!"))
        if not roms_and_paths:
            self.log_and_display_message(
                Language.label("noMissingBoxartForSystem", "No roms are missing boxart for {system}.").replace("{system}", sys_name)
            )
            time.sleep(2)
            return

        if not self.source.supports(sys_name):
            self.log_and_display_message(
                Language.label("remoteSystemNotFound", "Remote system name not found - unable to download box art for {system}.").replace("{system}", sys_name)
            )
            time.sleep(2)
            return

        # A game outside a Roms folder has no image path to save to
        roms_and_paths = [entry for entry in roms_and_paths if entry[1] is not None]

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [
                executor.submit(self.download_boxart, sys_name, entry[0], entry[1], entry[2] if len(entry) > 2 else None)
                for entry in roms_and_paths
            ]

            count = 0

            for future in as_completed(futures):
                count = count +1
                self._emit_boxart_scrape_progress(count, len(roms_and_paths))
                try:
                    future.result()  # triggers exception if any occurred
                except Exception as e:
                    PyUiLogger.get_logger().info(f"BoxartScraper: Error in batch download - {e}")
        
        self._show_notices()
        BoxArtResizer.patch_boxart_list([entry[1] for entry in roms_and_paths])

    @staticmethod
    def _cancel_pressed() -> bool:
        # Polled on this, the main, thread: SDL only delivers input to the thread that set up
        # video, so a watcher thread never saw B on a device.
        pressed = Controller.controller_interface.get_input(1)
        return Device.get_device().check_for_button_remap(pressed) == ControllerInput.B

    def run_scraper_tasks(self, max_workers, tasks):
        downloaded_files = []
        Progress.get_renderer().begin_progress_run(LoadingScreen.BOXART_SCRAPE)  # gate cached for one run only
        # Run tasks concurrently
        count = 0
        success_count = 0
        self.cancelled = False

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            pending = {executor.submit(self.process_rom, *t) for t in tasks}

            while pending:
                done, pending = wait(pending, timeout=0.05, return_when=FIRST_COMPLETED)
                for future in done:
                    count = count +1
                    try:
                        result = future.result()
                        if result: 
                            success_count = success_count +1
                            downloaded_files.append(result)
                    except Exception as e:
                        PyUiLogger.get_logger().info(f"BoxartScraper: Error processing a ROM - {e}")
                    # Emit after result(): "found" must include the ROM that just finished.
                    self._emit_boxart_scrape_progress(count, len(tasks), found=success_count)
                if not self.cancelled and self._cancel_pressed():
                    self.cancelled = True
                    PyUiLogger.get_logger().info("BoxartScraper: Scraping cancelled by user.")
                    self.log_and_display_message(Language.label("scrapingStopping", "Stopping..."))
                    # games not started never run; the few already downloading finish and keep their art
                    for future in pending:
                        future.cancel()
                    for future in pending:
                        if future.cancelled():
                            continue
                        try:
                            result = future.result()
                            if result:
                                downloaded_files.append(result)
                        except Exception as e:
                            PyUiLogger.get_logger().info(f"BoxartScraper: Error processing a ROM - {e}")
                    break

        self._show_notices()
        if self.cancelled:
            self.log_and_display_message(Language.label("scrapingStopped", "Scraping stopped."))
        else:
            self.log_and_display_message(Language.label("scrapingComplete", "Scraping complete!"))
        time.sleep(2)
        BoxArtResizer.patch_boxart_list(downloaded_files)


    def get_scrape_tasks_for_system(self, sys_dir: str) -> List[tuple]:
        tasks = []

        sys_path = os.path.join(self.roms_dir, sys_dir)
        # sys_dir may be an alternativeFolderName; resolve to the canonical
        # system name that the alias/extension/list lookups are keyed by.
        sys_name = self._resolve_canonical_system_name(os.path.basename(sys_path))

        # Central Imgs folder at system level
        sys_imgs_dir = os.path.join(sys_path, Device.get_device().get_game_images_folder_name())

        if not self.source.supports(sys_name):
            PyUiLogger.get_logger().info(f"BoxartScraper: Remote system name not found - skipping {sys_name}.")
            return tasks

        extensions = self._get_supported_extensions(sys_name)
        game_system = self.game_system_utils.get_game_system_by_name(sys_name)
        if not extensions:
            PyUiLogger.get_logger().info(f"BoxartScraper: No supported extensions found for {sys_name}.")
            return tasks

        for root, _, files in os.walk(sys_path):
            if Device.get_device().get_game_images_folder_name() in root:
                continue

            # Calculate relative path from system root to preserve folder structure
            relative_path = os.path.relpath(root, sys_path)
            if relative_path == ".":
                relative_path = ""

            for file in files:
                if not any(file.lower().endswith(ext.lower()) for ext in extensions):
                    continue

                rom_name = RomFileNameUtils.get_rom_name_without_extensions(game_system, file)

                # Check if image already exists in mirrored Imgs subfolder
                target_img_dir = os.path.join(sys_imgs_dir, relative_path)
                if os.path.exists(target_img_dir) and any(os.path.splitext(f)[0] == rom_name for f in os.listdir(target_img_dir)):
                    continue

                tasks.append((sys_name, sys_imgs_dir, relative_path, file, os.path.join(root, file)))
        return tasks

    def check_wifi(self):
        if not Device.get_device().is_wifi_enabled():
            Display.display_message(Language.label("wifiMustBeConnected", "Wifi must be connected"), 2000)
            return False

        if not self.source.reachable(self.log_and_display_message):
            time.sleep(3)
            return False
        return True

    @PausesIdleShutdown()
    def scrape_boxart(self, max_workers=8):
        self.log_and_display_message(
            Language.label("scrapingBoxartPatient", "Scraping box art. Please be patient, especially with large libraries!")
        )

        if(not self.check_wifi()):
            return
        self.source.start()
        self._show_notices()

        tasks = []
        # First, collect all ROM files for all systems
        for sys_dir in [d for d in os.listdir(self.roms_dir) if os.path.isdir(os.path.join(self.roms_dir, d))]:
            tasks.extend(self.get_scrape_tasks_for_system(sys_dir))

        self.run_scraper_tasks(max_workers, tasks)
        


    def build_boxart_scrape_legacy_message(self, count, total, found=None):
        """The exact pre-ticket message, byte-for-byte, for themes without art."""
        if found is None:
            return (Language.label("scrapingBoxartProgress", "Scraping box art... ({count}/{total})")
                    .replace("{count}", str(count))
                    .replace("{total}", str(total)))
        return (Language.label("scrapingBoxartProgressFound", "Scraping box art... ({count}/{total}). Found {found} so far.")
                .replace("{count}", str(count))
                .replace("{total}", str(total))
                .replace("{found}", str(found)))

    def build_boxart_scrape_count_line(self, count, total, found=None):
        """The bottom line: items checked first, then how many produced art."""
        if found is None:
            template = Language.label("scrapingBoxartCount",
                                      "{count} / {total} checked")
        else:
            template = Language.label("scrapingBoxartCountFound",
                                      "{count} / {total} checked \u00b7 {found} found")
            template = template.replace("{found}", str(found))
        return template.replace("{count}", str(count)).replace("{total}", str(total))

    def build_boxart_scrape_reading(self, count, total, found=None):
        """Real count/total percent; the count and found total share one bottom line."""
        bottom = self.build_boxart_scrape_count_line(count, total, found)
        return ProgressReading(
            text=Language.label("scrapingBoxartTitle", "Scraping box art..."),
            current=count,
            total=total,
            bottom_text=bottom,
            loading_screen=LoadingScreen.BOXART_SCRAPE,
            show_percent=False,
            bottom_lines=(bottom,),
        )

    def boxart_scrape_update(self, count, total, themed, found=None):
        """Return a ProgressStyle and the exact legacy message or themed reading.

        An unknown total never becomes a fabricated 100%: it keeps the old text.
        """
        if themed:
            reading = self.build_boxart_scrape_reading(count, total, found)
            if reading.percent is not None:
                return (ProgressStyle.THEMED, reading)
        return (ProgressStyle.LEGACY, self.build_boxart_scrape_legacy_message(count, total, found))
