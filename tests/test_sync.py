"""Watchlist decisions as observed by Scryer across polls and restarts."""

from pathlib import Path
from threading import Event
from typing import Literal

import pytest
from pydantic import AnyHttpUrl, SecretStr

from app.scryer.client import ScryerClient, ScryerError
from app.settings import Settings
from app.state import StateStore
from app.sync import sync_watchlists
from app.watchlist import WatchlistItem, WatchlistSnapshot

# =============================================================================
# MARK: Membership and manual choices
# =============================================================================


def test_adoption_removal_and_readdition_only_toggle_the_title(library):
    library.poll(plex=True)
    library.poll(plex=False)
    library.poll(plex=True)

    assert not library.additions
    assert library.changes == [
        {"titleId": "show", "monitored": True},
        {"titleId": "show", "monitored": False},
        {"titleId": "show", "monitored": True},
    ]


def test_moving_between_watchlists_never_interrupts_monitoring(library):
    library.poll(plex=True, trakt=False)
    library.poll(plex=False, trakt=True)
    library.poll(plex=True, trakt=True)
    library.poll(plex=True, trakt=False)

    assert library.changes == [{"titleId": "show", "monitored": True}]


def test_failed_source_is_not_an_empty_watchlist(library):
    library.poll(plex=False, trakt=True)
    library.poll(plex=False, trakt=None)
    assert library.title["monitored"] is True

    library.poll(plex=False, trakt=False)
    assert library.title["monitored"] is False


def test_wait_for_both_sources_before_first_change(library):
    library.poll(plex=True, trakt=None)
    assert not library.changes

    library.poll(plex=True, trakt=False)
    assert library.title["monitored"] is True


def test_unchanged_watchlist_repairs_manual_title_flag(library):
    library.poll(plex=True)
    library.title["monitored"] = False
    library.poll(plex=True)
    assert library.title["monitored"] is True


def test_offline_removal_and_late_remote_write_both_converge(library):
    library.title["monitored"] = True
    library.poll(plex=True)
    library.restart()
    library.poll(plex=False)
    assert library.title["monitored"] is False

    library.title["monitored"] = True
    library.poll(plex=False)
    assert library.title["monitored"] is False


def test_removal_leaves_an_unrelated_title_with_the_same_name_alone(library):
    library.poll(plex=True)
    library.title["externalIds"] = [{"source": "tmdb", "value": "999"}]
    library.poll(plex=False)
    assert library.title["monitored"] is True


def test_two_exact_matches_block_both_adoption_and_creation(library):
    library.other_titles.append(dict(library.title, id="duplicate"))
    library.poll(plex=True)
    assert not library.changes
    assert not library.additions


def test_same_name_with_different_provider_id_does_not_prevent_creation(library):
    library.visible = False
    library.other_titles.append(
        dict(library.title, id="remake", externalIds=[{"source": "tmdb", "value": "999"}])
    )
    library.poll(plex=True)
    assert len(library.additions) == 1
    assert library.additions[0]["tmdbId"] == 42
    assert not library.changes


# =============================================================================
# MARK: Acquisition and recovery
# =============================================================================


@pytest.mark.parametrize(
    ("kind", "options"),
    [
        ("show", {"monitorType": "ADVANCED", "monitorSelection": {"seasonNumbers": [1]}}),
        ("movie", {"monitorType": "MONITORED"}),
    ],
)
def test_new_title_has_its_monitoring_scope_at_creation(library, kind, options):
    library.visible = False
    library.kind = kind
    library.poll(plex=True, trakt=True)

    assert len(library.additions) == 1
    assert library.additions[0]["monitored"] is True
    assert library.additions[0]["options"] == options
    assert not library.changes


def test_retry_adopts_a_late_creation_without_resetting_manual_choices(library):
    library.visible = False
    library.timeout = True
    library.poll(plex=True)
    library.restart()
    library.visible = True
    library.poll(plex=True)
    assert len(library.additions) == 1
    assert library.changes == [{"titleId": "show", "monitored": True}]


