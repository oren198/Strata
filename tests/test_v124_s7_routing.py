"""Slice 6 (ADR 0020 D3, D5): who gets which finding. The operator gets ALL; a scope only its own;
a sibling clash goes to the CLOSEST COMMON PARENT as a REPORT with exactly the allowed fields, never
as a contribution; every report is a ``review_reports`` row."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from strata import review_pass
from tests.v124_s7_support import (
    API_RULE,
    SECRET_API,
    SECRET_WEB,
    WEB_RULE,
    FakeJudge,
    World,
    add_directive_row,
    count,
    seed_siblings,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
CLASH = [
    {
        "kind": "contradiction",
        "item_ids": ["r_web", "r_api", "c_tokens"],
        "reason": f"{SECRET_WEB} SO web and api disagree",  # a reason that quotes a secret
    }
]


@pytest.fixture
def w(tmp_path: Path):  # noqa: ANN201
    world = World(tmp_path)
    seed_siblings(world)
    # r_web relied on a publication item; r_api acted on nothing
    add_directive_row(world, "r_web", "g_web")
    world.store._conn.execute(  # noqa: SLF001
        "UPDATE contributions SET acted_on = 'pub_tokens' WHERE id = 'r_web'"
    )
    world.store._conn.commit()  # noqa: SLF001
    yield world
    world.close()


def _run(w: World, script: dict | None = None) -> dict:
    return review_pass.run(
        w.store, w.fleet, w.summaries, judge=FakeJudge(script or {"g_web": CLASH}), now=NOW
    )


def _rows(w: World, recipient: str | None = None) -> list[dict]:
    where, args = ("WHERE recipient_scope = ?", (recipient,)) if recipient else ("", ())
    return [
        dict(r)
        for r in w.store._conn.execute(  # noqa: SLF001
            f"SELECT * FROM review_reports {where} ORDER BY rowid",
            args,  # noqa: S608
        )
    ]


# -- the operator gets everything ---------------------------------------------------------------


def test_the_operator_gets_every_finding_and_a_row_for_each(w: World) -> None:
    w.store._conn.execute(  # noqa: SLF001
        "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
        "contributor_scope_id, contributor_session_id, contributor_ts, created_at) VALUES "
        "('c_wait', 'g_api', 'x', 'context', 'g_api', 's', 't', '2026-12-20 08:00:00')"
    )
    w.store._conn.commit()  # noqa: SLF001
    script = {
        "g_web": CLASH,
        "g_org": [{"kind": "stale_attribution", "item_ids": ["c_suite"], "reason": "gone"}],
    }
    report = _run(w, script)
    kinds = sorted(f["kind"] for f in report["findings"])
    assert kinds == ["contradiction", "stale_attribution", "stuck_item"]
    assert sorted(r["kind"] for r in _rows(w, "operator")) == kinds


# -- a scope gets only its own ------------------------------------------------------------------


def test_a_scope_is_told_only_about_its_own_memory(w: World) -> None:
    script = {"g_org": [{"kind": "stale_attribution", "item_ids": ["c_suite"], "reason": "gone"}]}
    _run(w, script)
    assert [r["kind"] for r in _rows(w, "g_org")] == ["stale_attribution"]
    assert _rows(w, "g_web") == [] and _rows(w, "g_api") == []


# -- the sibling clash --------------------------------------------------------------------------


def test_a_sibling_clash_reaches_the_closest_common_parent_not_the_siblings(w: World) -> None:
    report = _run(w)
    (found,) = [f for f in report["findings"] if f["kind"] == "contradiction"]
    assert found["route"]["parent"] == "g_org" and found["scope_id"] == "g_org"
    (parent_row,) = _rows(w, "g_org")
    assert parent_row["kind"] == "sibling_clash" and parent_row["pass_id"] == report["pass_id"]
    assert sorted(json.loads(parent_row["item_ids_json"])) == ["c_tokens", "r_api", "r_web"]
    assert _rows(w, "g_web") == [] and _rows(w, "g_api") == []
    assert w.store.list_retirement_candidates(scope_id="g_web") == []  # no proposal on a sibling


def test_the_report_holds_exactly_the_allowed_fields(w: World) -> None:
    _run(w)
    (row,) = _rows(w, "g_org")
    payload = json.loads(row["payload_json"])
    assert set(payload) == {"kind", "rules", "ancestor", "publications"}
    assert sorted((r["id"], r["scope_id"], r["text"]) for r in payload["rules"]) == [
        ("r_api", "g_api", API_RULE),
        ("r_web", "g_web", WEB_RULE),
    ]
    assert [a["id"] for a in payload["ancestor"]] == ["c_tokens"]
    assert payload["ancestor"][0]["text"].startswith("Access tokens expire")
    assert all(set(r) == {"id", "scope_id", "text"} for r in payload["rules"])
    assert all(set(a) == {"id", "scope_id", "text"} for a in payload["ancestor"])


def test_the_publications_each_side_relied_on_travel_with_the_report(w: World) -> None:
    from strata.publication import PublishedItem, _write_publication

    item = PublishedItem(
        id="pub_tokens", kind="context", content="Token lifetime is 15 minutes.", subject=None,
        anchors=[], published_at="2026-12-01T00:00:00Z",
    )  # fmt: skip
    _write_publication("g_org", [item], summaries_dir=w.summaries.summaries_dir)
    _run(w)
    payload = json.loads(_rows(w, "g_org")[0]["payload_json"])
    assert payload["publications"] == [
        {"id": "pub_tokens", "scope_id": "g_org", "text": "Token lifetime is 15 minutes."}
    ]


def test_no_secret_context_line_and_no_reason_text_is_in_the_report(w: World) -> None:
    _run(w)
    blob = json.dumps(_rows(w, "g_org"))
    assert SECRET_WEB not in blob and SECRET_API not in blob and "SECRET" not in blob
    assert "disagree" not in blob  # the judge's reason is the operator's, not the parent's


def test_a_report_is_not_stored_as_a_contribution_or_in_the_parents_memory(w: World) -> None:
    contributions = count(w, "contributions")
    summary_before = w.summaries.read("g_org").model_dump_json()
    _run(w)
    assert count(w, "contributions") == contributions
    assert w.summaries.read("g_org").model_dump_json() == summary_before


def test_both_siblings_finding_the_same_clash_files_one_report(w: World) -> None:
    _run(w, {"g_web": CLASH, "g_api": CLASH})
    assert len(_rows(w, "g_org")) == 1 and len(_rows(w, "operator")) == 1


def test_a_clash_between_cousins_goes_to_their_closest_common_parent(tmp_path: Path) -> None:
    """Not the root: g_a and g_b share g_mid; g_c hangs off g_root directly."""
    import yaml

    from strata.fleet_config import FleetConfig
    from strata.migrator import run_migrations
    from strata.record_store import RecordStore
    from strata.summary_store import SummaryStore
    from tests.v124_s7_support import put_rules, rule

    raw = {
        "strata": [{"id": f"L{i}", "name": f"l{i}", "ordinal": i} for i in range(3)],
        "scopes": [
            {"id": "g_root", "name": "R", "stratum_id": "L0"},
            {"id": "g_mid", "name": "M", "stratum_id": "L1"},
            {"id": "g_a", "name": "A", "stratum_id": "L2"},
            {"id": "g_b", "name": "B", "stratum_id": "L2"},
        ],
        "edges": [
            {"from": "g_mid", "to": "g_root"},
            {"from": "g_a", "to": "g_mid"},
            {"from": "g_b", "to": "g_mid"},
        ],
    }
    path = tmp_path / "fleet.yaml"
    path.write_text(yaml.dump(raw))
    fleet = FleetConfig.load(path)
    db = str(tmp_path / "s.db")
    run_migrations(db)
    store, summaries = RecordStore(db), SummaryStore(str(tmp_path / "sum"))
    w2 = type("W", (), {"store": store, "summaries": summaries})()
    put_rules(w2, "g_root", [rule("c_top", "Top rule.", "g_root")])  # type: ignore[arg-type]
    put_rules(w2, "g_a", [rule("r_a", "A rule.", "g_a")])  # type: ignore[arg-type]
    put_rules(w2, "g_b", [rule("r_b", "B rule.", "g_b")])  # type: ignore[arg-type]
    finding = [{"kind": "contradiction", "item_ids": ["r_a", "r_b", "c_top"], "reason": "x"}]
    review_pass.run(store, fleet, summaries, judge=FakeJudge({"g_a": finding}), now=NOW)
    recipients = [
        r[0]
        for r in store._conn.execute(  # noqa: SLF001
            "SELECT recipient_scope FROM review_reports WHERE kind = 'sibling_clash'"
        )
    ]
    assert recipients == ["g_mid"]
    store.close()
