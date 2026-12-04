import pytest
from pydantic import ValidationError

from inbox_triage.classifier import Classification
from inbox_triage.models import Label, SenderProfile
from inbox_triage.pipeline import triage_senders
from inbox_triage.policy import Action, Band, DecisionPolicy, PolicyConfig
from inbox_triage.rules import RuleResult, RulesConfig, RulesEngine, RuleVerdict

policy = DecisionPolicy(PolicyConfig(high_threshold=0.9, medium_threshold=0.6))
UNKNOWN = RuleResult(verdict=RuleVerdict.UNKNOWN)


def promo(confidence: float) -> Classification:
    return Classification(category=Label.PROMO, confidence=confidence, reason="Marketing.")


def test_never_touch_is_kept_even_if_llm_says_promo() -> None:
    rule = RuleResult(verdict=RuleVerdict.NEVER_TOUCH, reasons=("never_touch: bank.test",))
    assert policy.decide(rule, promo(0.99)).action is Action.KEEP


def test_only_auto_delete_deletes_without_review() -> None:
    assert policy.decide(RuleResult(verdict=RuleVerdict.AUTO_DELETE)).action is Action.DELETE
    assert policy.decide(UNKNOWN, promo(1.0)).action is Action.REVIEW


def test_likely_promo_goes_to_review() -> None:
    decision = policy.decide(RuleResult(verdict=RuleVerdict.LIKELY_PROMO))
    assert (decision.action, decision.band) == (Action.REVIEW, Band.HIGH)


@pytest.mark.parametrize(
    ("confidence", "action", "band"),
    [
        (0.95, Action.REVIEW, Band.HIGH),
        (0.90, Action.REVIEW, Band.HIGH),
        (0.75, Action.REVIEW, Band.MEDIUM),
        (0.60, Action.REVIEW, Band.MEDIUM),
        (0.59, Action.KEEP, Band.LOW),
    ],
)
def test_confidence_bands(confidence: float, action: Action, band: Band) -> None:
    decision = policy.decide(UNKNOWN, promo(confidence))
    assert (decision.action, decision.band) == (action, band)


def test_llm_keep_is_kept() -> None:
    keep = Classification(category=Label.KEEP, confidence=0.99, reason="Receipts.")
    decision = policy.decide(UNKNOWN, keep)
    assert decision.action is Action.KEEP
    assert decision.predicted is Label.KEEP


def test_unknown_without_classification_is_an_error() -> None:
    with pytest.raises(ValueError, match="need a classification"):
        policy.decide(UNKNOWN)


def test_thresholds_must_be_ordered() -> None:
    with pytest.raises(ValidationError):
        PolicyConfig(high_threshold=0.5, medium_threshold=0.8)


class CountingClassifier:
    def __init__(self) -> None:
        self.seen: list[str] = []

    def classify(self, profile: SenderProfile) -> Classification:
        self.seen.append(profile.address)
        return promo(0.95)


def make_profile(address: str, unsubscribe_share: float = 0.0) -> SenderProfile:
    return SenderProfile(
        address=address,
        display_name="x",
        message_ids=("m",),
        sample_subjects=("Hello",),
        list_unsubscribe_share=unsubscribe_share,
    )


def test_pipeline_only_sends_unknown_senders_to_the_classifier() -> None:
    rules = RulesEngine(RulesConfig(never_touch=["bank.test"], auto_delete=["x@spam.test"]))
    classifier = CountingClassifier()
    profiles = [
        make_profile("a@bank.test"),
        make_profile("x@spam.test"),
        make_profile("a@new.test"),
    ]

    results = triage_senders(profiles, rules, policy, classifier)

    assert classifier.seen == ["a@new.test"]
    assert [r.decision.action for r in results] == [Action.KEEP, Action.DELETE, Action.REVIEW]


def test_rules_only_mode_keeps_unknown_senders() -> None:
    rules = RulesEngine(RulesConfig())
    [result] = triage_senders([make_profile("a@new.test")], rules, policy, classifier=None)
    assert result.decision.action is Action.KEEP
    assert result.classification is None
