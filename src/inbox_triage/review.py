"""Approval queue (human in the loop): list pending senders and record decisions."""

from __future__ import annotations

from inbox_triage.store import DecisionRow, ReviewStatus, Store

BAND_ORDER = {"high": 0, "medium": 1, "low": 2, None: 3}


def pending(store: Store, run_id: int) -> list[DecisionRow]:
    """Senders awaiting review, most confident first, then by message count."""
    rows = [r for r in store.decisions(run_id) if r.review_status == ReviewStatus.PENDING]
    return sorted(rows, key=lambda r: (BAND_ORDER.get(r.band, 3), -len(r.message_ids), r.sender))


def approve(store: Store, row: DecisionRow) -> None:
    store.set_review(row.id, ReviewStatus.APPROVED)


def reject(store: Store, row: DecisionRow) -> None:
    store.set_review(row.id, ReviewStatus.REJECTED)
