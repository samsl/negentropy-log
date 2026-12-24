# AGENTS.md — negentropy-log 仓库约定

> 给 AI Agent 和协作者的仓库内说明。项目详细设计、代码库状态与后续计划在 Obsidian Vault：
> `项目/negentropy-log/`（私人 Obsidian Vault，不随本仓库提交）

## 文档规则

- 仓库内**只保留**以下 Markdown 文件：`README.md`、`README.zh-CN.md`（本地化 README）、`CHANGELOG.md`、`LICENSE`（如有）、`AGENTS.md`。
- 其余 Markdown（设计文档、调研笔记、会议记录、验收记录）**一律写入 Vault**，不在仓库中新建 `.md`。
- 更新项目文档时直接写 Vault 的 `项目/negentropy-log/`，并同步更新 Vault 的 `wiki/index.md`、`wiki/log.md`。
- 行为、结构或配置变化时，同步更新 [[项目/negentropy-log/negentropy-log-代码库状态|代码库状态]]，并在本仓库 `CHANGELOG.md` 记一笔。

## 目录与职责

- `app/connectors/leetcode_cn.py`：力扣 CN 的两个公开 GraphQL 路径、可选登录态 history 查询、原始信封、规范化纯函数。
- `app/connectors/duolingo.py`：Duolingo 公开资料 + JWT xp_summaries 历史接口、原始信封、规范化纯函数。
- `app/connectors/apple_health.py`：Apple Health `export.zip` / `export.xml` 的 workout 解析与规范化（不再采集每日步数）。
- `app/connectors/douyin.py`：抖音创作者中心「作品列表导出.xlsx」解析；`douyin.video_published` 事件规范化。
- `app/connectors/xiaohongshu.py`：小红书创作服务平台「笔记列表明细表.xlsx」解析；`xiaohongshu.note_published` 事件规范化。
- `app/connectors/dsh.py`：读取本机 `~/.dsh/sessions/**/session.v*.jsonl.zstd`，按日期汇总 DSH assistant token usage，输出 `dsh.tokens_daily`。
- `app/connectors/xlsx.py`：抖音 / 小红书共用的标准库 XLSX 读取（sharedStrings + inlineStr）。
- `app/connectors/infuse.py`：读取 macOS Infuse 数据库的已看文件与元数据记录，生成 `infuse.watched` 事件。
- `app/connectors/psn.py`：PSN NPSSO 认证、refresh-token 本机缓存、奖杯 / 时长 / 最近游玩采集与规范化。
- `app/connectors/trakt.py`：Trakt OAuth device-code 授权、token 刷新与本机缓存、电影 / 剧集历史规范化。
- `app/connectors/douban.py`：豆瓣公开「看过」列表、电视剧季集数补全与规范化；电视剧按整季集数计入。
- `deploy/launchd/`：不含个人信息的 LaunchAgent 示例（`__PROJECT_DIR__` / `__HOME__` 占位符）。
- `app/services/ingestion.py`：唯一入库通道；先提交 raw，再规范化并 UPSERT facts。
- `app/services/sync.py`：多数据源同步编排、`sync_run`、失败留痕、来源分发。
- `app/services/apple_health_import.py`：原始 `export.zip` 归档、按月 raw 分片，以及 Apple Health 导入编排。
- `app/services/derived.py`：派生指标；无 JWT 历史时由 total XP 快照推导 `duolingo.xp_daily`，不覆盖权威历史。
- `app/services/duolingo_report.py`：Duolingo 年度打卡统计（活跃天数、XP、时长、连续天数、月度明细）。
- `app/services/obsidian_export.py`：把 LeetCode / Duolingo 学习数据、Apple Health 运动汇总、抖音 / 小红书发布数据与 DSH 本周 Token 消耗导出成 Obsidian 首页看板 JSON（v13，学习在 `sources[]`（含 `year_total` / `year_solved` / `lifetime`，常驻摘要优先展示今年与累计）；影音 / 游戏摘要也展示今年与累计，健康在顶层 `health`，`health.heatmap` 为运动分钟数，`days[].workouts` 为运动类型 / 时间 / 热量明细，`workouts.average_energy_kcal` 为平均每次运动热量，`health.lifetime` 为历史运动总量，顶层 `creation.sources[]` 同时保存抖音和小红书两个来源（播放 / 粉丝增量 / 观看 / 点赞 / 收藏 / 涨粉 / 每天观看量和作品或笔记明细），顶层 `watching` 是合并后的影音数据：豆瓣为冷启动底稿、Trakt 为 seed 边界后的主数据、Infuse 在 Trakt 未覆盖日期作为 backup；保存电影 / 电视剧 / 剧集数量、总观看时长、按天观看内容、各年份卡（含观看时长）/ 海报墙数据，顶层 `gaming` 保存 PSN 奖杯分档 / 时长 / 最近游玩、按最近游玩年份且含年度时长 / 奖杯的游戏列表，顶层 `dsh_tokens` 保存本周 Token 折线数据，顶层 `alerts[]` 保存 token 过期告警）。
- `app/services/apple_health_push.py`：Apple Health workout 推送的入库编排；支持单个 / 批量，构建 raw 信封后复用 `sync_connector`，成功后刷新看板。
- `app/services/douyin_import.py`：抖音 xlsx 归档、解析与导入编排；导入成功后自动刷新看板。
- `app/services/xiaohongshu_import.py`：小红书 xlsx 归档、解析与导入编排。
- `app/services/infuse_import.py`：Infuse 数据库快照归档与导入编排。
- `scripts/douyin_daily.py`：macOS 上通过 AppleScript 控制本机 Chrome，在 `content/manage` 点「导出数据」并调用导入；使用独立 Chrome 窗口，不保存 Cookie。
- `scripts/xiaohongshu_daily.py`：macOS 上通过 AppleScript 控制本机 Chrome，在 `statistics/data-analysis` 点「导出数据」并调用导入；使用独立 Chrome 窗口，不保存 Cookie。
- `app/api/v1/ingest.py`：带 `X-Ingest-Token` 的通用 workout ingest 接口。
- `app/api/v1/media.py`：本机海报代理，仅允许豆瓣 / Trakt 图片域名，按来源带 Referer 拉取并内存缓存。
- `app/api/v1/myactivitylog.py`：MyActivityLog 兼容接口 `POST/GET /api/v1/workouts`（`X-API-Key`）和 `/api/health`；免费 App 可把 Apple Health workout 同步到本机。
- `app/api/v1/`：FastAPI 路由；`metrics.py` 同时提供 `/metrics` 与 `/summary`。
- `app/metrics/registry.py`：指标字典（名称、单位、聚合方式、说明）。
- `app/models.py`：`source_account` / `sync_run` / `raw_record` / `metric_point` / `activity_event`。
- `app/cli.py`：`init-db` / `auth trakt` / `sync`（`leetcode` / `duolingo` / `dsh` / `psn` / `douban` / `trakt`）/ `import apple_health` / `import douyin` / `import xiaohongshu` / `import infuse` / `replay` / `report` / `export`。
- `migrations/`：Alembic；当前版本 `4c594eb0ecb0`。
- `app/scheduler.py`：按数据源配置的同步任务；LeetCode / Duolingo 每天 12:00，DSH Token 每小时第 7 分钟；PSN 每天 23:55；Trakt 有 token 后每天 23:45；豆瓣已改为冷启动手动导入，不再定时。
- `tests/`：fixture + MockTransport；不访问真实平台接口。

