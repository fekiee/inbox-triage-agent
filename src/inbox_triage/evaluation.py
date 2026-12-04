"""Eval harness: precision, recall and false-positive rate against ground truth.

"Positive" means *flagged as promotional* (sent to review or deleted).
A false positive is a legitimate sender flagged as promo — the error that
matters most, so FPR and the number of emails at risk are reported first.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from inbox_triage.classifier import Classifier
from inbox_triage.dataset import SenderLabel, Split
from inbox_triage.models import Label, SenderProfile
from inbox_triage.pipeline import triage_senders
from inbox_triage.policy import DecisionPolicy
from inbox_triage.rules import RulesEngine


class Mode(StrEnum):
    RULES = "rules only"
    LLM = "LLM only"
    COMBINED = "rules + LLM"


@dataclass(frozen=True)
class Metrics:
    tp: int
    fp: int
    tn: int
    fn: int
    fp_messages: int
    false_positives: tuple[str, ...]

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 0.0

    @property
    def fpr(self) -> float:
        return self.fp / (self.fp + self.tn) if self.fp + self.tn else 0.0


def score(
    predictions: dict[str, Label], truth: dict[str, Label], message_counts: dict[str, int]
) -> Metrics:
    tp = fp = tn = fn = fp_messages = 0
    false_positives = []
    for sender, actual in truth.items():
        predicted = predictions[sender]
        if predicted is Label.PROMO and actual is Label.PROMO:
            tp += 1
        elif predicted is Label.PROMO:
            fp += 1
            fp_messages += message_counts[sender]
            false_positives.append(sender)
        elif actual is Label.PROMO:
            fn += 1
        else:
            tn += 1
    return Metrics(tp, fp, tn, fn, fp_messages, tuple(sorted(false_positives)))


def predict(
    mode: Mode,
    profiles: list[SenderProfile],
    rules: RulesEngine,
    policy: DecisionPolicy,
    classifier: Classifier | None,
) -> dict[str, Label]:
    if mode is Mode.RULES:
        results = triage_senders(profiles, rules, policy, classifier=None)
        return {r.profile.address: r.decision.predicted for r in results}
    if classifier is None:
        raise ValueError(f"Mode '{mode.value}' needs a classifier")
    if mode is Mode.COMBINED:
        results = triage_senders(profiles, rules, policy, classifier)
        return {r.profile.address: r.decision.predicted for r in results}
    threshold = policy.config.medium_threshold
    predictions = {}
    for p in profiles:
        c = classifier.classify(p)
        is_promo = c.category is Label.PROMO and c.confidence >= threshold
        predictions[p.address] = Label.PROMO if is_promo else Label.KEEP
    return predictions


def evaluate(
    profiles: list[SenderProfile],
    labels: Iterable[SenderLabel],
    rules: RulesEngine,
    policy: DecisionPolicy,
    classifier: Classifier | None,
    splits: set[Split],
) -> dict[Mode, Metrics]:
    selected = {lbl.sender: lbl.label for lbl in labels if lbl.split in splits}
    subset = [p for p in profiles if p.address in selected]
    counts = {p.address: p.message_count for p in subset}
    modes = [Mode.RULES] if classifier is None else list(Mode)
    return {
        mode: score(predict(mode, subset, rules, policy, classifier), selected, counts)
        for mode in modes
    }
