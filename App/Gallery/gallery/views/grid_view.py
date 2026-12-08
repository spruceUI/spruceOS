#!/usr/bin/env python3

import os
from pathlib import Path
from typing import Dict, List

from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from display.render_mode import RenderMode
from menus.common.bottom_bar import BottomBarHint
from themes.theme import Theme
from views.descriptive_list_view import DescriptiveListView
from views.grid_or_list_entry import GridOrListEntry
from views.grid_view import GridView

from gallery.views.display import CustomDisplay
from gallery.utils import FilterResult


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

    def filters_menu(self, filters: Dict[str, List[Path]]) -> FilterResult:
        entries = [GridOrListEntry(primary_text="Clear current filter", icon=None, description=None)]

        for k in filters.keys():
            desc = f"{len(filters[k])} images"
            icon = str(filters[k][0])
            entries.append(GridOrListEntry(primary_text=k, icon=icon, description=desc))
            
        view = DescriptiveListView(options=entries,
                                   top_bar_text="Filters",
                                   selected_bg=Theme.get_popup_menu_selected_bg()
        )

        while True:
            selected = view.get_selection(
                [ControllerInput.A,
                ControllerInput.B]
            )

            if selected is None:
                continue

            inp = selected.get_input()

            if inp == ControllerInput.B:
                return FilterResult(None, False)

            if inp == ControllerInput.A:
                if view.selected == 0:
                    return FilterResult(None, True)
                else:
                    sel = view.options[view.selected].primary_text
                    return FilterResult(sel, False)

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
