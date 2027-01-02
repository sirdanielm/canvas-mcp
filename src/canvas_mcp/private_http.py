"""Keep signed URLs, temporary tokens and cookies out of HTTP client logs."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_QUIET_HTTP: ContextVar[bool] = ContextVar("quiet_http_request", default=False)


class _PrivateLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not _QUIET_HTTP.get()


@contextmanager
def quiet_http_logs() -> Iterator[None]:
    """Hide dependency traces for the current task while handling signed requests."""
    # Ancestor logger filters do not filter propagated child records. Include
    # actual emitters, including HTTPcore's DEBUG response-header traces.
    names = {
        "httpx",
        "httpcore",
        "httpcore.connection",
        "httpcore.http11",
        "httpcore.http2",
    }
    names.update(
        name
        for name in list(logging.Logger.manager.loggerDict)
        if name.startswith(("httpx.", "httpcore."))
    )
    loggers = [logging.getLogger(name) for name in names]
    guard = _PrivateLogFilter()
    token = _QUIET_HTTP.set(True)
    try:
        for logger in loggers:
            logger.addFilter(guard)
        yield
    finally:
        for logger in loggers:
            logger.removeFilter(guard)
        _QUIET_HTTP.reset(token)
