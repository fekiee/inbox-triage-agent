# ADR-0002 — Expose the triage pipeline through our own MCP server

| | |
|---|---|
| **Status** | Accepted |
| **Date** | 2026-12-04 |
| **Issue** | #26 |
| **Author** | Jin (draft 2026-11-23), completed with Claude Code |

## Context

The application reads messages from a mailbox, classifies senders and, based
on rules, decides between three outcomes: ask for approval, skip, or move to
Deleted Items. The Model Context Protocol (MCP) is the standard way for an
MCP host such as Claude Code to call external tools. Exposing the pipeline
over MCP lets a user drive the clean-up conversationally ("show me the
newsletters I never open") while the application stays in control.

Constraints:

- **Safety.** Moving to Deleted Items is a destructive action. Accidental
  deletions must be prevented by the server, not left to the model.
- **Authentication.** Outlook.com requires OAuth (v1). Token handling must
  stay inside our code, never inside a third-party server.
- **Effort.** Mature Outlook/Graph MCP servers exist, but depending on one we
  do not control has its own cost.

Roles: **Claude Code is the host/client** and the model is the "brain";
the application exposes an **MCP server** with the "hands". Claude only
**recommends**; the decision is made by our code (`rules.yaml` +
`policy.py`), consistent with the CLAUDE.md rule "the LLM never triggers an
action directly".

## Decision

**Build a thin MCP server of our own** (`inbox_triage.mcp_server`, Python MCP
SDK, stdio transport) on top of the existing pipeline, shipped in **v0**.

Tools (metadata only, never previews or bodies):

| Tool | Annotation | Behaviour |
|---|---|---|
| `list_senders` | read-only | Senders with rule verdict and policy action |
| `get_sender` | read-only | Message count, sample subjects, rule verdict |
| `move_sender_to_deleted_items` | destructive | Dry-run unless `execute=true`; refuses `never_touch`; audited |

Resource: `rules://current` — the active rules and confidence thresholds,
read-only.

Approval: the destructive annotation makes Claude Code ask the user before
each call (permission prompt). MCP elicitation is a possible later upgrade.

## Alternatives considered

| Option | Why not |
|---|---|
| Reuse a third-party Outlook/Graph MCP server | It would expose generic mail tools (including permanent delete) and could not enforce `never_touch`, dry-run by default or our audit log. Safety would depend on the model behaving. |
| No MCP; CLI only | Works, but misses the agentic interface the project is meant to demonstrate. The CLI remains for scripted runs. |
| Put thresholds/rules in the tool arguments | The caller could loosen them. Policy lives server-side, exposed read-only. |
| Milestone `v1.5` after the Graph client | MCP depends only on the rules engine and the `MailSource` interface, so it works on synthetic data now and on Graph later without changes. |

## Consequences

- Positive: safety rules are enforced in one place, whichever client calls
  the tools; the server works unchanged when `GraphMailSource` lands in v1.
- Positive: tool logic (`TriageTools`) is separate from the transport and
  fully unit-tested without a running host.
- Negative: we maintain the server ourselves (small: ~150 lines).
- Negative: email subjects reach the host model; they are untrusted input.
  The server instructions tell the host to treat them as data, and no tool
  can act outside the safety checks regardless of what the model is told.
