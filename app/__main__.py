"""Initialize the application and report its exit status."""

import logging

from pydantic import ValidationError

from app.settings import load_settings
from app.sync import sync
from app.worker import shutdown_event

_logger = logging.getLogger(__package__)


# =============================================================================
# MARK: Application entrypoint
# =============================================================================


def main() -> int:
    """Initialize and run the sync worker, returning a process exit status."""
    try:  # Load and validate settings.
        settings = load_settings(_logger)
    except ValidationError, OSError:
        return 1

    try:  # Run the main worker.
        with shutdown_event() as stop:
            sync(settings, stop)

    # Report fatal errors without exposing request URLs, tokens, or response bodies.
    except Exception as error:
        _logger.error("Worker failed (%s).", type(error).__name__)
        return 1

    # Cover Ctrl+C outside the worker's signal-handling window.
    except KeyboardInterrupt:
        _logger.info("Stopped.")
        return 130

    return 0  # Controlled shutdown without error.


if __name__ == "__main__":
    raise SystemExit(main())
