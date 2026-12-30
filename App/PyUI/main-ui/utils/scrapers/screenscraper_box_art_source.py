"""Box art from ScreenScraper, matched by the ROM's hash. An account there is optional."""

from typing import Callable, List, Optional

from devices.device import Device
from menus.language.language import Language
from utils.logger import PyUiLogger
from utils.scrapers.box_art_source import BoxArtAccount, BoxArtAccountTexts, BoxArtRequest, BoxArtSource
from utils.scrapers.host_ping import HostPing
from utils.scrapers.image_downloader import ImageDownloader
from utils.scrapers.screenscraper import ScreenScraper, ScreenScraperError
from utils.scrapers.ss_systems import SsSystems


class ScreenScraperAccount(BoxArtAccount):
    """The user's ScreenScraper login, for its higher limits. Manual downloads use it too."""

    def __init__(self, client: ScreenScraper):
        self.client = client

    def is_signed_in(self) -> bool:
        return self.client.signed_in()

    def sign_in(self, username: str, password: str) -> Optional[str]:
        wrong_login = Language.label("screenscraperWrongLogin", "ScreenScraper did not accept that user name and password.")
        self.client.username, self.client.password = username.strip(), password
        if not self.client.signed_in():  # a blank name would be let in without an account
            return wrong_login
        try:
            self.client.account()
        except ScreenScraperError as e:
            if e.kind == ScreenScraperError.LOGIN:
                return wrong_login
            return Language.label("screenscraperCheckFailed", "Could not check the account with ScreenScraper. Try again later.")
        ScreenScraper.save_login(self.client.username, self.client.password)
        return None

    def sign_out(self) -> None:
        ScreenScraper.sign_out()

    def texts(self) -> BoxArtAccountTexts:
        user = self.client.username
        return BoxArtAccountTexts(
            sign_in=Language.label("screenscraperSignIn", "Sign in to ScreenScraper"),
            sign_out=Language.label("screenscraperSignedInAs", "ScreenScraper: {user} (sign out)").replace("{user}", user),
            username_prompt=Language.label("screenscraperUsername", "ScreenScraper user name"),
            password_prompt=Language.label("screenscraperPassword", "ScreenScraper password"),
            checking=Language.label("screenscraperChecking", "Checking your ScreenScraper account..."),
            signed_in=Language.label("screenscraperSignedInLimits", "Signed in as {user}. Box art now comes from ScreenScraper first, with your account's limits.")
            .replace("{user}", user),
            sign_out_title=Language.label("screenscraperSignOutTitle", "Sign out of ScreenScraper"),
            sign_out_prompt=[
                Language.label("screenscraperSignOutUser", "Sign out {user}?").replace("{user}", user),
                Language.label("screenscraperSignOutOrder", "Box art will come from libretro first."),
                Language.label("screenscraperSignOutLimits", "ScreenScraper will have lower limits."),
            ],
        )


class ScreenScraperBoxArtSource(BoxArtSource):
    def __init__(self):
        self.client = ScreenScraper()
        self.preferred_region = Device.get_device().get_system_config().get_preferred_region()
        self.downloader = ImageDownloader()
        self._stop_reported = False

    def preferred(self) -> bool:
        return self.client.signed_in()

    def reachable(self, notify: Callable[[str], None]) -> bool:
        # Without a ping, a device that is online but cannot get out would be let through.
        return self.client.ready() and HostPing().reaches("api.screenscraper.fr")

    def supports(self, system_name: str) -> bool:
        return system_name in SsSystems.SYSTEM_IDS and self.client.ready()

    def start(self) -> None:
        """Check the access and size the threads, or stop using ScreenScraper for this run."""
        if not self.client.has_dev_credentials():
            return
        try:
            account = self.client.start()
            PyUiLogger.get_logger().info(
                f"ScreenScraper: {self.client.username or 'no account'}, {self.client.threads} thread(s), "
                f"{account.get('requeststoday', '?')}/{account.get('maxrequestsperday', '?')} requests today")
        except ScreenScraperError as e:
            self.client.stop(e.kind)

    def take_notices(self) -> List[str]:
        reason = self.client.stopped
        # Without an account it only fills gaps: the user did not ask for it, so need not hear of it.
        if reason is None or self._stop_reported or not self.client.signed_in():
            return []
        self._stop_reported = True
        messages = {
            ScreenScraperError.LOGIN: Language.label("screenscraperLoginRejected", "ScreenScraper rejected the login. Using libretro box art."),
            ScreenScraperError.QUOTA: Language.label("screenscraperQuota", "Today's ScreenScraper limit is used up. Using libretro box art."),
            ScreenScraperError.CLOSED: Language.label("screenscraperClosed", "ScreenScraper is closed right now. Using libretro box art."),
            ScreenScraperError.NETWORK: Language.label("screenscraperUnreachable", "ScreenScraper could not be reached. Using libretro box art."),
            ScreenScraperError.CLOCK: Language.label("screenscraperClock", "ScreenScraper's certificate was rejected; check the date and time. Using libretro box art."),
        }
        return [messages.get(reason, messages[ScreenScraperError.NETWORK])]

    def download(self, request: BoxArtRequest) -> bool:
        if not request.rom_path or not self.supports(request.system_name):
            return False
        width, height = Device.get_device().get_boxart_large_resize_dimensions()
        try:
            url = self.client.box_art_url(SsSystems.SYSTEM_IDS[request.system_name], request.rom_path, request.rom_name,
                                          self.preferred_region, width, height, cancelled=request.cancelled)
        except ScreenScraperError as e:
            self.client.stop(e.kind)
            return False
        if not url:
            return False
        with self.client.slot():
            return self.downloader.download(url, request.image_path, request.cancelled, accept=self._is_image)

    def accounts(self) -> List[BoxArtAccount]:
        return [ScreenScraperAccount(self.client)] if self.client.has_dev_credentials() else []

    def _is_image(self, path: str) -> bool:
        # ScreenScraper answers "NOMEDIA" and the like with HTTP 200 instead of an image
        try:
            with open(path, "rb") as f:
                head = f.read(8)
        except OSError:
            return False
        return head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8\xff")
