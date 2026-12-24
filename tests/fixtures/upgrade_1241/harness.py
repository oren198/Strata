"""What the 1.24.1 generator and the upgrade tests share: a scripted judge and the readings.

This module is imported by TWO engines: ``generate.py`` runs it inside a venv that holds
``strata-mem==1.24.1``, and ``tests/test_upgrade_from_1241.py`` runs it against the version in this
repo. :func:`readings` uses only what both have and names every field it takes, so "the upgrade left
this unchanged" is one comparison of two dicts made by the same code. No network, no live judge.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from strata.fleet_config import FleetConfig
from strata.record_store import ContributorRef, RecordStore, standing_evidence
from strata.scope_manager import ScopeManager
from strata.summary_store import SummaryStore

MAX_WORDS = 500
#: Two sessions read every pending list: the second read must not change what the first one saw.
READER = "s-reader"


def verdict(
    decision: str,
    *ops: dict[str, Any],
    context: str | None = None,
    reasoning: str = "Scripted verdict.",
    **extra: Any,  # noqa: ANN401
) -> dict[str, Any]:
    """A ``submit_judgment`` answer."""
    return {
        "decision": decision,
        "reasoning": reasoning,
        "directive_ops": list(ops),
        "new_context": context,
        **extra,
    }


APPEND = {"op": "append"}
Answer = dict[str, Any] | Exception | Callable[[str], dict[str, Any]]

#: The re-asks about another rule: a new text here never touches one.
_UNRELATED: dict[str, dict[str, Any]] = {
    "classify_directive_relation": {"relation": "unrelated"},
    "classify_inherited_relation": {"kind": "unrelated"},
    "classify_own_directive_relation": {"kind": "unrelated"},
}


class ScriptedJudge:
    """An Anthropic-shaped client. ``script`` answers the verdict calls in order; every re-ask tool
    has one fixed answer; an unscripted call is an error, never a guess."""

    def __init__(self) -> None:
        self.script: list[Answer] = []
        self.calls: list[str] = []
        self.api_key = "none"  # the engine only checks that one is set
        self.messages = SimpleNamespace(create=self._create)

    def say(self, *answers: Answer) -> None:
        assert not self.script, f"unused answers: {self.script}"
        self.script = list(answers)

    def _create(self, **kwargs: Any) -> SimpleNamespace:  # noqa: ANN401
        name = (kwargs.get("tool_choice") or {}).get("name") or kwargs["tools"][0]["name"]
        self.calls.append(name)
        if name in _UNRELATED:
            # 1.24.1 asks for one rule id and its relation; 1.25 for a list of the rules touched
            answer: Any = {"rules": []}
            if "rules" not in kwargs["tools"][0]["input_schema"]["properties"]:
                near = re.findall(r"\b(?:c|op)_[0-9a-f]{16}\b", str(kwargs["messages"]))
                answer = {**_UNRELATED[name], "reasoning": "Unrelated."}
                answer["parent_id" if "relation" in answer else "inherited_id"] = near[0]
        else:
            if not self.script:
                raise AssertionError(f"the judge was asked {name} with nothing scripted")
            answer = self.script.pop(0)
            if callable(answer):  # an answer that needs what the judge was shown
                answer = answer(str(kwargs["messages"]))
        if isinstance(answer, Exception):
            raise answer
        block = SimpleNamespace(type="tool_use", id="toolu_fake", name=name, input=answer)
        return SimpleNamespace(
            content=[block],
            stop_reason="tool_use",
            usage=SimpleNamespace(input_tokens=100, output_tokens=20),
        )


@dataclass
class Store:
    """An open store: the four things every engine call takes."""

    root: Path
    fleet: FleetConfig
    rs: RecordStore
    summaries: SummaryStore
    judge: ScriptedJudge = field(default_factory=ScriptedJudge)
    config_path: Path | None = None

    def __post_init__(self) -> None:
        self.manager = ScopeManager(client=self.judge)
        self.manager.config_path = self.config_path

    @property
    def summaries_dir(self) -> str:
        return str(self.root / "summaries")

    @property
    def kw(self) -> dict[str, Any]:
        """``fleet``, ``record_store``, ``summary_store``: what every act takes."""
        return {"fleet": self.fleet, "record_store": self.rs, "summary_store": self.summaries}

    def contribute(
        self,
        scope_id: str,
        content: str,
        *answers: Answer,
        kind: str = "context",
        session: str | None = None,
        by: str | None = None,
        max_words: int = MAX_WORDS,
        **extra: Any,  # noqa: ANN401
    ) -> str:
        """One contribution through ``run_contribution``; returns its id. *by* is the
        contributor's own scope (default: the scope it contributes to)."""
        from strata.app import run_contribution  # noqa: PLC0415

        scope = self.fleet.get_scope(scope_id)
        assert scope is not None
        self.judge.say(*answers)
        extra.setdefault("subject", None)
        extra.setdefault("supersedes", None)
        outcome = run_contribution(
            scope=scope,
            stratum=next(s for s in self.fleet.strata if s.id == scope.stratum_id),
            content=content,
            proposed_classification=kind,  # type: ignore[arg-type]
            contributor=session_of(by or scope_id, session),
            scope_manager=self.manager,
            summary_max_words=max_words,
            **self.kw,
            **extra,
        )
        assert not self.judge.script, f"unused answers: {self.judge.script}"
        return outcome.contribution_id

    def directives(self, scope_id: str) -> dict[str, Any]:
        summary = self.summaries.read(scope_id)
        return {d.id: d for d in summary.directives} if summary is not None else {}

    def context(self, scope_id: str) -> str:
        summary = self.summaries.read(scope_id)
        return summary.context if summary is not None else ""


