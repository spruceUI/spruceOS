import os
import time


class Prestart:
    """Lets the CFW start PyUI early in the boot: it imports its modules, then waits here until the
    launcher hands it the environment of the real launch. See docs/prestart_readme.txt."""

    ENV_VAR = "PYUI_PRESTART_ENV"  # the file the environment arrives in; unset on a normal launch
    POLL_S = 0.005

    def __init__(self, pipe_fd=8):
        self.pipe_fd = pipe_fd  # the launcher reads this pipe: "started", then its end when PyUI exits

    def wait(self, meanwhile):
        """Returns at once on a normal launch; else calls meanwhile, then waits."""
        env_path = os.environ.get(self.ENV_VAR)
        if not env_path:
            return
        # Children must not keep the pipe open: the launcher would wait for them too.
        os.set_inheritable(self.pipe_fd, False)
        meanwhile()
        while not os.path.exists(env_path):
            time.sleep(self.POLL_S)
        with open(env_path, "rb") as f:
            self._replace_environment(f.read())
        os.write(self.pipe_fd, b"started\n")

    def _replace_environment(self, data):
        entries = (os.fsdecode(entry) for entry in data.split(b"\0") if b"=" in entry)
        environment = dict(entry.split("=", 1) for entry in entries)
        environment.pop(self.ENV_VAR, None)
        for name in set(os.environ) - set(environment):
            del os.environ[name]
        os.environ.update(environment)
