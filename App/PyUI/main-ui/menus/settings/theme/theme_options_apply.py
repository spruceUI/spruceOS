import sys

from devices.device import Device
from display.display import Display
from display.font_purpose import FontPurpose
from display.render_mode import RenderMode
from menus.language.language import Language
from themes.theme_options import ThemeOptions
from utils.logger import PyUiLogger
from utils.user_prompt import UserPrompt


class ThemeOptionsApply:
    WHITE = (255, 255, 255)
    TRACK = (60, 62, 70)
    MIN_REDRAW_STEP = 0.02

    @staticmethod
    def _draw_progress(done, total, label):
        w = Device.get_device().screen_width()
        h = Device.get_device().screen_height()
        Display.clear("", bottom_bar_text=" ")
        cy = h // 2
        Display.render_text(label, w // 2, cy - h // 12, ThemeOptionsApply.WHITE, FontPurpose.DESCRIPTIVE_LIST_TITLE, RenderMode.MIDDLE_CENTER_ALIGNED)
        bw, bh = int(w * 0.625), max(8, h // 30)
        x = (w - bw) // 2
        Display.render_box(ThemeOptionsApply.TRACK, x, cy, bw, bh)
        if total:
            Display.render_box(ThemeOptionsApply.WHITE, x, cy, int(bw * done / total), bh)
        Display.present()

    @staticmethod
    def _blank():
        # The menu draws over what is on the canvas, so the progress screen must not stay behind it.
        Display.render_box((0, 0, 0), 0, 0, Device.get_device().screen_width(), Device.get_device().screen_height())
        Display.present()

    @staticmethod
    def apply_with_progress(theme_dir):
        """Apply the selected theme options in place, drawing a progress screen. Returns True if applied."""
        if not ThemeOptions.needs_apply(theme_dir):
            return False
        label = Language.get("themeOptionsApplying", "Applying theme...")
        last = [-1.0]

        def progress(done, total):
            fraction = done / total if total else 1.0
            if done < total and fraction - last[0] < ThemeOptionsApply.MIN_REDRAW_STEP:
                return
            last[0] = fraction
            ThemeOptionsApply._draw_progress(done, total, label)

        try:
            ThemeOptionsApply._draw_progress(0, 1, label)
            ThemeOptions.apply(theme_dir, progress)
        except Exception:
            PyUiLogger.get_logger().exception("Applying theme options failed")
            Display.display_message(Language.get("themeOptionsApplyFailed", "Could not apply the theme options"), 2500)
            ThemeOptionsApply._blank()
            return False
        ThemeOptionsApply._blank()
        return True

    @staticmethod
    def apply_and_restart(theme_dir):
        """Apply the selected theme options in place, then exit so principal.sh relaunches PyUI."""
        if ThemeOptionsApply.apply_with_progress(theme_dir):
            sys.exit()

    @staticmethod
    def apply_if_pending(theme_dir):
        """Apply and restart when a choice is pending, otherwise say there is nothing to apply."""
        if ThemeOptions.needs_apply(theme_dir):
            ThemeOptionsApply.apply_and_restart(theme_dir)
        else:
            Display.display_message(Language.get("themeOptionsAlreadyApplied", "Already applied"), 1200)

    @staticmethod
    def prompt_pending_changes(theme_dir):
        """On leaving the theme options: offer to apply a pending choice, or discard it."""
        manifest = ThemeOptions.load_manifest(theme_dir) if theme_dir else None
        if manifest is None or not ThemeOptions.needs_apply(theme_dir, manifest):
            return
        if UserPrompt.prompt_yes_no(
                Language.get("themeOptionsPendingTitle", "Theme changes"),
                [Language.get("themeOptionsPendingPrompt", "Apply theme changes now?"),
                 Language.get("themeOptionsPendingDiscardHint", "No discards them")]):
            ThemeOptionsApply.apply_and_restart(theme_dir)
        else:
            previous = ThemeOptions.read_applied(theme_dir, manifest) or ThemeOptions.default_selection(manifest)
            ThemeOptions.write_selected(theme_dir, manifest, previous)
