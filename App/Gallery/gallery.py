#!/usr/bin/env python3

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List

import os
import sdl2
import time
import math

from controller.controller import Controller
from devices.device import Device
from display.display import Display
from display.font_purpose import FontPurpose
from display.render_mode import RenderMode
from display.resize_type import ResizeType
from menus.common.bottom_bar import BottomBarHint
from themes.theme import Theme
from views.full_screen_grid_view import FullScreenGridView
from views.grid_view import GridView
from views.grid_or_list_entry import GridOrListEntry
from views.selection import Selection
from controller.controller_inputs import ControllerInput
from views.view import View
from utils.logger import PyUiLogger

@dataclass
class ViewResult:
    index: int
    reload_files: bool

class CustomDisplay(Display):
    @classmethod
    def init(cls) -> None:
        super().__init__(cls)

    @classmethod
    def crop_surface_to_max_texture_size(cls, surface, image_path) -> sdl2.SDL_Surface:
        device = Device.get_device()
        max_w = device.max_texture_width()
        max_h = device.max_texture_height()
        surface_w, surface_h = surface.contents.w, surface.contents.h

        if (surface_w > max_w) or (surface_h > max_h):
            from sdl2.sdlgfx import zoomSurface

            fit_to_max_texture = min((max_w / surface_w), (max_h / surface_h))
            scaled = zoomSurface(surface, fit_to_max_texture, fit_to_max_texture, 1)

            scaled_w = surface_h * fit_to_max_texture
            scaled_h = surface_w * fit_to_max_texture
            PyUiLogger.get_logger().info(f"Scaled {image_path} from {surface_w} x {surface_h} to {scaled_w} x {scaled_h} to fit the texture limit")

            sdl2.SDL_FreeSurface(surface)

            return scaled

        return surface

class CustomGridView(GridView):
    def __init__(self, top_bar_text, options: List[GridOrListEntry], cols: int, rows: int, selected_bg: str = None,
                 selected_index=0, show_grid_text=True, resized_width=None, resized_height=None,
                 set_top_bar_text_to_selection=False, set_bottom_bar_text_to_selection=False, resize_type=None,
                 unselected_bg = None, grid_img_y_offset=None, missing_image_path=None,
                 wrap_around_single_row=None) -> None:
        super().__init__(top_bar_text, options, cols, rows, selected_bg, selected_index, show_grid_text, resized_width,
                         resized_height, set_top_bar_text_to_selection, set_bottom_bar_text_to_selection, resize_type,
                         unselected_bg, grid_img_y_offset, missing_image_path, wrap_around_single_row)

        self.delete_mode = False
        self.marked_files = []

    def toggle_mode(self) -> None:
        self.delete_mode = not self.delete_mode

        if self.delete_mode:
            self.set_bottom_bar_hints_provider(lambda _: [
                BottomBarHint(ControllerInput.A, "Mark"),
                BottomBarHint(ControllerInput.B, "Back"),
                BottomBarHint(ControllerInput.X, "Delete"),
            ])
        else:
            self.top_bar_text = "Screenshots"
            self.set_bottom_bar_hints_provider(lambda _: [
                BottomBarHint(ControllerInput.A, "View"),
                BottomBarHint(ControllerInput.B, "Close"),
                BottomBarHint(ControllerInput.X, "Delete"),
            ])

    def clear_marked_files(self) -> None:
        self.marked_files = []

        for f in self.options:
            f.primary_text = " "

    def delete_files(self) -> bool:
        m_files = len(self.marked_files)

        if m_files == 0:
            return False

        CustomDisplay.display_message_multiline([f"Are you sure you want to delete {m_files} files PERMANENTLY?"], 0)
        input = Controller.wait_for_input([ControllerInput.A, ControllerInput.B])

        if(input == ControllerInput.A):
            for f in self.marked_files:
                os.remove(f)
        else:
            return False

        self.clear_marked_files()
        self.toggle_mode()

        return True

    def mark_file(self, file_path, sel_index) -> None:
        if file_path in self.marked_files:
            self.options[sel_index].primary_text = " "
            self.marked_files.remove(file_path)
        else:
            self.options[sel_index].primary_text = "X"
            self.marked_files.append(file_path)

        self.top_bar_text = f"{len(self.marked_files)} files selected"

    def _render_primary_image(self,
                              image_path: str,
                              x: int,
                              y: int,
                              render_mode=RenderMode.TOP_LEFT_ALIGNED,
                              target_width=None,
                              target_height=None,
                              resize_type=None) -> tuple[int]:

        w,h = CustomDisplay.render_image(image_path=image_path,
                                   x=x,
                                   y=y,
                                   render_mode=render_mode,
                                   target_width=target_width,
                                   target_height=target_height,
                                   resize_type=resize_type)

        if(w == 0):
            w,h = CustomDisplay.render_image(image_path=self.missing_image_path,
                                   x=x,
                                   y=y,
                                   render_mode=render_mode,
                                   target_width=target_width,
                                   target_height=target_height,
                                   resize_type=resize_type)
        return w,h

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

