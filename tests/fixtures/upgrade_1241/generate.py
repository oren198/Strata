"""Build the 1.24.1 store the upgrade tests open: the REAL 1.24.1 engine, a scripted judge.

Run it in a venv that holds the published 1.24.1, never this repo's code::

    python -m venv /tmp/v1241 && /tmp/v1241/bin/pip install strata-mem==1.24.1
    /tmp/v1241/bin/python tests/fixtures/upgrade_1241/generate.py          # rewrite the fixture
    /tmp/v1241/bin/python tests/fixtures/upgrade_1241/generate.py --check  # compare, write nothing

It writes, next to itself, ``store.sql`` (the whole database as a text dump), ``fleet_1241.yaml``
and ``summary_files/`` (the files 1.24.1 keeps beside the database), and ``expected.json`` (the ids
by name, and what 1.24.1's own readers say about the store). Every sentence is invented. The clock,
the ids and SQLite's ``datetime('now')`` are fixed, so a second run gives the same bytes. No
network, no key.
"""

from __future__ import annotations

import datetime as dt
import filecmp
import json
import os
import secrets
import shutil
import sqlite3
import sys
import tempfile
import uuid
from importlib.metadata import version
from pathlib import Path

# imported BEFORE the clock is replaced: they compare against the real datetime class
import anthropic  # noqa: F401
import pydantic  # noqa: F401
import yaml

HERE = Path(__file__).resolve().parent
ENGINE = "1.24.1"
START = dt.datetime(2026, 11, 2, 9, 0, 0, tzinfo=dt.UTC)
#: The store's own names, ``fleet.yaml`` and ``summaries/``, are in this repo's .gitignore.
FLEET_FILE, SUMMARIES = "fleet_1241.yaml", "summary_files"
FILES = ("store.sql", FLEET_FILE, "expected.json")


# -- a fixed clock, fixed ids ------------------------------------------------------------------


class Clock(dt.datetime):
    """``datetime`` whose ``now`` starts at START and moves one second per reading."""

    current = START

    @classmethod
    def now(cls, tz: dt.tzinfo | None = None) -> dt.datetime:  # type: ignore[override]
        Clock.current += dt.timedelta(seconds=1)
        return Clock.current.astimezone(tz) if tz else Clock.current.replace(tzinfo=None)


def advance(**by: float) -> None:
    Clock.current += dt.timedelta(**by)


_ids = iter(range(1, 1 << 30))
_real_connect = sqlite3.connect
_shift_db = _real_connect(":memory:")


def _sql_datetime(value: str = "now", *modifiers: str) -> str:
    if value == "now":
        value = Clock.current.strftime("%Y-%m-%d %H:%M:%S")
    marks = ", ".join("?" * (len(modifiers) + 1))
    return _shift_db.execute(f"SELECT datetime({marks})", (value, *modifiers)).fetchone()[0]


def _connect(*args: object, **kwargs: object) -> sqlite3.Connection:
    conn = _real_connect(*args, **kwargs)  # type: ignore[arg-type]
    conn.create_function("datetime", -1, _sql_datetime)
    return conn


def pin_the_engine() -> None:
    """Before any ``strata`` import: the modules bind these names when they load."""
    dt.datetime = Clock  # type: ignore[misc]
    sqlite3.connect = _connect  # type: ignore[assignment]
    secrets.token_hex = lambda n=8: f"{next(_ids):0{2 * n}x}"  # type: ignore[assignment]
    uuid.uuid4 = lambda: uuid.UUID(int=next(_ids))  # type: ignore[assignment]


# -- the fleet ---------------------------------------------------------------------------------

FLEET = {
    "strata": [
        {"id": "L0", "name": "company", "ordinal": 0},
        {"id": "L1", "name": "department", "ordinal": 1},
        {"id": "L2", "name": "team", "ordinal": 2},
    ],
    "scopes": [
        {"id": "g_company", "name": "Company", "stratum_id": "L0"},
        {"id": "g_bakery", "name": "Bakery", "stratum_id": "L1"},
        {"id": "g_shop", "name": "Shop", "stratum_id": "L2"},
        # a person decides every directive change here, so this scope holds the held items
        {"id": "g_ovens", "name": "Ovens", "stratum_id": "L2", "human_review": 1},
        # its context is over a small budget, so this scope holds the held condense
        {"id": "g_recipes", "name": "Recipes", "stratum_id": "L2"},
    ],
    "edges": [
        {"from": "g_bakery", "to": "g_company"},
        {"from": "g_shop", "to": "g_bakery"},
        {"from": "g_ovens", "to": "g_bakery"},
        {"from": "g_recipes", "to": "g_bakery"},
        {"from": "g_shop", "to": "g_ovens"},
    ],
}
"""``g_shop`` also READS ``g_ovens`` (a reference edge), so publications travel both ways."""


