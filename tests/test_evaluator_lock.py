"""Only one evaluator can hold a session's lock (spec 06).

On 32840b5 two turn-end hooks that both saw a stale lock could both win: B reclaimed it, then A
removed B's new lock and created its own. And an evaluator that outlived the TTL removed its
successor's lock when it finished. The check, unlink and create now run under an exclusive flock
on ``<lock>.guard``, and each acquisition carries a token that the release must still find.
"""

from __future__ import annotations

import multiprocessing
import os
import pathlib
import threading
import time
from pathlib import Path

import pytest

from strata import freshness
from strata.session_state import NUDGE_MIN_READS, SessionStateStore

from .test_freshness import (
    _SESSION_ID,
    _env,
    _hook_stdin,
    _make_project,
    _seed_reads,
    _session_store,
    _Spawns,
)

TTL = freshness.EVALUATOR_LOCK_TTL_SECONDS


def _stale(path: Path) -> None:
    path.write_text("999 0\n", encoding="utf-8")
    os.utime(path, (1, 1))


# -- the forced interleaving --
def test_two_acquirers_that_both_see_a_stale_lock_do_not_both_win(tmp_path: Path, monkeypatch):
    """Pause A between its age check and its unlink and let B run (B in a thread, so a guard that
    makes B wait cannot deadlock the test). On 32840b5 both returned True."""
    lock = tmp_path / "e.lock"
    _stale(lock)
    real_unlink = pathlib.Path.unlink
    state = {"paused": False}
    results: dict[str, bool] = {}
    b = threading.Thread(
        target=lambda: results.__setitem__("B", freshness.acquire_evaluator_lock(lock))
    )

    def unlink(self, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
        if self == lock and not state["paused"]:
            state["paused"] = True
            b.start()
            b.join(timeout=1.0)  # B runs whole here on the old code; with the guard it waits
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "unlink", unlink)
    results["A"] = freshness.acquire_evaluator_lock(lock)
    b.join(timeout=5.0)
    assert not b.is_alive()
    assert sorted(results.values()) == [False, True], results
    assert lock.exists()


def _race(path: str, barrier, results) -> None:  # noqa: ANN001
    barrier.wait()
    results.put(freshness.acquire_evaluator_lock(Path(path)))


@pytest.mark.parametrize("round_", range(50))
def test_processes_racing_for_one_stale_lock_exactly_one_wins(tmp_path: Path, round_: int):
    lock = tmp_path / "e.lock"
    _stale(lock)
    ctx = multiprocessing.get_context("fork")
    barrier, results = ctx.Barrier(6), ctx.Queue()
    procs = [ctx.Process(target=_race, args=(str(lock), barrier, results)) for _ in range(6)]
    for proc in procs:
        proc.start()
    wins = [results.get(timeout=20) for _ in procs]
    for proc in procs:
        proc.join(timeout=20)
    assert sum(wins) == 1, wins


# -- tokens --
def test_a_late_release_leaves_the_successors_lock_in_place(tmp_path: Path):
    lock = tmp_path / "e.lock"
    assert freshness.acquire_evaluator_lock(lock, token="aaa")
    old = time.time() - TTL - 5
    os.utime(lock, (old, old))  # A outlived the TTL
    assert freshness.acquire_evaluator_lock(lock, token="bbb")  # B reclaimed it
    freshness.release_evaluator_lock(lock, token="aaa")  # A finishes, late
    assert lock.exists() and "bbb" in lock.read_text(encoding="utf-8")
    freshness.release_evaluator_lock(lock, token="bbb")
    assert not lock.exists()


def test_release_without_a_token_works_as_before(tmp_path: Path):
    lock = tmp_path / "e.lock"
    assert freshness.acquire_evaluator_lock(lock)
    freshness.release_evaluator_lock(lock)
    assert not lock.exists()
    freshness.release_evaluator_lock(lock)  # a missing lock is not an error


def test_a_lock_that_holds_no_token_is_not_removed_by_a_release_that_has_one(tmp_path: Path):
    lock = tmp_path / "e.lock"
    assert freshness.acquire_evaluator_lock(lock)  # no token written
    freshness.release_evaluator_lock(lock, token="zzz")
    assert lock.exists()


def test_a_crashed_evaluators_stale_lock_is_still_reclaimed(tmp_path: Path):
    lock = tmp_path / "e.lock"
    assert freshness.acquire_evaluator_lock(lock, token="dead")
    old = time.time() - TTL - 5
    os.utime(lock, (old, old))
    assert freshness.acquire_evaluator_lock(lock, token="new")
    assert "new" in lock.read_text(encoding="utf-8")
    assert not freshness.acquire_evaluator_lock(lock, token="third")  # fresh: held


def test_acquire_still_returns_a_bool(tmp_path: Path):
    lock = tmp_path / "e.lock"
    assert freshness.acquire_evaluator_lock(lock, token="x") is True
    assert freshness.acquire_evaluator_lock(lock, token="y") is False