## 业务约束

1. **力扣 CN**：公开数据用 `/graphql/` 查资料、题目进度、提交统计，`/graphql/noj-go/` 查提交日历、最近通过、语言统计；两个端点不要混用。若配置 `LEETCODE_CN_SESSION` + `LEETCODE_CN_CSRF_TOKEN`，再通过 `/graphql/` 拉已解题列表（含难度）与提交明细，用于每日题名 / 难度。`--all-years` 会回填历年提交明细。
2. **Duolingo 公开资料 + 可选登录态历史**：公开资料用 `GET https://www.duolingo.com/2017-06-30/users?username=<name>`（不要传 `fields`，实测会返回空对象）；若 `.env` 配置了 `DUOLINGO_JWT`，再请求 `/2017-06-30/users/{id}/xp_summaries` 拉全历史每日 XP（`xp_summaries` 是权威数据）。
3. **不保存登录态 / cookie 到仓库或日志**；Cookie / JWT 只从 `.env` 读取并作为请求凭证使用。力扣 session 或 Duolingo JWT 失效时，连接器捕获 `ConnectorAuthError`，继续采集公开数据，并在 `meta.auth_status=expired`、`meta.auth_error` 中保留原因；不能伪装成历史明细已更新。新同步成功后 `auth_status` 会恢复为 `ok`。首页会从看板 `alerts[]` 显示更新 token 提示；只有公开数据也失败时才让同步失败。
4. **Apple Health**：workout 可直接由 MyActivityLog App 读取并上传（单条 / 日期范围 / 全部，接口接受批量），不算冷启动；`export.zip` 人工导入是可选的，只保留历史 workout / 原始归档。日常 workout 也可用通用 workout ingest。workout 的统一外部键按 `normalized activity_type + 开始时间 + 结束时间` 的 SHA-256 生成（`workout_external_key`），XML 历史、通用推送和 MyActivityLog 共用；推送时会按同类型 + ±5 秒容差匹配已有事件并用 `external_key_override` 复用旧 key（覆盖 App / XML 的 1 秒级时间差）；`hiit` 等别名要映射到 HealthKit 类型；UUID 保存在 `details.source_uuid`。只采集 workout，步数不再采集；用 SAX 流式读取，不把整棵 XML 树放进内存。原始导出归档在 `data/apple_health/imports/`。workout 全量存事件并保留来源，能量 / 距离同时支持 Workout 属性和 WorkoutStatistics；暂不处理步数、睡眠 / 活动能量 / 静息心率。
5. **指标口径**：`leetcode.solved_total`（唯一通过题目数，gauge）与 `leetcode.accepted_submissions_total` / `leetcode.total_submissions_total`（提交次数，gauge）不可混用；`leetcode.daily_submissions` 是 flow。Duolingo 的 `duolingo.xp_daily` 有 JWT 历史时来自 `xp_summaries`（`details.derived=false`），无历史时才由 `total_xp` 快照推导（`details.derived=true`）；推导值不能覆盖权威值。
6. **日期**：时间点用 UTC，按天统计用 `local_date`（`TIMEZONE`，默认 `Asia/Shanghai`）；SQLite 没有原生时区类型，应用层保证 UTC。
7. **幂等**：依赖唯一约束 + UPSERT；raw 在规范化之前提交，解析失败可重放；不要再写一套独立入库逻辑。
8. **隐私**：不要提交 `.env`、cookie、token 或真实健康数据。API 默认只应在本机使用；启动在 `0.0.0.0` 时，中间件只允许非回环客户端访问 `/api/v1/ingest/`、`/api/v1/workouts`、`/api/health`；写入和 workout 列表接口需 `X-Ingest-Token` / `X-API-Key`。`APPLE_HEALTH_INGEST_TOKEN` 当前可读 `/api/v1/workouts` 列表，但读不到其他来源数据。
9. **接口非官方**：字段或路径变化时更新 connector + fixture，失败会写入 `sync_run.error`，不要让游标盲目前进。
10. **抖音作品**：从创作者中心 `content/manage` 页面导出的「作品列表导出.xlsx」导入，不走开放平台 OAuth；按发布时间作为稳定外部键，重复导入同一视频应更新事件而不是新增；完整标题保留在 `details.title_full`，事件标题只用首行摘要；原始 xlsx 归档在 `data/douyin/imports/`。卡片为白底 / 黑色边框 / 黑色热力色块，显示播放总量和「粉丝增量」（导出文件没有当前总粉丝数），播放量按上传日汇总的是视频当前累计播放，不是按播放发生日拆分的增量。每日自动化走 `scripts/douyin_daily.py`，在 `content/manage` 点击「导出数据」；依赖本机 Chrome 已登录和「查看 → 开发者 → 允许 Apple 事件中的 JavaScript」；脚本会创建 / 关闭独立窗口，失败只写日志。
11. **Klomimory 单词复习**：LEARNING 卡片直接从插件 `settings.activityLog` 的 `cardsReviewed` 读取每日复习数，不写入 dashboard JSON；原 WORD REVIEW 卡片已移除，来源使用插件 brain 图标和紫色品牌色。
12. **小红书笔记**：官方导出表头在第 2 行，字符串为 inlineStr；没有官方笔记 ID / 链接，外部键使用「标题 + 发布时间」的 SHA-256，增强导出带「笔记ID」时优先用它。事件 kind 为 `xiaohongshu.note_published`，原始 xlsx 归档到 `data/xiaohongshu/imports/`；手工导入和 `scripts/xiaohongshu_daily.py` 每日自动导出均已接入（23:45）；首页 CREATION 与抖音合并为一张卡片，用 tab 切换两个来源的热力图。
13. **DSH Token**：读取本机 DSH session 日志的 `assistant/message` 事件 usage，按 `TIMEZONE` 汇总到 `dsh.tokens_daily`；总量包含未缓存输入 / 输出 / 缓存读取 / 缓存写入，不能当作 DeepSeek 账单。首页 DSH 状态卡只展示当前周 7 天折线图，以 dashboard JSON 中的 `dsh_tokens` 提供，API 进程每小时同步。

