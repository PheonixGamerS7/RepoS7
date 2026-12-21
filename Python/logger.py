"""Logging to the console and to a file in the Logs folder (one file per process)."""
import logging
from logging.handlers import RotatingFileHandler

from config import LOGS_DIR

_FORMAT = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")


def get_logger(name, filename=None):
    logger = logging.getLogger(name)
    if logger.handlers:                       # already configured
        return logger
    logger.setLevel(logging.INFO)
    logger.propagate = False
    console = logging.StreamHandler()
    console.setFormatter(_FORMAT)
    logger.addHandler(console)
    if filename:
        file_handler = RotatingFileHandler(LOGS_DIR / filename, maxBytes=1_000_000,
                                           backupCount=3, encoding="utf-8")
        file_handler.setFormatter(_FORMAT)
        logger.addHandler(file_handler)
    return logger
