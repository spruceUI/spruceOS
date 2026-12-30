"""The interface every box art provider implements, and all that the rest of PyUI knows of one."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, List, Optional


@dataclass
class BoxArtRequest:
    """One game that needs art."""
    system_name: str
    rom_name: str              # without its extensions
    image_path: str            # where the art is saved
    rom_path: Optional[str] = None  # None when only the name is known
    cancelled: Callable[[], bool] = lambda: False


@dataclass
class BoxArtAccountTexts:
    """What the menu shows for an account, already translated."""
    sign_in: str
    sign_out: str
    username_prompt: str
    password_prompt: str
    checking: str
    signed_in: str
    sign_out_title: str
    sign_out_prompt: List[str]  # one entry per line; the prompt does not wrap


class BoxArtAccount(ABC):
    """The user's login with a source that has one."""

    @abstractmethod
    def is_signed_in(self) -> bool:
        ...

    @abstractmethod
    def sign_in(self, username: str, password: str) -> Optional[str]:
        """Check the login and save it. None when it worked, else the message to show."""

    @abstractmethod
    def sign_out(self) -> None:
        ...

    @abstractmethod
    def texts(self) -> BoxArtAccountTexts:
        """The texts for the user signed in now."""


class BoxArtSource(ABC):
    """Somewhere box art comes from. Its methods are called from several threads during a run.

    A new source implements this and is added to BoxArtSources.ORDER; nothing else changes.
    """

    @abstractmethod
    def reachable(self, notify: Callable[[str], None]) -> bool:
        """Can it be used now? notify shows the user a message."""

    @abstractmethod
    def supports(self, system_name: str) -> bool:
        """Might it have art for this system's games?"""

    @abstractmethod
    def download(self, request: BoxArtRequest) -> bool:
        """Find and save the game's art. False when it has none, leaving any old art in place."""

    # What only some sources have:

    def preferred(self) -> bool:
        """Has the user chosen this source, such as by signing in? It then goes before the others."""
        return False

    def start(self) -> None:
        """Called before a run over many games."""

    def take_notices(self) -> List[str]:
        """Messages the user has not been shown yet, such as why it stopped. Each is given once."""
        return []

    def image_names(self, system_name: str) -> Optional[List[str]]:
        """All the art there is for a system, to pick from; None when it cannot list it."""
        return None

    def download_named(self, system_name: str, image_name: str, image_path: str) -> bool:
        """Save one of image_names()."""
        return False

    def accounts(self) -> List[BoxArtAccount]:
        """The accounts the user can sign in to."""
        return []
