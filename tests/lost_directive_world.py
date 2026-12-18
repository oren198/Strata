"""A scripted-judge world for the lost-directive tests (spec 10). No live judge, scratch only.

``World.single`` runs one contribution through ``run_contribution``; ``World.batch`` runs members
through ``_judge_batch_and_record``. Both return an observation: the directives left (labelled
OLD and NEW), the verdicts, the judgment notes, how many times the judge was called, and how
many removals of the old directive the write journal and the change events carry.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock

import yaml

from strata.app import _judge_batch_and_record, _scope_lock, run_contribution
from strata.fleet_config import FleetConfig
from strata.migrator import run_migrations
from strata.record_store import ContributorRef, RecordStore
from strata.scope_manager import ScopeManager
from strata.summary_store import SummaryStore

OLD_TEXT = "Releases must stay backward compatible: an upgrade must not break any working flow."
NEW_TEXT = "Releases stay backward compatible, and each upgrade is tested against the last version."
OTHER_TEXT = "Every release is tagged by the person who merged it."
REASON = "The corrected rule replaces the old one."
UNKNOWN = "c_not_a_directive_here"
_counter = iter(range(10_000))


def tool_use(payload: dict) -> MagicMock:
    block = MagicMock()
    block.type = "tool_use"
    block.id = "toolu_fake"
    block.input = payload
    response = MagicMock()
    response.content = [block]
    response.stop_reason = "tool_use"
    response.usage = None
    return response


def contributor(scope_id: str) -> ContributorRef:
    return ContributorRef(
        scope_id=scope_id, skill=None, session_id="s", ts="2026-12-12T14:22:00+00:00"
    )


class World:
    """One scope (``g_root``) with a child that reads it, a scripted judge, and the stores."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.scope_id = f"g_root_{next(_counter)}"  # the judgment queue is process-wide, by scope
        root.mkdir(parents=True, exist_ok=True)
        fleet = {
            "strata": [
                {"id": "L0", "name": "executive", "ordinal": 0},
                {"id": "L1", "name": "team", "ordinal": 1},
            ],
            "scopes": [
                {"id": self.scope_id, "name": "Root", "stratum_id": "L0"},
                {"id": f"{self.scope_id}_kid", "name": "Kid", "stratum_id": "L1"},
            ],
            "edges": [{"from": f"{self.scope_id}_kid", "to": self.scope_id}],
        }
        path = root / "fleet.yaml"
        path.write_text(yaml.dump(fleet, default_flow_style=False), encoding="utf-8")
        self.fleet = FleetConfig.load(path)
        self.db = str(root / "s.db")
        run_migrations(self.db)
        self.rs = RecordStore(self.db)
        self.summaries = SummaryStore(str(root / "summaries"))
        self.scope = self.fleet.get_scope(self.scope_id)
        self.stratum = self.fleet.strata[0]
        self.calls: list[dict] = []
        self.script: list[object] = []
        client = MagicMock()
        client.messages.create.side_effect = self._create
        self.manager = ScopeManager(client=client)
        self.old: str | None = None

    # -- the scripted judge ------------------------------------------------
    def _create(self, **kwargs: object) -> MagicMock:
        self.calls.append(kwargs)
        item = self.script[min(len(self.calls), len(self.script)) - 1]
        if isinstance(item, Exception):
            raise item
        return tool_use(item() if callable(item) else item)  # type: ignore[operator]

    def seed(self, text: str = OLD_TEXT) -> str:
        """Admit one directive and return its id."""
        before = {d.id for d in self._directives()}
        self.script = [_single("accept_as_directive", [{"op": "append"}])]
        self.calls.clear()
        run_contribution(**self._kw(text))
        new = [d.id for d in self._directives() if d.id not in before]
        assert len(new) == 1
        self.calls.clear()
        self.old = new[0]
        return new[0]

    def _directives(self):
        summary = self.summaries.read(self.scope_id)
        return summary.directives if summary is not None else []

    def _kw(self, content: str, **extra: object) -> dict:
        return dict(
            scope=self.scope,
            stratum=self.stratum,
            content=content,
            proposed_classification="directive",
            subject=None,
            supersedes=None,
            contributor=contributor(self.scope_id),
            fleet=self.fleet,
            record_store=self.rs,
            summary_store=self.summaries,
            scope_manager=self.manager,
            summary_max_words=500,
            **extra,
        )

    # -- ops, written with the old id -----------------------------------------
    def supersede(self) -> dict:
        return {"op": "supersede", "id": self.old}

    def retire(self) -> dict:
        return {"op": "retire", "id": self.old, "changed_circumstance": "the source was wrong"}

    @staticmethod
    def publish(supersedes: str | None = None, content: str = NEW_TEXT) -> dict:
        op: dict = {"op": "publish", "content": content}
        if supersedes is not None:
            op["supersedes"] = supersedes
        return op

    # -- run -------------------------------------------------------------------
    def single(
        self,
        ops: list[dict],
        decision: str = "accept_as_directive",
        replies=None,
        name_removal: bool = False,
        subject: str | None = None,
    ) -> dict:
        """``subject``: the contribution's own subject tag (default: none).
        ``name_removal=True``: the contribution names the old directive (``supersedes``), as a
        contribution that asks for its removal does (ADR 0020 D1). Default: names nothing."""
        self.script = replies if replies is not None else [_single(decision, ops)]
        self.calls.clear()
        kw = self._kw(NEW_TEXT)
        if name_removal:
            kw["supersedes"] = self.old
        if subject is not None:
            kw["subject"] = subject
        outcome = run_contribution(**kw)
        return self.observe([outcome.contribution_id], [outcome.decision])

    def batch(
        self,
        members: list[tuple[str, str]],
        ops: Callable[[list[str]], list[dict]],
        replies=None,
        name_removal: bool = False,
    ) -> dict:
        """*members* are ``(content, verdict)``; *ops* gets the member ids and returns the ops.
        ``name_removal=True``: every member names the old directive (``supersedes``)."""
        contributions = [
            self.rs.append_contribution(
                scope_id=self.scope_id,
                content=text,
                proposed_classification="directive",
                subject=None,
                supersedes=self.old if name_removal else None,
                contributor=contributor(self.scope_id),
            )
            for text, _ in members
        ]
        ids = [c.id for c in contributions]

        def answer() -> dict:
            return {
                "verdicts": [
                    {"contribution_id": cid, "decision": verdict, "reasoning": REASON}
                    for cid, (_, verdict) in zip(ids, members, strict=True)
                ],
                "directive_ops": ops(ids),
                "new_context": None,
            }

        self.script = replies if replies is not None else [answer]
        self.calls.clear()
        with _scope_lock(self.scope_id):
            results = _judge_batch_and_record(
                contributions=contributions,
                scope=self.scope,
                stratum=self.stratum,
                fleet=self.fleet,
                record_store=self.rs,
                summary_store=self.summaries,
                scope_manager=self.manager,
                summary_max_words=500,
            )
        return self.observe(ids, [r.decision for r in results])

    def observe(self, ids: list[str], decisions: list[str]) -> dict:
        labels = {OLD_TEXT: "OLD", NEW_TEXT: "NEW", OTHER_TEXT: "OTHER"}
        kept = [labels.get(d.content, d.content) for d in self._directives()]
        notes = [self.rs.get_judgment(cid).notes for cid in ids]  # type: ignore[union-attr]
        removals = 0
        for intent in self.rs.list_amendment_intents(scope_id=self.scope_id):
            plan = json.loads(intent.payload_json)
            removals += sum(1 for d, _ in plan["removals"] if d == self.old)
        events = [
            e
            for e in self.rs.list_change_events(scope_id=f"{self.scope_id}_kid")
            if e.item_id == self.old and e.kind in ("directive_superseded", "directive_retired")
        ]
        return {
            "directives": kept,
            "decisions": decisions,
            "notes": notes,
            "judge_calls": len(self.calls),
            "journal_removals": removals,
            "change_event_removals": len(events),
        }

    def close(self) -> None:
        self.rs.close()


def _single(decision: str, ops: list[dict]) -> dict:
    return {"decision": decision, "reasoning": REASON, "directive_ops": ops, "new_context": None}


def single_reply(decision: str, ops: list[dict]) -> dict:
    return _single(decision, ops)


_ = threading  # the queue is process-wide; kept imported for tests that need real concurrency
