# Negentropy Log · 熵减日志

**English** | [简体中文](README.zh-CN.md)

> The second law of thermodynamics tells us that without a continuous input of energy, systems tend toward disorder.
>
> Life is not a greedy game where every move maximizes immediate payoff. It is a longer game: the longer you play, the larger the returns.

`negentropy-log` is a local-first personal data collection and review system. It gathers the data scattered across different apps—learning, health, content creation, and AI usage—normalizes it, and exports a queryable dataset plus an Obsidian dashboard.

The project is not about finding one perfect, one-off optimal decision. It is about a longer-term problem: **making consistent tracking cheap enough that small daily actions can compound.**

![Negentropy Log dashboard](assets/dashboard.png)

## Supported data sources

| Source | Data | Connection | Auto sync |
| --- | --- | --- | --- |
| **LeetCode CN** | Public profile, solved count, submission counts, daily submission calendar, streak; optional login-based problem and submission details | Public endpoints + optional login cookie | Daily, inside the API process |
| **Duolingo** | Public profile, total XP, streak, courses; optional JWT-based historical daily XP and learning time | Public endpoints + optional JWT | Daily, inside the API process |
| **Apple Health** | Daily steps, workouts, workout duration, and energy | Historical `export.zip` import; optional MyActivityLog or generic workout ingest for new workouts | Third-party apps can push to the local API |
| **Douyin** | Publish time, title, content type, review status, views, likes, follower gain, and other metrics | Official export from Creator Center: `content/manage` → `Export data` → `作品列表导出.xlsx` | Optional: daily export by a local Chrome script |
| **Xiaohongshu** | Publish time, title, content type, views, impressions, likes, favorites, shares, follower gain, and other metrics | Official export from Creator Center: `Data dashboard → Content analysis → Export data` → `笔记列表明细表.xlsx` | Optional: daily export by a local Chrome script |
| **DSH (DeepSeek Harness)** | Daily token usage from local session logs (uncached input, output, cache read, cache write) | Reads session logs under `~/.dsh/sessions` | Hourly, inside the API process when session logs exist |
| **Infuse (macOS history)** | Watched movies, episodes, and deleted items retained in Infuse metadata | Local `com.firecore.media.meta.db` import | Manual / repeatable CLI import |
| **PlayStation Network** | Trophy level / counts, total playtime, recent games, per-game playtime | NPSSO cookie; exchange once for a local refresh-token cache | Daily at 23:55 when configured and scheduler is enabled |
| **Douban** | Watched movies and TV seasons with rating, tags, watched time, poster; a watched TV season counts all episodes | Public watched list from Douban numeric user ID; optional cookie for private lists | Cold-start import only; no scheduled sync after that |

## What it does

- **Collect and persist**: connectors/importers → `raw_record` → normalizer → `metric_point` / `activity_event`.
- **Idempotent by design**: unique constraints plus UPSERT; repeated syncs do not create duplicates, and raw data can be replayed.
- **Query**: FastAPI endpoints for source status, metric series, range summaries, event timelines, and more.
- **Long-term statistics**: LeetCode / Duolingo annual activity, streaks, and totals; Apple Health workout overviews; per-publish-date view heatmaps for Douyin and Xiaohongshu.
- **Obsidian dashboard**: learning and health heatmaps, a weekly DSH token line chart, a merged Douyin/Xiaohongshu CREATION calendar, a weekly time grid, and today's tasks.
- **Automation**: APScheduler inside the API process; optional macOS Chrome exporters for Douyin and Xiaohongshu.

## Data flow

```text
LeetCode / Duolingo / DSH ──> connector ──┐
Apple Health export ───────> importer  ───┤
Douyin / Xiaohongshu xlsx ─> importer  ───┼─> raw_record
                                          │      ↓
                                    normalizer
                                          ↓
                             metric_point / activity_event
                                          ↓
                         FastAPI / CLI / APScheduler
                                          ↓
                              dashboard JSON → Obsidian
```

## Quick start

Requires Python **3.12+** and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/your-name/negentropy-log.git
cd negentropy-log

uv sync
cp .env.example .env
# Edit .env: at minimum set LEETCODE_CN_USERNAME or DUOLINGO_USERNAME

uv run python -m app.cli init-db

