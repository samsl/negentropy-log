# Changelog

本项目按日期记录用户可见的变更；详细设计与代码库状态见 Obsidian Vault（`项目/negentropy-log/`）。

## 2026-12-19

### 第一期：LeetCode CN 竖切片

- 搭建 FastAPI + SQLite（SQLAlchemy 2 + Alembic）项目骨架，启用 WAL / busy_timeout，提供 Alembic 初始迁移。
- 新增 LeetCode CN 公开数据连接器：
  - `/graphql/`：公开资料、唯一通过题目数、接受 / 总提交次数；
  - `/graphql/noj-go/`：提交日历、当前 streak、最近通过的提交；
  - 支持当前年同步与 `--all-years` 历年提交日历回填。
- 新增统一入库链路：先保存 `raw_record`，再规范化到 `metric_point` / `activity_event`；唯一约束 + UPSERT，重复同步幂等；解析失败后可用 `replay` 重放。
- 新增 5 个力扣指标 + 最近通过事件；区分 flow（每日提交）与 gauge（累计快照 / streak）。
- 新增 API：`/healthz`、`/api/v1/sources`、`/api/v1/sources/{source}/sync`、`/api/v1/sync-runs`、`/api/v1/metrics`、`/api/v1/summary`、`/api/v1/events`、`/api/v1/meta/metrics`。
- 新增 CLI：`init-db`、`sync leetcode [--all-years]`、`replay`；提供可选进程内 APScheduler（默认关闭）。
- 新增测试：规范化、连接器端点、同步幂等 / 失败留痕、API；第一版完成时 **20 项全部通过**。
- 文档收敛：设计文档迁入 Obsidian Vault 的 `项目/negentropy-log/`；仓库内只保留 `README.md`、`CHANGELOG.md`、`AGENTS.md`。
- 第一版尚未实现：Duolingo、Apple Health、抖音 / 小红书、前端、设备推送、API 鉴权；仓库未初始化 git，未添加 `LICENSE`。

### Duolingo 公开数据接入

- 新增 Duolingo 公开接口连接器：`GET https://www.duolingo.com/2017-06-30/users?username=<name>`，获取当前总 XP、streak、课程明细；不保存登录态，不传 `fields` 参数。
- 新增 3 个 Duolingo 指标：`duolingo.total_xp`（gauge）、`duolingo.current_streak`（gauge）、`duolingo.xp_daily`（flow，由相邻两天的总 XP 快照差值推导，`details.derived=true`）。
- 同步编排重构为多数据源通用实现：`app/services/sync.py` 统一处理 source / 账号 / sync_run / raw / 规范化 / 派生指标；`--all-years` 仅 LeetCode 生效。
- API `POST /api/v1/sources/{source}/sync` 支持 `leetcode` / `duolingo`，补充 400（选项不适用）、409（用户名未配置）等错误映射；CLI 支持 `sync duolingo` 和 `replay --source duolingo`。
- 调度按来源分别创建任务：LeetCode 默认 01:00，Duolingo 默认 23:30（晚间同步更利于按天推导 XP）。
- 新增 `.env.example` 配置：`DUOLINGO_USERNAME`、`DUOLINGO_TIMEOUT`、`DUOLINGO_SYNC_HOUR`、`DUOLINGO_SYNC_MINUTE`。
- 新增 Duolingo 连接器、规范化、每日 XP 推导与 API 测试；当前测试 **29 项全部通过**。

## 2026-12-21

### Duolingo 历史打卡与年度统计

- 支持可选 `DUOLINGO_JWT`：配置后拉取 `GET /2017-06-30/users/{id}/xp_summaries?startDate=1970-01-01`，获取全历史每日 XP、学习时长、session 数与 streak 信息；未配置 JWT 时继续用公开快照与推导值。
- `xp_summaries` 的每日值写入 `duolingo.xp_daily`（`details.derived=false`, `details.source=xp_summaries`）；快照推导值（`derived=true`）不会再覆盖权威历史。
- 新增年度统计服务与接口 `GET /api/v1/duolingo/yearly?year=YYYY`：活跃天数、streak 延长天数、总 XP、sessions、学习分钟、当前 streak、年内最长连续、首末活跃日与月度明细。
- 新增 CLI：`report duolingo --year 2026`。
- 补充 JWT / 历史解析 / 权威优先级 / 年度报告 API 测试；当前测试 **35 项全部通过**。

