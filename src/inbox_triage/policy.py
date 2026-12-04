"""Decision policy: combine rule verdicts and classifier output into an action.

Safety properties (see CLAUDE.md):

- ``never_touch`` always results in KEEP.
- Only ``auto_delete`` (a sender the user approved before) yields DELETE.
  Everything else that looks promotional goes to human REVIEW.
- The classifier only recommends. Low-confidence recommendations are dropped
  to KEEP rather than shown to the user.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from inbox_triage.classifier import Classification
from inbox_triage.models import Label
from inbox_triage.rules import RuleResult, RuleVerdict


class Action(StrEnum):
    KEEP = "keep"
    REVIEW = "review"
    DELETE = "delete"


class Band(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class PolicyConfig(BaseModel):
    high_threshold: float = Field(default=0.9, ge=0.0, le=1.0)
    medium_threshold: float = Field(default=0.6, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _ordered(self) -> PolicyConfig:
        if self.medium_threshold > self.high_threshold:
            raise ValueError("medium_threshold must not exceed high_threshold")
        return self


class Decision(BaseModel):
    model_config = ConfigDict(frozen=True)

    action: Action
    source: str  # "rule" or "llm"
    band: Band | None = None
    confidence: float | None = None
    reasons: tuple[str, ...] = ()

    @property
    def predicted(self) -> Label:
        """Label implied by the decision (used by the eval harness)."""
        return Label.KEEP if self.action is Action.KEEP else Label.PROMO


class DecisionPolicy:
    def __init__(self, config: PolicyConfig | None = None) -> None:
        self.config = config or PolicyConfig()

    def decide(self, rule: RuleResult, classification: Classification | None = None) -> Decision:
        if rule.verdict is RuleVerdict.NEVER_TOUCH:
            return Decision(action=Action.KEEP, source="rule", reasons=rule.reasons)
        if rule.verdict is RuleVerdict.AUTO_DELETE:
            return Decision(action=Action.DELETE, source="rule", reasons=rule.reasons)
        if rule.verdict is RuleVerdict.LIKELY_PROMO:
            return Decision(
                action=Action.REVIEW, source="rule", band=Band.HIGH, reasons=rule.reasons
            )

        if classification is None:
            raise ValueError("Senders with an 'unknown' rule verdict need a classification")
        reasons = (*rule.reasons, f"llm: {classification.reason}")
        if classification.category is Label.KEEP:
            return Decision(
                action=Action.KEEP,
                source="llm",
                confidence=classification.confidence,
                reasons=reasons,
            )
        band = self.band(classification.confidence)
        return Decision(
            action=Action.KEEP if band is Band.LOW else Action.REVIEW,
            source="llm",
            band=band,
            confidence=classification.confidence,
            reasons=reasons,
        )

    def decide_without_llm(self, rule: RuleResult) -> Decision:
        """Rules-only mode: an unknown sender is kept (no recommendation)."""
        if rule.verdict is RuleVerdict.UNKNOWN:
            return Decision(action=Action.KEEP, source="rule", reasons=rule.reasons)
        return self.decide(rule)

    def band(self, confidence: float) -> Band:
        if confidence >= self.config.high_threshold:
            return Band.HIGH
        if confidence >= self.config.medium_threshold:
            return Band.MEDIUM
        return Band.LOW