# Learning data
uv run python -m app.cli sync leetcode --all-years
uv run python -m app.cli sync duolingo

# Optional: DSH tokens (fails if there are no local DSH session logs)
uv run python -m app.cli sync dsh

# Optional: PlayStation trophy and playtime data
# uv run python -m app.cli sync psn

# Optional: Douban watched movies / TV
# uv run python -m app.cli sync douban

# Apple Health / Douyin / Xiaohongshu: import export files
# uv run python -m app.cli import apple_health /path/to/export.zip
# uv run python -m app.cli import douyin /path/to/作品列表导出.xlsx
# uv run python -m app.cli import xiaohongshu /path/to/笔记列表明细表.xlsx
# Infuse historical watch state from the macOS database
# uv run python -m app.cli import infuse /path/to/com.firecore.media.meta.db

uv run python -m app.cli export obsidian
uv run uvicorn app.main:app --reload
```

- OpenAPI docs: <http://127.0.0.1:8000/docs>
- SQLite database defaults to `data/negentropy_log.db`.
- The schema is managed by Alembic; `init-db` runs migrations.

## Configuration

All configuration lives in a local `.env` file; see `.env.example` for the template. Never commit real cookies, JWTs, tokens, or databases.

| Variable | Default | Description |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///.../data/negentropy_log.db` | Database connection string |
| `TIMEZONE` | `Asia/Shanghai` | Time zone used for daily aggregation |
| `LEETCODE_CN_USERNAME` | empty | LeetCode CN username (`userSlug`); required for daily LeetCode sync |
| `LEETCODE_CN_SESSION` / `LEETCODE_CN_CSRF_TOKEN` | empty | Optional LeetCode login, used for solved-problem and submission details |
| `LEETCODE_CN_TIMEOUT` | `15` | LeetCode public endpoint timeout in seconds |
| `DUOLINGO_USERNAME` | empty | Duolingo username |
| `DUOLINGO_JWT` | empty | Optional Duolingo JWT for historical daily XP and learning time |
| `DUOLINGO_TIMEOUT` | `15` | Duolingo endpoint timeout in seconds |
| `PSN_NPSSO` | empty | PSN NPSSO cookie; exchanged for a local refresh-token cache under `data/psn/` |
| `DOUBAN_USER_ID` | empty | Douban numeric user ID for the public watched movies / TV list |
| `DOUBAN_COOKIE` | empty | Optional Douban browser cookie for private watched lists |
| `OBSIDIAN_DASHBOARD_PATH` | empty | Dashboard JSON output path; auto-export runs after a successful sync when set |
| `APPLE_HEALTH_INGEST_TOKEN` | empty | Token for Apple Health / workout ingest; related endpoints are disabled when empty |
| `SCHEDULER_ENABLED` | `false` | Whether the API process starts its in-process scheduler |
| `LEETCODE_SYNC_HOUR` / `LEETCODE_SYNC_MINUTE` | `1` / `0` | Daily LeetCode sync time |
| `DUOLINGO_SYNC_HOUR` / `DUOLINGO_SYNC_MINUTE` | `23` / `30` | Daily Duolingo sync time |

DSH tokens require no account configuration. The source reads `~/.dsh/sessions` for the current user and syncs hourly at minute 7 when the API process has its scheduler enabled and session logs exist. Token totals include cache reads and are not a DeepSeek bill.

PSN requires only `PSN_NPSSO`. On first use, the importer exchanges it for a local refresh-token cache written with mode `600` under `data/psn/`; subsequent syncs reuse and refresh that cache. Read-only collection follows PlayStation's private endpoints, so API changes and terms-of-use risk apply. PSN exposes cumulative playtime and last-played dates, not historical daily sessions. The homepage therefore shows a last-played heatmap as the historical fallback and starts tracking accurate daily playtime from the first snapshot (2026-12-24); future syncs fill the daily heatmap.

Douban uses `DOUBAN_USER_ID` to read the public "看过" list through the mobile page API. Each TV season is one watch record; the importer fetches that season's episode count and counts all episodes as watched. Poster and episode counts are cached locally. If the list is private, add `DOUBAN_COOKIE`. Douban is treated as a cold-start seed: after it is imported, it is not scheduled again; future media data is expected to come from Trakt.

