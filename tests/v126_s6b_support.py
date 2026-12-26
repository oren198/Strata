"""The invented fleet of the S6b tests: three layers, a reference edge and a branch apart.

``g_org`` over ``g_shop`` and ``g_farm``; ``g_till`` and ``g_site`` under ``g_shop``; ``g_site``
reads ``g_till``'s publication through a reference edge. Everything is written as rows and files,
with fixed ids and dates, so 1.25.1 builds the same store from this file
(``tests/fixtures/perspective_1251/generate.py`` does)."""

from __future__ import annotations

from pathlib import Path

import yaml

from strata.fleet_config import FleetConfig
from strata.lineage import context_hash
from strata.migrator import run_migrations
from strata.operator import OperatorItem, _write_operator_layer
from strata.publication import PublishedItem, _write_publication
from strata.record_store import RecordStore
from strata.summary_store import Directive, ScopeSummary, SummaryStore

STAMP = "2026-12-01T09:00:00+00:00"
OPERATOR_SCOPE = "operator"

FLEET = {
    "strata": [
        {"id": "L0", "name": "company", "ordinal": 0},
        {"id": "L1", "name": "department", "ordinal": 1},
        {"id": "L2", "name": "team", "ordinal": 2},
    ],
    "scopes": [
        {"id": "g_org", "name": "Org", "stratum_id": "L0"},
        {"id": "g_shop", "name": "Shop", "stratum_id": "L1"},
        {"id": "g_farm", "name": "Farm", "stratum_id": "L1"},
        {"id": "g_till", "name": "Till", "stratum_id": "L2"},
        {"id": "g_site", "name": "Site", "stratum_id": "L2"},
    ],
    "edges": [
        {"from": "g_shop", "to": "g_org"},
        {"from": "g_farm", "to": "g_org"},
        {"from": "g_till", "to": "g_shop"},
        {"from": "g_site", "to": "g_shop"},
        {"from": "g_site", "to": "g_till", "kind": "reference"},
    ],
}

#: note id: (scope, text, subject, proposed as, from scope, created at, decision)
NOTES = {
    "c_receipts": ("g_till", "Print a receipt for every sale.", "receipts", "directive",
                   "g_till", "2026-12-02 08:00:00", "accept_as_directive"),
    "c_float": ("g_till", "Start the day with fifty in coins.", None, "directive",
                "g_till", "2026-12-02 08:01:00", "accept_as_directive"),
    "c_old": ("g_till", "The printer is slow in the cold.", "receipts", "context",
              "g_till", "2026-12-03 08:00:00", "accept_as_context"),
    "c_new": ("g_till", "The cold shop slows the printer.", "heating", "context",
              "g_till", "2026-12-04 08:00:00", "accept_as_context"),
    "c_plain": ("g_till", "The drawer sticks on Mondays.", None, "context",
                "g_till", "2026-12-04 09:00:00", "accept_as_context"),
    "c_boss": ("g_till", "A second till comes in January.", None, "context",
               OPERATOR_SCOPE, "2026-12-05 08:00:00", "accept_as_context"),
    "c_refused": ("g_till", "The printer could be blue.", "colours", "context",
                  "g_till", "2026-12-06 08:00:00", "decline"),
    "c_waits": ("g_till", "Buy a second printer.", "receipts", "directive",
                "g_till", "2026-12-07 08:00:00", None),
}  # fmt: skip

UNRECORDED = "Someone once unplugged the till."
#: g_till's context, a line per entry, with the notes each line rests on.
TILL_LINES = [
    ("The cold slows the printer.", ["c_old", "c_new"]),
    (UNRECORDED, None),
    ("The drawer sticks on Mondays.", ["c_plain"]),
    ("A second till comes in January.", ["c_boss"]),
]

DIRECTIVES = {
    "g_org": [("c_root", "Never store card numbers.", "security")],
    "g_shop": [("c_hours", "The shop opens at eight.", "opening hours")],
    "g_farm": [("c_eggs", "Collect the eggs before noon.", "eggs")],
    "g_till": [("c_receipts", NOTES["c_receipts"][1], "receipts"),
               ("c_float", NOTES["c_float"][1], None)],
    "g_site": [("c_photos", "Show a photo of each cake.", "photos")],
}  # fmt: skip


def _directive(scope: str, directive_id: str, text: str, subject: str | None) -> Directive:
    return Directive(
        id=directive_id, content=text, subject=subject, source_scope_id=scope, created_at=STAMP
    )


def build(root: Path) -> str:
    """The store in *root*; returns the database's path."""
    (root / "fleet.yaml").write_text(yaml.safe_dump(FLEET, sort_keys=False), encoding="utf-8")
    db = str(root / "strata.db")
    run_migrations(db)
    folder = str(root / "summaries")
    summaries = SummaryStore(folder)
    store = RecordStore(db)
    try:
        for note_id, (scope, text, subject, kind, sender, at, decision) in NOTES.items():
            store._conn.execute(  # noqa: SLF001
                "INSERT INTO contributions (id, scope_id, content, subject, "
                "proposed_classification, contributor_scope_id, contributor_session_id, "
                "contributor_ts, created_at) VALUES (?, ?, ?, ?, ?, ?, 's_seed', 't', ?)",
                (note_id, scope, text, subject, kind, sender, at),
            )
            if decision is not None:
                store._conn.execute(  # noqa: SLF001
                    "INSERT INTO judgments (id, contribution_id, decision, judged_by, notes, "
                    "created_at) VALUES (?, ?, ?, 'judge', 'seed', ?)",
                    (f"j_{note_id}", note_id, decision, at),
                )
        store._conn.commit()  # noqa: SLF001
        for scope, directives in DIRECTIVES.items():
            context = f"What {scope} knows."
            if scope == "g_till":
                context = "\n".join(text for text, _ in TILL_LINES)
            summary = summaries.write(
                scope,
                ScopeSummary(
                    scope_id=scope,
                    directives=[_directive(scope, *d) for d in directives],
                    context=context,
                    updated_at=STAMP,
                ),
            )
            if scope == "g_till":
                lineage = [(n, ids) for n, (_, ids) in enumerate(TILL_LINES, 1) if ids]
                store.store_context_lineage(scope, context_hash(context), lineage, summary.version)
    finally:
        store.close()
    _write_operator_layer(
        "g_shop",
        [
            OperatorItem(
                id="op_doors", kind="directive", content="Lock both doors at night.",
                subject="doors", created_at=STAMP,
            )
        ],
        summaries_dir=folder,
    )  # fmt: skip
    _write_publication(
        "g_till",
        [
            PublishedItem(
                id="pub_card", kind="context",
                content="The till takes cards, coins and café vouchers.",
                subject="payments", anchors=[], published_at=STAMP,
            )
        ],
        summaries_dir=folder,
    )  # fmt: skip
    return db


def fleet_of(root: Path) -> FleetConfig:
    return FleetConfig.load(root / "fleet.yaml")
