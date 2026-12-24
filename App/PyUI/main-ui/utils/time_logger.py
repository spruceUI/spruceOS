import time
from contextlib import contextmanager

class TimeLogger:
    @staticmethod
    @contextmanager
    def log_timing(label, logger, log_enabled=True):
        if(log_enabled):
            start = time.perf_counter()
            #logger.info(f"{label} started")
            try:
                yield
            finally:
                logger.info(f"{label} completed in {(time.perf_counter() - start) * 1000:.1f} mS")
        else:
            yield