The merged media view uses Douban as the historical base and appends Infuse watched events newer than Douban's latest watched date, so the cold-start history and the current tail are both present without duplicate counting. Future Trakt events should follow the same merge path.

## Connecting each source

### LeetCode CN

Set `LEETCODE_CN_USERNAME` in `.env`, then run:

```bash
uv run python -m app.cli sync leetcode --all-years
```

For problem difficulty details and the accepted-submission timeline, put the browser's `LEETCODE_SESSION` and `csrftoken` into `LEETCODE_CN_SESSION` and `LEETCODE_CN_CSRF_TOKEN`, and enable “Recent AC Problems and Submission Details” in your LeetCode profile settings. When the login expires, the connector falls back to public data and the dashboard shows a token-refresh alert.

### Duolingo

Set `DUOLINGO_USERNAME` and run:

```bash
uv run python -m app.cli sync duolingo
```

Without `DUOLINGO_JWT`, only the public snapshot is available. With a browser JWT, the connector fetches the full `xp_summaries` history, including daily XP and learning time. Update the JWT manually when it expires.

### Apple Health

Export `export.zip` from the Health app on iPhone, then import it:

```bash
uv run python -m app.cli import apple_health /path/to/export.zip
```

Historical exports are streamed, parsed, and archived under `data/apple_health/imports/`. For new workouts, the free MyActivityLog app can push to the local API: set `APPLE_HEALTH_INGEST_TOKEN`, enter the Mac address and token in the app, and use `POST /api/v1/workouts`. Historical steps still require an `export.zip` import.

### Douyin

In the Douyin Creator Center, open `content/manage`, click “Export data”, and download `作品列表导出.xlsx`. Then run:

```bash
uv run python -m app.cli import douyin /path/to/作品列表导出.xlsx
```

On macOS you can also use `scripts/douyin_daily.py` to click the export button through the local logged-in Chrome. Before the first run:

1. Sign in to Douyin Creator Center in Chrome.
2. Keep the download directory at `~/Downloads`.
3. In Chrome, enable: View → Developer → Allow JavaScript from Apple Events.
4. Run:

```bash
uv run python scripts/douyin_daily.py
```

### Xiaohongshu

In the Xiaohongshu Creator Platform, open “Data dashboard → Content analysis”, click “Export data”, and download `笔记列表明细表.xlsx`. Then run:

```bash
uv run python -m app.cli import xiaohongshu /path/to/笔记列表明细表.xlsx
```

The macOS auto-export script is `scripts/xiaohongshu_daily.py`; it clicks “Export data” on the content-analysis page and imports the file. It has the same Chrome requirements as the Douyin script.

### DSH tokens

If DSH session logs exist under `~/.dsh/sessions`:

```bash
uv run python -m app.cli sync dsh
```

The importer aggregates token usage from `assistant/message` events by day, including uncached input, output, cache read, and cache write. The metric is `dsh.tokens_daily`.

### Infuse local history

The Infuse macOS client keeps an iCloud-synced SQLite database at:

```text
~/Library/Containers/com.firecore.infuse/Data/Library/Preferences/InternalPrefs/com.firecore.media.meta.db
```

Import watched files and metadata-only watched entries (including deleted library items) with:

```bash
uv run python -m app.cli import infuse /path/to/com.firecore.media.meta.db
```

The importer copies the database without fighting the running Infuse lock, stores a snapshot under `data/infuse/imports/`, and writes `infuse.watched` events. Infuse does not backfill old watched history to Trakt; this local import is the route for historical records. New Trakt sync is a separate connector.

The homepage now has two top-level tabs: **Current** and **Temperature** (温度). Temperature merges games and media under a welcome note about diversity and the LLM-temperature analogy. The media section uses merged `watching`: one Infuse summary with movie/TV/episode counts and total watch time, an all-time heatmap whose tooltips list what was watched, and year cards for every year with history (currently 2019, 2020, 2023, 2024, 2025, 2026), each showing watch hours and expanding that year's poster wall. Douban poster images require a Referer, so the homepage loads them through the local API endpoint `/api/v1/media/poster`; no poster files are stored in the Vault. The game section uses `gaming`: trophy totals with PlayStation trophy icons, playtime, last-played heatmap fallback, and last-played-year cards showing playtime and trophies, whose lists show covers and per-game trophy progress. No poster or game-cover images are downloaded; cards use remote URLs to keep the Vault small.

