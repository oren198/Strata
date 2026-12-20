"""1.24.1 S1 (spec-1241 section 4): T5-T7, the review pass. Each is RED on 1.24.0 (af13775)."""

from __future__ import annotations

from pathlib import Path

import pytest

from strata import review_pass as rp
from tests.fixtures.aged_store import DUPLICATES, PINNED, AgedStore, build_aged_store


@pytest.fixture
def aged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    a = build_aged_store(tmp_path / "aged")
    a.env(monkeypatch)
    yield a
    a.close()


def _cfg(tmp_path: Path, body: str = "") -> Path:
    path = tmp_path / "cfg" / ".strata" / "config.toml"
    path.parent.mkdir(parents=True)
    path.write_text(body, encoding="utf-8")
    return path


def _judgments(store, n: int, created: str) -> None:  # noqa: ANN001
    """*n* more completed judgments, stamped *created* (a SQL expression)."""
    conn = store._conn  # noqa: SLF001
    start = conn.execute("SELECT COUNT(*) FROM contributions").fetchone()[0]
    with conn:
        for i in range(n):
            cid = f"c_bulk_{start + i}"
            conn.execute(
                "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
                "contributor_scope_id, contributor_session_id, contributor_ts, created_at) "
                f"VALUES (?, 'g_live', 'n', 'context', 'g_live', 's', 't', {created})", (cid,),
            )  # fmt: skip
            conn.execute(
                "INSERT INTO judgments (id, contribution_id, decision, judged_by, created_at) "
                f"VALUES (?, ?, 'accept_as_context', 'scope-manager', {created})",
                (f"j_bulk_{start + i}", cid),
            )


def test_t5_enabling_on_609_judgments_starts_no_catch_up_pass(
    aged: AgedStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """rp_708ae09d4799 shape: enabled at 609 judgments with every=100, then ONE more judgment."""
    started: list[str] = []
    monkeypatch.setattr(rp, "spawn_detached", lambda pass_id, **_kw: started.append(pass_id))
    cfg = _cfg(tmp_path, "[review_pass]\nenabled = true\nevery = 100\n")
    have = aged.store._conn.execute("SELECT COUNT(*) FROM judgments").fetchone()[0]  # noqa: SLF001
    _judgments(aged.store, 609 - have, "datetime('now', '-1 day')")
    rp.record_act(aged.store, "enable", 100)  # the operator turns the pass on
    _judgments(aged.store, 1, "datetime('now', '+1 minute')")  # the 610th, after the enable
    rp.maybe_trigger(aged.store, config_path=cfg)
    assert started == []  # no catch-up for the 6 milestones that passed before the enable
    conn = aged.store._conn  # noqa: SLF001
    assert conn.execute("SELECT COUNT(*) FROM review_passes").fetchone()[0] == 0
    assert rp.status(aged.store, config_path=cfg)["next_trigger_at_judgment"] == 700
    _judgments(aged.store, 90, "datetime('now', '+1 minute')")  # the 700th
    rp.maybe_trigger(aged.store, config_path=cfg)
    (milestone,) = conn.execute("SELECT milestone FROM review_passes").fetchone()
    assert milestone == 7 and len(started) == 1  # the next pass is at 700


def _run_pass(a: AgedStore, tmp_path: Path) -> dict:
    return rp.run(a.store, a.fleet, a.summaries, now=PINNED, config_path=_cfg(tmp_path))


def test_t6_review_reports_in_the_perspective_carry_item_ids(
    aged: AgedStore, tmp_path: Path
) -> None:
    """The 44 rr_ rows without ids: lost_rule and stuck_item items name what they are about."""
    report = _run_pass(aged, tmp_path)
    assert {f["kind"] for f in report["findings"]} >= {"lost_rule", "stuck_item"}
    block = rp.reports_block(aged.store, "g_live")
    assert block is not None
    items = [i for i in block["items"] if i["kind"] in ("lost_rule", "stuck_item")]
    assert items and all(i.get("item_ids") for i in items)
    named = {x for i in items for x in i["item_ids"] if i["kind"] == "lost_rule"}
    assert named == {*aged.ids["lost"], *aged.ids["dupes"]}  # none flagged: retired, superseded


def test_t7_lost_rule_one_finding_per_distinct_rule_and_one_per_duplicate_group(
    aged: AgedStore,
) -> None:
    """g_arch: 3 distinct rules give 3 findings; identical rows give ONE with all their ids."""
    findings = rp.lost_rules(aged.store, aged.fleet, aged.summaries)
    distinct = sorted(f["item_ids"] for f in findings if set(f["item_ids"]) & set(aged.ids["lost"]))
    assert distinct == sorted([i] for i in aged.ids["lost"])
    (group,) = [f for f in findings if set(f["item_ids"]) & set(aged.ids["dupes"])]
    assert sorted(group["item_ids"]) == sorted(aged.ids["dupes"]) and group["count"] == DUPLICATES
    assert len(findings) == 4  # 3 distinct + 1 group; the retired and the superseded are not here


def test_t7_forty_three_identical_rows_are_one_finding(aged: AgedStore) -> None:
    """The 43 gRPC shape."""
    from tests.fixtures.aged_store import DUPLICATE_TEXT  # noqa: PLC0415
    from tests.lost_directive_world import contributor  # noqa: PLC0415

    ids = list(aged.ids["dupes"])
    for _n in range(43 - DUPLICATES):
        cid = aged.store.append_contribution(
            scope_id="g_live", content=DUPLICATE_TEXT, proposed_classification="directive",
            subject="grpc", supersedes=None, contributor=contributor("g_live"),
        ).id  # fmt: skip
        aged.store.record_judgment(
            contribution_id=cid, decision="accept_as_directive", judged_by="scope-manager"
        )
        ids.append(cid)
    findings = rp.lost_rules(aged.store, aged.fleet, aged.summaries)
    (group,) = [f for f in findings if set(f["item_ids"]) & set(ids)]
    assert len(group["item_ids"]) == 43 and group["count"] == 43
