"""Executor: moves approved messages to Deleted Items. Dry-run by default.

Defence in depth: even if a decision row says "delete", the executor re-checks
the current ``never_touch`` rules and refuses to touch a protected sender.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from inbox_triage.models import SenderProfile
from inbox_triage.policy import Action
from inbox_triage.rules import RulesEngine, RuleVerdict
from inbox_triage.sources import MailSource
from inbox_triage.store import ReviewStatus, Store

MOVE = "move_to_deleted"
RESTORE = "restore"


@dataclass
class ExecutionReport:
    run_id: int
    dry_run: bool
    planned: list[tuple[str, str]] = field(default_factory=list)  # (message_id, sender)
    moved: list[str] = field(default_factory=list)
    blocked_senders: list[str] = field(default_factory=list)

    @property
    def senders(self) -> list[str]:
        return sorted({sender for _, sender in self.planned})


def _is_protected(rules: RulesEngine, sender: str) -> bool:
    probe = SenderProfile(
        address=sender,
        display_name="",
        message_ids=(),
        sample_subjects=(),
        list_unsubscribe_share=0.0,
    )
    return rules.evaluate(probe).verdict is RuleVerdict.NEVER_TOUCH


def plan(store: Store, run_id: int, rules: RulesEngine) -> ExecutionReport:
    """Messages that may be moved: auto_delete senders plus human-approved reviews."""
    report = ExecutionReport(run_id=run_id, dry_run=True)
    for row in store.decisions(run_id):
        approved = row.review_status == ReviewStatus.APPROVED
        if not (row.action == Action.DELETE or approved):
            continue
        if _is_protected(rules, row.sender):
            report.blocked_senders.append(row.sender)
            continue
        report.planned.extend((mid, row.sender) for mid in row.message_ids)
    return report


def execute(
    store: Store, source: MailSource, run_id: int, rules: RulesEngine, *, dry_run: bool = True
) -> ExecutionReport:
    report = plan(store, run_id, rules)
    report.dry_run = dry_run
    if not dry_run:
        moved = set(source.move_to_deleted_items([mid for mid, _ in report.planned]))
        report.planned = [(mid, s) for mid, s in report.planned if mid in moved]
        report.moved = sorted(moved)
    store.record_actions(run_id, report.planned, MOVE, dry_run=dry_run)
    return report


def undo(store: Store, source: MailSource, run_id: int) -> list[str]:
    """Restore every message this run moved to Deleted Items."""
    moved = [
        (a.message_id, a.sender)
        for a in store.actions(run_id)
        if a.action == MOVE and not a.dry_run
    ]
    restored = set(source.restore([mid for mid, _ in moved]))
    store.record_actions(
        run_id, [(m, s) for m, s in moved if m in restored], RESTORE, dry_run=False
    )
    return sorted(restored)
