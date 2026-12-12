"""A file belongs to one scope (ADR 0002 addendum, D5), checked where the fleet is known.

Two ids can lead to the same file name: ``x``'s publication and ``x.pub``'s summary are both
``x.pub.md``; ids that differ by case do on a case-insensitive file system. A write is refused,
BEFORE anything is recorded or judged, only when the file already there holds another scope of the
fleet as loaded now (archived ones included). A file naming a scope that is no longer in the fleet
is carried on with, as before.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata.app import run_contribution
from strata.fleet_config import FleetConfig
from strata.locks import configure_lock_dir
from strata.migrator import run_migrations
from strata.publication import (
    PublishedItem,
    _write_publication,
    apply_judged_withdrawals,
    bootstrap_publication,
    propagate_claim_correction,
    propose_publish,
    read_publication,
)
from strata.record_store import ContributorRef, RecordStore
from strata.safe_paths import ScopeFileConflict, ensure_scope_files_free
from strata.scope_manager import ScopeManager
from strata.summary_store import ScopeSummary, SummaryStore


def _response(payload: dict) -> MagicMock:
    block = MagicMock()
    block.type = "tool_use"
    block.input = payload
    reply = MagicMock()
    reply.content = [block]
    reply.usage = None
    return reply


def _world(tmp_path: Path, ids: list[str]):
    store = tmp_path / "store"
    store.mkdir(exist_ok=True)
    lines = "".join(f"  - {{id: {json.dumps(i)}, name: n, stratum_id: L0}}\n" for i in ids)
    (store / "fleet.yaml").write_text(
        "strata:\n  - {id: L0, name: a, ordinal: 0}\nscopes:\n" + lines + "edges: []\n"
    )
    db = str(store / "s.db")
    run_migrations(db)
    configure_lock_dir(store / ".locks")
    return (
        FleetConfig.load(store / "fleet.yaml"),
        RecordStore(db),
        SummaryStore(str(store / "summaries")),
        db,
    )


def _client() -> MagicMock:
    client = MagicMock()
    client.messages.create.side_effect = lambda **_: _response(
        {
            "decision": "accept_as_directive",
            "reasoning": "ok",
            "directive_ops": [{"op": "append"}],
            "new_context": None,
        }
    )
    return client


def _contribute(world, scope_id: str, text: str):
    fleet, records, summaries, _ = world
    return run_contribution(
        scope=fleet.get_scope(scope_id),
        stratum=fleet.strata[0],
        content=text,
        proposed_classification="directive",
        subject=None,
        supersedes=None,
        contributor=ContributorRef(
            scope_id=scope_id, skill=None, session_id="s", ts="2026-12-12T10:00:00+00:00"
        ),
        fleet=fleet,
        record_store=records,
        summary_store=summaries,
        scope_manager=ScopeManager(client=_client()),
        summary_max_words=500,
    )


def _item() -> PublishedItem:
    return PublishedItem(
        id="p_1",
        kind="context",
        subject=None,
        anchors=[],
        content="a published fact",
        published_at="2026-12-12T00:00:00+00:00",
    )


def _count(db: str, sql: str) -> int:
    with sqlite3.connect(db) as conn:
        return conn.execute(sql).fetchone()[0]


def _publish(world, scope_id: str):
    fleet, records, summaries, _ = world
    return propose_publish(
        scope_id,
        "a published fact",
        "context",
        None,
        [],
        ContributorRef(
            scope_id=scope_id, skill=None, session_id="s", ts="2026-12-12T10:00:00+00:00"
        ),
        fleet=fleet,
        record_store=records,
        summary_store=summaries,
        scope_manager=ScopeManager(client=_client()),
    )


# -- the two directions of a real collision ------------------------------------------------------


def test_x_publishing_over_the_summary_of_x_pub_is_refused_and_records_nothing(
    tmp_path: Path,
) -> None:
    world = _world(tmp_path, ["x", "x.pub"])
    _contribute(world, "x.pub", "Pumps stop at midnight.")
    file = tmp_path / "store/summaries/x.pub.md"
    before = file.read_bytes()
    with pytest.raises(ScopeFileConflict) as raised:
        _publish(world, "x")
    assert "'x'" in str(raised.value) and "'x.pub'" in str(raised.value)
    assert file.read_bytes() == before
    assert world[2].read("x.pub").directives[0].content == "Pumps stop at midnight."
    db = world[3]
    assert _count(db, "select count(*) from publication_acts") == 0
    assert _count(db, "select count(*) from publication_judgments") == 0


def test_x_pub_contributing_over_the_publication_of_x_is_refused_before_it_is_recorded(
    tmp_path: Path,
) -> None:
    world = _world(tmp_path, ["x", "x.pub"])
    _write_publication("x", [_item()], summaries_dir=str(world[2].summaries_dir))
    file = tmp_path / "store/summaries/x.pub.md"
    before = file.read_bytes()
    before_contributions = _count(world[3], "select count(*) from contributions")
    with pytest.raises(ScopeFileConflict) as raised:
        _contribute(world, "x.pub", "Gauges read zero.")
    assert "'x'" in str(raised.value) and "'x.pub'" in str(raised.value)
    assert file.read_bytes() == before
    assert len(read_publication("x", summaries_dir=str(world[2].summaries_dir))) == 1
    assert _count(world[3], "select count(*) from contributions") == before_contributions
    assert _count(world[3], "select count(*) from judgments") == 0


def test_reading_x_pub_names_the_cause_not_a_key_error(tmp_path: Path) -> None:
    world = _world(tmp_path, ["x", "x.pub"])
    _write_publication("x", [_item()], summaries_dir=str(world[2].summaries_dir))
    with pytest.raises(ScopeFileConflict) as raised:
        world[2].read("x.pub")
    assert "'x'" in str(raised.value) and "'x.pub'" in str(raised.value)


def test_bootstrap_is_checked_before_anything_is_recorded(tmp_path: Path) -> None:
    world = _world(tmp_path, ["x", "x.pub"])
    _contribute(world, "x.pub", "Pumps stop at midnight.")
    fleet, records, summaries, db = world
    with pytest.raises(ScopeFileConflict):
        bootstrap_publication(
            "x",
            fleet=fleet,
            record_store=records,
            summary_store=summaries,
            scope_manager=ScopeManager(client=_client()),
        )
    assert _count(db, "select count(*) from publication_acts") == 0


# -- what keeps working as on 1.22.0 --------------------------------------------------------------


def test_a_scope_renamed_by_case_keeps_its_memory_and_goes_on_contributing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file system ignores case (faked): g_Team.md is what g_team opens."""
    monkeypatch.setattr("strata.safe_paths._fs_ignores_case", lambda directory: True)
    world = _world(tmp_path, ["g_Team"])
    _contribute(world, "g_Team", "Old rule.")
    (tmp_path / "store/summaries/g_team.md").symlink_to("g_Team.md")  # the case-insensitive view
    renamed = _world(tmp_path, ["g_team"])
    assert renamed[2].read("g_team").directives[0].content == "Old rule."
    assert _contribute(renamed, "g_team", "New rule.").decision == "accept_as_directive"
    assert len(renamed[2].read("g_team").directives) == 2


