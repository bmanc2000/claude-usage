"""Data types shared by the store, the sources and the view model."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from datetime import date, datetime

type LimitSource = Literal["statusline", "api"]

FAMILIES = ("Opus", "Sonnet", "Haiku", "Fable", "Other")


def model_family(model: str) -> str:
    """Map a model id such as ``claude-opus-5-5`` to its family name."""
    m = model.lower()
    for fam in FAMILIES[:-1]:
        if fam.lower() in m:
            return fam
    return "Other"


@dataclass(frozen=True, slots=True)
class LimitSnapshot:
    """One reading of one plan-limit window. Datetimes are tz-aware UTC."""

    window: str
    used_pct: float
    resets_at: datetime | None
    captured_at: datetime
    source: LimitSource


@dataclass(frozen=True, slots=True)
class MessageUsage:
    """Token usage of one assistant message from a Claude Code session log."""

    message_id: str
    request_id: str
    ts: datetime
    model: str
    project: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens + self.cache_read_tokens + self.cache_write_tokens


@dataclass(frozen=True, slots=True)
class DailyTokens:
    """Tokens for one local day. ``by_type`` is None for days known only from stats-cache backfill."""

    day: date
    by_family: dict[str, int]
    by_type: dict[str, int] | None
