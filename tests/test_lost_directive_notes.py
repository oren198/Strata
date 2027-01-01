"""Spec 10, revision 3: the engine's notes are written before the inherited-rule checks run, so
they must stay true when the contribution is then declined or held as context. They say only
what was changed in the answer, never that something was stored or kept."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

import strata.scope_manager as sm
from strata.fleet_config import Scope, Stratum
from strata.record_store import Contribution, ContributorRef
from strata.summary_store import Directive, ScopeSummary

UNKNOWN = "c_not_a_directive_here"
OTHER_TEXT = "Every release is tagged by the person who merged it."
REFERENCE_NOTE = (
    f"[Engine: the reference to {UNKNOWN} was removed from the new directive, because "
    f"{UNKNOWN} is not a directive of this scope.]"
)
REMOVAL_NOTE = (
    "[Engine: the removal of the directive c_own0001 was not applied, because the judge "
    "accepted the contribution as context.]"
)
RULE = "Controlled drugs must be counted by two staff at every shift change, across all clinics."
DECLINED = (
    "As discussed with the clinics team at the monthly review, we're starting surgery "
    "intake at 07:30 instead of 08:00."
)
HELD_RULE = "Overdue fines are waived for patrons under 12, ratified across all branches."
HELD = (
    "As product-eng's parent directive already states, we're capping payment retries at 3 "
    "attempts with exponential backoff in our own retry logic here, for clarity on how checkout "
    "implements it."
)
STRATUM = Stratum(id="L2", name="dev", ordinal=2)
TS = "2026-10-04T09:00:00+00:00"


def _response(payload: dict) -> MagicMock:
    block = MagicMock()
    block.type = "tool_use"
    block.input = payload
    block.id = "toolu_x"
    response = MagicMock()
    response.content = [block]
    response.stop_reason = "tool_use"
    response.usage = None
    return response


def _judge(
    text: str,
    rule: str,
    ops: list[dict],
    decision: str,
    path: str,
    unrelated: bool = False,
) -> tuple[str, str, list]:
    """Run one contribution through ``judge`` or ``judge_batch`` under an inherited *rule*, with
    a scripted judge. Returns (the contribution's verdict, its record note, the directives left)."""
    parent = Directive(
        id="c_parent",
        content=rule,
        subject=None,
        source_scope_id="g_par",
        source_skill="lead",
        created_at=TS,
    )
    own = Directive(
        id="c_own0001",
        content="Keep notes tidy.",
        subject=None,
        source_scope_id="s_kid",
        source_skill="lead",
        created_at=TS,
    )

    def create(**kw):  # noqa: ANN003, ANN202
        name = (kw.get("tool_choice") or {}).get("name")
        if name == "submit_judgment":
            return _response(
                {
                    "decision": decision,
                    "reasoning": "scripted",
                    "directive_ops": ops,
                    "new_context": None,
                }
            )
        if name == "submit_batch_judgment":
            return _response(
                {
                    "verdicts": [
                        {
                            "contribution_id": "c_new00001",
                            "decision": decision,
                            "reasoning": "scripted",
                        },
                        {
                            "contribution_id": "c_new00002",
                            "decision": "accept_as_context",
                            "reasoning": "scripted",
                        },
                    ],
                    "directive_ops": [dict(op, contribution_id="c_new00001") for op in ops],
                    "new_context": None,
                }
            )
        if name == sm.CLASSIFY_DIRECTIVE_RELATION_TOOL["name"]:
            return _response(
                {"relation": "contradicts", "parent_id": "c_parent", "exempted_case_span": text}
            )
        if name == sm.CLASSIFY_INHERITED_RELATION_TOOL["name"]:
            if unrelated:
                return _response({"kind": "unrelated", "inherited_id": "c_parent"})
            return _response(
                {"kind": "exception", "inherited_id": "c_parent", "instead_span": text}
            )
        return _response({})

    client = MagicMock()
    client.messages.create.side_effect = create
    scope = Scope(id="s_kid", name="kid", stratum_id="L2")
    who = ContributorRef(scope_id="s_kid", skill="lead", session_id="s1", ts=TS)

    def contribution(cid: str, content: str, classification: str) -> Contribution:
        return Contribution(
            id=cid, scope_id="s_kid", content=content, proposed_classification=classification,
            subject=None, supersedes=None, contributor=who, created_at=TS,
        )  # fmt: skip

    summary = ScopeSummary(scope_id="s_kid", directives=[own], context="", updated_at=TS)
    manager = sm.ScopeManager(client=client)
    first = contribution("c_new00001", text, "directive")
    common = dict(
        scope=scope,
        stratum=STRATUM,
        current_summary=summary,
        recent_contributions=[],
        ancestor_directives=[("g_par", [parent])],
    )  # noqa: C408
    if path == "single":
        j = manager.judge(new_contribution=first, **common)
        verdict, note = j.decision, j.record_notes
    else:
        second = contribution("c_new00002", OTHER_TEXT, "context")
        j = manager.judge_batch(new_contributions=[first, second], **common)
        verdict, note = j.verdicts[0].decision, j.record_notes_for("c_new00001")
    left = [d.content for d in (j.new_summary.directives if j.new_summary else [])]
    return verdict, note, left


UNKNOWN_REF = [{"op": "publish", "content": "{text}", "supersedes": UNKNOWN}]
STRAY_REMOVAL = [
    {"op": "supersede", "id": UNKNOWN},
    {"op": "publish", "content": "{text}", "supersedes": UNKNOWN},
]


def _ops(template: list[dict], text: str) -> list[dict]:
    return [
        {k: (v.format(text=text) if k == "content" else v) for k, v in op.items()}
        for op in template
    ]


HOLD_TEXT = (
    "As the branches directive already says, fines are waived for under-12 patrons, so our desk "
    "script now skips the fine prompt for them."
)
CASES = [(DECLINED, RULE), (HOLD_TEXT, HELD_RULE)]


@pytest.mark.parametrize("path", ["single", "batch"])
@pytest.mark.parametrize("template", [UNKNOWN_REF, STRAY_REMOVAL], ids=["D", "E7"])
@pytest.mark.parametrize(("text", "rule"), CASES, ids=["declined", "held"])
def test_the_reference_note_stays_true_when_the_inherited_checks_refuse_the_directive(
    path, template, text, rule
):
    verdict, note, left = _judge(text, rule, _ops(template, text), "accept_as_directive", path)
    assert verdict != "accept_as_directive"
    assert text not in left  # nothing was stored
    assert "the new directive was stored" not in note
    assert "was kept" not in note
    assert REFERENCE_NOTE in note


@pytest.mark.parametrize("path", ["single", "batch"])
@pytest.mark.parametrize(("text", "rule"), CASES, ids=["declined", "held"])
def test_the_removal_note_stays_true_when_the_contribution_ends_up_declined_or_held(
    path, text, rule
):
    ops = [
        {"op": "supersede", "id": "c_own0001"},
        {"op": "publish", "content": text, "supersedes": "c_own0001"},
    ]
    verdict, note, left = _judge(text, rule, ops, "accept_as_context", path)
    assert verdict != "accept_as_directive"
    assert "was kept" not in note and "the new directive was stored" not in note
    assert text not in left


@pytest.mark.usefixtures("set_aside_off")
@pytest.mark.parametrize("path", ["single", "batch"])
def test_a_removal_the_context_verdict_did_not_apply_says_so_and_nothing_else(path):
    text = "Releases are tagged by their author."
    ops = [
        {"op": "supersede", "id": "c_own0001"},
        {"op": "publish", "content": text, "supersedes": "c_own0001"},
    ]
    verdict, note, left = _judge(
        text, "Backups run nightly.", ops, "accept_as_context", path, unrelated=True
    )
    assert verdict == "accept_as_context"
    assert REMOVAL_NOTE in note
    assert "was kept" not in note
    assert left == ["Keep notes tidy."]  # the old directive stays


def test_the_notes_open_with_engine_so_that_later_judge_inputs_filter_them():
    for note in (REFERENCE_NOTE, REMOVAL_NOTE):
        assert note.startswith("[Engine: ")
