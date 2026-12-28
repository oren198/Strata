"""An offline world for #321: a scope under an inherited rule, and a scripted judge.

``WeakerWorld`` is a two-scope fleet; ``g_web`` inherits ``c_backup`` from ``g_org`` and holds one
rule of its own. The judge is the real ``ScopeManager`` on a client that answers by tool name.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import yaml

from strata.app import run_contribution
from strata.fleet_config import FleetConfig
from strata.migrator import run_migrations
from strata.record_store import ContributorRef, RecordStore
from strata.scope_manager import ScopeManager
from strata.summary_store import Directive, ScopeSummary, SummaryStore

TS = "2026-12-28T00:00:00+00:00"
SCOPE = "g_web"
RULE = "Database migrations must be backed up immediately before running."
SECOND_RULE = "Access tokens expire after at most 15 minutes."
OWN = "Releases are tagged in git."
WEAKER = "It is good practice to take a database snapshot before larger migrations."
QUOTE = "It is good practice to"
COMPARE = "compare_rule_strength"
RELATION = "classify_directive_relation"


def rows(*pairs: tuple[str, str]) -> dict:
    return {
        "rules": [
            {"rule_id": rule, "relation": relation, "names_specific_occurrence": False}
            for rule, relation in pairs
        ]
    }


def strength(
    quote: str | None = QUOTE, *, weaker: bool = True, only: bool = False, adds: bool = False
) -> dict:
    answer = {"adds_requirement": adds, "weaker_force": weaker, "only_some_cases": only}
    if quote is not None:
        answer["quote"] = quote
    return answer


class WeakerWorld:
    def __init__(self, tmp_path: Path, level: str = "auto", config: str | None = None) -> None:
        path = tmp_path / "fleet.yaml"
        path.write_text(
            yaml.dump(
                {
                    "automation": level,
                    "strata": [
                        {"id": "L0", "name": "org", "ordinal": 0},
                        {"id": "L1", "name": "team", "ordinal": 1},
                    ],
                    "scopes": [
                        {"id": "g_org", "name": "Org", "stratum_id": "L0"},
                        {"id": SCOPE, "name": "Web", "stratum_id": "L1"},
                    ],
                    "edges": [{"from": SCOPE, "to": "g_org"}],
                }
            ),
            encoding="utf-8",
        )
        self.tmp_path = tmp_path
        self.fleet_path = path
        self.fleet = FleetConfig.load(path)
        run_migrations(str(tmp_path / "strata.db"))
        self.records = RecordStore(str(tmp_path / "strata.db"))
        self.summaries = SummaryStore(str(tmp_path / "summaries"))
        self.config = None
        if config is not None:
            self.config = tmp_path / "config.toml"
            self.config.write_text(config, encoding="utf-8")
        self.write_rules("g_org", ("c_backup", RULE), ("c_tokens", SECOND_RULE))
        seed = self.records.append_contribution(
            scope_id=SCOPE,
            content=OWN,
            proposed_classification="directive",
            subject=None,
            supersedes=None,
            contributor=ContributorRef(scope_id=SCOPE, skill=None, session_id="s0", ts=TS),
        )
        self.records.record_judgment(
            contribution_id=seed.id, decision="accept_as_directive", judged_by="scope-manager"
        )
        self.own = seed.id
        self.write_rules(SCOPE, (self.own, OWN))

        self.relation = rows(("c_backup", "tightens"))
        self.strength: list = [strength()]
        self.verdict = {
            "decision": "accept_as_directive",
            "reasoning": "Fine.",
            "directive_ops": [{"op": "append"}],
            "new_context": None,
        }
        self.calls: list[dict] = []
        self.client = MagicMock()
        self.client.messages.create.side_effect = self._create

    def write_rules(self, scope_id: str, *rules: tuple[str, str]) -> None:
        self.summaries.write(
            scope_id,
            ScopeSummary(
                scope_id=scope_id,
                directives=[
                    Directive(id=i, content=text, source_scope_id=scope_id, created_at=TS)
                    for i, text in rules
                ],
                context="",
                updated_at=TS,
            ),
        )

    def _create(self, **kwargs: object) -> MagicMock:
        self.calls.append(kwargs)
        name = kwargs["tool_choice"]["name"]  # type: ignore[index]
        if name == COMPARE:
            given = self.strength.pop(0) if len(self.strength) > 1 else self.strength[0]
        elif name.startswith("classify_"):
            given = self.relation
        else:
            given = self.verdict
        if isinstance(given, Exception):
            raise given
        block = MagicMock(type="tool_use")
        block.input = given
        response = MagicMock()
        response.content = [block]
        return response

    def asked(self, tool: str) -> list[str]:
        """The user message of each request made with *tool*."""
        return [c["messages"][0]["content"] for c in self.calls if c["tool_choice"]["name"] == tool]

    def manager(self) -> ScopeManager:
        return ScopeManager(client=self.client, model="fake", config_path=self.config)

    def contribute(self, content: str = WEAKER, *, supersedes: str | None = None, sid: str = "s1"):  # noqa: ANN201
        return run_contribution(
            scope=self.fleet.get_scope(SCOPE),
            stratum=self.fleet.strata[1],
            content=content,
            proposed_classification="directive",
            subject=None,
            supersedes=supersedes,
            contributor=ContributorRef(scope_id=SCOPE, skill=None, session_id=sid, ts=TS),
            fleet=self.fleet,
            record_store=self.records,
            summary_store=self.summaries,
            scope_manager=self.manager(),
            summary_max_words=500,
        )

    def rules(self) -> dict[str, str]:
        return {d.id: d.content for d in self.summaries.read(SCOPE).directives}

    def context(self) -> str:
        return self.summaries.read(SCOPE).context

    def alerts(self, trigger: str) -> int:
        return self.records._conn.execute(  # noqa: SLF001
            "SELECT COUNT(*) FROM alerts WHERE trigger = ?", (trigger,)
        ).fetchone()[0]