def build(root: Path) -> dict:
    """Six weeks of a small synthetic company, through 1.24.1's own entry points."""
    from harness import APPEND, Store, readings, session_of, verdict  # noqa: PLC0415

    from strata import pending, review  # noqa: PLC0415
    from strata.app import JudgeUnavailable  # noqa: PLC0415
    from strata.fleet_config import FleetConfig  # noqa: PLC0415
    from strata.forgetting import (  # noqa: PLC0415
        restore_directive,
        retire_directive,
        sweep_date_lapses,
    )
    from strata.migrator import run_migrations  # noqa: PLC0415
    from strata.operator import (  # noqa: PLC0415
        operator_publish,
        operator_retire,
        operator_retire_item,
        operator_supersede_item,
    )
    from strata.publication import propose_publish, propose_withdraw  # noqa: PLC0415
    from strata.record_store import RecordStore  # noqa: PLC0415
    from strata.summary_store import SummaryStore  # noqa: PLC0415

    (root / "fleet.yaml").write_text(yaml.safe_dump(FLEET, sort_keys=False), encoding="utf-8")
    condense_on = root / "condense_on.toml"
    condense_on.write_text("[memory]\ncondense_enabled = true\n", encoding="utf-8")
    db = str(root / "strata.db")
    run_migrations(db)
    store = Store(
        root=root,
        fleet=FleetConfig.load(root / "fleet.yaml"),
        rs=RecordStore(db),
        summaries=SummaryStore(str(root / "summaries")),
    )
    rs, kw, ids = store.rs, store.kw, {}
    layer = {"record_store": rs, "summaries_dir": store.summaries_dir, "fleet": store.fleet}

    def rule(name: str, scope: str, text: str, **extra: object) -> str:
        answer = verdict("accept_as_directive", APPEND)
        ids[name] = store.contribute(scope, text, answer, kind="directive", **extra)
        assert ids[name] in store.directives(scope), rs.get_judgment(ids[name])
        advance(hours=3)
        return ids[name]

    def note(name: str, scope: str, text: str, **extra: object) -> str:
        """An admitted context note: the judge appends it to the context as its own line."""
        context = "\n".join(filter(None, [store.context(scope), text]))
        answer = verdict("accept_as_context", context=context)
        ids[name] = store.contribute(scope, text, answer, **extra)
        assert text in store.context(scope), rs.get_judgment(ids[name])
        advance(hours=2)
        return ids[name]

    def outcome(name: str, scope: str, text: str, target: str, how: str, *more, **extra) -> str:  # noqa: ANN002, ANN003
        ids[name] = store.contribute(scope, text, verdict(how, **extra), *more, acted_on=target)
        advance(hours=2)
        return ids[name]

    def retire(scope: str, name: str, notice: str, kind: str = "currency"):  # noqa: ANN202
        """The scope's own session retires a rule (held, where a person reviews the scope)."""
        return retire_directive(scope, ids[name], kind, notice, session_of(scope), **kw)

    # -- rules, and what the operator says ----------------------------------------------------
    rule("company_rule", "g_company", "Every price change is agreed by a second person.")
    note("company_note", "g_company", "The company moved to the harbour building in October.")
    op = operator_publish(
        "g_company", "Customer names stay inside the company.", "privacy", **layer
    )
    ids["op_live"] = op.id
    old = operator_publish("g_company", "Deliveries leave before noon.", "deliveries", **layer)
    ids["op_superseded"] = old.id
    new = operator_supersede_item(
        "g_company", old.id, "Deliveries leave before ten.", "deliveries", **layer
    )
    ids["op_superseding"] = new.id
    gone = operator_publish("g_bakery", "The old mixer stays off.", "mixer", **layer)
    operator_retire_item(
        "g_bakery", gone.id, kind="currency", notice="The old mixer was sold.", **layer
    )
    ids["op_retired"] = gone.id
    ids["op_until_past"] = operator_publish(
        "g_bakery", "Gift boxes are packed twice.", "gifts", ends={"until": "2026-12-05"}, **layer
    ).id
    ids["op_until_future"] = operator_publish(
        "g_bakery",
        "Visitors sign the guest book.",
        "visitors",
        ends={"until": "2999-12-31"},
        **layer,
    ).id
    advance(days=1)

    rule("kept", "g_bakery", "Flour is stored in sealed bins.", subject="storage")
    rule("superseded", "g_bakery", "Trays are washed every evening.")
    ids["superseding"] = store.contribute(
        "g_bakery", "Trays are washed after every batch.",
        verdict("accept_as_directive", APPEND, {"op": "supersede", "id": ids["superseded"]}),
        kind="directive", supersedes=ids["superseded"],
    )  # fmt: skip
    rule("retired", "g_bakery", "Rye bread is baked on Mondays.")
    rule("retired_correction", "g_bakery", "Salt is weighed in spoons.")
    rule("retired_by_operator", "g_bakery", "The back door stays locked.")
    rule("restored", "g_bakery", "Aprons are changed at lunch.")
    # -- directives with an end condition -----------------------------------------------------
    rule("until_past", "g_bakery", "The night shift bakes stollen.", ends={"until": "2026-12-05"})
    rule("until_future", "g_bakery", "Invoices carry a paper copy.", ends={"until": "2999-12-31"})
    rule("until_lapsed", "g_bakery", "Pumpkin pies go in the window.", ends={"until": "2026-11-08"})
    rule("when_open", "g_bakery", "Orders are written on paper.",
         ends={"when": "the ordering tablet is installed"})  # fmt: skip
    rule("when_fulfilled", "g_bakery", "Dough rests in the cellar.",
         ends={"when": "the cold room is repaired"})  # fmt: skip
    retire("g_bakery", "retired", "Rye moved to another supplier.")
    retire("g_bakery", "retired_correction", "Salt was always weighed on scales.", "correction")
    operator_retire("g_bakery", ids["retired_by_operator"], "The back door was bricked up.", **kw)
    retire("g_bakery", "restored", "Aprons are thrown away now.")
    advance(hours=1)
    restore_directive(ids["restored"], "Cloth aprons came back.", session_of("g_bakery"), **kw)
    ids["fulfilling"] = store.contribute(
        "g_bakery", "Dough rests in the cold room.",
        verdict("accept_as_directive", APPEND,
                {"op": "retire", "id": ids["when_fulfilled"],
                 "changed_circumstance": "the repair bill of the cold room is paid"}),
        kind="directive", fulfils=ids["when_fulfilled"],
    )  # fmt: skip
    assert ids["when_fulfilled"] not in store.directives("g_bakery")
    advance(days=5)  # past 2026-11-08: 1.24.1 itself lapses this one
    sweep_date_lapses("g_bakery", **kw)

    # -- context and publications -------------------------------------------------------------
    note("claim_held", "g_bakery", "The flour supplier delivers on Wednesdays.")
    note("claim_corrected", "g_bakery", "The west oven runs twenty degrees too hot.")
    note("claim_superseded", "g_bakery", "The van holds forty crates.")

    def publish(name: str, scope: str, text: str, kind: str, anchors: list[str], decision: str,
                **extra: object) -> str:  # fmt: skip
        store.judge.say({"decision": decision, "reasoning": "Scripted verdict."})
        result = propose_publish(scope, text, kind, None, anchors, session_of(scope),
                                 scope_manager=store.manager, **kw, **extra)  # fmt: skip
        ids[name] = result.act_id
        advance(hours=1)
        return ids[name]

    publish("pub_rule", "g_bakery", "Flour is stored in sealed bins.", "directive",
            [ids["kept"]], "accept")  # fmt: skip
    publish("pub_note", "g_bakery", "The bakery opens at six.", "context", ["opening"], "accept")
    publish(
        "pub_withdrawn", "g_bakery", "The bakery sells rye bread.", "context", ["rye"], "accept"
    )
    store.judge.say({"decision": "accept", "reasoning": "Rye is gone."})
    propose_withdraw("g_bakery", ids["pub_withdrawn"], session_of("g_bakery"),
                     scope_manager=store.manager, **kw)  # fmt: skip
    publish(
        "pub_declined", "g_bakery", "The bakery is the best one.", "context", ["fame"], "decline"
    )
    publish(
        "pub_other", "g_ovens", "The east oven is free after noon.", "context", ["ovens"], "accept"
    )

    # -- outcomes: acted_on rows of every kind ------------------------------------------------
    rule("shop_rule", "g_shop", "The till is counted by two people.")
    outcome("outcome_held", "g_shop", "Waited for flour on Wednesday and it arrived.",
            ids["claim_held"], "held")  # fmt: skip
    outcome("outcome_corrected", "g_shop", "Measured the west oven: it runs five degrees cold.",
            ids["claim_corrected"], "failed_corrected")  # fmt: skip
    outcome("outcome_superseded", "g_shop", "Loaded the new van: it holds sixty crates.",
            ids["claim_superseded"], "failed_superseded")  # fmt: skip
    outcome("outcome_declined", "g_shop", "Someone may have looked at the flour.",
            ids["claim_held"], "decline")  # fmt: skip
    outcome("outcome_directive_held", "g_shop", "Kept flour in sealed bins and found no moths.",
            ids["kept"], "held")  # fmt: skip
    # a failure against the parent's directive is RAISED to the parent and judged there
    outcome("outcome_directive_failed", "g_shop", "Sealed bins trapped moisture and flour clumped.",
            ids["kept"], "failed", verdict("decline"))  # fmt: skip
    outcome("outcome_operator_failed", "g_shop", "Left before ten and the customer was closed.",
            ids["op_superseding"], "failed")  # fmt: skip

    # -- the scope a person reviews -----------------------------------------------------------
    def held(name: str, text: str, *ops: dict, **extra: object) -> str:
        answer = verdict("accept_as_directive", *ops)
        ids[name] = store.contribute("g_ovens", text, answer, kind="directive", **extra)
        advance(hours=2)
        return ids[name]

    for name, text in (
        ("ovens_live", "Oven doors stay shut while baking."),
        ("ovens_to_replace", "Ovens are cleaned monthly."),
        ("ovens_to_retire", "The spare oven is kept warm."),
        ("ovens_approved_retire", "Oven logs are kept on paper."),
    ):
        held(name, text, APPEND)
        review.approve(ids[name], operator="operator", **kw)
    held("ovens_rejected", "Ovens are painted green.", APPEND)
    review.reject(ids["ovens_rejected"], "Colour is not a rule.", operator="operator", **kw)
    request = retire("g_ovens", "ovens_approved_retire", "The logs moved to a screen.")
    review.approve(request.id, operator="operator", **kw)
    ids["request_approved"] = request.id
    request = retire("g_ovens", "ovens_to_retire", "The spare oven was sold.")
    ids["held_request"] = request.id
    advance(hours=1)
    request = retire("g_ovens", "ovens_live", "The doors close by themselves.")
    ids["held_request_to_reject"] = request.id
    held("held_append", "Oven gloves hang by the door.", APPEND)
    held("held_append_to_reject", "Ovens are named after rivers.", APPEND)
    held("held_supersede", "Ovens are cleaned weekly.",
         APPEND, {"op": "supersede", "id": ids["ovens_to_replace"]},
         supersedes=ids["ovens_to_replace"])  # fmt: skip

    # -- what waits: declined, never judged, a failed judge, a suggested wording ---------------
    ids["declined"] = store.contribute("g_shop", "The shop feels cosy.", verdict("decline"))
    advance(hours=1)
    ids["declined_open"] = store.contribute("g_shop", "Mondays are slow.", verdict("decline"))
    try:
        store.contribute("g_shop", "The awning is repaired.", RuntimeError("no answer"),
                         RuntimeError("no answer"))  # fmt: skip
    except JudgeUnavailable as failed:
        ids["judge_failed"] = failed.contribution_id
    store.judge.script = []
    never = rs.append_contribution(
        scope_id="g_shop", content="The bell above the door is new.",
        proposed_classification="context", subject=None, supersedes=None,
        contributor=session_of("g_shop"),
    )  # fmt: skip
    ids["never_judged"] = never.id
    advance(hours=1)
    # the judge asks to retire a rule the contributor did not name: 1.24.1 files a proposal
    ids["undercuts"] = store.contribute(
        "g_shop", "The till now counts itself.",
        verdict("accept_as_context", {"op": "retire", "id": ids["shop_rule"],
                                      "changed_circumstance": "The till now counts itself"},
                context="The till now counts itself."),
    )  # fmt: skip

    # -- condensed contexts: one 1.24.1 wrote, with its lineage, and one it held --------------
    for n in range(5):
        note(f"recipe_{n}", "g_recipes",
             f"Recipe card {n} says the crust needs a slow start and a hot finish, a rest of at "
             f"least one hour on shelf {n}, a brush of cold water before the last rise, and a "
             "steady hand at the oven door.")  # fmt: skip
    store.manager.config_path = condense_on
    cards = [ids[f"recipe_{n}"] for n in range(5)]
    condensed = [
        f"Recipe card {n}: slow start, hot finish, one hour of rest on shelf {n}, cold water "
        "before the last rise, a steady hand at the oven door."
        for n in range(4)
    ]
    ids["after_condense"] = store.contribute(
        "g_recipes", "Recipe card 7 is laminated.",
        {"new_context": "\n".join(condensed), "dropped_note_ids": [cards[4]],
         "reasoning": "Card 4 says what card 3 says.",
         "context_lineage": [{"line": n + 1, "sources": [cards[n]]} for n in range(4)]},
        verdict("accept_as_context", context="\n".join([*condensed, "Card 7 is laminated."])),
        max_words=150,
    )  # fmt: skip
    assert store.context("g_recipes").endswith("Card 7 is laminated.")
    try:  # almost everything would go: the engine holds this one for the operator
        store.contribute(
            "g_recipes", "Recipe card 9 is missing.",
            {"new_context": "Crusts start slow.", "dropped_note_ids": [], "reasoning": "Shorter.",
             "context_lineage": [{"line": 1, "sources": [cards[0]]}]},
            max_words=80,
        )  # fmt: skip
    except JudgeUnavailable as failed:
        ids["waits_for_condense"] = failed.contribution_id
    store.manager.config_path = None
    ids["held_condense"] = rs.list_held_condenses(scope_id="g_recipes")[0].id

    # two sessions read what waits, as agents do: shown rows, first readings
    for session in ("s-one", "s-two"):
        for scope in store.fleet.scopes:
            pending.build_pending(rs, scope.id, session_id=session, config_path=None)

    waiting = rs.list_pending_notices(scope_id="g_shop")
    ids["notice_declined"] = next(n.id for n in waiting if n.contribution_id == ids["declined"])
    ids["notice_open"] = next(n.id for n in waiting if n.contribution_id == ids["declined_open"])

    advance(hours=1)
    now = Clock.current
    expected = {
        "engine": ENGINE,
        "now": now.isoformat(),
        "ids": ids,
        "readings": readings(store, now=now),
    }
    rs.close()
    return expected


