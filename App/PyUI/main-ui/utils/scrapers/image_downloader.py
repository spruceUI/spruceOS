import os
from typing import Callable, Optional

from utils.cached_exists import CachedExists
from utils.logger import PyUiLogger


class ImageDownloader:
    def download(self, url: str, dest_path: str, cancelled: Callable[[], bool] = lambda: False,
                 accept: Optional[Callable[[str], bool]] = None) -> bool:
        """Download to a temporary file and move it over dest_path only on success, so a failed
        or rejected download leaves any existing art in place."""
        CachedExists.clear()
        tmp_path = dest_path + ".part"
        try:
            import urllib.request

            with urllib.request.urlopen(url, timeout=15) as response:
                with open(tmp_path, "wb") as output:
                    while True:
                        if cancelled():
                            return False

                        chunk = response.read(8192)

                        if not chunk:
                            break

                        output.write(chunk)

            if cancelled() or (accept is not None and not accept(tmp_path)):
                return False
            os.replace(tmp_path, dest_path)
            return True

        except Exception as e:
            PyUiLogger.get_logger().error(e)
            return False

        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