### Obsidian 首页看板与数据导出

- 新增 `app/services/obsidian_export.py`：按年输出 LeetCode / Duolingo 每日值、当前 streak、年度活跃天数、总提交 / 总 XP 与累计指标，写入 Vault 的 `项目/negentropy-log/data/negentropy-dashboard.json`。
- 新增配置 `OBSIDIAN_DASHBOARD_PATH` 与 CLI `export obsidian [--year]`；`sync` 成功后配置了路径会自动刷新导出，失败不会影响主数据同步。
- Obsidian `首页.md` 新增全宽 LEARNING 卡片：两个来源的年度热力图（按月、未来日标注）、当前连续天数、年度活跃 / 总量、累计统计与刷新按钮。
- 补充导出服务和同步后自动导出测试；当前测试 **38 项全部通过**。
- 热力图单元格由原生 `title` 改为自定义 hover / 点击 tooltip，避免 Obsidian 中悬停不显示；增加日期与数值提示。

### LeetCode 题目明细与看板 v2

- 支持可选 LeetCode 登录态：读取 `LEETCODE_CN_SESSION` + `LEETCODE_CN_CSRF_TOKEN`，校验登录用户后拉取 `userProgressQuestionList`（已解题 / 难度）与 `submissionList`（当前年通过提交、题目、时间；`--all-years` 回填历年）。
- 通过提交事件补充难度、题号、slug、语言；当前年通过记录与活跃日可从事件时间线查询。
- 看板导出升级为 v2：每日记录增加 `active` 与 LeetCode `problems`（题目名 / 难度 / slug），source 增加 `difficulty`；Duolingo 每日值改为学习分钟，并移除首页 XP / 课程展示。
- `首页.md` LEARNING 卡片改为图标 tab 切换两个热力图；顶部常驻双源总览（当前 streak、年度活跃、总量、LeetCode 难度、Duolingo 累计学习时间）。LeetCode 悬停显示通过题目及难度，Duolingo 悬停只显示日期与学习时间。
- 新增 LeetCode 登录态 / 题目明细与看板 v2 测试；当前测试 **39 项全部通过**。

### Apple Health 导出导入

- 新增 `app/connectors/apple_health.py`：用 SAX 流式解析 Apple Health `export.zip` / `export.xml`，按月份生成 raw 分片；每日步数按 iPhone 优先、缺 iPhone 时取当日最多其他来源，workout 存事件（类型、时间、时长、热量、距离、来源）。
- 新增 `apple_health.steps_daily` 指标和 `apple_health.workout` 事件；新增 CLI `import apple_health <path>`，支持 `--archive-dir`；原始导出按内容哈希归档到 `data/apple_health/imports/`。
- Apple Health 导入复用 `sync_connector` / `ingestion`，状态、raw、指标和事件幂等；API 触发同步时提示改用 CLI 导入。首页暂未接入 Apple Health。
- 补充 XML/ZIP 解析、来源选择、workout 规范化、归档、幂等导入和错误用例；当前测试 **43 项全部通过**。
- 解析器 v2 增加 `WorkoutStatistics` 的活动能量 / 距离兜底、`HKWorkoutActivityTypeJumpRope` 映射，并对 raw 重放增加按写入顺序的确定性。
- 已用真实 Apple Health 导出验证导入、归档和按天汇总；原始健康数据只保存在本地。

### Obsidian HEALTH 卡片与品牌色热力图

