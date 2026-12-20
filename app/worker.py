"""Run the worker until shutdown is requested."""

import logging
import signal
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Event

_logger = logging.getLogger(__name__)


# =============================================================================
# MARK: Worker lifecycle
# =============================================================================


@contextmanager
def shutdown_event() -> Iterator[Event]:
    """Signal cooperative shutdown on SIGINT or SIGTERM."""
    stop = Event()
    handlers = {signum: signal.getsignal(signum) for signum in (signal.SIGINT, signal.SIGTERM)}

    try:
        # Request a cooperative stop so active work can finish and release its resources.
        for signum in handlers:
            signal.signal(signum, lambda _, __: stop.set())
        _logger.info("Worker started.")
        yield stop

    finally:  # Cleanup.
        for signum, handler in handlers.items():
            signal.signal(signum, handler)

        print()  # Cleaner terminal output.
        _logger.info("Worker stopped.")
