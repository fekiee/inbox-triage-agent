# ADR-0001 — LLM provider, model and output format for sender classification

| | |
|---|---|
| **Status** | Accepted |
| **Date** | 2026-12-04 |
| **Issue** | #14 |

## Context

The rules engine resolves the obvious senders (allowlist, approved senders,
clear promotional signals). On the synthetic mailbox it decides 22 of 54
senders with zero false positives; the remaining 32 are ambiguous: promos with
no `List-Unsubscribe` header, transactional mail from marketing domains,
newsletters the user wants to keep. Those need judgement, not more regexes.

Facts that constrain the choice:

- Deleting a legitimate email is far worse than keeping a promotion.
- Only metadata may leave the machine (sender, display name, a few subjects,
  `List-Unsubscribe` share). No bodies, no previews (design §6).
- The output feeds code (the decision policy), so it must be machine-checkable.
- Classification is per sender, so the number of calls is small (tens to a
  few hundred per mailbox), and cost should stay close to zero.

## Decision

1. **Provider: Anthropic Claude via the official Python SDK**, behind the
   `Classifier` protocol so the provider can be swapped.
2. **Default model: `claude-haiku-5-5`** (the smallest current tier),
   overridable with `INBOX_TRIAGE_MODEL`. Sender classification is a short,
   well-scoped task; a larger model is only worth it if the eval harness
   shows a precision gap.
3. **Structured outputs**: `messages.parse(output_format=Classification)`
   constrains the response to a Pydantic schema
   (`category`, `confidence` 0–1, `reason`). Invalid output fails loudly
   instead of reaching the policy.
4. **The model only recommends.** The decision policy maps confidence to
   bands; only senders on the user's `auto_delete` list are deleted without
   review.
5. **Recorded classifications for evaluation**: a real run is recorded once
   (`RecordedClassifier`) and replayed in CI, so tests and eval need no API
   key and cost nothing.

## Alternatives considered

| Option | Why not (for v0) |
|---|---|
| Free-text answer parsed with regex | Brittle; silent failures when the format drifts |
| Forced tool use as a schema carrier | Works, but structured outputs express the intent directly and validate against the same Pydantic model |
| Larger model (Sonnet / Opus) by default | Higher cost and latency for a short classification; revisit if eval shows errors Haiku cannot fix |
| Local model (Ollama) | Zero cost and fully local, but more setup and weaker on ambiguous cases; kept as v2 option #20, comparable through the same interface and eval |
| Classify every email individually | 5–10× more calls than per-sender, and individual subjects carry less signal than a sender's history |

## Consequences

- Positive: validated, typed output; the provider is swappable; CI is
  deterministic and free; the safety model does not depend on the LLM
  being right.
- Negative: confidence values are self-reported by the model and need
  calibration against the eval set before thresholds are trusted.
- Negative: sender metadata (addresses and subjects) is sent to a third-party
  API. Acceptable for a personal tool under the provider's data terms;
  an enterprise deployment would need a data-processing review.
- Follow-up: tune `high_threshold` / `medium_threshold` on the **dev** split,
  report final numbers on the **test** split (#19).
