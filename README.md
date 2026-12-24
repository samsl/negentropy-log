# Negentropy Log · 熵减日志

**English** | [简体中文](README.zh-CN.md)

> The second law of thermodynamics tells us that without a continuous input of energy, systems tend toward disorder.
>
> Life is not a greedy game where every move maximizes immediate payoff. It is a longer game: the longer you play, the larger the returns.

`negentropy-log` is a local-first personal data collection and review system. It gathers the data scattered across different apps—learning, health, content creation, and AI usage—normalizes it, and exports a queryable dataset plus an Obsidian dashboard.

The project is not about finding one perfect, one-off optimal decision. It is about a longer-term problem: **making consistent tracking cheap enough that small daily actions can compound.**

![Negentropy Log dashboard](assets/dashboard.png)

## Supported data sources

| Source | Data | Cold start / history | Ongoing collection | Default schedule | Setup |
| --- | --- | --- | --- | --- | --- |
| **LeetCode CN** | Public profile, solved count, submission counts, daily submission calendar, streak; optional login-based problem and submission details | Optional full-history backfill with `sync leetcode --all-years`; login adds problem / submission details | Public API pull | In-process daily at 01:00 | `LEETCODE_CN_USERNAME`; optional session + CSRF |
| **Duolingo** | Public profile, total XP, streak, courses; optional JWT-based historical daily XP and learning time | `DUOLINGO_JWT` fetches full `xp_summaries` history; without it only the current snapshot is available | Public API pull; JWT history when configured | In-process daily at 23:30 | `DUOLINGO_USERNAME`; optional JWT |
| **Apple Health** | Workouts, workout duration, and energy | Not required: MyActivityLog can upload existing HealthKit workouts (single, date range, or all). `export.zip` is optional and only useful for historical workouts / a raw archive | MyActivityLog or generic workout push to the local API | Push-driven; no fixed schedule | `APPLE_HEALTH_INGEST_TOKEN`; app / client setup |
| **DSH (DeepSeek Harness)** | Daily token usage from local session logs | None; existing local session logs are read directly | Local session logs | In-process hourly at minute 7 | Local `~/.dsh/sessions`; no account configuration |
| **PSN (PlayStation Network)** | Trophy level / counts, total playtime, recent games, per-game playtime | None needed; account totals are fetched | Private PSN API pull | In-process daily at 23:55 | `PSN_NPSSO`; local refresh-token cache |
| **Infuse** | Watched movies and episodes, with show / season / episode fields and poster URLs. The dashboard labels this source **Infuse**; ongoing tracking is backed by **Trakt**, with the macOS Infuse database as a local backup. | No cold start if Trakt already has history. If you have no earlier history, import your Douban watched list once as a seed. | Trakt OAuth API; optional local Infuse DB backup | Trakt at 23:45; optional Infuse LaunchAgent at 23:50 | `TRAKT_CLIENT_ID` + `auth trakt`; `DOUBAN_USER_ID` for the one-time seed; optional local Infuse database |
| **Douyin** | Publish time, title, content type, review status, views, likes, follower gain, and other metrics | Historical xlsx imports | Official export from Creator Center; optional Daily Chrome export | LaunchAgent at 23:30 when installed | Chrome login + Apple Events JavaScript |
| **Xiaohongshu** | Publish time, title, content type, views, impressions, likes, favorites, shares, follower gain, and other metrics | Historical xlsx imports | Official export from Creator Center; optional Daily Chrome export | LaunchAgent at 23:45 when installed | Chrome login + Apple Events JavaScript |

"Cold start" means data that cannot be rebuilt from a live endpoint and needs an initial import. Not every source needs one: LeetCode / Duolingo histories are optional backfills. Apple Health workouts do not need a cold start if MyActivityLog is used; `export.zip` is optional for historical workout imports. The health summary card shows both the current year and lifetime workout totals. For media, Trakt already provides history; if you have never used Trakt / Infuse, the Douban watched list can be imported once as a seed. LeetCode and Duolingo still need their normal credentials for ongoing collection.

**Douban is not an ongoing media source.** It is only an optional one-time seed for users who have no earlier Trakt / Infuse history; it is intentionally not listed in the table above and not scheduled. Under the **Infuse** label, Trakt is the primary tracking source, the macOS Infuse database is the local backup, and Douban is only the cold-start seed.

