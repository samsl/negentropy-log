# 熵减日志 · negentropy-log

**简体中文** | [English](README.md)

> 热力学第二定律告诉我们：没有能量的持续注入，系统终将分崩离析。
> 人生不是贪心游戏，不是每一步都选眼前的最大收益；它更像一个长期游戏，玩得越久，收益越大。

`negentropy-log` 是一个本地优先的个人数据采集与回顾系统。它把分散在不同 App 里的学习、健康、内容创作和 AI 使用记录统一收集、归一化，再导出成一份可查询的数据集和 Obsidian 看板。

这个项目不是为了追求一次性的“最优解”。它想解决的是更长期的问题：**降低持续记录的成本，让每天的小行动可以复利。**

![熵减日志看板](assets/dashboard.png)

## 支持的数据源

| 数据源 | 接入内容 | 冷启动 / 历史 | 持续采集 | 默认定时 | 配置方式 |
| --- | --- | --- | --- | --- | --- |
| **LeetCode CN（力扣）** | 公开资料、通过题目数、提交数、每日提交日历、streak；可选登录态题目与提交明细 | 可选 `sync leetcode --all-years` 回填完整提交历史；登录态补充题目与提交明细 | 公开接口拉取 | API 进程每日 01:00 | `LEETCODE_CN_USERNAME`；可选 session + CSRF |
| **Duolingo** | 公开资料、累计 XP、streak、课程；可选 JWT 历史每日 XP / 学习时长 | 配置 `DUOLINGO_JWT` 后拉取完整 `xp_summaries` 历史；不配置只有当前快照 | 公开接口拉取；有 JWT 时带历史 | API 进程每日 23:30 | `DUOLINGO_USERNAME`；可选 JWT |
| **Apple Health** | workout、运动时长、热量 | 无需冷启动：MyActivityLog 可上传已有 HealthKit workout（单条、日期范围或全部）。`export.zip` 是可选项，只用于历史 workout 导入 / 原始归档 | MyActivityLog 或通用 workout ingest 推送到本机 API | 推送驱动，无固定时间 | `APPLE_HEALTH_INGEST_TOKEN`；App / 客户端配置 |
| **DSH（DeepSeek Harness）** | 本机 session 的每日 Token usage | 无；直接读取已有本地日志 | 本机 session 日志 | API 进程每小时第 7 分钟 | 本机 `~/.dsh/sessions`，无账号配置 |
| **PSN（PlayStation Network）** | 奖杯等级与数量、累计游戏时长、最近游玩、单游戏时长 | 无；直接拉取账号累计数据 | PSN 非公开接口拉取 | API 进程每日 23:55 | `PSN_NPSSO`；本机 refresh-token 缓存 |
| **Infuse** | 已看电影 / 剧集，含剧集 / 季 / 集字段和海报 URL。看板把媒体数据源显示为 **Infuse**；实际持续跟踪由 **Trakt** 负责，macOS Infuse 数据库作为本地 backup。 | 如果 Trakt 已有历史则无需冷启动；如果之前没有历史，可以一次性导入豆瓣「看过」作为底稿。 | Trakt OAuth API；可选本机 Infuse DB backup | Trakt 每日 23:45；可选 Infuse LaunchAgent 23:50 | `TRAKT_CLIENT_ID` + `auth trakt`；一次性 seed 用 `DOUBAN_USER_ID`；可选本机 Infuse 数据库 |
| **抖音** | 作品发布时间、标题、体裁、审核状态、播放、点赞、粉丝增量等 | 历史 xlsx 导入 | 创作者中心导出；可选每日 Chrome 自动导出 | 安装 LaunchAgent 后每日 23:30 | Chrome 登录 + Apple Events JavaScript |
| **小红书** | 笔记发布时间、标题、体裁、观看、曝光、点赞、收藏、分享、涨粉等 | 历史 xlsx 导入 | 创作服务平台导出；可选每日 Chrome 自动导出 | 安装 LaunchAgent 后每日 23:45 | Chrome 登录 + Apple Events JavaScript |

