# watchlist-sync

Trigger two Scryer GraphQL operations at startup and on independent timers.

| Operation                                      | Scope                              | Default interval |
| ---------------------------------------------- | ---------------------------------- | ---------------- |
| `syncAllLists(scope: PERSONAL)`                | Key owner's enabled personal lists | 60 s             |
| `triggerJob(jobKey: MEDIA_SERVER_SIGNAL_SYNC)` | Enabled servers                    | 15 min           |

Scryer queues the requests. Check **Lists** for watchlist results and
**System → Jobs** for watch-history results.

## Scryer setup

Use Scryer 0.23.2 or later. Configure these under the API key owner's account.

1. **Settings → Plugins**. Install the Plex and Trakt list providers you use.
2. **Lists**. Link each account and follow its personal watchlist. Enable only
   the personal lists you want refreshed. Select **Add** and route movies
   to `MONITORED` and shows to `PILOT`.
3. **On leave**. Use `UNMONITOR` for Plex. For Trakt, use `KEEP` if you track
   plays there. Trakt drops a show after one watched episode. With `KEEP`,
   manual removals also leave monitoring unchanged.
4. **Integrations → Media Servers**. Set the Plex base URL to
   `http://plex:32400` on the shared homelab Docker network. Select the server,
   enable linking and link Plex in **Profile**. Run **System → Jobs → Media
   Server Signal Sync** and verify **Watch history** shows a full read.
5. **Profile → API keys**. Create a key for that user. Allow personal lists,
   `ManageTitles` on target libraries and `ManageSystemSettings` for the
   server-wide watch sync.

Scryer's `UNMONITOR` only covers titles the list added. Empty fetches skip
removals. Check existing titles and re-additions manually.

## Rules → Lifecycle Rules

Enable **Lifecycle**. Scope both rules to your TV library, set grace to zero
and schedule every 15 minutes. Preview each before enabling it. Check other
enabled rules before turning off **Pause all actions**.

- **Starter templates → Pulsarr: Pilot Rolling**. Starting the pilot triggers
  the rest of season 1. The next season starts with two episodes remaining.
  This can re-enable manually skipped episodes on existing shows.
- **Unmonitor completed seasons**. Create a custom season rule with the Rego
  below. It requires one viewer to finish all known episodes and skips
  specials. Incomplete episode metadata can make an airing season appear
  finished. Verify monitoring is off before deleting files in Plex.

```rego
package rules
import rego.v1

unmonitor_season if {
    input.season.season_number > 0
    input.season.facts.monitored == true
    total := input.season.facts.episode_count
    is_number(total)
    total > 0

    some progress in input.facts.season_progress
    progress.season_number == input.season.season_number
    progress.aired_episode_count == total
    count(input.season.facts.watched_by_user_ids) > 0
}
```

## Run

Export `SCRYER_URL` (base URL without `/graphql`) and `SCRYER_API_KEY`.
Optional settings are `SYNC_INTERVAL_SEC` for lists and `LOG_LEVEL` (default
`INFO`). Logs rotate at `CONFIG_DIR/watchlist-sync.log` (default `/config`).

```sh
./scripts/docker.sh  # foreground
```

For background operation:

```sh
docker compose -f docker/compose.yaml up --build -d
docker compose -f docker/compose.yaml logs -f
docker compose -f docker/compose.yaml stop
```

To build from Git, set `WATCHLIST_SYNC_BUILD_CONTEXT` to the repository's HTTPS
Git URL with `#<commit-or-tag>` appended.

## Release

From a clean working tree, publish the current commit as `latest`:

```sh
./scripts/release.sh
```

The script builds and commits any changes it produces.
It then moves the `latest` git tag to the resulting commit and pushes
the current branch and tag together to `origin`.
Deployments using `#latest` pick up the release on their next build.

## Development

**Requirements**:

- Python 3.14+,
- and uv.

The build upgrades dependencies and applies formatting, lint, and spelling fixes
before packaging.

```sh
./scripts/build.sh
uv run python -m app
```
