"""Deterministic generator and loader for the synthetic, labelled mailbox.

All senders, brands and people are fictional. Domains use reserved TLDs
(`.test`, `example.com`, `example.net`) so nothing can resolve to a real
organisation.

Run `uv run python -m inbox_triage.dataset` to regenerate the fixtures in
`data/synthetic/`. The output is byte-for-byte reproducible (fixed seed), and a
test guards that the committed fixtures match the generator.
"""

from __future__ import annotations

import csv
import json
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path

from inbox_triage.models import EmailMessage, Label

SEED = 20261204
TEST_SHARE = 0.3
BASE_DATE = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "synthetic"
MAILBOX_FILE = "mailbox.jsonl"
LABELS_FILE = "labels.csv"


class Split(StrEnum):
    DEV = "dev"
    TEST = "test"


@dataclass(frozen=True)
class SenderSpec:
    address: str
    name: str
    label: Label
    kind: str
    unsubscribe: bool
    count: tuple[int, int]


@dataclass(frozen=True)
class SenderLabel:
    sender: str
    label: Label
    kind: str
    split: Split


# Subject and preview templates per kind. Placeholders are filled from FILLERS.
SUBJECTS: dict[str, list[str]] = {
    "retail_promo": [
        "{pct}% off everything this weekend",
        "Last chance: {product} deals end tonight",
        "New arrivals you'll love",
        "Your exclusive member offer is inside",
        "Free delivery on orders over €{amount}",
        "Flash sale: up to {pct}% off {product}",
    ],
    "travel_promo": [
        "Fly to {city} from €{amount}",
        "Weekend getaways under €{amount}",
        "Your next trip starts here",
        "Hotel deals in {city} this {month}",
    ],
    "saas_marketing": [
        "Unlock {feature} with Pro",
        "Webinar: {topic}",
        "Our {month} product update",
        "5 ways teams use {feature}",
    ],
    "promo_hard": [
        "We miss you!",
        "Something special for you",
        "A little gift from us",
        "Picked for you this {month}",
    ],
    "social": [
        "{person} and {n} others liked your post",
        "You have {n} new notifications",
        "See what you missed this week",
    ],
    "bank_promo": [
        "Pre-approved: a credit card with {pct}% cashback",
        "Grow your savings this {month}",
    ],
    "transactional": [
        "Your order #{order} has shipped",
        "Receipt for your purchase",
        "Delivery update for order #{order}",
        "Your return has been processed",
    ],
    "bank": [
        "A payment of €{amount} was made from your account",
        "Your monthly statement is ready",
        "Security alert: new sign-in to your account",
    ],
    "utility": [
        "Your {month} bill is ready",
        "Direct debit confirmation",
        "Planned maintenance in your area",
    ],
    "wanted_newsletter": [
        "Issue #{n}: {topic}",
        "This week in {topic}",
        "Notes on {topic}",
    ],
    "personal": [
        "Dinner on Saturday?",
        "Photos from the trip",
        "Re: {topic}",
        "Happy birthday!",
        "Quick question",
    ],
    "employer": [
        "Your payslip for {month}",
        "Team offsite agenda",
        "Reminder: submit your timesheet",
    ],
    "government": [
        "Your tax summary for {year}",
        "Your tax credit certificate is available",
    ],
    "health": [
        "Your appointment is confirmed",
        "Reminder: appointment next week",
    ],
}

PREVIEWS: dict[str, str] = {
    "retail_promo": "Shop now and save. Offer valid while stocks last. Unsubscribe anytime.",
    "travel_promo": "Limited seats available. Book now to secure the best price.",
    "saas_marketing": "See what's new and how it can help your team work faster.",
    "promo_hard": "We have picked a few things we think you will like.",
    "social": "Open the app to see your latest activity.",
    "bank_promo": "Representative example applies. Apply online in minutes.",
    "transactional": "Thanks for your order. You can track your parcel below.",
    "bank": "If you do not recognise this activity, contact us immediately.",
    "utility": "Your account summary is available in your online account.",
    "wanted_newsletter": "In this issue: a long read, three links and a short essay.",
    "personal": "Hey, let me know what you think when you get a chance.",
    "employer": "Please find the details in the HR portal.",
    "government": "Log in to your account to view the full details.",
    "health": "Please arrive 10 minutes early and bring a photo ID.",
}

FILLERS: dict[str, list[str]] = {
    "pct": ["20", "30", "40", "50", "60"],
    "product": ["sneakers", "jackets", "headphones", "kitchenware", "skincare"],
    "amount": ["29", "49", "75", "120", "250"],
    "city": ["Lisbon", "Kraków", "Porto", "Seville", "Bergen"],
    "month": ["June", "July", "August", "September", "October", "November"],
    "feature": ["dashboards", "automations", "shared workspaces", "audit logs"],
    "topic": ["agentic automation", "data privacy", "home studios", "Python packaging"],
    "person": ["Ana", "Marco", "Priya", "Tom", "Lucía"],
    "n": ["3", "7", "12", "42", "108"],
    "order": ["10482", "22917", "38104", "40021", "51877"],
    "year": ["2025"],
}


