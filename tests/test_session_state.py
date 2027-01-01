"""Tests for the session-state substrate and the staleness metric (issue #110).

Covers the library layer directly (no MCP server): the atomic per-session state
file, the counter mutations, the cross-process write lock (issue #119), and the
mechanical per-scope staleness metric derived from a constructed record +
receipt fixture.
"""

from __future__ import annotations

import multiprocessing
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from strata import ACCEPTED_DECISIONS
from strata.migrator import run_migrations
from strata.record_store import ContributorRef, RecordStore
from strata.session_state import (
    DEFAULT_STALENESS_WINDOW_DAYS,
    SessionStateStore,
    _last_accepted_contribution_at,
    _parse_ts,
    classify_harness,
    compute_fleet_refresh_pending,
    compute_fleet_staleness,
    compute_refresh_pending,
    compute_scope_staleness,
    compute_writeback_report,
    resolve_agent_session_id,
    session_outcome,
    sessions_dir_for,
    writeback_export_rows,
)

if TYPE_CHECKING:
    from collections.abc import Callable

# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


def _contributor() -> ContributorRef:
    return ContributorRef(
        scope_id="g_backend",
        skill="strata-developer",
        session_id="sess_x",
        ts="2026-05-30T00:00:00+00:00",
    )


def _record_store(tmp_path: Path) -> RecordStore:
    db_path = str(tmp_path / "strata.db")
    run_migrations(db_path)
    return RecordStore(db_path)


def _accept(rs: RecordStore, scope_id: str, content: str) -> str:
    """Append an accepted contribution to *scope_id*; return its created_at."""
    c = rs.append_contribution(
        scope_id=scope_id,
        content=content,
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=_contributor(),
    )
    rs.record_judgment(
        contribution_id=c.id, decision="accept_as_context", judged_by="scope-manager"
    )
    return c.created_at


def _parse(raw: str) -> datetime:
    parsed = datetime.fromisoformat(raw)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


# ---------------------------------------------------------------------------
# sessions_dir_for
# ---------------------------------------------------------------------------


def test_sessions_dir_is_sibling_of_summaries() -> None:
    """The sessions dir lands beside the summaries dir under the runtime area."""
    assert sessions_dir_for("/proj/.strata/summaries") == Path("/proj/.strata/sessions")
    assert sessions_dir_for("./summaries") == Path("sessions")


# ---------------------------------------------------------------------------
# resolve_agent_session_id — shared deterministic fallback (issue #112 gap:
# the MCP server and the freshness Stop hook must land on the identical
# session id from an identical environment, with no IPC).
# ---------------------------------------------------------------------------


def test_resolve_agent_session_id_explicit_value_used_verbatim() -> None:
    """An explicit STRATA_AGENT_SESSION_ID is returned unchanged."""
    env = {"STRATA_AGENT_SESSION_ID": "my-session"}
    assert resolve_agent_session_id(env) == "my-session"


def test_resolve_agent_session_id_falls_back_when_unset(monkeypatch) -> None:
    """Unset STRATA_AGENT_SESSION_ID resolves to the deterministic
    sess_auto_<parent pid> fallback, not an empty string."""
    monkeypatch.setattr("os.getppid", lambda: 4242)
    resolved = resolve_agent_session_id({})
    assert resolved == "sess_auto_4242"


def test_resolve_agent_session_id_treats_empty_string_as_unset(monkeypatch) -> None:
    """Empty string counts as unset everywhere (Codex writes literal empty
    env values into its config) — falls through to the same fallback as an
    absent var, never an empty-string session id."""
    monkeypatch.setattr("os.getppid", lambda: 4242)
    env = {"STRATA_AGENT_SESSION_ID": ""}
    resolved = resolve_agent_session_id(env)
    assert resolved == "sess_auto_4242"
    assert resolved != ""


def test_resolve_agent_session_id_deterministic_for_same_ppid(monkeypatch) -> None:
    """Two independent calls (standing in for the MCP server process and the
    freshness Stop hook process) with the same parent pid land on the exact
    same fallback id — the pairing the whole design depends on."""
    monkeypatch.setattr("os.getppid", lambda: 9999)
    mcp_side = resolve_agent_session_id({})
    hook_side = resolve_agent_session_id({})
    assert mcp_side == hook_side == "sess_auto_9999"


def test_resolve_agent_session_id_defaults_to_os_environ(monkeypatch) -> None:
    """With no env argument, os.environ is read (the real-process default)."""
    monkeypatch.setenv("STRATA_AGENT_SESSION_ID", "from-environ")
    assert resolve_agent_session_id() == "from-environ"


# ---------------------------------------------------------------------------
# SessionStateStore — counters + atomic write
# ---------------------------------------------------------------------------


