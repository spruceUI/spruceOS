import subprocess


class HostPing:
    def reaches(self, host: str, count: int = 2, timeout: int = 2) -> bool:
        """Ping a host to check connectivity."""
        result = subprocess.call(
            ["ping", "-c", str(count), "-W", str(timeout), host],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return result == 0
