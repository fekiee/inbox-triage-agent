"""Mail sources: where messages come from and where actions are applied.

`MailSource` is the contract the rest of the pipeline depends on. v0 ships a
synthetic, file-backed implementation; v1 adds a Microsoft Graph implementation
behind the same interface, so callers do not change.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Protocol

from inbox_triage.models import EmailMessage


class MailSource(Protocol):
    """A mailbox the agent can read from and act on."""

    def list_messages(self) -> Iterator[EmailMessage]:
        """Yield metadata for every message still in the inbox."""
        ...

    def move_to_deleted_items(self, message_ids: Iterable[str]) -> list[str]:
        """Move messages to Deleted Items (soft delete). Return the ids moved.

        Implementations must never delete permanently.
        """
        ...

    def restore(self, message_ids: Iterable[str]) -> list[str]:
        """Move messages back from Deleted Items to the inbox. Return the ids restored."""
        ...


class SyntheticMailSource:
    """In-memory mailbox loaded from a JSONL fixture of fictional messages.

    Deletions only change in-memory state; the fixture file is never modified.
    """

    def __init__(self, messages: Iterable[EmailMessage]) -> None:
        self._messages: dict[str, EmailMessage] = {m.id: m for m in messages}
        self._deleted: set[str] = set()

    @classmethod
    def from_jsonl(cls, path: Path) -> SyntheticMailSource:
        with path.open(encoding="utf-8") as fh:
            messages = [
                EmailMessage.model_validate(json.loads(line)) for line in fh if line.strip()
            ]
        return cls(messages)

    def list_messages(self) -> Iterator[EmailMessage]:
        for message_id, message in self._messages.items():
            if message_id not in self._deleted:
                yield message

    def move_to_deleted_items(self, message_ids: Iterable[str]) -> list[str]:
        moved = [i for i in message_ids if i in self._messages and i not in self._deleted]
        self._deleted.update(moved)
        return moved

    def restore(self, message_ids: Iterable[str]) -> list[str]:
        restored = [i for i in message_ids if i in self._deleted]
        self._deleted.difference_update(restored)
        return restored

    @property
    def deleted_ids(self) -> frozenset[str]:
        return frozenset(self._deleted)