Under the **Infuse** label, Trakt is the primary tracker; Infuse fills dates that Trakt does not cover as the local backup. Douban remains an optional one-time cold-start seed. Douban and the post-seed sources are merged by date, with Douban's latest watched date as the seed boundary; on a date present in Trakt, Trakt takes precedence over Infuse.

## Connection modes

- **Pull connectors**: LeetCode, Duolingo, DSH, PSN; media is pulled from Trakt and shown as Infuse.
- **Local database backup**: Infuse (optional, under the same Infuse media label).
- **File imports**: optional Apple Health `export.zip` for historical workouts, Douyin / Xiaohongshu xlsx, and the separate Douban cold-start seed.
- **HTTP push**: Apple Health workouts through MyActivityLog or the generic ingest API.
- **Browser automation**: macOS Chrome scripts for Douyin and Xiaohongshu xlsx exports.
- **Infuse media**: Trakt primary tracking, Infuse local backup, optional Douban one-time seed.

All paths converge on `connector / importer → raw_record → normalizer → metric_point / activity_event`. Cold start is a timing distinction, not a separate database path.

## What it does

- **Collect and persist**: connectors/importers → `raw_record` → normalizer → `metric_point` / `activity_event`.
- **Idempotent by design**: unique constraints plus UPSERT; repeated syncs do not create duplicates, and raw data can be replayed.
- **Query**: FastAPI endpoints for source status, metric series, range summaries, event timelines, and more.
- **Long-term statistics**: LeetCode / Duolingo annual activity, streaks, and totals; the learning summary cards prioritize the current year and all-time totals (for example LeetCode year solved / all-time solved and submissions, Duolingo year / all-time learning minutes); Apple Health workout overviews; per-publish-date view heatmaps for Douyin and Xiaohongshu.
- **Obsidian dashboard**: learning and health heatmaps, a weekly DSH token line chart, a merged Douyin/Xiaohongshu CREATION calendar, a weekly time grid, and today's tasks.
- **Automation**: APScheduler inside the API process for LeetCode / Duolingo / DSH / PSN; optional macOS LaunchAgents for the API, Chrome exporters, and Infuse.

## Data flow

