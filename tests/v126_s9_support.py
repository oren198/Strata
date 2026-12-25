"""The invented bakery of the S9 tests: everything that can leave a memory, or never get in.

``g_mill`` over ``g_oven`` and ``g_counter``. The rows are written as the engine writes them, with
fixed ids and dates, so each cause is in the store once and has one known place in the list."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from strata.fleet_config import FleetConfig
from strata.migrator import run_migrations
from strata.record_store import ENGINE_NOTE_SUBJECT, RecordStore
from strata.summary_store import Directive, ScopeSummary, SummaryStore, _render_summary

FLEET = {
    "strata": [
        {"id": "L0", "name": "company", "ordinal": 0},
        {"id": "L1", "name": "team", "ordinal": 1},
    ],
    "scopes": [
        {"id": "g_mill", "name": "Mill Lane", "stratum_id": "L0"},
        {"id": "g_oven", "name": "Oven", "stratum_id": "L1"},
        {"id": "g_counter", "name": "Counter", "stratum_id": "L1"},
    ],
    "edges": [{"from": "g_oven", "to": "g_mill"}, {"from": "g_counter", "to": "g_mill"}],
}

RULE, NOTE, NO = "accept_as_directive", "accept_as_context", "decline"

#: id: (scope, text, subject, sent at, decision, other columns)
NOTES: dict[str, tuple[str, str, str | None, str, str | None, dict[str, str]]] = {
    # the counter's directives: one for each way to leave
    "c_till": ("g_counter", "Count the till at closing.", "till", "2026-09-01 08:00:00", RULE, {}),
    "c_rye1": ("g_counter", "Rye bread costs four.", "prices", "2026-09-02 08:00:00", RULE, {}),
    "c_rye2": ("g_counter", "Rye bread costs five.", "prices", "2026-10-02 08:00:00", RULE,
               {"supersedes": "c_rye1"}),
    "c_rye3": ("g_counter", "Rye bread costs six.", "prices", "2026-11-02 08:00:00", RULE,
               {"supersedes": "c_rye2"}),
    "c_taste": ("g_counter", "Offer a tasting plate until the fair.", None, "2026-09-03 08:00:00",
                RULE, {}),
    "c_fair": ("g_counter", "The fair is over.", None, "2026-10-20 08:00:00", NOTE,
               {"fulfils": "c_taste"}),
    "c_august": ("g_counter", "Close at three on Sundays.", "hours", "2026-09-04 08:00:00", RULE,
                 {}),
    "c_queue": ("g_counter", "Keep one queue.", None, "2026-09-05 08:00:00", RULE, {}),
    "c_bags": ("g_counter", "Hand out paper bags only.", None, "2026-09-06 08:00:00", RULE, {}),
    "c_apron": ("g_counter", "Wear the blue apron.", None, "2026-09-07 08:00:00", RULE, {}),
    # replaced and retired before 1.25, when no removal was recorded
    "c_wrap1": ("g_counter", "Wrap cakes in foil.", "cakes", "2026-03-01 08:00:00", RULE, {}),
    "c_wrap2": ("g_counter", "Wrap cakes in paper.", "cakes", "2026-04-01 08:00:00", RULE,
                {"supersedes": "c_wrap1"}),
    "c_chalk": ("g_counter", "Write prices in chalk.", None, "2026-03-02 08:00:00", RULE, {}),
    # what never got in
    "c_gold": ("g_counter", "Paint the counter gold.", "colours", "2026-11-10 08:00:00", NO,
               {"received_via": "http", "contributor_skill": "decorating"}),
    "c_free": ("g_counter", "Give the first loaf away.", None, "2026-11-11 08:00:00", RULE, {}),
    "c_late": ("g_counter", "Open until ten.", "hours", "2026-11-12 08:00:00", RULE, {}),
    "c_card": ("g_counter", "The card reader restarts at noon.", None, "2026-11-13 08:00:00", None,
               {}),
    "c_dup": ("g_counter", "The card reader restarts at midday.", None, "2026-11-14 08:00:00",
              None, {}),
    "c_test": ("g_counter", "Testing, please ignore.", None, "2026-11-15 08:00:00", None, {}),
    "c_wait": ("g_counter", "Order more string.", None, "2026-11-16 08:00:00", None, {}),
    "c_held": ("g_counter", "Raise every price.", None, "2026-11-17 08:00:00", RULE, {}),
    "c_engine": ("g_counter", "The engine's own note.", ENGINE_NOTE_SUBJECT, "2026-11-18 08:00:00",
                 None, {}),
    "c_told": ("g_counter", "[Input change x]", "manager-refresh", "2026-11-18 09:00:00", None,
               {}),
    # the oven's notes, which its context lines rested on
    "c_heat": ("g_oven", "The oven needs an hour to heat.", "oven", "2026-09-01 09:00:00", NOTE,
               {}),
    "c_door": ("g_oven", "The left door sticks.", "oven", "2026-09-02 09:00:00", NOTE, {}),
    "c_flour": ("g_oven", "Flour comes on Tuesdays.", None, "2026-09-03 09:00:00", NOTE, {}),
    "c_salt": ("g_oven", "The salt is in the blue tin.", None, "2026-09-04 09:00:00", NOTE, {}),
    "c_mouse": ("g_oven", "A mouse was seen in May.", None, "2026-09-05 09:00:00", NOTE, {}),
    "c_timer": ("g_oven", "The timer runs slow.", None, "2026-09-06 09:00:00", NOTE, {}),
    "c_yeast": ("g_oven", "Yeast keeps for a week.", None, "2026-03-03 09:00:00", NOTE, {}),
    "c_lost": ("g_oven", "The spare key hangs by the sink.", None, "2026-03-04 09:00:00", NOTE,
               {}),
    # the mill has a line whose sources nobody recorded, so this one can't be placed
    "c_maybe": ("g_mill", "The mill was built by two sisters.", None, "2026-03-05 09:00:00", NOTE,
                {}),
}  # fmt: skip

#: id: how the review ended, when the verdict was held for the operator
REVIEWED = {
    "c_free": ("rejected", "reject", "We can't afford it.", "2026-11-20 10:00:00"),
    "c_late": ("lapsed", "lapse", None, "2026-11-21 10:00:00"),
    "c_held": ("held", None, None, None),
}

#: retirement id: (directive, by, reason, cause, at, restored at)
RETIRED = {
    "ret_till": ("c_till", "scope-manager", "The new till counts itself.", "act",
                 "2026-10-10 10:00:00", None),
    "ret_august": ("c_august", "engine:date-lapse", "Its end date has passed.", "date_lapse",
                   "2026-10-31 00:00:00", None),
    "ret_queue": ("c_queue", "operator", "Two queues are faster.", "act", "2026-11-01 10:00:00",
                  None),
    "ret_apron": ("c_apron", "scope-session", "Nobody wears it.", "act", "2026-10-12 10:00:00",
                  "2026-10-13 10:00:00"),
    "ret_chalk": ("c_chalk", "operator", "It rains.", "act", "2026-05-01 10:00:00", None),
}  # fmt: skip

#: directive: (path, cause id, version, at)
DIRECTIVE_DROPS = {
    "c_till": ("retire", "ai_till", 11, "2026-10-10 10:00:00"),
    "c_apron": ("retire", "ai_apron", 12, "2026-10-12 10:00:00"),
    "c_rye1": ("supersede", "c_rye2", 10, "2026-10-02 08:00:05"),
    "c_taste": ("fulfils", "c_fair", 14, "2026-10-20 08:00:05"),
    "c_august": ("lapse", "ai_august", 15, "2026-10-31 00:00:00"),
    "c_queue": ("operator", "ret_queue", 16, "2026-11-01 10:00:00"),
    "c_rye2": ("supersede", "c_rye3", 17, "2026-11-02 08:00:05"),
    "c_bags": ("unexplained", None, 18, "2026-11-03 10:00:00"),
}

HEAT_BEFORE = "The oven needs an hour to heat. Check it twice."
HEAT_AFTER = "The oven needs two hours to heat."
#: line id: (text, note, removed by, ref, reason, version, at)
LINE_DROPS = {
    "L1": (HEAT_BEFORE, "c_heat", "judge", "c_flour", "replaced", 5, "2026-10-05 09:00:00"),
    "L2": ("The left door sticks.", "c_door", "condense", None, "It was fixed.", 6,
           "2026-10-06 09:00:00"),
    "L3": ("Flour comes on Tuesdays.", "c_flour", "refresh", "c_told", None, 7,
           "2026-10-07 09:00:00"),
    "L4": ("The salt is in the blue tin.", "c_salt", "operator", "c_x", "Approved change", 8,
           "2026-10-08 09:00:00"),
    "L5": ("A mouse was seen in May.", "c_mouse", "rewrite", None, None, 9, "2026-10-09 09:00:00"),
    "L6": ("The timer runs slow.", "c_timer", "unexplained", None, None, 10,
           "2026-10-10 09:00:00"),
}  # fmt: skip


def rows_into(store: RecordStore, table: str, rows: list[dict[str, Any]]) -> None:
    """*rows* as they are, into *table*: the tests set ids and dates the engine would pick."""
    for row in rows:
        store._conn.execute(  # noqa: SLF001
            f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
            tuple(row.values()),
        )
    store._conn.commit()  # noqa: SLF001


def _directive(note_id: str) -> Directive:
    scope, text, subject, at, _, _ = NOTES[note_id]
    return Directive(
        id=note_id, content=text, subject=subject, source_scope_id=scope, created_at=at
    )


def _summary(scope: str, directives: list[str], context: str) -> ScopeSummary:
    return ScopeSummary(
        scope_id=scope,
        directives=[_directive(d) for d in directives],
        context=context,
        updated_at="2026-11-20T09:00:00+00:00",
    )


def build(root: Path) -> str:
    """The store in *root*; returns the database's path."""
    (root / "fleet.yaml").write_text(yaml.safe_dump(FLEET, sort_keys=False), encoding="utf-8")
    db = str(root / "strata.db")
    run_migrations(db)
    summaries = SummaryStore(str(root / "summaries"))
    with RecordStore(db) as store:
        _fill(store, summaries)
    return db