def S(  # short name keeps the sender table readable
    address: str, name: str, label: Label, kind: str, unsub: bool, lo: int, hi: int
) -> SenderSpec:
    """Compact constructor for the sender table below."""
    return SenderSpec(address, name, label, kind, unsub, (lo, hi))


P, K = Label.PROMO, Label.KEEP
Y, N = True, False  # has List-Unsubscribe header

# fmt: off
SENDERS: list[SenderSpec] = [
    # Promotional retail (clear signals: List-Unsubscribe + marketing local part)
    S("deals@novamart.test", "NovaMart", P, "retail_promo", Y, 11, 21),
    S("newsletter@urbanthread.test", "Urban Thread", P, "retail_promo", Y, 11, 21),
    S("offers@kitchenly.test", "Kitchenly", P, "retail_promo", Y, 8, 17),
    S("promo@glowlab.test", "GlowLab", P, "retail_promo", Y, 8, 17),
    S("news@sonicwave.test", "SonicWave Audio", P, "retail_promo", Y, 7, 14),
    S("marketing@trailpeak.test", "TrailPeak Outdoors", P, "retail_promo", Y, 7, 14),
    S("hello@petparade.test", "Pet Parade", P, "retail_promo", Y, 6, 13),
    S("info@bookburrow.test", "Book Burrow", P, "retail_promo", Y, 6, 13),
    # Promotional travel
    S("deals@skyhop.test", "SkyHop Airlines", P, "travel_promo", Y, 8, 17),
    S("newsletter@staywell.test", "StayWell Hotels", P, "travel_promo", Y, 6, 13),
    S("offers@railaway.test", "RailAway", P, "travel_promo", Y, 4, 10),
    S("inspire@wanderbox.test", "WanderBox", P, "travel_promo", Y, 4, 10),
    # SaaS marketing
    S("updates@flowboard.test", "Flowboard", P, "saas_marketing", Y, 6, 13),
    S("events@cloudnest.test", "CloudNest", P, "saas_marketing", Y, 4, 10),
    S("team@notely.test", "Notely", P, "saas_marketing", Y, 4, 10),
    S("news@pixelforge.test", "PixelForge", P, "saas_marketing", Y, 4, 10),
    S("product@datadock.test", "DataDock", P, "saas_marketing", Y, 3, 7),
    # Promotional without obvious signals (hard for rules)
    S("hello@freshcrate.test", "FreshCrate", P, "promo_hard", N, 4, 10),
    S("ana@lumenshop.test", "Ana from Lumen", P, "promo_hard", N, 4, 10),
    S("club@velvetroast.test", "Velvet Roast Coffee", P, "promo_hard", N, 4, 8),
    S("rewards@fuelplus.test", "FuelPlus Rewards", P, "promo_hard", N, 3, 8),
    S("contact@gymfinity.test", "Gymfinity", P, "promo_hard", N, 3, 7),
    S("studio@inkandpaper.test", "Ink & Paper", P, "promo_hard", N, 3, 7),
    # Social notifications
    S("notifications@chirpnet.test", "Chirpnet", P, "social", Y, 8, 17),
    S("digest@linkverse.test", "Linkverse", P, "social", Y, 6, 13),
    S("noreply@snapgrid.test", "SnapGrid", P, "social", Y, 4, 10),
    # Bank marketing from an allowlisted domain (never_touch wins → kept by design)
    S("offers@harbourbank.test", "Harbour Bank", P, "bank_promo", Y, 3, 6),
    # Transactional mail from the same retail brands (hard: same domain as promos)
    S("orders@novamart.test", "NovaMart Orders", K, "transactional", N, 3, 7),
    S("noreply@urbanthread.test", "Urban Thread", K, "transactional", N, 3, 6),
    S("receipts@kitchenly.test", "Kitchenly", K, "transactional", N, 1, 4),
    S("bookings@skyhop.test", "SkyHop Airlines", K, "transactional", N, 1, 4),
    S("billing@flowboard.test", "Flowboard Billing", K, "transactional", N, 1, 4),
    # Banking and utilities (noreply local parts — hard for naive heuristics)
    S("alerts@harbourbank.test", "Harbour Bank", K, "bank", N, 6, 13),
    S("noreply@cobaltcredit.test", "Cobalt Credit Union", K, "bank", N, 4, 8),
    S("statements@meridianpay.test", "Meridian Pay", K, "bank", N, 3, 7),
    S("noreply@brightvolt.test", "BrightVolt Energy", K, "utility", N, 3, 7),
    S("billing@aqualine.test", "Aqualine Water", K, "utility", N, 3, 6),
    S("account@fibrewave.test", "FibreWave Broadband", K, "utility", N, 3, 6),
    # Newsletters the user actually reads (List-Unsubscribe present — hard case)
    S("letters@slowreads.test", "Slow Reads", K, "wanted_newsletter", Y, 4, 10),
    S("weekly@agentnotes.test", "Agent Notes Weekly", K, "wanted_newsletter", Y, 4, 10),
    S("hello@mixingdesk.test", "The Mixing Desk", K, "wanted_newsletter", Y, 3, 7),
    S("digest@pythonpost.test", "Python Post", K, "wanted_newsletter", Y, 3, 7),
    # Personal mail on free-mail style domains
    S("maria.lopez@example.com", "María López", K, "personal", N, 3, 8),
    S("tom.byrne@example.net", "Tom Byrne", K, "personal", N, 3, 7),
    S("priya.k@example.com", "Priya K", K, "personal", N, 1, 6),
    S("carlos.r@example.net", "Carlos R", K, "personal", N, 1, 6),
    S("aoife.walsh@example.com", "Aoife Walsh", K, "personal", N, 1, 6),
    S("li.wei@example.net", "Li Wei", K, "personal", N, 1, 4),
    S("sam.okafor@example.com", "Sam Okafor", K, "personal", N, 1, 4),
    S("mum@example.com", "Mum", K, "personal", N, 3, 8),
    # Employer and government
    S("hr@acmeworks.test", "Acme Works HR", K, "employer", N, 3, 7),
    S("it-team@acmeworks.test", "Acme Works IT", K, "employer", N, 1, 6),
    S("noreply@revenue.gov.test", "Revenue Office", K, "government", N, 1, 4),
    S("appointments@health.gov.test", "Health Service", K, "health", N, 1, 4),
]
# fmt: on


