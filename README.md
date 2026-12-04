# inbox-triage-agent

[![CI](https://github.com/fekiee/inbox-triage-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/fekiee/inbox-triage-agent/actions/workflows/ci.yml)

A **human-in-the-loop agent** that finds promotional email and moves it to
Deleted Items — only after a person approves. Deterministic rules handle the
obvious senders, **Claude** classifies the ambiguous ones with structured
outputs and a confidence score, and a decision policy turns that into
*keep / review / delete*. Every action is dry-run by default, audited and
reversible. The same pipeline is exposed to **Claude Code over MCP**.

> **v0 — demo** runs end-to-end on a **synthetic, labelled mailbox**
> (365 fictional messages, 54 senders). The Microsoft Graph connector for a
> real Outlook.com inbox is planned for v1 behind the same interface.

## Why

A personal Outlook.com inbox had ~46,800 emails, most of them marketing.
Built-in tools work one sender at a time and have no notion of confidence or
review. Deleting one legitimate email (a bank alert, a receipt) is far worse
than keeping a promotion, so the design optimises for **precision and a
near-zero false-positive rate**, not for automation at any cost.

## Architecture

```mermaid
flowchart LR
    S[MailSource<br/>synthetic now · Graph in v1] -->|metadata only| G[Group by sender]
    G --> R{Rules engine<br/>rules.yaml}
    R -->|never_touch| K[Keep]
    R -->|auto_delete| X[Executor]
    R -->|likely_promo| Q[Review queue]
    R -->|unknown| C[Claude classifier<br/>structured output]
    C --> P{Decision policy<br/>confidence bands}
    P -->|high / medium| Q
    P -->|low or keep| K
    Q -->|human approves| X
    X -->|dry-run by default| A[(Audit log · SQLite)]
    X -->|--execute| D[Deleted Items<br/>recoverable · undo]
    M[MCP server] -. same tools and checks .-> R
```

| Component | Module | Notes |
|---|---|---|
| Mail source | `sources.py` | `MailSource` protocol; `SyntheticMailSource` for v0 |
| Rules engine | `rules.py` | `never_touch` > `auto_delete` > heuristics (≥2 signals) > unknown |
| Classifier | `classifier/` | `Classifier` protocol; Claude via `messages.parse(output_format=…)`; recorded replay for CI |
| Decision policy | `policy.py` | Bands: high ≥ 0.9, medium ≥ 0.6, low → keep. Only `auto_delete` deletes without review |
| Approval queue | `review.py`, `cli.py` | Grouped by sender, interactive or bulk by band |
| Executor | `executor.py` | Dry-run default, `--execute` to apply, re-checks `never_touch`, `undo` |
| State + audit | `store.py` | SQLite: runs, decisions, actions |
| Evaluation | `evaluation.py` | Precision / recall / FPR per mode and split |
| MCP server | `mcp_server.py` | Read-only tools + one destructive tool with server-side checks |

## Quickstart (synthetic data, no API key needed)

```bash
uv sync
uv run inbox-triage triage                       # decide every sender, save run 1
uv run inbox-triage review                       # approve / reject senders in the queue
uv run inbox-triage execute                      # DRY-RUN: shows what would move
uv run inbox-triage execute --execute            # move approved messages (synthetic mailbox)
uv run inbox-triage undo 1                       # restore everything run 1 moved
uv run inbox-triage audit                        # audit log
uv run inbox-triage eval --split test            # metrics against ground truth
```

### With Claude

```bash
export ANTHROPIC_API_KEY=...                     # never commit it
uv run inbox-triage record                       # classify the 54 synthetic senders once
uv run inbox-triage triage --classifier recorded # replay, free and deterministic
uv run inbox-triage triage --classifier claude   # or call the API live
```

Only metadata is sent: sender address, display name, up to five subjects and
the share of messages with a `List-Unsubscribe` header. No bodies or previews.
Default model: `claude-haiku-5-5` (override with `INBOX_TRIAGE_MODEL`).

## Safety model

- **`never_touch` always wins** — checked by the rules engine *and* again by
  the executor and the MCP tool right before acting.
- **The LLM only recommends.** Only senders on the user's `auto_delete` list
  are moved without review; everything else needs explicit approval.
- **Dry-run by default.** Moving requires `--execute` (CLI) or `execute=true` (MCP).
- **Soft delete only** — Deleted Items, never permanent delete; `undo <run_id>`.
- **Audited** — every planned or executed move is recorded with run, sender and time.
- **Data minimisation** — metadata only; synthetic data in the repo; state, logs,
  exports, token caches and personal `rules.yaml` are git-ignored.

## Evaluation

Ground truth is per sender (`data/synthetic/labels.csv`), split 70/30 into
**dev** (for tuning rules and thresholds) and **test** (held out for reporting).
"Positive" = flagged as promotional. The synthetic mailbox deliberately
includes hard cases: transactional mail from marketing domains, bank alerts
from `noreply@` addresses, newsletters the user wants, promos with no
unsubscribe header, and bank marketing from an allowlisted domain.

Rules only, current results:

| Split | Precision | Recall | FPR | Emails at risk |
|---|---|---|---|---|
| test | 100.0% | 75.0% | 0.0% | 0 |
| all | 100.0% | 48.1% | 0.0% | 0 |

The rules are safe but miss half the promotions; that gap is what the
classifier closes. Run `uv run inbox-triage record` once with an API key, then
`uv run inbox-triage eval --split test` to compare **rules only / LLM only /
rules + LLM** (results table to be added from the recorded run).

## Use it from Claude Code (MCP)

The repo ships `.mcp.json`, so opening the project in Claude Code offers the
`inbox-triage` server. Manual registration:

```bash
claude mcp add inbox-triage -- uv run inbox-triage-mcp
```

Tools: `list_senders`, `get_sender` (read-only) and
`move_sender_to_deleted_items` (destructive, dry-run unless `execute=true`,
refuses `never_touch`). Resource: `rules://current`. Try: *"Which senders look
promotional? Show me the samples, then dry-run moving the top three."*

## Design decisions

- [Design doc](docs/design.md) · [Backlog](docs/backlog.md)
- [ADR-0001 — LLM provider, model and output format](docs/adr/0001-llm-provider-and-model.md)
- [ADR-0002 — Expose the pipeline through our own MCP server](docs/adr/0002-add-mcp-server.md)

## Roadmap

- **v0 — demo** (this): synthetic data, rules, Claude classifier, review, executor, eval, MCP.
- **v1**: Microsoft Graph source (device-code OAuth, `Mail.ReadWrite`), feedback loop
  (approvals → `auto_delete`, rejections → `never_touch`), run report.
- **v2**: cost tracking and Batch API, golden dataset from the real mailbox, optional local model.
- **v3**: web approval UI, scheduled runs.

## Development

```bash
uv sync                      # install dependencies (exact versions from uv.lock)
uv run pre-commit install    # run ruff and hygiene checks on every commit
uv run pytest                # tests
uv run ruff check . && uv run ruff format --check .   # lint
uv run mypy                  # type check (strict)
```

### Continuous integration

Every pull request runs `.github/workflows/ci.yml`: `uv sync --locked`, ruff (lint + format), mypy (strict) and pytest.

### Branch protection on `main`

Configured in **Settings → Branches → Branch protection rules** (or **Rulesets**) for `main`:

- Require a pull request before merging (no direct pushes)
- Require status checks to pass: **Lint, types and tests**
- Require branches to be up to date before merging

## License

MIT — see [LICENSE](LICENSE).