def dump(db: Path) -> str:
    conn = _real_connect(str(db))
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        return "\n".join(conn.iterdump()) + "\n"
    finally:
        conn.close()


def write_fixture(out: Path) -> None:
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        os.chdir(root)  # no project config above it, so none is read
        expected = build(root)
        text = dump(root / "strata.db")
        assert scratch not in text, "the dump names the scratch directory"
        (out / "store.sql").write_text(text, encoding="utf-8")
        (out / "expected.json").write_text(
            json.dumps(expected, indent=1, sort_keys=True) + "\n", encoding="utf-8"
        )
        shutil.copyfile(root / "fleet.yaml", out / FLEET_FILE)
        shutil.rmtree(out / SUMMARIES, ignore_errors=True)
        shutil.copytree(root / "summaries", out / SUMMARIES,
                        ignore=shutil.ignore_patterns("*.lock", ".*"))  # fmt: skip
        os.chdir(HERE)


def _tree(root: Path) -> set[str]:
    kept = {name for name in FILES if (root / name).exists()}
    return kept | {str(p.relative_to(root)) for p in (root / SUMMARIES).rglob("*") if p.is_file()}


def main() -> int:
    if version("strata-mem") != ENGINE:
        print(f"this needs strata-mem=={ENGINE}, found {version('strata-mem')}", file=sys.stderr)
        return 2
    pin_the_engine()
    if "--check" not in sys.argv[1:]:
        write_fixture(HERE)
        return 0
    with tempfile.TemporaryDirectory() as fresh:
        write_fixture(Path(fresh))
        names = _tree(Path(fresh)) | _tree(HERE)
        _, different, missing = filecmp.cmpfiles(fresh, HERE, sorted(names), shallow=False)
        for name in different + missing:
            print(f"differs: {name}")
        return 1 if different or missing else 0


if __name__ == "__main__":
    sys.exit(main())
