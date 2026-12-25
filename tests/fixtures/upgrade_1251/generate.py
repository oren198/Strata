"""Build the 1.25.1 project the upgrade test opens: the REAL 1.25.1 engine, a scripted judge.

Run it in a venv that holds the published 1.25.1, never this repo's code::

    python -m venv /tmp/v1251 && /tmp/v1251/bin/pip install strata-mem==1.25.1
    /tmp/v1251/bin/python tests/fixtures/upgrade_1251/generate.py          # rewrite the fixture
    /tmp/v1251/bin/python tests/fixtures/upgrade_1251/generate.py --check  # compare, write nothing

It writes, next to itself, ``store.sql`` (the whole database as a text dump), ``fleet_1251.yaml``,
``config_1251.toml`` and ``summary_files/`` (the other files of ``.strata/``), ``expected.json``
(the ids by name, and the perspective 1.25.1 gave each scope) and ``manifest.json`` (the sha256 of
each of them). Every sentence is invented. The clock and the ids are ``upgrade_1241``'s fixed ones,
so a second run gives the same bytes. No network, no key.
"""

from __future__ import annotations

import filecmp
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace

import yaml

HERE = Path(__file__).resolve().parent
ENGINE = "1.25.1"
#: The project's own names, ``fleet.yaml`` and ``summaries/``, are in this repo's .gitignore.
FLEET_FILE, CONFIG_FILE, SUMMARIES = "fleet_1251.yaml", "config_1251.toml", "summary_files"
MANIFEST = "manifest.json"
FILES = ("store.sql", FLEET_FILE, CONFIG_FILE, "expected.json")

sys.path.insert(0, str(HERE.parent / "upgrade_1241"))
_spec = importlib.util.spec_from_file_location(
    "generate_1241", HERE.parent / "upgrade_1241" / "generate.py"
)
assert _spec and _spec.loader
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

#: More than the 90 days after which 1.25.1 asks about a directive, and all of it in the past.
START = base.Clock(2026, 7, 6, 9, 0, 0, tzinfo=base.dt.UTC)

#: ``strata register`` 1.25.1 writes this file, plus an ``[install]`` table that names the
#: machine's own ``strata``: that table is left out, and the test puts its own machine's in.
CONFIG = """\
# Strata per-project configuration — managed by `strata register`.
# Paths are relative to this project's root.
db = ".strata/strata.db"
fleet_yaml = ".strata/fleet.yaml"
summaries_dir = ".strata/summaries"

[freshness]
strict = true
"""

FLEET = {
    "strata": [
        {"id": "L0", "name": "company", "ordinal": 0},
        {"id": "L1", "name": "department", "ordinal": 1},
        {"id": "L2", "name": "team", "ordinal": 2},
    ],
    "scopes": [
        {"id": "g_nursery", "name": "Nursery", "stratum_id": "L0",
         "description": "The whole plant nursery."},
        {"id": "g_garden", "name": "Garden", "stratum_id": "L1",
         "description": "Everything that grows outside."},
        {"id": "g_roses", "name": "Roses", "stratum_id": "L2", "description": "The rose beds."},
        # its context is over a small budget, so this scope holds the held condensation
        {"id": "g_seeds", "name": "Seeds", "stratum_id": "L2", "description": "The seed store."},
    ],
    "edges": [
        {"from": "g_garden", "to": "g_nursery"},
        {"from": "g_roses", "to": "g_garden"},
        {"from": "g_seeds", "to": "g_garden"},
        {"from": "g_roses", "to": "g_seeds", "kind": "reference"},
    ],
}  # fmt: skip
"""Three layers; ``g_roses`` also READS what ``g_seeds`` publishes (the reference edge)."""


