"""Core data models shared across the pipeline."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class Label(StrEnum):
    """Ground-truth / predicted category for a sender."""

    PROMO = "promo"
    KEEP = "keep"


class EmailMessage(BaseModel):
    """Metadata of one email message.

    Mirrors the subset of Microsoft Graph fields the agent is allowed to read
    (design §4.2): no full bodies, no attachments, only a truncated preview.
    """

    model_config = ConfigDict(frozen=True)

    id: str
    sender: str
    sender_name: str
    subject: str
    received_at: datetime
    preview: str
    has_list_unsubscribe: bool

    @property
    def sender_domain(self) -> str:
        return self.sender.rsplit("@", 1)[-1].lower()

    @property
    def sender_local_part(self) -> str:
        return self.sender.rsplit("@", 1)[0].lower()


class SenderProfile(BaseModel):
    """All messages from one sender, aggregated. Decisions are made per sender."""

    model_config = ConfigDict(frozen=True)

    address: str
    display_name: str
    message_ids: tuple[str, ...]
    sample_subjects: tuple[str, ...]
    list_unsubscribe_share: float

    @property
    def domain(self) -> str:
        return self.address.rsplit("@", 1)[-1].lower()

    @property
    def local_part(self) -> str:
        return self.address.rsplit("@", 1)[0].lower()

    @property
    def message_count(self) -> int:
        return len(self.message_ids)


def group_by_sender(messages: Iterable[EmailMessage], sample_size: int = 5) -> list[SenderProfile]:
    """Group messages by sender address (case-insensitive), most recent first."""
    groups: dict[str, list[EmailMessage]] = defaultdict(list)
    for message in messages:
        groups[message.sender.lower()].append(message)

    profiles = []
    for address, items in groups.items():
        items.sort(key=lambda m: m.received_at, reverse=True)
        unique_subjects = list(dict.fromkeys(m.subject for m in items))
        profiles.append(
            SenderProfile(
                address=address,
                display_name=items[0].sender_name,
                message_ids=tuple(m.id for m in items),
                sample_subjects=tuple(unique_subjects[:sample_size]),
                list_unsubscribe_share=sum(m.has_list_unsubscribe for m in items) / len(items),
            )
        )
    return sorted(profiles, key=lambda p: (-p.message_count, p.address))