def test_x_goes_on_publishing_after_the_scope_x_pub_was_removed_from_the_fleet(
    tmp_path: Path,
) -> None:
    world = _world(tmp_path, ["x", "x.pub"])
    _contribute(world, "x.pub", "Pumps stop at midnight.")
    removed = _world(tmp_path, ["x"])  # x.pub.md still names x.pub, which is gone
    ensure_scope_files_free(removed[0], "x", removed[2].summaries_dir)
    _write_publication("x", [_item()], summaries_dir=str(removed[2].summaries_dir))
    assert len(read_publication("x", summaries_dir=str(removed[2].summaries_dir))) == 1


def test_an_archived_scope_still_counts_as_another_scope_of_the_fleet(tmp_path: Path) -> None:
    world = _world(tmp_path, ["x", "x.pub"])
    _contribute(world, "x.pub", "Pumps stop at midnight.")
    fleet_file = tmp_path / "store/fleet.yaml"
    fleet_file.write_text(
        fleet_file.read_text().replace(
            '{id: "x.pub", name: n,', '{id: "x.pub", status: archived, name: n,'
        )
    )
    fleet = FleetConfig.load(fleet_file)
    assert fleet.get_scope("x.pub").status == "archived"
    with pytest.raises(ScopeFileConflict):
        ensure_scope_files_free(fleet, "x", world[2].summaries_dir)