## 常用命令

```bash
cd /path/to/negentropy-log

uv sync
uv run python -m app.cli init-db
uv run python -m app.cli sync leetcode --all-years
uv run python -m app.cli sync duolingo
uv run python -m app.cli import apple_health /path/to/export.zip
uv run python -m app.cli import douyin /path/to/作品列表导出.xlsx
uv run python -m app.cli report duolingo --year 2026
uv run python -m app.cli export obsidian
uv run uvicorn app.main:app --reload

uv run pytest
uv run ruff check app tests migrations
uv run alembic check
```

- `.env` 设置 `LEETCODE_CN_USERNAME`；要题目 / 难度明细时加 `LEETCODE_CN_SESSION`、`LEETCODE_CN_CSRF_TOKEN`；Duolingo 设置 `DUOLINGO_USERNAME`，要年度历史统计时再加 `DUOLINGO_JWT`；设置 `OBSIDIAN_DASHBOARD_PATH` 后同步成功会自动导出首页看板 JSON。Apple Health 历史导入路径作为 CLI 参数传入；MyActivityLog / 其他推送使用 `APPLE_HEALTH_INGEST_TOKEN`（为空则接口关闭）。模板是 `.env.example`，凭证和真实健康导出不要提交。
- 当前仓库已初始化 Git 并完成首次提交；尚未添加 `LICENSE`，是否开源授权由项目所有者决定。

