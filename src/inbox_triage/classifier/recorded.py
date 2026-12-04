"""Replay classifications recorded from a real run (used by eval and CI)."""

from __future__ import annotations

import json
from pathlib import Path

from inbox_triage.classifier import Classification, Classifier
from inbox_triage.models import SenderProfile


class RecordedClassifier:
    """Returns stored classifications; never calls an API."""

    def __init__(self, recordings: dict[str, Classification]) -> None:
        self._recordings = recordings

    @classmethod
    def from_json(cls, path: Path) -> RecordedClassifier:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            {sender: Classification.model_validate(c) for sender, c in raw["results"].items()}
        )

    def classify(self, profile: SenderProfile) -> Classification:
        try:
            return self._recordings[profile.address]
        except KeyError:
            raise KeyError(f"No recorded classification for {profile.address}") from None


def record(classifier: Classifier, profiles: list[SenderProfile], model: str, path: Path) -> None:
    """Classify every profile once and store the results for replay."""
    results = {p.address: classifier.classify(p).model_dump(mode="json") for p in profiles}
    payload = {"model": model, "results": dict(sorted(results.items()))}
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
