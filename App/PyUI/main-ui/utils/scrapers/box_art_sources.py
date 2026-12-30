"""Which box art sources PyUI uses, and in what order. The only module that names them."""

from typing import Callable, List, Optional

from utils.scrapers.box_art_source import BoxArtAccount, BoxArtRequest, BoxArtSource
from utils.scrapers.libretro_box_art_source import LibretroBoxArtSource
from utils.scrapers.screenscraper_box_art_source import ScreenScraperBoxArtSource


class FallbackBoxArtSource(BoxArtSource):
    """Several sources used as one: each game's art comes from the first that has it."""

    def __init__(self, sources: List[BoxArtSource]):
        self.sources = sources

    def reachable(self, notify: Callable[[str], None]) -> bool:
        # A source that is down is only worth a message when no other can take its place.
        messages = []
        if any(source.reachable(messages.append) for source in self.sources):
            return True
        for message in messages:
            notify(message)
        return False

    def supports(self, system_name: str) -> bool:
        return any(source.supports(system_name) for source in self.sources)

    def start(self) -> None:
        for source in self.sources:
            source.start()

    def take_notices(self) -> List[str]:
        return [notice for source in self.sources for notice in source.take_notices()]

    def download(self, request: BoxArtRequest) -> bool:
        for source in self.sources:
            if request.cancelled():
                return False
            if source.supports(request.system_name) and source.download(request):
                return True
        return False

    def image_names(self, system_name: str) -> Optional[List[str]]:
        for source in self.sources:
            names = source.image_names(system_name)
            if names is not None:
                return names
        return None

    def download_named(self, system_name: str, image_name: str, image_path: str) -> bool:
        # A name means something only to the source that listed it.
        for source in self.sources:
            if source.image_names(system_name) is not None:
                return source.download_named(system_name, image_name, image_path)
        return False

    def accounts(self) -> List[BoxArtAccount]:
        return [account for source in self.sources for account in source.accounts()]


class BoxArtSources:
    # Tried in this order, after any the user prefers. Add, remove or reorder sources here.
    ORDER = (LibretroBoxArtSource, ScreenScraperBoxArtSource)

    def create(self) -> BoxArtSource:
        sources = [source() for source in self.ORDER]
        return FallbackBoxArtSource(sorted(sources, key=lambda source: not source.preferred()))
