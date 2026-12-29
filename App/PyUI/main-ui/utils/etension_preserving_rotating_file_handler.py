import logging
import os

class ExtensionPreservingRotatingFileHandler(logging.FileHandler):
    """logging.handlers.RotatingFileHandler, but pyui.log rolls over to pyui.1.log.
    Not a subclass of it: logging.handlers imports socket, pickle and queue, which slows
    PyUI's startup."""

    def __init__(self, filename, maxBytes=0, backupCount=0, encoding=None):
        super().__init__(filename, "a", encoding=encoding)
        self.maxBytes = maxBytes
        self.backupCount = backupCount

    def emit(self, record):
        try:
            if self.shouldRollover(record):
                self.doRollover()
            super().emit(record)
        except Exception:
            self.handleError(record)

    def shouldRollover(self, record):
        if self.maxBytes <= 0:
            return False
        if self.stream is None:
            self.stream = self._open()
        self.stream.seek(0, os.SEEK_END)
        return self.stream.tell() + len(self.format(record)) + 1 >= self.maxBytes

    def doRollover(self):
        if self.stream:
            self.stream.close()
            self.stream = None

        base, ext = os.path.splitext(self.baseFilename)
        # base = ".../pyui"
        # ext  = ".log"

        if self.backupCount > 0:
            # Shift older logs up
            for i in range(self.backupCount - 1, 0, -1):
                sfn = "%s.%d%s" % (base, i, ext)
                dfn = "%s.%d%s" % (base, i + 1, ext)
                if os.path.exists(sfn):
                    if os.path.exists(dfn):
                        os.remove(dfn)
                    os.rename(sfn, dfn)

            # Move current log to .1.log
            dfn = "%s.1%s" % (base, ext)
            if os.path.exists(dfn):
                os.remove(dfn)
            if os.path.exists(self.baseFilename):
                os.rename(self.baseFilename, dfn)

        if not self.delay:
            self.stream = self._open()
