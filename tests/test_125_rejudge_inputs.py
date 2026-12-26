"""The single judgments a batch hands off to see what any single judgment sees: the scope's
directives, inherited and operator rules, and the context as the earlier member left it."""

from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata.app import _judge_and_record, _judge_batch_and_record
from strata.operator import operator_publish
from strata.record_store import ContributorRef
from strata.scope_manager import ScopeManager
from strata.summary_store import Directive, ScopeSummary
from tests.test_scope_manager import _fake_response
from tests.v121_126_support import World

pytestmark = pytest.mark.usefixtures("relation_stub")

SCOPE = "g_web"
PARENT_RULE = "Every service exposes a health endpoint."
OWN_RULE = "Web releases go out on weekdays."
OPERATOR_RULE = "Customer data never leaves the region."
CONTEXT_LINE = "The staging pool is capped at 20 connections."
NOTES = ["The staging pool is capped at 40 connections.", "The staging pool now allows 60."]


def _seeded(root: Path) -> tuple[World, list[str]]:
    root.mkdir()
    w = World(root)
    for scope, rule, context in (("g_org", PARENT_RULE, ""), (SCOPE, OWN_RULE, CONTEXT_LINE)):
        directive = Directive(
            id=f"c_seed_{scope}",
            content=rule,
            subject="seed",
            source_scope_id=scope,
            source_skill="engineer",
            created_at="2026-06-01T09:00:00+00:00",
        )
        w.summaries.write(
            scope,
            ScopeSummary(
                scope_id=scope,
                directives=[directive],
                context=context,
                updated_at="2026-06-01T09:00:00+00:00",
            ),
        )
    operator_publish(
        "g_org",
        OPERATOR_RULE,
        "region",
        record_store=w.store,
        summaries_dir=str(w.summaries.summaries_dir),
    )
    members = [
        w.store.append_contribution(
            scope_id=SCOPE,
            content=note,
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=ContributorRef(
                scope_id=SCOPE, skill=None, session_id=f"s{n}", ts="2026-12-22T00:00:00Z"
            ),
        ).id
        for n, note in enumerate(NOTES)
    ]
    return w, members


