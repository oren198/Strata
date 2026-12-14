"""strata_contribute and POST /contribute put subject, skill and session id on one line (spec 03a).

Nothing is refused: the contribution is recorded and judged with the labels on one line, and the
result says so in one sentence. An ordinary call's result carries no such sentence.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from strata.fleet_config import FleetConfig
from strata.record_store import RecordStore
from strata.scope_manager import ScopeManagerJudgment

from .test_mcp_server import (
    _load_mcp_module,
    _make_db,
    _make_fleet_yaml,
    _make_summary,
)

BREAKS = ["\n", "\r", "\r\n", "\x85", "\u2028", "\x00"]
IDS = ["lf", "cr", "crlf", "nel", "ls", "nul"]


async def _contribute(tmp_path: Path, *, subject=None, skill="strata-developer", session="sess_t"):
    db_path = _make_db(tmp_path)
    fleet_path = _make_fleet_yaml(tmp_path)
    mod = _load_mcp_module(db_path, str(tmp_path / "summaries"), str(fleet_path))
    fleet = FleetConfig.load(fleet_path)
    judgment = ScopeManagerJudgment(
        decision="accept_as_context",
        reasoning="ok",
        new_summary=_make_summary("g_arch", "updated context"),
    )
    judge = MagicMock(return_value=judgment)
    with (
        patch.object(mod, "_AGENT_SCOPE", "g_backend"),
        patch.object(mod, "_AGENT_SKILL", skill),
        patch.object(mod, "_AGENT_SESSION_ID", session),
        patch.object(mod, "_load_fleet", return_value=fleet),
        patch("strata.scope_manager.ScopeManager.judge", judge),
        patch("anthropic.Anthropic", return_value=MagicMock()),
    ):
        result = await mod.strata_contribute(
            scope_id="g_arch",
            content="All services should use structured logging.",
            proposed_classification="context",
            subject=subject,
        )
    with RecordStore(db_path) as rs:
        (row,) = rs.list_contributions(scope_id="g_arch")
    return result, row, judge


@pytest.mark.parametrize("br", BREAKS, ids=IDS)
async def test_a_subject_with_a_line_break_is_stored_on_one_line_and_judged(tmp_path, br):
    result, row, judge = await _contribute(tmp_path, subject=f"logging{br}standard")
    assert row.subject == "logging standard"
    assert judge.call_count == 1
    assert judge.call_args.kwargs["new_contribution"].subject == "logging standard"
    assert result["judgment"]["decision"] == "accept_as_context"
    assert "The subject was put on one line." in result["label_note"]


@pytest.mark.parametrize("br", BREAKS, ids=IDS)
async def test_a_skill_with_a_line_break_is_stored_on_one_line(tmp_path, br):
    result, row, _ = await _contribute(tmp_path, skill=f"strata{br}developer")
    assert row.contributor.skill == "strata developer"
    assert "The skill was put on one line." in result["label_note"]


@pytest.mark.parametrize("br", BREAKS, ids=IDS)
async def test_a_session_id_with_a_line_break_is_stored_on_one_line(tmp_path, br):
    result, row, _ = await _contribute(tmp_path, session=f"sess{br}t")
    assert row.contributor.session_id == "sess t"
    assert "The session id was put on one line." in result["label_note"]


async def test_an_ordinary_call_has_the_result_it_has_today(tmp_path):
    result, row, _ = await _contribute(tmp_path, subject="logging-standard")
    assert "label_note" not in result
    assert set(result) <= {"contribution_id", "judgment", "relation", "fleet_notice"}
    assert row.subject == "logging-standard"


@pytest.mark.parametrize("subject", ["café ☕", "emoji 🚀", 'quo"te', "a: b", "[x] {y}", "a/b"])
async def test_subjects_with_accents_emoji_quotes_colons_and_brackets_pass_unchanged(
    tmp_path, subject
):
    result, row, _ = await _contribute(tmp_path, subject=subject)
    assert row.subject == subject
    assert "label_note" not in result


async def test_a_subject_of_only_line_breaks_is_stored_as_no_subject(tmp_path):
    result, row, _ = await _contribute(tmp_path, subject="\n\r\x00")
    assert row.subject is None
    assert "The subject was put on one line." in result["label_note"]
