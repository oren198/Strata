"""Slice 1m, ADR 0020 D11: level 0 and level 1 treat an admit that stores nothing the same.

Two isolated worlds (each in its own directory, so one's writes never reach the other's context),
the same forged answer, the same contribution: the recorded judgment and the stored summary must
match between the review levels.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from strata.scope_manager import ADMIT_NOTHING_STORED_REASON
from tests.v121_126_support import World

pytestmark = pytest.mark.usefixtures("relation_stub")


def _worlds(tmp_path: Path) -> tuple[World, World]:
    (tmp_path / "w0").mkdir()
    (tmp_path / "w1").mkdir()
    return World(tmp_path / "w0"), World(tmp_path / "w1", {"g_org": 1})


def _recorded(w: World, outcome) -> dict:  # noqa: ANN001
    summary = w.summaries.read("g_org")
    judgment = w.store.get_judgment(outcome.contribution_id)
    return {
        "directives": [(d.content, d.subject) for d in summary.directives],
        "context": summary.context,
        "decision": judgment.decision,
        "notes": judgment.notes,
    }


def _answer(context: str | None) -> dict:
    return {
        "decision": "accept_as_context",
        "reasoning": "Noted.",
        "directive_ops": [],
        "new_context": context,
    }


@pytest.mark.parametrize(
    ("content", "expected_decision", "expected_note"),
    [
        ("A fresh note about the audit.", "decline", ADMIT_NOTHING_STORED_REASON),
        ("Org context.", "accept_as_context", "Engine: accepted, already held:"),
    ],
    ids=["empty-admit-declined", "already-held-noted"],
)
def test_levels_zero_and_one_record_the_same_outcome(
    tmp_path: Path, content: str, expected_decision: str, expected_note: str
) -> None:
    w0, w1 = _worlds(tmp_path)
    try:
        today = w0.propose(_answer(None), content=content, classification="context")
        held = w1.propose(_answer(None), content=content, classification="context")
        a, b = _recorded(w0, today), _recorded(w1, held)
        assert a == b
        assert a["decision"] == expected_decision
        assert expected_note in a["notes"]
        assert a["context"] == "Org context."  # nothing was stored on either level
    finally:
        w0.close()
        w1.close()
