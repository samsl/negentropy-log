from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class MetricDef:
    name: str
    label: str
    unit: str
    aggregation: Literal["flow", "gauge"]
    source: str
    description: str


METRICS: dict[str, MetricDef] = {
    "leetcode.daily_submissions": MetricDef(
        name="leetcode.daily_submissions",
        label="力扣每日提交数",
        unit="submissions",
        aggregation="flow",
        source="leetcode",
        description="力扣 CN 提交日历中的每日提交计数（平台非官方公开接口口径）。",
    ),
    "leetcode.solved_total": MetricDef(
        name="leetcode.solved_total",
        label="力扣累计通过题数",
        unit="problems",
        aggregation="gauge",
        source="leetcode",
        description="按难度汇总的唯一通过题目数；明细保存在 details。",
    ),
    "leetcode.accepted_submissions_total": MetricDef(
        name="leetcode.accepted_submissions_total",
        label="力扣累计接受提交数",
        unit="submissions",
        aggregation="gauge",
        source="leetcode",
        description="累计被接受的提交次数，不等同于唯一通过题目数。",
    ),
    "leetcode.total_submissions_total": MetricDef(
        name="leetcode.total_submissions_total",
        label="力扣累计总提交数",
        unit="submissions",
        aggregation="gauge",
        source="leetcode",
        description="累计所有提交次数，含未通过的提交。",
    ),
    "leetcode.current_streak": MetricDef(
        name="leetcode.current_streak",
        label="力扣当前连续提交天数",
        unit="days",
        aggregation="gauge",
        source="leetcode",
        description="平台提交日历返回的当前连续天数，仅作参考。",
    ),
    "duolingo.total_xp": MetricDef(
        name="duolingo.total_xp",
        label="多邻国累计 XP",
        unit="XP",
        aggregation="gauge",
        source="duolingo",
        description="Duolingo 公开资料返回的累计 XP，每日快照；课程明细保存在 details。",
    ),
    "duolingo.current_streak": MetricDef(
        name="duolingo.current_streak",
        label="多邻国当前连续学习天数",
        unit="days",
        aggregation="gauge",
        source="duolingo",
        description="Duolingo 公开资料返回的当前 streak。",
    ),
    "psn.playtime_minutes": MetricDef(
        name="psn.playtime_minutes",
        label="PSN 累计游戏时长",
        unit="minutes",
        aggregation="gauge",
        source="psn",
        description="按 PSN title_stats 汇总的累计游玩分钟数；每个游戏的时长与最近游玩时间保存在 details.titles。",
    ),
    "psn.trophies_total": MetricDef(
        name="psn.trophies_total",
        label="PSN 奖杯总数",
        unit="trophies",
        aggregation="gauge",
        source="psn",
        description="PSN 摘要中的白金 / 金 / 银 / 铜奖杯合计，等级和进度保存在 details。",
    ),
    "psn.games_played": MetricDef(
        name="psn.games_played",
        label="PSN 游戏数",
        unit="games",
        aggregation="gauge",
        source="psn",
        description="PSN title_stats 返回的游戏数量。",
    ),
    "dsh.tokens_daily": MetricDef(
        name="dsh.tokens_daily",
        label="DSH 每日 Token 消耗",
        unit="tokens",
        aggregation="flow",
        source="dsh",
        description=(
            "来自本机 DSH session 事件流的每日 Token 合计，包含未缓存输入、输出、缓存读取和缓存写入。"
        ),
    ),
    "apple_health.steps_daily": MetricDef(
        name="apple_health.steps_daily",
        label="Apple Health 每日步数",
        unit="steps",
        aggregation="flow",
        source="apple_health",
        description=(
            "从 Apple Health export.xml 汇总的每日步数。优先使用 iPhone 步数样本；"
            "当天没有 iPhone 来源时，选择当日记录最多的其他来源，避免跨设备叠加。"
        ),
    ),
    "duolingo.xp_daily": MetricDef(
        name="duolingo.xp_daily",
        label="多邻国每日 XP（推导）",
        unit="XP",
        aggregation="flow",
        source="duolingo",
        description=(
            "由相邻两天的 total XP 快照差值推导，需要连续两天都有快照；"
            "同步时间不固定时只能作为近似值。"
        ),
    ),
}


def get_metric(name: str) -> MetricDef:
    try:
        return METRICS[name]
    except KeyError as exc:
        raise KeyError(f"Unknown metric: {name}") from exc


def list_metrics() -> list[MetricDef]:
    return sorted(METRICS.values(), key=lambda metric: metric.name)
