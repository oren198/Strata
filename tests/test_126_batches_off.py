"""#317: in 1.26 every contribution is judged alone, whatever ``[judge] batch_cap`` says."""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from strata import app as strata_app
from strata import freshness
from strata.__main__ import main
from strata.app import create_app, get_scope_manager, run_contribution
from strata.locks import scope_queue
from strata.migrator import run_migrations
from strata.record_store import RecordStore
from strata.scope_manager import ScopeManager, ScopeManagerJudgment
from strata.settings import Settings, get_settings
from strata.summary_store import SummaryStore
from tests.test_contribute_choke_point import _contributor, _fleet, _wait_for_pending
from tests.test_doctor_judge import _clean_env, project  # noqa: F401 — pytest fixtures
from tests.test_freshness import NUDGE_MIN_READS, _env, _make_project, _seed_reads, _session_store
from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml
from tests.test_scope_manager import _fake_response

NOTES = [f"note number {i}" for i in range(4)]


def _notice(cap: int) -> str:
    return (
        f"batch_cap = {cap} has no effect in this version, because batches made more mistakes "
        "(#317): every contribution is judged alone. The catch-up after an input changes still "
        "judges a scope's pending change notices together; its accuracy hasn't been measured "
        "yet (#144)."
    )


class _Judge:
    """Stands in for the two judge methods; the first call waits so the others queue."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.started = threading.Event()
        self.gate = threading.Event()

    def judge(self, *_args, new_contribution, **_kwargs) -> ScopeManagerJudgment:
        self.calls.append([new_contribution.content])
        if len(self.calls) == 1:
            self.started.set()
            assert self.gate.wait(timeout=20)
        return ScopeManagerJudgment(
            decision="decline", reasoning=f"no: {new_contribution.content}", new_summary=None
        )

    def judge_batch(self, *_args, new_contributions, **_kwargs):
        self.calls.append([c.content for c in new_contributions])
        raise AssertionError(f"a batch of {len(new_contributions)} reached the judge")


def _queue_up(scope_id: str, judge: _Judge, submit: Callable[[str], object]) -> list:
    """One note in flight, the rest queued behind it one at a time, then all released."""
    errors: list = []

    def worker(note: str) -> None:
        try:
            submit(note)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(note,)) for note in NOTES]
    threads[0].start()
    assert judge.started.wait(timeout=20), errors
    for waiting, thread in enumerate(threads[1:], start=1):
        thread.start()
        _wait_for_pending(scope_id, waiting)
    judge.gate.set()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive()
    return errors


def _assert_each_alone(judge: _Judge, db_path: str, scope_id: str) -> None:
    assert judge.calls == [[note] for note in NOTES]
    with RecordStore(db_path) as rs:
        notes = {c.id: c.content for c in rs.list_contributions(scope_id=scope_id)}
        verdicts = {j.contribution_id: j.notes for j in rs.list_judgments(scope_id=scope_id)}
    assert sorted(notes.values()) == NOTES
    assert set(verdicts) == set(notes)
    assert all(notes[i] in reasoning for i, reasoning in verdicts.items())


def test_over_http_every_waiting_note_is_judged_alone_in_arrival_order(tmp_path: Path) -> None:
    db_path = str(tmp_path / "strata.db")
    run_migrations(db_path)
    _fleet(tmp_path, scope_id="g_http317")
    settings = Settings(
        db_path=db_path,
        summaries_dir=str(tmp_path / "summaries"),
        fleet_yaml_path=str(tmp_path / "fleet.yaml"),
        anthropic_api_key="test-key",
        judgment_batch_cap=8,
    )
    application = create_app(settings=settings)
    application.dependency_overrides[get_scope_manager] = lambda: ScopeManager(client=MagicMock())
    judge = _Judge()

    with (
        patch.object(ScopeManager, "judge", judge.judge),
        patch.object(ScopeManager, "judge_batch", judge.judge_batch),
        TestClient(application) as client,
    ):

        def submit(note: str) -> None:
            body = {
                "scope_id": "g_http317",
                "content": note,
                "proposed_classification": "context",
                "contributor": asdict(_contributor()),
            }
            response = client.post("/contribute", json=body)
            assert response.status_code == 200, response.text

        assert _queue_up("g_http317", judge, submit) == []
    _assert_each_alone(judge, db_path, "g_http317")


def test_over_mcp_every_waiting_note_is_judged_alone_in_arrival_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STRATA_AGENT_SCOPE", "g_arch")
    monkeypatch.setenv("STRATA_AGENT_SKILL", "strata-developer")
    db_path = _make_db(tmp_path)
    mod = _load_mcp_module(db_path, str(tmp_path / "summaries"), str(_make_fleet_yaml(tmp_path)))
    mod._settings = mod._settings.model_copy(update={"judgment_batch_cap": 8})
    judge = _Judge()

    def submit(note: str) -> None:
        asyncio.run(
            mod.strata_contribute(
                scope_id="g_arch", content=note, proposed_classification="context"
            )
        )

    with (
        patch.object(ScopeManager, "judge", judge.judge),
        patch.object(ScopeManager, "judge_batch", judge.judge_batch),
        patch.object(mod, "_build_scope_manager", lambda: ScopeManager(client=MagicMock())),
    ):
        assert _queue_up("g_arch", judge, submit) == []
    _assert_each_alone(judge, db_path, "g_arch")


def test_from_the_freshness_check_every_waiting_note_is_judged_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _make_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".strata" / "config.toml").open("a").write("[judge]\nbatch_cap = 8\n")
    get_settings.cache_clear()
    judge = _Judge()

    def submit(note: str) -> None:
        session = f"sess_{note.replace(' ', '_')}"
        _seed_reads(_session_store(paths), NUDGE_MIN_READS, session_id=session)
        draft = freshness.EvaluatorDraft(content=note, classification="context", subject="s")
        outcome = freshness.run_evaluator(
            session_id=session,
            transcript_path="/tmp/t.jsonl",
            env=_env(paths),
            draft_fn=lambda *_a, **_k: draft,
        )
        assert outcome in ("contributed", "declined"), outcome

    with (
        patch.object(ScopeManager, "judge", judge.judge),
        patch.object(ScopeManager, "judge_batch", judge.judge_batch),
        patch("anthropic.Anthropic", return_value=MagicMock()),
    ):
        assert Settings().judgment_batch_cap == 8
        assert _queue_up("g_root", judge, submit) == []
    get_settings.cache_clear()
    _assert_each_alone(judge, paths["db"], "g_root")


def _requests(root: Path, scope_id: str, **kwargs: int) -> list[str]:
    """The judge requests of one note in flight and three queued behind it."""
    root.mkdir()
    db_path = str(root / "strata.db")
    run_migrations(db_path)
    fleet = _fleet(root, scope_id=scope_id)
    summaries = SummaryStore(str(root / "summaries"))
    requests: list[str] = []
    started, gate = threading.Event(), threading.Event()

    def create(**kw):
        sent = {k: kw.get(k) for k in ("system", "messages", "tools", "tool_choice")}
        requests.append(json.dumps(sent, sort_keys=True, default=str))
        if len(requests) == 1:
            started.set()
            assert gate.wait(timeout=20)
        return _fake_response({"decision": "decline", "reasoning": "no"})

    client = MagicMock()
    client.messages.create.side_effect = create
    manager = ScopeManager(client=client)

    def submit(note: str) -> None:
        with RecordStore(db_path) as rs:
            run_contribution(
                scope=fleet.get_scope(scope_id),
                stratum=fleet.strata[0],
                content=note,
                proposed_classification="context",
                subject=None,
                supersedes=None,
                contributor=_contributor(),
                fleet=fleet,
                record_store=rs,
                summary_store=summaries,
                scope_manager=manager,
                summary_max_words=500,
                **kwargs,
            )

    threads = [threading.Thread(target=submit, args=(note,)) for note in NOTES]
    threads[0].start()
    assert started.wait(timeout=20)
    for waiting, thread in enumerate(threads[1:], start=1):
        thread.start()
        _wait_for_pending(scope_id, waiting)
    gate.set()
    for thread in threads:
        thread.join(timeout=30)
    seen: dict[str, str] = {}
    text = json.dumps(requests)
    for found in re.findall(r"\bc_[0-9a-f]{16}\b", text):
        seen.setdefault(found, f"ID{len(seen)}")
    for found, name in seen.items():
        text = text.replace(found, name)
    text = re.sub(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d[\d.]*)?([+-]\d\d:\d\d|Z)?", "TS", text)
    return json.loads(text)


def test_the_judge_requests_are_the_same_at_any_batch_cap(tmp_path: Path) -> None:
    one = _requests(tmp_path / "one", "g_cap317a", batch_cap=1)
    eight = _requests(tmp_path / "eight", "g_cap317a", batch_cap=8)
    unset = _requests(tmp_path / "unset", "g_cap317a")
    assert len(one) == len(NOTES)
    assert eight == one and unset == one
    assert scope_queue("g_cap317a").pending_count() == 0


def test_batches_are_off_and_no_setting_or_variable_turns_them_on(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".strata").mkdir()
    (tmp_path / ".strata" / "config.toml").write_text(
        "batches_enabled = true\n[judge]\nbatches_enabled = true\nbatch_cap = 8\n"
    )
    names = ("BATCHES_ENABLED", "STRATA_BATCHES_ENABLED", "STRATA_JUDGMENT_BATCHES_ENABLED")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), **dict.fromkeys(names, "1")}
    env["PYTHONPATH"] = str(Path(strata_app.__file__).parents[1])
    code = "from strata import app; print(app.BATCHES_ENABLED)"
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True
    )
    assert done.stdout.strip() == "False", done.stderr


def _cap(project_dir: Path, value: int) -> None:
    with (project_dir / ".strata" / "config.toml").open("a") as config:
        config.write(f"\n[judge]\nbatch_cap = {value}\n")
    get_settings.cache_clear()


def _start(capsys: pytest.CaptureFixture) -> str:
    capsys.readouterr()
    with patch("uvicorn.run"):
        assert main(["start", "--skip-preflight"]) == 0
    return capsys.readouterr().out


def _doctor_and_show(capsys: pytest.CaptureFixture) -> tuple[str, str]:
    out = []
    for argv in (["doctor"], ["config", "show"]):
        capsys.readouterr()
        main(argv)
        out.append(capsys.readouterr().out)
    return out[0], out[1]


def test_a_batch_cap_above_one_is_named_by_start_doctor_and_config_show(
    project: Path,  # noqa: F811
    capsys: pytest.CaptureFixture,
) -> None:
    _cap(project, 5)
    assert _notice(5) in _start(capsys)
    doctor, shown = _doctor_and_show(capsys)
    assert _notice(5) in doctor and _notice(5) in shown
    capsys.readouterr()
    assert main(["config", "show", "--json"]) == 0
    json.loads(capsys.readouterr().out)  # the notice does not break the JSON
    get_settings.cache_clear()


@pytest.mark.parametrize("cap", [1, None], ids=["one", "unset"])
def test_a_batch_cap_of_one_or_unset_says_nothing(
    project: Path,  # noqa: F811
    capsys: pytest.CaptureFixture,
    cap: int | None,
) -> None:
    if cap is not None:
        _cap(project, cap)
    get_settings.cache_clear()
    for out in (_start(capsys), *_doctor_and_show(capsys)):
        assert "has no effect in this version" not in out
    get_settings.cache_clear()