def _norm(request: dict) -> str:
    text = request["messages"][0]["content"]
    text = text if isinstance(text, str) else "".join(b.get("text", "") for b in text)
    seen: dict[str, str] = {}
    for found in re.findall(r"\b(?:c|l|op|chg)_[0-9a-f]{16}\b", text):
        seen.setdefault(found, f"ID{len(seen)}")
    for found, name in seen.items():
        text = text.replace(found, name)
    return re.sub(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d[\d.+:Z-]*", "TS", text)


def _ask(w: World, members: list[str], plan: list, *, batch: bool) -> list[dict]:
    """Run the batch pass, or *members* one by one; the n-th judge call gets ``plan[n]``."""
    calls: list[dict] = []
    other: list[dict] = []  # relation calls: not the judgment whose input is compared

    def respond(**kwargs: object) -> MagicMock:
        tool = kwargs["tools"][0]["name"]
        if not tool.startswith("submit"):
            other.append(kwargs)
            return _fake_response({"rules": [], "relation": "unrelated", "kind": "unrelated"})
        calls.append(kwargs)
        content = kwargs["messages"][0]["content"]
        text = content if isinstance(content, str) else "".join(b.get("text", "") for b in content)
        line = re.search(r"\[(l_[0-9a-f]+)\] The staging pool", text)
        return _fake_response(plan[min(len(calls), len(plan)) - 1](line and line[1], members))

    client = MagicMock()
    client.messages.create.side_effect = respond
    common = {
        "scope": w.fleet.get_scope(SCOPE),
        "stratum": next(s for s in w.fleet.strata if s.id == w.fleet.get_scope(SCOPE).stratum_id),
        "fleet": w.fleet,
        "record_store": w.store,
        "summary_store": w.summaries,
        "scope_manager": ScopeManager(client=client),
        "summary_max_words": 500,
    }
    if batch:
        _judge_batch_and_record(
            contributions=[w.store.get_contribution(m) for m in members], **common
        )
    else:
        for member in members:
            _judge_and_record(contribution=w.store.get_contribution(member), **common)
    return calls


def _replace(line: str, n: int, members: list[str]) -> dict:
    return {"op": "replace", "line_id": line, "text": NOTES[n], "rests_on": [members[n]]}


def _single(n: int):  # noqa: ANN202
    return lambda line, m: {
        "decision": "accept_as_context",
        "reasoning": "Alone.",
        "directive_ops": [],
        "context_ops": [_replace(line, n, m)],
    }


def _batch(*, owned: bool):  # noqa: ANN202
    def answer(line: str, m: list[str]) -> dict:
        first = _replace(line, 0, m)
        if not owned:
            first.pop("rests_on")
        return {
            "verdicts": [
                {"contribution_id": c, "decision": "accept_as_context", "reasoning": "In batch."}
                for c in m
            ],
            "directive_ops": [],
            "context_ops": [first, _replace(line, 1, m)],
        }

    return answer


def _mask_duplicate_of(text: str) -> str:
    """The random contribution ids in the ``duplicate_of`` enum only; their number still counts."""
    return re.sub(
        r'("duplicate_of": \{[^{}]*?"enum": \[)([^\]]*)',
        lambda m: m[1] + re.sub(r"c_[0-9a-f]{16}", "c_ID", m[2]),
        text,
    )


def _diff(a: dict, b: dict) -> str:
    """The user messages' differences; system and tools must match but for the random ids."""
    for key in ("system", "tools"):
        left, right = (re.sub(r"op_[0-9a-f]{16}", "op_ID", json.dumps(x[key])) for x in (a, b))
        left, right = (_mask_duplicate_of(x) for x in (left, right))
        assert left == right, key
    return "\n".join(difflib.unified_diff(_norm(a).split("\n"), _norm(b).split("\n"), n=0))


def _has_everything(request: dict) -> None:
    text = _norm(request)
    for needed in (PARENT_RULE, OWN_RULE, OPERATOR_RULE, "The staging pool is capped at"):
        assert needed in text, needed


def test_the_fallback_singles_are_the_normal_single_judgments(tmp_path: Path) -> None:
    one, members = _seeded(tmp_path / "batch")
    fallback = _ask(one, members, [_batch(owned=False), _single(0), _single(1)], batch=True)[1:]
    two, same = _seeded(tmp_path / "alone")
    normal = _ask(two, same, [_single(0), _single(1)], batch=False)
    assert len(fallback) == len(normal) == 2
    for request, plain in zip(fallback, normal, strict=True):
        _has_everything(request)
        assert _diff(plain, request) == ""


def test_the_owned_conflict_rejudge_differs_only_by_what_is_not_written_yet(tmp_path: Path) -> None:
    one, members = _seeded(tmp_path / "batch")
    rejudge = _ask(one, members, [_batch(owned=True), _single(1)], batch=True)[1]
    _has_everything(rejudge)
    assert NOTES[0] in _norm(rejudge)  # the earlier member's change
    two, same = _seeded(tmp_path / "alone")
    normal = _ask(two, same, [_single(0), _single(1)], batch=False)[1]
    changed = [
        line
        for line in _diff(normal, rejudge).split("\n")
        if line.startswith(("+", "-")) and not line.startswith(("---", "+++"))
    ]
    # the only differences: the re-judge runs before the batch is written, so the summary still
    # carries the old version number and the earlier member is not yet shown as judged
    assert [c for c in changed if "version:" in c] == ["-version: 2", "+version: 1"]
    rest = [c for c in changed if "version:" not in c]
    assert len(rest) == 2 and "state=judged" in rest[0] and "state=pending" in rest[1]
    assert all(NOTES[0] in c for c in rest)
