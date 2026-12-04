import asyncio
from pathlib import Path

import pytest

from inbox_triage.dataset import DATA_DIR, MAILBOX_FILE
from inbox_triage.mcp_server import TriageTools, build_server
from inbox_triage.store import Store

RULES = DATA_DIR / "synthetic_rules.yaml"


@pytest.fixture
def tools() -> TriageTools:
    return TriageTools(DATA_DIR / MAILBOX_FILE, RULES, Store(":memory:"))


def test_list_candidates_excludes_kept_senders(tools: TriageTools) -> None:
    candidates = tools.list_senders()
    assert candidates
    assert all(c["policy_action"] != "keep" for c in candidates)
    assert len(tools.list_senders(only_candidates=False)) > len(candidates)


def test_get_sender_returns_metadata_only(tools: TriageTools) -> None:
    info = tools.get_sender("deals@novamart.test")
    assert info["rule_verdict"] == "likely_promo"
    assert info["sample_subjects"]
    assert "preview" not in info


def test_move_refuses_never_touch(tools: TriageTools) -> None:
    result = tools.move_sender_to_deleted_items("offers@harbourbank.test", execute=True)
    assert result["status"] == "refused"
    assert tools.store.deleted_message_ids() == set()


def test_move_is_dry_run_by_default_and_audited(tools: TriageTools) -> None:
    result = tools.move_sender_to_deleted_items("deals@novamart.test")
    assert result["status"] == "dry_run"
    assert tools.store.deleted_message_ids() == set()
    assert all(a.dry_run for a in tools.store.actions(tools.run_id))
    assert len(tools.store.actions(tools.run_id)) == result["would_move"]


def test_move_with_execute_moves_and_persists(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    tools = TriageTools(DATA_DIR / MAILBOX_FILE, RULES, Store(db))
    result = tools.move_sender_to_deleted_items("deals@novamart.test", execute=True)
    assert result["status"] == "moved"
    assert tools.get_sender("deals@novamart.test")["error"]

    restarted = TriageTools(DATA_DIR / MAILBOX_FILE, RULES, Store(db))
    assert "error" in restarted.get_sender("deals@novamart.test")


def test_server_registers_tools_with_safety_annotations(tools: TriageTools) -> None:
    server = build_server(tools)
    registered = {t.name: t for t in asyncio.run(server.list_tools())}

    assert set(registered) == {"list_senders", "get_sender", "move_sender_to_deleted_items"}
    move = registered["move_sender_to_deleted_items"].annotations
    assert move is not None and move.destructive_hint is True
    read = registered["get_sender"].annotations
    assert read is not None and read.read_only_hint is True


def test_rules_resource(tools: TriageTools) -> None:
    text = tools.rules_document()
    assert "never_touch" in text
    assert "high_threshold" in text
