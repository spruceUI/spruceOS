import os

from apps.miyoo.miyoo_app_config import MiyooAppConfig

class MiyooAppFinder:

    def __init__(self, app_dir):
        """app_dir: the folder of app folders, from the Device."""
        self.app_dir = app_dir
        self._configs = {}  # config path -> (its file's state when it was read, MiyooAppConfig)

    def get_apps(self):
        """Every app with a config. A config is read again only when its file has changed: apps
        and scripts rewrite their own."""
        configs = {}
        if os.path.isdir(self.app_dir):
            for entry in os.listdir(self.app_dir):
                config_path = os.path.join(self.app_dir, entry, "config.json")
                try:
                    state = self._file_state(config_path)
                    known = self._configs.get(config_path)
                    if known is None or known[0] != state:
                        known = (state, MiyooAppConfig(config_path))
                    configs[config_path] = known
                except Exception:
                    # Not an app, or a config that cannot be read
                    continue
        self._configs = configs
        return [config for _, config in configs.values()]

    def _file_state(self, path):
        # The card keeps the modified time to 2 seconds only, hence the others
        stat = os.stat(path)
        return stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino
