from devices.device import Device
from display.display import Display
from display.on_screen_keyboard import OnScreenKeyboard
from menus.language.language import Language
from menus.settings.list_of_options_selection_menu import ListOfOptionsSelectionMenu
from utils.scrapers.box_art_scraper import BoxArtScraper
from utils.scrapers.box_art_source import BoxArtAccount
from utils.scrapers.box_art_sources import BoxArtSources
from utils.user_prompt import UserPrompt


class BoxArtScraperMenu:
    """The Boxart Scraper app: download missing box art, and sign in to the sources with accounts."""

    def run(self):
        while True:
            options = [(Language.label("downloadMissingBoxart", "Download missing box art"), self.download)]
            # Made again each time round, so that it knows who has just signed in or out.
            for account in BoxArtSources().create().accounts():
                if account.is_signed_in():
                    options.append((account.texts().sign_out, lambda account=account: self.sign_out(account)))
                else:
                    options.append((account.texts().sign_in, lambda account=account: self.sign_in(account)))

            choice = ListOfOptionsSelectionMenu().get_selected_option_index(
                [label for label, _ in options], Language.label("boxartScraperTitle", "Boxart Scraper"))
            if choice is None:
                return
            options[choice][1]()

    def download(self):
        BoxArtScraper().scrape_boxart()

    def sign_in(self, account: BoxArtAccount):
        if not Device.get_device().is_wifi_enabled():
            Display.display_message(Language.label("wifiMustBeConnected", "Wifi must be connected"), 2000)
            return
        username = OnScreenKeyboard().get_input(account.texts().username_prompt)
        if not username:
            return
        password = OnScreenKeyboard().get_input(account.texts().password_prompt)
        if not password:
            return

        Display.display_message(account.texts().checking)
        error = account.sign_in(username, password)
        Display.display_message(error or account.texts().signed_in, 3000)

    def sign_out(self, account: BoxArtAccount):
        if UserPrompt.prompt_yes_no(account.texts().sign_out_title, account.texts().sign_out_prompt):
            account.sign_out()