def _fill(template: str, rng: random.Random) -> str:
    values = {key: rng.choice(options) for key, options in FILLERS.items()}
    return template.format(**values)


def generate(seed: int = SEED) -> tuple[list[EmailMessage], list[SenderLabel]]:
    """Build the synthetic mailbox and its per-sender ground-truth labels."""
    rng = random.Random(seed)
    drafts: list[tuple[datetime, SenderSpec, str]] = []
    for spec in SENDERS:
        for _ in range(rng.randint(*spec.count)):
            received = BASE_DATE - timedelta(minutes=rng.randint(0, 180 * 24 * 60))
            drafts.append((received, spec, _fill(rng.choice(SUBJECTS[spec.kind]), rng)))
    drafts.sort(key=lambda d: (d[0], d[1].address), reverse=True)

    messages = [
        EmailMessage(
            id=f"msg-{index:04d}",
            sender=spec.address,
            sender_name=spec.name,
            subject=subject,
            received_at=received,
            preview=PREVIEWS[spec.kind],
            has_list_unsubscribe=spec.unsubscribe,
        )
        for index, (received, spec, subject) in enumerate(drafts, start=1)
    ]
    return messages, _split_labels(rng)


def _split_labels(rng: random.Random) -> list[SenderLabel]:
    """Assign each sender to dev or test, stratified by label."""
    labels: list[SenderLabel] = []
    for label in Label:
        group = [s for s in SENDERS if s.label is label]
        shuffled = rng.sample(group, k=len(group))
        n_test = round(len(group) * TEST_SHARE)
        test_addresses = {s.address for s in shuffled[:n_test]}
        for s in group:
            split = Split.TEST if s.address in test_addresses else Split.DEV
            labels.append(SenderLabel(s.address, s.label, s.kind, split))
    return sorted(labels, key=lambda lbl: lbl.sender)


def write_fixtures(directory: Path = DATA_DIR) -> None:
    messages, labels = generate()
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / MAILBOX_FILE).open("w", encoding="utf-8", newline="\n") as fh:
        for message in messages:
            fh.write(json.dumps(message.model_dump(mode="json"), ensure_ascii=False) + "\n")
    with (directory / LABELS_FILE).open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["sender", "label", "kind", "split"])
        for lbl in labels:
            writer.writerow([lbl.sender, lbl.label.value, lbl.kind, lbl.split.value])


def load_labels(path: Path = DATA_DIR / LABELS_FILE) -> list[SenderLabel]:
    with path.open(encoding="utf-8", newline="") as fh:
        return [
            SenderLabel(row["sender"], Label(row["label"]), row["kind"], Split(row["split"]))
            for row in csv.DictReader(fh)
        ]


if __name__ == "__main__":
    write_fixtures()
    msgs, lbls = generate()
    print(f"Wrote {len(msgs)} messages from {len(lbls)} senders to {DATA_DIR}")