def build(root: Path) -> dict[str, str]:
    """Three months of a small invented nursery, through 1.25.1's own entry points; the ids."""
    from harness import APPEND, Store, session_of, verdict  # noqa: PLC0415

    from strata import review_pass  # noqa: PLC0415
    from strata.app import JudgeUnavailable  # noqa: PLC0415
    from strata.forgetting import compute_retirement_candidates, retire_directive  # noqa: PLC0415
    from strata.operator import operator_publish  # noqa: PLC0415
    from strata.publication import propose_publish, propose_withdraw  # noqa: PLC0415
    from strata.stores import open_embedded_stores  # noqa: PLC0415

    folder = root / ".strata"
    folder.mkdir()
    (folder / "config.toml").write_text(CONFIG, encoding="utf-8")
    (folder / "fleet.yaml").write_text(yaml.safe_dump(FLEET, sort_keys=False), encoding="utf-8")
    condense_on = root / "condense_on.toml"
    condense_on.write_text("[memory]\ncondense_enabled = true\n", encoding="utf-8")
    opened = open_embedded_stores()
    store = Store(
        root=folder,
        fleet=opened.fleet_config,
        rs=opened.record_store,
        summaries=opened.summary_store,
    )
    rs, kw, ids = store.rs, store.kw, {}
    layer = {"record_store": rs, "summaries_dir": store.summaries_dir, "fleet": store.fleet}

    def rule(name: str, scope: str, text: str, *ops: dict, **extra: object) -> None:
        answer = verdict("accept_as_directive", APPEND, *ops)
        ids[name] = store.contribute(scope, text, answer, kind="directive", **extra)
        assert ids[name] in store.directives(scope), rs.get_judgment(ids[name])
        base.advance(hours=3)

    def note(name: str, scope: str, text: str) -> None:
        answer = verdict("accept_as_context", context_ops=[{"op": "add", "text": text}])
        ids[name] = store.contribute(scope, text, answer)
        assert text in store.context(scope), rs.get_judgment(ids[name])
        base.advance(hours=2)

    # -- directives: live, superseded, retired, and the operator's -------------------------------
    op = operator_publish("g_garden", "The greenhouse door stays shut.", "greenhouse", **layer)
    ids["operator_rule"] = op.id
    rule("nursery_rule", "g_nursery", "Every plant for sale carries a label.")
    rule("garden_rule", "g_garden", "Tools are cleaned before they are put away.")
    rule("superseded", "g_garden", "The beds are watered at noon.")
    rule("superseding", "g_garden", "The beds are watered at dawn.",
         {"op": "supersede", "id": ids["superseded"]}, supersedes=ids["superseded"])  # fmt: skip
    rule("retired", "g_garden", "The old pump runs twice a day.")
    retire_directive("g_garden", ids["retired"], "currency", "The old pump was sold.",
                     session_of("g_garden"), **kw)  # fmt: skip
    rule("roses_rule", "g_roses", "Roses are pruned above an outward bud.")
    rule("seeds_rule", "g_seeds", "Seed packets are dated by hand.")

    # -- notes: admitted and declined ------------------------------------------------------------
    note("nursery_note", "g_nursery", "The nursery opened a second gate in May.")
    note("garden_note", "g_garden", "The north bed drains slowly after rain.")
    note("roses_note", "g_roses", "The climbing roses flower ten days later than the shrubs.")
    ids["declined"] = store.contribute("g_roses", "The roses look nice.", verdict("decline"))
    base.advance(hours=1)

    # -- publications, one of them withdrawn -----------------------------------------------------
    def publish(name: str, scope: str, text: str, anchor: str) -> None:
        store.judge.say({"decision": "accept", "reasoning": "Scripted verdict."})
        ids[name] = propose_publish(scope, text, "context", None, [anchor], session_of(scope),
                                    scope_manager=store.manager, **kw).act_id  # fmt: skip
        base.advance(hours=1)

    publish("published", "g_seeds", "Seed orders close on the first of the month.", "orders")
    publish("withdrawn", "g_seeds", "Tomato seed is free this week.", "tomatoes")
    store.judge.say({"decision": "accept", "reasoning": "The week is over."})
    propose_withdraw("g_seeds", ids["withdrawn"], session_of("g_seeds"),
                     scope_manager=store.manager, **kw)  # fmt: skip

    # -- a condensation the engine held: almost everything would go ------------------------------
    for n in range(5):
        note(f"seed_note_{n}", "g_seeds",
             f"Drawer {n} holds seed that needs a cold month, a layer of damp sand, a label on "
             f"both sides, and a check for mould every second week of month {n + 1}.")  # fmt: skip
    store.manager.config_path = condense_on
    try:
        store.contribute(
            "g_seeds", "Drawer 9 is stuck.",
            {"new_context": "Seed needs cold.", "dropped_note_ids": [], "reasoning": "Shorter.",
             "context_lineage": [{"line": 1, "sources": [ids["seed_note_0"]]}]},
            max_words=80,
        )  # fmt: skip
    except JudgeUnavailable as failed:
        ids["waits_for_condense"] = failed.contribution_id
    store.manager.config_path = None
    ids["held_condense"] = rs.list_held_condenses(scope_id="g_seeds")[0].id

    # -- ninety days on: the review pass reports, and the operator's directive is asked about ----
    base.advance(days=95)
    found = {"kind": "stale_directive", "item_ids": [ids["garden_rule"], ids["garden_note"]],
             "reason": "The note describes another way of working."}  # fmt: skip
    judge = SimpleNamespace(
        review=lambda scope_id, user_message: {
            "findings": [found] if scope_id == "g_garden" else []
        }
    )
    report = review_pass.run(rs, store.fleet, store.summaries, judge=judge, now=base.Clock.now())
    assert report["error"] is None and report["judge_calls"] == len(FLEET["scopes"]), report
    ids["review_pass"] = report["pass_id"]
    # The judge of a pass is not shown operator directives, so 1.25.1's own passes file no report
    # about one; this is the engine's function for a report outside a pass.
    review_pass.add_operator_report(
        rs, report["pass_id"], "stale_directive", [op.id], "g_garden",
        "The greenhouse has no door any more.",
    )  # fmt: skip
    rows = rs._conn.execute(  # noqa: SLF001
        "SELECT id, item_ids_json FROM review_reports WHERE recipient_scope = 'operator' "
        "AND kind = 'stale_directive'"
    ).fetchall()
    ids["pass_report"] = next(r[0] for r in rows if ids["garden_rule"] in r[1])
    ids["operator_report"] = next(r[0] for r in rows if op.id in r[1])
    for scope in store.fleet.scopes:
        compute_retirement_candidates(
            scope.id, record_store=rs, summary_store=store.summaries, now=base.Clock.now()
        )
    ids["operator_candidate"] = next(
        c.id for c in rs.list_all_retirement_candidates() if c.directive_id == op.id
    )
    opened.close()
    return ids