class ZoomView(View):
    def __init__(self, image_path: str, hints: List[ControllerInput]) -> None:
        super().__init__()

        self.PAN_STEP = 8
        self.show_ui = True

        self.image_path = image_path
        self.img_surface = CustomDisplay.convert_surface_to_safe_format(CustomDisplay.image_load(self.image_path))

        if not self.img_surface:
            PyUiLogger.get_logger().error(f"Failed to load image: {self.image_path}")
            return None

        self.img_w = self.img_surface.contents.w
        self.img_h = self.img_surface.contents.h

        self.device_w = Device.get_device().screen_width()
        self.device_h = Device.get_device().screen_height()

        if "MIYOO_MINI_FAMILY" in Device.get_device().get_device_names():
            self.canvas_surface = sdl2.SDL_CreateRGBSurfaceWithFormat(0, self.device_w, self.device_h, 32, sdl2.SDL_PIXELFORMAT_ARGB8888)
            self.blit_zoom = True
        else:
            self.canvas_surface = None
            self.blit_zoom = False

        self.map_mult = max(self.device_w, self.device_h) / (max(self.img_w, self.img_h) * 6)

        # Center and fit to screen
        self.fit_to_screen = min((self.device_w / self.img_w), (self.device_h / self.img_h)) * 100
        self.zoom = self.fit_to_screen
        self.zoom_w = int(self.img_w * (self.zoom / 100))
        self.zoom_h = int(self.img_h * (self.zoom / 100))
        self.zoom_x = (self.device_w - self.zoom_w) / 2
        self.zoom_y = (self.device_h - self.zoom_h) / 2

        self.bottom_bar_hints = hints

        CustomDisplay.clear("")

        self.render_image()

    def pan_right(self) -> None:
        if self.zoom_x > self.device_w - self.zoom_w:
            self.zoom_x -= self.PAN_STEP
            self.render_image()

    def pan_left(self) -> None:
        if self.zoom_x < 0:
            self.zoom_x += self.PAN_STEP
            self.render_image()

    def pan_down(self) -> None:
        if self.zoom_y > self.device_h - self.zoom_h:
            self.zoom_y -= self.PAN_STEP
            self.render_image()

    def pan_up(self) -> None:
        if self.zoom_y < 0:
            self.zoom_y += self.PAN_STEP
            self.render_image()

    def zoom_in(self) -> None:
        self.zoom += 10
        self.render_image()

    def zoom_out(self) -> None:
        if self.zoom > 10: self.zoom -= 10
        self.render_image()

    def _render_zoom_level(self, x1, x2, y1, y2) -> None:
        cx = x1 + ((x2 - x1) // 2)
        cy = y1 + ((y2 - y1) // 2)

        f_zoom = self.zoom / 100
        CustomDisplay.render_text(f"{f_zoom:.1f}x",
                            cx, cy,
                            Theme.text_color(FontPurpose.DESCRIPTIVE_LIST_DESCRIPTION),
                            FontPurpose.DESCRIPTIVE_LIST_DESCRIPTION,
                            RenderMode.MIDDLE_CENTER_ALIGNED)

    def _render_box_alpha(self, color, x, y, w, h) -> None:
        CustomDisplay._frame_draws.append(("box", color, x, y, w, h))
        sdl2.SDL_SetRenderDrawColor(CustomDisplay.renderer.renderer, color[0], color[1], color[2], color[3])
        rect = sdl2.SDL_Rect(x, y, w, h)
        sdl2.SDL_RenderFillRect(CustomDisplay.renderer.renderer, rect)

    def _render_imagemap(self) -> None:
        f_zoom = self.zoom / 100

        # Border box (image size)
        border_w = int(self.img_w * self.map_mult)
        border_h = int(self.img_h * self.map_mult)

        b_x1 = self.device_w - border_w - 8
        b_y1 = 8
        b_x2 = b_x1 + border_w - 1
        b_y2 = b_y1 + border_h - 1

        # Inner box (screen size)
        inner_w = int(self.device_w * self.map_mult * (1 / f_zoom))
        inner_h = int(self.device_h * self.map_mult * (1 / f_zoom))

        w_diff = 0
        if border_w <= inner_w: w_diff = math.ceil(abs(border_w - inner_w) / 2)

        h_diff = 0
        if border_h <= inner_h: h_diff = math.ceil(abs(border_h - inner_h) / 2)

        if inner_h == border_h:
            i_y1 = b_y1
            i_y2 = b_y2
        else:
            i_y1 = int(b_y1 + ((-self.zoom_y * (1 / f_zoom)) * self.map_mult) - h_diff)
            if inner_h > border_h: i_y1 += h_diff
            i_y2 = i_y1 + inner_h

        if inner_w == border_w:
            i_x1 = b_x1
            i_x2 = b_x2
        else:
            i_x1 = int(b_x1 + ((-self.zoom_x * (1 / f_zoom)) * self.map_mult) - w_diff)
            if inner_w > border_w: i_x1 += w_diff
            i_x2 = i_x1 + inner_w

        if (inner_h <= border_h) and (inner_w <= border_w):
            if i_y2 > b_y2: i_y2 = b_y2
            if i_x2 > b_x2: i_x2 = b_x2

        # Corner padding
        bbox_y1 = min(min(i_y1, b_y1), min(i_y2, b_y2))
        bbox_x2 = max(max(i_x1, b_x1), max(i_x2, b_x2))

        if bbox_x2 > self.device_w - 8:
            pad_x = bbox_x2 - (self.device_w - 8)

            b_x1 -= pad_x
            b_x2 -= pad_x

            i_x1 -= pad_x
            i_x2 -= pad_x

        if bbox_y1 < 8:
            pad_y = 8 - bbox_y1

            b_y1 += pad_y
            b_y2 += pad_y

            i_y1 += pad_y
            i_y2 += pad_y

        # Actually draw the boxes
        self._render_box_alpha((128, 128, 128, 160), b_x1, b_y1, b_x2 - b_x1, b_y2 - b_y1)
        self._render_box_alpha((112, 112, 112, 192), i_x1, i_y1, i_x2 - i_x1, i_y2 - i_y1)

        # Draw zoom level
        bbox_x1 = min(min(i_x1, b_x1), min(i_x2, b_x2))
        bbox_x2 = max(max(i_x1, b_x1), max(i_x2, b_x2))
        bbox_y1 = min(min(i_y1, b_y1), min(i_y2, b_y2))
        bbox_y2 = max(max(i_y1, b_y1), max(i_y2, b_y2))

        self._render_zoom_level(bbox_x1, bbox_x2, bbox_y1, bbox_y2)

    def _render_image_zoom(self) -> None:
        CustomDisplay.render_box((0, 0, 0), 0, 0, self.device_w, self.device_h)
        CustomDisplay.render_image(image_path=self.image_path,
                                   x=self.zoom_x, y=self.zoom_y,
                                   render_mode=RenderMode.TOP_LEFT_ALIGNED,
                                   target_width=self.zoom_w,
                                   target_height=self.zoom_h,
                                   resize_type=ResizeType.ZOOM)

    def _render_screen_surface(self) -> None:
        texture = sdl2.SDL_CreateTextureFromSurface(CustomDisplay.renderer.renderer, self.canvas_surface)
        CustomDisplay._render_surface_texture(x=0, y=0, texture=texture,
                                        w=self.device_w, h=self.device_h,
                                        render_mode=RenderMode.TOP_LEFT_ALIGNED,
                                        texture_id=self.image_path)

        sdl2.SDL_DestroyTexture(texture)

    def _blit_image_zoom(self) -> None:
        from sdl2.sdlgfx import zoomSurface

        sdl2.SDL_FillRect(self.canvas_surface, None, sdl2.SDL_MapRGB(self.canvas_surface.contents.format, 0, 0, 0))

        if self.zoom == 100:
            z_image = sdl2.SDL_ConvertSurface(self.img_surface, self.img_surface.contents.format, sdl2.SDL_SWSURFACE)
        else:
            f_zoom = self.zoom / 100
            z_image = zoomSurface(self.img_surface, f_zoom, f_zoom, 0)

        z_rect = sdl2.SDL_Rect(self.zoom_x, self.zoom_y, self.zoom_w, self.zoom_h)
        sdl2.SDL_BlitSurface(z_image, None, self.canvas_surface, z_rect)

        sdl2.SDL_FreeSurface(z_image)

        self._render_screen_surface()

    def render_image(self) -> None:
        self.zoom_w = int(self.img_w * (self.zoom / 100))
        self.zoom_h = int(self.img_h * (self.zoom / 100))

        x_diff = 0
        y_diff = 0

        self.zoom_w = int(self.img_w * (self.zoom / 100))
        self.zoom_h = int(self.img_h * (self.zoom / 100))

        if self.zoom <= self.fit_to_screen:
            self.zoom_x = (self.device_w - self.zoom_w) // 2
            self.zoom_y = (self.device_h - self.zoom_h) // 2
        else:
            x_diff = self.device_w - self.zoom_w
            y_diff = self.device_h - self.zoom_h

            if self.zoom_x < x_diff: self.zoom_x -= self.zoom_x - x_diff
            if self.zoom_x > 0: self.zoom_x = 0

            if self.zoom_y < y_diff: self.zoom_y -= self.zoom_y - y_diff
            if self.zoom_y > 0: self.zoom_y = 0

            if (self.zoom_w <= self.device_w) or (self.zoom_h <= self.device_h):
                if self.zoom_w <= self.device_w: self.zoom_x = (self.device_w - self.zoom_w) // 2
                if self.zoom_h <= self.device_h: self.zoom_y = (self.device_h - self.zoom_h) // 2

        if self.blit_zoom:
            self._blit_image_zoom()
        else:
            self._render_image_zoom()

        if self.show_ui:
            if(Theme.context_buttons_enabled()):
                CustomDisplay.bottom_bar.render_context_bottom_bar(self.bottom_bar_hints)

            if self.zoom > self.fit_to_screen:
                self._render_imagemap()

        CustomDisplay.present()


def get_image_files() -> list[GridOrListEntry]:
    spath = Path("/mnt/SDCARD/Saves/screenshots")

    entries = []
    for p in sorted(spath.rglob("*"), key=os.path.getmtime, reverse=True):
        if p.suffix.lower() in [".png", ".jpg", ".jpeg", ".bmp"]:
            entries.append(GridOrListEntry(primary_text=" ", image_path=str(p)))

    return entries

def no_images_screen() -> None:
    CustomDisplay.clear("")

    notfound = "/mnt/SDCARD/spruce/imgs/notfound.png"
    CustomDisplay.render_image_and_text(notfound, "No screenshots found.", 35, 25, 75)
    CustomDisplay.present()

    time.sleep(3)

def main_view() -> None:
    cols=4
    rows=2
    selected = Selection(None, None, 0)
    image_list = get_image_files()

    if not image_list:
        no_images_screen()
        return None

    scaling = int(Device.get_device().screen_width() * 0.2)
    view = CustomGridView(options=image_list,
                          top_bar_text="Screenshots", cols=cols, rows=rows,
                          selected_index=selected.get_index(),
                          show_grid_text=True,
                          selected_bg=Theme.get_grid_bg(rows, cols, False),
                          unselected_bg=Theme.get_grid_bg_unselected(rows, cols, False),
                          resize_type=ResizeType.FIT,
                          resized_height=scaling,
                          resized_width=scaling,
                          set_bottom_bar_text_to_selection=False)

    view.set_bottom_bar_hints_provider(lambda _: [
        BottomBarHint(ControllerInput.A, "View"),
        BottomBarHint(ControllerInput.B, "Close"),
        BottomBarHint(ControllerInput.X, "Delete"),
    ])

    while True:
        selected = view.get_selection(
            [ControllerInput.A,
             ControllerInput.B,
             ControllerInput.X]
        )

        if selected is None:
            continue

        inp = selected.get_input()

        if inp == ControllerInput.B:
            if view.delete_mode:
                view.toggle_mode()
                view.clear_marked_files()
            else:
                return None

        if inp == ControllerInput.A:
            if view.delete_mode:
                idx = selected.get_index()
                view.mark_file(image_list[idx].image_path, idx)
            else:
                res = image_view(image_list, selected)

                if res.index == -1:
                    no_images_screen()
                    return None

                if res.reload_files:
                    image_list = get_image_files()
                    view.options = image_list

                view.selected = res.index

        if inp == ControllerInput.X:
            if view.delete_mode:
                if view.delete_files():
                    image_list = get_image_files()

                    if not image_list:
                        no_images_screen()
                        return None

                    view.options = image_list
            else:
                view.toggle_mode()

def image_view(image_list: list[GridOrListEntry], selected: Selection) -> ViewResult:
    view = CustomFullScreenGridView(options=image_list,
                                    top_bar_text="",
                                    resize_type=ResizeType.FIT,
                                    render_text_overlay=False,
                                    selected_index=selected.get_index())

    view.set_bottom_bar_hints_provider(lambda _: [
        BottomBarHint(ControllerInput.A, "Zoom"),
        BottomBarHint(ControllerInput.B, "Back"),
        BottomBarHint(ControllerInput.X, "Delete"),
        BottomBarHint(ControllerInput.Y, "Details"),
    ])

    reload_files = False

    while True:
        selected = view.get_selection(
            [ControllerInput.A,
             ControllerInput.B,
             ControllerInput.X,
             ControllerInput.Y]
        )

        if selected is None:
            continue

        inp = selected.get_input()

        if inp == ControllerInput.B:
            return ViewResult(view.selected, reload_files)

        if inp == ControllerInput.A:
            idx = selected.get_index()
            ipath = image_list[idx].get_image_path()
            zoom_view(ipath)

        if inp == ControllerInput.X:
            if view.delete_file():
                reload_files = True
                image_list = get_image_files()

                if not image_list:
                    return ViewResult(-1, reload_files)

                view.options = image_list

        if inp == ControllerInput.Y:
            view.show_details()

def zoom_view(image: Path) -> None:
    bottom_bar_hints = [
        BottomBarHint(ControllerInput.B, "Back"),
        BottomBarHint(ControllerInput.X, "Zoom in"),
        BottomBarHint(ControllerInput.Y, "Zoom out"),
    ]

    view = ZoomView(image_path=image, hints=bottom_bar_hints)

    ui_wait = 5
    start = time.monotonic()
    delta = 0

    while True:
        delta = time.monotonic() - start

        if delta > ui_wait:
            start = time.monotonic() - ui_wait - 1
            if view.show_ui:
                view.show_ui = False
                view.render_image()

        if not Controller.get_input():
            continue

        if not view.show_ui:
            view.show_ui = True
            view.render_image()

        start = time.monotonic()
        delta = 0

        inp = Controller.last_input()

        match inp:
            case ControllerInput.A:
                pass
            case ControllerInput.B:
                sdl2.SDL_FreeSurface(view.img_surface)
                sdl2.SDL_FreeSurface(view.canvas_surface)
                return None
            case ControllerInput.X:
                view.zoom_in()
            case ControllerInput.Y:
                view.zoom_out()
            case ControllerInput.DPAD_RIGHT:
                view.pan_right()
            case ControllerInput.DPAD_LEFT:
                view.pan_left()
            case ControllerInput.DPAD_DOWN:
                view.pan_down()
            case ControllerInput.DPAD_UP:
                view.pan_up()

def main() -> None:
    main_view()

if __name__ == "__main__":
    main()
