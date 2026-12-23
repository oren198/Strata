"""A batch member is judged by the same rules as a single judgment, and the recorded decision
says what was stored."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata.app import _judge_and_record, _judge_batch_and_record
from strata.record_store import ContributorRef
from strata.scope_manager import ScopeManager
from strata.summary_store import Directive, ScopeSummary
from tests.test_scope_manager import _fake_response
from tests.v121_126_support import World

pytestmark = pytest.mark.usefixtures("relation_stub")
SCOPE = "g_web"


def _run(
    root: Path,
    *,
    batch: bool,
    decision: str,
    proposed: str,
    level: int | None,
    reasoning: str = "Fine.",
    note: str = "Deploys need two approvals.",
    parent: str | None = None,
    contributor: str = SCOPE,
):
    root.mkdir()
    w = World(root, {SCOPE: level} if level is not None else {})
    if parent:
        w.summaries.write(
            "g_org",
            ScopeSummary(
                scope_id="g_org",
                context="",
                updated_at="2026-06-01T09:00:00+00:00",
                directives=[
                    Directive(
                        id="c_parent",
                        content=parent,
                        subject="p",
                        source_scope_id="g_org",
                        source_skill="engineer",
                        created_at="2026-06-01T09:00:00+00:00",
                    )
                ],
            ),
        )
    ids = [
        w.store.append_contribution(
            scope_id=SCOPE,
            content=n,
            proposed_classification=proposed,
            subject=None,
            supersedes=None,
            contributor=ContributorRef(
                scope_id=contributor, skill=None, session_id=f"s{i}", ts="2026-12-22T00:00:00Z"
            ),
        ).id
        for i, n in enumerate([note, "The linter runs on commit."])
    ]

    def respond(**kw):
        tool = kw["tools"][0]["name"]
        if tool == "submit_batch_judgment":
            return _fake_response(
                {
                    "verdicts": [
                        {"contribution_id": ids[0], "decision": decision, "reasoning": reasoning},
                        {
                            "contribution_id": ids[1],
                            "decision": "accept_as_context",
                            "reasoning": "ok",
                        },
                    ],
                    "directive_ops": [{"op": "append", "contribution_id": ids[0]}],
                }
            )
        if tool == "submit_judgment":
            return _fake_response(
                {"decision": decision, "reasoning": reasoning, "directive_ops": [{"op": "append"}]}
            )
        return _fake_response({"rules": [], "relation": "unrelated", "kind": "unrelated"})

    client = MagicMock()
    client.messages.create.side_effect = respond
    scope = w.fleet.get_scope(SCOPE)
    common = {
        "scope": scope,
        "stratum": next(s for s in w.fleet.strata if s.id == scope.stratum_id),
        "fleet": w.fleet,
        "record_store": w.store,
        "summary_store": w.summaries,
        "scope_manager": ScopeManager(client=client),
        "summary_max_words": 500,
    }
    if batch:
        _judge_batch_and_record(contributions=[w.store.get_contribution(i) for i in ids], **common)
    else:
        _judge_and_record(contribution=w.store.get_contribution(ids[0]), **common)
    summary = w.summaries.read(SCOPE)
    stored = [d.id for d in summary.directives] if summary else []
    return w.store.get_judgment(ids[0]).decision, ids[0] in stored


@pytest.mark.parametrize("batch", [False, True], ids=["single", "batch"])
@pytest.mark.parametrize("answered", ["accept_as_context", "accept_as_directive"])
def test_a_hearsay_item_never_becomes_a_directive(
    tmp_path: Path, batch: bool, answered: str
) -> None:
    decision, stored = _run(
        tmp_path / "w",
        batch=batch,
        decision=answered,
        proposed="context",
        level=None,
        reasoning="Hearsay: a colleague said so.",
    )
    assert (decision, stored) == ("accept_as_context", False)


@pytest.mark.parametrize("batch", [False, True], ids=["single", "batch"])
@pytest.mark.parametrize("proposed", ["context", "directive"])
def test_a_stored_directive_is_recorded_as_one(tmp_path: Path, batch: bool, proposed: str) -> None:
    decision, stored = _run(
        tmp_path / "w",
        batch=batch,
        decision="accept_as_context",
        proposed=proposed,
        level=None,
    )
    assert (decision, stored) == ("accept_as_directive", True)
