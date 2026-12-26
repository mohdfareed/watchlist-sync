"""Run the worker until shutdown is requested."""

import logging
import signal
from collections.abc import Generator
from contextlib import contextmanager
from threading import Event

_logger = logging.getLogger(__name__)


# =============================================================================
# MARK: Worker lifecycle
# =============================================================================


@contextmanager
def shutdown_event() -> Generator[Event]:
    """Yield a stop event for SIGINT and SIGTERM and restore the handlers on exit."""
    stop = Event()
    handlers = {signum: signal.getsignal(signum) for signum in (signal.SIGINT, signal.SIGTERM)}

    try:
        # Let the current Scryer request finish before closing the session.
        for signum in handlers:
            signal.signal(signum, lambda _, __: stop.set())
        _logger.info("Worker started.")
        yield stop

    finally:  # Cleanup.
        for signum, handler in handlers.items():
            signal.signal(signum, handler)

        print()  # Cleaner terminal output.
        _logger.info("Worker stopped.")
