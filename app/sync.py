"""Trigger Scryer's native syncs on independent schedules."""

import logging
from threading import Event
from time import monotonic

from pydantic import AliasPath, BaseModel, Field, ValidationError
from requests import RequestException, Session

from app.settings import Settings

_logger = logging.getLogger(__name__)
_HISTORY_INTERVAL_SEC = 15 * 60
_STARTUP_RETRY_SEC = 15

# =============================================================================
# MARK: Sync schedule
# =============================================================================


def sync(settings: Settings, stop: Event) -> None:
    """Request personal list and watch-history syncs on independent schedules."""
    _logger.info(
        "Sync intervals: personal lists %g seconds, watch history %d seconds.",
        settings.sync_interval_sec,
        _HISTORY_INTERVAL_SEC,
    )
    url = f"{str(settings.scryer_url).rstrip('/')}/graphql"
    with Session() as session:
        session.trust_env = False
        session.headers["Authorization"] = f"Bearer {settings.scryer_api_key.get_secret_value()}"

        # Docker may restart both containers before Scryer's GraphQL API is ready.
        startup = True
        next_lists = next_history = monotonic()
        while not stop.is_set():
            if monotonic() >= next_lists:
                result = _post(
                    session,
                    url,
                    "Personal list sync",
                    "mutation SyncAllLists { syncAllLists(scope: PERSONAL) { subscriptionIds } }",
                    _ListSync,
                )

                if result is not None:
                    _logger.debug(
                        "Queued %d personal list subscriptions.", len(result.subscription_ids)
                    )
                    if not result.subscription_ids:
                        _logger.warning(
                            "No enabled personal lists. Check the API key owner's Lists."
                        )

                delay = settings.sync_interval_sec
                if startup and result is None:
                    delay = min(delay, _STARTUP_RETRY_SEC)
                next_lists = monotonic() + delay

            if not stop.is_set() and monotonic() >= next_history:
                history = _post(
                    session,
                    url,
                    "Watch-history sync",
                    "mutation TriggerJob { triggerJob(jobKey: MEDIA_SERVER_SIGNAL_SYNC) { id } }",
                    _HistorySync,
                )
                if history is not None:
                    _logger.debug("Requested media server signal sync, job %s.", history.job_id)

                delay = _HISTORY_INTERVAL_SEC
                if startup and history is None:
                    delay = _STARTUP_RETRY_SEC
                next_history = monotonic() + delay

            startup = False
            stop.wait(max(0, min(next_lists, next_history) - monotonic()))


# =============================================================================
# MARK: GraphQL acknowledgements
# =============================================================================


class _ListSync(BaseModel):
    subscription_ids: list[str] = Field(
        validation_alias=AliasPath("syncAllLists", "subscriptionIds")
    )


class _HistorySync(BaseModel):
    job_id: str = Field(validation_alias=AliasPath("triggerJob", "id"))


def _post[T: BaseModel](
    session: Session, url: str, name: str, query: str, model: type[T]
) -> T | None:
    # Keep credentials on the configured host and remote response bodies out of logs.
    try:
        response = session.post(url, json={"query": query}, timeout=(10, 30), allow_redirects=False)
        status = response.status_code
        _logger.debug("%s HTTP %d (%.2fs).", name, status, response.elapsed.total_seconds())
        if not 200 <= status < 300:
            hint = (
                "check SCRYER_API_KEY and permissions"
                if status in {401, 403}
                else "check Scryer logs"
            )
            _logger.error("%s failed (HTTP %d), %s.", name, status, hint)
            return None
        payload = response.json()
    except ValueError:
        _logger.error("%s returned invalid JSON. Check SCRYER_URL.", name)
        return None
    except RequestException as error:
        _logger.error("%s failed (%s). Check connectivity.", name, type(error).__name__)
        return None

    if not isinstance(payload, dict) or payload.get("errors"):
        _logger.error("%s failed. Check Scryer permissions and service logs.", name)
        return None
    try:
        return model.model_validate(payload.get("data"))
    except ValidationError as error:
        _logger.error("%s response did not match the expected Scryer schema.", name)
        for issue in error.errors(include_input=False, include_context=False, include_url=False):
            _logger.debug("%s schema mismatch at %s (%s).", name, issue["loc"], issue["type"])
        return None