- 看板导出升级到 v3：顶层新增 `health`，输出 Apple Health 2026 年每日步数、活跃天数、总步数、日均步数，以及 workout 次数、运动天数、总时长和热量；学习来源仍在 `sources[]`。
- `首页.md` 新增独立 HEALTH 卡片（不和学习混在一起）：顶部 Apple Health 总览，下面是每日步数热力图；底部的更新时间和刷新 / 项目按钮移到 HEALTH 卡片。
- 三个热力图改用品牌色系：LeetCode `#FFA116`、Duolingo `#58CC02`、Apple Health `#FF3B30`；空值、未来日描边、今日描边和 Duolingo 缺时长斜纹也跟随品牌色。
- 导出测试扩展现有断言，覆盖 `health` 分离结构、步数 / 运动汇总和 v3 版本。

### Apple Health 运动热力图与品牌卡片联动

- 看板导出升级到 v4：`health` 拆分 `heatmap`（每日运动分钟数、活跃天数、总时长、次数）、`steps`（步数汇总）和 `workouts`（次数 / 天数 / 时长 / 热量）；Apple Health heatmap 改为按运动时长着色，tooltip 同时显示分钟数与运动次数。
- LEARNING / HEALTH 卡片继续分开展示；Apple Health 卡片顶部改为运动概览，步数作为补充统计保留。
- LEARNING 卡片外边框随当前 tab 切换为 LeetCode 橙 / Duolingo 绿；LeetCode / Duolingo / Apple Health 常驻汇总卡的边框、背景和主数字改为对应品牌色；active tab 使用品牌浅色背景和品牌下划线。
- DSH WEB 卡片新增 DeepSeek logo，标题、边框、状态点和主按钮使用 DeepSeek 蓝（`#5786FE`）。
- 更新导出测试覆盖 v4 的 `heatmap` / `steps` / `workouts` 分离结构；当前测试 43 项通过。

### Apple Health 运动 tooltip 明细

- 看板导出升级到 v5：`health.heatmap.days` 增加 `workouts`，逐条保存运动类型、开始时间、时长、卡路里；日汇总仍保留运动分钟数和次数。
- HEALTH 热力图悬停改为列出当天每次运动：类型、开始时间、时长、消耗卡路里；缺少卡路里时显示“卡路里未记录”。更新了导出测试，当前测试 43 项通过。

## 2026-12-21

### 登录态降级、首页 token 告警与 12:00 自动同步

- LeetCode session / Duolingo JWT 失效时不再中断同步：继续采集公开资料，抛出的 `ConnectorAuthError` 被连接器捕获，`meta.auth_status=expired`、`meta.auth_error` 保留原因；新成功后恢复 `ok`。
- LeetCode 降级时跳过 `recent_ac` 信封，避免低明细事件覆盖已有题目难度；Duolingo 降级时继续用公开快照推导每日 XP。
- 看板导出升级到 v6：顶层新增 `alerts[]`，根据 `source_account.state.auth_status` 输出 token 更新告警；首页 hero 与卡片之间显示“需要更新登录态”提示条，更新 token 并重新同步后自动消失。
- 支持通过 `.env` 开启进程内调度（`SCHEDULER_ENABLED=true`）；示例 LaunchAgent 用 `caffeinate` 保持 API 进程常驻。
- 补充 LeetCode / Duolingo 降级测试与看板告警测试；当前测试 **46 项全部通过**。

### Apple Health 运动推送接口（后续更正：系统 Shortcut 无读取 workout 动作）

- 新增 `POST /api/v1/ingest/apple-health/workout`，请求头 `X-Ingest-Token` 校验 `APPLE_HEALTH_INGEST_TOKEN`；非回环客户端只能访问 ingest 路由，其余 API 仍仅限本机。
- 接收 `uuid`、`type`、`start`、`end`、`energy_kcal` 等字段；兼容 Shortcut 友好运动类型（如 Running）和带单位的能量字符串；同一 UUID 幂等，无 UUID 时按类型 / 开始 / 结束时间生成 key。
- workout 推送复用 `sync_connector` / raw / `activity_event` 链路，成功后自动刷新看板；新增 `app/services/apple_health_push.py`、`app/api/v1/ingest.py`、配置与测试。
- 最初计划让 Shortcut 自动化每天 23:30 运行；后续确认系统 Shortcut 没有读取 workout 的动作，实际改用 MyActivityLog（见下）。Apple Health 历史仍通过 `export.zip` 导入。注意：Mac 系统真正睡眠 / 合盖时收不到请求，熄屏但保持唤醒时正常。

