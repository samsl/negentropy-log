from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol


class ConnectorError(RuntimeError):
    pass


class ConnectorAuthError(ConnectorError):
    pass


class ConnectorSchemaError(ConnectorError):
    pass


class ConnectorUserNotFound(ConnectorError):
    pass


@dataclass(frozen=True)
class RawEnvelope:
    external_key: str
    fetched_at: datetime
    payload: dict[str, Any]
    connector_version: str


@dataclass(frozen=True)
class MetricDraft:
    metric: str
    local_date: date
    value: float
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EventDraft:
    kind: str
    external_key: str
    occurred_at: datetime
    local_date: date
    title: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ConnectorPullResult:
    envelopes: list[RawEnvelope]
    meta: dict[str, Any] = field(default_factory=dict)


class Connector(Protocol):
    source: str
    site: str
    connector_version: str

    def pull(
        self,
        *,
        all_years: bool = False,
        fetched_at: datetime | None = None,
    ) -> ConnectorPullResult: ...

    def close(self) -> None: ...


NormalizedDraft = MetricDraft | EventDraft
Normalizer = Callable[..., list[NormalizedDraft]]
