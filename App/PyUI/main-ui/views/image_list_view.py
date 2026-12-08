import time
from typing import List
from controller.controller_inputs import ControllerInput
from devices.device import Device
from display.display import Display
from display.font_purpose import FontPurpose
from display.render_mode import RenderMode
from display.x_render_option import XRenderOption
from display.y_render_option import YRenderOption
from themes.theme import Theme
from views.grid_or_list_entry import GridOrListEntry
from views.non_descriptive_list_view import NonDescriptiveListView
from views.text_to_image_relationship import TextToImageRelationship

class ImageListView(NonDescriptiveListView):
    def __init__(self, top_bar_text,
                 options: List[GridOrListEntry], img_offset_x : int, img_offset_y : int, img_width : int, img_height: int,
                 selected_index : int, use_icons_to_calculate_line_height : bool, image_render_mode: RenderMode, selected_bg = None, usable_height = None,
                 text_to_image_relationship = TextToImageRelationship.LEFT_OF_IMAGE):
        super().__init__(top_bar_text=top_bar_text,
                         options=options,
                         selected_index=selected_index,
                         use_icons_to_calculate_line_height=use_icons_to_calculate_line_height,
                         image_render_mode=image_render_mode,
                         selected_bg=selected_bg,
                         usable_height=usable_height)

        self.img_offset_x = img_offset_x
        self.img_offset_y = img_offset_y
        self.img_width = img_width
        self.img_height = img_height
        self.text_to_image_relationship = text_to_image_relationship
        self.prev_index = -1
        self.scroll_text_amount = 0
        self.selected_same_entry_time = time.time()
        self.space_width, self.char_height = Display.get_text_dimensions(FontPurpose.LIST," ")

    def get_row_geometry(self):
        if self.text_to_image_relationship == TextToImageRelationship.BELOW_IMAGE:
            y_pad = 20
            return (
                Display.get_top_bar_height() + y_pad * 2 + self.img_height,
                self.line_height
            )
        return super().get_row_geometry()

    def _render_text(self, visible_options):
        for visible_index, (imageTextPair) in enumerate(visible_options):
            actual_index = self.current_top + visible_index
            text_available_width = None #just take up as much space as needed
            text_pad = Theme.scale_with_width_multiplier( 20 )
            if(TextToImageRelationship.LEFT_OF_IMAGE == self.text_to_image_relationship):
                render_mode=RenderMode.MIDDLE_LEFT_ALIGNED
                x_value = 0 
                y_value = self.base_y_offset + self.line_height//2
                text_available_width = self.get_img_x_starting() - text_pad*2
            elif(TextToImageRelationship.RIGHT_OF_IMAGE == self.text_to_image_relationship):
                render_mode=RenderMode.MIDDLE_LEFT_ALIGNED
                x_value = self.img_width//2 + self.img_offset_x
                y_value = self.base_y_offset + self.line_height//2
                text_available_width = Device.get_device().screen_width() - self.img_width - text_pad*2
            elif(TextToImageRelationship.BELOW_IMAGE == self.text_to_image_relationship):
                render_mode=RenderMode.MIDDLE_CENTER_ALIGNED
                x_value = Device.get_device().screen_width() // 2
                y_pad = 20 #TODO get from somewhere
                y_value = (Display.get_top_bar_height() + y_pad*2 + self.img_height)  + self.line_height//2
                text_available_width = Device.get_device().screen_width() - text_pad * 2
            elif(TextToImageRelationship.ABOVE_IMAGE == self.text_to_image_relationship):
                render_mode=RenderMode.MIDDLE_CENTER_ALIGNED
                x_value = Device.get_device().screen_width() // 2
                y_value = self.base_y_offset + self.line_height//2
                text_available_width = Device.get_device().screen_width() - text_pad * 2
            elif(TextToImageRelationship.TEXT_AROUND_LEFT_IMAGE == self.text_to_image_relationship):
                render_mode=RenderMode.MIDDLE_LEFT_ALIGNED
                x_value = 0
                y_value = self.base_y_offset + self.line_height//2
                text_available_width = Device.get_device().screen_width() - text_pad*2
            elif(TextToImageRelationship.TEXT_AROUND_RIGHT_IMAGE == self.text_to_image_relationship):
                render_mode=RenderMode.MIDDLE_LEFT_ALIGNED
                x_value = 0 
                y_value = self.base_y_offset + self.line_height//2
                text_available_width = self.get_img_x_starting() - text_pad*2

            y_value += visible_index * self.line_height
            text_x_value = x_value if render_mode.x_mode == XRenderOption.CENTER else x_value + text_pad
            selected_x_value = 0

            #Do these work?
            if(TextToImageRelationship.TEXT_AROUND_LEFT_IMAGE == self.text_to_image_relationship and self.is_y_coord_in_img_box(y_value)):
                render_mode=RenderMode.MIDDLE_LEFT_ALIGNED
                x_value = self.img_width//2 + self.img_offset_x
                selected_x_value = x_value
                text_x_value = x_value + text_pad
                text_available_width = Device.get_device().screen_width() - self.img_width - text_pad*2
            elif(TextToImageRelationship.TEXT_AROUND_RIGHT_IMAGE == self.text_to_image_relationship and self.is_y_coord_in_img_box(y_value)):
                render_mode=RenderMode.MIDDLE_LEFT_ALIGNED
                x_value = self.img_width//2 + self.img_offset_x
                selected_x_value = x_value
                text_available_width = Device.get_device().screen_width() - self.img_width - text_pad*2
                text_x_value = x_value + text_pad


            scroll_amt = 0

            if actual_index == self.selected:
                color = Theme.text_color_selected(FontPurpose.LIST)
                if(self.selected_bg is not None):
                    selected_bg_y = y_value - self.line_height // 2
                    Display.render_image(
                        self.selected_bg,
                        selected_x_value,
                        selected_bg_y,
                        RenderMode.TOP_LEFT_ALIGNED,
                        crop_w=text_available_width + text_pad * 2,
                        crop_h=self.line_height
                    )

                if self.prev_index == self.selected:
                    scroll_amt = self.scroll_text_amount

                    now = time.perf_counter()
                    elapsed = now - self.selected_same_entry_time

                    if elapsed >= 1.0:
                        if not hasattr(self, "last_scroll_time"):
                            self.last_scroll_time = now

                        if now - self.last_scroll_time >= 0.066:
                            self.scroll_text_amount += 1
                            self.last_scroll_time = now
                else:
                    self.scroll_text_amount = 0
                    self.selected_same_entry_time = time.perf_counter()
                    self.last_scroll_time = self.selected_same_entry_time
            else:
                color = Theme.text_color(FontPurpose.LIST)

            primary_text = imageTextPair.get_primary_text() or ""
            icon = imageTextPair.get_icon()
            if icon is not None:
                if render_mode.x_mode == XRenderOption.CENTER:
                    icon_width, _ = Display.get_image_dimensions(icon)
                    text_width, _ = Display.get_text_dimensions(FontPurpose.LIST, primary_text)
                    text_is_clipped = text_available_width is not None and text_width > text_available_width
                    if text_available_width is not None:
                        text_width = min(text_width, text_available_width)
                    icon_x = x_value - text_width // 2 - 5 - icon_width
                    icon_shift = max(0, text_pad - icon_x)
                    if text_is_clipped:
                        icon_shift = (icon_shift + 1) // 2
                    icon_x += icon_shift
                    text_x_value += icon_shift
                    if icon_shift and text_available_width is not None:
                        screen_width = Device.get_device().screen_width()
                        right_text_width = max(0, 2 * (screen_width - text_pad - text_x_value))
                        text_available_width = min(text_available_width, right_text_width)
                    if text_is_clipped:
                        icon_x = text_x_value - text_available_width // 2 - 5 - icon_width
                    Display.render_image(icon, icon_x, y_value, RenderMode.MIDDLE_LEFT_ALIGNED)
                else:
                    icon_width, _ = Display.render_image(icon, text_x_value, y_value, render_mode)
                    text_x_value += icon_width + 5 #TODO get 5 from somewhere
                    text_available_width -= icon_width

            text_width, _ = Display.get_text_dimensions(FontPurpose.LIST, primary_text)
            if (
                actual_index == self.selected
                and Theme.scroll_rom_selection_text()
                and text_available_width is not None
            ):
                Display.render_scrolling_text(
                    primary_text,
                    text_x_value,
                    y_value,
                    color,
                    FontPurpose.LIST,
                    render_mode,
                    viewport_width=text_available_width,
                    scroll_offset=scroll_amt * 8
                )
            else:
                Display.render_text(
                    primary_text,
                    text_x_value,
                    y_value,
                    color,
                    FontPurpose.LIST,
                    render_mode,
                    crop_w=text_available_width,
                    crop_h=None
                )
        self.prev_index = self.selected

    def get_img_x_starting(self):
        if(XRenderOption.LEFT ==self.image_render_mode.x_mode):
            return self.img_offset_x
        elif(XRenderOption.CENTER ==self.image_render_mode.x_mode):
            return self.img_offset_x - self.img_width // 2
        elif(XRenderOption.RIGHT ==self.image_render_mode.x_mode):
            return self.img_offset_x - self.img_width 
        else:
            #Assume left as default?
            return self.img_offset_x

    def game_art_bounds(self):
        art_width = self.img_width
        art_height = self.img_height
        if self.options and 0 <= self.selected < len(self.options):
            image_path = self.options[self.selected].get_image_path_ideal(self.img_width, self.img_height)
            source_width, source_height = Display.get_image_dimensions(image_path)
            if source_width > 0 and source_height > 0:
                scale = min(self.img_width / source_width, self.img_height / source_height)
                art_width = int(source_width * scale)
                art_height = int(source_height * scale)

        if XRenderOption.LEFT == self.image_render_mode.x_mode:
            left = self.img_offset_x
        elif XRenderOption.RIGHT == self.image_render_mode.x_mode:
            left = self.img_offset_x - art_width
        else:
            left = self.img_offset_x - art_width // 2

        if YRenderOption.TOP == self.image_render_mode.y_mode:
            top = self.img_offset_y
        elif YRenderOption.BOTTOM == self.image_render_mode.y_mode:
            top = self.img_offset_y - art_height
        else:
            top = self.img_offset_y - art_height // 2

        return left, top, left + art_width, top + art_height

    def point_is_in_game_art_area(self, point):
        if point is None:
            return False
        x, y = point
        left, top, right, bottom = self.game_art_bounds()
        return left <= x < right and top <= y < bottom

    def point_is_over_game_art(self, point):
        if (
            point is None
            or not self.options
            or not 0 <= self.selected < len(self.options)
            or self.options[self.selected].get_image_path() is None
        ):
            return False
        return self.point_is_in_game_art_area(point)

    def tap_index_at(self, point):
        if self.point_is_over_game_art(point):
            return self.selected
        hit = self.row_at_touch_point(point)
        return hit if hit != self.selected else None

    def touch_starts_scroll(self, point):
        return self.point_is_in_game_art_area(point) or super().touch_starts_scroll(point)

    def touch_uses_dpad_swipe(self, point):
        return self.point_is_in_game_art_area(point)

    def touch_edge_scroll_bounds(self):
        if self.text_to_image_relationship == TextToImageRelationship.BELOW_IMAGE:
            row_top, line_height = self.get_row_geometry()
            return (
                self.img_offset_y + self.img_height,
                row_top + (self.current_bottom - self.current_top) * line_height
            )
        if self.text_to_image_relationship == TextToImageRelationship.ABOVE_IMAGE:
            return (
                self.base_y_offset,
                self.img_offset_y - self.img_height
            )
        return None

    def touch_swipe_direction(self, dx, dy):
        if abs(dx) >= abs(dy):
            return super().touch_swipe_direction(dx, dy)
        return ControllerInput.DPAD_DOWN if dy > 0 else ControllerInput.DPAD_UP

    def is_y_coord_in_img_box(self, y):
        img_y_min = self.img_offset_y
        img_y_max = self.img_offset_y
        
        if(YRenderOption.TOP ==self.image_render_mode.y_mode):
            img_y_min = self.img_offset_y
            img_y_max = self.img_offset_y + self.img_width
        if(YRenderOption.CENTER ==self.image_render_mode.y_mode):
            img_y_min = self.img_offset_y - self.img_width//2 
            img_y_max = self.img_offset_y + self.img_width//2
        if(YRenderOption.BOTTOM ==self.image_render_mode.y_mode):
            img_y_min = self.img_offset_y + self.img_width 
            img_y_max = self.img_offset_y + self.img_width*2

        return img_y_min <= y <= img_y_max

    def _render_image(self, visible_options):
        for visible_index, (imageTextPair) in enumerate(visible_options):
            actual_index = self.current_top + visible_index
            imagePath = imageTextPair.get_image_path_ideal(self.img_width, self.img_height) if actual_index == self.selected else imageTextPair.get_image_path()
            if(actual_index == self.selected and imagePath is not None):
                Display.render_image(imagePath, 
                                     self.img_offset_x, 
                                     self.img_offset_y,
                                     self.image_render_mode,
                                     self.img_width,
                                     self.img_height)
