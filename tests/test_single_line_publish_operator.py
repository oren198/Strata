"""strata_publish and the operator commands put the subject on one line (spec 03a)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from strata.fleet_config import FleetConfig
from strata.operator import operator_publish, operator_supersede_item, read_operator_layer
from strata.record_store import RecordStore
from strata.scope_manager import PublicationJudgment
from strata.summary_store import SummaryStore

from .test_mcp_server import (
    _load_mcp_module,
    _make_db,
    _make_fleet_yaml,
    _patch_agent_binding,
    _seed_summary_with_directive,
)

BREAKS = ["\n", "\r", "\r\n", "\x85", "\u2028", "\x00"]
IDS = ["lf", "cr", "crlf", "nel", "ls", "nul"]


async def _publish(tmp_path: Path, *, subject, skill="strata-developer", session="sess_pub"):
    db_path = _make_db(tmp_path)
    summaries_dir = str(tmp_path / "summaries")
    fleet_path = _make_fleet_yaml(tmp_path)
    mod = _load_mcp_module(db_path, summaries_dir, str(fleet_path))
    fleet = FleetConfig.load(fleet_path)
    ss = SummaryStore(summaries_dir)
    _seed_summary_with_directive(ss, "g_backend", "c_dir1")
    scope_p, skill_p, session_p = _patch_agent_binding(
        mod, scope="g_backend", skill=skill, session_id=session
    )
    judgment = PublicationJudgment(decision="accept", reasoning="Fit for export.")
    with (
        scope_p,
        skill_p,
        session_p,
        patch.object(mod, "_load_fleet", return_value=fleet),
        patch("strata.scope_manager.ScopeManager.judge_publication", return_value=judgment),
        patch("anthropic.Anthropic", return_value=MagicMock()),
    ):
        mod._summary_store = ss
        result = await mod.strata_publish(
            content="Use protobuf for all RPC.",
            kind="directive",
            anchors=["c_dir1"],
            subject=subject,
        )
    from strata.publication import read_publication

    with RecordStore(db_path) as rs:
        (act,) = rs.list_publication_acts(scope_id="g_backend")
    return result, act, read_publication("g_backend", summaries_dir=summaries_dir)


@pytest.mark.parametrize("br", BREAKS, ids=IDS)
async def test_publish_subject_with_a_line_break_is_stored_on_one_line(tmp_path, br):
    result, act, items = await _publish(tmp_path, subject=f"rpc{br}protocol")
    assert act.subject == "rpc protocol"
    assert items[0].subject == "rpc protocol"
    assert result["judgment"]["decision"] == "accept"
    assert result["label_note"] == "The subject was put on one line."


@pytest.mark.parametrize("br", BREAKS, ids=IDS)
async def test_publish_skill_and_session_id_with_a_line_break_are_stored_on_one_line(tmp_path, br):
    result, act, _ = await _publish(
        tmp_path, subject="rpc", skill=f"dev{br}skill", session=f"s{br}1"
    )
    assert act.proposer.skill == "dev skill"
    assert act.proposer.session_id == "s 1"
    assert "The skill was put on one line." in result["label_note"]
    assert "The session id was put on one line." in result["label_note"]


async def test_an_ordinary_publish_has_the_result_it_has_today(tmp_path):
    result, act, _ = await _publish(tmp_path, subject="rpc-protocol")
    assert "label_note" not in result
    assert act.subject == "rpc-protocol"


# -- operator commands -----------------------------------------------------------------------------
def _operator_world(tmp_path: Path):
    db_path = _make_db(tmp_path)
    fleet = FleetConfig.load(_make_fleet_yaml(tmp_path))
    return RecordStore(db_path), fleet, str(tmp_path / "summaries")


@pytest.mark.parametrize("br", BREAKS, ids=IDS)
def test_operator_publish_stores_the_subject_on_one_line(tmp_path, br):
    store, fleet, summaries = _operator_world(tmp_path)
    with store:
        item = operator_publish(
            "g_backend", "Ship nothing on Fridays.", f"release{br}rule",
            record_store=store, summaries_dir=summaries, fleet=fleet,
        )  # fmt: skip
        assert item.subject == "release rule"
        text = (Path(summaries) / "operator" / "g_backend.md").read_text(encoding="utf-8")
    assert "- subject: release rule\n" in text
    assert "release\n" not in text.replace("- subject: release rule\n", "")


@pytest.mark.parametrize("br", BREAKS, ids=IDS)
def test_operator_supersede_item_stores_the_subject_on_one_line(tmp_path, br):
    store, fleet, summaries = _operator_world(tmp_path)
    with store:
        first = operator_publish(
            "g_backend",
            "Old rule.",
            "rule",
            record_store=store,
            summaries_dir=summaries,
            fleet=fleet,
        )
        item = operator_supersede_item(
            "g_backend", first.id, "New rule.", f"new{br}rule",
            record_store=store, summaries_dir=summaries, fleet=fleet,
        )  # fmt: skip
        assert item.subject == "new rule"
        assert [i.subject for i in read_operator_layer("g_backend", summaries_dir=summaries)] == [
            "new rule"
        ]


def test_the_cli_says_so_when_the_subject_was_put_on_one_line(capsys):
    from strata.__main__ import _print_label_note

    _print_label_note("a\nb")
    _print_label_note("fine")
    _print_label_note(None)
    assert capsys.readouterr().out == "The subject was put on one line.\n"


@pytest.mark.parametrize("br", BREAKS, ids=IDS)
def test_operator_supersede_of_a_scope_directive_stores_the_subject_on_one_line(tmp_path, br):
    from strata.operator import operator_supersede

    from .lost_directive_world import World

    w = World(tmp_path)
    try:
        old = w.seed()
        new = operator_supersede(
            w.scope_id, old, "Corrected rule.", f"fixed{br}rule",
            fleet=w.fleet, record_store=w.rs, summary_store=w.summaries,
        )  # fmt: skip
        assert new.subject == "fixed rule"
        stored = w.summaries.read(w.scope_id)
        assert [d.subject for d in stored.directives] == ["fixed rule"]
        text = (Path(w.summaries.summaries_dir) / f"{w.scope_id}.md").read_text(encoding="utf-8")
        assert "- subject: fixed rule\n" in text
    finally:
        w.close()