def session_of(scope_id: str, session: str | None = None) -> ContributorRef:
    return ContributorRef(
        scope_id=scope_id,
        skill=None,
        session_id=session or f"s-{scope_id}",
        ts="2026-11-02T09:00:00+00:00",
    )


def _fields(row: Any, *names: str) -> dict[str, Any]:  # noqa: ANN401
    return {name: getattr(row, name) for name in names}


def readings(store: Store, *, now: datetime) -> dict[str, Any]:
    """What the engine says this store holds, scope by scope: rules, context, publications, the
    operator's layer, the record, outcomes, and what waits. It writes nothing
    (``record_shown=False``) and *now* is fixed, so the date of the run changes nothing."""
    from strata.pending import build_pending  # noqa: PLC0415
    from strata.review import list_held  # noqa: PLC0415

    rs = store.rs
    out: dict[str, Any] = {}
    targets: set[str] = set()
    for scope in store.fleet.scopes:
        sid = scope.id
        summary = store.summaries.read(sid)
        contributions = rs.list_contributions(scope_id=sid)
        targets |= {c.acted_on for c in contributions if c.acted_on}
        held = list_held(record_store=rs, scope_id=sid, now=now)
        pending = build_pending(
            rs, sid, session_id=READER, config_path=None, now=now, record_shown=False
        )
        out[sid] = {
            "version": summary.version if summary else None,
            "directives": [_directive(d) for d in summary.directives]
            if summary
            else [],
            "context": summary.context if summary else None,
            "perspective": _perspective(store, sid),
            "contributions": [
                {
                    **_fields(
                        c, "id", "content", "proposed_classification", "subject", "supersedes",
                        "created_at", "acted_on", "acted_on_operator_item", "raised_from",
                    ),
                    "by": c.contributor.scope_id,
                    "session": c.contributor.session_id,
                    "decision": j.decision if (j := rs.get_judgment(c.id)) else None,
                    "notes": j.notes if j else None,
                }
                for c in contributions
            ],
            "publication_acts": [
                _fields(a, "id", "act", "kind", "content", "subject", "anchors", "created_at")
                for a in rs.list_publication_acts(scope_id=sid)
            ],
            "retirements": [
                _fields(
                    r, "id", "directive_id", "retired_by", "reason", "kind", "notice", "cause",
                    "end_condition", "evidence_contribution_id", "actor_session_id", "created_at",
                )
                for r in rs.list_retirements(scope_id=sid)
            ],
            "held": [
                _fields(i, "id", "kind", "scope_id", "held_at", "requester")
                for i in held.items
            ],
            "pending": [
                _pending_item(i)
                for i in (pending or {"items": []})["items"]
            ],
        }  # fmt: skip
    out["outcomes"] = {
        target: {
            "list": [
                {
                    "id": o.id,
                    "scope": o.scope_id,
                    "decision": j.decision if (j := rs.get_judgment(o.id)) else None,
                    "event": e.kind if (e := rs.claim_event_for(o.id)) else None,
                    "raised": r.id if (r := rs.get_raised_contribution(o.id)) else None,
                }
                for o in rs.list_outcomes(acted_on=target)
            ],
            "evidence": [
                _fields(
                    e, "contribution_id", "reporter_scope_id", "reported_at",
                    "independent_of_source", "target_replaced", "reporter_entitlement_current",
                    "replaced_kind", "correction_pending_kind",
                )
                for e in standing_evidence(rs, store.fleet, target, summary_store=store.summaries)
            ],
        }
        for target in sorted(targets)
    }  # fmt: skip
    out["operator_evidence"] = [
        _fields(e, "id", "operator_item_id", "raised_from", "content", "seen_at")
        for e in rs.list_operator_evidence()
    ]
    return out


def _perspective(store: Store, scope_id: str) -> list[dict[str, Any]]:
    """The binding and published layers a session of *scope_id* reads, as ``compose_perspective``
    builds them: which layers, in which order, with which items."""
    from strata.operator import read_operator_layer  # noqa: PLC0415
    from strata.perspective import compose_perspective  # noqa: PLC0415
    from strata.publication import read_publication  # noqa: PLC0415

    composed = compose_perspective(
        scope_id,
        fleet=store.fleet,
        summary_store=store.summaries,
        operator_reader=_reader(read_operator_layer, store.summaries_dir),
        publication_reader=_reader(read_publication, store.summaries_dir),
    )
    layers = []
    for layer in composed["layers"]:
        body = layer.get("summary") or layer.get("operator_memory") or {}
        layers.append(
            {
                "scope_id": layer["scope_id"],
                "relation": layer["relation"],
                "binding": layer["binding"],
                "directives": [(d["id"], d["content"]) for d in body.get("directives", [])],
                "published": [
                    {k: i[k] for k in ("id", "kind", "content", "subject", "anchors")}
                    for i in layer.get("publication", {}).get("items", [])
                ],
            }
        )
    return layers


def _directive(directive: Any) -> dict[str, Any]:  # noqa: ANN401
    end = directive.end_condition
    return {
        **_fields(
            directive, "id", "content", "subject", "source_scope_id", "created_at", "set_by"
        ),
        "end_condition": _fields(end, "kind", "until", "condition") if end else None,
    }  # fmt: skip


def _pending_item(item: dict[str, Any]) -> dict[str, Any]:
    """The item's own facts; the sentences the engine words around them are its to change."""
    out = {k: item[k] for k in ("id", "kind", "since")}
    if item["kind"] != "memory_health":
        out["about"] = item["about"]
    if item["kind"] in ("declined", "retire_proposal"):
        out["reason"] = item["reason"]  # stored text: the judge's words
    return out


def _reader(read: Callable[..., Any], summaries_dir: str) -> Callable[[str], Any]:
    return lambda scope_id: read(scope_id, summaries_dir=summaries_dir)
