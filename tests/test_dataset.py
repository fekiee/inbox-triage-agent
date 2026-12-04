from collections import Counter
from pathlib import Path

from inbox_triage.dataset import (
    DATA_DIR,
    LABELS_FILE,
    MAILBOX_FILE,
    SENDERS,
    Split,
    generate,
    load_labels,
    write_fixtures,
)
from inbox_triage.models import Label
from inbox_triage.sources import SyntheticMailSource

RESERVED_SUFFIXES = (".test", "@example.com", "@example.net")


def test_generation_is_deterministic() -> None:
    assert generate() == generate()


def test_committed_fixtures_match_generator(tmp_path: Path) -> None:
    write_fixtures(tmp_path)
    for name in (MAILBOX_FILE, LABELS_FILE):
        assert (tmp_path / name).read_text() == (DATA_DIR / name).read_text(), (
            f"{name} is stale: run `uv run python -m inbox_triage.dataset`"
        )


def test_every_sender_uses_a_reserved_domain() -> None:
    assert all(s.address.endswith(RESERVED_SUFFIXES) for s in SENDERS)


def test_every_message_sender_has_exactly_one_label() -> None:
    messages, labels = generate()
    labelled = [lbl.sender for lbl in labels]
    assert len(labelled) == len(set(labelled))
    assert {m.sender for m in messages} == set(labelled)


def test_dataset_size_and_balance() -> None:
    messages, labels = generate()
    assert 300 <= len(messages) <= 500
    counts = Counter(lbl.label for lbl in labels)
    assert counts[Label.PROMO] >= 20
    assert counts[Label.KEEP] >= 20


def test_split_is_stratified_by_label() -> None:
    labels = load_labels()
    for label in Label:
        group = [lbl for lbl in labels if lbl.label is label]
        test_share = sum(lbl.split is Split.TEST for lbl in group) / len(group)
        assert 0.2 <= test_share <= 0.4


def test_dataset_contains_hard_cases() -> None:
    kinds = {lbl.kind for lbl in load_labels()}
    assert {"transactional", "wanted_newsletter", "promo_hard", "bank"} <= kinds


def test_synthetic_source_soft_delete_and_restore() -> None:
    source = SyntheticMailSource.from_jsonl(DATA_DIR / MAILBOX_FILE)
    first, second = list(source.list_messages())[:2]
    total = len(list(source.list_messages()))

    assert source.move_to_deleted_items([first.id, "unknown-id"]) == [first.id]
    assert source.move_to_deleted_items([first.id]) == []  # idempotent
    assert len(list(source.list_messages())) == total - 1
    assert first.id in source.deleted_ids

    assert source.restore([first.id, second.id]) == [first.id]
    assert len(list(source.list_messages())) == total
