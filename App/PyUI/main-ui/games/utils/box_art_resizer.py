

import os
import shutil
import threading
import time
from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from utils.cached_exists import CachedExists
from utils.idle_shutdown import PausesIdleShutdown
from utils.logger import PyUiLogger
from menus.language.language import Language
from utils.progress_renderer import (
    ProgressReading,
    LoadingScreen,
    ProgressStyle,
    Progress,
)


class BoxArtResizer():
    _last_display_time = 0  # class-level timestamp
    _aborted = False
    _monitoring = False
    _to_delete = []
    total_count = 0  # stable denominator for the current run
    _IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")

    @classmethod
    def _needs_optimization(cls, path):
        """True when no optimized ``.qoi`` sibling exists yet for this image."""
        return not os.path.exists(os.path.splitext(path)[0] + ".qoi")

    @classmethod
    def _optimizing_file_text(cls, file_name):
        return Language.label("optimizingBoxartFile", "Optimizing boxart {name}").replace(
            "{name}", file_name)

    @classmethod
    def build_optimize_art_count_text(cls, scanned, patched):
        """The auxiliary count line, byte-for-byte the pre-ticket message."""
        return (Language.label("boxartScannedPatched", "Scanned {scanned}, Patched {patched}")
                .replace("{scanned}", str(scanned))
                .replace("{patched}", str(patched)))

    @classmethod
    def build_optimize_art_reading(cls, file_name, scanned, patched, total):
        """Build the real progress reading for the themed optimize-art loading screen."""
        return ProgressReading(
            text=cls._optimizing_file_text(file_name),
            current=patched,
            total=total,
            bottom_text=cls.build_optimize_art_count_text(scanned, patched),
            loading_screen=LoadingScreen.OPTIMIZE_ART,
            show_percent=False,
            bottom_lines=(
                cls.build_optimize_art_count_text(scanned, patched),
                Language.label("pressBToAbort", "Press B to Abort"),
            ),
        )

    @classmethod
    def build_optimize_art_legacy_lines(cls, file_name, scanned, patched):
        """Exact legacy count message used when the theme did not opt in."""
        return [
            cls._optimizing_file_text(file_name),
            cls.build_optimize_art_count_text(scanned, patched),
            "",
            Language.label("pressBToAbort", "Press B to Abort"),
        ]

    @classmethod
    def optimize_art_update(cls, full_path, themed):
        """Return the payload for one throttled progress update.

        ``ProgressStyle.LEGACY`` keeps the old count message unchanged for themes
        without loading config; ``ProgressStyle.THEMED`` carries a real percent
        through the ticket-02 seam instead of drawing art here.
        """
        file_name = os.path.basename(full_path)
        if themed:
            reading = cls.build_optimize_art_reading(
                file_name, cls.scan_count, cls.patched_count, cls.total_count)
            if reading.percent is not None:
                return (ProgressStyle.THEMED, reading)
        return (ProgressStyle.LEGACY, cls.build_optimize_art_legacy_lines(
            file_name, cls.scan_count, cls.patched_count))

    @classmethod
    def _candidate_images_in(cls, base_path):
        """Pre-scan one ROM root so the optimize-art percent has a real total.

        The old loop discovered images one base path at a time and incremented
        ``scan_count`` as it went, so no honest denominator existed. Counting
        the candidate files first makes the total stable for the whole run.
        """
        total = 0
        try:
            for folder_name in os.listdir(base_path):
                folder_path = os.path.join(base_path, folder_name)
                if not os.path.isdir(folder_path):
                    continue
                imgs_path = os.path.join(folder_path, "Imgs")
                if not os.path.isdir(imgs_path):
                    continue
                for root, _, files in os.walk(imgs_path):
                    for file in files:
                        if file.lower().endswith(cls._IMAGE_EXTENSIONS):
                            if cls._needs_optimization(os.path.join(root, file)):
                                total += 1
        except Exception as e:
            PyUiLogger.get_logger().warning(
                f"Unable to count boxart candidates in {base_path}: {e}")
        return total

    @classmethod
    def patch_boxart(cls):
        cls.process_rom_folders()

    @classmethod
    def monitor_for_input(cls):
        while (cls._monitoring):
            if (Controller.get_input() and Controller.last_input() == ControllerInput.B):
                cls._monitoring = False
                cls._aborted = True

    @classmethod
    def process_image(cls, full_path):
        CachedExists.clear()
        target_small_width, target_small_height = 200, 200
        target_medium_width, target_medium_height = 400, 300
        target_large_width, target_large_height = 640, 480

        qoi_full_path = os.path.splitext(full_path)[0] + ".qoi"
        if os.path.exists(qoi_full_path):
            # If so this has been already optimized
            return False

        cls.patched_count = cls.patched_count + 1

        now = time.time()
        if now - cls._last_display_time >= 1.0:
            themed = Progress.get_renderer().is_themed_loading_screen(LoadingScreen.OPTIMIZE_ART)
            kind, payload = cls.optimize_art_update(full_path, themed)
            Progress.get_renderer().emit_progress(kind, payload, Display.display_message_multiline)
            cls._last_display_time = now

        try:
            # Replace 'Imgs' with 'Imgs_large' in the path
            large_image_path = full_path.replace("Imgs", "Imgs_large", 1)
            qoi_large_path = qoi_full_path
            cls.create_interim_folders(full_path)
            if (not cls.scale_and_convert_image(full_path, large_image_path, target_large_width, target_large_height, qoi_large_path)):
                # Convert it
                try:
                    Device.get_device().get_image_utils().convert_from_png_to_qoi(full_path)
                    qoi_full_path = os.path.splitext(full_path)[0] + ".qoi"
                except Exception as e:
                    PyUiLogger().get_logger().warning(
                        f"Unable to convert {full_path} : {e}")
                    return False

                large_image_path = full_path
            else:
                qoi_full_path = os.path.splitext(full_path)[0] + ".qoi"
                shutil.move(qoi_full_path, qoi_large_path)

        except Exception as e:
            PyUiLogger.get_logger().warning(
                f"Issue converting for large image {full_path} : {e}")
            return False


        # A size equal to the one above it would only be a copy of that image: skip it.
        # The views fall back from Imgs_small to Imgs_med to Imgs when a file is missing.
        # When no medium is written the large image is the one to shrink, not the
        # original: shrinking the original again gave a copy of the large image.
        medium_image_path = large_image_path
        if (target_medium_width, target_medium_height) != (target_large_width, target_large_height):
            try:
                # Replace 'Imgs' with 'Imgs_med' in the path
                resized_path = full_path.replace("Imgs", "Imgs_med", 1)
                if (cls.scale_and_convert_image(large_image_path, resized_path, target_medium_width, target_medium_height)):
                    medium_image_path = resized_path
            except Exception as e:
                PyUiLogger.get_logger().warning(
                    f"Issue converting for medium image {full_path} : {e}")
                return False

        if (target_small_width, target_small_height) != (target_medium_width, target_medium_height):
            try:
                # Replace 'Imgs' with 'Imgs_small' in the path
                small_image_path = full_path.replace("Imgs", "Imgs_small", 1)
                cls.scale_and_convert_image(
                    medium_image_path, small_image_path, target_small_width, target_small_height)
            except Exception as e:
                PyUiLogger.get_logger().warning(
                    f"Issue converting for small image {full_path} : {e}")
                return False

        os.remove(full_path)
        for output_path in cls._to_delete:
            try:
                os.remove(output_path)
            except Exception as e:
                PyUiLogger.get_logger().warning(
                    f"Issue deleting {output_path}")

        return True
    
    @classmethod
    def create_interim_folders(cls, img_path):
        parts = img_path.split(os.sep)
        if "Imgs" in parts:
            idx = parts.index("Imgs")
            # Take everything up to the parent of 'Imgs'
            parent_folder = os.sep.join(parts[:idx])
            # Art of games in folders sits in the same folders inside Imgs
            subfolders = parts[idx + 1:-1]
            target_medium = Device.get_device().get_boxart_medium_resize_dimensions()
            target_small = Device.get_device().get_boxart_small_resize_dimensions()
            target_large = Device.get_device().get_boxart_large_resize_dimensions()

            # Imgs_large is scratch space; Imgs_med and Imgs_small only when they hold a smaller size
            sizes = ["Imgs_large"]
            if target_medium != target_large:
                sizes.append("Imgs_med")
            if target_small != target_medium:
                sizes.append("Imgs_small")
            for size in sizes:
                new_folder = os.path.join(parent_folder, size, *subfolders)
                os.makedirs(new_folder, exist_ok=True)
        else:
            PyUiLogger.get_logger().warning(f"'Imgs' folder not found in path: {img_path}")

    @classmethod
    def clear_interim_folders(cls, img_paths):
        # Once per system folder holding Imgs, where create_interim_folders made them
        folders = set()
        for img_path in img_paths:
            parts = img_path.split(os.sep)
            if "Imgs" in parts:
                folders.add(os.sep.join(parts[:parts.index("Imgs")]))
        for folder in folders:
            cls.clear_interim_folders_in(folder)

    @classmethod
    def clear_interim_folders_in(cls, folder_path):
        target_medium_width, target_medium_height = Device.get_device().get_boxart_medium_resize_dimensions()
        target_small_width, target_small_height = Device.get_device().get_boxart_small_resize_dimensions()
        target_large_width, target_large_height = Device.get_device().get_boxart_large_resize_dimensions()

        # If medium and large are the same size, get rid of Imgs_med as it unused
        if (target_large_width == target_medium_width and target_large_height == target_medium_height):
            shutil.rmtree(os.path.join(folder_path, "Imgs_med"), ignore_errors=True)

        # If small and medium are the same size, get rid of Imgs_small as it unused
        if (target_medium_width == target_small_width and target_medium_height == target_small_height):
            shutil.rmtree(os.path.join(folder_path, "Imgs_small"), ignore_errors=True)

    @classmethod
    def patch_boxart_list(cls, image_list):
        cls.scan_count = len(image_list)
        cls.patched_count = 0
        cls.total_count = sum(1 for path in image_list if cls._needs_optimization(path))
        Progress.get_renderer().begin_progress_run(LoadingScreen.OPTIMIZE_ART)  # gate cached for one run only
        # Like process_rom_folders: without these the monitor thread exits at once (B can't abort)
        # and an earlier abort would stop this run at the first image. A single image (game menu)
        # is quick, so it is not watched and no key press can be taken from the menu.
        cls._aborted = False
        cls._monitoring = len(image_list) > 1
        if cls._monitoring:
            threading.Thread(target=cls.monitor_for_input, daemon=True).start()

        for path in image_list:
            cls._to_delete = []  # per image, or every image retries deleting all previous temp files
            cls.create_interim_folders(path)
            cls.process_image(path)
            if (cls._aborted):
                break

        # Also after an abort: the images done so far left their copies behind
        cls.clear_interim_folders(image_list)

        cls._monitoring = False
        if (cls._aborted):
            Display.display_message(Language.label("abortingBoxartPatching", "Aborting boxart patching"), 2000)
        else:
            Display.display_message(Language.label("allBoxartOptimized", "All boxart is optimized"), 2000)

    @classmethod
    @PausesIdleShutdown()
    def process_rom_folders(cls):
        """Search through ROM directories and scale images inside Imgs folders."""
        Display.display_message(Language.label("startingBoxartPatching", "Starting boxart patching"), 500)
        rom_paths = Device.get_device().get_roms_dirs()
        # Pre-scan once up front: the old loop only knew each base path's
        # running count, which cannot produce an honest increasing percent.
        cls.total_count = sum(cls._candidate_images_in(p) for p in rom_paths)
        Progress.get_renderer().begin_progress_run(LoadingScreen.OPTIMIZE_ART)  # gate cached for one run only
        cls._aborted = False
        cls._monitoring = True
        cls.scan_count = 0
        cls.patched_count = 0

        threading.Thread(target=cls.monitor_for_input, daemon=True).start()
        for base_path in rom_paths:
            if not os.path.exists(base_path):
                continue

            for folder_name in os.listdir(base_path):
                folder_path = os.path.join(base_path, folder_name)
                if not os.path.isdir(folder_path):
                    continue

                imgs_path = os.path.join(folder_path, "Imgs")
                if not os.path.exists(imgs_path):
                    continue
                cls.create_interim_folders(imgs_path)
                for root, _, files in os.walk(imgs_path):
                    for file in files:
                        if file.lower().endswith(cls._IMAGE_EXTENSIONS):
                            cls.scan_count = cls.scan_count + 1
                            cls._to_delete = []
                            if (cls._aborted):
                                cls.clear_interim_folders_in(folder_path)
                                Display.display_message(Language.label("abortingBoxartPatching", "Aborting boxart patching"), 2000)
                                cls._monitoring = False
                                return

                            full_path = os.path.join(root, file)
                            cls.process_image(full_path)

                cls.clear_interim_folders_in(folder_path)

        cls._monitoring = False
        Display.display_message(Language.label("allBoxartOptimized", "All boxart is optimized"), 2000)

    # Don't want to clean this up but be aware resize_png_path will be deleted

    @classmethod
    def scale_and_convert_image(cls, image_file, resize_png_path, target_width, target_height, qoi_path=None):
        """Open an image and shrink it (preserving aspect ratio) to fit within target size."""

        if (qoi_path is None):
            # Early return if the QOI version already exists
            qoi_path = os.path.splitext(resize_png_path)[0] + ".qoi"

        if os.path.exists(qoi_path):
            return True

        needed_shrink = Device.get_device().get_image_utils().shrink_image_if_needed(
            image_file, resize_png_path, target_width, target_height)
        if (needed_shrink):
            try:
                Device.get_device().get_image_utils().convert_from_png_to_qoi(resize_png_path, qoi_path)
                cls._to_delete.append(resize_png_path)
                return needed_shrink
            except Exception as e:
                PyUiLogger().get_logger().warning(
                    f"Unable to convert {resize_png_path} : {e}")

        return needed_shrink