## 2026-12-21

### MyActivityLog 免费 App 同步与 workout 去重

- 新增 MyActivityLog 兼容接口：`POST /api/v1/workouts`（单个或数组）、`GET /api/v1/workouts`（连接检查 / 列表）和 `GET /api/health`；使用同一 `APPLE_HEALTH_INGEST_TOKEN`，请求头兼容 `X-API-Key` / `X-Ingest-Token`。
- Apple Health workout 外部键统一为 `normalized activity_type + 开始时间 + 结束时间` 的 SHA-256（`workout_external_key`）；XML 历史、Shortcut 和 MyActivityLog 共用同一 key，避免同步全部历史时重复；UUID 保留在 `details.source_uuid`。
- 已为现有 Apple Health workout 迁移 canonical 外部键，去重后保持唯一。
- MyActivityLog 批量同步复用 `ingest_apple_health_workouts` / `sync_connector`，成功后只刷新一次看板。
- API 远端限制扩展到 `/api/v1/workouts` 和 `/api/health`；`APPLE_HEALTH_INGEST_TOKEN` 目前可写 workout、读取 workout 列表和健康检查，读不到其他来源数据。
- HEALTH 卡片移除步数、日均步数与“步数概览”标题；步数指标 / 历史 JSON 字段保留，暂不展示。
- 补充 MyActivityLog 批量、鉴权、连接检查、跨来源去重测试；当前测试 **50 项全部通过**。

## 2026-12-21

### 修复 MyActivityLog 首次同步 HIIT 重复

- MyActivityLog 把 HIIT 发送为 `hiit`，而 XML 用 `HKWorkoutActivityTypeHighIntensityIntervalTraining`；旧映射未覆盖，历史全量同步会出现重复 workout。
- 增加 `hiit` 别名映射；推送时同类型 ±5 秒容差匹配已有事件，并用 `external_key_override` 复用旧 key，解决 1 秒级时间差。
- 已修复 HIIT 映射并清理重复事件：合并 UUID / 标题 / 类型后去重，重新导出看板。
- 当前测试 50 项通过。

## 2026-12-21

### 健康卡片显示平均每次运动热量

- `health.workouts` 新增 `average_energy_kcal`（按有热量记录的 workout 求平均）；HEALTH 卡片底部改为“总消耗 / 平均每次”两项统计。
- 重新导出看板验证 workout 汇总数据；当前测试 50 项通过。

## 2026-12-21

### 移除首页看板底部 footer

- 删除 HEALTH 卡片底部的「negentropy-log · 更新于 …」、查看项目、刷新按钮及对应 CSS / 日期格式化代码；`generated_at` 仍保留在导出 JSON 中。
- 首页现在直接以 HEALTH 卡片结束，重新打开或刷新 Obsidian 首页即可读取最新数据。

## 2026-12-23

### 抖音作品发布导入与 CREATION 首页卡片

- 新增 `app/connectors/douyin.py`：用纯标准库解析抖音创作者中心「作品列表导出.xlsx」，标准化 `douyin.video_published` 事件（标题首行摘要、完整标题、体裁、审核状态与原始指标）。
- 新增 CLI `import douyin <path>`：原始 xlsx 归档到 `data/douyin/imports/`，按发布时间生成稳定外部键，重复导入幂等；导入成功后自动刷新看板。
- 已用真实抖音创作者导出验证导入，原始 xlsx 只归档在本地。
- 看板升级到 v7：顶层新增 `creation`，CREATION 卡片按天显示发布数量、上传日期、最近上传；悬停展示当天视频时间、标题与非公开状态。
- 首页顶部品牌改为「熵减日志」。
- 新增 Douyin 解析 / 导入 / 看板 creation 测试；当前测试 **51 项通过**。

### 抖音播放量 / 粉丝增量、自动导出与 Klomimory 学习热力

