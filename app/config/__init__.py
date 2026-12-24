import os
import sys

from loguru import logger

from app.config import config


def format_record(record):
    """Show log file paths relative to the project root instead of absolute."""
    root_dir = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    )
    record["file"].path = f"./{os.path.relpath(record['file'].path, root_dir)}"
    record["message"] = record["message"].replace(root_dir, ".")
    return (
        "<green>{time:%Y-%m-%d %H:%M:%S}</> | "
        + "<level>{level}</> | "
        + '"{file.path}:{line}":<blue> {function}</> '
        + "- <level>{message}</>"
        + "\n"
    )


def init_logger(level=None):
    """Send formatted logs to stdout, replacing any existing sinks."""
    logger.remove()
    logger.add(sys.stdout, level=level or config.log_level, format=format_record, colorize=True)


init_logger()
