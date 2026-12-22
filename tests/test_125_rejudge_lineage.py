"""The split's re-judge is shown the context lineage, as a normal single judgment near the budget
is; a line that moved or changed under it is not given the old line's notes."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from strata.context_ops import lines_for
from strata.lineage import LineageLineView
from strata.scope_manager import ScopeManager
from strata.summary_store import ScopeSummary
from tests.test_scope_manager import (
    NEW_CONTRIBUTION,
    SCOPE,
    SECOND_CONTRIBUTION,
    STRATUM,
    _fake_response,
)

pytestmark = pytest.mark.usefixtures("relation_stub")

CONTEXT = "alpha one\nbeta two\ngamma three"
VIEW = [
    LineageLineView(line_no=n, items=((f"c_note{n}", "2026-12-01", "examined"),)) for n in (1, 2, 3)
]


def test_the_re_judge_is_shown_the_lineage_of_the_unchanged_lines() -> None:
    a, b = (
        replace(c, proposed_classification="context")
        for c in (NEW_CONTRIBUTION, SECOND_CONTRIBUTION)
    )
    lines = lines_for(CONTEXT)
    ops = [
        {
            "op": "replace",
            "line_id": lines[1].line_id,
            "text": f"beta by {m.id}",
            "rests_on": [m.id],
        }
        for m in (a, b)
    ]
    verdicts = [
        {"contribution_id": m.id, "decision": "accept_as_context", "reasoning": "ok"}
        for m in (a, b)
    ]
    answers = [
        {"verdicts": verdicts, "directive_ops": [], "context_ops": ops},
        {
            "decision": "accept_as_context",
            "reasoning": "ok",
            "directive_ops": [],
            "context_ops": [{"op": "add", "text": "delta", "rests_on": [b.id]}],
        },
    ]
    client = MagicMock()
    client.messages.create.side_effect = lambda **_kw: _fake_response(
        answers.pop(0) if len(answers) > 1 else answers[0]
    )
    ScopeManager(client=client).judge_batch(
        scope=SCOPE,
        stratum=STRATUM,
        current_summary=ScopeSummary(
            scope_id=SCOPE.id,
            directives=[],
            context=CONTEXT,
            updated_at="2026-12-01T00:00:00+00:00",
        ),
        recent_contributions=[],
        new_contributions=[a, b],
        context_lines=lines,
        lineage_view=VIEW,
        summary_max_words=8,
    )
    sent = client.messages.create.call_args_list[-1].kwargs["messages"][0]["content"]
    rejudge = sent if isinstance(sent, str) else "".join(p.get("text", "") for p in sent)
    assert "[1] rests on c_note1" in rejudge and "[3] rests on c_note3" in rejudge
    assert "[2] rests on no admitted note" in rejudge  # changed by the earlier member
    assert "c_note2 (" not in rejudge
