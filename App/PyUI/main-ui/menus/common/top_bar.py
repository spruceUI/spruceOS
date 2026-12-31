from datetime import datetime
import time
from devices.device import Device
from devices.miyoo.user_config import UserConfig
from display.font_purpose import FontPurpose
from display.recorded_draws import RecordedDraws
from display.render_mode import RenderMode
from menus.language.language import Language
from themes.theme import Theme
from utils.py_ui_config import PyUiConfig


class TopBar:
    def __init__(self):
        self.recorded = RecordedDraws(self, ("title", "top_bar_w", "top_bar_h", "tab_touch_bounds", "last_rendered_title"))
        self.title = ""
        self.volume_changed_time = 0
        self.volume = 0
        self.selected_tab = "Games"
        self.top_bar_h = 0
        self.top_bar_w = 0
        self.tab_touch_bounds = []
        self.title_scroll_amount = 0
        self.title_scroll_started = 0
        self.title_scroll_last_update = 0
        self.last_rendered_title = None
        # Width of the title as last measured, and what it was measured for
        self.title_width = 0
        self.measured_title = None
        self.measured_font = None

    def render_top_bar(self, title, hide_top_bar_icons = False) :
        self.recorded.draw(self._what_it_shows(title, hide_top_bar_icons),
                           lambda: self._work_out_top_bar(title, hide_top_bar_icons))

    def _what_it_shows(self, title, hide_top_bar_icons):
        """All it depends on but the theme's settings, which RecordedDraws looks after."""
        device = Device.get_device()
        has_wifi = device.supports_wifi() and device.is_wifi_enabled()
        shows_volume = time.time() - self.volume_changed_time < 3 and device.supports_volume()
        tabs = (self.selected_tab, Language.games(), Language.apps(), Language.settings()) if Theme.skip_main_menu() else None
        return (title, hide_top_bar_icons, tabs, device.get_battery_percent(), device.get_charge_status(),
                device.get_wifi_status() if has_wifi else None, device.get_bluetooth_status(),
                self.volume if shows_volume else None, self.get_current_time_hhmm())

    def _work_out_top_bar(self, title, hide_top_bar_icons):
        if(Theme.skip_main_menu()):
            self.render_top_bar_menu_skipped(title, hide_top_bar_icons)
        else:
            self.render_top_bar_menu_not_skipped(title, hide_top_bar_icons)

    def render_top_bar_menu_skipped(self, title, hide_top_bar_icons = False) :
        from display.display import Display
        top_bar_bg = Theme.get_title_bar_bg()
        self.top_bar_w, self.top_bar_h = Display.render_image(top_bar_bg,0,0)
        center_of_bar = self.top_bar_h //2

        x_offset = Theme.get_top_bar_initial_x_offset()
        self.tab_touch_bounds = []

        games_color = Theme.text_color_selected(FontPurpose.GRID_ONE_ROW) if "Game" == self.selected_tab else Theme.text_color(FontPurpose.GRID_ONE_ROW)
        apps_color = Theme.text_color_selected(FontPurpose.GRID_ONE_ROW) if "App" == self.selected_tab else Theme.text_color(FontPurpose.GRID_ONE_ROW)
        settings_color = Theme.text_color_selected(FontPurpose.GRID_ONE_ROW) if "Setting" == self.selected_tab else Theme.text_color(FontPurpose.GRID_ONE_ROW)
        
        text_padding = 20 * Theme._default_multiplier
        label_x = x_offset
        w, h = Display.render_text(Language.games(),x_offset, center_of_bar,  games_color, FontPurpose.GRID_ONE_ROW, RenderMode.MIDDLE_LEFT_ALIGNED)
        self.tab_touch_bounds.append(("Game", label_x, label_x + w))
        x_offset += w +text_padding
        label_x = x_offset
        w, h = Display.render_text(Language.apps(),x_offset, center_of_bar,  apps_color, FontPurpose.GRID_ONE_ROW, RenderMode.MIDDLE_LEFT_ALIGNED)
        self.tab_touch_bounds.append(("App", label_x, label_x + w))
        x_offset += w +text_padding
        label_x = x_offset
        w, h = Display.render_text(Language.settings(),x_offset, center_of_bar,  settings_color, FontPurpose.GRID_ONE_ROW, RenderMode.MIDDLE_LEFT_ALIGNED)
        self.tab_touch_bounds.append(("Setting", label_x, label_x + w))
        x_offset += w +text_padding

        battery_percent = Device.get_device().get_battery_percent()
        charging = Device.get_device().get_charge_status()
        battery_icon = Theme.get_battery_icon(charging,battery_percent)
        img_padding = 10

        #Battery Text
        x_offset = Device.get_device().screen_width() - img_padding
        if(Theme.display_battery_percent()):
            w, h = Display.render_text(str(battery_percent)+"%",x_offset, center_of_bar,  Theme.text_color(FontPurpose.BATTERY_PERCENT), FontPurpose.BATTERY_PERCENT, RenderMode.MIDDLE_RIGHT_ALIGNED)
            x_offset = x_offset - w - img_padding

        if(Theme.display_battery_icon()):
            #Battery Icon
            w, h = Display.render_image(
                battery_icon ,x_offset,center_of_bar,RenderMode.MIDDLE_RIGHT_ALIGNED)
            x_offset = x_offset - w - img_padding

        #Wifi
        if(Device.get_device().supports_wifi() and Device.get_device().is_wifi_enabled()):
            wifi_status = Device.get_device().get_wifi_status()
            wifi_icon = Theme.get_wifi_icon(wifi_status)
            w, h = Display.render_image(wifi_icon,x_offset,center_of_bar, RenderMode.MIDDLE_RIGHT_ALIGNED)
            x_offset = x_offset - w - img_padding

        #Bluetooth
        bt_icon = Theme.get_bluetooth_icon(Device.get_device().get_bluetooth_status())
        if(bt_icon is not None):
            w, h = Display.render_image(bt_icon,x_offset,center_of_bar, RenderMode.MIDDLE_RIGHT_ALIGNED)
            x_offset = x_offset - w - img_padding
 
        #Volume
        if(time.time() - self.volume_changed_time < 3 and Device.get_device().supports_volume()):
            if(Theme.display_volume_numbers()):
                w, h = Display.render_text(str(self.volume),x_offset, center_of_bar,  Theme.text_color(FontPurpose.BATTERY_PERCENT), FontPurpose.BATTERY_PERCENT, RenderMode.MIDDLE_RIGHT_ALIGNED)
                x_offset = x_offset - w  #Don't padd the number from the icon
            w, h = Display.render_image(Theme.get_volume_indicator(self.volume),x_offset,center_of_bar, RenderMode.MIDDLE_RIGHT_ALIGNED)
            x_offset = x_offset - w - img_padding


    def render_top_bar_menu_not_skipped(self, title, hide_top_bar_icons = False) :
        from display.display import Display
        self.title = title
        top_bar_bg = Theme.get_title_bar_bg()
        battery_percent = Device.get_device().get_battery_percent()
        charging = Device.get_device().get_charge_status()
        battery_icon = Theme.get_battery_icon(charging,battery_percent)
        #TODO Improve padding to not just be 10
        self.top_bar_w, self.top_bar_h = Display.render_image(top_bar_bg,0,0)

        wifi_icon = None
        if(Device.get_device().supports_wifi() and Device.get_device().is_wifi_enabled()):
            wifi_status = Device.get_device().get_wifi_status()
            wifi_icon = Theme.get_wifi_icon(wifi_status)

        bt_icon = Theme.get_bluetooth_icon(Device.get_device().get_bluetooth_status())
        
        padding = 10
        center_of_bar = self.top_bar_h //2

        #TODO Allow specifying which side which icon is on    
        x_offset = Device.get_device().screen_width() - padding*2
        # Free space for the title: left edge after the clock, right edge before the icons
        title_left_bound = padding * 2
        title_right_bound = x_offset
        if(not hide_top_bar_icons):
            if(Theme.display_battery_percent()):
                #Battery Text
                w, h = Display.render_text(str(battery_percent),x_offset, center_of_bar,  Theme.text_color(FontPurpose.BATTERY_PERCENT), FontPurpose.BATTERY_PERCENT, RenderMode.MIDDLE_RIGHT_ALIGNED)
                x_offset = x_offset - w - padding
                self.top_bar_w = max(self.top_bar_w, w)
                self.top_bar_h = max(self.top_bar_h, h)

            if(Theme.display_battery_icon()):
                #Battery Icon
                w, h = Display.render_image(
                    battery_icon ,x_offset,center_of_bar,RenderMode.MIDDLE_RIGHT_ALIGNED)
                x_offset = x_offset - w - padding
                self.top_bar_w = max(self.top_bar_w, w)
                self.top_bar_h = max(self.top_bar_h, h)

            if(wifi_icon is not None):
                #Wifi
                w, h = Display.render_image(wifi_icon,x_offset,center_of_bar, RenderMode.MIDDLE_RIGHT_ALIGNED)
                x_offset = x_offset - w - padding
                self.top_bar_w = max(self.top_bar_w, w)
                self.top_bar_h = max(self.top_bar_h, h)
            if(bt_icon is not None):
                #Bluetooth
                w, h = Display.render_image(bt_icon,x_offset,center_of_bar, RenderMode.MIDDLE_RIGHT_ALIGNED)
                x_offset = x_offset - w - padding
                self.top_bar_w = max(self.top_bar_w, w)
                self.top_bar_h = max(self.top_bar_h, h)
                #Volume
            # Models without a volume control (Mini V1-V4) declare it, as the skipped-menu bar above checks
            if(time.time() - self.volume_changed_time < 3 and Device.get_device().supports_volume()):
                if(Theme.display_volume_numbers()):
                    w, h = Display.render_text(str(self.volume),x_offset, center_of_bar,  Theme.text_color(FontPurpose.BATTERY_PERCENT), FontPurpose.BATTERY_PERCENT, RenderMode.MIDDLE_RIGHT_ALIGNED)
                    x_offset = x_offset - w - padding
                w,h = Display.render_image(Theme.get_volume_indicator(self.volume),x_offset,center_of_bar, RenderMode.MIDDLE_RIGHT_ALIGNED)
                x_offset = x_offset - w - padding
                self.top_bar_w = max(self.top_bar_w, w)
                self.top_bar_h = max(self.top_bar_h, h)

            title_right_bound = x_offset
            if(Theme.show_clock()):   
                x_offset = Theme.get_top_bar_initial_x_offset()
                w, h = Display.render_text(str(self.get_current_time_hhmm()),x_offset, center_of_bar,  Theme.text_color(FontPurpose.BATTERY_PERCENT), FontPurpose.BATTERY_PERCENT, RenderMode.MIDDLE_LEFT_ALIGNED)
                x_offset += w +padding
                title_left_bound = x_offset
                self.top_bar_w = max(self.top_bar_w, w)
                self.top_bar_h = max(self.top_bar_h, h)

        if(Theme.show_top_bar_text()):
            screen_width = Device.get_device().screen_width()
            center_x = screen_width // 2
            title_max_width = max(1, 2 * min(center_x - title_left_bound, title_right_bound - center_x))
            # Measuring text is an SDL call: only redo it when the title, or the font it is
            # measured with (a new font object whenever the fonts are reloaded), changes
            font = Display.fonts[FontPurpose.TOP_BAR_TEXT]
            if title != self.measured_title or font is not self.measured_font:
                self.measured_title = title
                self.measured_font = font
                self.title_width, _ = Display.get_text_dimensions(FontPurpose.TOP_BAR_TEXT, title)
            if title != self.last_rendered_title:
                self.last_rendered_title = title
                self.title_scroll_amount = 0
                self.title_scroll_started = time.perf_counter()
                self.title_scroll_last_update = self.title_scroll_started

            if self.title_width > title_max_width:
                now = time.perf_counter()
                if now - self.title_scroll_started >= 1.0 and now - self.title_scroll_last_update >= 0.066:
                    self.title_scroll_amount += 1
                    self.title_scroll_last_update = now

                w, h = Display.render_scrolling_text(
                    title, center_x, center_of_bar,
                    Theme.text_color(FontPurpose.TOP_BAR_TEXT),
                    FontPurpose.TOP_BAR_TEXT,
                    RenderMode.MIDDLE_CENTER_ALIGNED,
                    viewport_width=title_max_width,
                    scroll_offset=self.title_scroll_amount * 8
                )
            else:
                w, h = Display.render_text(title,
                                    int(screen_width/2),
                                    center_of_bar,
                                    Theme.text_color(FontPurpose.TOP_BAR_TEXT),
                                    FontPurpose.TOP_BAR_TEXT,
                                    RenderMode.MIDDLE_CENTER_ALIGNED)
            self.top_bar_w = max(self.top_bar_w, w)
            self.top_bar_h = max(self.top_bar_h, h)
        
    #TODO make this part of a user config class w/ options for 12 or 24 hour    
    @staticmethod
    def get_current_time_hhmm():
        local_time = datetime.fromtimestamp(time.time())  # Uses system clock & local TZ
        if(UserConfig.use_24_hour_clock()):
            return local_time.strftime("%H:%M")
        elif(UserConfig.show_am_pm()):
            return local_time.strftime("%I:%M %p") 
        else:
            return local_time.strftime("%I:%M") 

    def get_top_bar_height(self):
        return self.top_bar_h

    def touch_tab_at(self, point):
        if point is None or not 0 <= point[1] < self.top_bar_h:
            return None
        x = point[0]
        for tab, left, right in self.tab_touch_bounds:
            if left <= x < right:
                return tab
        return None
    
    def get_current_title(self):
        return self.title
    
    def volume_changed(self, volume):
        #volume icon is for every 5 volume
        self.volume = volume // 5
        self.volume_changed_time = time.time()

    def set_selected_tab(self, tab):
        self.selected_tab = tab