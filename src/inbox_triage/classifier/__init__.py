"""Sender classifiers behind a swappable interface.

A classifier only produces a *recommendation* (`Classification`). It never
acts: the decision policy combines it with the rules and confidence bands,
and a human approves anything destructive.
"""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from inbox_triage.models import Label, SenderProfile


class Classification(BaseModel):
    """Structured output every classifier must return."""

    model_config = ConfigDict(frozen=True)

    category: Label = Field(description="'promo' for marketing/promotional senders, else 'keep'.")
    confidence: float = Field(ge=0.0, le=1.0, description="Probability that category is correct.")
    reason: str = Field(max_length=300, description="One short sentence explaining the decision.")


class Classifier(Protocol):
    def classify(self, profile: SenderProfile) -> Classification: ...


__all__ = ["Classification", "Classifier"]
