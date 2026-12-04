"""Deterministic rules engine (policy as config).

Precedence, highest first:

1. ``never_touch`` — allowlisted domains or addresses. Always wins.
2. ``auto_delete`` — senders the user has approved before.
3. Heuristics — independent promotional signals. Two or more → ``likely_promo``.
4. Otherwise ``unknown`` — the sender is handed to the LLM classifier.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from inbox_triage.models import SenderProfile


class RuleVerdict(StrEnum):
    NEVER_TOUCH = "never_touch"
    AUTO_DELETE = "auto_delete"
    LIKELY_PROMO = "likely_promo"
    UNKNOWN = "unknown"


class RuleResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    verdict: RuleVerdict
    reasons: tuple[str, ...] = ()


class Heuristics(BaseModel):
    promo_local_parts: list[str] = Field(default_factory=list)
    promo_subject_keywords: list[str] = Field(default_factory=list)
    list_unsubscribe_min_share: float = 0.5
    min_signals: int = 2


class RulesConfig(BaseModel):
    """Schema of ``rules.yaml``. Entries are domains (``bank.test``) or addresses."""

    never_touch: list[str] = Field(default_factory=list)
    auto_delete: list[str] = Field(default_factory=list)
    heuristics: Heuristics = Field(default_factory=Heuristics)

    @classmethod
    def from_yaml(cls, path: Path) -> RulesConfig:
        with path.open(encoding="utf-8") as fh:
            return cls.model_validate(yaml.safe_load(fh) or {})


def _matches(profile: SenderProfile, entries: list[str]) -> str | None:
    """Return the matching entry for an exact address or a domain/subdomain."""
    for raw in entries:
        entry = raw.strip().lower()
        if "@" in entry:
            if profile.address == entry:
                return entry
        elif profile.domain == entry or profile.domain.endswith("." + entry):
            return entry
    return None


class RulesEngine:
    def __init__(self, config: RulesConfig) -> None:
        self.config = config

    def evaluate(self, profile: SenderProfile) -> RuleResult:
        if entry := _matches(profile, self.config.never_touch):
            return RuleResult(verdict=RuleVerdict.NEVER_TOUCH, reasons=(f"never_touch: {entry}",))
        if entry := _matches(profile, self.config.auto_delete):
            return RuleResult(verdict=RuleVerdict.AUTO_DELETE, reasons=(f"auto_delete: {entry}",))

        signals = self._signals(profile)
        if len(signals) >= self.config.heuristics.min_signals:
            return RuleResult(verdict=RuleVerdict.LIKELY_PROMO, reasons=tuple(signals))
        return RuleResult(verdict=RuleVerdict.UNKNOWN, reasons=tuple(signals))

    def _signals(self, profile: SenderProfile) -> list[str]:
        h = self.config.heuristics
        signals = []
        if profile.list_unsubscribe_share >= h.list_unsubscribe_min_share:
            signals.append("List-Unsubscribe header")
        if profile.local_part in {p.lower() for p in h.promo_local_parts}:
            signals.append(f"marketing sender name '{profile.local_part}@'")
        subjects = " | ".join(profile.sample_subjects).lower()
        hits = [k for k in h.promo_subject_keywords if k.lower() in subjects]
        if hits:
            signals.append(f"promotional subject keywords: {', '.join(hits[:3])}")
        return signals
