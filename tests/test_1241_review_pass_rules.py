"""1.24.1 S3: the rules around the review pass's counter and the grouping of identical lost
rules (beyond T5-T7 of S1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from strata import review_pass as rp
from tests.fixtures.aged_store import AgedStore, build_aged_store
from tests.lost_directive_world import contributor
from tests.test_1241_review_pass import _cfg, _judgments


@pytest.fixture
def aged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    a = build_aged_store(tmp_path / "aged")
    a.env(monkeypatch)
    yield a
    a.close()


def test_a_second_enable_sets_a_new_baseline_and_a_never_enabled_store_is_unchanged(
    aged: AgedStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str] = []
    monkeypatch.setattr(rp, "spawn_detached", lambda pass_id, **_kw: started.append(pass_id))
    cfg = _cfg(tmp_path, "[review_pass]\nenabled = true\nevery = 10\n")
    conn = aged.store._conn  # noqa: SLF001
    have = conn.execute("SELECT COUNT(*) FROM judgments").fetchone()[0]
    _judgments(aged.store, 25 - have, "datetime('now', '-3 days')")
    rp.maybe_trigger(aged.store, config_path=cfg)  # no enable act: the 1.24.0 rule, a pass at 2
    assert len(started) == 1
    conn.execute("DELETE FROM review_passes")
    conn.commit()
    started.clear()
    rp.record_act(aged.store, "enable", 10)
    conn.execute("UPDATE review_pass_acts SET created_at = datetime('now', '-1 day')")
    conn.commit()
    _judgments(aged.store, 20, "datetime('now', '-12 hours')")  # 45 judgments; the act saw 25
    rp.maybe_trigger(aged.store, config_path=cfg)  # milestone 4 is above the act's 2
    assert len(started) == 1


def test_identical_rows_are_grouped_only_within_a_scope_and_a_subject(aged: AgedStore) -> None:
    store = aged.store
    for scope, subject, text in (
        ("g_full", "x", "Always  sign the release."),
        ("g_full", "x", "always sign the release."),  # same words, case and spaces
        ("g_full", "y", "Always sign the release."),  # another subject
        ("g_idle", "x", "Always sign the release."),  # another scope
    ):
        cid = store.append_contribution(
            scope_id=scope, content=text, proposed_classification="directive",
            subject=subject, supersedes=None, contributor=contributor(scope),
        ).id  # fmt: skip
        store.record_judgment(
            contribution_id=cid, decision="accept_as_directive", judged_by="scope-manager"
        )
    findings = rp.lost_rules(store, aged.fleet, aged.summaries)
    sized = sorted(
        (f["scope_id"], f["count"]) for f in findings if f["scope_id"] in ("g_full", "g_idle")
    )
    assert sized == [("g_full", 1), ("g_full", 2), ("g_idle", 1)]
