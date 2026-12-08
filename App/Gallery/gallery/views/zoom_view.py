#!/usr/bin/env python3

import math
from typing import List

import sdl2

from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.font_purpose import FontPurpose
from display.render_mode import RenderMode
from display.resize_type import ResizeType
from themes.theme import Theme
from utils.logger import PyUiLogger
from views.view import View

from gallery.views.display import CustomDisplay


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
