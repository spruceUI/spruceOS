#!/usr/bin/env python3

import sdl2

from devices.device import Device
from display.display import Display
from utils.logger import PyUiLogger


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
