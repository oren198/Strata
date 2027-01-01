"""Turn-boundary contribution Stop-hook and background evaluator (issue #112).

Memory-freshness WP3 — the consumer-side turn-boundary hook built on the #110
counters and #111's mechanical decline. Two cooperating pieces live here:

1. **The Stop hook** (:func:`run_stop_hook`). A Claude Code ``Stop`` hook the
   engine ships and ``strata register`` installs. At each turn end it reads the
   session's #110 asymmetry counters and, when the gate opens (reads past the
   threshold, zero contributions, zero declines), it does NOT block the
   interactive loop: it spawns a DETACHED background evaluator and exits 0
   immediately so the user gets their prompt straight back. When the gate is
   closed it exits 0 doing nothing. It degrades silently (always exit 0, never
   noise) when there is no ``.strata`` project, no session state, no API key, or
   on any error — a broken hook must never break the user's session.

   **Strict mode** (the default since M3; see :func:`strict_enabled`): the hook
   instead BLOCKS the stop once per session with the contribute-or-closeout
   instruction (``{"decision": "block", "reason": ...}``). At most twice: a
   second, blunter block only when no strata call followed the first; never a
   third, so it cannot loop. No evaluator is spawned in strict mode. ``strata register --no-strict``
   (or ``STRATA_FRESHNESS_STRICT=0``) restores the background evaluator.

2. **The background evaluator** (:func:`run_evaluator`). A headless model run
   that reads the session transcript tail (the hook passes ``transcript_path``
   through), decides whether the session produced a memory-worthy outcome, and
   either (a) sends a contribution through the session's own agent identity —
   the same judged library path the MCP server uses, so the scope-manager gates
   admission exactly as always — or (b) records the mechanical decline via
   :meth:`SessionStateStore.record_decline`, with no judge involvement. The
   model call is injectable (``draft_fn``) so tests never touch the network.

Guards (issue #112 deliverable 3): the gate is checked before spawning (never
an evaluator per turn); at most ONE evaluator is in flight per session (a
lockfile beside the session state file, with a stale-lock TTL); the session
counters reset on the evaluator's outcome (a contribution or a mechanical
decline both close the read/contribute asymmetry, so the gate does not re-open
next turn); and ``stop_hook_active`` is always respected.

Only the decline is ever mechanical. The evaluator's contribution always goes
through the normal judged contribute path — this module never writes memory
without judgment (issue #112 hard guardrail).

Vocabulary follows CONTEXT.md: scope, contribution, scope-manager, record,
directive, context.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import secrets
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, TextIO

from strata import memory_settings as _memory_settings
from strata.record_store import verdict_admits
from strata.session_state import (
    NUDGE_MIN_READS,
    SessionStateStore,
    resolve_agent_session_id,
    sessions_dir_for,
    strict_blocks_so_far,
)
from strata.single_line import collapse

if TYPE_CHECKING:
    from strata.session_state import SessionState
    from strata.settings import ResolvedJudge

try:
    import fcntl
except ImportError:  # pragma: no cover — Windows has no fcntl
    # Windows keeps today's behaviour: the evaluator lock is created with ``O_EXCL`` and a stale
    # one is reclaimed by check, unlink and create, without the guard flock below, so two hooks
    # that both see a stale lock can still both win there. Deliberately not emulated with
    # ``msvcrt.locking`` (see ``strata.locks``): a wrong lock is worse than a documented absence.
    fcntl = None  # type: ignore[assignment]

_logger = logging.getLogger("strata.freshness")

# ---------------------------------------------------------------------------
# Policy constants
# ---------------------------------------------------------------------------

#: Default drafting model for the background evaluator. Deliberately cheap — the
#: evaluator runs once per stale session, not per turn (issue #112). Overridable
#: via ``STRATA_EVALUATOR_MODEL``. Distinct from the scope-manager's judge model
#: (``STRATA_MANAGER_MODEL`` / :attr:`Settings.manager_model`): the evaluator
#: only *drafts*; the judge that admits or declines the draft is unchanged.
DEFAULT_EVALUATOR_MODEL = "claude-haiku-4-5-20251001"

#: Env var that overrides the project's strict (blocking) setting: ``1`` forces it
#: on, ``0`` forces the non-blocking background-evaluator mode. Unset defers to the
#: project's ``[freshness] strict`` and then to the default (on).
STRICT_MODE_ENV = "STRATA_FRESHNESS_STRICT"

#: Env var that overrides :data:`DEFAULT_EVALUATOR_MODEL`.
EVALUATOR_MODEL_ENV = "STRATA_EVALUATOR_MODEL"

#: How long (seconds) a one-in-flight evaluator lock is honoured before it is
#: treated as stale and reclaimed. Sized generously above a normal headless
#: evaluator run (one transcript read + one draft call + one judged contribution)
#: so a still-running evaluator is never pre-empted, while a crashed one that
#: left its lock behind is reclaimed on the next turn rather than wedging the
#: session's evaluator forever.
EVALUATOR_LOCK_TTL_SECONDS = 300

#: Bytes of the transcript tail the evaluator reads. The relevant outcomes of a
#: turn live at the end of the transcript; reading a bounded tail keeps the
#: draft call cheap and the token cost predictable.
TRANSCRIPT_TAIL_BYTES = 16_000

#: The instruction the strict-mode block feeds back to the agent. Mirrors the
#: read-time nudge's contribute-or-decline framing (issue #111) so the agent
#: sees one consistent ask.
STRICT_BLOCK_REASON = (
    "This session has read fleet memory but written nothing back to it. Before "
    "finishing, use strata_contribute to write back what you learned, or call "
    "strata_session_closeout(reason) if nothing is worth keeping — so the fleet's "
    "memory reflects what happened, and an empty session stays distinguishable "
    "from a forgotten one."
)


#: The second (and last) strict block: blunter, and only issued when the first
#: reminder was followed by no strata tool call at all.
STRICT_LAST_REMINDER_REASON = (
    "This is the last reminder: this session has read fleet memory and still "
    "written nothing back, and you have not called any strata tool since the last "
    "reminder. Do one of these now, before you finish: use strata_contribute to "
    "write back what you learned, or call strata_session_closeout(reason) if "
    "nothing is worth keeping. You will not be asked again."
)

#: #234 §4b/§9, the READ-side clause: memory this session read has since
#: changed. Said ONCE per session, strict or not — strict mode blocks on it
#: (only if a block remains in the shared budget, §9); default mode only
#: notifies (`systemMessage`, non-blocking). The wording is the same either
#: way, since it names the same fact.
READ_SIDE_MESSAGE_TEMPLATE = (
    "Memory you read has changed since you read it; re-read before acting. "
    "Affected scope(s): {scopes}."
)


def strict_enabled(env: dict[str, str], project_root: Path | None) -> bool:
    """Whether strict (blocking) Stop-hook enforcement is on for this session.

    Strict is the default. Precedence: ``STRATA_FRESHNESS_STRICT`` set to ``1`` or
    ``0`` wins; otherwise the project's ``[freshness] strict`` setting in
    ``.strata/config.toml`` (``strata register --no-strict`` writes ``false``);
    otherwise ON for a registered project. With no project (the env-var dev flow)
    there is no hook to enforce, so it is off.
    """
    override = env.get(STRICT_MODE_ENV)
    if override in ("0", "1"):
        return override == "1"
    if project_root is None:
        return False
    from strata.project_config import read_freshness_strict  # noqa: PLC0415

    configured = read_freshness_strict(project_root)
    return True if configured is None else configured


# ---------------------------------------------------------------------------
# Hook stdin
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HookInput:
    """The fields the Stop hook consumes from Claude Code's stdin payload.

    ``session_id`` and ``transcript_path`` are Claude Code's own values; the
    Strata session state file is keyed separately by ``STRATA_AGENT_SESSION_ID``
    (resolved from the environment, matching the MCP server), so the two ids may
    differ and only ``transcript_path`` and ``stop_hook_active`` are load-bearing
    here.
    """

    session_id: str
    transcript_path: str
    stop_hook_active: bool


def parse_hook_input(stdin_text: str) -> HookInput | None:
    """Parse the Stop hook's stdin JSON, or ``None`` when it is unusable.

    Silent (``None``) on any malformed input — the hook degrades to a no-op
    rather than raising, so a payload-shape change in the harness can never break
    the user's session.
    """
    try:
        data = json.loads(stdin_text)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    return HookInput(
        session_id=str(data.get("session_id", "")),
        transcript_path=str(data.get("transcript_path", "")),
        stop_hook_active=bool(data.get("stop_hook_active", False)),
    )


# ---------------------------------------------------------------------------
# The gate (reuses the #110 thresholds so hook and read-time nudge never drift)
# ---------------------------------------------------------------------------


def gate_open(state: SessionState | None) -> bool:
    """Return whether the freshness gate is open for a session's counters.

    Open — the session has consumed memory without giving anything back — iff
    the session has read at least :data:`~strata.session_state.NUDGE_MIN_READS`
    times with no write-back: no ``strata_contribute`` call (any verdict) and no
    closeout. Any of those (the asymmetry's release valve, issue #109) closes it.

    Identical in shape to the read-time nudge's fire condition
    (:func:`strata.session_state.compute_nudge`), reusing the same threshold
    constant so the turn-boundary hook and the read-time nudge can never fire on
    different criteria.
    """
    if state is None:
        return False
    if state.contributions > 0 or state.submitted > 0 or state.declines > 0:
        return False
    return state.reads >= NUDGE_MIN_READS


def _read_side_stale_scopes(state: SessionState | None, env: dict[str, str]) -> list[str]:
    """#234 §9, the read-side clause: scope ids this session read whose
    perspective has since moved — ``[]`` on any failure or when there is
    nothing to check (no state, no watermarked receipt, already notified
    this session). Loads the fleet/record/summary stores only when a
    watermark is actually present to compare, so the common no-op case (no
    #234 receipts yet, or already notified) stays as cheap as every other
    silent-degrade path in this hook.
    """
    if state is None or state.read_signal_notified:
        return []
    if not any(receipt.watermark is not None for receipt in state.reads_by_scope.values()):
        return []
    try:
        from strata.fleet_config import FleetConfig  # noqa: PLC0415
        from strata.operator import read_operator_layer  # noqa: PLC0415
        from strata.perspective import perspective_changed_since  # noqa: PLC0415
        from strata.project_config import resolve_storage_paths  # noqa: PLC0415
        from strata.record_store import RecordStore  # noqa: PLC0415
        from strata.summary_store import SummaryStore  # noqa: PLC0415

        paths = resolve_storage_paths()
        fleet = FleetConfig.load(Path(paths.fleet_yaml_path))
        summary_store = SummaryStore(paths.summaries_dir)
        with RecordStore(paths.db_path) as record_store:
            stale: list[str] = []
            for scope_id, receipt in state.reads_by_scope.items():
                if receipt.watermark is None or fleet.get_scope(scope_id) is None:
                    continue
                try:
                    if perspective_changed_since(
                        receipt.watermark,
                        scope_id,
                        fleet=fleet,
                        summary_store=summary_store,
                        operator_reader=lambda s: read_operator_layer(
                            s, summaries_dir=paths.summaries_dir
                        ),
                        change_event_reader=lambda s: record_store.list_change_events(scope_id=s),
                    ):
                        stale.append(scope_id)
                except Exception:  # noqa: BLE001 — one scope's failure skips it, never raises
                    continue
            return sorted(stale)
    except Exception as exc:  # noqa: BLE001 — hook must never raise
        _logger.debug("freshness hook: cannot compute read-side staleness: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Session-context resolution
# ---------------------------------------------------------------------------


def resolve_project_root() -> Path | None:
    """The registered project root the hook runs in, or ``None`` (best effort)."""
    try:
        from strata.project_config import resolve_storage_paths  # noqa: PLC0415

        paths = resolve_storage_paths()
        return paths.project_root if paths.source == "project" else None
    except Exception:  # noqa: BLE001 — hook must never raise
        return None


def resolve_session_store(env: dict[str, str]) -> SessionStateStore | None:
    """Resolve the per-session state store for the current project, or ``None``.

    Returns ``None`` (hook degrades to a no-op) when there is no ``.strata``
    project discoverable from the cwd, or when resolution fails for any reason —
    the same best-effort discipline the MCP server's read receipts use.
    """
    try:
        from strata.project_config import resolve_storage_paths  # noqa: PLC0415

        paths = resolve_storage_paths()
        if paths.source != "project":
            # No .strata/config.toml — the env-var dev flow has no stable place a
            # detached hook can find the session file; degrade silently.
            return None
        return SessionStateStore(sessions_dir_for(paths.summaries_dir))
    except Exception as exc:  # noqa: BLE001 — hook must never raise
        _logger.debug("freshness hook: cannot resolve session store: %s", exc)
        return None


#: How many ancestors above the hook's own parent to try when looking for the
#: session. One intermediate shell is what Claude Code adds; a few more cover a
#: wrapper script or two without wandering up into the user's terminal.
_MAX_ANCESTOR_HOPS = 4


def _parent_pid(pid: int) -> int | None:
    """Return *pid*'s parent pid, or ``None`` when it cannot be read.

    ``/proc`` where it exists (Linux); ``ps`` elsewhere (macOS). Best effort: the
    hook must never raise.
    """
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        # "<pid> (<comm>) <state> <ppid> ..." — comm may contain spaces/parens.
        return int(stat.rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        pass
    try:
        result = subprocess.run(  # noqa: S603
            ["ps", "-o", "ppid=", "-p", str(pid)],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        return int(result.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _strata_session_id(env: dict[str, str], store: SessionStateStore | None = None) -> str:
    """Return the session id the #110 state file is keyed by.

    The MCP server keys session state by ``STRATA_AGENT_SESSION_ID``, or the
    deterministic fallback ``sess_auto_<parent pid>`` when unset or empty — see
    :func:`strata.session_state.resolve_agent_session_id`. An explicit id is used
    as-is. For the fallback, the hook's own parent is only the server's parent if
    the harness runs the hook directly: Codex does (verified), but Claude Code runs
    it as ``/bin/sh -c 'sh <script>'`` and that outer shell survives, so the hook's
    parent is the shell and not the ``claude`` process the MCP server hangs off
    (found live in M3). So with a *store*, walk up the hook's ancestors and take
    the nearest one that has a session record; when none does, fall back to the
    plain parent-pid id.
    """
    explicit = collapse(env.get("STRATA_AGENT_SESSION_ID", ""))
    if explicit or store is None:
        return resolve_agent_session_id(env)
    pid: int | None = os.getppid()
    for _ in range(_MAX_ANCESTOR_HOPS + 1):
        if pid is None or pid <= 1:
            break
        candidate = f"sess_auto_{pid}"
        if store.read(candidate) is not None:
            return candidate
        pid = _parent_pid(pid)
    return resolve_agent_session_id(env)


# ---------------------------------------------------------------------------
# One-in-flight evaluator lock
# ---------------------------------------------------------------------------


def evaluator_lock_path(store: SessionStateStore, session_id: str) -> Path:
    """Return the lockfile path guarding *session_id*'s evaluator.

    Placed beside the session state file (``<sid>.json.eval.lock``) so it shares
    the session's runtime directory and never collides with the ``*.json`` state
    files :meth:`SessionStateStore.all_states` scans.
    """
    return Path(str(store.path_for(session_id)) + ".eval.lock")


#: The env var through which the hook hands its lock token to the detached evaluator, which
#: releases the lock only if the file still holds that token.
EVALUATOR_LOCK_TOKEN_ENV = "STRATA_EVALUATOR_LOCK_TOKEN"


@contextlib.contextmanager
def _lock_guard(lock_path: Path):  # noqa: ANN202
    """An exclusive flock on ``<lock>.guard``, held only for the few file operations of an
    acquire or a release, never while an evaluator runs. The guard file is never deleted, so
    a waiter can never hold a flock on a file another process has unlinked. Without ``fcntl``
    (Windows) there is no guard: today's behaviour, see the import above."""
    if fcntl is None:
        yield
        return
    guard = Path(str(lock_path) + ".guard")
    guard.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(guard, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)  # closing the descriptor releases the flock


def acquire_evaluator_lock(
    lock_path: Path,
    *,
    now: float | None = None,
    ttl_seconds: int = EVALUATOR_LOCK_TTL_SECONDS,
    token: str | None = None,
) -> bool:
    """Atomically acquire the one-in-flight evaluator lock.

    Returns ``True`` when this caller now holds the lock, ``False`` when a fresh
    lock is already held by another evaluator. A lock older than *ttl_seconds*
    is treated as stale (a crashed evaluator that never released it) and
    reclaimed: removed and re-created under this caller.

    The whole check, unlink and create runs under an exclusive flock on
    ``<lock>.guard``, and the lock's age is read again inside it, so two hooks that both
    saw a stale lock cannot both win: the second reads the first's fresh lock and returns
    ``False``. The create still uses ``O_CREAT | O_EXCL``. Without ``fcntl`` (Windows) there is
    no guard and today's behaviour stays.

    *token*, when given, is written into the lock file; :func:`release_evaluator_lock` with
    that token removes the file only while it still holds it, so an evaluator that outlived
    the TTL cannot remove its successor's lock.
    """
    now = time.time() if now is None else now
    with _lock_guard(lock_path):
        try:
            return _create_lock(lock_path, now, token)
        except FileExistsError:
            pass

        # A lock already exists — reclaim it only if it is older than the TTL.
        try:
            age = now - lock_path.stat().st_mtime
        except OSError:
            return False
        if age < ttl_seconds:
            return False
        try:
            lock_path.unlink()
        except OSError:
            return False
        try:
            return _create_lock(lock_path, now, token)
        except FileExistsError:
            # Another turn-end reclaimed it first; treat as held.
            return False


def _create_lock(lock_path: Path, now: float, token: str | None = None) -> bool:
    """Create *lock_path* exclusively, writing pid+timestamp (and the token, on a second line).
    Raises on collision."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    try:
        body = f"{os.getpid()} {now}\n" + (f"{token}\n" if token else "")
        os.write(fd, body.encode())
    finally:
        os.close(fd)
    return True


def release_evaluator_lock(lock_path: Path, *, token: str | None = None) -> None:
    """Release the evaluator lock. Best-effort — a missing lock is not an error.

    With *token*, the file is removed only if it still holds that token (under the guard); a
    lock another evaluator took over after this one outlived the TTL stays. With no token it
    behaves as it always did."""
    with contextlib.suppress(OSError), _lock_guard(lock_path):
        if token is not None:
            try:
                held = lock_path.read_text(encoding="utf-8").split()
            except OSError:
                return
            if token not in held[2:]:
                return
        lock_path.unlink()


# ---------------------------------------------------------------------------
# The Stop hook
# ---------------------------------------------------------------------------

# A spawn function launches the detached evaluator. Injectable so tests can
# assert the gate fires exactly once without launching a real subprocess.
SpawnFn = Callable[[str, str, dict[str, str]], None]


def _default_spawn(session_id: str, transcript_path: str, env: dict[str, str]) -> None:
    """Spawn the background evaluator as a detached process and return at once.

    ``start_new_session=True`` detaches it from the hook's process group so the
    evaluator outlives the hook (which exits immediately); stdio is discarded so
    it can never write to the user's terminal. Invoked via ``sys.executable -m
    strata`` so the child resolves to the same engine running the hook, with no
    PATH assumption.
    """

    subprocess.Popen(
        [
            sys.executable,
            "-m",
            "strata",
            "freshness-evaluator",
            "--session-id",
            session_id,
            "--transcript-path",
            transcript_path,
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=env,
        # Where the hook's .env is, so the evaluator's settings read the same one (#315).
        cwd=_evaluator_cwd(),
    )


def _evaluator_cwd() -> Path | None:
    """The folder of the ``.env`` in effect, else None: the evaluator stays in the hook's folder.
    Starting it in the project root otherwise would make the root's ``.env`` its own."""
    env_file = _memory_settings.resolve_env_file()
    return env_file.parent if env_file.is_file() else None


def run_stop_hook(
    stdin_text: str,
    *,
    env: dict[str, str] | None = None,
    out: TextIO | None = None,
    spawn_fn: SpawnFn | None = None,
    now: float | None = None,
    background: bool = True,
) -> int:
    """Run the turn-end Stop hook. Always returns ``0`` (never breaks a session).

    Two INDEPENDENT clauses, write-side and read-side (#234 §9), sharing one
    block budget in strict mode (write-side counts first):

    Write-side (unchanged by #234): default mode spawns a detached background
    evaluator when the gate is open; strict mode blocks once, then at most
    one "last reminder," never a third time.

    Read-side (#234 §4b/§9): when a scope this session read has since moved,
    it says so AT MOST ONCE per session, independent of the shared budget's
    own cap — strict mode blocks on it only if a block remains in that
    shared budget; default mode always just notifies (``systemMessage``,
    never a block) when it fires.

    Every failure path — no project, no session state, no API key, a spawn
    error, a malformed payload — degrades to a silent ``return 0``.

    Args:
        stdin_text: The raw JSON Claude Code writes to the hook's stdin.
        env: Environment mapping (defaults to ``os.environ``).
        out: Stream the strict-mode block JSON is written to (defaults to
            ``sys.stdout`` — the hook's decision channel).
        spawn_fn: Detached-evaluator launcher (defaults to :func:`_default_spawn`);
            injected in tests.
        now: Monotonic-ish wall-clock seconds for lock TTL (defaults to
            ``time.time()``); injected in tests.
        background: ``False`` for a caller with no transcript to hand the evaluator
            (OpenCode's write-back plugin, #301): default mode then starts no
            background evaluator. Strict mode is unchanged.
    """
    env = os.environ if env is None else env  # type: ignore[assignment]
    out = sys.stdout if out is None else out
    spawn_fn = _default_spawn if spawn_fn is None else spawn_fn

    hook_input = parse_hook_input(stdin_text)
    if hook_input is None:
        return 0

    store = resolve_session_store(env)  # type: ignore[arg-type]
    if store is None:
        return 0

    # Always non-empty: an explicit STRATA_AGENT_SESSION_ID wins, and an
    # unset/empty one resolves to the deterministic sess_auto_<parent pid>
    # fallback (issue #112 gap — previously this returned "" here and the
    # hook silently no-op'd for the entire zero-export launch path).
    session_id = _strata_session_id(env, store)  # type: ignore[arg-type]

    strict = strict_enabled(env, resolve_project_root())  # type: ignore[arg-type]
    state = store.read(session_id)
    if state is not None and state.strict != strict:
        # The session record says which enforcement it ran under, so the
        # write-back rate can state it.
        store.record_strict(session_id, strict)

    write_gate_open = gate_open(state)
    # #234 §9: computed regardless of the write-side gate — an independent
    # trigger. Degrades to [] fast (no fleet/store load) when there is
    # nothing to check: no state, no watermarked receipt yet, or already
    # notified this session.
    stale_scopes = _read_side_stale_scopes(state, env)  # type: ignore[arg-type]

    if not write_gate_open and not stale_scopes:
        return 0

    if strict:
        # Write-side: blocks at most TWICE per session, never a third time. The
        # session record enforces the cap (stop_hook_active only covers the
        # immediate continuation, and a later turn starts with it False again):
        # a first reminder, then one "last reminder" only if the agent made no
        # strata tool call at all since the first block.
        blocks = strict_blocks_so_far(state) if state is not None else 0
        reason: str | None = None
        if write_gate_open:
            if blocks == 0:
                # A stop another hook already blocked is not ours to pile onto.
                if hook_input.stop_hook_active:
                    return 0
                reason = STRICT_BLOCK_REASON
            elif (
                blocks == 1
                and state is not None
                and state.tool_calls == state.tool_calls_at_last_block
            ):
                reason = STRICT_LAST_REMINDER_REASON
        if reason is not None:
            store.record_strict_block(session_id)
            out.write(json.dumps({"decision": "block", "reason": reason}))
            return 0
        # #234 §9: write-side had nothing to block on this turn (closed gate,
        # or its own conditions above did not produce a reason) — read-side
        # may still block, ONCE, if a block remains in the SHARED budget
        # (write-side counted first, above).
        if stale_scopes and blocks < 2:
            if hook_input.stop_hook_active:
                return 0
            store.record_read_signal_notified(session_id)
            store.record_strict_block(session_id)
            out.write(
                json.dumps(
                    {
                        "decision": "block",
                        "reason": READ_SIDE_MESSAGE_TEMPLATE.format(scopes=", ".join(stale_scopes)),
                    }
                )
            )
        return 0

    # Default mode: never block. The read-side clause only ever notifies
    # (#234 §4b) — independent of whatever the write-side evaluator below
    # does or doesn't do.
    if stale_scopes:
        store.record_read_signal_notified(session_id)
        out.write(
            json.dumps(
                {"systemMessage": READ_SIDE_MESSAGE_TEMPLATE.format(scopes=", ".join(stale_scopes))}
            )
        )

    if not write_gate_open or not background:
        return 0

    # Write-side: spawn the detached evaluator behind the gate and the
    # one-in-flight lock, and hand the user their prompt straight back.
    if not _has_api_key(env):  # type: ignore[arg-type]
        # No key → the evaluator cannot draft. Stay silent rather than block.
        return 0

    lock_path = evaluator_lock_path(store, session_id)
    token = secrets.token_hex(16)
    if not acquire_evaluator_lock(lock_path, now=now, token=token):
        # Another evaluator is already in flight for this session — do nothing.
        return 0

    try:
        # The detached evaluator releases the lock with this token, through its env.
        spawn_fn(  # type: ignore[arg-type]
            session_id,
            hook_input.transcript_path,
            {**dict(env), EVALUATOR_LOCK_TOKEN_ENV: token},
        )
    except Exception as exc:  # noqa: BLE001 — spawn failure must not break the session
        _logger.debug("freshness hook: evaluator spawn failed: %s", exc)
        # The evaluator never started, so release the lock we just took.
        release_evaluator_lock(lock_path, token=token)
    return 0


def run_agy_stop_hook(
    stdin_text: str,
    *,
    env: dict[str, str] | None = None,
    out: TextIO | None = None,
    spawn_fn: SpawnFn | None = None,
    now: float | None = None,
    background: bool = True,
) -> int:
    """Antigravity CLI (``agy``) Stop-hook adapter around :func:`run_stop_hook` (#333).

    Antigravity sends camelCase stdin (``terminationReason``, ``fullyIdle``,
    ``continuationActive``, ``conversationId``, ``rootConversationId``,
    ``transcriptPath``) and parses stdout strictly with protojson
    (``{"decision": "continue", "reason": "..."}`` or ``{}``).

    Only reminds on a finished top-level turn (``terminationReason ==
    "NO_TOOL_CALL"``, ``fullyIdle is not False``, not a subagent, and
    ``continuationActive`` is False so our own ``continue`` cannot loop).
    Never reminds after an interrupt (``USER_CANCELED``) or error. Any
    malformed stdin or internal error outputs ``{}`` and returns ``0``.
    """
    out = sys.stdout if out is None else out
    try:
        data = json.loads(stdin_text)
    except (json.JSONDecodeError, TypeError):
        out.write("{}\n")
        return 0
    if not isinstance(data, dict):
        out.write("{}\n")
        return 0

    if data.get("terminationReason") != "NO_TOOL_CALL":
        out.write("{}\n")
        return 0
    if data.get("fullyIdle") is False:
        out.write("{}\n")
        return 0
    if bool(data.get("continuationActive", False)):
        out.write("{}\n")
        return 0
    conv_id = str(data.get("conversationId") or "")
    root_id = str(data.get("rootConversationId") or "")
    if root_id and conv_id and root_id != conv_id:
        out.write("{}\n")
        return 0

    translated = json.dumps(
        {
            "session_id": conv_id,
            # Never forward Antigravity's transcriptPath: the background evaluator's
            # reader is built for Claude Code's JSONL, so passing "" keeps it out of
            # memory writes (same as OpenCode's plugin, #333).
            "transcript_path": "",
            "stop_hook_active": False,
        }
    )
    buf = io.StringIO()
    try:
        run_stop_hook(
            translated,
            env=env,
            out=buf,
            spawn_fn=spawn_fn,
            now=now,
            background=background,
        )
    except Exception as exc:  # noqa: BLE001 — hook must never break the user's session
        _logger.debug("agy freshness hook failed: %s", exc)
        out.write("{}\n")
        return 0

    raw_out = buf.getvalue().strip()
    if raw_out:
        try:
            decision = json.loads(raw_out)
        except json.JSONDecodeError:
            decision = None
        if (
            isinstance(decision, dict)
            and decision.get("decision") == "block"
            and isinstance(decision.get("reason"), str)
            and decision["reason"]
        ):
            out.write(json.dumps({"decision": "continue", "reason": decision["reason"]}) + "\n")
            return 0

    out.write("{}\n")
    return 0


def _resolved_judge(env: dict[str, str]) -> ResolvedJudge:
    """The judge the hook and its evaluator use.

    For the process environment in a project, this is what the engine's own
    :class:`~strata.settings.Settings` resolves, ``.env`` included (#315). A mapping
    a caller passes in is taken as the whole configuration.
    """
    from strata.settings import Settings, resolve_judge_from_env  # noqa: PLC0415

    if env is os.environ and resolve_project_root() is not None:
        return Settings().resolved_judge
    return resolve_judge_from_env(env)


def _has_api_key(env: dict[str, str]) -> bool:
    """Return whether a judge API key is available for the evaluator."""
    try:
        return bool(_resolved_judge(env).api_key)
    except Exception as exc:  # noqa: BLE001 — hook must never raise
        # The type only: a settings error can quote the value it rejects.
        _logger.debug("freshness hook: cannot resolve the judge key: %s", type(exc).__name__)
        return False


# ---------------------------------------------------------------------------
# The background evaluator
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EvaluatorDraft:
    """A memory-worthy outcome the evaluator drafts for the judged contribute path.

    The draft is always submitted to the agent's OWN bound scope
    (``STRATA_AGENT_SCOPE``) through the normal scope-manager judgment — the
    evaluator proposes content and a classification hint, never a target scope
    or a verdict.
    """

    content: str
    classification: Literal["directive", "context"]
    subject: str | None = None

    def __post_init__(self) -> None:
        # One line (spec 03a): a draft's subject comes from a model and goes into a prompt.
        collapsed = collapse(self.subject)
        if collapsed is not self.subject:
            object.__setattr__(self, "subject", collapsed)


# A draft function inspects the transcript tail and returns a draft to contribute
# or ``None`` when the session produced nothing memory-worthy. Injectable so
# tests exercise both outcomes without a model call.
DraftFn = Callable[[str], "EvaluatorDraft | None"]

# The outcome tags run_evaluator returns, for logging and tests.
EvaluatorOutcome = Literal["contributed", "declined", "skipped", "error"]


def read_transcript_tail(transcript_path: str, *, max_bytes: int = TRANSCRIPT_TAIL_BYTES) -> str:
    """Return a best-effort text tail of the session transcript.

    Reads the last *max_bytes* of the transcript file and, when it parses as
    JSONL (Claude Code's transcript format), flattens each entry's text content
    into a readable transcript; otherwise returns the raw tail. Any error yields
    ``""`` — the evaluator then finds nothing to draft and records a mechanical
    decline, which is the safe outcome.
    """
    try:
        path = Path(transcript_path)
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > max_bytes:
                fh.seek(size - max_bytes)
            raw = fh.read()
    except OSError:
        return ""
    text = raw.decode("utf-8", errors="replace")

    lines: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            # A partial first line from the byte-seek, or a non-JSONL transcript.
            lines.append(line)
            continue
        rendered = _render_transcript_entry(entry)
        if rendered:
            lines.append(rendered)
    return "\n".join(lines).strip()


def _render_transcript_entry(entry: object) -> str:
    """Flatten one parsed transcript entry into ``role: text``, best-effort."""
    if not isinstance(entry, dict):
        return ""
    message = entry.get("message", entry)
    if not isinstance(message, dict):
        return ""
    role = str(message.get("role") or entry.get("type") or "")
    content = message.get("content")
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        parts = [
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        text = " ".join(p for p in parts if p)
    else:
        text = ""
    text = text.strip()
    if not text:
        return ""
    return f"{role}: {text}" if role else text


def run_evaluator(
    *,
    session_id: str,
    transcript_path: str,
    env: dict[str, str] | None = None,
    draft_fn: DraftFn | None = None,
    now: float | None = None,
    release_lock: bool = True,
) -> EvaluatorOutcome:
    """Evaluate a stale session and either contribute (judged) or decline (mechanical).

    Re-checks the gate (the agent may have contributed between spawn and run),
    reads the transcript tail, and asks *draft_fn* whether the session produced a
    memory-worthy outcome:

    - a draft → submitted to the bound scope through the SAME judged contribute
      path the MCP server uses (:func:`strata.app.run_contribution`); the
      scope-manager accepts or declines it. Either way the session's asymmetry
      counters are reset exactly once (an accepted verdict via
      :meth:`SessionStateStore.record_contribution`, otherwise a mechanical
      :meth:`~SessionStateStore.record_decline`) so the gate does not re-open
      next turn.
    - ``None`` → a mechanical :meth:`~SessionStateStore.record_decline`, with no
      judge ever constructed.

    Only the decline is mechanical; a memory write only ever happens through the
    judged path (issue #112 hard guardrail). Always releases the one-in-flight
    lock on the way out.
    """
    env = os.environ if env is None else env  # type: ignore[assignment]
    store = resolve_session_store(env)  # type: ignore[arg-type]
    if store is None:
        return "skipped"
    lock_path = evaluator_lock_path(store, session_id)
    try:
        state = store.read(session_id)
        if not gate_open(state):
            # The agent contributed (or declined) between spawn and run — nothing
            # to do. The gate is already closed.
            return "skipped"

        tail = read_transcript_tail(transcript_path)
        draft_fn = _resolve_draft_fn(env, draft_fn)  # type: ignore[arg-type]
        draft = draft_fn(tail)

        if draft is None:
            # Nothing memory-worthy — mechanical decline, no judge constructed.
            store.record_decline(session_id, now=_as_dt(now))
            return "declined"

        decision = _submit_judged_contribution(draft, env=env, session_id=session_id)  # type: ignore[arg-type]
        if verdict_admits(decision):
            store.record_contribution(session_id, now=_as_dt(now))
            return "contributed"
        # The judge declined the draft: nothing entered memory. Reset the
        # asymmetry mechanically so the gate does not re-open and re-spawn.
        store.record_decline(session_id, now=_as_dt(now))
        return "declined"
    except Exception as exc:  # noqa: BLE001 — a background run must never crash loudly
        _logger.warning("freshness evaluator failed for session %r: %s", session_id, exc)
        # Close the gate so a persistent failure does not re-spawn every turn; the
        # agent can still contribute or closeout by hand. A pending contribution
        # left by a judge outage is recoverable via strata_rejudge.
        with contextlib.suppress(Exception):
            store.record_decline(session_id, now=_as_dt(now))
        return "error"
    finally:
        if release_lock:
            release_evaluator_lock(lock_path, token=env.get(EVALUATOR_LOCK_TOKEN_ENV))


def _as_dt(now: float | None):
    """Convert injected wall-clock seconds to a UTC datetime for the store, or None."""
    if now is None:
        return None
    from datetime import UTC, datetime  # noqa: PLC0415

    return datetime.fromtimestamp(now, tz=UTC)


def _resolve_draft_fn(env: dict[str, str], draft_fn: DraftFn | None) -> DraftFn:
    """Return *draft_fn* or the default model-backed drafter bound to env settings."""
    if draft_fn is not None:
        return draft_fn
    import functools  # noqa: PLC0415

    # The drafter speaks to the same endpoint as the judge, so its default model id must
    # be one that endpoint serves: cheap Haiku on the Anthropic endpoint, otherwise the
    # judge's own model. STRATA_EVALUATOR_MODEL overrides either.
    from strata import file_settings  # noqa: PLC0415

    overlaid = file_settings.overlay_env(env)
    # Settings applies the project file itself; a passed mapping needs it laid over.
    resolved = _resolved_judge(env if env is os.environ else overlaid)
    default_model = DEFAULT_EVALUATOR_MODEL if resolved.base_url is None else resolved.model
    model = overlaid.get(EVALUATOR_MODEL_ENV) or default_model
    return functools.partial(
        _default_draft_fn,
        api_key=resolved.api_key,
        base_url=resolved.base_url,
        model=model,
        provider=resolved.provider,
    )


def _submit_judged_contribution(
    draft: EvaluatorDraft, *, env: dict[str, str], session_id: str
) -> str:
    """Submit *draft* to the bound scope through the judged contribute path.

    Reuses :func:`strata.app.run_contribution` — the exact same
    append→judge→record→summary choke point the MCP ``strata_contribute`` tool
    uses — under the agent's own provenance (``STRATA_AGENT_*``). Returns the
    scope-manager's decision string.

    *session_id* is the same id :func:`run_evaluator`'s caller already
    resolved (:func:`strata.session_state.resolve_agent_session_id`) and is
    keying the session-state store by — used verbatim for contributor
    provenance here rather than re-derived from ``env["STRATA_AGENT_SESSION_ID"]``,
    which would silently diverge to ``""`` whenever the session id was the
    auto-generated fallback (env never carries it).

    Raises whatever the judged path raises (e.g. ``JudgeUnavailable``); the
    caller maps it to a mechanical decline so the gate still closes.
    """
    from strata.app import run_contribution  # noqa: PLC0415
    from strata.fleet_config import FleetConfig  # noqa: PLC0415
    from strata.locks import configure_lock_dir  # noqa: PLC0415
    from strata.project_config import resolve_storage_paths  # noqa: PLC0415
    from strata.record_store import ContributorRef, RecordStore  # noqa: PLC0415
    from strata.scope_manager import ScopeManager  # noqa: PLC0415
    from strata.settings import get_settings  # noqa: PLC0415
    from strata.summary_store import SummaryStore  # noqa: PLC0415

    scope_id = env.get("STRATA_AGENT_SCOPE", "")
    skill = env.get("STRATA_AGENT_SKILL", "")
    session = session_id

    settings = get_settings()
    paths = resolve_storage_paths(settings)
    # Cross-process scope lock directory (issue #19, ADR 0012): the
    # evaluator is a detached process, spawned separately per Stop hook, so
    # it is itself a concurrent contributor and must agree with every
    # ``strata-mcp`` session and the Console backend on the same
    # ``<db_dir>/.locks`` before it can call run_contribution below.
    configure_lock_dir(Path(paths.db_path).parent / ".locks")
    fleet = FleetConfig.load(Path(paths.fleet_yaml_path))

    # Single-scope auto-bind (same rule as strata.mcp.server._validate_binding
    # — both read STRATA_AGENT_SCOPE from the process environment and load
    # the same fleet.yaml from disk). This still lands on the identical
    # decision deterministically as the MCP session's STARTUP binding, without
    # any IPC between them.
    #
    # It does NOT track a strata_bind rebind, though (ADR 0002 addendum): a
    # strata_bind call only swaps the MCP server process's in-memory
    # (scope, skill) globals — it never touches STRATA_AGENT_SCOPE/
    # STRATA_AGENT_SKILL in this evaluator's environment, which is a separate,
    # detached process spawned per Stop hook. So after a rebind, this
    # evaluator keeps scoring freshness against the session's ORIGINAL
    # startup binding until the session (and its env) is replaced by a
    # restart — a real, accepted divergence, not a bug: fixing it would mean
    # persisting the rebind somewhere this out-of-process evaluator can read
    # it, which is out of scope for this addendum. An unset or empty-string
    # scope against a single-scope fleet binds to it, and its default_skill
    # fills in an unset/empty skill the same way.
    if not scope_id:
        sole = fleet.auto_bind_scope()
        if sole is not None:
            scope_id = sole.id
            if not skill and sole.default_skill:
                skill = sole.default_skill

    scope = fleet.get_scope(scope_id)
    if scope is None or scope.status == "archived":
        raise RuntimeError(f"evaluator: bound scope {scope_id!r} is not contributable")
    stratum = next((s for s in fleet.strata if s.id == scope.stratum_id), None)
    if stratum is None:
        raise RuntimeError(f"evaluator: stratum {scope.stratum_id!r} not found")

    from datetime import UTC, datetime  # noqa: PLC0415

    contributor = ContributorRef(
        scope_id=scope_id,
        skill=skill,
        session_id=session,
        ts=datetime.now(UTC).isoformat(),
    )
    manager = ScopeManager(
        client=settings.build_judge_client(),
        model=settings.manager_model,
        judge_provider=settings.judge_provider,
        config_path=_memory_settings.project_config_path(),
    )
    with RecordStore(paths.db_path) as record_store:
        summary_store = SummaryStore(paths.summaries_dir)
        summary_store.attach_snapshots(record_store.snapshot_sink(None))  # 1.25 A2
        summary_store.attach_directive_drops(record_store.directive_drop_sink())  # 1.25 B3
        outcome = run_contribution(
            scope=scope,
            stratum=stratum,
            content=draft.content,
            proposed_classification=draft.classification,
            subject=draft.subject,
            supersedes=None,
            contributor=contributor,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            scope_manager=manager,
            summary_max_words=settings.summary_max_words,
            window_verbatim_tail=settings.window_verbatim_tail,
            recency_window_size=settings.recency_window_size,
            batch_cap=settings.judgment_batch_cap,
        )
    return outcome.decision


# Tool the default drafter forces the model to call — a structured verdict on
# whether the session produced something worth remembering.
_DRAFT_TOOL = {
    "name": "record_freshness_verdict",
    "description": (
        "Decide whether this agent session produced a memory-worthy outcome "
        "worth contributing to the fleet's shared memory."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "memory_worthy": {
                "type": "boolean",
                "description": (
                    "True only if the session reached a decision, resolved a "
                    "question, or observed something the team should remember. "
                    "False for read-only investigation with no outcome."
                ),
            },
            "classification": {
                "type": "string",
                "enum": ["directive", "context"],
                "description": "directive for a binding decision, context otherwise.",
            },
            "content": {
                "type": "string",
                "description": "The memory to record, if memory_worthy is true.",
            },
            "subject": {
                "type": "string",
                "description": "Optional short subject tag.",
            },
        },
        "required": ["memory_worthy"],
    },
}

_DRAFT_SYSTEM = (
    "You are Strata's freshness evaluator. A session read the fleet's shared "
    "memory but recorded nothing back. From the transcript tail, judge whether "
    "the session produced a memory-worthy outcome — a decision made, a question "
    "resolved, a durable observation. If so, draft a concise contribution and "
    "call record_freshness_verdict with memory_worthy=true. If the session was "
    "read-only or produced nothing durable, call it with memory_worthy=false. "
    "You only draft; a scope-manager judges whether the draft is admitted."
)


def _default_draft_fn(
    transcript_tail: str,
    *,
    api_key: str | None,
    model: str,
    base_url: str | None = None,
    provider: str | None = None,
) -> EvaluatorDraft | None:
    """Model-backed drafter: ask the evaluator model for a structured verdict.

    Best-effort — any failure (no key, API error, malformed tool call, empty
    transcript) returns ``None``, which the caller turns into a mechanical
    decline. The evaluator never writes memory on its own; only a returned draft
    reaches the judged contribute path.

    *provider* (#224): the same ``JUDGE_PROVIDER``/``STRATA_JUDGE_PROVIDER``
    pin the judge itself uses, applied by
    :func:`strata.judge_usage.metered_messages_create` — this call speaks
    to the SAME endpoint the judge does, so an unpinned drafter would
    otherwise leak to a provider a user configured the pin specifically to
    avoid (residency, compliance). Usage for the call is recorded there too.
    """
    if not api_key or not transcript_tail.strip():
        return None
    try:
        from strata import memory_settings  # noqa: PLC0415
        from strata.judge_usage import metered_messages_create  # noqa: PLC0415
        from strata.settings import construct_judge_client  # noqa: PLC0415

        client = construct_judge_client(api_key=api_key, base_url=base_url)
        response = metered_messages_create(
            client,
            {
                "model": model,
                "max_tokens": 1024,
                "system": _DRAFT_SYSTEM,
                "tools": [_DRAFT_TOOL],
                "tool_choice": {"type": "tool", "name": "record_freshness_verdict"},
                "messages": [
                    {
                        "role": "user",
                        "content": f"Session transcript tail:\n\n{transcript_tail}",
                    }
                ],
            },
            provider=provider,
            retry_max_tokens=memory_settings.read(
                memory_settings.project_config_path(), memory_settings.JUDGE_RETRY_MAX_TOKENS
            ),
        )
    except Exception as exc:  # noqa: BLE001 — drafting is best-effort
        _logger.debug("freshness evaluator draft call failed: %s", exc)
        return None

    verdict = _extract_tool_input(response)
    if not verdict or not verdict.get("memory_worthy"):
        return None
    content = str(verdict.get("content") or "").strip()
    if not content:
        return None
    classification = verdict.get("classification")
    if classification not in ("directive", "context"):
        classification = "context"
    subject = verdict.get("subject")
    return EvaluatorDraft(
        content=content,
        classification=classification,  # type: ignore[arg-type]
        subject=str(subject).strip() if subject else None,
    )


def _extract_tool_input(response: object) -> dict | None:
    """Pull the forced tool-call input out of an Anthropic response, or ``None``."""
    content = getattr(response, "content", None)
    if not isinstance(content, list):
        return None
    for block in content:
        if getattr(block, "type", None) == "tool_use":
            tool_input = getattr(block, "input", None)
            if isinstance(tool_input, dict):
                return tool_input
    return None