- 看板升级到 v8：`creation` 新增 `total_views`、`follower_gain`、`days[].upload_count` 与 `days[].videos[].views`；`days[].value` 改为“当天发布视频的当前累计播放量合计”。CREATION 卡片顶部改为显示「粉丝增量 / 播放总量」，热力图按播放量着色，悬停显示每条视频播放量；移除热力图下方上传日期列表。
- 抖音品牌 icon 换成多色抖音音符 logo（青 / 红 / 黑），卡片和热力图继续使用抖音红主题。
- 新增 `scripts/douyin_daily.py`：用 AppleScript 在独立 Chrome 窗口中打开旧版数据页、切换「投稿列表」、刷新并导出作品列表，然后调用 `import_douyin` 入库并关闭窗口；不保存 Cookie。LaunchAgent 模板每天 23:30 运行。
- 自动脚本需要 Chrome 已登录创作者中心并开启「查看 → 开发者 → 允许 Apple 事件中的 JavaScript」；未开启时脚本会给出明确提示并写日志。
- LEARNING 卡片新增 Klomimory 词卡复习来源，直接读取插件 `activityLog`：紫色 brain 图标、年度复习卡片数、当前连续天数与热力图；原 WORD REVIEW 卡片移除，今日 / 日历卡片改为各占一半宽度。
- 当前测试 **51 项通过**。

### 首页布局调整与小红书采集入口

- 抖音 CREATION 卡片改为黑色主题：深色卡片 / 汇总区 / 热力图，青色标题与播放数字、红色粉丝增量、白字多色抖音音符 logo。
- 删除 CALENDAR 与 SHORTCUTS 卡片；TODAY 与 UPNEXT 按 4:8 布局，窗口变窄时堆叠。
- UPNEXT 改为本周 7 天日历：周一至周日每天显示待办（可勾选、可打开），当前日期用紫色边框、浅紫背景和日期胶囊高亮。
- 新增 `app/connectors/xiaohongshu.py` 与 `app/services/xiaohongshu_import.py`，支持导入小红书创作服务平台导出的「笔记列表明细表.xlsx」（第 2 行表头、inlineStr），解析为 `xiaohongshu.note_published` 事件并归档原始 xlsx；官方导出没有笔记 ID，使用标题 + 发布时间做稳定键。
- 新增 CLI `import xiaohongshu <path>` 与 `replay --source xiaohongshu`；当前仅打通采集入口，首页卡片和自动导出尚未接入。
- 当前测试 **53 项通过**。

### DSH Token、小红书自动同步与飞书式周历

- 新增 `app/connectors/dsh.py`：流式读取 `~/.dsh/sessions/**/session.v*.jsonl.zstd`，按日汇总 assistant usage 为 `dsh.tokens_daily`（未缓存输入 / 输出 / 缓存读取 / 缓存写入），API 进程每小时第 7 分钟同步。
- 看板升级到 v9：新增 `dsh_tokens` 本周 7 天序列；首页 DSH WEB 状态卡内嵌本周 Token 折线图，原来的独立 DSH TOKENS 卡片移除。
- 抖音自动导出改为在 `content/manage` 页面点击「导出数据」，不再依赖旧版「投稿列表」标签；已实跑成功。抖音 CREATION 卡片改为白底、黑色边框、黑灰色热力色块。
- 小红书导入已用真实导出验证；新增 `scripts/xiaohongshu_daily.py`，每天 23:45 通过 Chrome 点击「导出数据」并导入。
- UPNEXT 改为飞书 / Teams 式本周 7 天时间网格；任务无时间时按渠道默认（小红书 09:00 / 抖音 08:00 / 计划 20:00），任务 frontmatter 可用 `time` / `end_time` 覆盖，当前日期列高亮。
- 当前测试 **55 项通过**。

### 小红书首页卡片与 DSH 折线图收紧

- 看板升级到 v10：新增顶层 `xiaohongshu`，包含笔记总数、活跃天数、观看 / 曝光 / 点赞 / 收藏 / 评论 / 分享 / 涨粉，以及按发布日汇总的观看量和笔记明细。
- 首页新增独立的 CREATION / 小红书发布日历卡片，展示涨粉 / 观看、点赞 / 收藏 / 曝光和观看量热力图；悬停查看每篇笔记。
- DSH WEB 卡内 Token 折线图缩小：最大宽度 960px、降低图表高度和字号，保持本周折线展示。
- 当前测试 **56 项通过**。

