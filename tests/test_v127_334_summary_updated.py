"""Issue #334 (b): ``summary_updated`` is true only when what the stored summary holds changed.

Every test runs the real ScopeManager against a fake client.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from strata.app import _judge_batch_and_record, create_app, get_scope_manager
from strata.fleet_config import FleetConfig
from strata.migrator import run_migrations
from strata.record_store import ContributorRef, RecordStore
from strata.scope_manager import ScopeManager
from strata.settings import Settings
from strata.summary_store import SummaryStore
from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml
from tests.test_scope_manager import _fake_response

pytestmark = pytest.mark.usefixtures("relation_stub")

SCOPE_ID = "g_backend"
REASON = "A plain observation."
CONTEXT = "The service listens on port 8443."


def _verdict(decision: str, **fields: object) -> dict:
    return {"decision": decision, "reasoning": REASON, "directive_ops": [], **fields}


def _fake_client() -> tuple[MagicMock, list[dict], list[dict]]:
    """A fake judge client: answers come off ``queued``; every request lands in ``requests``."""
    client, queued, requests = MagicMock(), [], []

    def create(**kwargs: object) -> MagicMock:
        requests.append(copy.deepcopy(kwargs))
        return _fake_response(queued.pop(0))

    client.messages.create.side_effect = create
    return client, queued, requests


class _Http:
    def __init__(self, tmp_path: Path, client: TestClient, queued: list, requests: list) -> None:
        self.client, self.queued, self.requests = client, queued, requests
        self.db_path = str(tmp_path / "strata.db")

    def contribute(self, verdict: dict, content: str = CONTEXT, **fields: object) -> dict:
        self.queued.append(verdict)
        resp = self.client.post(
            "/contribute",
            json={
                "scope_id": SCOPE_ID,
                "content": content,
                "proposed_classification": "context",
                "contributor": {
                    "scope_id": SCOPE_ID,
                    "skill": "engineer",
                    "session_id": "sess_001",
                    "ts": "2026-12-28T09:00:00Z",
                },
                **fields,
            },
        )
        assert resp.status_code == 200, resp.text
        return resp.json()

    def notes(self, contribution_id: str) -> str:
        """The judgment notes as the Console's by-id record read serves them."""
        resp = self.client.get(f"/scopes/{SCOPE_ID}/record/{contribution_id}")
        assert resp.status_code == 200, resp.text
        return resp.json()["judgment"]["notes"]


def _http(tmp_path: Path) -> Iterator[_Http]:
    tmp_path.mkdir(exist_ok=True)
    db_path = str(tmp_path / "strata.db")
    run_migrations(db_path)
    settings = Settings(
        db_path=db_path,
        summaries_dir=str(tmp_path / "summaries"),
        fleet_yaml_path=str(_make_fleet_yaml(tmp_path)),
        manager_model="claude-haiku-4-5",
        anthropic_api_key="test-key",
    )
    application = create_app(settings=settings)
    fake, queued, requests = _fake_client()
    application.dependency_overrides[get_scope_manager] = lambda: ScopeManager(client=fake)
    with TestClient(application) as client:
        yield _Http(tmp_path, client, queued, requests)


@pytest.fixture()
def http(tmp_path: Path) -> Iterator[_Http]:
    yield from _http(tmp_path)


@pytest.fixture()
def mcp(tmp_path: Path):  # noqa: ANN201
    module = _load_mcp_module(
        _make_db(tmp_path), str(tmp_path / "summaries"), str(_make_fleet_yaml(tmp_path))
    )
    fleet = FleetConfig.load(tmp_path / "fleet.yaml")
    fake, queued, _requests = _fake_client()
    with (
        patch.object(module, "_AGENT_SCOPE", SCOPE_ID),
        patch.object(module, "_AGENT_SKILL", "strata-developer"),
        patch.object(module, "_AGENT_SESSION_ID", "sess_test"),
        patch.object(module, "_load_fleet", return_value=fleet),
        patch.object(module, "_build_scope_manager", lambda: ScopeManager(client=fake)),
    ):
        module.queued = queued
        yield module