「冷启动」指无法从持续接口重建、需要先导入一次的数据。不是每个数据源都需要冷启动：LeetCode / Duolingo 的历史回填是可选的。Apple Health 的 workout 只要用 MyActivityLog 就不需要冷启动；`export.zip` 只用于可选的旧 workout 导入。健康摘要卡会同时展示今年和历史的运动数据。媒体方面 Trakt 本身有历史；如果用户从未用过 Trakt / Infuse，可以一次性导入豆瓣「看过」作为底稿。LeetCode 和 Duolingo 的日常采集仍需要常规配置。

**豆瓣不是日常影音数据源。** 它只是给之前没有 Trakt / Infuse 历史的人准备的一次性 seed；因此不列在上表中，也不参与定时同步。在看板的 **Infuse** 标签下，Trakt 是主要跟踪源、macOS Infuse 数据库是本地 backup、豆瓣只是冷启动底稿。

在 **Infuse** 标签下，Trakt 是主要跟踪源；Infuse 在 Trakt 没有覆盖的日期作为本地 backup；豆瓣是可选的、一次性冷启动底稿。豆瓣和后续来源按日期合并，以豆瓣最后观看日期为 seed 边界；Trakt 已有事件的日期优先于 Infuse。

## 接入方式

- **拉取接口**：LeetCode、Duolingo、DSH、PSN；媒体由 Trakt 拉取并显示为 Infuse。
- **本机数据库 backup**：Infuse（可选，仍归在同一个 Infuse 媒体标签下）。
- **文件导入**：可选的 Apple Health `export.zip` 历史 workout 导入、抖音 / 小红书 xlsx，以及独立的豆瓣冷启动底稿。
- **HTTP 推送**：Apple Health workout 通过 MyActivityLog 或通用 ingest 接口进入。
- **浏览器自动化**：macOS Chrome 脚本导出抖音 / 小红书 xlsx。
- **Infuse 媒体**：Trakt 主跟踪、Infuse 本地 backup、可选豆瓣一次性 seed。

所有路径最终都汇聚到 `connector / importer → raw_record → normalizer → metric_point / activity_event`。冷启动只是数据进入时机不同，不是第二条入库路径。

## 它能做什么

- **采集到入库**：连接器 / 导入器 → `raw_record` → 规范化 → `metric_point` / `activity_event`。
- **幂等**：唯一约束 + UPSERT；重复同步不会产生重复记录；原始数据可重放。
- **查询**：FastAPI 提供数据源状态、指标序列、区间汇总、事件时间线等接口。
- **长期统计**：LeetCode / Duolingo 年度活跃、streak、年度总量；学习常驻摘要卡优先展示今年和累计数据（例如 LeetCode 今年通过 / 累计通过 / 提交，Duolingo 今年 / 累计学习时长）；Apple Health 运动概览；抖音 / 小红书按发布日汇总的观看量热力图。
- **Obsidian 看板**：学习/健康热力图、DSH Token 本周折线、抖音与小红书合并的 CREATION 发布日历、本周时间网格和今日待办。
- **自动同步**：API 内置 APScheduler（LeetCode / Duolingo / DSH / PSN）；macOS LaunchAgent 可选常驻 API、Chrome 导出脚本和 Infuse 导入。

## 数据流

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

## 快速开始