def read_all(project: Path) -> dict:
    """The layers (directives, context, publications) of each scope's perspective, as 1.25.1's MCP
    server answers it. A process of its own, on a copy: the rest of the answer reads the real
    clock, and a session's reading is itself recorded."""
    with tempfile.TemporaryDirectory() as scratch:
        shutil.copytree(project / ".strata", Path(scratch) / ".strata")
        run = subprocess.run(  # noqa: S603
            [sys.executable, str(HERE / "engine.py"), "read", *(s["id"] for s in FLEET["scopes"])],
            cwd=scratch, capture_output=True, text=True, check=True,
        )  # fmt: skip
        assert scratch not in run.stdout
    answers = json.loads(run.stdout.splitlines()[-1])
    return {scope: answer["layers"] for scope, answer in answers.items()}


def _tree(root: Path) -> list[str]:
    kept = {name for name in FILES if (root / name).exists()}
    kept |= {p.relative_to(root).as_posix() for p in (root / SUMMARIES).rglob("*") if p.is_file()}
    return sorted(kept)


def write_fixture(out: Path) -> None:
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        os.chdir(root)
        ids = build(root)
        folder = root / ".strata"
        text = base.dump(folder / "strata.db")
        assert str(root) not in text, "the dump names the scratch directory"
        (out / "store.sql").write_text(text, encoding="utf-8")
        expected = {"engine": ENGINE, "ids": ids, "perspectives": read_all(root)}
        (out / "expected.json").write_text(
            json.dumps(expected, indent=1, sort_keys=True) + "\n", encoding="utf-8"
        )
        shutil.copyfile(folder / "fleet.yaml", out / FLEET_FILE)
        shutil.copyfile(folder / "config.toml", out / CONFIG_FILE)
        shutil.rmtree(out / SUMMARIES, ignore_errors=True)
        shutil.copytree(folder / "summaries", out / SUMMARIES,
                        ignore=shutil.ignore_patterns("*.lock", ".*"))  # fmt: skip
        os.chdir(HERE)
    sums = {name: hashlib.sha256((out / name).read_bytes()).hexdigest() for name in _tree(out)}
    (out / MANIFEST).write_text(json.dumps(sums, indent=1) + "\n", encoding="utf-8")


def main() -> int:
    if version("strata-mem") != ENGINE:
        print(f"this needs strata-mem=={ENGINE}, found {version('strata-mem')}", file=sys.stderr)
        return 2
    base.pin_the_engine()
    # the review pass keeps only the first 12 digits of a uuid, so those are the ones that count up
    uuid.uuid4 = lambda: uuid.UUID(int=next(base._ids) << 80)  # type: ignore[assignment]  # noqa: SLF001
    os.getpid = lambda: 1251  # the review pass records the process that ran it
    base.Clock.current = START
    if "--check" not in sys.argv[1:]:
        write_fixture(HERE)
        return 0
    with tempfile.TemporaryDirectory() as fresh:
        write_fixture(Path(fresh))
        names = {*_tree(Path(fresh)), *_tree(HERE), MANIFEST}
        _, different, missing = filecmp.cmpfiles(fresh, HERE, sorted(names), shallow=False)
        for name in different + missing:
            print(f"differs: {name}")
        return 1 if different or missing else 0


if __name__ == "__main__":
    sys.exit(main())
