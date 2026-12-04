import pytest

from inbox_triage.classifier import Classification
from inbox_triage.dataset import DATA_DIR, MAILBOX_FILE, Split, load_labels
from inbox_triage.evaluation import Mode, evaluate, score
from inbox_triage.models import Label, SenderProfile, group_by_sender
from inbox_triage.policy import DecisionPolicy
from inbox_triage.rules import RulesConfig, RulesEngine
from inbox_triage.sources import SyntheticMailSource

P, K = Label.PROMO, Label.KEEP


def test_score_counts_and_ratios() -> None:
    truth = {"a": P, "b": P, "c": K, "d": K}
    predicted = {"a": P, "b": K, "c": P, "d": K}
    m = score(predicted, truth, {"a": 1, "b": 1, "c": 7, "d": 1})

    assert (m.tp, m.fp, m.fn, m.tn) == (1, 1, 1, 1)
    assert m.precision == pytest.approx(0.5)
    assert m.recall == pytest.approx(0.5)
    assert m.fpr == pytest.approx(0.5)
    assert m.fp_messages == 7
    assert m.false_positives == ("c",)


def test_score_edge_cases_do_not_divide_by_zero() -> None:
    m = score({"a": K}, {"a": K}, {"a": 1})
    assert (m.precision, m.recall, m.fpr) == (1.0, 0.0, 0.0)


@pytest.fixture(scope="module")
def mailbox() -> list[SenderProfile]:
    return group_by_sender(SyntheticMailSource.from_jsonl(DATA_DIR / MAILBOX_FILE).list_messages())


@pytest.fixture(scope="module")
def rules() -> RulesEngine:
    return RulesEngine(RulesConfig.from_yaml(DATA_DIR / "synthetic_rules.yaml"))


def test_rules_only_baseline_has_no_false_positives(
    mailbox: list[SenderProfile], rules: RulesEngine
) -> None:
    """Regression guard for the safety goal: rules alone never flag legitimate mail."""
    results = evaluate(mailbox, load_labels(), rules, DecisionPolicy(), None, set(Split))
    metrics = results[Mode.RULES]
    assert metrics.fp == 0
    assert metrics.recall > 0.4


class Oracle:
    """A perfect classifier built from the labels — checks the harness wiring."""

    def __init__(self) -> None:
        self.truth = {lbl.sender: lbl.label for lbl in load_labels()}

    def classify(self, profile: SenderProfile) -> Classification:
        return Classification(
            category=self.truth[profile.address], confidence=0.99, reason="oracle"
        )


def test_all_modes_with_a_perfect_classifier(
    mailbox: list[SenderProfile], rules: RulesEngine
) -> None:
    results = evaluate(mailbox, load_labels(), rules, DecisionPolicy(), Oracle(), {Split.TEST})
    assert set(results) == set(Mode)
    assert results[Mode.LLM].precision == 1.0
    assert results[Mode.LLM].recall == 1.0
    # never_touch keeps the bank's marketing sender: the combined pipeline trades recall for safety
    assert results[Mode.COMBINED].fp == 0


def test_dev_and_test_splits_do_not_overlap() -> None:
    labels = load_labels()
    dev = {lbl.sender for lbl in labels if lbl.split is Split.DEV}
    test = {lbl.sender for lbl in labels if lbl.split is Split.TEST}
    assert dev and test
    assert not dev & test
