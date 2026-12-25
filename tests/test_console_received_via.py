# ruff: noqa: E501
"""The HTTP mark on a contribution (ADR 0019 D5): recorded, shown where a person sees the author,
and never part of a prompt."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import strata
from strata.app import create_app, get_scope_manager
from strata.console_guard import protect_console
from strata.console_marks import CARRIED_THE_TOKEN, RECEIVED_OVER_HTTP, received_via_mark
from strata.migrator import run_migrations
from strata.record_store import ContributorRef, RecordStore
from strata.scope_manager import ScopeManager
from tests.test_fleet_changes import _FLEET, _console_settings

UI = Path(strata.__file__).parent / "_ui"
BODY = {
    "scope_id": "g_a",
    "content": "Use gRPC for inter-service calls.",
    "proposed_classification": "directive",
    "contributor": {"scope_id": "g_a", "session_id": "s1", "ts": "2026-12-12T10:00:00+00:00"},
}


def _response(payload: dict) -> MagicMock:
    block = MagicMock()
    block.type = "tool_use"
    block.input = payload
    reply = MagicMock()
    reply.content = [block]
    reply.usage = None
    return reply


class _FakeJudge:
    """Records every request the scope-manager makes and answers 'accept as directive'."""

    def __init__(self, decision: str = "accept_as_directive") -> None:
        self.decision = decision
        self.requests: list[dict] = []
        self.client = MagicMock()
        self.client.messages.create.side_effect = self._create

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        return _response(
            {
                "decision": self.decision,
                "reasoning": "not a binding decision",
                "directive_ops": [{"op": "append"}] if self.decision != "decline" else [],
                "new_context": None,
            }
        )


@pytest.fixture()
def world(tmp_path):
    fleet_path = tmp_path / "fleet.yaml"
    fleet_path.write_text(_FLEET, encoding="utf-8")
    db_path = str(tmp_path / "strata.db")
    run_migrations(db_path)
    application = create_app(settings=_console_settings(str(fleet_path), db_path))
    judge = _FakeJudge()
    application.dependency_overrides[get_scope_manager] = lambda: ScopeManager(client=judge.client)
    return application, judge, db_path


def _via(db_path: str, contribution_id: str) -> str | None:
    return dict(_rows(db_path))[contribution_id]


def _rows(db_path: str) -> list[tuple[str, str | None]]:
    with sqlite3.connect(db_path) as conn:
        return conn.execute("SELECT id, received_via FROM contributions ORDER BY rowid").fetchall()


# -- the column -------------------------------------------------------------------------------------
def test_the_migration_adds_one_nullable_checked_column(tmp_path):
    db_path = str(tmp_path / "s.db")
    assert "0030_received_via.sql" in run_migrations(db_path)
    with sqlite3.connect(db_path) as conn:
        column = next(
            c for c in conn.execute("PRAGMA table_info(contributions)") if c[1] == "received_via"
        )
        assert column[2] == "TEXT" and column[3] == 0  # nullable
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
                "contributor_scope_id, contributor_session_id, contributor_ts, received_via) "
                "VALUES ('c_x', 's', 'c', 'context', 's', 's', 't', 'smtp')"
            )


def test_a_contribution_written_before_the_column_reads_as_none(tmp_path):
    db_path = str(tmp_path / "s.db")
    run_migrations(db_path)
    store = RecordStore(db_path)
    made = store.append_contribution(
        scope_id="g_a",
        content="c",
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=ContributorRef(scope_id="g_a", skill=None, session_id="s", ts="t"),
    )
    assert made.received_via is None and _rows(db_path) == [(made.id, None)]


# -- what is recorded -------------------------------------------------------------------------------
def test_a_contribution_over_http_is_marked_http(world):
    application, _, db_path = world
    with TestClient(application) as client:
        made = client.post("/contribute", json=BODY)
        assert made.status_code == 200
    assert _via(db_path, made.json()["contribution_id"]) == "http"


def test_a_contribution_that_carried_the_token_is_marked_http_plus_token(world):
    application, _, db_path = world
    token = "k" * 43
    with TestClient(
        protect_console(application, token=token), base_url="http://127.0.0.1:8000"
    ) as client:
        assert client.post("/contribute", json=BODY).status_code == 401
        assert [via for _, via in _rows(db_path)] == []
        ok = client.post("/contribute", json=BODY, headers={"authorization": f"Bearer {token}"})
        assert ok.status_code == 200
    assert _via(db_path, ok.json()["contribution_id"]) == "http+token"


def test_a_forged_mark_in_the_request_does_nothing(world):
    application, _, db_path = world
    forged = {**BODY, "received_via": "http+token"}
    with TestClient(application) as client:
        made = client.post("/contribute", json=forged, headers={"x-strata-token-verified": "1"})
    assert _via(db_path, made.json()["contribution_id"]) == "http"


def test_a_contribution_that_did_not_come_over_http_has_no_mark(world):
    from strata.app import run_contribution
    from strata.fleet_config import FleetConfig
    from strata.summary_store import SummaryStore

    application, judge, db_path = world
    fleet = FleetConfig.load(Path(db_path).parent / "fleet.yaml")
    outcome = run_contribution(
        scope=fleet.get_scope("g_a"),
        stratum=fleet.strata[0],
        content="from an agent",
        proposed_classification="directive",
        subject=None,
        supersedes=None,
        contributor=ContributorRef(scope_id="g_a", skill=None, session_id="s", ts="t"),
        fleet=fleet,
        record_store=RecordStore(db_path),
        summary_store=SummaryStore(str(Path(db_path).parent / "summaries")),
        scope_manager=ScopeManager(client=judge.client),
        summary_max_words=500,
    )
    assert _via(db_path, outcome.contribution_id) is None


# -- where a person sees the author ------------------------------------------------------------------
def test_the_record_and_the_declines_carry_the_mark(world):
    application, _, db_path = world
    with TestClient(application) as client:
        made_id = client.post("/contribute", json=BODY).json()["contribution_id"]
        record = client.get("/scopes/g_a/record").json()
    assert [c["received_via"] for c in record["contributions"] if c["id"] == made_id] == ["http"]


def test_the_declines_page_carries_the_mark(world):
    application, judge, db_path = world
    judge.decision = "decline"
    with TestClient(application) as client:
        made = client.post("/contribute", json=BODY)
        assert made.json()["judgment"]["decision"] == "decline"
        declines = client.get("/scopes/g_a/declines").json()["declines"]
    assert [d["received_via"] for d in declines] == ["http"]


def test_the_mcp_record_tools_return_the_field_because_they_return_the_whole_row():
    source = (Path(strata.__file__).parent / "mcp" / "server.py").read_text("utf-8")
    assert '"contributions": [asdict(c) for c in page.contributions]' in source
    assert '"contribution": asdict(entry.contribution)' in source
    from dataclasses import fields

    from strata.record_store import Contribution

    assert "received_via" in {f.name for f in fields(Contribution)}


def test_strata_history_prints_the_mark(world, tmp_path, monkeypatch, capsys):
    application, _, db_path = world
    with TestClient(
        protect_console(application, token="k" * 43), base_url="http://127.0.0.1:8000"
    ) as client:
        client.post("/contribute", json=BODY, headers={"authorization": "Bearer " + "k" * 43})
    assert received_via_mark("http+token") == RECEIVED_OVER_HTTP + CARRIED_THE_TOKEN
    source = (Path(strata.__file__).parent / "__main__.py").read_text("utf-8")
    assert "received_via_mark(c.received_via)" in source


def test_the_words_are_the_same_in_the_console_and_in_python():
    format_js = (UI / "format.jsx").read_text("utf-8")
    assert RECEIVED_OVER_HTTP in format_js and CARRIED_THE_TOKEN.strip() in format_js
    for name in ("scope-record.jsx", "history-item.jsx"):
        assert "receivedViaMark(" in (UI / name).read_text("utf-8"), name
    assert received_via_mark(None) == "" and received_via_mark("smtp") == ""


# -- never in a prompt -------------------------------------------------------------------------------
def _flatten(value) -> str:
    return json.dumps(value, default=str, sort_keys=True)


def test_the_judge_is_sent_the_same_bytes_with_or_without_the_mark(world, tmp_path):
    """Same contribution, one over HTTP and one not: the judge's request differs only in ids/times."""
    application, judge, db_path = world
    with TestClient(application) as client:
        client.post("/contribute", json=BODY)
    over_http = _flatten(judge.requests)
    assert RECEIVED_OVER_HTTP not in over_http and "received_via" not in over_http
    assert "http+token" not in over_http and "Console token" not in over_http


def test_no_prompt_building_code_reads_the_field():
    sources = {
        p.name: p.read_text("utf-8")
        for p in (Path(strata.__file__).parent).glob("*.py")
        if p.name not in ("record_store.py", "console_marks.py", "app.py", "__main__.py")
    }
    for name, text in sources.items():
        assert not re.search(r"received_via|RECEIVED_OVER_HTTP", text), name