def test_a_scope_writes_its_own_files_as_before(tmp_path: Path) -> None:
    world = _world(tmp_path, ["g_a", "g_b"])
    _contribute(world, "g_a", "one")
    _contribute(world, "g_a", "two")
    assert len(world[2].read("g_a").directives) == 2
    _write_publication("g_a", [_item()], summaries_dir=str(world[2].summaries_dir))
    _write_publication("g_a", [_item(), _item()], summaries_dir=str(world[2].summaries_dir))
    assert len(read_publication("g_a", summaries_dir=str(world[2].summaries_dir))) == 2


def test_a_file_that_merely_names_another_scope_is_not_a_collision(tmp_path: Path) -> None:
    """A relabelled or copied file (g_backend.md naming g_arch) is overwritten as it always was."""
    world = _world(tmp_path, ["g_arch", "g_backend"])
    world[2].write(
        "g_backend",
        ScopeSummary(
            scope_id="g_arch", directives=[], context="m", updated_at="2026-12-12T00:00:00+00:00"
        ),
    )
    assert _contribute(world, "g_backend", "now correct").decision == "accept_as_directive"


def test_ids_that_differ_only_by_case_on_a_case_insensitive_file_system(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Faked: names are folded, as on macOS or Windows (not run on either)."""
    monkeypatch.setattr("strata.safe_paths._fs_ignores_case", lambda directory: True)
    world = _world(tmp_path, ["Team", "team"])
    summary = ScopeSummary(
        scope_id="Team", directives=[], context="first", updated_at="2026-12-12T00:00:00+00:00"
    )
    world[2].write("Team", summary)
    with pytest.raises(ScopeFileConflict) as raised:
        ensure_scope_files_free(world[0], "team", world[2].summaries_dir)
    assert "'Team'" in str(raised.value) and "'team'" in str(raised.value)


def test_on_a_case_sensitive_file_system_a_case_pair_is_two_files(tmp_path: Path) -> None:
    world = _world(tmp_path, ["Team", "team"])
    world[2].write(
        "Team",
        ScopeSummary(
            scope_id="Team", directives=[], context="a", updated_at="2026-12-12T00:00:00+00:00"
        ),
    )
    ensure_scope_files_free(world[0], "team", world[2].summaries_dir)  # no error


def test_x_beside_x_pub_both_keep_working_when_they_do_not_collide(tmp_path: Path) -> None:
    """Restored and made full (it was dropped when D5 was reworked): as on 1.22.0, both scopes
    contribute, twice, while x never publishes; each writes only its own file."""
    world = _world(tmp_path, ["x", "x.pub"])
    for text in ("Valves open at dawn.", "Tanks are painted blue."):
        assert _contribute(world, "x", text).decision == "accept_as_directive"
    for text in ("Pumps stop at midnight.", "Gauges read zero."):
        assert _contribute(world, "x.pub", text).decision == "accept_as_directive"
    assert [d.content for d in world[2].read("x").directives] == [
        "Valves open at dawn.",
        "Tanks are painted blue.",
    ]
    assert [d.content for d in world[2].read("x.pub").directives] == [
        "Pumps stop at midnight.",
        "Gauges read zero.",
    ]


def test_a_withdrawal_for_x_never_raises_and_leaves_the_file_of_x_pub_alone(
    tmp_path: Path,
) -> None:
    """Both withdrawal paths run after a summary is written: when x.pub.md is x.pub's summary, x
    has no publication, so they return an empty list."""
    world = _world(tmp_path, ["x", "x.pub"])
    for scope, text in (("x", "Valves open at dawn."), ("x.pub", "Pumps stop at midnight.")):
        _contribute(world, scope, text)
    fleet, records, summaries, db = world
    file = tmp_path / "store/summaries/x.pub.md"
    before = file.read_bytes()
    withdrawn = apply_judged_withdrawals(
        "x",
        ["p_1"],
        judged_by="scope-manager",
        reasoning=None,
        fleet=fleet,
        record_store=records,
        summaries_dir=str(summaries.summaries_dir),
    )
    corrected = propagate_claim_correction(
        "x",
        claim_id="c_1",
        corrected_claim_content="a published fact",
        correcting_content="not so",
        trigger_id="c_2",
        already_withdrawn=[],
        fleet=fleet,
        record_store=records,
        summaries_dir=str(summaries.summaries_dir),
    )
    assert withdrawn == [] and corrected == []
    assert file.read_bytes() == before
    assert summaries.read("x.pub").directives[0].content == "Pumps stop at midnight."
    assert _contribute(world, "x", "Still contributing.").decision == "accept_as_directive"
