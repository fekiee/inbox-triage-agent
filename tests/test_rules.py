from pathlib import Path

import pytest

from inbox_triage.dataset import DATA_DIR, MAILBOX_FILE
from inbox_triage.models import SenderProfile, group_by_sender
from inbox_triage.rules import Heuristics, RulesConfig, RulesEngine, RuleVerdict
from inbox_triage.sources import SyntheticMailSource

REPO_ROOT = Path(__file__).resolve().parents[1]


def profile(
    address: str, subjects: tuple[str, ...] = ("Hello",), unsubscribe_share: float = 0.0
) -> SenderProfile:
    return SenderProfile(
        address=address,
        display_name="Test",
        message_ids=("m1",),
        sample_subjects=subjects,
        list_unsubscribe_share=unsubscribe_share,
    )


@pytest.fixture
def engine() -> RulesEngine:
    return RulesEngine(
        RulesConfig(
            never_touch=["bank.test", "mum@example.com"],
            auto_delete=["deals@shop.test"],
            heuristics=Heuristics(
                promo_local_parts=["deals", "newsletter"],
                promo_subject_keywords=["% off", "sale"],
            ),
        )
    )


def test_never_touch_matches_domain_and_subdomain(engine: RulesEngine) -> None:
    assert engine.evaluate(profile("alerts@bank.test")).verdict is RuleVerdict.NEVER_TOUCH
    assert engine.evaluate(profile("x@mail.bank.test")).verdict is RuleVerdict.NEVER_TOUCH
    assert engine.evaluate(profile("x@notbank.test")).verdict is not RuleVerdict.NEVER_TOUCH


def test_never_touch_matches_exact_address_only(engine: RulesEngine) -> None:
    assert engine.evaluate(profile("mum@example.com")).verdict is RuleVerdict.NEVER_TOUCH
    assert engine.evaluate(profile("dad@example.com")).verdict is RuleVerdict.UNKNOWN


def test_never_touch_wins_over_every_promo_signal() -> None:
    engine = RulesEngine(
        RulesConfig(
            never_touch=["bank.test"],
            auto_delete=["deals@bank.test"],
            heuristics=Heuristics(promo_local_parts=["deals"], promo_subject_keywords=["sale"]),
        )
    )
    loud_promo = profile("deals@bank.test", ("Big sale",), unsubscribe_share=1.0)
    assert engine.evaluate(loud_promo).verdict is RuleVerdict.NEVER_TOUCH


def test_auto_delete(engine: RulesEngine) -> None:
    assert engine.evaluate(profile("deals@shop.test")).verdict is RuleVerdict.AUTO_DELETE


def test_two_signals_make_likely_promo(engine: RulesEngine) -> None:
    result = engine.evaluate(profile("newsletter@brand.test", ("40% off",), 1.0))
    assert result.verdict is RuleVerdict.LIKELY_PROMO
    assert len(result.reasons) == 3


def test_one_signal_is_not_enough(engine: RulesEngine) -> None:
    result = engine.evaluate(profile("weekly@writer.test", ("Issue #12",), 1.0))
    assert result.verdict is RuleVerdict.UNKNOWN
    assert result.reasons == ("List-Unsubscribe header",)


def test_matching_is_case_insensitive() -> None:
    engine = RulesEngine(RulesConfig(never_touch=["Bank.TEST"]))
    assert engine.evaluate(profile("alerts@bank.test")).verdict is RuleVerdict.NEVER_TOUCH


@pytest.mark.parametrize(
    "path", [REPO_ROOT / "rules.example.yaml", DATA_DIR / "synthetic_rules.yaml"]
)
def test_committed_rules_files_are_valid(path: Path) -> None:
    config = RulesConfig.from_yaml(path)
    assert config.never_touch


def test_synthetic_mailbox_allowlisted_and_transactional_senders_are_never_flagged() -> None:
    engine = RulesEngine(RulesConfig.from_yaml(DATA_DIR / "synthetic_rules.yaml"))
    source = SyntheticMailSource.from_jsonl(DATA_DIR / MAILBOX_FILE)
    verdicts = {
        p.address: engine.evaluate(p).verdict for p in group_by_sender(source.list_messages())
    }

    assert verdicts["alerts@harbourbank.test"] is RuleVerdict.NEVER_TOUCH
    assert verdicts["offers@harbourbank.test"] is RuleVerdict.NEVER_TOUCH  # trade-off by design
    for sender in ("orders@novamart.test", "noreply@urbanthread.test", "noreply@brightvolt.test"):
        assert verdicts[sender] is RuleVerdict.UNKNOWN
