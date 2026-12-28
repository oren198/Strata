"""Build the store the 0053 upgrade test opens: the REAL 1.26.0 engine, a scripted judge.

Run it with 1.26.0's own code on the path, never this repo's::

    mkdir /tmp/v1260 && git archive v1.26.0 | tar -x -C /tmp/v1260
    PYTHONPATH=/tmp/v1260/src python tests/fixtures/review_pass_1260/generate.py

It writes, next to itself, ``store.sql`` (the whole database as a text dump), ``fleet_1260.yaml``,
``summary_files/`` and ``ids.json``. Every sentence is invented. No network, no key.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace

import yaml

import strata

HERE = Path(__file__).resolve().parent
ENGINE = "1.26.0"

CONFIG = (
    'db = ".strata/strata.db"\nfleet_yaml = ".strata/fleet.yaml"\n'
    'summaries_dir = ".strata/summaries"\n'
)
FLEET = {
    "strata": [{"id": "L0", "name": "company", "ordinal": 0}],
    "scopes": [{"id": "g_shop", "name": "Shop", "stratum_id": "L0"},
               {"id": "g_yard", "name": "Yard", "stratum_id": "L0"}],
    "edges": [],
}  # fmt: skip


def build() -> dict[str, str]:
    from strata import review_pass
    from strata.operator import operator_retire
    from strata.record_store import ContributorRef
    from strata.scope_manager import ScopeManager
    from strata.stores import open_embedded_stores
    from strata.summary_store import Directive, ScopeSummary

    folder = Path(".strata")
    folder.mkdir()
    (folder / "config.toml").write_text(CONFIG, encoding="utf-8")
    (folder / "fleet.yaml").write_text(yaml.safe_dump(FLEET, sort_keys=False), encoding="utf-8")
    opened = open_embedded_stores()
    rs, summaries, fleet = opened.record_store, opened.summary_store, opened.fleet_config

    ids: dict[str, str] = {}
    rules = {
        "g_shop": {"retired": "The till is counted at noon.", "open": "The door sticks."},
        "g_yard": {"dismissed": "The gate is locked at six."},
    }
    for scope_id, texts in rules.items():
        kept = []
        for name, text in texts.items():
            ref = ContributorRef(scope_id=scope_id, skill=None, session_id="s_1", ts="t")
            ids[name] = rs.append_contribution(
                scope_id=scope_id, content=text, proposed_classification="directive",
                subject=None, supersedes=None, contributor=ref,
            ).id  # fmt: skip
            rs.record_judgment(
                contribution_id=ids[name], decision="accept_as_directive", judged_by="m"
            )
            kept.append(Directive(id=ids[name], content=text, source_scope_id=scope_id,
                                  created_at="2026-10-01T00:00:00+00:00"))  # fmt: skip
        summaries.write(scope_id, ScopeSummary(scope_id=scope_id, directives=kept, context="",
                                               updated_at="2026-10-01T00:00:00+00:00"))  # fmt: skip

    def answer(**request: object) -> object:
        shop = "id=g_shop" in request["messages"][0]["content"]
        found = [ids["retired"], ids["open"]] if shop else [ids["dismissed"]]
        block = SimpleNamespace(
            type="tool_use",
            name="submit_review_findings",
            input={
                "findings": [
                    {"kind": "stale_directive", "item_ids": [i], "reason": "Old."} for i in found
                ]
            },  # fmt: skip
        )
        used = SimpleNamespace(input_tokens=100, output_tokens=10)
        return SimpleNamespace(
            content=[block], stop_reason="tool_use", model="scripted", usage=used
        )

    client = SimpleNamespace(messages=SimpleNamespace(create=answer))
    judge = ScopeManager(client=client, model="scripted")
    review_pass.record_act(rs, "enable", 100)
    full = review_pass.run(rs, fleet, summaries, judge=judge)
    capped = review_pass.run(rs, fleet, summaries, judge=judge, max_judge_calls=1)
    assert full["error"] is None and capped["skipped"] == ["g_yard"], (full, capped)
    ids["full_pass"], ids["capped_pass"] = full["pass_id"], capped["pass_id"]

    def report(pass_id: str, item_id: str) -> str:
        return rs._conn.execute(  # noqa: SLF001
            "SELECT id FROM review_reports WHERE pass_id = ? AND recipient_scope = 'operator' "
            "AND item_ids_json = ?", (pass_id, json.dumps([item_id])),
        ).fetchone()[0]  # fmt: skip

    for name in ("retired", "open", "dismissed"):
        ids[f"report_{name}"] = report(ids["full_pass"], ids[name])
    assert review_pass.dismiss_report(rs, ids["report_dismissed"], reason="It is right.")
    operator_retire("g_shop", ids["retired"], "Sold the till.", fleet=fleet, record_store=rs,
                    summary_store=summaries)  # fmt: skip
    opened.close()
    return ids


def main() -> None:
    assert strata.__version__ == ENGINE, f"run this with {ENGINE}, not {strata.__version__}"
    for name in [n for n in os.environ if n.startswith(("STRATA_", "JUDGE_", "ANTHROPIC_"))]:
        del os.environ[name]
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        ids = build()
        conn = sqlite3.connect(".strata/strata.db")
        dump = "\n".join(conn.iterdump())
        conn.close()
        (HERE / "store.sql").write_text(dump + "\n", encoding="utf-8")
        shutil.copyfile(".strata/fleet.yaml", HERE / "fleet_1260.yaml")
        shutil.rmtree(HERE / "summary_files", ignore_errors=True)
        shutil.copytree(
            ".strata/summaries", HERE / "summary_files", ignore=shutil.ignore_patterns(".*")
        )
        (HERE / "ids.json").write_text(json.dumps(ids, indent=1) + "\n", encoding="utf-8")
        os.chdir(HERE)


if __name__ == "__main__":
    main()