def test_unconfirmed_creation_is_not_repeated_from_stale_membership(library):
    library.visible = False
    library.timeout = True
    library.poll(plex=True)
    library.restart()
    library.poll(plex=None, trakt=False)
    assert len(library.additions) == 1

    # The first request finally appears after the user removed the show.
    library.visible = True
    library.title["monitored"] = True
    library.poll(plex=False)
    assert library.title["monitored"] is False
    assert len(library.additions) == 1


# =============================================================================
# MARK: Local watchlists and simulated Scryer
# =============================================================================


@pytest.fixture
def library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Keep all service writes local and use a private state file per scenario."""
    monkeypatch.chdir(tmp_path)
    library = _Library(tmp_path)
    monkeypatch.setattr(ScryerClient, "query", library.query)
    return library


class _Library:
    def __init__(self, directory: Path):
        self.settings = Settings(
            scryer_url=AnyHttpUrl("https://scryer.invalid"),
            scryer_api_key=SecretStr("local"),
            trakt_client_id=SecretStr("local"),
            config_dir=directory,
        )
        self.restart()
        self.visible = True
        self.timeout = False
        self.kind: Literal["movie", "show"] = "show"
        self.other_titles = []
        self.additions = []
        self.changes = []
        self.title = {
            "id": "show",
            "libraryId": "home",
            "name": "Crossroads",
            "facet": "SERIES",
            "externalIds": [{"source": "tmdb", "value": "42"}],
            "monitored": False,
            "monitorType": "ADVANCED",
            "metadataFetchedAt": None,
            "collections": [
                {
                    "id": "s1",
                    "collectionType": "SEASON",
                    "collectionIndex": "1",
                    "monitored": True,
                    "episodes": [
                        {
                            "id": "pilot",
                            "seasonNumber": "1",
                            "episodeNumber": "1",
                            "monitored": False,
                        }
                    ],
                },
                {
                    "id": "specials",
                    "collectionType": "SPECIALS",
                    "collectionIndex": "0",
                    "monitored": False,
                    "episodes": [],
                },
            ],
        }

    def restart(self):
        """Reopen only the state that survived the last poll."""
        self.store = StateStore(self.settings.config_dir / "state.json")

    def poll(self, *, plex: bool | None, trakt: bool | None = False):
        """True means listed, False means absent, and None means the read failed."""
        snapshots = []
        for source, present in (("plex", plex), ("trakt", trakt)):
            if present is None:
                continue
            item = WatchlistItem(
                id=f"{source}-entry",
                type=self.kind,
                title="Crossroads",
                external_ids={"tmdb": "42"},
            )
            snapshots.append(
                WatchlistSnapshot(source=source, items={item.id: item} if present else {})
            )
        sync_watchlists(self.settings, Event(), self.store, snapshots)

    def query(self, query, variables, model):
        """Serve catalog data and record every permitted mutation."""
        if "titles(" in query:
            items = self.other_titles + ([self.title] if self.visible else [])
            return model.model_validate({"titles": {"items": items, "hasMore": False}})
        if "setTitleMonitored" in query:
            change = variables["input"]
            self.changes.append(change)
            assert change["titleId"] == self.title["id"]
            self.title["monitored"] = change["monitored"]
            return model.model_validate({"result": self.title})
        if "mediaRequests" in query:
            return model.model_validate({"mediaRequests": []})
        if "searchMetadataMulti" in query:
            matches = {"movies": [], "series": [], "anime": []}
            matches["movies" if self.kind == "movie" else "series"] = [dict(self.title, year=2020)]
            return model.model_validate({"searchMetadataMulti": matches})
        if "libraries(" in query:
            facet = "MOVIE" if self.kind == "movie" else "SERIES"
            return model.model_validate(
                {"libraries": [{"id": "home", "name": "Home", "facet": facet, "isDefault": True}]}
            )
        if "addTitle(" in query:
            addition = variables["input"]
            self.additions.append(addition)
            if self.timeout:
                raise ScryerError("Creation timed out")
            self.visible = True
            self.title.update(addition)
            return model.model_validate(
                {
                    "addTitle": {
                        "title": self.title,
                        "metadataHydrationState": "READY",
                        "reusedExistingTitle": False,
                    }
                }
            )
        pytest.fail(f"Unexpected Scryer operation: {query}")
