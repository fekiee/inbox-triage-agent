from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from inbox_triage.classifier import Classification
from inbox_triage.classifier.claude import ClaudeClassifier, render_profile
from inbox_triage.classifier.recorded import RecordedClassifier, record
from inbox_triage.models import Label, SenderProfile

PROFILE = SenderProfile(
    address="deals@shop.test",
    display_name="Shop",
    message_ids=("m1", "m2"),
    sample_subjects=("40% off everything", "Last chance"),
    list_unsubscribe_share=1.0,
)


class FakeMessages:
    """Stands in for `anthropic.Anthropic().messages` — no network in tests."""

    def __init__(self, output: Classification | None) -> None:
        self.output = output
        self.calls: list[dict[str, Any]] = []

    def parse(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        return SimpleNamespace(
            parsed_output=self.output,
            usage=SimpleNamespace(input_tokens=120, output_tokens=30),
        )


def fake_client(output: Classification | None) -> Any:
    return SimpleNamespace(messages=FakeMessages(output))


def test_claude_classifier_requests_structured_output_and_tracks_usage() -> None:
    expected = Classification(category=Label.PROMO, confidence=0.97, reason="Discount campaign.")
    client = fake_client(expected)
    classifier = ClaudeClassifier(client=client, model="test-model")

    assert classifier.classify(PROFILE) == expected
    call = client.messages.calls[0]
    assert call["output_format"] is Classification
    assert call["model"] == "test-model"
    assert classifier.input_tokens == 120
    assert classifier.output_tokens == 30


def test_claude_classifier_raises_without_structured_output() -> None:
    with pytest.raises(ValueError, match="No structured output"):
        ClaudeClassifier(client=fake_client(None), model="m").classify(PROFILE)


def test_prompt_contains_metadata_only() -> None:
    text = render_profile(PROFILE)
    assert "deals@shop.test" in text
    assert "40% off everything" in text
    assert "preview" not in text.lower()


def test_classification_schema_rejects_out_of_range_confidence() -> None:
    with pytest.raises(ValidationError):
        Classification(category=Label.PROMO, confidence=1.5, reason="x")


def test_recorded_classifier_round_trip(tmp_path: Path) -> None:
    expected = Classification(category=Label.KEEP, confidence=0.8, reason="Receipts.")
    path = tmp_path / "recorded.json"
    record(ClaudeClassifier(client=fake_client(expected), model="m"), [PROFILE], "m", path)

    replay = RecordedClassifier.from_json(path)
    assert replay.classify(PROFILE) == expected


def test_recorded_classifier_fails_loudly_for_unknown_sender() -> None:
    with pytest.raises(KeyError, match="deals@shop.test"):
        RecordedClassifier({}).classify(PROFILE)