## 当前阶段

- P0 / P1 已实现（LeetCode CN 竖切片），并已接入 Duolingo 公开资料与 JWT 历史（`xp_summaries`），支持年度打卡统计。
- 已接入 LeetCode 登录态历史：已解题列表（难度）、当前年通过提交明细（题目 / 难度）；首页 LEARNING 卡片用 icon tab 切换热力图，顶部常驻 LeetCode / Duolingo / Klomimory 总览；LeetCode 悬停展示题目与难度，Duolingo 只展示日期和学习时间。
- 已实现 Apple Health 的 workout 事件导入；原始导出归档、按月 raw 分片、幂等导入与测试。已用真实导出验证导入与归档；首页 HEALTH 卡片展示红色运动时长热力图与 workout 概览；悬停逐条显示运动类型 / 开始时间 / 时长 / 卡路里，学习卡片边框随 tab 切换品牌色，DSH WEB 卡片使用 DeepSeek logo 与品牌蓝；睡眠 / 活动能量 / 静息心率未做。
- 已实现 LeetCode / Duolingo 登录态过期时的公开数据降级与首页 token 告警；每日自动同步可通过 `.env` 开启（示例 LaunchAgent 常驻 API，`caffeinate` 防止空转休眠）；新增 MyActivityLog 兼容接口、通用 workout 推送接口与 token 校验；抖音作品列表 xlsx 导入、CREATION 播放量 / 粉丝增量 / 白底黑边黑块主题、每日 `content/manage` Chrome 自动导出（23:30）已接入并实跑成功；小红书官方 xlsx 导入、与抖音合并的首页 CREATION 卡片及每日 Chrome 自动导出（23:45）已接入并实跑成功；Infuse macOS 历史数据库导入（101 条文件观看 + 1 条元数据旧记录）、豆瓣看过历史导入（415 部电影 / 31 部剧 / 680 集）、首页「当前 / 温度」顶层 tab（游戏与影音合并）、PSN 游戏卡片 / 年份卡 / 游戏列表（奖杯分档图标替代总奖杯数，游戏热力图已移除）、合并影音（豆瓣冷启动 + Trakt 主 + Infuse backup）、全部年份卡 / 海报墙已接入；DSH Token 每小时同步接入 `dsh.tokens_daily`，首页 DSH 状态卡内嵌紧凑版本周折线图；LEARNING 已合并 Klomimory 词卡复习（读取插件 activityLog，旧 WORD REVIEW 卡片移除）；UPNEXT 改为飞书式 7 天时间网格（任务无时间时按渠道默认，当天列高亮），CALENDAR / SHORTCUTS 卡片已移除；步数不再采集；当前测试 **64 项通过**。
- 未实现：Apple Health 睡眠 / 活动能量 / 静息心率、抖音开放平台 OAuth、当前总粉丝数（仅粉丝增量）、完整前端、其他设备推送、除 ingest 外的 API 鉴权；每日抖音自动导出需要 Chrome 一次性开启 Apple Events JavaScript。
- 下一步与风险见 Vault 的 `negentropy-log-代码库状态.md`。
