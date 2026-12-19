"""Slice 6 (ADR 0020 D3): the counter trigger. OFF by default; when enabled, the process that
records the Nth completed judgment starts ONE detached ``strata review-pass`` AFTER the judgment
and its answer; a second trigger while a pass runs is skipped and counted; a stale lock recovers."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from strata import memory_settings, review_pass
from tests.v121_126_support import directive_answer
from tests.v124_s7_support import World, count, write_config_file

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    world = World(tmp_path)
    monkeypatch.chdir(tmp_path)
    yield world
    world.close()


@pytest.fixture
def spawned(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    calls: list[dict] = []
    monkeypatch.setattr(
        review_pass, "spawn_detached", lambda pass_id, **kw: calls.append({"id": pass_id, **kw})
    )
    return calls


def _judge_n(w: World, n: int) -> None:
    for i in range(n):
        w.propose(directive_answer([{"op": "append"}]), content=f"Rule number {i} applies.")


# -- the settings -------------------------------------------------------------------------------


def test_the_settings_have_their_defaults_and_a_missing_section_means_them(
    tmp_path: Path,
) -> None:
    reg = memory_settings.REGISTRY
    assert (reg["enabled"].section, reg["enabled"].default) == ("review_pass", False)
    assert (reg["every"].section, reg["every"].default, reg["every"].minimum) == (
        "review_pass", 100, 1,
    )  # fmt: skip
    assert (reg["max_judge_calls"].default, reg["max_judge_calls"].minimum) == (0, 0)
    for name in ("lock_stale_minutes", "stuck_after_minutes"):
        assert reg[name].section == "review_pass" and reg[name].minimum == 1
    empty = write_config_file(tmp_path / "e", "[memory]\n")
    assert memory_settings.read(empty, reg["enabled"]) is False
    assert memory_settings.read(None, reg["every"]) == 100


def test_an_invalid_value_falls_back_to_the_default(tmp_path: Path) -> None:
    cfg = write_config_file(tmp_path / "b", '[review_pass]\nenabled = "yes"\nevery = 0\n')
    assert memory_settings.read(cfg, memory_settings.REGISTRY["enabled"]) is False
    assert memory_settings.read(cfg, memory_settings.REGISTRY["every"]) == 100


def test_the_settings_are_not_read_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STRATA_REVIEW_PASS_ENABLED", "true")
    monkeypatch.setenv("ENABLED", "true")
    assert memory_settings.read(None, memory_settings.REGISTRY["enabled"]) is False


# -- the trigger ---------------------------------------------------------------------------------


def test_it_is_off_by_default_even_after_a_hundred_judgments(w: World, spawned: list) -> None:
    _judge_n(w, 6)  # 100 would be slow; the default every=100 and enabled=false both hold it off
    for _ in range(100):
        review_pass.maybe_trigger(w.store)
    assert spawned == [] and count(w, "review_passes") == 0


def test_enabled_with_every_3_the_third_judgment_starts_exactly_one_detached_pass(
    w: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spawned: list
) -> None:
    write_config_file(tmp_path, "[review_pass]\nenabled = true\nevery = 3\n")
    _judge_n(w, 2)
    assert spawned == []
    seen: dict = {}
    real = review_pass.maybe_trigger

    def watch(store, **kw):  # noqa: ANN001, ANN003, ANN202
        # the judgment is already recorded and no scope lock is held when the trigger runs
        seen["judgments"] = store._conn.execute("SELECT COUNT(*) FROM judgments").fetchone()[0]  # noqa: SLF001
        from strata.locks import scope_lock

        seen["locked"] = scope_lock("g_org").locked()
        return real(store, **kw)

    monkeypatch.setattr(review_pass, "maybe_trigger", watch)
    _judge_n(w, 1)
    assert seen == {"judgments": 3, "locked": False}
    assert [c["id"] for c in spawned] == [spawned[0]["id"]] and len(spawned) == 1
    assert count(w, "review_passes") == 1


def test_the_next_pass_waits_for_the_next_multiple(w: World, tmp_path: Path, spawned: list) -> None:
    write_config_file(tmp_path, "[review_pass]\nenabled = true\nevery = 3\n")
    _judge_n(w, 3)
    review_pass.finish_pass(w.store, spawned[0]["id"], judge_calls=0, findings=0)
    _judge_n(w, 2)  # 5 judgments: still milestone 1
    assert len(spawned) == 1
    _judge_n(w, 1)  # 6: milestone 2
    assert len(spawned) == 2


def test_a_concurrent_trigger_is_skipped_and_counted(
    w: World, tmp_path: Path, spawned: list
) -> None:
    write_config_file(tmp_path, "[review_pass]\nenabled = true\nevery = 3\n")
    _judge_n(w, 3)  # starts pass 1 (still running: nobody finished it)
    _judge_n(w, 3)  # milestone 2 arrives while it runs
    assert len(spawned) == 1
    skipped = w.store.list_metric_events(kind="review_pass_trigger_skipped")
    assert len(skipped) >= 1


def test_the_trigger_never_raises_into_the_caller(
    w: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_config_file(tmp_path, "[review_pass]\nenabled = true\nevery = 1\n")

    def boom(*_a: object, **_k: object) -> None:
        raise OSError("cannot fork")

    monkeypatch.setattr(review_pass, "spawn_detached", boom)
    out = w.propose(directive_answer([{"op": "append"}]))  # the contribution still succeeds
    assert out.decision == "accept_as_directive"


def test_the_spawn_is_a_detached_argv_list_with_no_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict = {}

    class _P:
        pid = 4242

    def popen(args, **kwargs):  # noqa: ANN001, ANN003, ANN202
        seen.update(kwargs, args=args)
        return _P()

    monkeypatch.setattr(subprocess, "Popen", popen)
    review_pass.spawn_detached("rp_1")
    assert seen["args"][:3] == [sys.executable, "-m", "strata"] and "review-pass" in seen["args"]
    assert "rp_1" in seen["args"] and not seen.get("shell")
    assert seen["start_new_session"] is True and seen["stdin"] == subprocess.DEVNULL


# -- the lock -----------------------------------------------------------------------------------


def test_a_second_pass_cannot_start_while_one_runs(w: World) -> None:
    first = review_pass.claim_pass(w.store, trigger="manual", now=NOW)
    assert first is not None
    assert review_pass.claim_pass(w.store, trigger="manual", now=NOW) is None
    review_pass.finish_pass(w.store, first, judge_calls=0, findings=0)
    assert review_pass.claim_pass(w.store, trigger="manual", now=NOW) is not None


def test_a_lock_whose_process_is_dead_is_recovered(w: World) -> None:
    w.store._conn.execute(  # noqa: SLF001
        "INSERT INTO review_passes (id, started_at, trigger, pid) VALUES "
        "('rp_dead', ?, 'counter', 2147483646)",
        (NOW.strftime("%Y-%m-%d %H:%M:%S"),),
    )
    w.store._conn.commit()  # noqa: SLF001
    assert review_pass.claim_pass(w.store, trigger="manual", now=NOW) is not None
    (row,) = w.store._conn.execute(  # noqa: SLF001
        "SELECT finished_at, error FROM review_passes WHERE id = 'rp_dead'"
    ).fetchall()
    assert row["finished_at"] and "stale" in row["error"]


def test_a_lock_older_than_the_stale_limit_is_recovered_even_if_the_pid_lives(w: World) -> None:
    old = (NOW - timedelta(hours=5)).strftime("%Y-%m-%d %H:%M:%S")
    w.store._conn.execute(  # noqa: SLF001
        "INSERT INTO review_passes (id, started_at, trigger, pid) "
        "VALUES ('rp_old', ?, 'counter', ?)",
        (old, os.getpid()),
    )
    w.store._conn.commit()  # noqa: SLF001
    assert review_pass.claim_pass(w.store, trigger="manual", now=NOW) is not None


def test_a_fresh_lock_with_a_live_pid_is_respected(w: World) -> None:
    fresh = (NOW - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
    w.store._conn.execute(  # noqa: SLF001
        "INSERT INTO review_passes (id, started_at, trigger, pid) "
        "VALUES ('rp_live', ?, 'counter', ?)",
        (fresh, os.getpid()),
    )
    w.store._conn.commit()  # noqa: SLF001
    assert review_pass.claim_pass(w.store, trigger="manual", now=NOW) is None