async def _mcp_contribute(mcp, verdict: dict, content: str = CONTEXT, **fields: object) -> dict:  # noqa: ANN001
    mcp.queued.append(verdict)
    return await mcp.strata_contribute(
        scope_id=SCOPE_ID, content=content, proposed_classification="context", **fields
    )


# --- box 1: summary_updated --------------------------------------------------------------


def test_http_note_folded_with_no_change_reports_no_update(http: _Http) -> None:
    first = http.contribute(_verdict("accept_as_context", new_context=CONTEXT))
    folded = http.contribute(
        _verdict("accept_as_context", new_context=CONTEXT), content="Port 8443, as before."
    )
    untouched = http.contribute(_verdict("accept_as_context"), content="8443 is the port.")
    changed = http.contribute(
        _verdict("accept_as_context", new_context=f"{CONTEXT} TLS only."), content="TLS only."
    )

    assert first["judgment"]["summary_updated"] is True
    assert folded["judgment"]["summary_updated"] is False
    assert untouched["judgment"]["summary_updated"] is False
    assert changed["judgment"]["summary_updated"] is True


def test_http_identical_re_contribution_reports_no_update(http: _Http) -> None:
    verdict = _verdict("accept_as_context", new_context=CONTEXT)
    assert http.contribute(verdict)["judgment"]["summary_updated"] is True
    assert http.contribute(verdict)["judgment"]["summary_updated"] is False


async def test_mcp_note_folded_with_no_change_reports_no_update(mcp) -> None:  # noqa: ANN001
    first = await _mcp_contribute(mcp, _verdict("accept_as_context", new_context=CONTEXT))
    folded = await _mcp_contribute(
        mcp, _verdict("accept_as_context", new_context=CONTEXT), content="Port 8443, as before."
    )
    assert first["judgment"]["summary_updated"] is True
    assert folded["judgment"]["summary_updated"] is False


async def test_mcp_identical_re_contribution_reports_no_update(mcp) -> None:  # noqa: ANN001
    verdict = _verdict("accept_as_context", new_context=CONTEXT)
    assert (await _mcp_contribute(mcp, verdict))["judgment"]["summary_updated"] is True
    assert (await _mcp_contribute(mcp, verdict))["judgment"]["summary_updated"] is False


def test_a_batch_that_changes_nothing_reports_no_update(tmp_path: Path) -> None:
    db_path = _make_db(tmp_path)
    fleet = FleetConfig.load(_make_fleet_yaml(tmp_path))
    record_store = RecordStore(db_path)
    summary_store = SummaryStore(str(tmp_path / "summaries"))
    scope = fleet.get_scope(SCOPE_ID)
    stratum = next(s for s in fleet.strata if s.id == scope.stratum_id)
    fake, queued, _requests = _fake_client()

    def run(new_context: str) -> list[bool]:
        members = [
            record_store.append_contribution(
                scope_id=SCOPE_ID,
                content=content,
                proposed_classification="context",
                subject=None,
                supersedes=None,
                contributor=ContributorRef(
                    scope_id=SCOPE_ID, skill=None, session_id="s1", ts="2026-12-28T09:00:00Z"
                ),
            )
            for content in (CONTEXT, "Port 8443 again.")
        ]
        queued.append(
            {
                "verdicts": [
                    {"contribution_id": m.id, "decision": "accept_as_context", "reasoning": REASON}
                    for m in members
                ],
                "directive_ops": [],
                "new_context": new_context,
            }
        )
        outcomes = _judge_batch_and_record(
            contributions=members,
            scope=scope,
            stratum=stratum,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            scope_manager=ScopeManager(client=fake),
            summary_max_words=500,
            window_verbatim_tail=5,
            recency_window_size=20,
        )
        return [o.summary_updated for o in outcomes]

    assert run(CONTEXT) == [True, True]
    assert run(CONTEXT) == [False, False]