### Obsidian dashboard

After setting `OBSIDIAN_DASHBOARD_PATH`, a successful sync exports automatically. You can also run:

```bash
uv run python -m app.cli export obsidian
```

The dashboard JSON is currently **v13**. `creation.sources[]` contains both Douyin and Xiaohongshu; the homepage merges them into one CREATION card with a tabbed heatmap. The top level also contains `health`, `watching`, `gaming`, `dsh_tokens`, and `alerts[]`. The DataviewJS dashboard itself is currently tied to a private Obsidian Vault and is not included in this repository; this repository provides the export pipeline and a stable JSON contract.

## Automatic sync

- APScheduler runs inside the API process when `SCHEDULER_ENABLED=true`.
- LeetCode and Duolingo use the times configured in `.env`.
- DSH tokens sync hourly at minute 7 when `~/.dsh/sessions` exists.
- For local Chrome auto-export, use the example LaunchAgents in `deploy/launchd/`. Replace `__PROJECT_DIR__` and `__HOME__` with absolute paths, then copy the files to `~/Library/LaunchAgents/`.

Example files:

- `deploy/launchd/com.negentropy-log.api.plist.example`
- `deploy/launchd/com.negentropy-log.douyin.plist.example`
- `deploy/launchd/com.negentropy-log.xiaohongshu.plist.example`

Create the log directory first:

```bash
mkdir -p data/logs
```

## API and security

Common endpoints:

```bash
curl 'http://127.0.0.1:8000/api/v1/summary?from=2026-12-01&to=2026-12-19'
curl 'http://127.0.0.1:8000/api/v1/metrics?metric=leetcode.daily_submissions'
curl 'http://127.0.0.1:8000/api/v1/events?kind=leetcode.accepted_submission'
curl 'http://127.0.0.1:8000/api/v1/duolingo/yearly?year=2026'
```

The project is intended to run locally. When exposing it on `0.0.0.0`, non-loopback clients can access only `/api/v1/ingest/`, `/api/v1/workouts`, and `/api/health`; write and workout-list endpoints require `X-Ingest-Token` or `X-API-Key`.

## Privacy

- `.env`, `data/`, SQLite databases, raw exports, logs, and Chrome automation files are ignored by `.gitignore`.
- The repository contains no personal learning records, health data, content exports, or DSH usage data.
- The automation scripts only operate your already logged-in local Chrome; they do not store cookies in the repository.
- Remember: `data/negentropy_log.db` and raw exports are personal data. Do not force-add them to Git.

## Project structure

```text
app/
  connectors/       source connectors and normalizers
  services/         sync, import, derived metrics, dashboard export
  api/              FastAPI routes
  metrics/          metric registry
scripts/            Chrome auto-export scripts
tests/              unit tests and fixtures
migrations/         Alembic migrations
deploy/launchd/     LaunchAgent examples
```

The repository keeps `README.md`, `README.zh-CN.md`, `CHANGELOG.md`, and `AGENTS.md`; more detailed design and operations notes live in a private Obsidian Vault and are not published.

## Tests and checks

```bash
uv run pytest
uv run ruff check app tests migrations
uv run alembic check
```

The current suite has **61 passing tests**. Connector tests use synthetic fixtures in `tests/fixtures/` and do not call real platforms.

## Known limitations

- LeetCode and Duolingo use unofficial endpoints; pages and fields may change. JWTs and login sessions expire and must be refreshed.
- Apple Health currently supports daily steps and workouts only; sleep, active energy, resting heart rate, and other metrics are not implemented.
- Douyin and Xiaohongshu have no open-platform OAuth. Auto sync depends on official xlsx exports; the Chrome automation is macOS-only and requires a logged-in Chrome with JavaScript from Apple Events enabled.
- Douyin only provides the follower gain found in the export, not current total followers. Views are grouped by upload date, not by the date views occurred. Xiaohongshu exports do not include note IDs.
- DSH token counts are local session telemetry and are not a DeepSeek bill.
- A complete frontend and API authentication beyond ingest/workout-compatible endpoints are not implemented.
