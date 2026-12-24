from __future__ import annotations

from app.connectors.apple_health import SITE as APPLE_HEALTH_SITE
from app.connectors.apple_health import SOURCE as APPLE_HEALTH_SOURCE
from app.connectors.apple_health import (
    AppleHealthConnector,
    normalize_apple_health,
)
from app.connectors.base import (
    Connector,
    ConnectorAuthError,
    ConnectorError,
    ConnectorPullResult,
    ConnectorSchemaError,
    ConnectorUserNotFound,
    EventDraft,
    MetricDraft,
    NormalizedDraft,
    Normalizer,
    RawEnvelope,
)
from app.connectors.douban import SITE as DOUBAN_SITE
from app.connectors.douban import SOURCE as DOUBAN_SOURCE
from app.connectors.douban import DoubanConnector, normalize_douban
from app.connectors.douyin import SITE as DOUYIN_SITE
from app.connectors.douyin import SOURCE as DOUYIN_SOURCE
from app.connectors.douyin import (
    DouyinConnector,
    normalize_douyin,
)
from app.connectors.dsh import SITE as DSH_SITE
from app.connectors.dsh import SOURCE as DSH_SOURCE
from app.connectors.dsh import DshUsageConnector, normalize_dsh
from app.connectors.duolingo import SITE as DUOLINGO_SITE
from app.connectors.duolingo import SOURCE as DUOLINGO_SOURCE
from app.connectors.duolingo import (
    DuolingoConnector,
    normalize_duolingo,
)
from app.connectors.infuse import SITE as INFUSE_SITE
from app.connectors.infuse import SOURCE as INFUSE_SOURCE
from app.connectors.infuse import (
    InfuseLocalConnector,
    normalize_infuse,
)
from app.connectors.leetcode_cn import SITE as LEETCODE_SITE
from app.connectors.leetcode_cn import SOURCE as LEETCODE_SOURCE
from app.connectors.leetcode_cn import (
    LeetCodeCNConnector,
    normalize_leetcode_cn,
)
from app.connectors.psn import SITE as PSN_SITE
from app.connectors.psn import SOURCE as PSN_SOURCE
from app.connectors.psn import PSNConnector, normalize_psn
from app.connectors.trakt import SITE as TRAKT_SITE
from app.connectors.trakt import SOURCE as TRAKT_SOURCE
from app.connectors.trakt import TraktConnector, normalize_trakt
from app.connectors.xiaohongshu import SITE as XIAOHONGSHU_SITE
from app.connectors.xiaohongshu import SOURCE as XIAOHONGSHU_SOURCE
from app.connectors.xiaohongshu import (
    XiaohongshuConnector,
    normalize_xiaohongshu,
)


def get_normalizer(source: str, site: str = "") -> Normalizer:
    if source == APPLE_HEALTH_SOURCE and site == APPLE_HEALTH_SITE:
        return normalize_apple_health
    if source == LEETCODE_SOURCE and site == LEETCODE_SITE:
        return normalize_leetcode_cn
    if source == DUOLINGO_SOURCE and site == DUOLINGO_SITE:
        return normalize_duolingo
    if source == DOUYIN_SOURCE and site == DOUYIN_SITE:
        return normalize_douyin
    if source == XIAOHONGSHU_SOURCE and site == XIAOHONGSHU_SITE:
        return normalize_xiaohongshu
    if source == DSH_SOURCE and site == DSH_SITE:
        return normalize_dsh
    if source == INFUSE_SOURCE and site == INFUSE_SITE:
        return normalize_infuse
    if source == DOUBAN_SOURCE and site == DOUBAN_SITE:
        return normalize_douban
    if source == PSN_SOURCE:
        return normalize_psn
    if source == TRAKT_SOURCE:
        return normalize_trakt
    raise ValueError(f"No normalizer registered for source={source!r} site={site!r}")


__all__ = [
    "APPLE_HEALTH_SITE",
    "APPLE_HEALTH_SOURCE",
    "DOUBAN_SITE",
    "DOUBAN_SOURCE",
    "DOUYIN_SITE",
    "DOUYIN_SOURCE",
    "DSH_SITE",
    "DSH_SOURCE",
    "DUOLINGO_SITE",
    "DUOLINGO_SOURCE",
    "INFUSE_SITE",
    "INFUSE_SOURCE",
    "LEETCODE_SITE",
    "LEETCODE_SOURCE",
    "PSN_SITE",
    "PSN_SOURCE",
    "TRAKT_SITE",
    "TRAKT_SOURCE",
    "XIAOHONGSHU_SITE",
    "XIAOHONGSHU_SOURCE",
    "AppleHealthConnector",
    "Connector",
    "ConnectorAuthError",
    "ConnectorError",
    "ConnectorPullResult",
    "ConnectorSchemaError",
    "ConnectorUserNotFound",
    "DoubanConnector",
    "DouyinConnector",
    "DshUsageConnector",
    "DuolingoConnector",
    "EventDraft",
    "InfuseLocalConnector",
    "LeetCodeCNConnector",
    "MetricDraft",
    "NormalizedDraft",
    "Normalizer",
    "PSNConnector",
    "RawEnvelope",
    "TraktConnector",
    "XiaohongshuConnector",
    "get_normalizer",
    "normalize_apple_health",
    "normalize_douban",
    "normalize_douyin",
    "normalize_dsh",
    "normalize_duolingo",
    "normalize_infuse",
    "normalize_leetcode_cn",
    "normalize_psn",
    "normalize_trakt",
    "normalize_xiaohongshu",
]
