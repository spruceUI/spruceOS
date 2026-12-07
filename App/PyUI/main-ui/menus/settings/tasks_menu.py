
from controller.controller_inputs import ControllerInput
from devices.device import Device
from games.utils.box_art_resizer import BoxArtResizer
from menus.language.language import Language
from menus.settings import settings_menu
from option_select_ui import OptionSelectUI
from utils.scrapers.box_art_scraper import BoxArtScraper
from utils.cheat_downloader import CheatDownloader
from utils.py_ui_config import PyUiConfig
from views.grid_or_list_entry import GridOrListEntry
from views.view_type import ViewType


class TasksMenu(settings_menu.SettingsMenu):
    def __init__(self):
        super().__init__()

    def resize_boxart(self, input):
        if (ControllerInput.A == input):
            BoxArtResizer.patch_boxart()
            
    def scrape_box_art(self,input):
        if(ControllerInput.A == input):
            BoxArtScraper().scrape_boxart()

    def download_cheats(self, input):
        if(ControllerInput.A == input):
            CheatDownloader().run()



    def build_options_list(self):
        option_list = []

        option_list.append(
                GridOrListEntry(
                        primary_text=Language.download_boxart(),
                        image_path=None,
                        image_path_selected=None,
                        description=Language.label("downloadBoxartDesc", "Scan entire library for missing boxart"),
                        icon=None,
                        value=self.scrape_box_art
                )
         )    

        option_list.append(
                GridOrListEntry(
                        primary_text=Language.label("downloadCheats", "Download cheats"),
                        image_path=None,
                        image_path_selected=None,
                        description=Language.label("downloadCheatsDesc", "Find RetroArch cheat files for your games"),
                        icon=None,
                        value=self.download_cheats
                )
         )

        if(Device.get_device().supports_image_resizing()):
            option_list.append(
                GridOrListEntry(
                    primary_text=Language.optimize_boxart(),
                    value_text=None,
                    image_path=None,
                    image_path_selected=None,
                    description=Language.label("optimizeBoxartDesc", "Resize boxart and convert to QOI for faster loading"),
                    icon=None,
                    value=self.resize_boxart
                )
            )  
                    
        if(PyUiConfig.cfw_tasks_json() is not None):
            option_list.extend(self.get_cfw_tasks())

            

        return option_list

    def get_cfw_tasks(self):
        return OptionSelectUI.get_top_level_options_from_json(PyUiConfig.cfw_tasks_json(),ViewType.ICON_AND_DESC, execute_immediately=True)