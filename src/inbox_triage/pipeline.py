"""End-to-end triage of a mailbox: rules first, classifier only when needed."""

from __future__ import annotations

from dataclasses import dataclass

from inbox_triage.classifier import Classification, Classifier
from inbox_triage.models import SenderProfile, group_by_sender
from inbox_triage.policy import Decision, DecisionPolicy
from inbox_triage.rules import RuleResult, RulesEngine, RuleVerdict
from inbox_triage.sources import MailSource


@dataclass(frozen=True)
class SenderDecision:
    profile: SenderProfile
    rule: RuleResult
    classification: Classification | None
    decision: Decision


def triage_senders(
    profiles: list[SenderProfile],
    rules: RulesEngine,
    policy: DecisionPolicy,
    classifier: Classifier | None,
) -> list[SenderDecision]:
    """Decide every sender. With no classifier, unknown senders are kept (rules-only mode)."""
    results = []
    for profile in profiles:
        rule = rules.evaluate(profile)
        classification = None
        if rule.verdict is RuleVerdict.UNKNOWN:
            if classifier is None:
                results.append(SenderDecision(profile, rule, None, policy.decide_without_llm(rule)))
                continue
            classification = classifier.classify(profile)
        results.append(
            SenderDecision(profile, rule, classification, policy.decide(rule, classification))
        )
    return results


def triage_mailbox(
    source: MailSource,
    rules: RulesEngine,
    policy: DecisionPolicy,
    classifier: Classifier | None,
) -> list[SenderDecision]:
    return triage_senders(group_by_sender(source.list_messages()), rules, policy, classifier)
