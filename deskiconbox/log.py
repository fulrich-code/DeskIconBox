"""File logging to %APPDATA%\\DeskIconBox\\deskiconbox.log (used for troubleshooting)."""
import logging
import sys
import traceback
from logging.handlers import RotatingFileHandler

from . import config

log = logging.getLogger("deskiconbox")
_configured = False


def log_path():
    return config.config_path().parent / "deskiconbox.log"


def setup():
    global _configured
    if _configured:
        return log
    _configured = True
    log.setLevel(logging.DEBUG)
    try:
        h = RotatingFileHandler(log_path(), maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(h)
    except OSError:
        pass
    if sys.stderr is not None:
        log.addHandler(logging.StreamHandler(sys.stderr))

    def hook(t, v, tb):
        # pythonw has no console - otherwise errors would disappear without a trace
        log.error("Unhandled error:\n%s", "".join(traceback.format_exception(t, v, tb)))
    sys.excepthook = hook
    return log
