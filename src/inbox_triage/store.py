"""SQLite state store: runs, per-sender decisions and the audit log of actions."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from sqlalchemy import ForeignKey, String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from inbox_triage.pipeline import SenderDecision


def utcnow() -> datetime:
    return datetime.now(UTC)


class ReviewStatus(StrEnum):
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Base(DeclarativeBase):
    pass


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(default=utcnow)
    classifier: Mapped[str] = mapped_column(String(64))
    stats_json: Mapped[str] = mapped_column(default="{}")


class DecisionRow(Base):
    __tablename__ = "decisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    sender: Mapped[str] = mapped_column(String(320))
    display_name: Mapped[str] = mapped_column(String(200))
    message_ids_json: Mapped[str]
    sample_subjects_json: Mapped[str]
    action: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(16))
    band: Mapped[str | None] = mapped_column(String(16))
    confidence: Mapped[float | None]
    reasons_json: Mapped[str]
    review_status: Mapped[str] = mapped_column(String(16))
    reviewed_at: Mapped[datetime | None]

    @property
    def message_ids(self) -> list[str]:
        return list(json.loads(self.message_ids_json))

    @property
    def sample_subjects(self) -> list[str]:
        return list(json.loads(self.sample_subjects_json))

    @property
    def reasons(self) -> list[str]:
        return list(json.loads(self.reasons_json))


class ActionRow(Base):
    """Audit log: one row per message touched (or that would have been, in dry-run)."""

    __tablename__ = "actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    message_id: Mapped[str] = mapped_column(String(64))
    sender: Mapped[str] = mapped_column(String(320))
    action: Mapped[str] = mapped_column(String(32))  # move_to_deleted | restore
    dry_run: Mapped[bool]
    executed_at: Mapped[datetime] = mapped_column(default=utcnow)


class Store:
    def __init__(self, path: Path | str) -> None:
        url = "sqlite://" if str(path) == ":memory:" else f"sqlite:///{path}"
        self.engine = create_engine(url)
        Base.metadata.create_all(self.engine)

    def session(self) -> Session:
        return Session(self.engine, expire_on_commit=False)

    def save_run(self, classifier: str, results: list[SenderDecision]) -> int:
        from inbox_triage.policy import Action

        with self.session() as s:
            run = Run(classifier=classifier)
            s.add(run)
            s.flush()
            for r in results:
                needs_review = r.decision.action is Action.REVIEW
                s.add(
                    DecisionRow(
                        run_id=run.id,
                        sender=r.profile.address,
                        display_name=r.profile.display_name,
                        message_ids_json=json.dumps(list(r.profile.message_ids)),
                        sample_subjects_json=json.dumps(list(r.profile.sample_subjects)),
                        action=r.decision.action.value,
                        source=r.decision.source,
                        band=r.decision.band.value if r.decision.band else None,
                        confidence=r.decision.confidence,
                        reasons_json=json.dumps(list(r.decision.reasons)),
                        review_status=(
                            ReviewStatus.PENDING if needs_review else ReviewStatus.NOT_REQUIRED
                        ).value,
                        reviewed_at=None,
                    )
                )
            run.stats_json = json.dumps(_stats(results))
            s.commit()
            return run.id

    def latest_run_id(self) -> int | None:
        with self.session() as s:
            return s.scalar(select(Run.id).order_by(Run.id.desc()).limit(1))

    def decisions(self, run_id: int) -> list[DecisionRow]:
        with self.session() as s:
            query = select(DecisionRow).where(DecisionRow.run_id == run_id).order_by(DecisionRow.id)
            return list(s.scalars(query))

    def set_review(self, decision_id: int, status: ReviewStatus) -> None:
        with self.session() as s:
            row = s.get_one(DecisionRow, decision_id)
            if row.review_status == ReviewStatus.NOT_REQUIRED:
                raise ValueError(f"{row.sender} does not require review")
            row.review_status = status.value
            row.reviewed_at = utcnow()
            s.commit()

    def record_actions(
        self, run_id: int, items: list[tuple[str, str]], action: str, *, dry_run: bool
    ) -> None:
        with self.session() as s:
            s.add_all(
                ActionRow(
                    run_id=run_id, message_id=mid, sender=sender, action=action, dry_run=dry_run
                )
                for mid, sender in items
            )
            s.commit()

    def actions(self, run_id: int | None = None) -> list[ActionRow]:
        with self.session() as s:
            query = select(ActionRow).order_by(ActionRow.id)
            if run_id is not None:
                query = query.where(ActionRow.run_id == run_id)
            return list(s.scalars(query))

    def deleted_message_ids(self) -> set[str]:
        """Messages currently in Deleted Items according to executed (non-dry-run) actions."""
        deleted: set[str] = set()
        for row in self.actions():
            if row.dry_run:
                continue
            if row.action == "move_to_deleted":
                deleted.add(row.message_id)
            elif row.action == "restore":
                deleted.discard(row.message_id)
        return deleted


def _stats(results: list[SenderDecision]) -> dict[str, int]:
    stats: dict[str, int] = {"senders": len(results), "llm_calls": 0}
    for r in results:
        key = f"action_{r.decision.action.value}"
        stats[key] = stats.get(key, 0) + 1
        stats["llm_calls"] += r.classification is not None
    return stats