### 合并发布卡片与公开仓库整理

- 看板 JSON 升级到 v11：小红书来源并入 `creation.sources[]`，与抖音共享一个 CREATION 卡片，用 tab 切换两个来源的热力图；v10 顶层 `xiaohongshu` 已移除。
- 首页 CREATION 同时展示抖音和小红书摘要；抖音保持白底黑边黑块，小红书使用红色品牌色。
- README 重写为公开仓库说明：项目动机、支持的数据源、配置、接入步骤、自动同步、隐私和限制。
- 补齐 `.gitignore` 与不包含个人信息的 LaunchAgent 示例；测试 fixture 和本地路径已脱敏。
- 当前测试 **56 项通过**。

### 英文 README

- `README.md` 改为英文默认首页，完整中文版迁到 `README.zh-CN.md`，两个文件顶部互相切换。
- `.env.example` 注释改为英文，方便英文用户完成配置。
- 仓库文档规则允许 `README.zh-CN.md` 作为本地化 README；其余设计文档仍在私人 Vault。

### 看板截图与 README 展示范围

- README 中英文版本加入 `assets/dashboard.png` 看板截图。
- README 暂不展示 Klomimory 定制插件相关说明；截图也使用不包含 Klomimory 的版本。

### Infuse 历史导入与首页分区 tab

- 新增 `app/connectors/infuse.py`、`app/services/infuse_import.py` 和 CLI `import infuse <db>`：读取 macOS Infuse 的 `com.firecore.media.meta.db`，导入已看文件与元数据中保留的已删除观看记录，并归档数据库快照。
- 看板 JSON 升级到 **v12**，新增顶层 `watching`：电影数、电视剧数、剧集数、按日观看量热力图和最近观看。
- 首页新增「当前 / 游戏 / 影音」顶层 tab，默认「当前」；「游戏」暂为 PSN 占位，影音 tab 使用 Infuse 数据。
- 影音卡片展示电影 43 部、电视剧 6 部、剧集 60 集、累计 103 次观看（按当前库内数据）。
- 当前测试 **58 项通过**。

### PSN 游戏数据与影音海报墙

- 新增 PSN connector：读取 NPSSO 并缓存本机 refresh token，采集奖杯等级 / 数量、累计游戏时长、最近游玩和单游戏时长；`sync psn` 与每日 23:55 调度。
- 看板 JSON 升级到 **v13**，新增顶层 `gaming`；首页「游戏」tab 展示奖杯、时长、最近游玩和时长榜。
- 影音热力图改为「当天看了什么」：不再显示观看次数，悬停列出当天影片 / 剧集；摘要显示电影、电视剧和剧集数量。
- 新增 2026 海报墙数据与按钮：默认隐藏，点击「2026」展开；海报全部走远程 TMDb / Trakt URL，不写 Vault 图片；当前可用海报来自 Infuse 与 Trakt 匹配。
- 当前测试 **59 项通过**。

### 首页「温度」分区、游戏年份卡与海报墙年份卡

- 顶部 tab 合并为「当前 / 温度」，游戏与影音同屏；温度开头加入 welcome 说明，用大模型 temperature 解释多样性与探索。
- 游戏 tab 去掉较早的「最近游玩 / 时长榜」文字列表，新增按最近游玩年份的游戏年份卡；点击年份卡展开游戏列表，显示封面、累计时长、单游戏奖杯进度。
- 影音 tab 的海报墙入口改成年份卡（年度、电影 / 电视剧数量、3 张预览海报），点击展开海报墙；2026 海报墙当前 24 张，缺失条目继续用 Trakt 匹配。
- 新增 PSN 每日增量追踪：PSN 不提供历史每日时长，热力图从首次快照日期开始按累计时长差记录，后续同步生效；已注明限制。
- 当前测试 **59 项通过**。

### 豆瓣观影导入与影音来源卡

