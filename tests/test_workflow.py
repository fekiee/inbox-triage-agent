"""End-to-end: triage → review → execute (dry-run, then real) → undo, on synthetic data."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from inbox_triage import executor, review
from inbox_triage.cli import app
from inbox_triage.dataset import DATA_DIR, MAILBOX_FILE
from inbox_triage.models import group_by_sender
from inbox_triage.pipeline import triage_senders
from inbox_triage.policy import DecisionPolicy
from inbox_triage.rules import RulesConfig, RulesEngine
from inbox_triage.sources import SyntheticMailSource
from inbox_triage.store import ReviewStatus, Store

RULES = DATA_DIR / "synthetic_rules.yaml"


@pytest.fixture
def setup() -> tuple[Store, SyntheticMailSource, RulesEngine, int]:
    store = Store(":memory:")
    source = SyntheticMailSource.from_jsonl(DATA_DIR / MAILBOX_FILE)
    rules = RulesEngine(RulesConfig.from_yaml(RULES))
    results = triage_senders(group_by_sender(source.list_messages()), rules, DecisionPolicy(), None)
    return store, source, rules, store.save_run("none", results)


def test_review_queue_contains_only_review_decisions(
    setup: tuple[Store, SyntheticMailSource, RulesEngine, int],
) -> None:
    store, _, _, run_id = setup
    rows = review.pending(store, run_id)
    assert rows
    assert all(r.action == "review" for r in rows)


def test_nothing_is_planned_without_approval_except_auto_delete(
    setup: tuple[Store, SyntheticMailSource, RulesEngine, int],
) -> None:
    store, _, rules, run_id = setup
    assert executor.plan(store, run_id, rules).senders == ["notifications@chirpnet.test"]


def test_dry_run_is_default_and_moves_nothing(
    setup: tuple[Store, SyntheticMailSource, RulesEngine, int],
) -> None:
    store, source, rules, run_id = setup
    before = len(list(source.list_messages()))
    report = executor.execute(store, source, run_id, rules)

    assert report.dry_run
    assert report.planned
    assert len(list(source.list_messages())) == before
    assert all(a.dry_run for a in store.actions(run_id))
    assert store.deleted_message_ids() == set()


def test_execute_then_undo(setup: tuple[Store, SyntheticMailSource, RulesEngine, int]) -> None:
    store, source, rules, run_id = setup
    row = review.pending(store, run_id)[0]
    review.approve(store, row)

    report = executor.execute(store, source, run_id, rules, dry_run=False)
    assert set(row.message_ids) <= set(report.moved)
    assert set(report.moved) == store.deleted_message_ids()

    restored = executor.undo(store, source, run_id)
    assert set(restored) == set(report.moved)
    assert store.deleted_message_ids() == set()


def test_rejected_senders_are_never_moved(
    setup: tuple[Store, SyntheticMailSource, RulesEngine, int],
) -> None:
    store, source, rules, run_id = setup
    row = review.pending(store, run_id)[0]
    review.reject(store, row)
    report = executor.execute(store, source, run_id, rules, dry_run=False)
    assert row.sender not in report.senders


def test_executor_refuses_never_touch_even_if_approved(
    setup: tuple[Store, SyntheticMailSource, RulesEngine, int],
) -> None:
    store, source, _, run_id = setup
    row = review.pending(store, run_id)[0]
    review.approve(store, row)
    stricter = RulesEngine(RulesConfig(never_touch=[row.sender]))

    report = executor.execute(store, source, run_id, stricter, dry_run=False)
    assert row.sender in report.blocked_senders
    assert not set(row.message_ids) & set(report.moved)


def test_cannot_review_a_decision_that_needs_no_review(
    setup: tuple[Store, SyntheticMailSource, RulesEngine, int],
) -> None:
    store, _, _, run_id = setup
    keep = next(r for r in store.decisions(run_id) if r.review_status == ReviewStatus.NOT_REQUIRED)
    with pytest.raises(ValueError, match="does not require review"):
        store.set_review(keep.id, ReviewStatus.APPROVED)


def test_cli_end_to_end(tmp_path: Path) -> None:
    runner = CliRunner()
    db = str(tmp_path / "state.db")

    result = runner.invoke(app, ["triage", "--db", db, "--classifier", "none"])
    assert result.exit_code == 0, result.output
    assert "Run 1" in result.output

    result = runner.invoke(app, ["review", "--db", db, "--approve-band", "high"])
    assert result.exit_code == 0, result.output
    assert "Approved" in result.output

    result = runner.invoke(app, ["execute", "--db", db])
    assert result.exit_code == 0, result.output
    assert "DRY-RUN" in result.output

    result = runner.invoke(app, ["execute", "--db", db, "--execute"])
    assert "EXECUTED" in result.output

    result = runner.invoke(app, ["undo", "1", "--db", db])
    assert "Restored" in result.output

    result = runner.invoke(app, ["audit", "--db", db])
    assert result.exit_code == 0, result.output


def test_cli_interactive_review(tmp_path: Path) -> None:
    runner = CliRunner()
    db = str(tmp_path / "state.db")
    runner.invoke(app, ["triage", "--db", db, "--classifier", "none"])
    result = runner.invoke(app, ["review", "--db", db], input="a\nr\nq\n")
    assert result.exit_code == 0, result.output
    store = Store(tmp_path / "state.db")
    statuses = [r.review_status for r in store.decisions(1)]
    assert statuses.count("approved") == 1
    assert statuses.count("rejected") == 1
