# 熵减日志 · negentropy-log

**简体中文** | [English](README.md)

> 热力学第二定律告诉我们：没有能量的持续注入，系统终将分崩离析。
> 人生不是贪心游戏，不是每一步都选眼前的最大收益；它更像一个长期游戏，玩得越久，收益越大。

`negentropy-log` 是一个本地优先的个人数据采集与回顾系统。它把分散在不同 App 里的学习、健康、内容创作和 AI 使用记录统一收集、归一化，再导出成一份可查询的数据集和 Obsidian 看板。

这个项目不是为了追求一次性的“最优解”。它想解决的是更长期的问题：**降低持续记录的成本，让每天的小行动可以复利。**

![熵减日志看板](assets/dashboard.png)

## 支持的数据源

| 数据源 | 接入内容 | 获取方式 | 自动同步 |
| --- | --- | --- | --- |
| **LeetCode CN（力扣）** | 公开资料、通过题目数、提交数、每日提交日历、streak；可选登录态题目与提交明细 | 公开接口 + 可选登录 Cookie | API 进程每日同步 |
| **Duolingo** | 公开资料、累计 XP、streak、课程；可选 JWT 历史每日 XP / 学习时长 | 公开接口 + 可选 JWT | API 进程每日同步 |
| **Apple Health** | 每日步数、workout、运动时长、热量 | 历史 `export.zip` 导入；日常 workout 可走 MyActivityLog / 通用 ingest | 第三方 App 可推送到本机 API |
| **抖音** | 作品发布时间、标题、体裁、审核状态、播放、点赞、粉丝增量等 | 创作者中心 `content/manage` 导出的「作品列表导出.xlsx」 | 可选：本地 Chrome 脚本每日导出 |
| **小红书** | 笔记发布时间、标题、体裁、观看、曝光、点赞、收藏、分享、涨粉等 | 创作服务平台「数据看板 → 内容分析」导出的「笔记列表明细表.xlsx」 | 可选：本地 Chrome 脚本每日导出 |
| **DSH（DeepSeek Harness）** | 本机 session 的每日 Token usage（未缓存输入、输出、缓存读取、缓存写入） | 读取 `~/.dsh/sessions` 下的 session 日志 | API 进程每小时同步（存在 session 日志时才启用） |
| **Infuse（macOS 历史）** | 已看电影 / 剧集，以及元数据中保留的已删除记录 | 读取本机 `com.firecore.media.meta.db` | 手动 / 可重复 CLI 导入 |
| **PlayStation Network** | 奖杯等级与数量、累计游戏时长、最近游玩、单游戏时长 | NPSSO Cookie；首次换取本机 refresh-token 缓存 | 配置且开启调度器后每日 23:55 |
| **豆瓣** | 看过的电影和电视剧季；评分、标签、标记时间、海报；看过的电视剧季按全季集数计入 | 通过豆瓣数字用户 ID 读取公开「看过」列表；私密列表可加 Cookie | 仅冷启动导入，不自动同步 |

## 它能做什么

- **采集到入库**：连接器 / 导入器 → `raw_record` → 规范化 → `metric_point` / `activity_event`。
- **幂等**：唯一约束 + UPSERT；重复同步不会产生重复记录；原始数据可重放。
- **查询**：FastAPI 提供数据源状态、指标序列、区间汇总、事件时间线等接口。
- **长期统计**：LeetCode / Duolingo 年度活跃、streak、年度总量；Apple Health 运动概览；抖音 / 小红书按发布日汇总的观看量热力图。
- **Obsidian 看板**：学习/健康热力图、DSH Token 本周折线、抖音与小红书合并的 CREATION 发布日历、本周时间网格和今日待办。
- **自动同步**：API 内置 APScheduler；抖音 / 小红书另提供 macOS Chrome 自动导出脚本。

## 数据流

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

## 快速开始

