"""Command-line interface: triage → review → execute (→ undo)."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from inbox_triage import executor, review
from inbox_triage.classifier import Classifier
from inbox_triage.dataset import DATA_DIR, MAILBOX_FILE
from inbox_triage.models import group_by_sender
from inbox_triage.pipeline import triage_senders
from inbox_triage.policy import DecisionPolicy, PolicyConfig
from inbox_triage.rules import RulesConfig, RulesEngine
from inbox_triage.sources import SyntheticMailSource
from inbox_triage.store import Store

app = typer.Typer(
    help="Human-in-the-loop email triage. Nothing is deleted without approval.",
    no_args_is_help=True,
)
console = Console()

DEFAULT_MAILBOX = DATA_DIR / MAILBOX_FILE
DEFAULT_RULES = DATA_DIR / "synthetic_rules.yaml"
DEFAULT_RECORDED = DATA_DIR / "recorded_classifications.json"

MailboxOpt = Annotated[Path, typer.Option(help="Synthetic mailbox (JSONL).")]
RulesOpt = Annotated[Path, typer.Option(help="Rules file (YAML).")]
DbOpt = Annotated[Path, typer.Option(help="SQLite state store (git-ignored).")]
RunOpt = Annotated[int | None, typer.Option(help="Run id (defaults to the latest run).")]


class ClassifierChoice(StrEnum):
    AUTO = "auto"
    NONE = "none"
    RECORDED = "recorded"
    CLAUDE = "claude"


def _load_source(mailbox: Path, store: Store) -> SyntheticMailSource:
    """Load the mailbox and re-apply moves already executed in earlier runs."""
    source = SyntheticMailSource.from_jsonl(mailbox)
    source.move_to_deleted_items(store.deleted_message_ids())
    return source


def _resolve_run(store: Store, run_id: int | None) -> int:
    resolved = run_id if run_id is not None else store.latest_run_id()
    if resolved is None:
        console.print("[red]No runs yet. Run `inbox-triage triage` first.[/red]")
        raise typer.Exit(1)
    return resolved


def _build_classifier(choice: ClassifierChoice, recorded: Path) -> Classifier | None:
    if choice == ClassifierChoice.AUTO:
        choice = ClassifierChoice.RECORDED if recorded.exists() else ClassifierChoice.NONE
        console.print(f"Classifier: [bold]{choice.value}[/bold]")
    if choice == ClassifierChoice.NONE:
        return None
    if choice == ClassifierChoice.RECORDED:
        from inbox_triage.classifier.recorded import RecordedClassifier

        return RecordedClassifier.from_json(recorded)
    from inbox_triage.classifier.claude import ClaudeClassifier

    return ClaudeClassifier()


@app.command()
def triage(
    mailbox: MailboxOpt = DEFAULT_MAILBOX,
    rules: RulesOpt = DEFAULT_RULES,
    db: DbOpt = Path("inbox_triage.db"),
    classifier: Annotated[
        ClassifierChoice,
        typer.Option(
            help="auto = recorded if available, else none; none = rules only; "
            "recorded = replay a recorded run; claude = live API (needs ANTHROPIC_API_KEY)."
        ),
    ] = ClassifierChoice.AUTO,
    recorded: Annotated[Path, typer.Option(help="Recorded classifications.")] = DEFAULT_RECORDED,
    high: Annotated[float, typer.Option(help="High-confidence band threshold.")] = 0.9,
    medium: Annotated[float, typer.Option(help="Medium-confidence band threshold.")] = 0.6,
) -> None:
    """Decide every sender (rules first, LLM only for unknown senders) and save a run."""
    store = Store(db)
    source = _load_source(mailbox, store)
    engine = RulesEngine(RulesConfig.from_yaml(rules))
    policy = DecisionPolicy(PolicyConfig(high_threshold=high, medium_threshold=medium))
    results = triage_senders(
        group_by_sender(source.list_messages()),
        engine,
        policy,
        _build_classifier(classifier, recorded),
    )
    run_id = store.save_run(classifier.value, results)

    table = Table(title=f"Run {run_id} — {len(results)} senders")
    for column in ("Sender", "Msgs", "Action", "Source", "Band", "Conf."):
        table.add_column(column)
    colours = {"keep": "green", "review": "yellow", "delete": "red"}
    for r in results:
        d = r.decision
        table.add_row(
            r.profile.address,
            str(r.profile.message_count),
            f"[{colours[d.action.value]}]{d.action.value}[/]",
            d.source,
            d.band.value if d.band else "",
            f"{d.confidence:.2f}" if d.confidence is not None else "",
        )
    console.print(table)
    console.print(f"Next: [bold]inbox-triage review --run-id {run_id}[/bold]")


@app.command("review")
def review_cmd(
    db: DbOpt = Path("inbox_triage.db"),
    run_id: RunOpt = None,
    approve_band: Annotated[
        str | None, typer.Option(help="Bulk-approve every pending sender in this band (e.g. high).")
    ] = None,
) -> None:
    """Approve or reject senders the policy sent to review."""
    store = Store(db)
    rid = _resolve_run(store, run_id)
    rows = review.pending(store, rid)
    if not rows:
        console.print("Nothing to review.")
        return
    if approve_band:
        selected = [r for r in rows if r.band == approve_band]
        for row in selected:
            review.approve(store, row)
        console.print(f"Approved {len(selected)} sender(s) in band '{approve_band}'.")
        return

    for index, row in enumerate(rows, start=1):
        console.rule(f"[{index}/{len(rows)}] {row.display_name} <{row.sender}>")
        conf = f"{row.confidence:.2f}" if row.confidence is not None else "n/a"
        console.print(f"Messages: {len(row.message_ids)}   Band: {row.band}   Confidence: {conf}")
        for subject in row.sample_subjects:
            console.print(f"  • {subject}")
        for reason in row.reasons:
            console.print(f"  [dim]{reason}[/dim]")
        answer = typer.prompt("[a]pprove delete / [r]eject (keep) / [s]kip / [q]uit", default="s")
        match answer.strip().lower()[:1]:
            case "a":
                review.approve(store, row)
            case "r":
                review.reject(store, row)
            case "q":
                break
            case _:
                continue
    console.print(f"Next: [bold]inbox-triage execute --run-id {rid}[/bold] (dry-run)")


@app.command("execute")
def execute_cmd(
    mailbox: MailboxOpt = DEFAULT_MAILBOX,
    rules: RulesOpt = DEFAULT_RULES,
    db: DbOpt = Path("inbox_triage.db"),
    run_id: RunOpt = None,
    do_execute: Annotated[
        bool, typer.Option("--execute", help="Actually move messages. Without it: dry-run.")
    ] = False,
) -> None:
    """Move approved messages to Deleted Items. Dry-run unless --execute is given."""
    store = Store(db)
    rid = _resolve_run(store, run_id)
    source = _load_source(mailbox, store)
    engine = RulesEngine(RulesConfig.from_yaml(rules))
    report = executor.execute(store, source, rid, engine, dry_run=not do_execute)

    mode = "[yellow]DRY-RUN[/yellow]" if report.dry_run else "[red]EXECUTED[/red]"
    verb = "Would move" if report.dry_run else "Moved"
    console.print(
        f"{mode} {verb} {len(report.planned)} message(s) from {len(report.senders)} sender(s)"
    )
    for sender in report.senders:
        console.print(f"  • {sender}")
    for sender in report.blocked_senders:
        console.print(f"  [green]blocked by never_touch:[/green] {sender}")
    if report.dry_run and report.planned:
        console.print("Re-run with [bold]--execute[/bold] to apply. Every action is audited.")


@app.command()
def undo(
    run_id: Annotated[int, typer.Argument(help="Run to undo.")],
    mailbox: MailboxOpt = DEFAULT_MAILBOX,
    db: DbOpt = Path("inbox_triage.db"),
) -> None:
    """Restore every message a run moved to Deleted Items."""
    store = Store(db)
    restored = executor.undo(store, _load_source(mailbox, store), run_id)
    console.print(f"Restored {len(restored)} message(s) from run {run_id}.")


@app.command()
def audit(db: DbOpt = Path("inbox_triage.db"), run_id: RunOpt = None) -> None:
    """Show the audit log of actions (executed and dry-run)."""
    store = Store(db)
    table = Table(title="Audit log")
    for column in ("Run", "When (UTC)", "Action", "Mode", "Sender", "Message"):
        table.add_column(column)
    for a in store.actions(run_id):
        mode = "dry-run" if a.dry_run else "executed"
        when = a.executed_at.strftime("%Y-%m-%d %H:%M:%S")
        table.add_row(str(a.run_id), when, a.action, mode, a.sender, a.message_id)
    console.print(table)


@app.command("eval")
def eval_cmd(
    mailbox: MailboxOpt = DEFAULT_MAILBOX,
    rules: RulesOpt = DEFAULT_RULES,
    split: Annotated[str, typer.Option(help="dev, test or all.")] = "test",
    classifier: Annotated[ClassifierChoice, typer.Option(help="Same choices as triage.")] = (
        ClassifierChoice.AUTO
    ),
    recorded: Annotated[Path, typer.Option(help="Recorded classifications.")] = DEFAULT_RECORDED,
    high: Annotated[float, typer.Option(help="High-confidence band threshold.")] = 0.9,
    medium: Annotated[float, typer.Option(help="Medium-confidence band threshold.")] = 0.6,
) -> None:
    """Report precision / recall / FPR against the synthetic ground truth."""
    from inbox_triage.dataset import Split, load_labels
    from inbox_triage.evaluation import evaluate

    splits = set(Split) if split == "all" else {Split(split)}
    source = SyntheticMailSource.from_jsonl(mailbox)
    results = evaluate(
        group_by_sender(source.list_messages()),
        load_labels(),
        RulesEngine(RulesConfig.from_yaml(rules)),
        DecisionPolicy(PolicyConfig(high_threshold=high, medium_threshold=medium)),
        _build_classifier(classifier, recorded),
        splits,
    )
    table = Table(title=f"Evaluation — split: {split} (positive = flagged as promo)")
    for column in ("Mode", "Precision", "Recall", "FPR", "TP", "FP", "FN", "TN", "Emails at risk"):
        table.add_column(column)
    for mode, m in results.items():
        table.add_row(
            mode.value,
            f"{m.precision:.1%}",
            f"{m.recall:.1%}",
            f"{m.fpr:.1%}",
            *(str(v) for v in (m.tp, m.fp, m.fn, m.tn, m.fp_messages)),
        )
    console.print(table)
    for mode, m in results.items():
        if m.false_positives:
            console.print(
                f"[red]{mode.value} false positives:[/red] {', '.join(m.false_positives)}"
            )


@app.command()
def record(
    mailbox: MailboxOpt = DEFAULT_MAILBOX,
    output: Annotated[Path, typer.Option(help="Where to write recordings.")] = DEFAULT_RECORDED,
    model: Annotated[str | None, typer.Option(help="Override the Claude model.")] = None,
) -> None:
    """Classify every synthetic sender with Claude once and save the results for replay.

    Needs ANTHROPIC_API_KEY. Sends only sender metadata (address, name, subjects).
    """
    from inbox_triage.classifier.claude import ClaudeClassifier
    from inbox_triage.classifier.recorded import record as record_results

    classifier = ClaudeClassifier(model=model)
    profiles = group_by_sender(SyntheticMailSource.from_jsonl(mailbox).list_messages())
    console.print(f"Classifying {len(profiles)} senders with {classifier.model}...")
    record_results(classifier, profiles, classifier.model, output)
    console.print(
        f"Saved {output}. Tokens: {classifier.input_tokens} in / {classifier.output_tokens} out."
    )


def main() -> None:
    app()
