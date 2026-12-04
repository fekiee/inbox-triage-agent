"""Core data models shared across the pipeline."""

from __future__ import annotations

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