# -- the guard file --
def test_the_guard_is_never_deleted_and_is_not_session_state(tmp_path: Path):
    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g_root")
    lock = freshness.evaluator_lock_path(store, "s1")
    assert freshness.acquire_evaluator_lock(lock, token="t")
    freshness.release_evaluator_lock(lock, token="t")
    guard = Path(str(lock) + ".guard")
    assert guard.exists()  # kept, so a waiter never holds a flock on a deleted file
    assert [s.session_id for s in store.all_states()] == ["s1"]


def test_without_fcntl_the_behaviour_is_todays(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(freshness, "fcntl", None)
    lock = tmp_path / "e.lock"
    assert freshness.acquire_evaluator_lock(lock, token="a")
    assert not freshness.acquire_evaluator_lock(lock, token="b")
    freshness.release_evaluator_lock(lock, token="a")
    assert not lock.exists()
    assert not Path(str(lock) + ".guard").exists()  # nothing to guard with


def test_the_guard_is_not_held_while_the_evaluator_runs(tmp_path: Path):
    """After acquire returns, another acquirer reaches its own answer at once (False: held)."""
    lock = tmp_path / "e.lock"
    assert freshness.acquire_evaluator_lock(lock, token="a")
    done: list[bool] = []
    t = threading.Thread(target=lambda: done.append(freshness.acquire_evaluator_lock(lock)))
    t.start()
    t.join(timeout=2.0)
    assert not t.is_alive() and done == [False]


# -- the hook and the evaluator --
def test_the_hook_hands_the_token_to_the_evaluator_through_the_env(tmp_path: Path, monkeypatch):
    paths = _make_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    store = _session_store(paths)
    _seed_reads(store, NUDGE_MIN_READS)
    seen: list[dict[str, str]] = []

    def spawn(session_id: str, transcript: str, env: dict[str, str]) -> None:
        seen.append(env)

    freshness.run_stop_hook(_hook_stdin(), env=_env(paths), spawn_fn=spawn)
    token = seen[0][freshness.EVALUATOR_LOCK_TOKEN_ENV]
    lock = freshness.evaluator_lock_path(store, _SESSION_ID)
    assert token and token in lock.read_text(encoding="utf-8")


def test_a_failed_spawn_releases_only_its_own_lock(tmp_path: Path, monkeypatch):
    paths = _make_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    store = _session_store(paths)
    _seed_reads(store, NUDGE_MIN_READS)

    def boom(session_id: str, transcript: str, env: dict[str, str]) -> None:
        raise OSError("no exec")

    freshness.run_stop_hook(_hook_stdin(), env=_env(paths), spawn_fn=boom)
    assert not freshness.evaluator_lock_path(store, _SESSION_ID).exists()


def test_the_spawn_stub_still_takes_three_arguments(tmp_path: Path, monkeypatch):
    paths = _make_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    _seed_reads(_session_store(paths), NUDGE_MIN_READS)
    spawns = _Spawns()
    freshness.run_stop_hook(_hook_stdin(), env=_env(paths), spawn_fn=spawns)
    assert len(spawns.calls) == 1


def test_an_evaluator_releases_its_own_lock_and_not_a_successors(tmp_path: Path, monkeypatch):
    paths = _make_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    store = _session_store(paths)
    _seed_reads(store, NUDGE_MIN_READS)
    lock = freshness.evaluator_lock_path(store, _SESSION_ID)

    # the evaluator's own lock: released
    assert freshness.acquire_evaluator_lock(lock, token="mine")
    env = {**_env(paths), freshness.EVALUATOR_LOCK_TOKEN_ENV: "mine"}
    freshness.run_evaluator(
        session_id=_SESSION_ID, transcript_path="/tmp/t.jsonl", env=env, draft_fn=lambda _t: None
    )
    assert not lock.exists()

    # a successor holds the lock when a slow evaluator finishes: left in place
    assert freshness.acquire_evaluator_lock(lock, token="successor")
    env = {**_env(paths), freshness.EVALUATOR_LOCK_TOKEN_ENV: "mine"}
    freshness.run_evaluator(
        session_id=_SESSION_ID, transcript_path="/tmp/t.jsonl", env=env, draft_fn=lambda _t: None
    )
    assert lock.exists() and "successor" in lock.read_text(encoding="utf-8")


# -- install.py recognises the guard as Strata's own file ---------------------------------------
def test_a_sessions_folder_is_still_strata_s_after_an_acquire_and_a_release(tmp_path: Path):
    from strata.install import _strata_created_directory

    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g_root")
    lock = freshness.evaluator_lock_path(store, "s1")
    before = _strata_created_directory(tmp_path / "sessions", "sessions")
    assert before
    assert freshness.acquire_evaluator_lock(lock, token="t")
    freshness.release_evaluator_lock(lock, token="t")
    assert Path(str(lock) + ".guard").exists()
    after = _strata_created_directory(tmp_path / "sessions", "sessions")
    assert after