- 新增 `app/connectors/douban.py` 与 `sync douban`：通过豆瓣公开「看过」接口导入电影和电视剧；电视剧按季记录，自动补抓每季集数并按整季全部计入（一季看过 = 所有剧集算看过）。
- 新增 `DOUBAN_USER_ID` / 可选 `DOUBAN_COOKIE`；当前用户 [redacted] 导入 415 部电影、31 部剧、680 集。
- 影音卡片内部增加 Infuse / 豆瓣两个来源卡，各有年度热力图、年份卡与海报墙；默认优先打开豆瓣。
- 豆瓣年份卡 2026：38 部电影 / 6 部电视剧 / 133 集 / 38 张海报；黄石 5 季合计 53 集。
- 当前测试 **61 项通过**。

### 影音合并与历史年份

- 豆瓣改为冷启动底稿：不再定时同步；影音视图合并 Douban 历史与晚于豆瓣最后观看日期的 Infuse 尾部记录，后续 Trakt 接入沿用同一路。
- 合并结果：417 部电影、31 部剧、680 集；年份卡覆盖 2019、2020、2023、2024、2025、2026，各年可展开海报墙。
- 2026 合并：40 部电影 / 6 部电视剧 / 133 集 / 39 张海报；黄石 5 季共 53 集。
- 移除豆瓣自动调度；测试 **61 项通过**。

### 海报代理与游戏热力图兜底

- 新增 `GET /api/v1/media/poster` 本机海报代理：豆瓣图片需要 Referer，前台通过本机 API 拉取并内存缓存，修复海报墙空图；海报仍不写入 Vault。
- 游戏热力图在没有历史每日时长时改为「最近游玩日 · 累计时长」兜底；每日增量仍从首次快照起追踪，后续同步切换为每日时长。
- 修复合并后年份卡的海报预览与点击展开。

### 影音与游戏年度总时长 / 奖杯

- 影音合并摘要改名为 **Infuse**，新增总观看时长；年份卡也加入观看时长。时长通过豆瓣条目片长与电视剧季集数计算。
- 游戏年份卡加入总时长和总奖杯；游戏年份卡与摘要均显示对应总量。
- 豆瓣片长缓存到 `data/douban/durations_cache.json`；电影和剧集片长取自豆瓣公开条目信息。
- 海报墙豆瓣图片继续通过本机 API 代理，修复无法展示。

### 年份卡时间与 PS 奖杯图标

- 年份卡左侧增加时间徽章；影音年份卡增加总观看时长，游戏年份卡增加总时长与总奖杯。
- 影音摘要改名 Infuse 并显示总时间；游戏常驻摘要的总时间移到左侧。
- 游戏常驻卡片与游戏列表改用 PS 奖杯图标（白金 / 金 / 银 / 铜）。
- 热力图 tooltip 移除「观看记录 / 观看内容 / 游戏记录」等标题，只保留日期和条目；豆瓣冷启动文案从页面移除。
- 游戏最近游玩日热力图改用对数着色，避免长期累计时长把近期日期压成很浅的颜色；历史每日时长限制仍按 PSN API 说明。

### 移除游戏热力图与替换总奖杯

- 首页移除游戏热力图及最近游玩日热力图兜底；`gaming` 不再导出 `heatmap` / `last_played_heatmap`。
- 游戏常驻摘要中的总奖杯数（1,664）替换为现有白金 / 金 / 银 / 铜图标 + 数量，仍在右侧奖杯位置展示；左侧保留总时间。
- 游戏年份卡继续显示年度总时长与总奖杯。

### README 数据源与调度说明 / 代码清理

- README 增加数据源矩阵：冷启动 / 历史、持续采集、默认定时、配置方式；新增接入方式说明和每日定时同步接线步骤。
- 明确 LeetCode / Duolingo / Apple Health / Douban / Infuse / 抖音 / 小红书的冷启动与持续路径；Trakt 标注为未实现。
- 增加可选 Infuse LaunchAgent 示例（每日 23:50）；补充 API 调度器与 launchd 的分工说明。
- 清理不再使用的旧版影音导出函数，以及豆瓣旧电视剧详情接口代码；保留当前合并影音和条目片长逻辑。