def test_record_read_increments_and_persists(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g_arch")
    store.record_read("s1", "g_arch")
    store.record_read("s1", "g_backend")

    state = store.read("s1")
    assert state is not None
    assert state.reads == 3
    assert state.reads_by_scope["g_arch"].count == 2
    assert state.reads_by_scope["g_backend"].count == 1
    assert state.updated_at != ""


def test_record_read_stores_and_updates_the_watermark(tmp_path: Path) -> None:
    """#234: watermark stored on first read, overwritten on the next one;
    omitting it (the old call shape) leaves it None, never an error."""
    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g_arch", watermark="w1")
    state = store.read("s1")
    assert state is not None
    assert state.reads_by_scope["g_arch"].watermark == "w1"

    store.record_read("s1", "g_arch", watermark="w2")
    state = store.read("s1")
    assert state is not None
    assert state.reads_by_scope["g_arch"].watermark == "w2"

    store.record_read("s1", "g_arch")
    state = store.read("s1")
    assert state is not None
    assert state.reads_by_scope["g_arch"].watermark is None


def test_an_old_state_file_without_watermark_still_loads(tmp_path: Path) -> None:
    """#234 §6: a pre-#234 state file (no `watermark` key on its receipts) is
    still valid — the field defaults to None rather than failing to parse."""
    import json

    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir(parents=True)
    old_shape = {
        "session_id": "s1",
        "reads": 1,
        "reads_by_scope": {"g_arch": {"count": 1, "last_read_at": "2026-01-01T00:00:00+00:00"}},
    }
    (sessions_dir / "s1.json").write_text(json.dumps(old_shape), encoding="utf-8")

    store = SessionStateStore(sessions_dir)
    state = store.read("s1")
    assert state is not None
    assert state.reads_by_scope["g_arch"].watermark is None


def test_advance_watermark_if_matched_advances_on_a_match(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g_arch", watermark="w1")

    result = store.advance_watermark_if_matched(
        "s1", "g_arch", expected_before="w1", new_after="w2"
    )
    assert result is not None
    assert result.reads_by_scope["g_arch"].watermark == "w2"


def test_advance_watermark_if_matched_is_a_no_op_on_a_mismatch(tmp_path: Path) -> None:
    """Something else moved the scope first — the receipt is left as is."""
    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g_arch", watermark="w1")

    result = store.advance_watermark_if_matched(
        "s1", "g_arch", expected_before="w_stale", new_after="w2"
    )
    assert result is None
    state = store.read("s1")
    assert state is not None
    assert state.reads_by_scope["g_arch"].watermark == "w1"


def test_advance_watermark_if_matched_is_a_no_op_with_no_receipt(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    result = store.advance_watermark_if_matched(
        "s1", "g_arch", expected_before="w1", new_after="w2"
    )
    assert result is None


def test_advance_watermark_if_matched_is_a_no_op_with_no_expected_before(tmp_path: Path) -> None:
    """expected_before=None means the watermark could not be computed at
    write time — never a basis to advance anything."""
    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g_arch", watermark="w1")
    result = store.advance_watermark_if_matched(
        "s1", "g_arch", expected_before=None, new_after="w2"
    )
    assert result is None
    state = store.read("s1")
    assert state is not None
    assert state.reads_by_scope["g_arch"].watermark == "w1"


def test_record_contribution_and_decline(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_contribution("s1")
    store.record_decline("s1")
    store.record_decline("s1")

    state = store.read("s1")
    assert state is not None
    assert state.contributions == 1
    assert state.declines == 2
    assert state.reads == 0


# ---------------------------------------------------------------------------
# Harness recording — M1: the session state says which harness the session ran
# in (claude-code / codex / unknown), derived from the MCP client's own
# initialize handshake, so the write-back rate can be split by harness.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("client_name", "expected"),
    [
        ("codex-mcp-client", "codex"),  # verified: codex-cli 0.153.4 clientInfo.name
        ("claude-code", "claude-code"),
        ("Claude Code", "claude-code"),
        ("some-other-client", "unknown"),
        ("", "unknown"),
        (None, "unknown"),
    ],
)
def test_classify_harness(client_name: str | None, expected: str) -> None:
    assert classify_harness(client_name) == expected


def test_harness_is_recorded_on_first_write_and_survives_later_writes(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g_arch", harness="codex")
    store.record_contribution("s1", harness="codex")
    store.record_decline("s1")  # no harness given: must not erase it

    state = store.read("s1")
    assert state is not None
    assert state.harness == "codex"


def test_harness_unknown_is_upgraded_but_a_known_harness_is_never_overwritten(
    tmp_path: Path,
) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g_arch", harness="unknown")
    store.record_read("s1", "g_arch", harness="codex")
    store.record_read("s1", "g_arch", harness="claude-code")

    state = store.read("s1")
    assert state is not None
    assert state.harness == "codex"


def test_session_state_written_before_harness_existed_loads_with_empty_harness(
    tmp_path: Path,
) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    (sessions / "old.json").write_text(
        '{"session_id": "old", "reads": 2, "contributions": 1, "declines": 0,'
        ' "reads_by_scope": {}, "updated_at": "2026-09-01T00:00:00+00:00"}',
        encoding="utf-8",
    )
    state = SessionStateStore(sessions).read("old")
    assert state is not None
    assert state.harness == ""


def test_write_is_atomic_no_tmp_left_behind(tmp_path: Path) -> None:
    """After a write only the final JSON file (+ its lock file) exists; no .tmp."""
    sessions = tmp_path / "sessions"
    store = SessionStateStore(sessions)
    store.record_read("s1", "g_arch")

    files = sorted(p.name for p in sessions.iterdir())
    # The advisory lock file (issue #119) is expected alongside the state file;
    # the .tmp sibling of the atomic write is not.
    assert not any(name.endswith(".tmp") for name in files)
    assert "s1.json" in files
    # The file is valid JSON that round-trips through the model.
    assert store.read("s1") is not None


def test_lock_file_is_excluded_from_the_state_scan(tmp_path: Path) -> None:
    """The lock file must not be mistaken for a session state file."""
    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g_arch")

    assert store.lock_path_for("s1").name == "s1.json.lock"
    assert [s.session_id for s in store.all_states()] == ["s1"]


def test_read_missing_or_corrupt_returns_none(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    assert store.read("nope") is None

    corrupt = store.path_for("bad")
    corrupt.write_text("{not json", encoding="utf-8")
    assert store.read("bad") is None
    # A corrupt file is also skipped by the bulk scan rather than raising.
    assert store.all_states() == []


# ---------------------------------------------------------------------------
# Cross-process write lock (issue #119)
# ---------------------------------------------------------------------------

# Sized so a lost update is near-certain without the lock: each iteration is two
# full read-modify-write cycles on the same file, so four processes spend almost
# all of their time inside the window the lock closes.
_HAMMER_PROCESSES = 4
_HAMMER_ITERATIONS = 60


def _hammer_session_state(sessions_dir: str, session_id: str, iterations: int) -> None:
    """Increment ``reads`` and ``declines`` *iterations* times from this process.

    Module-level (not a closure) so it survives being handed to a child process,
    and it builds its own store: each writer is a separate process with its own
    interpreter state, exactly like the MCP server and the detached evaluator.
    """
    store = SessionStateStore(sessions_dir)
    for _ in range(iterations):
        store.record_read(session_id, "g_arch")
        store.record_decline(session_id)


@pytest.mark.skipif(
    "fork" not in multiprocessing.get_all_start_methods(),
    reason="needs fork to run the writers as real processes; the lock is a no-op there anyway",
)
def test_concurrent_processes_lose_no_increments(tmp_path: Path) -> None:
    """Two writing PROCESSES end with the exact sum of their increments (issue #119).

    The regression this pins: ``SessionStateStore`` read-modify-writes the whole
    file, and since #112 the MCP server and the detached background evaluator do
    it concurrently. ``os.replace`` makes each write atomic, so the file is never
    torn — but without a lock the loser of a race writes a state it read *before*
    the winner's increment, and that increment is gone. Threads would not prove
    it: the GIL is not what is missing, cross-process serialization is.
    """
    sessions = tmp_path / "sessions"
    ctx = multiprocessing.get_context("fork")
    workers = [
        ctx.Process(
            target=_hammer_session_state,
            args=(str(sessions), "s_race", _HAMMER_ITERATIONS),
        )
        for _ in range(_HAMMER_PROCESSES)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=60)

    assert [w.exitcode for w in workers] == [0] * _HAMMER_PROCESSES

    expected = _HAMMER_PROCESSES * _HAMMER_ITERATIONS
    state = SessionStateStore(sessions).read("s_race")
    assert state is not None
    assert state.reads == expected
    assert state.declines == expected
    assert state.reads_by_scope["g_arch"].count == expected


# ---------------------------------------------------------------------------
# Staleness metric
# ---------------------------------------------------------------------------


def test_metric_counts_sessions_reading_after_last_contribution(tmp_path: Path) -> None:
    """N sessions that read a scope after its last accepted contribution are counted.

    Also exercises the timestamp normalization: the contribution's created_at is
    the naive ``datetime('now')`` DB format while the receipts are tz-aware ISO.
    """
    rs = _record_store(tmp_path)
    contrib_at = _parse(_accept(rs, "g_x", "v1"))

    store = SessionStateStore(tmp_path / "sessions")
    # Three sessions read AFTER the contribution; one read BEFORE it.
    store.record_read("after1", "g_x", now=contrib_at + timedelta(hours=1))
    store.record_read("after2", "g_x", now=contrib_at + timedelta(hours=2))
    store.record_read("after3", "g_x", now=contrib_at + timedelta(hours=3))
    store.record_read("before", "g_x", now=contrib_at - timedelta(hours=1))

    metric = compute_scope_staleness(
        "g_x",
        record_store=rs,
        session_store=store,
        now=contrib_at + timedelta(hours=4),
    )
    assert metric.reads_since_last_contribution == 3
    assert metric.last_accepted_contribution_at is not None
    rs.close()


def test_metric_no_accepted_contribution_counts_windowed_reads(tmp_path: Path) -> None:
    """With no accepted contribution, every read within the window counts."""
    rs = _record_store(tmp_path)
    # A DECLINED contribution must NOT count as the last accepted one.
    c = rs.append_contribution(
        scope_id="g_x",
        content="junk",
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=_contributor(),
    )
    rs.record_judgment(contribution_id=c.id, decision="decline", judged_by="scope-manager")

    now = datetime.now(UTC)
    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("in_window", "g_x", now=now - timedelta(days=1))
    store.record_read("out_of_window", "g_x", now=now - timedelta(days=90))

    metric = compute_scope_staleness(
        "g_x", record_store=rs, session_store=store, window_days=30, now=now
    )
    assert metric.last_accepted_contribution_at is None
    assert metric.reads_since_last_contribution == 1  # the 90-day-old read is excluded
    rs.close()


def test_metric_window_bounds_reads_even_after_contribution(tmp_path: Path) -> None:
    """A read after the last contribution but outside the window is excluded."""
    rs = _record_store(tmp_path)
    contrib_at = _parse(_accept(rs, "g_x", "v1"))

    store = SessionStateStore(tmp_path / "sessions")
    # Read is after the contribution but 100 days before 'now' — outside a 30d window.
    now = contrib_at + timedelta(days=100)
    store.record_read("stale", "g_x", now=contrib_at + timedelta(hours=1))

    metric = compute_scope_staleness(
        "g_x", record_store=rs, session_store=store, window_days=30, now=now
    )
    assert metric.reads_since_last_contribution == 0
    rs.close()


def test_compute_fleet_staleness_preserves_order_and_default_window(tmp_path: Path) -> None:
    rs = _record_store(tmp_path)
    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g_a")

    metrics = compute_fleet_staleness(["g_a", "g_b"], record_store=rs, session_store=store)
    assert [m.scope_id for m in metrics] == ["g_a", "g_b"]
    assert metrics[0].window_days == DEFAULT_STALENESS_WINDOW_DAYS
    assert metrics[0].reads_since_last_contribution == 1
    assert metrics[1].reads_since_last_contribution == 0
    rs.close()


# ---------------------------------------------------------------------------
# Last accepted contribution — bounded query vs. the whole-record scan
# ---------------------------------------------------------------------------


def _append(rs: RecordStore, scope_id: str, content: str) -> str:
    """Append an unjudged contribution to *scope_id*; return its id."""
    return rs.append_contribution(
        scope_id=scope_id,
        content=content,
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=_contributor(),
    ).id


def _set_created_at(db_path: str, contribution_id: str, created_at: str) -> None:
    """Force a contribution's record timestamp.

    ``contributions.created_at`` defaults to ``datetime('now')``, so appends
    inside one test are seconds apart at best — a fixture that needs a chosen
    order, or a deliberate same-second tie, has to write the column.
    """
    conn = sqlite3.connect(db_path)
    conn.execute(
        "UPDATE contributions SET created_at = ? WHERE id = ?", (created_at, contribution_id)
    )
    conn.commit()
    conn.close()


def _legacy_last_accepted_contribution_at(
    scope_id: str, *, record_store: RecordStore
) -> tuple[str | None, datetime | None]:
    """The superseded whole-record scan, kept as the equivalence oracle.

    Pulls every contribution and every judgment for the scope and picks the
    newest accepted one in Python — what
    :func:`strata.session_state._last_accepted_contribution_at` did before the
    record grew a bounded query for it.
    """
    accepted = ACCEPTED_DECISIONS
    contributions = record_store.list_contributions(scope_id=scope_id)
    judgments = {j.contribution_id: j for j in record_store.list_judgments(scope_id=scope_id)}

    latest_raw: str | None = None
    latest_parsed: datetime | None = None
    for contribution in contributions:
        judgment = judgments.get(contribution.id)
        if judgment is None or judgment.decision not in accepted:
            continue
        parsed = _parse_ts(contribution.created_at)
        if parsed is None:
            continue
        if latest_parsed is None or parsed > latest_parsed:
            latest_parsed = parsed
            latest_raw = contribution.created_at
    return latest_raw, latest_parsed


def _case_no_contributions(rs: RecordStore, db_path: str) -> str | None:
    """A scope whose record is empty."""
    return None


def _case_no_judgments(rs: RecordStore, db_path: str) -> str | None:
    """Contributions that carry no verdict at all — pending, not accepted."""
    _append(rs, "g_x", "awaiting judgment")
    _append(rs, "g_x", "also awaiting judgment")
    return None


def _case_declined_only(rs: RecordStore, db_path: str) -> str | None:
    """Every contribution declined — a decline is not an acceptance."""
    for content in ("junk", "more junk"):
        cid = _append(rs, "g_x", content)
        rs.record_judgment(contribution_id=cid, decision="decline", judged_by="scope-manager")
    return None


def _case_accepted_then_declined(rs: RecordStore, db_path: str) -> str | None:
    """The newest contribution is declined; the answer is the older accepted one."""
    accepted = _append(rs, "g_x", "accepted")
    _set_created_at(db_path, accepted, "2026-05-01 10:00:00")
    rs.record_judgment(
        contribution_id=accepted, decision="accept_as_directive", judged_by="scope-manager"
    )

    declined = _append(rs, "g_x", "declined later")
    _set_created_at(db_path, declined, "2026-05-02 10:00:00")
    rs.record_judgment(contribution_id=declined, decision="decline", judged_by="scope-manager")

    pending = _append(rs, "g_x", "unjudged, later still")
    _set_created_at(db_path, pending, "2026-05-03 10:00:00")
    return "2026-05-01 10:00:00"


def _case_several_accepted_newest_wins(rs: RecordStore, db_path: str) -> str | None:
    """Several acceptances out of insertion order — the newest one wins."""
    for content, created_at in (
        ("middle", "2026-05-02 10:00:00"),
        ("newest", "2026-05-03 10:00:00"),
        ("oldest", "2026-05-01 10:00:00"),
    ):
        cid = _append(rs, "g_x", content)
        _set_created_at(db_path, cid, created_at)
        rs.record_judgment(
            contribution_id=cid, decision="accept_as_context", judged_by="scope-manager"
        )
    return "2026-05-03 10:00:00"


def _case_same_second_tie(rs: RecordStore, db_path: str) -> str | None:
    """Two acceptances sharing one second — the rowid tie-break decides."""
    for content in ("first this second", "second this second"):
        cid = _append(rs, "g_x", content)
        _set_created_at(db_path, cid, "2026-05-04 10:00:00")
        rs.record_judgment(
            contribution_id=cid, decision="accept_as_directive", judged_by="scope-manager"
        )
    return "2026-05-04 10:00:00"


def _case_other_scope_only(rs: RecordStore, db_path: str) -> str | None:
    """An acceptance in a different scope never answers for this one."""
    cid = _append(rs, "g_other", "not this scope")
    rs.record_judgment(contribution_id=cid, decision="accept_as_context", judged_by="scope-manager")
    return None


@pytest.mark.parametrize(
    "build_case",
    [
        _case_no_contributions,
        _case_no_judgments,
        _case_declined_only,
        _case_accepted_then_declined,
        _case_several_accepted_newest_wins,
        _case_same_second_tie,
        _case_other_scope_only,
    ],
    ids=lambda fn: fn.__name__.removeprefix("_case_"),
)
def test_last_accepted_matches_the_whole_record_scan(
    tmp_path: Path, build_case: Callable[[RecordStore, str], str | None]
) -> None:
    """The bounded query answers exactly what the whole-record scan answered.

    The scan is the oracle (:func:`_legacy_last_accepted_contribution_at`); the
    expected timestamp each case names pins the answer down absolutely, so a
    matching pair of wrong implementations still fails.
    """
    db_path = str(tmp_path / "strata.db")
    rs = _record_store(tmp_path)
    expected_raw = build_case(rs, db_path)

    got = _last_accepted_contribution_at("g_x", record_store=rs)

    assert got == _legacy_last_accepted_contribution_at("g_x", record_store=rs)
    assert got[0] == expected_raw
    assert got[1] == (None if expected_raw is None else _parse(expected_raw))
    rs.close()


# ---------------------------------------------------------------------------
# ADR 0014 pin 4 — refresh-pending is NOT a judge outage. compute_refresh_pending
# / compute_fleet_refresh_pending are the one library helper every surface that
# needs the distinction (doctor, the Console) calls, rather than each
# reinventing its own change_events query.
# ---------------------------------------------------------------------------


def _manager_refresh_contribution(rs: RecordStore, scope_id: str) -> str:
    """Append a subject='manager-refresh' contribution and return its id.

    Mirrors ADR 0014 D5: the change event's notice IS this contribution — a
    row must exist before append_change_event's contribution_id FK accepts it.
    """
    c = rs.append_contribution(
        scope_id=scope_id,
        content="input changed",
        proposed_classification="context",
        subject="manager-refresh",
        supersedes=None,
        contributor=_contributor(),
    )
    return c.id


def test_refresh_pending_counts_first_unprocessed_change_events_pin4(tmp_path: Path) -> None:
    """A pin-4 vacuous-pass guard: before asserting anything is NOT an outage,
    first assert the refresh-pending count this scope shows is >= 1 (pin 10)."""
    rs = _record_store(tmp_path)
    contribution_id = _manager_refresh_contribution(rs, "g_x")
    rs.append_change_event(
        change_id="wave_1",
        contribution_id=contribution_id,
        scope_id="g_x",
        item_id="pub_1",
        kind="withdrawn",
    )

    pending = compute_refresh_pending("g_x", record_store=rs)

    assert pending.depth >= 1
    assert pending.depth == 1
    assert pending.oldest_pending_at is not None
    rs.close()


def test_refresh_pending_ignores_other_scopes(tmp_path: Path) -> None:
    """A change event queued for a different scope never inflates this scope's count."""
    rs = _record_store(tmp_path)
    contribution_id = _manager_refresh_contribution(rs, "g_other")
    rs.append_change_event(
        change_id="wave_1",
        contribution_id=contribution_id,
        scope_id="g_other",
        item_id="pub_1",
        kind="withdrawn",
    )

    pending = compute_refresh_pending("g_x", record_store=rs)

    assert pending.depth == 0
    assert pending.oldest_pending_at is None
    rs.close()


def test_refresh_pending_excludes_processed_events(tmp_path: Path) -> None:
    """A processed change event (whatever the refresh's verdict) drops out of the count."""
    rs = _record_store(tmp_path)
    contribution_id = _manager_refresh_contribution(rs, "g_x")
    event = rs.append_change_event(
        change_id="wave_1",
        contribution_id=contribution_id,
        scope_id="g_x",
        item_id="pub_1",
        kind="withdrawn",
    )
    rs.mark_change_event_processed(event.id)

    pending = compute_refresh_pending("g_x", record_store=rs)

    assert pending.depth == 0
    assert pending.oldest_pending_at is None
    rs.close()


def test_refresh_pending_oldest_pending_at_is_the_earliest_unprocessed(tmp_path: Path) -> None:
    """Two unprocessed events for one scope: oldest_pending_at names the earliest."""
    rs = _record_store(tmp_path)
    contribution_id = _manager_refresh_contribution(rs, "g_x")
    first = rs.append_change_event(
        change_id="wave_1",
        contribution_id=contribution_id,
        scope_id="g_x",
        item_id="pub_1",
        kind="withdrawn",
    )
    rs.append_change_event(
        change_id="wave_2",
        contribution_id=contribution_id,
        scope_id="g_x",
        item_id="pub_2",
        kind="published",
    )

    pending = compute_refresh_pending("g_x", record_store=rs)

    assert pending.depth == 2
    assert pending.oldest_pending_at == first.created_at
    rs.close()


def test_refresh_pending_no_events_is_honestly_empty(tmp_path: Path) -> None:
    """A scope with no change events at all: depth 0, oldest_pending_at None."""
    rs = _record_store(tmp_path)

    pending = compute_refresh_pending("g_x", record_store=rs)

    assert pending.depth == 0
    assert pending.oldest_pending_at is None
    rs.close()


def test_compute_fleet_refresh_pending_preserves_order(tmp_path: Path) -> None:
    """compute_fleet_refresh_pending maps compute_refresh_pending over scope_ids in order."""
    rs = _record_store(tmp_path)
    contribution_id = _manager_refresh_contribution(rs, "g_a")
    rs.append_change_event(
        change_id="wave_1",
        contribution_id=contribution_id,
        scope_id="g_a",
        item_id="pub_1",
        kind="withdrawn",
    )

    results = compute_fleet_refresh_pending(["g_a", "g_b"], record_store=rs)

    assert [r.scope_id for r in results] == ["g_a", "g_b"]
    assert results[0].depth == 1
    assert results[1].depth == 0
    rs.close()


# ---------------------------------------------------------------------------
# M2 — the write-back rate: connect records the denominator, every
# strata_contribute call is a submission (any verdict), one outcome per session,
# one aggregation function, an export the evals loader reads.
# ---------------------------------------------------------------------------


def test_record_connect_creates_a_zero_counter_state_with_harness(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_connect("s1", harness="codex", now=datetime(2026, 9, 19, 12, 0, tzinfo=UTC))

    state = store.read("s1")
    assert state is not None
    assert state.harness == "codex"
    assert state.connected_at == "2026-09-19T12:00:00+00:00"
    assert (state.reads, state.contributions, state.submitted, state.declines) == (0, 0, 0, 0)


def test_record_connect_is_idempotent_and_never_resets_counters(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_connect("s1", harness="codex", now=datetime(2026, 9, 19, 12, 0, tzinfo=UTC))
    store.record_submission("s1")
    store.record_connect("s1", harness="codex", now=datetime(2026, 9, 19, 13, 0, tzinfo=UTC))

    state = store.read("s1")
    assert state is not None
    assert state.connected_at == "2026-09-19T12:00:00+00:00"
    assert state.submitted == 1


def test_a_submission_is_counted_apart_from_an_accepted_contribution(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_submission("s1")  # declined: submitted, not accepted
    store.record_submission("s1")
    store.record_contribution("s1")  # one of them was accepted

    state = store.read("s1")
    assert state is not None
    assert (state.submitted, state.contributions) == (2, 1)


def _outcome_of(tmp_path: Path, *acts: str) -> str:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_connect("s", harness="codex")
    for act in acts:
        {
            "submit": store.record_submission,
            "accept": store.record_contribution,
            "closeout": store.record_decline,
        }[act]("s")
    state = store.read("s")
    assert state is not None
    return session_outcome(state)


def test_outcome_silent_when_neither_contributed_nor_closed_out(tmp_path: Path) -> None:
    assert _outcome_of(tmp_path) == "silent"


def test_outcome_closed_out_when_closeout_without_contribute(tmp_path: Path) -> None:
    assert _outcome_of(tmp_path, "closeout") == "closed_out"


def test_outcome_contributed_when_a_contribute_call_was_declined(tmp_path: Path) -> None:
    assert _outcome_of(tmp_path, "submit") == "contributed"


def test_outcome_contribute_then_closeout_is_contributed(tmp_path: Path) -> None:
    assert _outcome_of(tmp_path, "submit", "accept", "closeout") == "contributed"


def test_outcome_of_a_pre_m2_file_with_an_accepted_count_is_contributed() -> None:
    from strata.session_state import SessionState

    legacy = SessionState(session_id="old", contributions=2)  # no `submitted` field
    assert session_outcome(legacy) == "contributed"


def _report_store(tmp_path: Path) -> SessionStateStore:
    return SessionStateStore(tmp_path / "sessions")


def test_report_with_no_sessions_says_so_and_never_a_percentage(tmp_path: Path) -> None:
    report = compute_writeback_report(_report_store(tmp_path), include_open=True)

    assert report.overall.n == 0
    assert report.overall.rate is None
    assert report.overall.rate_text == "no sessions"
    assert [r.harness for r in report.rows] == [
        "claude-code",
        "codex",
        "opencode",
        "agy",
        "unknown",
    ]
    assert all(r.rate is None and r.rate_text == "no sessions" for r in report.rows)
    assert report.include_open is True


def test_report_with_one_contributing_session(tmp_path: Path) -> None:
    store = _report_store(tmp_path)
    store.record_connect("s1", harness="codex")
    store.record_submission("s1")
    store.record_contribution("s1")

    report = compute_writeback_report(store, include_open=True)
    codex = next(r for r in report.rows if r.harness == "codex")

    assert (codex.n, codex.contributed, codex.accepted, codex.closed_out, codex.silent) == (
        1,
        1,
        1,
        0,
        0,
    )
    assert codex.rate == 1.0
    assert (report.overall.n, report.overall.contributed) == (1, 1)
    assert next(r for r in report.rows if r.harness == "claude-code").n == 0


def test_report_splits_by_harness_and_counts_every_outcome(tmp_path: Path) -> None:
    store = _report_store(tmp_path)
    for sid, harness in [("a", "claude-code"), ("b", "claude-code"), ("c", "codex")]:
        store.record_connect(sid, harness=harness)
    store.record_submission("a")  # declined: contributed but not accepted
    store.record_decline("b")  # closed out
    # c stays silent

    report = compute_writeback_report(store, include_open=True)
    cc = next(r for r in report.rows if r.harness == "claude-code")
    cx = next(r for r in report.rows if r.harness == "codex")

    assert (cc.n, cc.contributed, cc.accepted, cc.closed_out, cc.silent) == (2, 1, 0, 1, 0)
    assert cc.rate == 0.5
    assert (cx.n, cx.contributed, cx.silent) == (1, 0, 1)
    assert cx.rate == 0.0
    assert (report.overall.n, report.overall.contributed, report.overall.closed_out) == (3, 1, 1)


def test_pre_m1_files_get_their_own_unrecorded_row(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    (sessions / "old.json").write_text(
        '{"session_id": "old", "reads": 2, "contributions": 1, "declines": 0,'
        ' "reads_by_scope": {}, "updated_at": "2026-09-01T00:00:00+00:00"}',
        encoding="utf-8",
    )
    report = compute_writeback_report(SessionStateStore(sessions), include_open=True)

    unrecorded = next(r for r in report.rows if r.harness == "unrecorded")
    assert (unrecorded.n, unrecorded.contributed) == (1, 1)
    assert next(r for r in report.rows if r.harness == "unknown").n == 0
    assert report.overall.n == 1


def test_report_since_filters_by_connect_time_and_states_the_window(tmp_path: Path) -> None:
    store = _report_store(tmp_path)
    store.record_connect("old", harness="codex", now=datetime(2026, 9, 1, tzinfo=UTC))
    store.record_connect("new", harness="codex", now=datetime(2026, 9, 18, tzinfo=UTC))

    report = compute_writeback_report(store, since="2026-09-10", include_open=True)

    assert report.overall.n == 1
    assert report.since == "2026-09-10"
    assert report.first_session_at == "2026-09-18T00:00:00+00:00"


def test_report_counts_unreadable_session_files_rather_than_hiding_them(tmp_path: Path) -> None:
    store = _report_store(tmp_path)
    store.record_connect("ok", harness="codex")
    (store.sessions_dir / "broken.json").write_text("{not json", encoding="utf-8")

    report = compute_writeback_report(store, include_open=True)

    assert report.overall.n == 1
    assert report.unreadable_files == 1


def test_export_rows_carry_session_harness_outcome_and_accepted_count(tmp_path: Path) -> None:
    store = _report_store(tmp_path)
    store.record_connect("a", harness="codex")
    store.record_submission("a")
    store.record_contribution("a")
    store.record_connect("b", harness="claude-code")

    rows = {r["session_id"]: r for r in writeback_export_rows(store, include_open=True)}

    assert rows["a"] == {
        "session_id": "a",
        "harness": "codex",
        "outcome": "contributed",
        "accepted_count": 1,
    }
    assert rows["b"]["outcome"] == "silent"
    assert rows["b"]["accepted_count"] == 0


# ---------------------------------------------------------------------------
# M3 — ended sessions, rollover, strict flag
# ---------------------------------------------------------------------------

T0 = datetime(2026, 9, 19, 12, 0, tzinfo=UTC)


def test_record_end_stamps_ended_at_for_the_owning_server(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_connect("s1", harness="codex", pid=100, now=T0)

    store.record_end("s1", pid=100, now=T0 + timedelta(minutes=5))

    state = store.read("s1")
    assert state is not None
    assert state.ended_at == (T0 + timedelta(minutes=5)).isoformat()


def test_record_end_from_a_different_server_does_not_touch_the_live_session(
    tmp_path: Path,
) -> None:
    """An old server exiting after a newer one took over the same id must not end
    the newer session."""
    store = SessionStateStore(tmp_path / "sessions")
    store.record_connect("s1", harness="codex", pid=200, now=T0)

    store.record_end("s1", pid=100, now=T0 + timedelta(minutes=5))

    state = store.read("s1")
    assert state is not None
    assert state.ended_at == ""


def test_record_end_is_idempotent(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_connect("s1", harness="codex", pid=100, now=T0)
    store.record_end("s1", pid=100, now=T0 + timedelta(minutes=1))
    store.record_end("s1", pid=100, now=T0 + timedelta(minutes=9))

    state = store.read("s1")
    assert state is not None
    assert state.ended_at == (T0 + timedelta(minutes=1)).isoformat()


def test_a_second_connection_with_the_same_id_archives_the_first_at_rollover(
    tmp_path: Path,
) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_connect("s1", harness="codex", pid=100, now=T0)
    store.record_submission("s1")

    rollover = T0 + timedelta(hours=1)
    store.record_connect("s1", harness="codex", pid=200, now=rollover)

    fresh = store.read("s1")
    assert fresh is not None
    assert (fresh.submitted, fresh.server_pid, fresh.ended_at) == (0, 200, "")
    archived = [s for s in store.scan()[0] if s.ended_at]
    assert len(archived) == 1
    assert archived[0].ended_at == rollover.isoformat()  # ended AT the rollover moment
    assert archived[0].submitted == 1
    assert archived[0].session_id == "s1"


def test_a_repeat_connect_from_the_same_server_is_not_a_rollover(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_connect("s1", harness="codex", pid=100, now=T0)
    store.record_connect("s1", harness="codex", pid=100, now=T0 + timedelta(minutes=1))

    assert len(store.scan()[0]) == 1


def test_two_rollovers_keep_two_archives(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    for pid in (100, 200, 300):
        store.record_connect("s1", harness="codex", pid=pid, now=T0 + timedelta(minutes=pid))

    assert len(store.scan()[0]) == 3


def test_report_covers_ended_sessions_by_default_and_counts_the_open_ones_left_out(
    tmp_path: Path,
) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_connect("done", harness="codex", pid=1, now=T0)
    store.record_end("done", pid=1, now=T0 + timedelta(minutes=1))
    store.record_connect("open", harness="codex", pid=2, now=T0)

    now = T0 + timedelta(minutes=2)
    default = compute_writeback_report(store, now=now)
    everything = compute_writeback_report(store, include_open=True, now=now)

    assert (default.overall.n, default.open_excluded, default.include_open) == (1, 1, False)
    assert (everything.overall.n, everything.open_excluded, everything.include_open) == (
        2,
        0,
        True,
    )


def test_a_session_idle_past_the_window_counts_as_ended(tmp_path: Path) -> None:
    """A killed (SIGKILL) session never stamps ended_at: it counts as ended once its
    last activity is older than the idle window."""
    store = SessionStateStore(tmp_path / "sessions")
    store.record_connect("killed", harness="codex", pid=1, now=T0)

    inside = compute_writeback_report(
        store, idle_window=timedelta(minutes=10), now=T0 + timedelta(minutes=5)
    )
    outside = compute_writeback_report(
        store, idle_window=timedelta(minutes=10), now=T0 + timedelta(minutes=11)
    )

    assert (inside.overall.n, inside.open_excluded) == (0, 1)
    assert (outside.overall.n, outside.open_excluded) == (1, 0)
    assert outside.idle_window_seconds == 600


def test_the_idle_window_is_measured_from_last_activity_not_connect(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_connect("busy", harness="codex", pid=1, now=T0)
    store.record_read("busy", "g", now=T0 + timedelta(minutes=9))

    report = compute_writeback_report(
        store, idle_window=timedelta(minutes=10), now=T0 + timedelta(minutes=12)
    )

    assert (report.overall.n, report.open_excluded) == (0, 1)


def test_report_splits_by_the_strict_flag(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_connect("a", harness="codex", pid=1, strict=True, now=T0)
    store.record_submission("a")
    store.record_connect("b", harness="codex", pid=2, strict=False, now=T0)
    store.record_connect("c", harness="claude-code", pid=3, now=T0)  # strict unrecorded
    for sid in "abc":
        store.record_end(sid, pid={"a": 1, "b": 2, "c": 3}[sid], now=T0 + timedelta(minutes=1))

    report = compute_writeback_report(store, now=T0 + timedelta(minutes=2))

    assert (report.strict_on.n, report.strict_on.contributed) == (1, 1)
    assert (report.strict_on.strict_on, report.strict_off.strict_on) == (1, 0)
    assert (report.strict_off.n, report.strict_off.contributed) == (2, 0)
    codex = next(r for r in report.rows if r.harness == "codex")
    assert (codex.strict_on, codex.n) == (1, 2)


def test_nudge_is_silent_once_a_contribute_call_was_made_whatever_the_verdict(
    tmp_path: Path,
) -> None:
    from strata.session_state import compute_nudge

    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g")
    assert compute_nudge(store.read("s1")) is not None

    store.record_submission("s1")  # declined by the judge: still written back

    assert compute_nudge(store.read("s1")) is None


def test_nudge_names_context_ids_when_given(tmp_path: Path) -> None:
    """ADR 0017 P1b — the nudge names the ids the perspective actually showed, not the
    generic acted-on line, so an agent has something concrete to pass back."""
    from strata.session_state import ACTED_ON_NUDGE_LINE, compute_nudge

    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g")
    nudge = compute_nudge(
        store.read("s1"),
        context_items=[
            {"id": "c_87a9", "label": "release tags use rel-"},
            {"id": "c_ebab", "label": "tests need TZ=UTC"},
        ],
    )
    assert nudge is not None
    assert "c_87a9 (release tags use rel-) and c_ebab (tests need TZ=UTC)" in nudge
    assert "if you acted on one, pass acted_on=<that id> and say what happened" in nudge
    assert ACTED_ON_NUDGE_LINE not in nudge


def test_nudge_falls_back_to_the_generic_line_without_context_items(tmp_path: Path) -> None:
    from strata.session_state import ACTED_ON_NUDGE_LINE, compute_nudge

    store = SessionStateStore(tmp_path / "sessions")
    store.record_read("s1", "g")
    assert ACTED_ON_NUDGE_LINE in compute_nudge(store.read("s1"))
    assert ACTED_ON_NUDGE_LINE in compute_nudge(store.read("s1"), context_items=[])
    assert ACTED_ON_NUDGE_LINE in compute_nudge(store.read("s1"), context_items=None)


def test_render_context_items_clause_joins_by_count() -> None:
    from strata.session_state import _render_context_items_clause

    one = [{"id": "c_1", "label": "a"}]
    two = [{"id": "c_1", "label": "a"}, {"id": "c_2", "label": "b"}]
    three = two + [{"id": "c_3", "label": "c"}]
    assert _render_context_items_clause(one) == "c_1 (a)"
    assert _render_context_items_clause(two) == "c_1 (a) and c_2 (b)"
    assert _render_context_items_clause(three) == "c_1 (a), c_2 (b) and c_3 (c)"


def test_tool_calls_are_counted_and_a_block_snapshots_the_count(tmp_path: Path) -> None:
    store = SessionStateStore(tmp_path / "sessions")
    store.record_tool_call("s1")
    store.record_tool_call("s1")
    store.record_strict_block("s1")
    store.record_tool_call("s1")

    state = store.read("s1")
    assert state is not None
    assert (state.tool_calls, state.strict_blocks, state.tool_calls_at_last_block) == (3, 1, 2)


def _accounted_store(tmp_path: Path) -> SessionStateStore:
    store = SessionStateStore(tmp_path / "sessions")
    for sid in ("contrib", "closed", "silent", "silent2"):
        store.record_connect(sid, harness="codex", pid=1)
    store.record_submission("contrib")
    store.record_decline("closed")
    return store


def test_accounted_for_is_contributed_plus_closed_out(tmp_path: Path) -> None:
    report = compute_writeback_report(_accounted_store(tmp_path), include_open=True)
    codex = next(r for r in report.rows if r.harness == "codex")

    assert (codex.n, codex.contributed, codex.closed_out, codex.silent) == (4, 1, 1, 2)
    assert codex.accounted == 2
    assert codex.accounted_rate == 0.5
    assert codex.accounted_rate_text == "50%"
    assert codex.rate == 0.25  # the launch bar is still contributed / n
    assert report.overall.accounted == 2


def test_accounted_for_says_no_sessions_for_an_empty_row(tmp_path: Path) -> None:
    report = compute_writeback_report(SessionStateStore(tmp_path / "sessions"))

    assert report.overall.accounted_rate is None
    assert report.overall.accounted_rate_text == "no sessions"