需要 Python **3.12+** 和 [uv](https://docs.astral.sh/uv/)。

```bash
git clone https://github.com/your-name/negentropy-log.git
cd negentropy-log

uv sync
cp .env.example .env
# 编辑 .env：至少填写 LEETCODE_CN_USERNAME 或 DUOLINGO_USERNAME

uv run python -m app.cli init-db

# 学习数据
uv run python -m app.cli sync leetcode --all-years
uv run python -m app.cli sync duolingo

# 可选：DSH Token（本机没有 DSH session 日志时会报错）
uv run python -m app.cli sync dsh

# 可选：PlayStation 奖杯与游戏时长
# uv run python -m app.cli sync psn

# 可选：豆瓣电影 / 剧集
# uv run python -m app.cli sync douban

# Apple Health / 抖音 / 小红书：拿到导出文件后导入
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
| `OBSIDIAN_DASHBOARD_PATH` | 空 | 看板 JSON 输出路径；填写后同步成功就自动导出 |
| `APPLE_HEALTH_INGEST_TOKEN` | 空 | Apple Health / workout 推送鉴权 Token；为空时相关接口关闭 |
| `SCHEDULER_ENABLED` | `false` | 是否由 API 进程启动定时同步 |
| `LEETCODE_SYNC_HOUR` / `LEETCODE_SYNC_MINUTE` | `1` / `0` | 力扣每日同步时间 |
| `DUOLINGO_SYNC_HOUR` / `DUOLINGO_SYNC_MINUTE` | `23` / `30` | Duolingo 每日同步时间 |

DSH Token 没有账号配置：它读取当前用户的 `~/.dsh/sessions`，存在 session 日志时 API 进程每小时第 7 分钟同步。Token 总量包含缓存读取，不能当作 DeepSeek 账单。

PSN 只需要 `PSN_NPSSO`。首次使用会换取本机 refresh-token 缓存，写入 `data/psn/` 且权限为 `600`；后续同步复用并自动刷新。PSN 是只读的非公开接口，存在接口变更和平台使用条款风险；它也**不提供历史每日时长**。首页历史部分用「最近游玩日」热力图兜底，并从首次快照（2026-12-24）开始记录真正的每日增量，后续同步逐步补齐。

豆瓣通过 `DOUBAN_USER_ID` 读取公开的「看过」列表；每条电视剧季记录会补抓该季集数，并按全季集数计入。若列表私密，需要额外设置 `DOUBAN_COOKIE`。豆瓣作为冷启动底稿导入后不再定时读取；后续影音数据预期由 Trakt 提供。

合并后的影音视图以豆瓣历史为底稿，再追加比豆瓣最后观看日期更新的 Infuse 记录，避免重复计数；后续 Trakt 事件也会沿同一条合并路径进入。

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

从 iPhone「健康」App 导出 `export.zip`，然后导入：

```bash
uv run python -m app.cli import apple_health /path/to/export.zip
```

历史导出会流式解析并归档到 `data/apple_health/imports/`。日常 workout 可以通过 MyActivityLog 免费 App 推送到本机 API：设置 `APPLE_HEALTH_INGEST_TOKEN`，在 App 中填写 Mac 地址和 Token；接口为 `POST /api/v1/workouts`。步数目前仍需要 `export.zip` 导入。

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

### Obsidian 看板

设置 `OBSIDIAN_DASHBOARD_PATH` 后，同步成功会自动导出；也可以手动：

```bash
uv run python -m app.cli export obsidian
```

首页现在有「当前 / 温度」两个顶层 tab：温度 tab 把游戏和影音合在一起，用一段 welcome 说明解释多样性与大模型 temperature 的类比。影音使用合并后的 `watching`：一个 Infuse 摘要（电影 / 电视剧 / 剧集数量 + 总观看时间）、按天观看内容热力图，以及所有有记录的年份卡（当前为 2019、2020、2023、2024、2025、2026）；年份卡包含观看总时间并可展开该年远程海报墙。豆瓣海报需要 Referer，因此首页通过本机 API `/api/v1/media/poster` 代理加载，不把海报文件放进 Vault。游戏使用 `gaming`（PS 奖杯图标、时长、最近游玩日热力图兜底、按最近游玩年份的年份卡，年份卡包含总时长和总奖杯，点击展开带封面和奖杯进度的游戏列表）。不在 Vault 里下载海报或游戏封面。

当前 dashboard JSON 为 **v13**。`creation.sources[]` 同时包含抖音和小红书，两者在首页合并为一个 CREATION 卡片，用 tab 切换热力图；另外顶层还有 `health`、`watching`、`gaming`、`dsh_tokens` 和 `alerts[]`。看板前端目前与个人 Obsidian Vault 绑定，不在本仓库中；本仓库负责生成稳定的 JSON。

## 自动同步

- API 进程内置 APScheduler；设置 `SCHEDULER_ENABLED=true` 后启用。
- LeetCode / Duolingo 按 `.env` 中的时间同步。
- DSH Token 每小时第 7 分钟同步（需要存在 `~/.dsh/sessions`）。
- PSN 在配置 `PSN_NPSSO` 后每天 23:55 同步。
- 抖音 / 小红书需要本机 Chrome 自动导出时，可用 `deploy/launchd/` 下的示例 LaunchAgent；把 `__PROJECT_DIR__` 和 `__HOME__` 替换成绝对路径后放到 `~/Library/LaunchAgents/`。

示例文件：

- `deploy/launchd/com.negentropy-log.api.plist.example`
- `deploy/launchd/com.negentropy-log.douyin.plist.example`
- `deploy/launchd/com.negentropy-log.xiaohongshu.plist.example`

启动前请先创建日志目录：

```bash
mkdir -p data/logs
```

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

当前 **61 项测试通过**。连接器测试使用 `tests/fixtures/` 的合成数据，不访问真实平台。

## 已知限制

- LeetCode / Duolingo 使用的是非官方接口，页面或字段可能变化；JWT / 登录态过期后需要更新。
- Apple Health 目前只接入每日步数与 workout；睡眠、活动能量、静息心率等尚未接入。
- 抖音 / 小红书没有开放平台 OAuth，自动同步依赖官方导出的 xlsx；Chrome 自动脚本仅支持 macOS，且依赖已登录的 Chrome 和 Apple Events JavaScript。
- 抖音只有作品导出里的「粉丝增量」，没有当前总粉丝数；播放量按上传日汇总，不是按日新增播放。小红书官方导出没有笔记 ID。
- DSH Token 是本机 session 统计，不代表 DeepSeek 账单。
- 完整前端页面和除 ingest / workout 兼容接口之外的 API 鉴权尚未实现。