def _fill(store: RecordStore, summaries: SummaryStore) -> None:
    rows_into(
        store,
        "contributions",
        [
            {
                "id": note_id, "scope_id": scope, "content": text, "subject": subject,
                "proposed_classification": "directive" if decision == RULE else "context",
                "contributor_scope_id": scope, "contributor_session_id": "s_baker",
                "contributor_ts": "t", "created_at": at, **more,
            }
            for note_id, (scope, text, subject, at, decision, more) in NOTES.items()
        ],
    )  # fmt: skip
    rows_into(
        store,
        "judgments",
        [
            {
                "id": f"j_{note_id}", "contribution_id": note_id, "decision": decision,
                "judged_by": "scope-manager", "created_at": at[:-2] + "05",
                "notes": "Nobody asked for gold." if decision == NO else "It fits.",
                "disposition": REVIEWED.get(note_id, (None,))[0],
            }
            for note_id, (_, _, _, at, decision, _) in NOTES.items()
            if decision is not None
        ],
    )  # fmt: skip
    rows_into(
        store,
        "review_acts",
        [
            {
                "id": f"ra_{note_id}", "item_id": note_id, "scope_id": "g_counter",
                "action": action, "actor": "operator", "reason": reason, "created_at": at,
            }
            for note_id, (_, action, reason, at) in REVIEWED.items()
            if action is not None
        ],
    )  # fmt: skip
    rows_into(
        store,
        "judgment_attempts",
        [
            {
                "id": "ja_card", "contribution_id": "c_card", "error_class": "APITimeoutError",
                "message": "no answer", "attempted_at": "2026-11-13 08:01:00",
                "outcome": "judge_failed",
            }
        ],
    )  # fmt: skip
    rows_into(
        store,
        "note_dismissals",
        [
            {
                "contribution_id": "c_dup", "reason": "Said twice.",
                "dismissed_by_scope": "g_counter", "dismissed_by_session": "s_baker",
                "dismissed_at": "2026-11-14 09:00:00",
            },
            {
                "contribution_id": "c_test", "reason": "Only a test.", "dismissed_by_scope": None,
                "dismissed_by_session": None, "dismissed_at": "2026-11-15 09:00:00",
            },
        ],
    )  # fmt: skip
    rows_into(
        store,
        "retirements",
        [
            {
                "id": ret_id, "scope_id": "g_counter", "directive_id": directive,
                "retired_by": by, "reason": reason, "cause": cause, "created_at": at,
                "restored_at": restored, "restored_by": "operator" if restored else None,
            }
            for ret_id, (directive, by, reason, cause, at, restored) in RETIRED.items()
        ],
    )  # fmt: skip
    rows_into(
        store,
        "directive_drops",
        [
            {
                "id": f"dd_{directive}", "scope_id": "g_counter", "directive_id": directive,
                "summary_version": version, "path": path, "cause_id": cause, "created_at": at,
            }
            for directive, (path, cause, version, at) in DIRECTIVE_DROPS.items()
        ],
    )  # fmt: skip
    rows_into(
        store,
        "context_line_drops",
        [
            {
                "id": f"ld_{line}", "scope_id": "g_oven", "line_id": line, "text": text,
                "rests_on": json.dumps([note]), "dropped_ids": json.dumps([note]),
                "version": version, "removed_by": by, "ref": ref, "reason": reason,
                "created_at": at,
            }
            for line, (text, note, by, ref, reason, version, at) in LINE_DROPS.items()
        ],
    )  # fmt: skip
    # what was shortened before 1.25 has a row that does not say what left
    rows_into(
        store,
        "condensation_drops",
        [
            {
                "id": "cd_yeast", "scope_id": "g_oven", "summary_version": 2,
                "contribution_id": "c_yeast", "state_at_drop": "unexamined", "words_before": 90,
                "words_after": 60, "budget": 70, "created_at": "2026-06-01 09:00:00",
            }
        ],
    )  # fmt: skip
    for version, context in ((4, HEAT_BEFORE), (5, HEAT_AFTER)):
        rendered = _render_summary(_summary("g_oven", [], context))
        rows_into(
            store,
            "summary_snapshots",
            [{"scope_id": "g_oven", "version": version, "rendered": rendered}],
        )
    summaries.write("g_counter", _summary("g_counter", ["c_rye3", "c_apron", "c_wrap2"], ""))
    fair = summaries.write(
        "g_counter",
        _summary("g_counter", ["c_rye3", "c_apron", "c_wrap2"], "The fair is over."),
    )
    oven = summaries.write("g_oven", _summary("g_oven", [], HEAT_AFTER))
    mill = summaries.write("g_mill", _summary("g_mill", [], "Two sisters ran the mill."))
    lines = (
        ("g_counter", fair.version, "The fair is over.", ["c_fair"]),
        ("g_oven", oven.version, HEAT_AFTER, ["c_heat"]),
        ("g_mill", mill.version, "Two sisters ran the mill.", ["unknown"]),
    )
    rows_into(
        store,
        "context_lines",
        [
            {
                "scope_id": scope, "version": version, "position": 0, "line_id": f"L_{scope}",
                "text": text, "rests_on": json.dumps(rests_on), "since_version": version,
            }
            for scope, version, text, rests_on in lines
        ],
    )  # fmt: skip


def fleet_of(root: Path) -> FleetConfig:
    return FleetConfig.load(root / "fleet.yaml")