```text
LeetCode / Duolingo / DSH / PSN / Trakt ──> connectors ─┐
Apple Health / Douyin / Xiaohongshu / Douban ──┤
Infuse local database ───────────> importers ───┼─> raw_record
                                                   ↓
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

# Trakt media (one-time browser authorization)
# uv run python -m app.cli auth trakt

# Learning data
uv run python -m app.cli sync leetcode --all-years
uv run python -m app.cli sync duolingo

# Optional: DSH tokens (fails if there are no local DSH session logs)
uv run python -m app.cli sync dsh

# Optional: PlayStation trophy and playtime data
# uv run python -m app.cli sync psn

# Optional: Douban watched movies / TV
# uv run python -m app.cli sync douban

# Apple Health / Douyin / Xiaohongshu: optional file imports
# Apple Health workouts can be pushed/backfilled directly with MyActivityLog.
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
| `TRAKT_CLIENT_ID` | empty | Trakt API application client ID; used by `auth trakt` and history sync |
| `TRAKT_CLIENT_SECRET` | empty | Optional Trakt client secret; device-code and refresh flows work with the client ID alone |
| `OBSIDIAN_DASHBOARD_PATH` | empty | Dashboard JSON output path; auto-export runs after a successful sync when set |
| `APPLE_HEALTH_INGEST_TOKEN` | empty | Token for Apple Health / workout ingest; related endpoints are disabled when empty |
| `SCHEDULER_ENABLED` | `false` | Whether the API process starts its in-process scheduler |
| `LEETCODE_SYNC_HOUR` / `LEETCODE_SYNC_MINUTE` | `1` / `0` | Daily LeetCode sync time |
| `DUOLINGO_SYNC_HOUR` / `DUOLINGO_SYNC_MINUTE` | `23` / `30` | Daily Duolingo sync time |

DSH tokens require no account configuration. The source reads `~/.dsh/sessions` for the current user and syncs hourly at minute 7 when the API process has its scheduler enabled and session logs exist. Token totals include cache reads and are not a DeepSeek bill.

PSN requires only `PSN_NPSSO`. On first use, the importer exchanges it for a local refresh-token cache written with mode `600` under `data/psn/`; subsequent syncs reuse and refresh that cache. Read-only collection follows PlayStation's private endpoints, so API changes and terms-of-use risk apply. PSN exposes cumulative playtime and last-played dates, not historical daily sessions; the homepage no longer shows a game heatmap.

Douban uses `DOUBAN_USER_ID` to read the public "看过" list through the mobile page API. Each TV season is one watch record; the importer fetches that season's episode count and counts all episodes as watched. Poster and episode counts are cached locally. If the list is private, add `DOUBAN_COOKIE`. Douban is treated as a cold-start seed: after it is imported, it is not scheduled again; ongoing media data comes from Trakt.

The merged media view uses Douban as the cold-start base, Trakt as the primary source after the seed boundary, and Infuse as a local backup on dates Trakt does not cover. On dates present in Trakt, Trakt takes precedence.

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

Optional historical workout import: export `export.zip` from the Health app on iPhone, then import it:

```bash
uv run python -m app.cli import apple_health /path/to/export.zip
```

MyActivityLog reads existing workouts from Apple Health and can upload a single workout, a date range, or all workouts. The local endpoint accepts both one workout and a batch, so workout history does not need a cold start: set `APPLE_HEALTH_INGEST_TOKEN`, enter the Mac address and token in the app, and use `POST /api/v1/workouts`. `export.zip` remains optional for importing historical workouts / keeping a raw archive; it is not required for daily use. `export.zip` imports are streamed, parsed, and archived under `data/apple_health/imports/`. Daily step records are not collected.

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

### Infuse

The homepage labels the media section **Infuse**. Under the hood, ongoing watch tracking comes from **Trakt**; the macOS Infuse database is a local backup. If you have never used Trakt / Infuse, you can import the Douban watched list once to seed older history; this is a cold-start import, not an ongoing source.

Connect Trakt and authorize once:

```bash
uv run python -m app.cli auth trakt
uv run python -m app.cli sync trakt
```

`auth trakt` prints a verification URL and a short code; tokens are stored under `data/trakt/token.json` with mode `600` and refresh automatically. `TRAKT_CLIENT_SECRET` is optional for the device-code / PKCE-style flow.

If you have earlier history in Douban, import the watched list once (set `DOUBAN_USER_ID` first):

```bash
uv run python -m app.cli sync douban
```

Optional local Infuse backup:

```bash
uv run python -m app.cli import infuse /path/to/com.firecore.media.meta.db
```

Infuse's database lives at `~/Library/Containers/com.firecore.infuse/Data/Library/Preferences/InternalPrefs/com.firecore.media.meta.db`. The importer copies the database without fighting the running Infuse lock, stores a snapshot under `data/infuse/imports/`, and writes `infuse.watched` events. The optional LaunchAgent `com.negentropy-log.infuse` runs the same import daily at 23:50.

Merge rule: Douban is the one-time seed, Trakt is the primary source after that seed boundary, and Infuse fills dates Trakt does not cover.

The homepage now has two top-level tabs: **Current** and **Temperature** (温度). Temperature merges games and media under a welcome note about diversity and the LLM-temperature analogy. The media section uses merged `watching`: one Infuse summary with current-year and all-time watch time, year detail, and total movie/TV/episode counts, an all-time heatmap whose tooltips list what was watched, and year cards for every year with history (currently 2019, 2020, 2023, 2024, 2025, 2026), each showing watch hours and expanding that year's poster wall. Douban and Trakt poster images are loaded through the local API endpoint `/api/v1/media/poster`; no poster files are stored in the Vault. The game section uses `gaming`: current-year and all-time playtime in the summary, a PlayStation trophy-tier breakdown (platinum / gold / silver / bronze icons replacing the old total), and last-played-year cards showing playtime and trophies, whose lists show covers and per-game trophy progress. No poster or game-cover images are downloaded; cards use remote URLs to keep the Vault small.

### Obsidian dashboard

After setting `OBSIDIAN_DASHBOARD_PATH`, a successful sync exports automatically. You can also run:

```bash
uv run python -m app.cli export obsidian
```

The dashboard JSON is currently **v13**. `creation.sources[]` contains both Douyin and Xiaohongshu; the homepage merges them into one CREATION card with a tabbed heatmap. The top level also contains `health`, `watching`, `gaming`, `dsh_tokens`, and `alerts[]`. The DataviewJS dashboard itself is currently tied to a private Obsidian Vault and is not included in this repository; this repository provides the export pipeline and a stable JSON contract.

## Daily scheduling

There are two automation layers. Both are optional; manual CLI commands still work without either one.

### In-process scheduler

Set `SCHEDULER_ENABLED=true` and keep the API process running (the API LaunchAgent below does that). The scheduler is started by the FastAPI app and only registers jobs whose source is configured.

| Job | Default time | Registered when |
| --- | --- | --- |
| LeetCode CN | 01:00 daily | `LEETCODE_CN_USERNAME` is set |
| Duolingo | 23:30 daily | `DUOLINGO_USERNAME` is set |
| DSH tokens | Every hour at minute 7 | `~/.dsh/sessions` exists |
| PSN | 23:55 daily | `PSN_NPSSO` is set |
| Trakt | 23:45 daily | `data/trakt/token.json` exists after `auth trakt` |

LeetCode and Duolingo times come from `LEETCODE_SYNC_HOUR` / `LEETCODE_SYNC_MINUTE` and `DUOLINGO_SYNC_HOUR` / `DUOLINGO_SYNC_MINUTE`. PSN is fixed at 23:55, DSH at minute 7, and Trakt at 23:45. Douban is intentionally not scheduled; Apple Health uses push. When `OBSIDIAN_DASHBOARD_PATH` is set, every successful CLI or scheduled sync also writes the dashboard JSON.

### macOS LaunchAgents

Use the example files under `deploy/launchd/` for the API process, the Chrome exporters, and optionally Infuse. Replace `__PROJECT_DIR__` and `__HOME__` with absolute paths, then load them:

```bash
mkdir -p data/logs
project_dir="$PWD"
for name in api douyin xiaohongshu infuse; do
  sed "s|__PROJECT_DIR__|$project_dir|g; s|__HOME__|$HOME|g" \
    "deploy/launchd/com.negentropy-log.${name}.plist.example" \
    > "$HOME/Library/LaunchAgents/com.negentropy-log.${name}.plist"
  launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.negentropy-log.${name}.plist"