需要 Python **3.12+** 和 [uv](https://docs.astral.sh/uv/)。

```bash
git clone https://github.com/your-name/negentropy-log.git
cd negentropy-log

uv sync
cp .env.example .env
# 编辑 .env：至少填写 LEETCODE_CN_USERNAME 或 DUOLINGO_USERNAME

uv run python -m app.cli init-db

# Trakt 影音（一次性浏览器授权）
# uv run python -m app.cli auth trakt

# 学习数据
uv run python -m app.cli sync leetcode --all-years
uv run python -m app.cli sync duolingo

# 可选：DSH Token（本机没有 DSH session 日志时会报错）
uv run python -m app.cli sync dsh

# 可选：PlayStation 奖杯与游戏时长
# uv run python -m app.cli sync psn

# 可选：豆瓣电影 / 剧集
# uv run python -m app.cli sync douban

# Apple Health / 抖音 / 小红书：可选的文件导入
# Apple Health workout 可以直接用 MyActivityLog 推送 / 回填。
# uv run python -m app.cli import apple_health /path/to/export.zip
# uv run python -m app.cli import douyin /path/to/作品列表导出.xlsx
# uv run python -m app.cli import xiaohongshu /path/to/笔记列表明细表.xlsx
# Infuse 本机数据库历史记录
# uv run python -m app.cli import infuse /path/to/com.firecore.media.meta.db

uv run python -m app.cli export obsidian
uv run uvicorn app.main:app --reload
```

- OpenAPI：<http://127.0.0.1:8000/docs>
- SQLite 数据库默认在 `data/negentropy_log.db`。
- 数据库结构由 Alembic 管理；`init-db` 会执行迁移。

## 配置说明

所有配置都放在本地 `.env`，模板见 `.env.example`。不要把真实 Cookie、JWT、Token 或数据库提交到 Git。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///.../data/negentropy_log.db` | 数据库连接串 |
| `TIMEZONE` | `Asia/Shanghai` | 按天统计使用的时区 |
| `LEETCODE_CN_USERNAME` | 空 | 力扣用户名（userSlug）；填写后才会每日同步 |
| `LEETCODE_CN_SESSION` / `LEETCODE_CN_CSRF_TOKEN` | 空 | 可选力扣登录态，用于已解题列表和通过提交明细 |
| `LEETCODE_CN_TIMEOUT` | `15` | 力扣公开接口超时（秒） |
| `DUOLINGO_USERNAME` | 空 | Duolingo 用户名 |
| `DUOLINGO_JWT` | 空 | 可选 Duolingo JWT，用于历史每日 XP / 时长 |
| `DUOLINGO_TIMEOUT` | `15` | Duolingo 接口超时（秒） |
| `PSN_NPSSO` | 空 | PSN NPSSO Cookie；首次换取 `data/psn/` 下的本机 refresh-token 缓存 |
| `DOUBAN_USER_ID` | 空 | 豆瓣数字用户 ID，用于读取公开的看过电影 / 剧集列表 |
| `DOUBAN_COOKIE` | 空 | 可选，读取私密豆瓣列表时的浏览器 Cookie |
| `TRAKT_CLIENT_ID` | 空 | Trakt API 应用的 client ID；用于 `auth trakt` 和历史同步 |
| `TRAKT_CLIENT_SECRET` | 空 | 可选 Trakt client secret；device-code / PKCE 流程只用 client ID 也可以工作 |
| `OBSIDIAN_DASHBOARD_PATH` | 空 | 看板 JSON 输出路径；填写后同步成功就自动导出 |
| `APPLE_HEALTH_INGEST_TOKEN` | 空 | Apple Health / workout 推送鉴权 Token；为空时相关接口关闭 |
| `SCHEDULER_ENABLED` | `false` | 是否由 API 进程启动定时同步 |
| `LEETCODE_SYNC_HOUR` / `LEETCODE_SYNC_MINUTE` | `1` / `0` | 力扣每日同步时间 |
| `DUOLINGO_SYNC_HOUR` / `DUOLINGO_SYNC_MINUTE` | `23` / `30` | Duolingo 每日同步时间 |

DSH Token 没有账号配置：它读取当前用户的 `~/.dsh/sessions`，存在 session 日志时 API 进程每小时第 7 分钟同步。Token 总量包含缓存读取，不能当作 DeepSeek 账单。

PSN 只需要 `PSN_NPSSO`。首次使用会换取本机 refresh-token 缓存，写入 `data/psn/` 且权限为 `600`；后续同步复用并自动刷新。PSN 是只读的非公开接口，存在接口变更和平台使用条款风险；它也**不提供历史每日时长**，首页不再展示游戏热力图。

豆瓣通过 `DOUBAN_USER_ID` 读取公开的「看过」列表；每条电视剧季记录会补抓该季集数，并按全季集数计入。若列表私密，需要额外设置 `DOUBAN_COOKIE`。豆瓣作为冷启动底稿导入后不再定时读取；后续影音数据由 Trakt 提供。

合并后的影音视图以豆瓣作为冷启动底稿，Trakt 作为 seed 边界后的主数据源，Infuse 在 Trakt 没有覆盖的日期作为本地 backup；Trakt 已有事件的日期优先于 Infuse。

## 各数据源接入

### LeetCode CN

在 `.env` 中填写 `LEETCODE_CN_USERNAME`。同步命令：

```bash
uv run python -m app.cli sync leetcode --all-years
```

如果需要题目难度明细和通过提交时间线，把浏览器中的 `LEETCODE_SESSION` 和 `csrftoken` 填入 `LEETCODE_CN_SESSION` / `LEETCODE_CN_CSRF_TOKEN`，并在力扣个人资料设置里开启「Recent AC Problems and Submission Details」。登录态失效时会自动降级到公开数据，并在看板显示更新提示。

### Duolingo

填写 `DUOLINGO_USERNAME` 后运行：

```bash
uv run python -m app.cli sync duolingo
```

不配置 `DUOLINGO_JWT` 时只能获取公开快照；配置浏览器 JWT 后可以拉取全历史 `xp_summaries`、每日 XP 和学习时长。JWT 过期后需要手动更新。

### Apple Health

可选的历史 workout 导入：从 iPhone「健康」App 导出 `export.zip`，然后导入：

```bash
uv run python -m app.cli import apple_health /path/to/export.zip
```

MyActivityLog 会读取 Apple Health 中已有的 workout，并可以上传单条、某个日期范围或全部 workout。本机接口同时接受单条和批量，所以 workout 历史不需要冷启动：设置 `APPLE_HEALTH_INGEST_TOKEN`，在 App 中填写 Mac 地址和 Token，调用 `POST /api/v1/workouts`。`export.zip` 仍可选用于历史 workout 导入或保留原始归档，不是日常必需。`export.zip` 导入会流式解析并归档到 `data/apple_health/imports/`。每日步数不再采集。

### 抖音

在抖音创作者中心进入 `content/manage`，点击「导出数据」，下载「作品列表导出.xlsx」，然后：

```bash
uv run python -m app.cli import douyin /path/to/作品列表导出.xlsx
```

在 macOS 上还可以使用 `scripts/douyin_daily.py`，通过已登录的本地 Chrome 自动点击导出。首次使用需要：

1. Chrome 登录抖音创作者中心；
2. 下载目录保持在 `~/Downloads`；
3. 打开 Chrome 菜单：查看 → 开发者 → 允许 Apple 事件中的 JavaScript；
4. 运行脚本：

```bash
uv run python scripts/douyin_daily.py
```

### 小红书

在小红书创作服务平台进入「数据看板 → 内容分析」，点击「导出数据」，下载「笔记列表明细表.xlsx」，然后：

```bash
uv run python -m app.cli import xiaohongshu /path/to/笔记列表明细表.xlsx
```

macOS 自动导出脚本是 `scripts/xiaohongshu_daily.py`，点击数据分析页的「导出数据」后自动导入。环境要求与抖音脚本相同。

### DSH Token

如果本机有 `~/.dsh/sessions` 下的 session 日志：

```bash
uv run python -m app.cli sync dsh
```

脚本按 `assistant/message` 的 usage 汇总每日 Token，包含未缓存输入、输出、缓存读取和缓存写入。指标为 `dsh.tokens_daily`。

### Infuse

看板把媒体数据源显示为 **Infuse**。底层持续跟踪由 **Trakt** 负责；macOS Infuse 数据库作为本地 backup。如果之前从未用过 Trakt / Infuse，可以用豆瓣「看过」一次性导入更早的历史；这只是冷启动，不是日常数据源。

连接 Trakt 并授权一次：

```bash
uv run python -m app.cli auth trakt
uv run python -m app.cli sync trakt
```

`auth trakt` 会输出验证 URL 和短代码；Token 写入 `data/trakt/token.json`，权限 `600`，过期后自动刷新。`TRAKT_CLIENT_SECRET` 对 device-code / PKCE 流程可选。

如果豆瓣里有更早的历史，导入一次（先设置 `DOUBAN_USER_ID`）：

```bash
uv run python -m app.cli sync douban
```

可选的本地 Infuse backup：

```bash
uv run python -m app.cli import infuse /path/to/com.firecore.media.meta.db
```

Infuse 数据库位于 `~/Library/Containers/com.firecore.infuse/Data/Library/Preferences/InternalPrefs/com.firecore.media.meta.db`。导入器会复制数据库避开 Infuse 运行中的锁，把快照存到 `data/infuse/imports/`，写入 `infuse.watched` 事件。可选的 LaunchAgent `com.negentropy-log.infuse` 会在每天 23:50 执行同样导入。

合并规则：豆瓣是一次性 seed，Trakt 是 seed 边界之后的主数据，Infuse 在 Trakt 没有覆盖的日期作为 backup。

### Obsidian 看板

设置 `OBSIDIAN_DASHBOARD_PATH` 后，同步成功会自动导出；也可以手动：

```bash
uv run python -m app.cli export obsidian
```

首页现在有「当前 / 温度」两个顶层 tab：温度 tab 把游戏和影音合在一起，用一段 welcome 说明解释多样性与大模型 temperature 的类比。影音使用合并后的 `watching`：一个 Infuse 摘要（今年 / 累计观看时间，以及电影 / 电视剧 / 剧集累计数量）、按天观看内容热力图，以及所有有记录的年份卡（当前为 2019、2020、2023、2024、2025、2026）；年份卡包含观看总时间并可展开该年远程海报墙。豆瓣和 Trakt 海报通过本机 API `/api/v1/media/poster` 代理加载，不把海报文件放进 Vault。游戏使用 `gaming`（摘要显示今年与累计时长、PS 奖杯分档图标 —— 白金 / 金 / 银 / 铜替代总奖杯数、按最近游玩年份的年份卡，年份卡包含总时长和总奖杯，点击展开带封面和奖杯进度的游戏列表）。不在 Vault 里下载海报或游戏封面。

当前 dashboard JSON 为 **v13**。`creation.sources[]` 同时包含抖音和小红书，两者在首页合并为一个 CREATION 卡片，用 tab 切换热力图；另外顶层还有 `health`、`watching`、`gaming`、`dsh_tokens` 和 `alerts[]`。看板前端目前与个人 Obsidian Vault 绑定，不在本仓库中；本仓库负责生成稳定的 JSON。

## 每日定时同步

有两层自动化方式；两层都是可选的，不开启也可以用 CLI 手动执行。

### API 进程内调度

在 `.env` 中设置 `SCHEDULER_ENABLED=true`，并保持 API 进程运行（下面的 API LaunchAgent 会负责常驻）。API 启动时会创建 APScheduler，只注册已经配置好的数据源。

| 任务 | 默认时间 | 何时注册 |
| --- | --- | --- |
| LeetCode CN | 每日 01:00 | 配置了 `LEETCODE_CN_USERNAME` |
| Duolingo | 每日 23:30 | 配置了 `DUOLINGO_USERNAME` |
| DSH Token | 每小时第 7 分钟 | 存在 `~/.dsh/sessions` |
| PSN | 每日 23:55 | 配置了 `PSN_NPSSO` |
| Trakt | 每日 23:45 | `auth trakt` 后存在 `data/trakt/token.json` |

LeetCode / Duolingo 的时间由 `LEETCODE_SYNC_HOUR` / `LEETCODE_SYNC_MINUTE` 和 `DUOLINGO_SYNC_HOUR` / `DUOLINGO_SYNC_MINUTE` 控制；PSN 固定 23:55，DSH 固定每小时第 7 分钟，Trakt 固定 23:45。豆瓣有意不参与定时同步；Apple Health 走推送。设置 `OBSIDIAN_DASHBOARD_PATH` 后，每次成功的 CLI 或定时同步都会自动导出看板 JSON。

### macOS LaunchAgent

使用 `deploy/launchd/` 下的示例来常驻 API、运行 Chrome 导出脚本，以及可选地导入 Infuse。把 `__PROJECT_DIR__` 和 `__HOME__` 替换成绝对路径后加载：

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

- API agent 用 `caffeinate` 保持 uvicorn 常驻；进程内调度器依赖它持续运行。
- 抖音 / 小红书 agent 分别在 23:30 / 23:45 运行，因此需要已登录的图形界面 Chrome，并开启「允许 Apple 事件中的 JavaScript」。
- Infuse agent 可选，23:50 执行一次普通 CLI 导入，不是 API 进程内任务。
- 如果任务已加载，先用 `launchctl bootout gui/$(id -u)/com.negentropy-log.<name>` 卸载，再重新加载。查看状态：`launchctl print gui/$(id -u)/com.negentropy-log.api`。
- API / Infuse 日志在 `data/logs/`；Chrome 脚本日志在 `data/douyin/`、`data/xiaohongshu/`。

示例文件：

- `deploy/launchd/com.negentropy-log.api.plist.example`
- `deploy/launchd/com.negentropy-log.douyin.plist.example`
- `deploy/launchd/com.negentropy-log.xiaohongshu.plist.example`
- `deploy/launchd/com.negentropy-log.infuse.plist.example`

## API 与安全

常用接口：

```bash
curl 'http://127.0.0.1:8000/api/v1/summary?from=2026-12-01&to=2026-12-19'
curl 'http://127.0.0.1:8000/api/v1/metrics?metric=leetcode.daily_submissions'
curl 'http://127.0.0.1:8000/api/v1/events?kind=leetcode.accepted_submission'
curl 'http://127.0.0.1:8000/api/v1/duolingo/yearly?year=2026'
```

本项目默认只在本机使用。用 `--host 0.0.0.0` 暴露到局域网时，非回环客户端只能访问 `/api/v1/ingest/`、`/api/v1/workouts` 和 `/api/health`；写入和 workout 列表接口需要 `X-Ingest-Token` 或 `X-API-Key`。

## 隐私

- `.env`、`data/`、SQLite 数据库、原始导出、日志和 Chrome 自动化文件都在 `.gitignore` 中。
- 仓库不包含任何个人学习记录、健康数据、作品导出或 DSH 使用数据。
- 自动脚本只操作你已登录的本地 Chrome，不把 Cookie 保存到代码仓库。
- 请注意：`data/negentropy_log.db` 和原始导出文件属于个人数据，不要强制提交到 Git。

## 项目结构

```text
app/
  connectors/       数据源连接器与规范化
  services/         同步、导入、派生指标、看板导出
  api/              FastAPI 路由
  metrics/          指标注册表
scripts/            Chrome 自动导出脚本
tests/              单元测试与 fixtures
migrations/         Alembic 迁移
deploy/launchd/     LaunchAgent 示例
```

仓库内保留 `README.md`、`README.zh-CN.md`、`CHANGELOG.md`、`AGENTS.md`；更详细的设计与运维文档保存在私人 Obsidian Vault，不随仓库发布。

## 测试与检查

```bash
uv run pytest
uv run ruff check app tests migrations
uv run alembic check
```

当前 **64 项测试通过**。连接器测试使用 `tests/fixtures/` 的合成数据，不访问真实平台。

## 已知限制

- LeetCode / Duolingo 使用的是非官方接口，页面或字段可能变化；JWT / 登录态过期后需要更新。
- Apple Health 只采集 workout；每日步数、睡眠、活动能量、静息心率等尚未接入。
- 抖音 / 小红书没有开放平台 OAuth，自动同步依赖官方导出的 xlsx；Chrome 自动脚本仅支持 macOS，且依赖已登录的 Chrome 和 Apple Events JavaScript。
- 抖音只有作品导出里的「粉丝增量」，没有当前总粉丝数；播放量按上传日汇总，不是按日新增播放。小红书官方导出没有笔记 ID。
- DSH Token 是本机 session 统计，不代表 DeepSeek 账单。
- 完整前端页面和除 ingest / workout 兼容接口之外的 API 鉴权尚未实现。
