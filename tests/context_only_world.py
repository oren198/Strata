"""An offline publish fixture: a scope with only context (#326).

``ContextOnlyWorld`` is a one-scope fleet whose summary holds accepted context notes and no
directives, with a real ``ScopeManager`` on a scripted client. ``MATCHED`` anchors name a note
(by subject, or by id through :meth:`ContextOnlyWorld.id_of`); ``FREE`` is a label that names
nothing. Reusable for a live run: swap the client and keep the store.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import yaml

from strata.fleet_config import FleetConfig
from strata.migrator import run_migrations
from strata.publication import PublicationOutcome, propose_publish
from strata.record_store import ContributorRef, RecordStore
from strata.scope_manager import ScopeManager
from strata.summary_store import Directive, ScopeSummary, SummaryStore

SCOPE = "g_notes"
TS = "2026-12-28T00:00:00+00:00"
NOTES = [
    ("deploy-window", "The deploy window is Tuesday 09:00 to 11:00 UTC."),
    (None, "The staging database is restored from production every Sunday."),
]
MATCHED = "deploy-window"
FREE = "release-process"


class ContextOnlyWorld:
    def __init__(self, tmp_path: Path, *, directives: list[Directive] | None = None) -> None:
        path = tmp_path / "fleet.yaml"
        path.write_text(
            yaml.dump(
                {
                    "strata": [{"id": "L0", "name": "one", "ordinal": 0}],
                    "scopes": [{"id": SCOPE, "name": "Notes", "stratum_id": "L0"}],
                    "edges": [],
                }
            ),
            encoding="utf-8",
        )
        self.fleet = FleetConfig.load(path)
        run_migrations(tmp_path / "strata.db")
        self.records = RecordStore(tmp_path / "strata.db")
        self.summaries = SummaryStore(tmp_path / "summaries")
        self.who = ContributorRef(scope_id=SCOPE, skill=None, session_id="s", ts=TS)
        self.directives = directives or []
        self.note_ids = [self.add_note(content, subject) for subject, content in NOTES]
        self.set_context("\n".join(content for _, content in NOTES))

        block = MagicMock(type="tool_use")
        block.input = {"decision": "accept", "reasoning": "ok"}
        self.client = MagicMock()
        self.client.messages.create.return_value = MagicMock(content=[block])
        self.manager = ScopeManager(client=self.client, model="fake")

    def add_note(self, content: str, subject: str | None) -> str:
        note = self.records.append_contribution(
            scope_id=SCOPE,
            content=content,
            proposed_classification="context",
            subject=subject,
            supersedes=None,
            contributor=self.who,
        )
        self.records.record_judgment(
            contribution_id=note.id,
            decision="accept_as_context",
            judged_by="scope-manager",
            notes="ok",
        )
        return note.id

    def set_context(self, context: str) -> None:
        self.summaries.write(
            SCOPE,
            ScopeSummary(
                scope_id=SCOPE, directives=self.directives, context=context, updated_at=TS
            ),
        )

    def id_of(self, index: int) -> str:
        return self.note_ids[index]

    def publish(self, anchors: list[str], content: str = NOTES[0][1]) -> PublicationOutcome:
        return propose_publish(
            SCOPE,
            content,
            "context",
            None,
            anchors,
            self.who,
            fleet=self.fleet,
            record_store=self.records,
            summary_store=self.summaries,
            scope_manager=self.manager,
        )

    def request(self) -> tuple[str, str]:
        """The one judge request made: ``(system text, user message)``."""
        kwargs = self.client.messages.create.call_args.kwargs
        return kwargs["system"][0]["text"], kwargs["messages"][0]["content"]
