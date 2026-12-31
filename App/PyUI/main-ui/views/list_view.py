from abc import abstractmethod

from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from display.font_purpose import FontPurpose
from themes.theme import Theme
from utils.logger import PyUiLogger
from views.selection import Selection
from views.text_utils import TextUtils
from views.view import View


class ListView(View):
    # Letters that reach furthest below the line: some fonts make them a pixel or two taller.
    TALL_TEXT = "Qgjpqy|()"

    def __init__(self):
        super().__init__()
        self.current_top = 0
        self.current_bottom = 0
        self.clear_display_each_render_cycle = True
        self.include_index_text = True

    def center_selection(self):
        if(self.selected != 0):
            window_size = self.current_bottom - self.current_top
            half_window = window_size // 2

            # Try to center selected
            new_top = self.selected - half_window
            new_bottom = new_top + window_size

            # Clamp top and bottom
            if new_top < 0:
                new_top = 0
                new_bottom = window_size
            if new_bottom > len(self.options):
                new_bottom = len(self.options)
                new_top = new_bottom - window_size

            self.current_top = new_top
            self.current_bottom = new_bottom

    @abstractmethod
    def _render(self):
        pass

    @abstractmethod
    def get_row_geometry(self):
        """(y of the first visible row, row height) in logical pixels, as _render lays the rows out."""

    def get_selected_option(self):
        if 0 <= self.selected < len(self.options):
            return self.options[self.selected]
        else:
            return None

    def selection_made(self):
        #Override as needed
        pass

    def get_selection(self, select_controller_inputs = [ControllerInput.A]):
        Controller.touch_navigation_view = self
        self._render_common()
        #PyUiLogger.get_logger().error("".join(traceback.format_stack()))
        has_input = Controller.get_input()

        if has_input:
            if Controller.last_input() == ControllerInput.DPAD_UP:
                self.adjust_selected(-1, skip_by_letter=False)
            elif Controller.last_input() == ControllerInput.DPAD_DOWN:
                self.adjust_selected(1, skip_by_letter=False)
            elif Controller.last_input() in select_controller_inputs: #requested inputs have priority over the rest
                self.selection_made()
                return Selection(self.get_selected_option(),Controller.last_input(), self.selected)
            elif Controller.last_input() == ControllerInput.L1:
                if(Theme.skip_main_menu()):
                    return Selection(self.get_selected_option(),Controller.last_input(), self.selected)
                else:
                    self.adjust_selected(-1*self.max_rows+1, skip_by_letter=False)
            elif Controller.last_input() == ControllerInput.L2:
                if(Theme.skip_main_menu()):
                    self.adjust_selected(-1*self.max_rows+1, skip_by_letter=Device.get_device().get_system_config().get_skip_by_letter())
                else:
                    self.adjust_selected(-1*self.max_rows+1, skip_by_letter=True)
            elif Controller.last_input() == ControllerInput.R1:
                if(Theme.skip_main_menu()):
                    return Selection(self.get_selected_option(),Controller.last_input(), self.selected)
                else:
                    self.adjust_selected(self.max_rows-1, skip_by_letter=False)
            elif Controller.last_input() == ControllerInput.R2:
                if(Theme.skip_main_menu()):
                    self.adjust_selected(self.max_rows-1, skip_by_letter=Device.get_device().get_system_config().get_skip_by_letter())
                else:
                    self.adjust_selected(self.max_rows-1, skip_by_letter=True)
            elif Controller.last_input() == ControllerInput.B:
                self.selection_made()
                return Selection(self.get_selected_option(),Controller.last_input(), self.selected)
            elif Controller.last_input() == ControllerInput.TOUCH_TAP:
                hit = self.tap_index_at(Controller.take_touch_point())
                if hit is not None:
                    if hit == self.selected:
                        self.selection_made()
                        return Selection(self.get_selected_option(), ControllerInput.A, self.selected)
                    self.selected = hit
            elif Controller.last_input() == ControllerInput.TOUCH_DRAG:
                hit = self.row_at_touch_point(Controller.take_touch_point())
                if hit is not None:
                    self.selected = hit
            elif Controller.last_input() == ControllerInput.TOUCH_SCROLL_UP:
                self.scroll_touch_by(1)
            elif Controller.last_input() == ControllerInput.TOUCH_SCROLL_DOWN:
                self.scroll_touch_by(-1)

        return Selection(self.get_selected_option(), None, self.selected)

    def touch_index_at(self, point):
        return self.row_at_touch_point(point)

    def touch_edge_scroll_axis(self):
        return "vertical"

    def touch_starts_scroll(self, point):
        index = self.touch_index_at(point)
        return index is not None and index != self.selected

    def touch_uses_dpad_swipe(self, point):
        return False

    def touch_swipe_direction(self, dx, dy):
        if abs(dx) >= abs(dy):
            return ControllerInput.DPAD_DOWN if dx > 0 else ControllerInput.DPAD_UP
        return ControllerInput.DPAD_UP if dy > 0 else ControllerInput.DPAD_DOWN

    def tap_index_at(self, point):
        return self.row_at_touch_point(point)

    def touch_scroll_step_size(self):
        return self.get_row_geometry()[1]

    def touch_can_scroll(self, direction):
        if direction in (ControllerInput.DPAD_UP, ControllerInput.DPAD_LEFT):
            return self.current_top > 0
        return self.current_top < max(0, len(self.options) - (self.current_bottom - self.current_top))

    def touch_scroll_selection_offset(self):
        return self.selected - self.current_top

    def scroll_touch_by(self, amount, selection_offset=None):
        visible = self.current_bottom - self.current_top
        if visible <= 0 or not self.options:
            return

        if selection_offset is None:
            selection_offset = self.touch_scroll_selection_offset()

        max_top = max(0, len(self.options) - visible)
        self.current_top = max(0, min(max_top, self.current_top + amount))
        self.current_bottom = min(len(self.options), self.current_top + visible)
        self.selected = min(
            self.current_top + selection_offset,
            self.current_bottom - 1,
        )

    def row_at_touch_point(self, point):
        """Index of the visible row under a logical-space tap, or None."""
        if point is None or not self.options:
            return None
        x, y = point
        visible = self.current_bottom - self.current_top
        if visible <= 0:
            return None
        top, line_height = self.get_row_geometry()
        if y < top or line_height <= 0:
            return None
        row = int((y - top) // line_height)
        if row >= visible:
            return None
        index = self.current_top + row
        if index >= len(self.options):
            return None
        return index
    
    def options_are_alphabetized(self):
        return False
    
    def _render_common(self):
        from display.display import Display as _Display
        if _Display._screensaver_active:
            return
        Display.clear(self.top_bar_text, bottom_bar_hints=self.get_bottom_bar_hints())
        
        self.adjust_selected_top_bottom_for_overflow()

        self._render()
        if(Theme.include_index_text()):
            letter = ''
            if(self.options_are_alphabetized()):
                letter=self.options[self.selected].get_primary_text()[0]
            Display.add_index_text(self.selected+1, len(self.options), force_include_index = True, 
                                   letter=letter)
        Display.present()

    def adjust_selected_top_bottom_for_overflow(self):
        self.selected = max(0, self.selected)
        self.selected = min(len(self.options)-1, self.selected)
        
        while(self.selected < self.current_top):
            self.current_top -= 1
            self.current_bottom -=1

        while(self.selected >= self.current_bottom):
            self.current_top += 1
            self.current_bottom +=1

    def adjust_selected(self, amount, skip_by_letter):
        if not self.options:
            return

        amount = self.calculate_amount_to_move_by(amount, skip_by_letter)

        # --- Step 2: Continue with normal scrolling/wrapping logic ---
        if self.selected == 0 and amount < 0:
            # Wrapping from top to bottom
            delta = self.current_bottom - self.current_top
            self.selected = len(self.options) - 1
            self.current_bottom = len(self.options)
            self.current_top = max(0, self.current_bottom - delta)
        elif self.selected == len(self.options) - 1 and amount > 0:
            # Wrapping from bottom to top
            delta = self.current_bottom - self.current_top
            self.selected = 0
            self.current_top = 0
            self.current_bottom = min(delta, len(self.options))
        else:
            # Normal adjustment
            self.selected = max(0, min(len(self.options) - 1, self.selected + amount))
            if amount > 1:
                self.current_top += amount
                self.current_bottom += amount

    def scroll_string(self,text, amt, text_available_width):
        if(Theme.scroll_rom_selection_text()):
            return TextUtils.scroll_string(text=text,
                                    amt=amt,
                                    text_available_width=text_available_width)
        else:
            return text

    def _get_text_height(self, purpose, text, heights):
        """The height of a row's text, from its font: measuring every row of a list is slow.
        heights keeps what was measured, per font."""
        key = (purpose, Display.requires_fallback_font(text, purpose))
        if(key not in heights):
            font = (Display.fallback_fonts if key[1] else Display.fonts)[purpose].font
            _, heights[key] = Display.get_text_dimensions_using_font(font, self.TALL_TEXT)
        return heights[key]

    def _calculate_line_height(self, include_description_line):
        padding = int(10 * Device.get_device().screen_height() / 480)
        text_line_height = Display.get_line_height(FontPurpose.LIST)
        text_line_height += padding
        icon_line_height = 0
        if(self.use_icons_to_calculate_line_height):
            for gridOrListEntry in self.options:
                if(gridOrListEntry.get_icon() is not None):
                    icon_w, icon_h = Display.get_image_dimensions(gridOrListEntry.get_icon())
                    icon_line_height = max(icon_line_height, icon_h)
        if(include_description_line):
            heights = {}
            for gridOrListEntry in self.options:
                if(gridOrListEntry.get_description() is not None):
                    title_h = self._get_text_height(FontPurpose.DESCRIPTIVE_LIST_TITLE, gridOrListEntry.get_primary_text(), heights)
                    description_h = self._get_text_height(FontPurpose.DESCRIPTIVE_LIST_DESCRIPTION, gridOrListEntry.get_description(), heights)
                    text_line_height = max(text_line_height, Theme.get_descriptive_list_text_offset_y() + title_h + description_h + padding)

        if(self.selected_bg is not None):
            bg_w, bg_height = Display.get_image_dimensions(self.selected_bg)

        if(Theme.get_use_text_for_line_height()):
            return max(text_line_height, icon_line_height)
        else:
            return max(icon_line_height, bg_height)
