"""Engine log routing to the host, console and local files."""
from contextlib import ExitStack
import logging
from logging.handlers import QueueHandler, QueueListener, TimedRotatingFileHandler
import os
from pathlib import Path
from queue import SimpleQueue
import sys
from threading import RLock
import traceback


_log = logging.getLogger("gpcore")
_format = logging.Formatter("%(asctime)s %(levelname)s %(threadName)s %(message)s")
_lock = RLock()
_resources = ExitStack()


class Logger:
    def __init__(self, name):
        self.name = name.rsplit(".", 1)[-1]
        self.logger = _log

    def _write(self, level, message, **kwargs):
        self.logger.log(level, "%s:%s", self.name, message, **kwargs)

    def debug(self, message):
        self._write(logging.DEBUG, message)

    def info(self, message):
        self._write(logging.INFO, message)

    def warning(self, message):
        self._write(logging.WARNING, message)

    def error(self, message, exception=None):
        self._write(logging.ERROR, message, exc_info=exception)

    def exception(self, message, *args, **kwargs):
        self.logger.exception(message, *args, **kwargs)

    def critical(self, message):
        self._write(logging.CRITICAL, message)

    @staticmethod
    def call_stack():
        return "".join(traceback.format_stack()[:-1])

    @staticmethod
    def exception_to_str(exception):
        return "".join(traceback.format_exception(exception)) if exception is not None else ""

    @classmethod
    def get_logger(cls, name):
        return cls(name)


class _HostLog(logging.Handler):
    def emit(self, record):
        from gpcore.core.events import communicate
        communicate.log.emit(record.levelno, self.format(record))


def _attach(handler, resources):
    handler.setFormatter(_format)
    _log.addHandler(handler)
    resources.callback(handler.close)
    resources.callback(_log.removeHandler, handler)


def _file_sink(path, level, resources):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = TimedRotatingFileHandler(path, when="midnight", backupCount=7, encoding="utf-8", delay=True)
    handler.setLevel(level)
    handler.setFormatter(_format)
    resources.callback(handler.close)
    return handler


def close_logger():
    with _lock:
        _resources.close()
        _log.propagate = True


def config_logger(config=None, name="GardenPilot"):
    global _resources
    options = config or {"debug": True}
    with _lock, ExitStack() as resources:
        close_logger()
        _log.setLevel(logging.DEBUG if options.get("debug") else logging.INFO)
        _attach(_HostLog(), resources)
        if not options.get("disable_console_log") and not any(
                flag == "--parent_pid" or flag.startswith("--parent_pid=") for flag in sys.argv[1:]):
            _attach(logging.StreamHandler(sys.stdout), resources)
        skip_files = (options.get("disable_file_log") or os.environ.get("GARDENPILOT_DISABLE_FILE_LOG") == "1"
                      or "pytest" in sys.modules)
        if not skip_files:
            path = Path(options.get("log_file") or f"logs/{name}.log")
            files = [_file_sink(path, logging.DEBUG, resources)]
            errors = options.get("error_log_file")
            if errors and Path(errors).absolute() != path.absolute():
                files.append(_file_sink(errors, logging.ERROR, resources))
            messages = SimpleQueue()
            listener = QueueListener(messages, *files, respect_handler_level=True)
            listener.start()
            resources.callback(listener.stop)
            sender = QueueHandler(messages)
            _log.addHandler(sender)
            resources.callback(sender.close)
            resources.callback(_log.removeHandler, sender)
        _log.propagate = False
        _resources = resources.pop_all()
