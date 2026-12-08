#!/usr/bin/env python3

from datetime import datetime
import os
from typing import List

from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.font_purpose import FontPurpose
from display.render_mode import RenderMode
from display.resize_type import ResizeType
from themes.theme import Theme
from views.full_screen_grid_view import FullScreenGridView
from views.grid_or_list_entry import GridOrListEntry
from views.selection import Selection

from gallery.views.display import CustomDisplay


class CustomFullScreenGridView(FullScreenGridView):
    def __init__(self, top_bar_text, options: List[GridOrListEntry], selected_bg: str = None,
                 selected_index=0, show_grid_text=True,
                 set_top_bar_text_to_selection=False,
                 unselected_bg = None, missing_image_path=None,
                 resize_type = ResizeType.ZOOM,
                 render_text_overlay = True,
                 image_resize_height_multiplier = None):
        super().__init__(top_bar_text, options, selected_bg, selected_index,
                         show_grid_text, set_top_bar_text_to_selection, unselected_bg,
                         missing_image_path, resize_type, render_text_overlay,
                         image_resize_height_multiplier)

    def delete_file(self) -> bool:
        file_path = self.options[self.selected].image_path

        CustomDisplay.clear("")
        CustomDisplay.render_image_and_text(file_path, "Are you sure you want to delete this file PERMANENTLY?", 45, 25, 75)
        CustomDisplay.present()

        input = Controller.wait_for_input([ControllerInput.A, ControllerInput.B])

        if(input == ControllerInput.A):
            os.remove(file_path)
        else:
            return False

        return True

    def show_details(self) -> None:
        f_path = self.options[self.selected].image_path
        f_dim_w, f_dim_h = CustomDisplay.get_source_image_dimensions(f_path)

        f_stat = os.stat(f_path)
        f_size = f_stat.st_size / 1024

        f_time = datetime.fromtimestamp(f_stat.st_mtime)
        f_time = f_time.strftime('%d/%m/%y %H:%M:%S %p')

        details_text = (
            f"File path: {f_path}\n"
            f"Dimensions: {f_dim_w} x {f_dim_h}\n"
            f"File size: {f_size:.2f} KB\n"
            f"Date/time: {f_time}\n"
        )

        split_message = CustomDisplay.split_message(details_text, FontPurpose.DESCRIPTIVE_LIST_DESCRIPTION, clip_to_device_width=True)
        _, text_h = CustomDisplay.get_text_dimensions(FontPurpose.DESCRIPTIVE_LIST_DESCRIPTION, "W")

        height_per_line = text_h + int(5 * Device.get_device().screen_height()/480)
        y_center = Device.get_device().screen_height() // 2
        y_offset = y_center - (len(split_message) * height_per_line) // 2

        CustomDisplay.clear("")
        for i, line in enumerate(split_message):
            CustomDisplay.render_text(line, 20,
                                      y_offset + i * height_per_line,
                                      Theme.text_color(FontPurpose.DESCRIPTIVE_LIST_DESCRIPTION),
                                      purpose=FontPurpose.DESCRIPTIVE_LIST_DESCRIPTION,
                                      render_mode=RenderMode.TOP_LEFT_ALIGNED)
        CustomDisplay.present()

        input = Controller.wait_for_input([ControllerInput.B, ControllerInput.A])

        if input:
            return None

    def get_selection(self, select_controller_inputs=[ControllerInput.A]) -> Selection:
        self._render()

        if (Controller.get_input()):
            if Controller.last_input() in select_controller_inputs:
                return Selection(self.get_selected_option(), Controller.last_input(), self.selected)
            elif Controller.last_input() == ControllerInput.B:
                return Selection(self.get_selected_option(), Controller.last_input(), self.selected)
            elif Controller.last_input() == ControllerInput.DPAD_LEFT:
                self.adjust_selected(-1, skip_by_letter=False)
                self.y_rotate_instead = False
            elif Controller.last_input() == ControllerInput.DPAD_RIGHT:
                self.adjust_selected(+1, skip_by_letter=False)
                self.y_rotate_instead = False
            elif Controller.last_input() == ControllerInput.L1:
                self.adjust_selected(-5, skip_by_letter=False)
            elif Controller.last_input() == ControllerInput.R1:
                self.adjust_selected(+5, skip_by_letter=False)
            elif Controller.last_input() == ControllerInput.L2:
                self.adjust_selected(-5, skip_by_letter=True if not Theme.skip_main_menu() else Device.get_device().get_system_config().get_skip_by_letter())
            elif Controller.last_input() == ControllerInput.R2:
                self.adjust_selected(+5, skip_by_letter=True if not Theme.skip_main_menu() else Device.get_device().get_system_config().get_skip_by_letter())

        return Selection(self.get_selected_option(), None, self.selected)

    def _clear(self) -> None:
        if (self.set_top_bar_text_to_selection) and len(self.options) > 0:
            CustomDisplay.clear(
                self.options[self.selected].get_primary_text(), hide_top_bar_icons=True, bottom_bar_hints=self.get_bottom_bar_hints())
        else:
            CustomDisplay.clear(self.top_bar_text, bottom_bar_hints=self.get_bottom_bar_hints())

    def _render_image(self, index=None, x_offset=0, y_add_offset=0, render_text_overlay=True, text_alpha=None) -> None:
        opt_len = len(self.options) - 1

        if opt_len == -1:
            return None

        if index > opt_len:
            index = opt_len

        super()._render_image(index=index, x_offset=x_offset, y_add_offset=y_add_offset,
                              render_text_overlay=render_text_overlay, text_alpha=text_alpha)

    def _render_primary_image(self,
                              image_path: str,
                              x: int,
                              y: int,
                              render_mode=RenderMode.TOP_LEFT_ALIGNED,
                              target_width=None,
                              target_height=None,
                              resize_type=None):

        w,h = CustomDisplay.render_image(image_path=image_path,
                                   x=x,
                                   y=y,
                                   render_mode=render_mode,
                                   target_width=target_width,
                                   target_height=target_height,
                                   resize_type=resize_type,)

        if(w == 0):
            w,h = CustomDisplay.render_image(image_path=self.missing_image_path,
                                   x=x,
                                   y=y,
                                   render_mode=render_mode,
                                   target_width=target_width,
                                   target_height=target_height,
                                   resize_type=resize_type)

        return w,h

    def _render_bottom_bar_text(self) -> None:
        CustomDisplay.add_index_text(self.selected+1, len(self.options))
