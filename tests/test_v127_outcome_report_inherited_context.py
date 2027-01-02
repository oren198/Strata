"""An outcome report (``acted_on``) on an item the scope does not own is stored as the report only.

A rule change is proposed separately, without ``acted_on``. Reports on the scope's own items, and
ordinary contributions, behave and send exactly what they did before.

Every test runs the real ScopeManager against a fake client that records each request.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from strata import review
from strata import scope_manager as scope_manager_module
from strata.app import _judge_batch_and_record, run_contribution
from strata.fleet_config import FleetConfig
from strata.migrator import run_migrations
from strata.operator import operator_publish
from strata.record_store import ContributorRef, RecordStore
from strata.scope_manager import ScopeManager
from strata.summary_store import SummaryStore

pytestmark = pytest.mark.usefixtures("relation_stub")

PARENT, CHILD, OTHER = "g_parent", "g_child", "g_other"
RULE = "Every support ticket gets a first response within 24 hours."
OWN_RULE = "Escalations go to the duty lead."
REPORT = "First-response time is counted as 24 working hours (three business days)."
REPORT_LINE = "Followed the 24-hour rule: zero breaches this month."
NOTE = "Stored as the outcome report only"
SEPARATELY = "without acted_on"


#: The judge's own tools; every other call (the relation question) is left to ``relation_stub``.
_JUDGE_TOOLS = ("submit_judgment", "submit_batch_judgment")


class _Client:
    """A fake judge client: judge answers come off ``answers``; every request is kept."""

    api_key = "fake"

    def __init__(self) -> None:
        self.answers: list[dict] = []
        self.requests: list[dict] = []
        self.messages = self

    def create(self, **kwargs: Any) -> NS:
        self.requests.append(copy.deepcopy(kwargs))
        name = kwargs["tools"][0]["name"]
        if name not in _JUDGE_TOOLS or not self.answers:
            raise RuntimeError("no scripted answer for this call")
        answer = self.answers.pop(0)
        block = NS(type="tool_use", name=name, id=f"tu{len(self.requests)}", input=dict(answer))
        usage = NS(
            input_tokens=1,
            output_tokens=1,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        )
        return NS(content=[block], stop_reason="tool_use", usage=usage)


class _World:
    def __init__(self, tmp_path: Path, *, automation: str | None = None) -> None:
        tmp_path.mkdir(parents=True, exist_ok=True)
        fleet: dict = {"automation": automation} if automation else {}
        self.fleet = FleetConfig.model_validate(
            {
                **fleet,
                "strata": [
                    {"id": "L0", "name": "exec", "ordinal": 0},
                    {"id": "L1", "name": "team", "ordinal": 1},
                ],
                "scopes": [
                    {"id": PARENT, "name": "Parent", "stratum_id": "L0"},
                    {"id": CHILD, "name": "Child", "stratum_id": "L1"},
                    {"id": OTHER, "name": "Other", "stratum_id": "L1"},
                ],
                "edges": [{"from": CHILD, "to": PARENT}],
            }
        )
        db = str(tmp_path / "strata.db")
        run_migrations(db)
        self.store = RecordStore(db)
        self.summaries_dir = str(tmp_path / "summaries")
        self.summaries = SummaryStore(self.summaries_dir)
        self.client = _Client()
        self.manager = ScopeManager(client=self.client)

    def contributor(self, scope_id: str) -> ContributorRef:
        return ContributorRef(
            scope_id=scope_id, skill="engineer", session_id="s_1", ts="2026-12-28T09:00:00Z"
        )

    def send(
        self,
        scope_id: str,
        content: str,
        answers: list[dict],
        *,
        kind: str = "context",
        acted_on: str | None = None,
    ) -> tuple[Any, list[dict]]:
        self.client.answers = list(answers)
        start = len(self.client.requests)
        scope = self.fleet.get_scope(scope_id)
        outcome = run_contribution(
            scope=scope,
            stratum=next(s for s in self.fleet.strata if s.id == scope.stratum_id),
            content=content,
            proposed_classification=kind,  # type: ignore[arg-type]
            subject=None,
            supersedes=None,
            contributor=self.contributor(scope_id),
            fleet=self.fleet,
            record_store=self.store,
            summary_store=self.summaries,
            scope_manager=self.manager,
            summary_max_words=500,
            acted_on=acted_on,
        )
        return outcome, self.client.requests[start:]

    def directives(self, scope_id: str) -> list[str]:
        summary = self.summaries.read(scope_id)
        return [d.content for d in summary.directives] if summary is not None else []

    def context(self, scope_id: str) -> str:
        summary = self.summaries.read(scope_id)
        return summary.context if summary is not None else ""

    def notes(self, contribution_id: str) -> str:
        return self.store.get_record_entry(contribution_id).judgment.notes or ""

    def decision(self, contribution_id: str) -> str:
        return self.store.get_record_entry(contribution_id).judgment.decision


def _answer(decision: str, *, ops: list[dict] | None = None, add: str | None = None) -> dict:
    return {
        "decision": decision,
        "reasoning": "Observed: zero breaches this month.",
        "directive_ops": ops or [],
        "context_ops": [{"op": "add", "text": add, "rests_on": []}] if add else [],
    }


def _twice(answer: dict) -> list[dict]:
    """The answer, and the same answer again for a re-ask (an operator rule's echo question)."""
    return [answer, copy.deepcopy(answer)]


def _rule(w: _World, scope_id: str = PARENT, content: str = RULE) -> str:
    outcome, _ = w.send(
        scope_id,
        content,
        [
            {
                "decision": "accept_as_directive",
                "reasoning": "A rule.",
                "directive_ops": [{"op": "append"}],
                "context_ops": [],
            }
        ],
        kind="directive",
    )
    assert outcome.decision == "accept_as_directive"
    return outcome.contribution_id


def _operator_rule(w: _World, scope_id: str = PARENT) -> str:
    item = operator_publish(
        scope_id,
        RULE,
        "first-response",
        record_store=w.store,
        summaries_dir=w.summaries_dir,
        fleet=w.fleet,
    )
    return item.id


def _without_the_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    """The engine as it was before this change: no step after the judge call."""
    monkeypatch.setattr(
        scope_manager_module,
        "_outcome_report_on_inherited_rule",
        lambda judgment, **_kwargs: judgment,
        raising=False,
    )


# --- 1 and 2: a report on an inherited rule is stored as the report only -----------------------

_INHERITED = {"ancestor rule": _rule, "operator rule": _operator_rule}


@pytest.mark.parametrize("target", list(_INHERITED))
def test_an_outcome_report_on_an_inherited_rule_filed_as_a_directive_is_stored_as_context(
    tmp_path: Path, target: str
) -> None:
    w = _World(tmp_path)
    rule = _INHERITED[target](w)

    outcome, _ = w.send(
        CHILD,
        REPORT,
        _twice(_answer("held", ops=[{"op": "append"}])),
        kind="directive",
        acted_on=rule,
    )

    assert outcome.decision == "accept_as_context"
    assert w.decision(outcome.contribution_id) == "accept_as_context"
    assert w.directives(CHILD) == []
    assert NOTE in outcome.reasoning and SEPARATELY in outcome.reasoning
    assert "append" in outcome.reasoning
    assert w.notes(outcome.contribution_id).startswith(
        "[accept_as_context; no ops; outcome: held] "
    )
    assert NOTE in w.notes(outcome.contribution_id)


@pytest.mark.parametrize("target", list(_INHERITED))
@pytest.mark.parametrize("outcome_word", ["held", "failed"])
def test_the_report_keeps_its_context_line_and_is_stored_as_the_report_only(
    tmp_path: Path, target: str, outcome_word: str
) -> None:
    w = _World(tmp_path)
    rule = _INHERITED[target](w)

    outcome, _ = w.send(
        CHILD,
        REPORT_LINE,
        _twice(_answer(outcome_word, ops=[{"op": "append"}], add=REPORT_LINE)),
        acted_on=rule,
    )

    assert outcome.decision == "accept_as_context"
    assert w.directives(CHILD) == []
    assert REPORT_LINE in w.context(CHILD)
    assert NOTE in outcome.reasoning


@pytest.mark.parametrize("target", list(_INHERITED))
@pytest.mark.parametrize("removal", ["retire", "supersede"])
def test_a_report_on_an_inherited_rule_leaves_the_scopes_own_rules_as_they_were(
    tmp_path: Path, target: str, removal: str
) -> None:
    w = _World(tmp_path)
    rule = _INHERITED[target](w)
    own = _rule(w, CHILD, OWN_RULE)
    assert w.directives(CHILD) == [OWN_RULE]
    ops = [{"op": removal, "id": own}]
    if removal == "supersede":
        ops.append({"op": "append"})

    outcome, _ = w.send(
        CHILD, REPORT, _twice(_answer("held", ops=ops)), kind="directive", acted_on=rule
    )

    assert outcome.decision == "accept_as_context"
    assert w.directives(CHILD) == [OWN_RULE]
    assert w.store.list_retirement_candidates(scope_id=CHILD) == []
    assert NOTE in outcome.reasoning and removal in outcome.reasoning


@pytest.mark.parametrize("target", list(_INHERITED))
def test_a_report_with_no_directive_op_gets_no_note(tmp_path: Path, target: str) -> None:
    w = _World(tmp_path)
    rule = _INHERITED[target](w)

    outcome, _ = w.send(CHILD, REPORT_LINE, [_answer("held", add=REPORT_LINE)], acted_on=rule)

    assert outcome.decision == "accept_as_context"
    assert NOTE not in outcome.reasoning
    assert outcome.reasoning == "Observed: zero breaches this month."


# --- 3: a report on the scope's own item behaves as before ------------------------------------


def _own_item_runs(w: _World) -> list[dict]:
    rule = _rule(w, CHILD, OWN_RULE)
    line, _ = w.send(
        CHILD,
        "The queue is triaged at 09:00.",
        [_answer("accept_as_context", add="The queue is triaged at 09:00.")],
    )
    seen = []
    for content, kind, acted_on, answer in (
        (REPORT, "directive", rule, _answer("held", ops=[{"op": "append"}])),
        (
            "Triage at 09:00 held all week.",
            "directive",
            line.contribution_id,
            _answer("held", ops=[{"op": "append"}]),
        ),
        (REPORT_LINE, "context", rule, _answer("failed", add=REPORT_LINE)),
        (
            "Triage moved to 10:00 today.",
            "context",
            line.contribution_id,
            {
                "decision": "failed_superseded",
                "reasoning": "Observed: triage ran at 10:00.",
                "directive_ops": [],
                "new_context": "Triage is at 10:00.",
            },
        ),
    ):
        outcome, _ = w.send(CHILD, content, [answer], kind=kind, acted_on=acted_on)
        seen.append(
            {
                "decision": outcome.decision,
                "reasoning": outcome.reasoning,
                "summary_updated": outcome.summary_updated,
                "notes": w.notes(outcome.contribution_id),
                "directives": w.directives(CHILD),
                "context": w.context(CHILD),
            }
        )
    return seen


def test_a_report_on_the_scopes_own_item_is_judged_and_stored_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = _own_item_runs(_World(tmp_path / "now"))
    _without_the_fix(monkeypatch)
    before = _own_item_runs(_World(tmp_path / "before"))

    assert _normalised(now) == _normalised(before)
    # As before: the own-item report filed as a directive is admitted as a directive.
    assert now[0]["decision"] == "accept_as_directive"
    assert now[0]["directives"] == [OWN_RULE, REPORT]
    assert now[1]["decision"] == "accept_as_directive"
    assert not any(NOTE in run["reasoning"] for run in now)


# --- 4: the judge is sent the same requests ---------------------------------------------------

_RUN_NOISE = (
    (r"\b(c|l|op|ce|chg)_[0-9a-f]{16}", r"\1_<id>"),
    (r"\d{4}-\d\d-\d\d[T ][\d:.+Z-]+", "<ts>"),
)


def _normalised(requests: list[dict]) -> list[str]:
    out = []
    for request in requests:
        text = repr(request)
        for pattern, repl in _RUN_NOISE:
            text = re.sub(pattern, repl, text)
        out.append(text)
    return out


def _report_requests(w: _World, case: str) -> list[str]:
    """The requests of one note and of the note after it, for each case."""
    if case == "ordinary":
        _rule(w)
        _, sent = w.send(CHILD, REPORT_LINE, [_answer("accept_as_context", add=REPORT_LINE)])
    else:
        target = {
            "inherited": lambda: _rule(w),
            "operator": lambda: _operator_rule(w),
            "own": lambda: _rule(w, CHILD, OWN_RULE),
        }[case]()
        _, sent = w.send(CHILD, REPORT_LINE, [_answer("held", add=REPORT_LINE)], acted_on=target)
    _, after = w.send(CHILD, "A later note.", [_answer("accept_as_context", add="A later note.")])
    return _normalised(sent + after)


@pytest.mark.parametrize("case", ["inherited", "operator", "own", "ordinary"])
def test_the_judge_is_sent_the_same_requests_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    now = _report_requests(_World(tmp_path / "now"), case)
    _without_the_fix(monkeypatch)
    before = _report_requests(_World(tmp_path / "before"), case)

    assert now == before
    assert now


@pytest.mark.parametrize("target", list(_INHERITED))
def test_the_report_only_storage_changes_none_of_the_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    def sent(w: _World) -> list[str]:
        rule = _INHERITED[target](w)
        _, requests = w.send(
            CHILD, REPORT, _twice(_answer("held", ops=[{"op": "append"}])), kind="directive",
            acted_on=rule,
        )  # fmt: skip
        return _normalised(requests)

    now = sent(_World(tmp_path / "now"))
    _without_the_fix(monkeypatch)
    before = sent(_World(tmp_path / "before"))

    assert now == before and now


# --- 5: the drain path judges a report alone, through the same step ---------------------------


@pytest.mark.parametrize("target", list(_INHERITED))
def test_a_report_drained_beside_an_ordinary_note_is_stored_as_context(
    tmp_path: Path, target: str
) -> None:
    w = _World(tmp_path)
    rule = _INHERITED[target](w)
    is_operator = rule.startswith("op_")
    members = [
        w.store.append_contribution(
            scope_id=CHILD,
            content="The queue is triaged at 09:00.",
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=w.contributor(CHILD),
        ),
        w.store.append_contribution(
            scope_id=CHILD,
            content=REPORT,
            proposed_classification="directive",
            subject=None,
            supersedes=None,
            contributor=w.contributor(CHILD),
            acted_on=None if is_operator else rule,
            acted_on_operator_item=rule if is_operator else None,
        ),
    ]
    w.client.answers = [
        _answer("accept_as_context", add="The queue is triaged at 09:00."),
        *_twice(_answer("held", ops=[{"op": "append"}])),
    ]
    scope = w.fleet.get_scope(CHILD)
    results = _judge_batch_and_record(
        contributions=members,
        scope=scope,
        stratum=next(s for s in w.fleet.strata if s.id == scope.stratum_id),
        fleet=w.fleet,
        record_store=w.store,
        summary_store=w.summaries,
        scope_manager=w.manager,
        summary_max_words=500,
    )

    report = results[1]
    assert report.decision == "accept_as_context"
    assert NOTE in report.reasoning
    assert w.decision(members[1].id) == "accept_as_context"
    assert w.directives(CHILD) == []
    assert "The queue is triaged at 09:00." in w.context(CHILD)
    # judged alone, on the single path, with the outcome-report block; never in a batch call
    tools = [r["tools"][0]["name"] for r in w.client.requests]
    assert "submit_batch_judgment" not in tools
    assert [r for r in w.client.requests if "OUTCOME REPORT" in repr(r)]


# --- any target that is not the scope's own item: context, another scope's id ----------------


def _line(w: _World, scope_id: str, text: str = "Tickets are triaged at 09:00.") -> str:
    outcome, _ = w.send(scope_id, text, [_answer("accept_as_context", add=text)])
    assert outcome.decision == "accept_as_context"
    return outcome.contribution_id


def _report_with_append(w: _World, target: str) -> Any:
    outcome, _ = w.send(
        CHILD, REPORT, _twice(_answer("held", ops=[{"op": "append"}])), kind="directive",
        acted_on=target,
    )  # fmt: skip
    return outcome


def test_a_report_on_an_ancestors_context_item_is_stored_as_the_report_only(tmp_path: Path) -> None:
    w = _World(tmp_path)
    outcome = _report_with_append(w, _line(w, PARENT))

    assert outcome.decision == "accept_as_context"
    assert w.decision(outcome.contribution_id) == "accept_as_context"
    assert w.directives(CHILD) == []
    assert NOTE in outcome.reasoning and SEPARATELY in outcome.reasoning


@pytest.mark.parametrize("target", ["context", "directive"])
def test_a_report_held_for_review_and_approved_is_stored_as_the_report_only(
    tmp_path: Path, target: str
) -> None:
    w = _World(tmp_path, automation="manual")
    item = _line(w, PARENT) if target == "context" else _rule(w)
    if target == "directive":  # the parent's own rule is held in manual mode: enact it first
        for held in review.list_held(record_store=w.store, scope_id=PARENT).items:
            review.approve(
                held.id, operator="op", fleet=w.fleet, record_store=w.store,
                summary_store=w.summaries,
            )  # fmt: skip
    outcome = _report_with_append(w, item)
    for held in review.list_held(record_store=w.store, scope_id=CHILD).items:
        review.approve(
            held.id, operator="op", fleet=w.fleet, record_store=w.store,
            summary_store=w.summaries,
        )  # fmt: skip

    assert w.directives(CHILD) == []
    assert w.decision(outcome.contribution_id) == "accept_as_context"
    assert NOTE in outcome.reasoning


@pytest.mark.parametrize("kind", ["context", "directive"])
def test_a_report_naming_another_scopes_item_is_stored_as_the_report_only(
    tmp_path: Path, kind: str
) -> None:
    w = _World(tmp_path)
    item = _line(w, OTHER) if kind == "context" else _rule(w, OTHER, OWN_RULE)
    outcome = _report_with_append(w, item)

    assert outcome.decision == "accept_as_context"
    assert w.directives(CHILD) == []
    assert NOTE in outcome.reasoning