### Apple Health 文档纠正

- 明确 workout 不需要冷启动：MyActivityLog 可以读取并上传已有 HealthKit workout（单条、日期范围或全部），接口接受批量。
- `export.zip` 标记为可选，仅用于历史每日步数 / 原始导出归档；首页不显示步数时可以不导入。
- 当前数据库中的历史数据仍保留：workout 来自 `export.zip` 与 MyActivityLog 两侧，步数仅有 `export.zip` 导入路径。

### Apple Health 改为 workout-only

- Apple Health 导入不再解析、入库或导出每日步数，只保留 workout 事件；`apple_health.steps_daily` 已从指标注册表和看板 health 数据移除。
- `export.zip` 仍支持历史 workout 导入 / 原始归档，但已明确为可选；MyActivityLog 可上传现有 workout 历史并持续推送。
- 旧的步数 MetricPoint 和 raw 记录没有自动删除；后续导入不会再生出新的步数记录。

### 影音数据源说明调整

- README 的数据源表移除豆瓣；豆瓣只在冷启动说明中出现，不再作为日常数据源展示。
- 明确目标影音架构：Trakt 主数据源、macOS Infuse 数据库作为 backup、豆瓣仅一次性冷启动。
- 当时 Trakt connector 尚未实现；代码暂时继续使用豆瓣底稿 + Infuse 尾部。

### Trakt 主影音数据源

- 新增 Trakt OAuth device-code 授权、token 刷新与本机 `data/trakt/token.json` 缓存；新增 `auth trakt` / `sync trakt` CLI。
- 新增 Trakt 历史连接器：拉取电影与剧集历史，剧集按日期 / 季聚合，记录片长、海报、show / season / episode。
- 合并影音改为 Trakt 主、Infuse backup、豆瓣冷启动：豆瓣作为 seed 底稿，Trakt 覆盖 seed 之后的日期，Infuse 在 Trakt 没有覆盖的日期补位。
- Trakt 海报通过本机 `/api/v1/media/poster` 代理；调度器在 token 存在时每日 23:45 同步。
- README / AGENTS / 架构文档更新，当前测试 64 项通过。

### README 媒体数据源合并为 Infuse

- 数据源表将 Trakt 与 Infuse 合并为一个 **Infuse** 行：看板标签仍是 Infuse，底层持续跟踪由 Trakt 负责，Infuse macOS 数据库作为 backup。
- 明确新用户路径：如果之前没有 Trakt / Infuse 历史，可一次性导入豆瓣「看过」作为冷启动 seed。
- 接入章节合并为 `Infuse` 一节，保留 Trakt 授权、豆瓣 seed、Infuse backup 的操作步骤。

### 学习历史回填与常驻摘要

- 回填 LeetCode 历史（当前 active years 2020 / 2021 / 2026；累计通过 418 题、累计提交 734 次）和 Duolingo 全历史每日 XP（2024-04-02 起，累计学习 15,262 分钟）。
- LeetCode source 新增 `year_solved`（2026 年去重通过 202 题）；学习摘要卡优先显示今年和累计，提交数移到底部补充。
- 修复 LeetCode / Duolingo 在本机异常 `NO_PROXY` 环境下请求失败（绕过环境代理配置）。
- 摘要中当前连续改为小号 meta，Klomimory 也补上累计复习数据。


### Apple Health 历史运动展示

- `health` 新增 `lifetime`：历史运动次数、活跃天数、分钟、热量；首页健康常驻卡同时展示今年运动和累计运动（197 次 vs 724 次）。
- 健康卡底部增加累计运动天数 / 分钟和累计消耗，替换原来的平均每次热量展示。


### Infuse / PlayStation 今年与累计摘要

- Infuse 摘要改为今年 / 累计观看小时，年份明细显示当年电影 / 电视剧 / 剧集，底部显示累计电影 / 电视剧 / 剧集。
- PlayStation 摘要改为今年 / 累计游戏时长，年份明细显示当年游戏数 / 奖杯数，底部显示累计游戏数和奖杯等级；奖杯分档图标保留。
