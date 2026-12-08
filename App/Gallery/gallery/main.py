#!/usr/bin/env python3

from dataclasses import dataclass
from pathlib import Path
import time

import sdl2

from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.resize_type import ResizeType
from menus.common.bottom_bar import BottomBarHint
from themes.theme import Theme
from views.grid_or_list_entry import GridOrListEntry
from views.selection import Selection

from gallery.views.full_screen_grid_view import CustomFullScreenGridView
from gallery.views.grid_view import CustomGridView
from gallery.views.zoom_view import ZoomView
from gallery.utils import *


def main_view() -> None:
    cols=4
    rows=2
    selected = Selection(None, None, 0)

    image_list = get_image_files()
    filters = generate_filters(image_list)
    current_filter = None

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
        BottomBarHint(ControllerInput.Y, "Filter"),
    ])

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
                res = image_view(view.options, selected, filters, current_filter)

                if res.reload_files:
                    image_list, current_filter = verify_filter(image_list, filters, current_filter)

                    if not image_list:
                        no_images_screen()
                        return None

                    view.options = image_list

                view.selected = res.index

        if inp == ControllerInput.X:
            if view.delete_mode:
                if view.delete_files():
                    image_list, current_filter = verify_filter(image_list, filters, current_filter)

                    if not image_list:
                        no_images_screen()
                        return None

                    view.options = image_list
            else:
                view.toggle_mode()

        if inp == ControllerInput.Y:
            if view.delete_mode:
                view.toggle_mode()
                view.clear_marked_files()

            filter_res = view.filters_menu(filters)

            if filter_res.clear:
                image_list = get_image_files()
                current_filter = None
                filters = generate_filters(image_list)

                if not image_list:
                    no_images_screen()
                    return None

                view.options = image_list
            else:
                if filter_res.filter_key:
                    current_filter = filter_res.filter_key
                    filtered = filters[filter_res.filter_key]
                    image_list = generate_entries(filtered)

                    if not image_list:
                        image_list = get_image_files()

                        if not image_list:
                            no_images_screen()
                            return None

                    view.options = image_list

def image_view(options: List[GridOrListEntry],
               selected: Selection,
               filters: Dict[str, List[Path]],
               current_filter: None|str) -> ViewResult:

    view = CustomFullScreenGridView(options=options,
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
            ipath = options[idx].get_image_path()
            zoom_view(ipath)

        if inp == ControllerInput.X:
            if view.delete_file():
                reload_files = True

                if current_filter:
                    filtered = filters[current_filter]
                    options = generate_entries(filtered)
                else:
                    options = get_image_files()

                if not options:
                    return ViewResult(0, reload_files)

                view.options = options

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

if __name__ == "__main__":
    main_view()