done
```

- The API agent keeps uvicorn alive with `caffeinate`; it is required for the in-process scheduler.
- Douyin and Xiaohongshu agents run at 23:30 and 23:45 and therefore require a logged-in GUI Chrome session with “Allow JavaScript from Apple Events” enabled.
- The optional Infuse agent runs at 23:50. It is a normal CLI import, not an in-process scheduler job.
- If a job is already loaded, use `launchctl bootout gui/$(id -u)/com.negentropy-log.<name>` before loading it again. Check status with `launchctl print gui/$(id -u)/com.negentropy-log.api`.
- Logs go to `data/logs/` for the API and Infuse agents, and to `data/douyin/` / `data/xiaohongshu/` for the Chrome scripts.

Example files:

- `deploy/launchd/com.negentropy-log.api.plist.example`
- `deploy/launchd/com.negentropy-log.douyin.plist.example`
- `deploy/launchd/com.negentropy-log.xiaohongshu.plist.example`
- `deploy/launchd/com.negentropy-log.infuse.plist.example`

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

The current suite has **64 passing tests**. Connector tests use synthetic fixtures in `tests/fixtures/` and do not call real platforms.

## Known limitations

- LeetCode and Duolingo use unofficial endpoints; pages and fields may change. JWTs and login sessions expire and must be refreshed.
- Apple Health collects workouts only; daily steps, sleep, active energy, resting heart rate, and other metrics are not implemented.
- Douyin and Xiaohongshu have no open-platform OAuth. Auto sync depends on official xlsx exports; the Chrome automation is macOS-only and requires a logged-in Chrome with JavaScript from Apple Events enabled.
- Douyin only provides the follower gain found in the export, not current total followers. Views are grouped by upload date, not by the date views occurred. Xiaohongshu exports do not include note IDs.
- DSH token counts are local session telemetry and are not a DeepSeek bill.
- A complete frontend and API authentication beyond ingest/workout-compatible endpoints are not implemented.
- Trakt media history is merged after the Douban cold-start boundary; Infuse is used only as a backup for dates not covered by Trakt.
