"""FastAPI HTTP layer for the Strata backend.

Wires the record store, summary store, and scope-manager together behind a
small REST API.  All endpoints return JSON.  Sync endpoints are used
throughout — FastAPI mixes sync and async without issue.

Fleet configuration is served from an in-memory :class:`FleetConfig` mirror,
lazily reloaded from ``fleet.yaml`` whenever the file's mtime/size changes
(ADR 0002, addendum: lazy reload-on-read) via a
:class:`~strata.fleet_reload.FleetReloader` held on ``app.state.fleet_reloader``.
The ``strata``, ``scopes``, and ``edges`` SQLite tables are gone;
scope-existence and active-status checks are enforced against the in-memory
mirror at contribute time.

Endpoints
---------
GET /
    Redirect to the Strata Console UI at /ui/index.html.

GET /ui/...
    Static file server for the Strata Console UI (strata/_ui/ package data).

POST /contribute
    Accept a contribution from an agent, invoke the scope-manager, persist
    the judgment, and (if accepted) update the scope summary.

    Contribute-time validation (ADR 0002 invariants 9 and 10):
    - Scope not in FleetConfig → 404 ``scope_not_found``.
    - Scope ``status == "archived"`` → 409 ``scope_not_active``.

GET /scopes
    Return active scopes and strata from FleetConfig, each scope with its counts.

GET /scopes/{scope_id}/knowledge
    What a scope holds, grouped by subject. Read-only.

GET /left-memory
    What left memory or never got in, newest first, with the cause. Read-only.

GET /search
    What matches a text, in memory and on record. Read-only.

GET /directives/{directive_id}/binds
    The scopes that receive a directive. Read-only.

GET /fleet
    Return the raw fleet.yaml text plus a content etag (Console fleet editing).

POST /fleet/validate
    Dry-run validate submitted fleet.yaml text through the engine's own load
    path. Never writes.

PUT /fleet
    Save fleet.yaml: validate, then under the fleet file lock re-check the
    etag, back up, and publish the submitted bytes. 409 on a stale etag
    (D4); 503 when ``fcntl.flock`` is unavailable. UI-only, no engine flow
    calls it.

GET /scopes/{scope_id}/summary
    Return the scope summary.  200 with a synthesized empty summary
    (``version=0``, ``exists=False``) if the scope exists but has no summary
    yet, distinguishable from a real first write (``version=1``,
    ``exists=True``); 404 if the scope is unknown.

GET /scopes/{scope_id}/record
    Return one page of the contribution record + judgments for a scope
    (forensic view), newest first.  Bounded by default (issue #130): walk
    older pages with ``before_id``, sized by ``limit``.

GET /scopes/{scope_id}/record/{contribution_id}
    Return one contribution with its state, verdict, and judgment attempts
    (issue #130) — the cheap "what happened to this contribution?" read.

GET /scopes/{scope_id}/publication
    Return a scope's CURRENT publication — its curated outward face, verbatim,
    including republication provenance (origin/relay) for a relayed item
    (ADR 0013 D4). UI-only; read-only.

GET /scopes/{scope_id}/publication/record
    Return a scope's publish/withdraw act history: every act, its judgment
    (if any), its judgment attempts, and its derived state — honestly
    distinguishing a judged verdict, a mechanically-cascaded withdrawal, a
    judge failure, and an act still awaiting judgment (ADR 0013 D4b).
    UI-only; read-only.

Vocabulary follows CONTEXT.md verbatim.
"""

from __future__ import annotations

import hashlib
import importlib.resources
import inspect
import json
import logging
import os
import pathlib
import secrets
import sqlite3
import tempfile
from collections.abc import AsyncGenerator, Callable, Generator, Mapping, Sequence
from contextlib import asynccontextmanager, closing, nullcontext, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Literal

import anthropic
import yaml
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_serializer
from starlette.concurrency import run_in_threadpool

from strata import (
    __version__,
    attention,
    attention_actions,
    health_series,
    history,
    left_memory,
    list_hit,
    meaning_check,
    memory_search,
    perspective_view,
    relations,
    review_pass_view,
    scope_reads,
    set_aside,
    skill_edit,
)
from strata import alerts as _alerts
from strata import context_guard as _context_guard
from strata import memory_settings as _memory_settings
from strata import metrics as _metrics
from strata import notices as _notices
from strata import pending as _pending
from strata import review_pass as _review_pass
from strata.bootstrap import load_fleet_config
from strata.change_events import DIRECTIVE_UNSPLICED, new_change_id
from strata.change_events import emit as emit_change_event
from strata.condense import CondenseFailed, words_of
from strata.condense import build_user_message as build_condense_message
from strata.condense import is_partial_progress as _condense_is_partial
from strata.condense import missing_notices as _condense_missing_notices
from strata.condense import notice_lines as _condense_notice_lines
from strata.condense import parse_answer as parse_condense_answer
from strata.condense import target_words as _condense_target
from strata.config_write import (
    ConfigWriteError,
    copy_from_environment,
    normalise_key,
    set_setting,
    set_settings,
    switch_write,
    unset_setting,
)
from strata.console_marks import TOKEN_VERIFIED_KEY
from strata.context_ops import PLAN_KEY as _PLAN_KEY
from strata.context_ops import REMOVED_KEY as _REMOVED_KEY
from strata.context_ops import lines_for
from strata.fingerprints import ItemTexts
from strata.fleet_changes import (
    Actor,
    FleetChangeError,
    apply_as_operator,
    list_approvable,
    names_an_actor,
    preview_as_operator,
    structure_act_views,
)
from strata.fleet_changes import (
    approve as approve_fleet_change,
)
from strata.fleet_changes import flag_phrases as fleet_flag_phrases
from strata.fleet_changes import (
    parse_change as parse_fleet_change,
)
from strata.fleet_changes import reject as reject_fleet_change
from strata.fleet_config import (
    FleetConfig,
    FleetConfigError,
    FleetFileLockUnavailable,
    Scope,
    Stratum,
    fleet_file_lock,
    replace_fleet_bytes,
)
from strata.fleet_reload import FleetReloader
from strata.forgetting import (
    sweep_date_lapses_locked,
    validate_ends,
    validate_fulfils,
)
from strata.lineage import (
    TIER_LABELS,
    LineageLineView,
    context_hash,
    context_lines,
    lineage_offered,
    record_context_write,
)
from strata.locks import BATCH_CAP, QUEUE_WAIT_TIMEOUT_S, QueueTicket, configure_lock_dir
from strata.locks import scope_append_lock as _scope_append_lock
from strata.locks import scope_lock as _scope_lock
from strata.locks import scope_queue as _scope_queue
from strata.metrics import MetricEvent as _MetricEvent
from strata.migrator import run_migrations
from strata.note_status import admitted_not_in_summary_ids, note_status
from strata.operator import operator_memory_binding, read_operator_layer
from strata.perspective import (
    ancestor_directives,
    compose_perspective,
    dropped_context_contribution_ids,
    label_for_operator,
    perspective_watermark,
    present_context_contributions,
)
from strata.project_config import StoragePaths, resolve_storage_paths
from strata.publication import (
    apply_judged_withdrawals,
    check_claim_carriers,
    propagate_claim_correction,
    propagate_directive_removals,
    read_publication,
)
from strata.record_store import (
    ENGINE_NOTE_SUBJECT,
    JUDGE_FAILED,
    RECENCY_WINDOW_SIZE,
    UNKNOWN_SOURCE,
    ChangeEvent,
    ClaimEventInput,
    Contribution,
    ContributorRef,
    DirectiveProposalInput,
    OperatorEvidenceInput,
    RaisedContributionInput,
    RecentContribution,
    RecordStore,
    engine_note_rejudge_message,
    is_engine_note,
    read_as,
    standing_evidence,
    verdict_admits,
)
from strata.review import _HELD_OPS as _REVIEW_HELD_OPS
from strata.review import _SUPERVISED_HELD_OPS, encode_held, review_holds
from strata.scope_manager import (
    WINDOW_VERBATIM_TAIL,
    ActedOnTarget,
    BatchVerdict,
    ExaminedContextItem,
    JudgeMode,
    ScopeManager,
    ScopeManagerBatchJudgment,
    ScopeManagerJudgment,
    _apply_batch_amendment,
    append_member_line,
    demoted_batch_to_context,
    demoted_to_context,
    is_held_note,
    marked_line,
    set_aside_label,
    strip_record_only_notes,
)
from strata.scope_settings import summary_budget
from strata.session_state import (
    DEFAULT_STALENESS_WINDOW_DAYS,
    SessionStateStore,
    compute_fleet_staleness,
    freshness_state,
    sessions_dir_for,
)
from strata.settings import Settings, get_settings
from strata.settings_view import view as view_settings
from strata.single_line import collapse, collapse_noting, note_for
from strata.skill_folders import skill_list
from strata.summary_scope_check import (
    FLAG_KIND,
    UNCHECKED_KIND,
    named_scopes,
    source_scopes,
    source_texts,
    unsourced_scopes,
)
from strata.summary_store import Directive, ScopeSummary, SummaryStore, derive_condensed
from strata.supersedes import supersedes_ids

_logger = logging.getLogger(__name__)

# Console UI static files bundled as package data (same vendoring pattern as
# _skills/ / _migrations/ / _templates/), so the static mount works regardless
# of cwd and in wheel installs (pipx, ADR 0005 / issue #65).
_UI_DIR = pathlib.Path(str(importlib.resources.files("strata"))) / "_ui"

# GET /scopes/{scope_id}/summary's "retirements" key (P5) is bounded like the
# record page (issue #130's rationale, applied here): a long-lived scope's
# retirement history only ever grows, and every summary GET carries it, so an
# unbounded list would bloat a call that fires far more often than a record
# page walk. Newest-first, capped — older retirements stay in the record,
# reachable there, just not repeated on every summary fetch.
_SUMMARY_RETIREMENTS_LIMIT = 50

# ---------------------------------------------------------------------------
# Dependency providers
# ---------------------------------------------------------------------------


def get_storage_paths(
    settings: Settings = Depends(get_settings),
) -> StoragePaths:
    """Resolve storage paths — the single source of truth (issue #44).

    ``.strata/config.toml`` (when discoverable) wins over env-var settings,
    exactly as the MCP server resolves them, so the Console backend and the
    agents can never operate on different state.
    """
    return resolve_storage_paths(settings)


def get_record_store(
    paths: StoragePaths = Depends(get_storage_paths),
) -> Generator[RecordStore, None, None]:
    """Yield a fresh :class:`RecordStore` per request, closing it afterwards."""
    store = RecordStore(paths.db_path)
    try:
        yield store
    finally:
        store.close()


#: #317: batches are off in 1.26, because they made more mistakes than single calls. Every
#: contribution is judged alone whatever ``[judge] batch_cap`` says; a refresh still judges its
#: change notices together. The batch code stays for #144. Only tests set this, and no setting or
#: environment variable does.
BATCHES_ENABLED = False


class AttentionAction(BaseModel):
    """The body of ``POST /attention/act``."""

    fingerprint: str
    action: str
    reason: str | None = None
    days: int | None = None


class SkillText(BaseModel):
    """The body of ``POST /skills/diff``: the whole file, or its description and body."""

    name: str
    is_new: bool
    text: str | None = None
    description: str | None = None
    body: str | None = None


class SkillSave(SkillText):
    """The body of ``POST /skills/save``."""

    reason: str
    base_hash: str


class ReviewPassRun(BaseModel):
    """The body of ``POST /review-pass/run``. Without ``confirm`` it only says what would run."""

    no_judge: bool = False
    confirm: bool = False


class ReviewPassSettings(BaseModel):
    """The body of ``POST /review-pass/settings``: what is left out stays as it is."""

    enabled: bool | None = None
    every: int | None = None
    max_judge_calls: int | None = None
    alert_review_findings: bool | None = None


class ReviewFindingDismiss(BaseModel):
    """The body of ``POST /review-pass/findings/{id}/dismiss``."""

    reason: str


class SettingChange(BaseModel):
    """The body of ``POST /settings``."""

    action: Literal["set", "unset", "copy"]
    key: str
    value: str | None = None


def get_summary_store(
    paths: StoragePaths = Depends(get_storage_paths),
) -> SummaryStore:
    """Return a :class:`SummaryStore` for the configured summaries directory. Its writes keep a
    snapshot in the record DB too (1.25 A2: delta reads)."""
    store = SummaryStore(paths.summaries_dir)
    store.attach_snapshots(RecordStore.db_snapshot_sink(paths.db_path))
    store.attach_directive_drops(RecordStore.db_directive_drop_sink(paths.db_path))  # 1.25 B3
    return store


def get_session_store(
    paths: StoragePaths = Depends(get_storage_paths),
) -> SessionStateStore:
    """Return the per-session state store (UI-only reads: staleness + closeout counters).

    Session state is runtime measurement, never memory (see session_state.py's module
    docstring). Nothing in the contribute/judge path reads it through this provider.
    """
    return SessionStateStore(sessions_dir_for(paths.summaries_dir))


def _parse_iso(value: str) -> datetime | None:
    """Parse an ISO-8601 timestamp, returning ``None`` on failure rather than raising.

    Used only by UI-only reads (the mechanical-declines counter): a malformed
    or missing timestamp on disk should degrade the count, never break the read.
    """
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def get_anthropic_client(
    settings: Settings = Depends(get_settings),
) -> anthropic.Anthropic:
    """Return an :class:`anthropic.Anthropic` client using the configured judge key/base URL."""
    return settings.build_judge_client()


def get_restore_judge(settings: Settings = Depends(get_settings)) -> Any:
    """What an operator restore is checked with (:func:`strata.meaning_check.restore_judge`)."""
    return meaning_check.restore_judge(settings)


def get_scope_manager(
    client: anthropic.Anthropic = Depends(get_anthropic_client),
    settings: Settings = Depends(get_settings),
) -> ScopeManager:
    """Return a :class:`ScopeManager` bound to the configured model."""
    return ScopeManager(
        client=client,
        model=settings.manager_model,
        judge_provider=settings.judge_provider,
        config_path=_memory_settings.project_config_path(),
    )


def get_fleet_config(request: Request) -> FleetConfig:
    """Return the current :class:`FleetConfig`, reloading fleet.yaml if it changed.

    Delegates to the request's :class:`~strata.fleet_reload.FleetReloader`
    (``app.state.fleet_reloader``) — the lazy-reload-on-read path shared with
    the MCP server (ADR 0002 addendum). Every call here stats fleet.yaml
    first; an unchanged file returns the cached config with no re-parse.
    """
    return request.app.state.fleet_reloader.get()


class InvalidFleetYaml(Exception):
    """Raised by :func:`_load_fleet_from_text` when submitted YAML does not load.

    ``detail`` is plain-language and safe to hand straight back to the
    Console — it never leaks a stack trace or an internal token.
    """

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def _fleet_etag(raw: bytes) -> str:
    """Return the content etag for *raw* fleet.yaml bytes — sha256 over the
    exact bytes on disk (never over a decoded/re-encoded string), so a
    save's conflict check can never be fooled by a newline-translation
    round trip this repo has been bitten by before.
    """
    return hashlib.sha256(raw).hexdigest()


def _added_id_report(old_text: str | bytes, new_text: str, last_good: FleetConfig | None = None):  # noqa: ANN202
    """ADR 0002 D2 for a whole-file save or dry run: only ids the new text ADDS are checked.

    When the file on disk can't be read as YAML, the ids it had are those of *last_good*, the
    fleet the server still holds; otherwise a save that REPAIRS the file would see every id as new.
    """
    import yaml  # noqa: PLC0415

    from strata.ids import check_added_ids  # noqa: PLC0415

    def parse(text: str | bytes) -> dict | None:
        try:
            loaded = yaml.safe_load(text)
        except yaml.YAMLError:
            return None
        return loaded if isinstance(loaded, dict) else {}

    before = parse(old_text)
    if before is None:
        before = (
            {
                "strata": [{"id": s.id} for s in last_good.strata],
                "scopes": [{"id": s.id} for s in last_good.scopes],
            }
            if last_good is not None
            else {}
        )
    return check_added_ids(before, parse(new_text) or {})


def _load_fleet_from_text(text: str) -> FleetConfig:
    """Validate *text* as a fleet.yaml body through the engine's OWN load path.

    :class:`~strata.fleet_config.FleetConfig` only loads from a path, so this
    writes *text* to a throwaway temp file and calls the exact same
    :func:`strata.bootstrap.load_fleet_config` entry point ``strata
    bootstrap`` uses — never a parallel reimplementation of the invariant
    checks. The temp file is removed before returning either way; nothing
    here ever touches the real fleet.yaml.
    """
    fd, tmp_name = tempfile.mkstemp(suffix=".yaml")
    tmp_path = pathlib.Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(text.encode("utf-8"))
        return load_fleet_config(tmp_path)
    except FleetConfigError as exc:
        # Same message `strata bootstrap` prints (minus the leading
        # "Fleet config invalid " — the Console names its own context).
        raise InvalidFleetYaml(f"[{exc.kind}] {exc.message}") from exc
    except yaml.YAMLError as exc:
        raise InvalidFleetYaml(f"This is not valid YAML: {exc}") from exc
    finally:
        tmp_path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------


class ContributorRefBody(BaseModel):
    """Provenance metadata supplied by the contributing agent.

    ``skill`` is optional (issue #121): agent identity is scope + session, and
    a skill either carries a body or is omitted — a bare name adds nothing, so
    a skill-less binding sends no ``skill`` (or ``null``).
    """

    scope_id: str
    skill: str | None = None
    session_id: str
    ts: str


class ContributeRequest(BaseModel):
    """Request body for ``POST /contribute``."""

    scope_id: str
    content: str
    proposed_classification: Literal["directive", "context"]
    subject: str | None = None
    supersedes: str | None = Field(
        default=None, description="One id, or several separated by commas."
    )
    acted_on: str | None = None
    """ADR 0017 P1: the id of a prior contribution this one reports the outcome of
    acting on. Mutually exclusive with ``supersedes``; validated the same way and with
    the same messages as ``strata_contribute``'s ``acted_on`` (see
    :func:`strata.app.validate_acted_on`)."""
    adopted_from: str | None = None
    """The id of a held proposal (a contribution another position made to this
    scope) that this contribution adopts. Validated the same way and with the same
    messages as ``strata_contribute``'s ``adopted_from`` (see
    :func:`strata.app.validate_adopted_from`)."""
    contributor: ContributorRefBody


class JudgmentResult(BaseModel):
    """Embedded judgment info in the ``POST /contribute`` response."""

    decision: Literal["accept_as_directive", "accept_as_context", "decline"]
    reasoning: str
    summary_updated: bool


class ContributeResponse(BaseModel):
    """Response body for ``POST /contribute``."""

    contribution_id: str
    judgment: JudgmentResult
    label_note: str | None = None
    """Spec 03a: set only when a subject, skill or session id was put on one line."""

    @model_serializer(mode="wrap")
    def _drop_unset_label_note(self, handler):  # noqa: ANN001, ANN202
        data = handler(self)
        if data.get("label_note") is None:
            data.pop("label_note", None)
        return data


class FleetYamlBody(BaseModel):
    """Request body for ``POST /fleet/validate`` — the raw text to check."""

    yaml: str


class FleetChangeBody(BaseModel):
    """Request body for ``POST /fleet/changes`` and ``/fleet/dry-run``."""

    change_type: str
    payload: dict


class FleetSaveBody(BaseModel):
    """Request body for ``PUT /fleet``.

    ``etag`` must match the sha256 of the fleet.yaml bytes on disk right
    now (D4) — carried forward from a prior ``GET /fleet`` — or the save is
    refused with 409 rather than silently overwriting a concurrent edit.
    """

    yaml: str
    etag: str


class SupersedeDirectiveRequest(BaseModel):
    """Operator correction in person (ADR 0008 D4) — verbatim replacement text."""

    content: str = Field(min_length=1)
    subject: str | None = None
    reason: str | None = None

    @field_validator("content")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("content must not be blank")
        return v


class RestoreDirectiveRequest(BaseModel):
    """Operator restore in person; ``despite_conflict`` is the confirmation of a warning."""

    reason: str | None = None
    despite_conflict: bool = False


class RetireDirectiveRequest(BaseModel):
    """Operator retirement in person (ADR 0008 D4) — no replacement memory enters."""

    reason: str | None = None


class DismissCandidateRequest(BaseModel):
    """Snooze one operator-item candidate. Days are checked again in the route."""

    reason: str
    days: int

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A dismissal needs a reason.")
        return value


async def _refuse_actor_fields(request: Request) -> None:
    """400 when an operator-only write names an actor, as the fleet routes refuse it. The
    operator is the only actor on the local HTTP API; it is never a field of the request."""
    message = "This is an operator action. A request cannot act as a scope."
    if names_an_actor(request.query_params.keys()):
        raise HTTPException(status_code=400, detail=message)
    raw = await request.body()
    if not raw.strip():
        return
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return  # the body model answers a malformed body, as before
    if isinstance(data, dict) and names_an_actor(data.keys()):
        raise HTTPException(status_code=400, detail=message)


class SettleAttentionRequest(BaseModel):
    """Mark an entry of ``GET /attention`` as handled."""

    reason: str


class RestoreCorrectionWithdrawalRequest(BaseModel):
    """Operator restore, in person — a published item a correction sweep wrongly
    withdrew, back under its original id and bytes (the restore act design)."""

    reason: str | None = None


# ---------------------------------------------------------------------------
# Contribute choke point (issues #38, #57)
#
def _relation_rows(
    scope_manager: object, context: dict | None, directive: dict | None
) -> list[dict]:
    """The relation re-ask outcomes that fed a verdict, tagged for ``relation_calls`` and
    joined with the detail the manager kept (a stand-in manager keeps none)."""
    take = getattr(scope_manager, "take_relation_extras", None)
    rows = []
    for call, outcome in (("context", context), ("directive", directive)):
        if outcome:
            extras = take(outcome["contribution_id"], call) if callable(take) else {}
            rows.append({**outcome, **extras, "call": call})
    return rows


# The single place where the read-summary -> judge -> record-judgment ->
# summary-write sequence for a scope runs. Both agent (MCP ``strata_contribute``
# / ``strata_rejudge``) and operator (HTTP ``POST /contribute``) surfaces route
# through ``run_contribution`` / ``rejudge_contribution`` so the serialization
# invariant lives in exactly one place.
# ---------------------------------------------------------------------------

# The per-scope lock registry lives in strata.locks (extracted for ADR 0008 —
# strata.operator's correction primitives (operator_supersede/operator_retire)
# must serialize under this SAME lock, and importing strata.app from
# strata.operator would cycle back here, since this module also needs
# strata.operator.operator_memory_binding for judge inputs). `_scope_lock` is
# imported at module top under this name so every call site below is unchanged.


@dataclass
class ContributionOutcome:
    """The result of running (or re-judging) a contribution through the choke point."""

    contribution_id: str
    decision: Literal["accept_as_directive", "accept_as_context", "decline"]
    reasoning: str
    summary_updated: bool
    watermark_before: str | None = None
    """#234 §8, the self-trigger: the TARGET scope's own
    :func:`~strata.perspective.perspective_watermark` immediately before this
    judgment ran, read under the SAME ``_scope_lock`` the judgment itself
    runs under (set inside :func:`_judge_and_record`/
    :func:`_judge_batch_and_record`, never by a caller outside the lock) —
    ``None`` if it could not be computed (best-effort, never load-bearing for
    the judgment itself)."""

    watermark_after: str | None = None
    """#234 §8: the same scope's watermark immediately after, same lock. The
    caller (the contributing session's own MCP layer) advances ITS OWN read
    receipt to this value ONLY IF its receipt still matched
    ``watermark_before`` at compare time — exact because both values were
    read under the lock that serializes the write; if something ELSE had
    already moved the scope before this write, the receipt is left as is and
    the session is correctly told it is still stale."""


def _scope_watermark(
    scope_id: str, *, fleet: FleetConfig, record_store: RecordStore, summary_store: SummaryStore
) -> str | None:
    """#234 §8: best-effort :func:`~strata.perspective.perspective_watermark` for
    *scope_id* — ``None`` on any failure (an unknown scope, a disk error), the
    same discipline as the engine's other mechanical-measurement helpers:
    never load-bearing for the judgment itself."""
    try:
        return perspective_watermark(
            scope_id,
            fleet=fleet,
            summary_store=summary_store,
            operator_reader=lambda s: read_operator_layer(
                s, summaries_dir=str(summary_store.summaries_dir)
            ),
            change_event_reader=lambda s: record_store.list_change_events(scope_id=s),
        )
    except Exception:  # noqa: BLE001 — mechanical measurement, never load-bearing
        return None


class JudgeUnavailable(Exception):
    """Raised when the scope-manager's judgment fails during a contribution.

    The contribution is already in the record (issue #57 — the record never
    lies) and a judgment-attempt-failed *event* has been recorded against it,
    but no judgment exists: a verdict is an exercise of scope authority and no
    component outside the authority chain may forge one. Carries
    ``contribution_id`` so the caller routes a retry to re-judge
    (``strata_rejudge`` / :func:`rejudge_contribution`) instead of appending a
    duplicate contribution.

    Still exactly one contribution per error under ADR 0011 D3: a failed BATCH
    call raises one of these per member, each carrying its own contribution id
    and each with its own attempt row, so every waiting caller learns which
    contribution of its own to re-judge — never someone else's.
    """

    def __init__(self, contribution_id: str, error_class: str, message: str) -> None:
        self.contribution_id = contribution_id
        self.error_class = error_class
        super().__init__(message)


@dataclass
class _JudgeInputs:
    """The scope state one judgment call is judged against.

    Read once per call — per BATCH on the coalescing path (ADR 0011 D3), which
    is what makes N contributions cost one prompt instead of N.
    """

    current_summary: ScopeSummary | None
    ancestor_directives: list[tuple[str, list[Directive]]]
    recent_contributions: list[RecentContribution]
    entitlement: object
    operator_memory: list
    current_publication: list
    peer_publications: list
    parent_publication: tuple[str, list] | None


def _read_judge_inputs(
    *,
    scope: Scope,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    recency_window_size: int = RECENCY_WINDOW_SIZE,
) -> _JudgeInputs:
    """Read everything the scope-manager judges against, under the caller's lock."""
    current_summary = summary_store.read(scope.id)
    # ADR 0011 D2: the recency window is a mechanical digest built from the
    # record — (contribution, state, judgment notes) triples, not verbatim
    # text. The contributions under judgment were appended before this read, so
    # they are in their own window as `pending` rows.
    recent_contributions = record_store.list_recent_contributions(
        scope_id=scope.id, limit=recency_window_size
    )

    # Resolve what binds this scope from above (ADR 0004 D2, ADR 0015 D2): the
    # ancestor walk, root-first, the SAME one `compose_perspective` reads. The
    # caller does the graph traversal; the manager is a pure judgment primitive
    # that receives the resolved walk. It is the whole chain, not the immediate
    # parent alone — a grandparent's directive binds this scope just as hard,
    # and the judge that could not see it was judging against a different
    # picture from the agent's.
    parent_scope = fleet.inter_stratum_parent(scope.id)
    ancestors = ancestor_directives(scope.id, fleet=fleet, summary_store=summary_store)

    # Judge-aware rendering (ADR 0008 D3): the operator memory binding this
    # scope (attached here or at any inter-stratum ancestor) is rendered to
    # the scope-manager as a binding input, alongside the parent summary.
    operator_memory = operator_memory_binding(
        scope.id, fleet=fleet, summaries_dir=summary_store.summaries_dir
    )

    # ADR 0007 D3/D5: this scope's own current publication, and the
    # publications of every peer scope referenced by this scope's chain —
    # the rendered evidence the judge's withdraw_published verdict and the
    # #79 admission rule's "peer X published this" check are checked against.
    entitlement = fleet.entitlement_view(scope.id)
    current_publication = read_publication(scope.id, summaries_dir=str(summary_store.summaries_dir))
    peer_publications = [
        (peer.id, read_publication(peer.id, summaries_dir=str(summary_store.summaries_dir)))
        for peer in sorted(entitlement.referenced_peers, key=lambda s: s.id)
    ]
    # ADR 0014 (Phase A finding 1): the chain parent's publication, which ADR
    # 0013 D2 composes into this scope's perspective. Until now no judge had
    # ever seen it — the one composed input missing from the judge's view, and
    # the one an input-change refresh triggered by a parent publish/withdraw
    # has to judge against. Read as its own pair, not folded into
    # peer_publications: a chain edge is not a reference edge, and the judge is
    # told which is which.
    parent_publication = (
        (
            parent_scope.id,
            read_publication(parent_scope.id, summaries_dir=str(summary_store.summaries_dir)),
        )
        if parent_scope is not None
        else None
    )
    return _JudgeInputs(
        current_summary=current_summary,
        ancestor_directives=ancestors,
        recent_contributions=recent_contributions,
        entitlement=entitlement,
        operator_memory=operator_memory,
        current_publication=current_publication,
        peer_publications=peer_publications,
        parent_publication=parent_publication,
    )


#: Aron's own number (P6 part 2): a naming instruction, not a budget the engine
#: enforces, so a hard cap keeps the prompt itself bounded regardless of how many
#: examined items a long-lived scope accumulates.
_EXAMINED_CONTEXT_CAP = 10


def _takes_kwarg(method: object, name: str) -> bool:
    """Whether *method* accepts the keyword *name* (a named parameter or ``**kwargs``).

    The lineage view is an optional input of the real scope-manager. A stand-in judge with a
    fixed signature (an eval harness, a test double) never asked for it and must not be
    handed it."""
    try:
        params = inspect.signature(method).parameters  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


class _AnyJudge:
    """The judge object, calling it without ``context_lines`` when it can't take it (1.25 B2).

    A judge object may be a stand-in or a user's wrapper with an older signature: it is then
    called exactly as before. A wrapper that takes ``**kwargs`` and forwards them to an older
    judge says so only by raising, so that one call is repeated without it."""

    def __init__(self, judge: object) -> None:
        self._judge = judge

    def judge(self, **kwargs: Any) -> Any:
        return self._call("judge", kwargs)

    def judge_batch(self, **kwargs: Any) -> Any:
        return self._call("judge_batch", kwargs)

    def condense(self, **kwargs: Any) -> Any:
        return self._call("condense", kwargs)

    #: optional inputs an older judge object never asked for (1.25 B2; #322 ``automation``)
    _OPTIONAL = ("context_lines", "automation")

    def _call(self, name: str, kwargs: dict) -> Any:
        method = getattr(self._judge, name)
        for key in self._OPTIONAL:
            if key in kwargs and not _takes_kwarg(method, key):
                del kwargs[key]
        while True:
            try:
                return method(**kwargs)
            except TypeError as exc:
                key = next(
                    (k for k in self._OPTIONAL if k in kwargs and f"'{k}'" in str(exc)), None
                )
                if key is None:
                    raise
                del kwargs[key]


def _context_item_facts(
    contribution_id: str,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> tuple[int, str]:
    """``(tier, admitted_at)`` of a context note, for the condensation order: tier 0 when newer
    context supersedes it, 2 when an outcome has TESTED it (the three examined states of ADR
    0017 P6), else 1 (unexamined). An id the record does not know reads as unexamined and
    undated, which can only make a check less strict, never invent an inversion."""
    contribution = record_store.get_contribution(contribution_id)
    if contribution is None:
        return 1, ""
    if record_store.is_context_superseded(contribution_id):
        return 0, contribution.created_at
    evidence = standing_evidence(record_store, fleet, contribution_id, summary_store=summary_store)
    examined = (
        any(e.replaced_kind is None and e.correction_pending_kind is None for e in evidence)
        or record_store.claim_event_for(contribution_id) is not None
        or contribution.raised_from is not None
    )
    return (2 if examined else 1), contribution.created_at


def _resolve_lineage_view(
    scope_id: str,
    current_summary: ScopeSummary | None,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> list[LineageLineView] | None:
    """The stored lineage of the CURRENT context as the judge is shown it (per line: note id,
    admission date, state), or ``None`` when none is stored for exactly this text."""
    if current_summary is None:
        return None
    stored = record_store.context_lineage_for(scope_id, context_hash(current_summary.context))
    if not stored:
        return None
    view = []
    for entry in stored:
        items = []
        for note_id in entry.sources:
            tier, admitted = _context_item_facts(
                note_id, fleet=fleet, record_store=record_store, summary_store=summary_store
            )
            items.append((note_id, admitted[:10] or "?", TIER_LABELS[tier]))
        view.append(LineageLineView(entry.line, tuple(items)))
    return view


def _check_line_scopes(
    scope: Scope,
    written: ScopeSummary,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> None:
    """#282: after a summary write, flag each changed line that names a scope its sources do not.
    Records metric events only, and never fails the write."""
    try:
        config_path = _memory_settings.project_config_path()
        if not _memory_settings.read(config_path, _memory_settings.SUMMARY_SCOPE_CHECK):
            return
        texts = ItemTexts(record_store=record_store, summary_store=summary_store, fleet=fleet)
        scope_ids = [s.id for s in fleet.scopes]
        events, unchecked = [], 0
        for line in record_store.context_lines_at(scope.id, written.version):
            if line.since_version != written.version:
                continue
            others = named_scopes(line.text, scope_ids, scope.id)
            if not others:
                continue
            sources = source_texts(line.rests_on, texts.of(line.rests_on))
            if sources is None:
                unchecked += 1
                continue
            present = source_scopes(
                line.rests_on,
                record_store=record_store,
                fleet=fleet,
                summaries_dir=str(summary_store.summaries_dir),
            )
            named = unsourced_scopes(others, sources, present)
            if named:
                record_store.add_summary_scope_flag(scope.id, written.version, line, named)
                detail = {
                    "version": written.version,
                    "line": line.position,
                    "line_id": line.line_id,
                    "scope_ids": named,
                }
                events.append(_MetricEvent(FLAG_KIND, scope_id=scope.id, detail=detail))
        if unchecked:
            events.append(_MetricEvent(UNCHECKED_KIND, scope_id=scope.id, value=unchecked))
        record_store.record_metric_events(events)
    except Exception:  # noqa: BLE001
        _logger.warning("summary scope check failed for scope %r", scope.id, exc_info=True)


def _record_lineage(
    *,
    scope: Scope,
    previous_summary: ScopeSummary | None,
    written: ScopeSummary,
    judgment: ScopeManagerJudgment | ScopeManagerBatchJudgment,
    judged_contribution_ids: Sequence[str],
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    removed_by: str = "judge",
    ref: str | None = None,
) -> list[dict]:
    """After a summary write: record the context's lineage and the order check, one
    `condensation_order_checks` row per write that changed the context (measured or not)."""
    allowed = {c.id for c in record_store.list_accepted_context_contributions(scope_id=scope.id)}
    allowed.update(judged_contribution_ids)

    def foreign(note_id: str) -> bool:
        other = record_store.get_contribution(note_id)
        return other is not None and other.scope_id != scope.id

    raw_lineage = getattr(judgment, "context_lineage", None)
    offered = bool(getattr(judgment, "lineage_offered", False))
    plan = getattr(judgment, "context_plan", None)
    events = []
    if getattr(judgment, "new_context_fallback", False):
        events.append(_MetricEvent("new_context_fallback", scope_id=scope.id))
    if plan:
        # 1.25 B2: each written line says what it rests on; only this scope's notes (and the
        # published items the verdict declared) count, anything else is unknown
        known = allowed | set(getattr(judgment, "context_sources", None) or [])
        unsourced = 0
        for line in plan:
            if not line["changed"]:
                continue
            line["rests_on"] = [i for i in line["rests_on"] if i in known] or [UNKNOWN_SOURCE]
            unsourced += line["rests_on"] == [UNKNOWN_SOURCE]
        if unsourced:
            events.append(_MetricEvent("context_op_no_sources", scope_id=scope.id, value=unsourced))
        by_text = {line["text"]: line["rests_on"] for line in plan}
        raw_lineage = [
            {
                "line": number,
                "sources": [i for i in by_text.get(text, judged_contribution_ids) if i in allowed],
            }
            for number, text in enumerate(context_lines(written.context), start=1)
        ]
        offered = True
    record_context_write(
        scope_id=scope.id,
        previous_context=previous_summary.context if previous_summary else None,
        new_context=written.context,
        summary_version=written.version,
        raw_lineage=raw_lineage,
        offered=offered,
        judged_ids=list(judged_contribution_ids),
        allowed_ids=allowed,
        foreign=foreign,
        info=lambda note_id: _context_item_facts(
            note_id, fleet=fleet, record_store=record_store, summary_store=summary_store
        ),
        record_store=record_store,
    )
    if previous_summary is not None:  # the rows the drops are measured against
        record_store.sync_context_lines(
            scope.id, previous_summary.version, previous_summary.context
        )
    record_store.sync_context_lines(scope.id, written.version, written.context)
    if plan:
        record_store.apply_context_plan(scope.id, written.version, plan)
    _check_line_scopes(scope, written, fleet, record_store, summary_store)
    if events:
        record_store.record_metric_events(events, retention_days=_retention_days())
    return record_store.settle_line_drops(
        scope.id,
        written.version,
        removed_by=removed_by,
        ref=ref or ", ".join(judged_contribution_ids) or None,
        previous_version=previous_summary.version if previous_summary else None,
        reasons=getattr(judgment, "removed_reasons", None),
    )


def _context_line_rows(
    scope_id: str, summary: ScopeSummary | None, record_store: RecordStore
) -> list | None:
    """The stored line rows of *summary*'s context, or ``None`` when they can't be had."""
    if summary is None or not summary.context.strip():
        return None
    try:
        return record_store.sync_context_lines(scope_id, summary.version, summary.context)
    except Exception:  # noqa: BLE001 — the judge is then shown derived ids
        _logger.warning("context lines of %s not synced", scope_id, exc_info=True)
        return None


def _resolve_examined_context(
    *,
    scope_id: str,
    current_summary: ScopeSummary | None,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> list[ExaminedContextItem]:
    """This scope's own accepted context items an outcome has TESTED (ADR 0017
    P6 part 2) — corroborated, correcting, or raised, the same three examined
    states P6 part 1's ``state_at_drop`` derives, applied live against what is
    CURRENTLY verbatim in the scope's own context rather than at drop time.
    Newest first, capped at :data:`_EXAMINED_CONTEXT_CAP`.

    Priority corroborated > correcting > raised, same as part 1: an item that
    is both corroborated and its own correcting content is named once, as the
    stronger fact.
    """
    if current_summary is None or not current_summary.context.strip():
        return []
    candidates = record_store.list_accepted_context_contributions(scope_id=scope_id)
    present = present_context_contributions(current_summary.context, candidates)
    present = sorted(present, key=lambda c: c.created_at, reverse=True)

    items: list[ExaminedContextItem] = []
    for contribution in present:
        if len(items) >= _EXAMINED_CONTEXT_CAP:
            break
        evidence = standing_evidence(
            record_store, fleet, contribution.id, summary_store=summary_store
        )
        held_count = sum(
            1 for e in evidence if e.replaced_kind is None and e.correction_pending_kind is None
        )
        correcting_event = record_store.claim_event_for(contribution.id)
        if held_count > 0:
            items.append(
                ExaminedContextItem(
                    contribution_id=contribution.id,
                    content=contribution.content,
                    kind="corroborated",
                    detail=f"{held_count} held outcome{'s' if held_count != 1 else ''}",
                )
            )
        elif correcting_event is not None:
            items.append(
                ExaminedContextItem(
                    contribution_id=contribution.id,
                    content=contribution.content,
                    kind="correcting",
                    detail=f"corrects {correcting_event.item_id}",
                )
            )
        elif contribution.raised_from is not None:
            items.append(
                ExaminedContextItem(
                    contribution_id=contribution.id,
                    content=contribution.content,
                    kind="raised",
                    detail=f"evidence from {contribution.contributor.scope_id}",
                )
            )
    return items


def _resolve_adopted_proposal(
    contribution: Contribution, *, record_store: RecordStore
) -> Contribution | None:
    """The held proposal *contribution* adopts, or ``None`` when it adopts none.

    :func:`validate_adopted_from` already guaranteed the proposal exists at the
    write boundary, and the record is append-only, so a set ``adopted_from``
    always resolves.
    """
    if contribution.adopted_from is None:
        return None
    proposal = record_store.get_contribution(contribution.adopted_from)
    assert proposal is not None, (
        "adopted_from unresolvable at judge time — validate_adopted_from should have "
        "rejected this contribution at the write boundary"
    )
    return proposal


def _retention_days() -> int:
    """``[metrics] metrics_retention_days`` from the project's config (default 90; 0 keeps all)."""
    return _memory_settings.read(
        _memory_settings.project_config_path(), _memory_settings.METRICS_RETENTION_DAYS
    )


def _proposal_inputs(
    judgment: ScopeManagerJudgment | ScopeManagerBatchJudgment, contribution_id: str
) -> list[DirectiveProposalInput]:
    """The wording suggestions and ratifications *contribution_id*'s verdict produced (ADR 0020
    D10/D13), ready to be written in the same transaction as its judgment row."""
    return [
        DirectiveProposalInput(kind=p.kind, wording=p.wording, note=p.note or None)
        for p in judgment.directive_proposals
        if p.contribution_id == contribution_id
    ]


def _file_removal_proposals(
    judgment: ScopeManagerJudgment | ScopeManagerBatchJudgment,
    *,
    scope_id: str,
    record_store: RecordStore,
) -> None:
    """File every removal the authority gate did not apply as a ``judge_proposal`` candidate
    (ADR 0020 D1): one row per (directive, contribution), the contribution as evidence, the
    judge's own reason as the note. An open row for the same directive is not duplicated."""
    for proposal in judgment.removal_proposals:
        record_store.open_retirement_candidate(
            directive_id=proposal.directive_id,
            scope_id=scope_id,
            ground="judge_proposal",
            evidence_ids=[proposal.contribution_id] if proposal.contribution_id else [],
            note=proposal.note or None,
        )


def _reset_call_log(scope_manager: object) -> None:
    """Forget the calls an earlier attempt on this thread left in the manager's log."""
    drain = getattr(scope_manager, "drain_call_log", None)
    if drain is not None:
        drain()


def _record_outcomes(
    scope_manager: object,
    *,
    scope_id: str,
    record_store: RecordStore,
    results: Sequence[tuple[str, str, str | None]],
) -> None:
    """Slice 2b: ONE ``judgment_outcome`` row per attempt: ``results`` is
    ``(contribution_id, outcome, error_class)`` (outcome: the decision, or ``failed``). Carries the
    judge calls the attempt used (tokens summed, stop reasons); a batch's members share its totals
    and say so with ``batch_size``. A verdict first closes the scope's open memory_health item.
    Best-effort: a metrics failure never changes a judgment."""
    try:
        drain = getattr(scope_manager, "drain_call_log", None)
        calls = drain() if drain is not None else []
        judged_ids = [c for c, outcome, _e in results if outcome != "failed"]
        if judged_ids:
            record_store.lapse_held_condenses(
                scope_id, contribution_ids=judged_ids, note="the contribution got a verdict"
            )
        if any(outcome != "failed" for _c, outcome, _e in results):
            _pending.close_memory_health(
                record_store, scope_id, config_path=_memory_settings.project_config_path()
            )
        record_store.record_metric_events(
            [
                _MetricEvent(
                    _metrics.KIND_JUDGMENT_OUTCOME,
                    scope_id=scope_id,
                    detail={
                        "contribution_id": contribution_id,
                        "outcome": outcome,
                        "error_class": error_class,
                        "judge_calls": len(calls),
                        "input_tokens": sum(c["input_tokens"] for c in calls),
                        "output_tokens": sum(c["output_tokens"] for c in calls),
                        "stop_reasons": [c["stop_reason"] for c in calls],
                        "batch_size": len(results),
                    },
                )
                for contribution_id, outcome, error_class in results
            ],
            retention_days=_retention_days(),
        )
        _alerts.on_outcomes(record_store, scope_id)
        _alerts.on_engine_event(record_store)  # a judgment attempt is an engine event
    except Exception:  # noqa: BLE001 — a metric must never change a judgment
        _logger.warning("judgment outcome rows could not be written", exc_info=True)


def _record_context_rows(
    record_store: RecordStore,
    scope_id: str,
    previous_summary: ScopeSummary | None,
    written: ScopeSummary,
    summary_max_words: int,
    *,
    condense_dropped: Sequence[str] | None = None,
    lineage_warnings: Sequence[str] = (),
    partial: bool = False,
    notice_restored: Sequence[str] = (),
) -> None:
    """Slice 2b: after a summary write that changed the context, ``context_size`` always,
    ``context_shrink`` when it got smaller (``drastic`` is the guard's rule A predicate, evaluated
    even where nothing held the write), and ``over_budget_after_reask`` when the context written
    is still over budget (the overflow re-ask is the last step before the write)."""
    try:
        old = previous_summary.context if previous_summary is not None else None
        new = written.context
        if old is not None and old.strip() == new.strip():
            return
        old_words, new_words = len((old or "").split()), len(new.split())
        over = new_words > summary_max_words
        events = [
            _MetricEvent(
                _metrics.KIND_CONTEXT_SIZE,
                scope_id=scope_id,
                detail={"words": new_words, "budget": summary_max_words, "over": over},
            )
        ]
        if old_words and new_words < old_words:
            config_path = _memory_settings.project_config_path()
            is_condense = condense_dropped is not None
            shrink = {
                "old_words": old_words,
                "new_words": new_words,
                "ratio": round(new_words / old_words, 3),
                "drastic": _context_guard.is_drastic(
                    old_words,
                    new_words,
                    budget=summary_max_words,
                    min_words=_memory_settings.read(
                        config_path, _memory_settings.CONTEXT_LOSS_MIN_WORDS
                    ),
                    floor=_memory_settings.read(
                        config_path,
                        _memory_settings.CONDENSE_LOSS_FLOOR
                        if is_condense
                        else _memory_settings.CONTEXT_LOSS_FLOOR,
                    ),
                ),
            }
            if is_condense:
                # a condense that drops notes leaves its drop list visible (ADR 0020, CEO 12-20)
                shrink["source"] = "condense"
                shrink["partial"] = partial
                shrink["dropped_note_ids"] = list(condense_dropped or [])
                if lineage_warnings:
                    shrink["lineage_warnings"] = list(lineage_warnings)
                    _logger.warning("condense lineage: %s", "; ".join(lineage_warnings))
            if notice_restored:
                shrink["notice_restored"] = list(notice_restored)
            events.append(
                _MetricEvent(_metrics.KIND_CONTEXT_SHRINK, scope_id=scope_id, detail=shrink)
            )
        elif notice_restored:
            events[0].detail["notice_restored"] = list(notice_restored)
        if over:
            events.append(
                _MetricEvent(
                    _metrics.KIND_OVER_BUDGET_AFTER_REASK,
                    scope_id=scope_id,
                    detail={"words": new_words, "budget": summary_max_words},
                )
            )
        record_store.record_metric_events(events, retention_days=_retention_days())
        _alerts.on_context(record_store, scope_id, over=over)
    except Exception:  # noqa: BLE001 — a metric must never change a write
        _logger.warning("context rows could not be written", exc_info=True)


def _flush_truncation_events(
    scope_manager: object, *, scope_id: str, record_store: RecordStore
) -> None:
    """Persist the judge_output_truncated / judge_retry_higher_limit rows the manager collected.
    Best-effort: a metric write never changes a judgment."""
    drain = getattr(scope_manager, "drain_truncation_events", None)
    if drain is None:
        return
    try:
        events = [
            _MetricEvent(e.kind, scope_id=scope_id, value=e.value, detail=e.detail) for e in drain()
        ]
        if events:
            record_store.record_metric_events(events, retention_days=_retention_days())
    except Exception:  # noqa: BLE001 — a metric must never change a judgment
        _logger.warning("truncation metric rows could not be written", exc_info=True)


def _check_context_write(
    judgment: ScopeManagerJudgment | ScopeManagerBatchJudgment,
    *,
    scope: Scope,
    contributions: Sequence[Contribution],
    previous_summary: ScopeSummary | None,
    record_store: RecordStore,
    scope_manager: object,
    summary_max_words: int,
) -> None:
    """The context-loss guard (1.24 slice 2a): raise :class:`ContextLossHold` when the context
    this judgment would write loses the old one (rule A) or notes it rested on with no drop
    recorded (rule B). Runs on the FINAL context, before anything is recorded or written, so a
    hold leaves the contribution pending. Never silent: the hold writes a ``context_loss_hold``
    metric row. Rule B needs stored lineage (or the judgment's own lineage); without it only
    rule A applies."""
    summary_max_words = summary_budget(scope, summary_max_words)
    new_summary = judgment.new_summary
    if (
        previous_summary is None
        or new_summary is None
        or getattr(judgment, "decision", "") == "decline"
    ):
        return
    config_path = (
        getattr(scope_manager, "config_path", None) or _memory_settings.project_config_path()
    )
    floor = _memory_settings.read(config_path, _memory_settings.CONTEXT_LOSS_FLOOR)
    min_words = _memory_settings.read(config_path, _memory_settings.CONTEXT_LOSS_MIN_WORDS)
    old, new = previous_summary.context, new_summary.context
    rested: list[str] = []
    carried: set[str] = set()
    recorded: set[str] = set()
    try:
        candidates = record_store.list_accepted_context_contributions(scope_id=scope.id)
        recorded.update(dropped_context_contribution_ids(old, new, candidates))
        carried.update(c.id for c in present_context_contributions(new, candidates))
        recorded.update(
            i for c in contributions for i in supersedes_ids(getattr(c, "supersedes", None))
        )
        raw = getattr(judgment, "context_lineage", None)
        stored = record_store.context_lineage_for(scope.id, context_hash(old))
        if stored and raw is not None:
            rested = sorted({i for entry in stored for i in entry.sources})
            for entry in raw:
                sources = (
                    entry.get("sources")
                    if isinstance(entry, dict)
                    else getattr(entry, "sources", ())
                )
                carried.update(i for i in sources or () if isinstance(i, str))
    except Exception:  # noqa: BLE001 — rule B is best-effort; rule A below still runs
        _logger.warning("context-loss guard could not read lineage for %r", scope.id, exc_info=True)
        rested = []
    finding = _context_guard.evaluate(
        old,
        new,
        budget=summary_max_words,
        min_words=min_words,
        floor=floor,
        rested_ids=rested,
        carried_ids=carried,
        recorded_ids=recorded,
    )
    if finding is None:
        new = _restore_declared_notices(
            judgment,
            old,
            new,
            scope=scope,
            contributions=contributions,
            config_path=config_path,
            record_store=record_store,
            carried=carried,
        )
        _restore_notices(
            judgment,
            old,
            new,
            scope=scope,
            contributions=contributions,
            config_path=config_path,
            record_store=record_store,
        )
        return
    detail: dict = {
        "rule": finding.rule,
        "old_words": finding.old_words,
        "new_words": finding.new_words,
        "lost_ids": finding.lost_ids,
        "contribution_ids": [c.id for c in contributions],
    }
    if len(contributions) == 1:
        detail["contribution_id"] = contributions[0].id
    try:
        record_store.record_metric_events(
            [_MetricEvent("context_loss_hold", scope_id=scope.id, detail=detail)],
            retention_days=_retention_days(),
        )
        _alerts.on_hold(record_store, scope.id, detail)
    except Exception:  # noqa: BLE001 — the hold itself stands even if the row cannot be written
        _logger.warning("context_loss_hold metric row could not be written", exc_info=True)
    raise _context_guard.ContextLossHold(finding)


def _restored_notice_lines(
    record_store: RecordStore, scope_id: str, contribution_ids: Sequence[str]
) -> list[str]:
    """The lines the verdict path re-inserted for these contributions (the ``notice_restored``
    row written when the context was checked)."""
    try:
        wanted = set(contribution_ids)
        for row in record_store.list_metric_events(
            kind=_metrics.KIND_NOTICE_RESTORED, scope_id=scope_id, descending=True, limit=5
        ):
            detail = row["detail"] or {}
            if wanted & set(detail.get("contribution_ids") or ()):
                return list(detail.get("lines") or [])
    except Exception:  # noqa: BLE001 — a metric lookup must never change a write
        return []
    return []


def _hold_unacked_declared_drops(
    dropped: Sequence[str],
    *,
    candidates: Sequence[Contribution],
    scope: Scope,
    parsed: Any,  # noqa: ANN401
    ids: Sequence[str],
    old_words: int,
    version: int,
    config_path: object,
    record_store: RecordStore,
) -> None:
    """Slice 4 (D9): a condense that drops a DECLARED notice while a scope its change event reached
    has not yet been delivered it is held (0035 review item, "declared notice not yet
    acknowledged"). After every audience scope has it, the drop is allowed. Past
    ``pending_escalate_days`` the held item shows as escalated, derived when it is read
    (:func:`strata.notices.overdue_holds`); the operator can approve it."""
    by_id = {c.id: c for c in candidates}
    unacked = _notices.declared_unacked(
        record_store,
        [by_id[i] for i in dict.fromkeys(dropped) if i in by_id],
        config_path=config_path,  # type: ignore[arg-type]
    )
    if not unacked:
        return
    names = ", ".join(sorted(unacked))
    waiting = sorted({u.scope_id for scopes in unacked.values() for u in scopes})
    reason = f"{_notices.HOLD_REASON}: {names} (not yet delivered to {', '.join(waiting)})"
    _alerts.on_hold(
        record_store, scope.id, {"rule": "notice", "source": "condense", "reason": reason}
    )
    try:
        record_store.append_held_condense(
            scope_id=scope.id,
            contribution_ids=list(ids),
            new_context=parsed.new_context,
            lineage=parsed.raw_lineage,
            dropped_note_ids=parsed.dropped,
            old_words=old_words,
            new_words=words_of(parsed.new_context),
            summary_version=version,
            reason=reason,
        )
    except Exception:  # noqa: BLE001 — the hold stands; the operator item is best-effort
        _logger.warning("held condense could not be stored", exc_info=True)
    raise CondenseFailed("CondenseNoticeHold", reason)


def _restore_declared_notices(
    judgment: ScopeManagerJudgment | ScopeManagerBatchJudgment,
    old: str,
    new: str,
    *,
    scope: Scope,
    contributions: Sequence[Contribution],
    config_path: object,
    record_store: RecordStore,
    carried: set[str],
) -> str:
    """Slice 4 (D9), verdict path: a DECLARED notice in the old context that the new context no
    longer represents (verbatim, or by lineage) while a reached scope has not been delivered it is
    written back: appended to the new context, or, for a blank context, written AS the context.
    Never a silent loss. Returns the context to keep (``new`` when nothing was lost)."""
    candidates = record_store.list_accepted_context_contributions(scope_id=scope.id)
    gone_ids = set(dropped_context_contribution_ids(old, new, candidates))
    gone = [c for c in candidates if c.id in gone_ids and c.id not in carried]
    unacked = _notices.declared_unacked(
        record_store,
        gone,
        config_path=config_path,  # type: ignore[arg-type]
    )
    if not unacked:
        return new
    by_id = {c.id: c for c in gone}
    lines = [" ".join(by_id[i].content.split()) for i in unacked]
    text = (new.rstrip("\n") + "\n" if new.strip() else "") + "\n".join(lines)
    judgment.new_summary = judgment.new_summary.model_copy(  # type: ignore[union-attr]
        update={"context": text}
    )
    if getattr(judgment, "new_context", None) is not None:
        judgment.new_context = text
    _logger.warning("notice_restored: %d declared notice(s) written back", len(lines))
    try:
        record_store.record_metric_events(
            [
                _MetricEvent(
                    _metrics.KIND_NOTICE_RESTORED,
                    scope_id=scope.id,
                    detail={
                        "lines": [ln[:200] for ln in lines],
                        "declared": True,
                        "blank_context": not new.strip(),
                        "words_before": words_of(new),
                        "words_after": words_of(text),
                        "contribution_ids": [c.id for c in contributions],
                    },
                )
            ],
            retention_days=_retention_days(),
        )
    except Exception:  # noqa: BLE001 — a metric must never change a write
        _logger.warning("notice_restored metric row could not be written", exc_info=True)
    return text


def _restore_notices(
    judgment: ScopeManagerJudgment | ScopeManagerBatchJudgment,
    old: str,
    new: str,
    *,
    scope: Scope,
    contributions: Sequence[Contribution],
    config_path: object,
    record_store: RecordStore,
) -> None:
    """Slice 2c ruling 4 (amended): EVERY context write keeps the old lines that record a
    correction, retirement or withdrawal (a heuristic lexicon, ``condense_notice_markers``). On the
    verdict path a missing line is RE-INSERTED verbatim at the end of the new context (so the
    judge's lineage line numbers stay valid) and a ``notice_restored`` row names it. Never a hold:
    a false match only over-keeps a line. The restore may take the context over budget; the next
    attempt's condense handles that."""
    markers = _memory_settings.read(
        config_path,  # type: ignore[arg-type]
        _memory_settings.CONDENSE_NOTICE_MARKERS,
    )
    if not new.strip():
        return  # a blank verdict is not patched with marker lines (known gap); declared: above
    lost = _condense_missing_notices(_condense_notice_lines(old, markers), new)
    if not lost:
        return
    restored = [" ".join(ln.split()) for ln in lost]
    text = (new.rstrip("\n") + "\n" if new.strip() else "") + "\n".join(restored)
    judgment.new_summary = judgment.new_summary.model_copy(  # type: ignore[union-attr]
        update={"context": text}
    )
    if getattr(judgment, "new_context", None) is not None:
        judgment.new_context = text
    _logger.warning("notice_restored: %d line(s) re-inserted into the context", len(restored))
    try:
        record_store.record_metric_events(
            [
                _MetricEvent(
                    _metrics.KIND_NOTICE_RESTORED,
                    scope_id=scope.id,
                    detail={
                        "lines": [ln[:200] for ln in restored],
                        "words_before": words_of(new),
                        "words_after": words_of(text),
                        "contribution_ids": [c.id for c in contributions],
                    },
                )
            ],
            retention_days=_retention_days(),
        )
    except Exception:  # noqa: BLE001 — a metric must never change a write
        _logger.warning("notice_restored metric row could not be written", exc_info=True)


def _condense_drop_rows(
    dropped_ids: Sequence[str],
    *,
    candidates: Sequence[Contribution],
    words_before: int,
    words_after: int,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> list[tuple[str, str, int, int]]:
    """``condensation_drops`` rows for a condense's dropped notes, in an amendment's states."""
    by_id = {c.id: c for c in candidates}
    rows: list[tuple[str, str, int, int]] = []
    for dropped_id in dropped_ids:
        evidence = standing_evidence(record_store, fleet, dropped_id, summary_store=summary_store)
        if any(e.replaced_kind is None and e.correction_pending_kind is None for e in evidence):
            state = "corroborated"
        elif record_store.claim_event_for(dropped_id) is not None:
            state = "correcting"
        elif dropped_id in by_id and by_id[dropped_id].raised_from is not None:
            state = "raised"
        else:
            state = "unexamined"
        rows.append((dropped_id, state, words_before, words_after))
    return rows


def _condense_first(
    *,
    scope: Scope,
    contributions: Sequence[Contribution],
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_manager: ScopeManager,
    summary_max_words: int,
) -> ScopeSummary | None:
    """1.24 slice 2c: when the scope's context is over its budget, condense it in a call of its
    own BEFORE the verdict. Returns the summary it wrote, or ``None`` when nothing ran (within
    budget, ``condense_enabled`` false, or a judge with no ``condense``). Raises
    :class:`CondenseFailed` when a check fails: nothing is written then, and the caller skips the
    verdict, so the contribution stays pending. The caller holds the scope lock."""
    summary_max_words = summary_budget(scope, summary_max_words)
    config_path = (
        getattr(scope_manager, "config_path", None) or _memory_settings.project_config_path()
    )
    if not _memory_settings.read(config_path, _memory_settings.CONDENSE_ENABLED):
        return None
    condense = getattr(scope_manager, "condense", None)
    current = summary_store.read(scope.id)
    if condense is None or current is None or words_of(current.context) <= summary_max_words:
        return None
    old = current.context
    old_words = words_of(old)
    ids = [c.id for c in contributions]
    _reset_call_log(scope_manager)
    try:
        candidates = record_store.list_accepted_context_contributions(scope_id=scope.id)
        by_id = {c.id: c for c in candidates}
        allowed = set(by_id)
        stored = record_store.context_lineage_for(scope.id, context_hash(old))
        if stored:
            note_ids = list(dict.fromkeys(i for e in stored for i in e.sources if i in by_id))
        else:
            note_ids = [c.id for c in present_context_contributions(old, candidates)]
        target = _condense_target(
            summary_max_words,
            _memory_settings.read(config_path, _memory_settings.CONDENSE_TARGET_RATIO),
        )
        shown = lines_for(current.context, _context_line_rows(scope.id, current, record_store))
        message = _condense_input(
            old,
            summary_max_words,
            [(i, by_id[i].content) for i in note_ids],
            {e.line: e.sources for e in stored or []},
            target,
            line_ids=[x.line_id for x in shown if x.text.strip()],
        )

        def foreign(note_id: str) -> bool:
            other = record_store.get_contribution(note_id)
            return other is not None and other.scope_id != scope.id

        markers = _memory_settings.read(config_path, _memory_settings.CONDENSE_NOTICE_MARKERS)
        required = _condense_notice_lines(old, markers)
        required_words = sum(words_of(ln) for ln in required)

        def hold_notices(why: str, proposal: str, raw: Sequence[object], dropped: Sequence[str]):
            """Keep the proposal for the operator (0035) and fail the condense; never written."""
            reason = f"notice lines missing: {why}"
            try:
                record_store.append_held_condense(
                    scope_id=scope.id,
                    contribution_ids=ids,
                    new_context=proposal,
                    lineage=raw,
                    dropped_note_ids=dropped,
                    old_words=old_words,
                    new_words=words_of(proposal),
                    summary_version=current.version,
                    reason=reason,
                )
            except Exception:  # noqa: BLE001 — the hold stands; the operator item is best-effort
                _logger.warning("held condense could not be stored", exc_info=True)
            raise CondenseFailed("CondenseNoticeHold", reason)

        if required_words > summary_max_words:
            hold_notices(
                f"the {len(required)} correction/retirement line(s) alone ({required_words} words) "
                f"exceed the budget of {summary_max_words}; no condense was run",
                old,
                [],
                [],
            )
        try:
            answer = _AnyJudge(scope_manager).condense(
                context_lines=shown,
                user_message=message,
                budget=summary_max_words,
                required_lines=required,
                target=target,
            )
        except Exception as exc:  # noqa: BLE001 — any slip is a named condense failure
            name = type(exc).__name__
            raise CondenseFailed(
                "CondenseUnreadable"
                if name in ("_NoToolUseBlock", "JSONDecodeError") or isinstance(exc, ValueError)
                else name,
                str(exc),
            ) from exc
        proposal = answer.get("new_context") if isinstance(answer, dict) else None
        if required and isinstance(proposal, str) and proposal.strip():
            lost = _condense_missing_notices(required, proposal)
            if lost:
                hold_notices(
                    "after one retry the condensed context still omits: "
                    + " | ".join(ln.strip() for ln in lost),
                    proposal,
                    answer.get("context_lineage") or [],
                    [d for d in (answer.get("dropped_note_ids") or []) if d in allowed],
                )
            min_shrink = _memory_settings.read(
                config_path, _memory_settings.CONDENSE_PARTIAL_MIN_SHRINK
            )
            if (
                words_of(proposal) > summary_max_words
                and required_words * 2 > summary_max_words
                and not _condense_is_partial(old_words, words_of(proposal), min_shrink)
            ):
                hold_notices(
                    f"the notice lines take {required_words} of the {summary_max_words} budget "
                    f"words and the result is still {words_of(proposal)} words",
                    proposal,
                    answer.get("context_lineage") or [],
                    [d for d in (answer.get("dropped_note_ids") or []) if d in allowed],
                )
        parsed = parse_condense_answer(
            answer,
            budget=summary_max_words,
            allowed_ids=allowed,
            foreign=foreign,
            old_words=old_words,
            min_shrink=_memory_settings.read(
                config_path, _memory_settings.CONDENSE_PARTIAL_MIN_SHRINK
            ),
        )
        rested = sorted({i for e in stored or [] for i in e.sources})
        carried = {i for e in parsed.lineage for i in e.sources}
        mechanical = dropped_context_contribution_ids(old, parsed.new_context, candidates)
        recorded = {*parsed.dropped, *mechanical}
        _hold_unacked_declared_drops(
            recorded,
            candidates=candidates,
            scope=scope,
            parsed=parsed,
            ids=ids,
            old_words=old_words,
            version=current.version,
            config_path=config_path,
            record_store=record_store,
        )
        recorded.update(
            i for c in contributions for i in supersedes_ids(getattr(c, "supersedes", None))
        )
        finding = _context_guard.evaluate(
            old,
            parsed.new_context,
            budget=summary_max_words,
            min_words=_memory_settings.read(config_path, _memory_settings.CONTEXT_LOSS_MIN_WORDS),
            floor=_memory_settings.read(config_path, _memory_settings.CONDENSE_LOSS_FLOOR),
            rested_ids=rested,
            carried_ids=carried,
            recorded_ids=recorded,
        )
        if finding is not None:
            detail = {
                "rule": finding.rule,
                "old_words": finding.old_words,
                "new_words": finding.new_words,
                "lost_ids": finding.lost_ids,
                "contribution_ids": ids,
                "source": "condense",
            }
            record_store.record_metric_events(
                [_MetricEvent("context_loss_hold", scope_id=scope.id, detail=detail)],
                retention_days=_retention_days(),
            )
            _alerts.on_hold(record_store, scope.id, detail)
            reason = f"{finding.old_words} -> {finding.new_words} words (rule {finding.rule})" + (
                f"; notes lost with no drop recorded: {finding.lost_ids}"
                if finding.lost_ids
                else ""
            )
            try:
                record_store.append_held_condense(
                    scope_id=scope.id,
                    contribution_ids=ids,
                    new_context=parsed.new_context,
                    lineage=parsed.raw_lineage,
                    dropped_note_ids=parsed.dropped,
                    old_words=finding.old_words,
                    new_words=finding.new_words,
                    summary_version=current.version,
                    reason=reason,
                )
            except Exception:  # noqa: BLE001 — the hold stands; the operator item is best-effort
                _logger.warning("held condense could not be stored", exc_info=True)
            raise CondenseFailed(
                "ContextLossHold",
                f"the condensed context: {finding.old_words} words became {finding.new_words} "
                f"(rule {finding.rule}); it was not written",
                extra={"proposed": parsed, "finding": finding},
            )
    except CondenseFailed as exc:
        try:
            record_store.record_metric_events(
                [
                    _MetricEvent(
                        _metrics.KIND_CONDENSE_FAILED,
                        scope_id=scope.id,
                        detail={
                            "cause": exc.cause,
                            "message": exc.detail[:300],
                            "old_words": old_words,
                            "budget": summary_max_words,
                            "contribution_ids": ids,
                        },
                    )
                ],
                retention_days=_retention_days(),
            )
        except Exception:  # noqa: BLE001 — a metric must never change a failure
            _logger.warning("condense_failed metric row could not be written", exc_info=True)
        raise

    written = write_condensed_context(
        scope=scope,
        current=current,
        new_context=parsed.new_context,
        raw_lineage=parsed.raw_lineage,
        dropped=parsed.dropped,
        lineage_warnings=parsed.warnings,
        partial=parsed.partial,
        plan=answer.get(_PLAN_KEY),
        removed_reasons=answer.get(_REMOVED_KEY),
        judged=ids,
        fleet=fleet,
        record_store=record_store,
        summary_store=summary_store,
        summary_max_words=summary_max_words,
    )
    # a later condense on the scope that succeeds ends any older held proposal
    record_store.lapse_held_condenses(scope.id, note="a later condense on this scope succeeded")
    if parsed.partial:
        try:  # a named event: progress, still over budget (the next attempt condenses again)
            record_store.record_metric_events(
                [
                    _MetricEvent(
                        _metrics.KIND_CONDENSE_PARTIAL,
                        scope_id=scope.id,
                        detail={
                            "old_words": old_words,
                            "new_words": parsed.words,
                            "budget": summary_max_words,
                            "contribution_ids": ids,
                        },
                    )
                ],
                retention_days=_retention_days(),
            )
        except Exception:  # noqa: BLE001 — a metric must never change a write
            _logger.warning("condense_partial metric row could not be written", exc_info=True)
        _alerts.on_partial(record_store, scope.id)
    return written


def write_condensed_context(
    *,
    scope: Scope,
    current: ScopeSummary,
    new_context: str,
    raw_lineage: Sequence[object],
    dropped: Sequence[str],
    judged: Sequence[str],
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    summary_max_words: int,
    lineage_warnings: Sequence[str] = (),
    partial: bool = False,
    plan: list[dict] | None = None,
    removed_reasons: Mapping[str, str] | None = None,
    removed_by: str = "condense",
    fallback: bool = False,
) -> ScopeSummary:
    """Write a condensed context as its own summary write (directives untouched), with its
    lineage, drop rows and a record note. Shared by the engine's condense and the operator's
    approval of a held one. The caller holds the scope lock."""
    summary_max_words = summary_budget(scope, summary_max_words)
    old = current.context
    old_words = words_of(old)
    new_words = words_of(new_context)
    candidates = record_store.list_accepted_context_contributions(scope_id=scope.id)
    mechanical = dropped_context_contribution_ids(old, new_context, candidates)
    new_summary = current.model_copy(
        update={"context": new_context, "condensed": derive_condensed(old, new_context)}
    )
    assert new_summary.directives == current.directives  # noqa: S101 — directives untouched
    written = summary_store.write(scope.id, new_summary)
    call_id = f"cnd_{secrets.token_hex(8)}"
    try:
        rows = _record_lineage(
            scope=scope,
            previous_summary=current,
            written=written,
            judgment=SimpleNamespace(  # type: ignore[arg-type]
                context_lineage=list(raw_lineage),
                lineage_offered=True,
                context_plan=plan,
                removed_reasons=removed_reasons,
                new_context_fallback=fallback,
            ),
            judged_contribution_ids=[],
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            removed_by=removed_by,
            ref=call_id,
        )
        dropped = _condense_dropped_ids(record_store, scope.id, written, rows, dropped, mechanical)
        record_store.append_condensation_drops(
            scope_id=scope.id,
            summary_version=written.version,
            budget=summary_max_words,
            drops=_condense_drop_rows(
                dropped,
                candidates=candidates,
                words_before=old_words,
                words_after=new_words,
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
            ),
        )
    except Exception:
        _logger.exception("condense lineage or drop rows failed for scope %r", scope.id)
    _record_context_rows(
        record_store,
        scope.id,
        current,
        written,
        summary_max_words,
        condense_dropped=dropped,
        lineage_warnings=list(lineage_warnings),
        partial=partial,
    )
    _record_condense_note(
        record_store,
        scope_id=scope.id,
        old_words=old_words,
        new_words=new_words,
        dropped=dropped,
        judged=judged,
        call_id=call_id,
    )
    return written


def _condense_dropped_ids(
    record_store: RecordStore,
    scope_id: str,
    written: ScopeSummary,
    rows: Sequence[Mapping],
    listed: Sequence[str],
    mechanical: Sequence[str],
) -> list[str]:
    """The notes a condense dropped. The line rows are the authority: a note on a removed or
    replaced line and on no line now. Where a removed line's sources were never known the rows
    cannot tell, so the condenser's list and the verbatim-text check are kept beside them."""
    standing = {
        i
        for line in record_store.context_lines_at(scope_id, written.version)
        for i in line.rests_on
    }
    from_rows = [i for row in rows for i in row["dropped_ids"] if i not in standing]
    if any(not row["rests_on"] or UNKNOWN_SOURCE in row["rests_on"] for row in rows) or not rows:
        return list(dict.fromkeys([*from_rows, *listed, *mechanical]))
    if set(from_rows) != set(listed):
        _logger.warning(
            "condense for scope %r: dropped_note_ids %s disagrees with the line rows %s",
            scope_id,
            sorted(listed),
            sorted(set(from_rows)),
        )
    return list(dict.fromkeys(from_rows))


def _condense_input(
    context: str,
    budget: int,
    notes: Sequence[tuple[str, str]],
    line_sources: Mapping[int, Sequence[str]],
    target: int | None = None,
    line_ids: Sequence[str] = (),
) -> str:
    return build_condense_message(
        context=context,
        budget=budget,
        notes=notes,
        line_sources=line_sources,
        target=target,
        line_ids=line_ids,
    )


def _record_condense_note(
    record_store: RecordStore,
    *,
    scope_id: str,
    old_words: int,
    new_words: int,
    dropped: Sequence[str],
    judged: Sequence[str],
    call_id: str,
) -> None:
    """The record's own line for a condense: an engine note (renders as ``note``, never pending)."""
    try:
        record_store.append_contribution(
            scope_id=scope_id,
            content=(
                f"[Condensed the context from {old_words} to {new_words} words before judging "
                f"{', '.join(judged)}. Notes dropped: {', '.join(dropped) if dropped else 'none'}. "
                f"Call {call_id}.]"
            ),
            proposed_classification="context",
            subject=ENGINE_NOTE_SUBJECT,
            supersedes=None,
            contributor=ContributorRef(
                scope_id=scope_id,
                skill="scope-manager",
                session_id="condense",
                ts=datetime.now(tz=UTC).isoformat(),
            ),
        )
    except Exception:  # noqa: BLE001 — the note is a courtesy; the write stands
        _logger.exception("could not record the condense note for %s", scope_id)


def _judge_and_record(
    *,
    contribution: Contribution,
    scope: Scope,
    stratum: Stratum,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_manager: ScopeManager,
    summary_max_words: int,
    window_verbatim_tail: int = WINDOW_VERBATIM_TAIL,
    recency_window_size: int = RECENCY_WINDOW_SIZE,
    mode: JudgeMode = "ordinary",
    input_changes: Sequence[ChangeEvent] | None = None,
    change_id: str | None = None,
    hop: int = 0,
) -> ContributionOutcome:
    """Judge *contribution* against the scope's current state and persist the result.

    The caller MUST hold ``_scope_lock(scope.id)`` — this reads the current
    summary, judges, records the judgment, and writes the summary as one
    serialized unit. On judge failure it records a judgment-attempt-failed
    event and raises :class:`JudgeUnavailable`; no judgment row is written.
    """
    summary_max_words = summary_budget(scope, summary_max_words)
    # v1.20: a date end condition that is over retires its directive by mechanism before
    # anything below reads the summary. The lock is already held; no judge call.
    sweep_date_lapses_locked(
        scope.id, fleet=fleet, record_store=record_store, summary_store=summary_store
    )
    # 1.24 slice 2c: an over-budget context is condensed first, in a call of its own, BEFORE the
    # watermark below is taken (the condense is its own write, not this verdict's). A failure
    # skips the verdict: it is raised inside the judge try below, so the contribution stays
    # pending with the named class.
    condense_failure: CondenseFailed | None = None
    condense_ran = False
    # What the stored summary holds before this contribution touches it (the condense included).
    content_before = _summary_content(summary_store.read(scope.id))
    try:
        condense_ran = (
            _condense_first(
                scope=scope,
                contributions=[contribution],
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
                scope_manager=scope_manager,
                summary_max_words=summary_max_words,
            )
            is not None
        )
    except CondenseFailed as exc:
        condense_failure = exc
    # #234 §8: the PRE-write watermark, taken before anything below reads or
    # writes — same lock as the write that follows, so this is the exact
    # "nothing else had changed before this write" baseline the self-trigger
    # compares against.
    watermark_before = _scope_watermark(
        scope.id, fleet=fleet, record_store=record_store, summary_store=summary_store
    )
    inputs = _read_judge_inputs(
        scope=scope,
        fleet=fleet,
        record_store=record_store,
        summary_store=summary_store,
        recency_window_size=recency_window_size,
    )
    # ADR 0017 P3: resolve the item this contribution reports acting on, once, the
    # same way P1's validate_acted_on already did at the write boundary — that
    # validator guarantees the target exists and has an accepting judgment, so this
    # never needs to handle "missing" itself.
    # ADR 0017 P5: a RAISED contribution carries `acted_on` too (the directive it
    # was raised from — a record fact), but `raised_from` set means it is judged
    # as an ORDINARY contribution at the issuing scope — plan decision: "an
    # ordinary upward contribution... the issuer revises through the ordinary
    # channel, or doesn't." No OUTCOME REPORT block, no narrowed enum: the
    # issuer's own judge sees the standard accept_as_directive/accept_as_context/
    # decline tool, same as if this had arrived as a fresh contribution.
    acted_on_target: ActedOnTarget | None = None
    if contribution.acted_on is not None and contribution.raised_from is None:
        entry = record_store.get_record_entry(contribution.acted_on)
        assert entry is not None and entry.judgment is not None, (
            "acted_on target unresolvable at judge time — P1's validate_acted_on "
            "should have rejected this contribution at the write boundary"
        )
        acted_on_target = ActedOnTarget(
            contribution=entry.contribution,
            decision=read_as(entry.judgment.decision, entry.judgment.disposition),
        )
    elif contribution.acted_on_operator_item is not None and contribution.raised_from is None:
        # ADR 0017 P5: an OPERATOR directive target. validate_acted_on already
        # guaranteed the act exists, is live, and its attachment scope is within
        # the contributor's entitled surface — resolve the CURRENT item (an act id
        # a contributor names may since have been superseded by a live one, though
        # never past validate_acted_on's own is_operator_act_live gate at write
        # time; this reads it fresh, at judge time, the same discipline as the
        # scope-held branch above) from its attachment scope's own layer.
        act = record_store.get_operator_act(contribution.acted_on_operator_item)
        assert act is not None, (
            "acted_on_operator_item unresolvable at judge time — P1's "
            "validate_acted_on should have rejected this contribution at the "
            "write boundary"
        )
        current_item = next(
            (
                item
                for item in read_operator_layer(
                    act.target_scope_id, summaries_dir=str(summary_store.summaries_dir)
                )
                if item.id == contribution.acted_on_operator_item
            ),
            None,
        )
        assert current_item is not None, (
            "acted_on_operator_item no longer live at judge time — P1's "
            "validate_acted_on should have rejected this contribution at the "
            "write boundary"
        )
        acted_on_target = ActedOnTarget(
            contribution=None, decision=None, operator_item=current_item
        )
    # ADR 0017 P3/P4: `acted_on_target` is passed ONLY when set — a call shape a
    # judge with the pre-P3 signature (strata-evals' ScriptedJudge, the bench
    # adapter, any out-of-repo judge) cannot be fixed for the way the 8 in-repo
    # test doubles were. "An ordinary contribution's call shape is untouched"
    # (the comment two lines below) means the KWARG never appears at all when
    # there is nothing acted_on about this contribution — not that it appears
    # as `None`. Any future P4+ addition to this call must pass the same test.
    judge_kwargs: dict = {}
    if acted_on_target is not None:
        judge_kwargs["acted_on_target"] = acted_on_target
    # ADR 0017 P6 part 2: same discipline — the kwarg appears only when there is
    # at least one examined item, so a scope with none gets the call shape it
    # always had. Applies to a refresh judgment too (mode == "input_change_refresh"
    # rewrites the summary the same way an ordinary accept does, per the CEO's
    # own amendment to the brief) — never to publication or bootstrap judging,
    # neither of which is called from here.
    examined_context = _resolve_examined_context(
        scope_id=scope.id,
        current_summary=inputs.current_summary,
        fleet=fleet,
        record_store=record_store,
        summary_store=summary_store,
    )
    if examined_context:
        judge_kwargs["examined_context"] = examined_context
    rows = _context_line_rows(scope.id, inputs.current_summary, record_store)
    if rows:
        judge_kwargs["context_lines"] = rows
    # v1.20: the stored lineage of the current context, shown only on a call that is offered the
    # lineage block (context near its budget). The kwarg appears only then.
    if inputs.current_summary is not None and lineage_offered(
        inputs.current_summary.context,
        summary_max_words,
        mode=mode,
        acted_on=acted_on_target is not None,
    ):
        lineage_view = _resolve_lineage_view(
            scope.id,
            inputs.current_summary,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
        )
        if lineage_view and _takes_kwarg(scope_manager.judge, "lineage_view"):
            judge_kwargs["lineage_view"] = lineage_view
    # Adoption link: the held proposal this contribution adopts, so the judge sees
    # what is adopted. Same discipline — the kwarg appears only when set.
    adopted_proposal = _resolve_adopted_proposal(contribution, record_store=record_store)
    if adopted_proposal is not None:
        judge_kwargs["adopted_proposal"] = adopted_proposal
    # #322: the scope's level decides the set-aside check's inconclusive zone. Same discipline:
    # the kwarg appears only at a level that holds (a judge given none reads it as auto).
    if fleet.effective_automation(scope.id) != "auto":
        judge_kwargs["automation"] = fleet.effective_automation(scope.id)
    if condense_failure is None and not condense_ran:
        _reset_call_log(scope_manager)
    try:
        if condense_failure is not None:
            raise condense_failure
        judgment: ScopeManagerJudgment = _AnyJudge(scope_manager).judge(
            scope=scope,
            stratum=stratum,
            ancestor_directives=inputs.ancestor_directives,
            current_summary=inputs.current_summary,
            recent_contributions=inputs.recent_contributions,
            new_contribution=contribution,
            summary_max_words=summary_max_words,
            entitlement=inputs.entitlement,
            operator_memory=inputs.operator_memory,
            current_publication=inputs.current_publication,
            peer_publications=inputs.peer_publications,
            parent_publication=inputs.parent_publication,
            window_verbatim_tail=window_verbatim_tail,
            # ADR 0014 D2: which judgment path this is. Everything but a drain
            # passes the default, so an ordinary contribution's call shape is
            # untouched.
            mode=mode,
            input_changes=input_changes,
            change_id=change_id,
            hop=hop,
            **judge_kwargs,
        )
        # #321: below ``manual`` a verified weaker note is stored as context, never as a rule
        level = fleet.effective_automation(scope.id)
        weaker = getattr(judgment, "weaker_than", None)
        if weaker and weaker["quote_verified"] and level != "manual":
            judgment = demoted_to_context(
                judgment,
                scope=scope,
                contribution=contribution,
                current_summary=inputs.current_summary,
            )
        _check_context_write(
            judgment,
            scope=scope,
            contributions=[contribution],
            previous_summary=inputs.current_summary,
            record_store=record_store,
            scope_manager=scope_manager,
            summary_max_words=summary_max_words,
        )
    except Exception as exc:
        _flush_truncation_events(scope_manager, scope_id=scope.id, record_store=record_store)
        # Record the failure as an event against the contribution — never as a
        # fabricated verdict (issue #57) — then surface it with the
        # contribution id so a retry routes to re-judge, not a duplicate.
        #
        # judge() exhausts its own corrective re-asks before it raises (the
        # #113 parse re-ask, the #63 overflow re-ask), so reaching here means
        # the judge run is over: mark the event JUDGE_FAILED (issue #118) so
        # read surfaces render "attempted, judge errored" instead of leaving
        # the contribution indistinguishable from one still in flight. The
        # marker is mechanical — no judge or LLM call is made to write it.
        record_store.record_judgment_attempt(
            contribution_id=contribution.id,
            error_class=type(exc).__name__,
            message=str(exc),
            outcome=JUDGE_FAILED,
        )
        _record_outcomes(
            scope_manager,
            scope_id=scope.id,
            record_store=record_store,
            results=[(contribution.id, "failed", type(exc).__name__)],
        )
        raise JudgeUnavailable(contribution.id, type(exc).__name__, str(exc)) from exc
    _flush_truncation_events(scope_manager, scope_id=scope.id, record_store=record_store)
    _record_outcomes(
        scope_manager,
        scope_id=scope.id,
        record_store=record_store,
        results=[(contribution.id, judgment.decision, None)],
    )

    # #280: the note may have been dismissed since it was queued. The verdict is kept in the
    # record and nothing is applied from it.
    if record_store.dismissed_notes([contribution.id]):
        record_store.record_judgment(
            contribution_id=contribution.id,
            decision=judgment.decision,
            judged_by="scope-manager",
            notes=judgment.record_notes,
            lapsed=True,
        )
        return ContributionOutcome(
            contribution_id=contribution.id,
            decision=judgment.decision,
            reasoning="The note was dismissed while it was being judged: nothing was stored.",
            summary_updated=False,
        )

    # The record's decision prefix names the directive an append mints by this
    # contribution's id; a judge that did not set it (a stand-in or out-of-repo
    # judge) still records the right id.
    if isinstance(judgment, ScopeManagerJudgment) and judgment.contribution_id is None:
        judgment = judgment.model_copy(update={"contribution_id": contribution.id})
    _file_removal_proposals(judgment, scope_id=scope.id, record_store=record_store)
    if isinstance(judgment, ScopeManagerJudgment) and judgment.decision != "decline":
        list_hit.flag(
            record_store,
            scope.id,
            contribution.id,
            (judgment.inherited_relation, judgment.directive_relation),
            held=fleet.effective_automation(scope.id) != "auto",
            config_path=getattr(scope_manager, "config_path", None),
        )
    if isinstance(judgment, ScopeManagerJudgment):
        # #322: a mark, or a decline at auto (outside the non-decline guard)
        set_aside.alert(
            record_store,
            scope.id,
            contribution.id,
            (judgment.inherited_relation,),
            config_path=getattr(scope_manager, "config_path", None),
        )

    # ADR 0018 (#126): a review scope HOLDS a judgment that would change its directives. This is
    # the one seam on the single path: after the judge and every engine guard (the position gate,
    # the inherited-conflict check, the R2 guard), before any amendment, so nothing below runs for
    # a held item. The verdict is recorded verbatim with disposition `held`, and the judge's whole
    # answer rides beside it so an approval can apply exactly those ops later.
    weaker = getattr(judgment, "weaker_than", None)
    if weaker and not weaker["quote_verified"] and level != "manual":
        _alert_unverified(record_store, scope.id, contribution.id, weaker, scope_manager)
    if (level != "auto" and review_holds(judgment, level)) or (
        judgment.decision != "decline"
        and level != "auto"
        and (
            relations.flagged(judgment.inherited_relation, judgment.directive_relation)
            or set_aside.is_held(judgment.inherited_relation)
        )
    ):
        record_store.record_judgment(
            contribution_id=contribution.id,
            decision=judgment.decision,
            judged_by="scope-manager",
            notes=judgment.record_notes,
            relations=_relation_rows(
                scope_manager, judgment.inherited_relation, judgment.directive_relation
            ),
            weaker_than=_demoted_rule(judgment),
            held_payload=encode_held(
                _held_json(judgment),
                inputs.current_summary.version if inputs.current_summary is not None else 0,
            ),
            directive_proposals=_proposal_inputs(judgment, contribution.id),
            metric_events=_metrics.without_unapplied_rule_changes(
                judgment.metric_events, held_contribution_ids=None
            ),
            metrics_retention_days=_retention_days(),
        )
        return ContributionOutcome(
            contribution_id=contribution.id,
            decision=judgment.decision,
            reasoning=judgment.reasoning,
            summary_updated=False,
            watermark_before=watermark_before,
            watermark_after=_scope_watermark(
                scope.id, fleet=fleet, record_store=record_store, summary_store=summary_store
            ),
        )

    # ADR 0017 P3: a failed outcome mints its linking event in the SAME transaction
    # as the judgment (RecordStore.record_judgment's claim_event, atomic). Gated on
    # the target being CONTEXT, not a directive — D6, checked here as well as
    # upstream (scope_manager's #199 wiring): a directive is never replaced by an
    # outcome, so no event is ever written against one, whatever the judge said.
    claim_event = None
    if (
        judgment.outcome_disposition in ("failed_corrected", "failed_superseded")
        and acted_on_target is not None
        and acted_on_target.decision == "accept_as_context"
    ):
        claim_event = ClaimEventInput(
            change_id=new_change_id(),
            contribution_id=contribution.id,
            scope_id=contribution.scope_id,
            source_scope_id=acted_on_target.contribution.scope_id,
            item_id=contribution.acted_on,
            kind=(
                "claim_corrected"
                if judgment.outcome_disposition == "failed_corrected"
                else "claim_superseded"
            ),
            before=acted_on_target.contribution.content,
            after=contribution.content,
        )
    # ADR 0017 P5: "directive consequences go upward" — a `failed` outcome against
    # a directive target, whose issuer differs from the reporter, is raised by the
    # ENGINE (never a judge field) to whoever issued the directive. Bounds: `held`
    # is never raised; issuer == reporter raises nothing (there is no "upward"
    # from a scope to itself); a contribution already carrying `raised_from` can
    # never trigger a further raise — guaranteed here not by an extra check but
    # structurally, since such a contribution is judged with no `acted_on_target`
    # at all (above), so it can never produce `outcome_disposition == "failed"`.
    raise_to_scope: RaisedContributionInput | None = None
    raise_to_operator: OperatorEvidenceInput | None = None
    issuer_scope_id: str | None = None
    if (
        judgment.outcome_disposition == "failed"
        and acted_on_target is not None
        and acted_on_target.is_directive
    ):
        # ADR 0017 P5, philosopher's line 7: framed as evidence about the world
        # from a NAMED scope — never a contrary rule the issuer's judge should
        # weigh against its own directive.
        raised_content = (
            f"evidence from {contribution.scope_id}: following {acted_on_target.target_id} "
            f"went wrong: {contribution.content}"
        )
        if acted_on_target.operator_item is not None:
            raise_to_operator = OperatorEvidenceInput(
                operator_item_id=acted_on_target.target_id,
                raised_from=contribution.id,
                reporter=contribution.contributor,
                content=raised_content,
            )
        else:
            issuer_scope_id = acted_on_target.contribution.scope_id
            if issuer_scope_id == contribution.scope_id:
                issuer_scope_id = None  # nothing raised: issuer == reporter
            else:
                raise_to_scope = RaisedContributionInput(
                    scope_id=issuer_scope_id,
                    content=raised_content,
                    subject=acted_on_target.target_subject,
                    contributor=contribution.contributor,
                    acted_on=acted_on_target.target_id,
                    raised_from=contribution.id,
                )

    if raise_to_scope is not None or raise_to_operator is not None:
        _judgment_row, raised_contribution = record_store.record_judgment_and_raise(
            contribution_id=contribution.id,
            decision=judgment.decision,
            judged_by="scope-manager",
            notes=judgment.record_notes,
            raise_contribution=raise_to_scope,
            raise_operator_evidence=raise_to_operator,
        )
        # The raised contribution is judged SYNCHRONOUSLY, in this same request,
        # against its own issuing scope — never the reporter's. A failure here is
        # the RAISED contribution's own JudgeUnavailable (its own id, its own
        # JUDGE_FAILED marker via `_judge_and_record`'s usual handling): the
        # reporter's own outcome is already durably judged above, so it is never
        # let to fail this call — retry reaches it later through the ordinary
        # strata_rejudge path, same as any other pending judgment.
        if raised_contribution is not None:
            issuer_scope = fleet.get_scope(issuer_scope_id)
            issuer_stratum = (
                next((s for s in fleet.strata if s.id == issuer_scope.stratum_id), None)
                if issuer_scope is not None
                else None
            )
            # A vanished issuer scope (fleet.yaml changed since the directive was
            # issued) leaves the raise pending, exactly like any other unjudged
            # contribution — retried later through strata_rejudge, which runs the
            # same fleet lookup and raises its own clear RuntimeError if it is
            # still missing then.
            if issuer_scope is not None and issuer_stratum is not None:
                with _scope_lock(issuer_scope.id), suppress(JudgeUnavailable):
                    _judge_and_record(
                        contribution=raised_contribution,
                        scope=issuer_scope,
                        stratum=issuer_stratum,
                        fleet=fleet,
                        record_store=record_store,
                        summary_store=summary_store,
                        scope_manager=scope_manager,
                        summary_max_words=summary_max_words,
                        window_verbatim_tail=window_verbatim_tail,
                        recency_window_size=recency_window_size,
                    )
    else:
        record_store.record_judgment(
            contribution_id=contribution.id,
            decision=judgment.decision,
            judged_by="scope-manager",
            # The judge's reasoning, plus the mechanical note for any amendment op
            # the engine dropped (ADR 0011 D1) — the record shows what applied.
            notes=judgment.record_notes,
            claim_event=claim_event,
            weaker_than=_demoted_rule(judgment),
            relations=_relation_rows(
                scope_manager, judgment.inherited_relation, judgment.directive_relation
            ),
            directive_proposals=_proposal_inputs(judgment, contribution.id),
            metric_events=judgment.metric_events,
            metrics_retention_days=_retention_days(),
            pending_notices=_pending.notices_for_judgment(judgment),
        )

    # ADR 0017 P4: the correction's fan-out, split on who authored it.
    #
    # Same scope (the holding scope reported its own outcome): this judge call IS
    # the holding scope's own act, so any withdrawal it makes below is tagged
    # claim_corrected and shares the P3 row's change id (`change_ids_override`) —
    # readers of this scope's publication get the correction under the ONE id, and
    # this scope's own readers get the self-notice `emit()` triggers for it.
    #
    # Cross scope (a descendant reported on an ANCESTOR's item, P1's chain-only
    # acted_on): this judge call is the DESCENDANT's own, and cannot touch the
    # holding scope's publication at all (`current_publication` is always read for
    # the JUDGED scope). The holding scope did nothing — it is told directly, as an
    # ORDINARY unprocessed input change, so ITS OWN refresh judge decides whether to
    # replace its context or withdraw its publication (never a self-notice: nobody
    # there has acted yet).
    same_scope_correction = (
        claim_event is not None
        and claim_event.kind == "claim_corrected"
        and claim_event.source_scope_id == contribution.scope_id
    )
    if (
        claim_event is not None
        and claim_event.kind == "claim_corrected"
        and claim_event.source_scope_id != contribution.scope_id
    ):
        emit_change_event(
            fleet=fleet,
            record_store=record_store,
            item=claim_event.item_id,
            kind="claim_corrected",
            source_scope_id=claim_event.source_scope_id,
            before=claim_event.before,
            after=claim_event.after,
            wave_ids=[claim_event.change_id],
            by_owner=False,
        )

    # ADR 0017 P4: the HOLDING scope's own refresh, reacting to a claim_corrected
    # notice a descendant's outcome sent it (above). Any pending claim_corrected
    # event this drain carries means a withdrawal the JUDGE itself makes below is
    # the owner's own response to the correction, so it fans out as claim_corrected
    # too, inheriting the SAME change id the notice arrived under (`judgment.wave_ids`,
    # the default `_write_amendment` already uses — no override needed here). The
    # ENGINE's own sweep for this event no longer lives here (v1.16 #221) — it runs
    # exactly once per drain, in `drain_scope`, AFTER the judge, regardless of what
    # the judge did (including a refresh that declines or fails outright, neither of
    # which ever reaches this function at all).
    refresh_correction: ChangeEvent | None = None
    if mode == "input_change_refresh" and input_changes:
        refresh_correction = next(
            (event for event in input_changes if event.kind == "claim_corrected"), None
        )

    summary_updated = False
    if judgment.decision != "decline" and judgment.new_summary is not None:
        # Single path: the one judged contribution owns the whole amendment —
        # the implicit binding ADR 0011 D3 leaves exactly as it was.
        _write_amendment(
            judgment,
            removed_by="refresh" if mode == "input_change_refresh" else "judge",
            scope=scope,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            summary_max_words=summary_max_words,
            previous_summary=inputs.current_summary,
            retirements=[
                (d, judgment.reasoning, judgment.retirement_circumstances().get(d))
                for d in judgment.retired_directive_ids
            ],
            removals=[(d, contribution.id) for d in judgment.removed_directive_ids],
            withdraw_reasoning=judgment.reasoning,
            judged_contribution_ids=[contribution.id],
            scope_manager=scope_manager,
            change_ids_override=[claim_event.change_id] if same_scope_correction else None,
            withdraw_notice_kind=(
                "claim_corrected"
                if same_scope_correction or refresh_correction is not None
                else "withdrawn"
            ),
            withdraw_correcting_after=(
                contribution.content
                if same_scope_correction
                else (refresh_correction.after if refresh_correction is not None else None)
            ),
            # ADR 0017 v1.16 #221: the ENGINE sweep fires only for the same-scope
            # acted_on judgment (this call site's own act) — a refresh's sweep is
            # centralised in `drain_scope`, once per drain, regardless of verdict.
            withdraw_corrected_claim_content=(
                claim_event.before if same_scope_correction else None
            ),
            withdraw_correcting_claim_id=(claim_event.item_id if same_scope_correction else None),
        )
        summary_updated = _summary_content(summary_store.read(scope.id)) != content_before

    # #234 §8: the POST-write watermark, same lock, whether or not this
    # judgment actually wrote anything (a decline is itself "nothing else
    # changed here," so before == after is the correct, common case).
    watermark_after = _scope_watermark(
        scope.id, fleet=fleet, record_store=record_store, summary_store=summary_store
    )
    return ContributionOutcome(
        contribution_id=contribution.id,
        decision=judgment.decision,
        reasoning=judgment.reasoning,
        summary_updated=summary_updated,
        watermark_before=watermark_before,
        watermark_after=watermark_after,
    )


def _summary_content(summary: ScopeSummary | None) -> tuple[list[Directive], str]:
    """What a scope summary holds, without the stamps every write moves (``version``,
    ``updated_at``, ``condensed``). No summary yet holds nothing."""
    return ([], "") if summary is None else (summary.directives, summary.context)


def _write_amendment(
    judgment: ScopeManagerJudgment | ScopeManagerBatchJudgment,
    *,
    scope: Scope,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    summary_max_words: int,
    previous_summary: ScopeSummary | None,
    retirements: Sequence[tuple[str, str, str | None]],
    removals: Sequence[tuple[str, str]],
    withdraw_reasoning: str,
    judged_contribution_ids: Sequence[str],
    change_ids_override: Sequence[str] | None = None,
    withdraw_notice_kind: str = "withdrawn",
    withdraw_correcting_after: str | None = None,
    withdraw_corrected_claim_content: str | None = None,
    withdraw_correcting_claim_id: str | None = None,
    removed_by: str = "judge",
    scope_manager: ScopeManager | None = None,
) -> None:
    """Write an accepted amendment's summary and everything that follows from it.

    One amendment, one summary write — so a batch of N accepts bumps
    ``version`` once (ADR 0011 D3), exactly as one accept does. The caller
    MUST hold ``_scope_lock(scope.id)``.

    The three record consequences carry attribution the CALLER resolved, since
    only it knows which contribution owns each op: *retirements* are
    ``(directive_id, reason, changed circumstance)`` triples, *removals* are ``(directive_id,
    trigger_contribution_id)`` pairs, and *withdraw_reasoning* explains the
    judged withdrawals. On the single path all three come from the one judged
    contribution; in a batch each op names its own member (ADR 0011 D3), and
    nothing is inferred — a ``Retirement`` row and a withdraw act are
    permanent, so a guessed owner would be a permanent misstatement of
    provenance.

    ADR 0017 P4: *change_ids_override*, when given, replaces the change id this
    write would otherwise mint or inherit — used for the same-scope
    ``failed_corrected`` case, where the amendment IS the holding scope's own
    judgment and must share the P3 audit row's change id, not mint its own.
    *withdraw_notice_kind*/*withdraw_correcting_after* thread straight to
    :func:`~strata.publication.apply_judged_withdrawals` for the JUDGE's own
    ``withdraw_published``. *withdraw_corrected_claim_content* (the wrong claim's own
    text) and *withdraw_correcting_claim_id* (its id), when given, additionally drive
    the ENGINE's own sweep (:func:`~strata.publication.propagate_claim_correction`,
    CEO decision A) for the SAME-SCOPE ``acted_on`` judgment only — a claim left
    published is stale evidence for every reader of it, and a judge that omits an
    optional field must not be the only thing standing between a corrected claim and
    its readers. A REFRESH's own sweep for a drained ``claim_corrected`` event is
    centralised in :func:`drain_scope` instead (v1.16 #221): it must run whatever the
    judge does with the refresh, including a decline or an outright failure, neither
    of which ever reaches this function — so these two params are never set from a
    refresh's own drained event here.
    """
    summary_max_words = summary_budget(scope, summary_max_words)
    assert judgment.new_summary is not None  # noqa: S101 — caller-checked invariant
    # ADR 0014 D4 — ONE originating act, one change id. An amendment that
    # withdraws published items AND moves the directive set is a single
    # input change however many consequences it has, so the ids are minted
    # once here and threaded into all three emitters below; on a refresh the
    # judgment already carries the ids of the changes that triggered it, and
    # everything derived inherits those instead (implementation pin 8 — the
    # ids are a parameter, never a lookup).
    #
    # `wave_ids` rather than either field behind it: a drain always produces
    # the BATCH shape, whose scalar `change_id` is always None, so reading
    # the scalar here would mint a fresh id for every refresh-derived change
    # and the once-per-id rule would bound nothing (ADR 0014 D4, Rejected:
    # "fresh ids for derived changes"). `hop` travels for the same reason —
    # a backstop budget that restarts at zero on each derivation is not a
    # backstop.
    change_ids = (
        list(change_ids_override)
        if change_ids_override is not None
        else (judgment.wave_ids or [new_change_id()])
    )
    # Issue #202: the condensation signal is stamped HERE, at the one site
    # that holds both halves of the comparison — the context this amendment
    # replaced and the context it writes. `SummaryStore.write` cannot derive
    # it (it sees only the new summary), and a reader who is never told the
    # context was shortened cannot tell "condensed away" from "never
    # admitted". Derived and over-approximate; see `derive_condensed`.
    condensed = derive_condensed(
        previous_summary.context if previous_summary is not None else None,
        judgment.new_summary.context,
    )
    # v1.22 P2 — the write-ahead intent. The summary is a FILE and the rest of this function is
    # database work, so no transaction spans them. Before the file is written, the intent records
    # everything the after-write steps need; each of those steps is idempotent per intent; the
    # intent is marked done at the end. A process death in between leaves a pending intent that
    # `recover_amendment_intents` replays (version written) or abandons (not written).
    plan = _amendment_plan(
        judgment,
        scope=scope,
        previous_summary=previous_summary,
        retirements=retirements,
        removals=removals,
        judged_contribution_ids=judged_contribution_ids,
        change_ids=change_ids,
        withdraw_reasoning=withdraw_reasoning,
        withdraw_notice_kind=withdraw_notice_kind,
        withdraw_correcting_after=withdraw_correcting_after,
        withdraw_correcting_claim_id=withdraw_correcting_claim_id,
        record_store=record_store,
    )
    on_disk = summary_store.read(scope.id)
    intent_id = record_store.create_amendment_intent(
        scope_id=scope.id,
        expected_version=(on_disk.version if on_disk is not None else 0) + 1,
        payload_json=json.dumps(plan),
    )
    written = summary_store.write(
        scope.id, judgment.new_summary.model_copy(update={"condensed": condensed})
    )
    _metrics.check_directive_size(
        record_store,
        scope.id,
        written,
        config_path=_memory_settings.project_config_path(),
        scope=scope,
    )
    _record_context_rows(
        record_store,
        scope.id,
        previous_summary,
        written,
        summary_max_words,
        notice_restored=_restored_notice_lines(record_store, scope.id, judged_contribution_ids),
    )

    def _after_stamp() -> None:
        # v1.20 item 7(d): lineage and the order check. Never load-bearing: the summary is written.
        try:
            _record_lineage(
                scope=scope,
                previous_summary=previous_summary,
                written=written,
                judgment=judgment,
                judged_contribution_ids=judged_contribution_ids,
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
                removed_by=removed_by,
            )
        except Exception:
            _logger.exception("condensation lineage write failed for scope %r", scope.id)

        # ADR 0017 P6 part 1, issue #202: one condensation_drops row per accepted
        # context contribution this amendment mechanically dropped — present
        # verbatim in the OLD context, absent from the NEW one. NOT one SQL
        # transaction with the summary write above (the summary is a markdown
        # file, this is a DB row) — same `_scope_lock` ordering is the only
        # atomicity available, so a crash between the two lines above and this
        # one leaves a written summary with no drop rows for it, never the
        # reverse. A failure writing the rows is logged loudly and swallowed —
        # never silent, but never rolling back an already-committed summary
        # write for a purely diagnostic side table.
        try:
            candidates = record_store.list_accepted_context_contributions(scope_id=scope.id)
            dropped_ids = dropped_context_contribution_ids(
                previous_summary.context if previous_summary is not None else None,
                judgment.new_summary.context,
                candidates,
            )
            # A claim THIS SAME amendment corrected (P3/P4) was REPLACED, not
            # condensed — its own outcome already gets the record's claim_corrected/
            # claim_superseded event; a second, condensation-flavoured row for the
            # same fact would misname why it left the context.
            corrected_targets = {
                event.item_id
                for jid in judged_contribution_ids
                if (event := record_store.claim_event_for(jid)) is not None
            }
            dropped_ids = [d for d in dropped_ids if d not in corrected_targets]
            if dropped_ids:
                by_id = {c.id: c for c in candidates}
                words_before = len((previous_summary.context if previous_summary else "").split())
                words_after = len(judgment.new_summary.context.split())
                drops: list[tuple[str, str, int, int]] = []
                for dropped_id in dropped_ids:
                    evidence = standing_evidence(
                        record_store, fleet, dropped_id, summary_store=summary_store
                    )
                    if any(
                        e.replaced_kind is None and e.correction_pending_kind is None
                        for e in evidence
                    ):
                        state_at_drop = "corroborated"
                    elif record_store.claim_event_for(dropped_id) is not None:
                        state_at_drop = "correcting"
                    # The philosopher ruled a raised consequence's own acceptance at the
                    # issuer is EXAMINED (P5) — part 2 (`_resolve_examined_context`)
                    # already lists 'raised' among the examined states on the
                    # judge-input side too, the same priority order as here.
                    elif by_id[dropped_id].raised_from is not None:
                        state_at_drop = "raised"
                    else:
                        state_at_drop = "unexamined"
                    drops.append((dropped_id, state_at_drop, words_before, words_after))
                record_store.append_condensation_drops(
                    scope_id=scope.id,
                    summary_version=written.version,
                    budget=summary_max_words,
                    drops=drops,
                )
        except Exception:
            _logger.exception(
                "condensation_drops write failed for scope %r at summary version %s "
                "(summary already written; the drop rows are missing, not the amendment)",
                scope.id,
                written.version,
            )

    def _after_withdrawals() -> None:
        # 1b. ENGINE propagation (ADR 0017 P4, CEO decision A): a claim just found
        #     WRONG must not stay published verbatim in this scope's OWN face,
        #     whatever the judge did or omitted (qwen's own optional-field pattern —
        #     #209/M1 — makes `withdraw_published` an unreliable sole signal). Skips
        #     whatever the judge already withdrew above — one notice per reader
        #     either way, and the record shows which path closed it.
        if withdraw_corrected_claim_content is not None:
            # Restore act design, point 2: the claim's own text and the
            # correcting text, once per change id in this wave — never once per
            # withdrawn item. Written inside the same lock the sweep itself
            # runs under (this function's own caller already holds it).
            for restore_change_id in change_ids:
                record_store.record_claim_correction(
                    change_id=restore_change_id,
                    claim_id=withdraw_correcting_claim_id or "",
                    scope_id=scope.id,
                    corrected_claim_content=withdraw_corrected_claim_content,
                    correcting_content=withdraw_correcting_after or "",
                )
            verbatim_withdrawn = propagate_claim_correction(
                scope.id,
                claim_id=withdraw_correcting_claim_id or "",
                corrected_claim_content=withdraw_corrected_claim_content,
                correcting_content=withdraw_correcting_after or "",
                trigger_id=judged_contribution_ids[0],
                already_withdrawn=judgment.withdraw_published or [],
                fleet=fleet,
                record_store=record_store,
                summaries_dir=str(summary_store.summaries_dir),
                change_ids=change_ids,
                hop=judgment.hop,
            )
            # Issue #219 C: the owner-judge's own paraphrase check, over whatever
            # the verbatim sweep (above) and the judge's own withdraw_published
            # still left standing — same-scope `failed_corrected` only (the
            # drain-path site is `drain_scope`'s own #221 sweep).
            if scope_manager is not None:
                check_claim_carriers(
                    scope.id,
                    claim_id=withdraw_correcting_claim_id or "",
                    corrected_claim_content=withdraw_corrected_claim_content,
                    correcting_content=withdraw_correcting_after or "",
                    trigger_id=judged_contribution_ids[0],
                    already_withdrawn=[
                        *(judgment.withdraw_published or []),
                        *(item.id for item in verbatim_withdrawn),
                    ],
                    scope_manager=scope_manager,
                    fleet=fleet,
                    record_store=record_store,
                    summaries_dir=str(summary_store.summaries_dir),
                    change_ids=change_ids,
                    hop=judgment.hop,
                )

    _apply_amendment_effects(
        plan,
        scope=scope,
        fleet=fleet,
        record_store=record_store,
        summary_store=summary_store,
        written_version=written.version,
        intent_id=intent_id,
        after_stamp=_after_stamp,
        after_withdrawals=_after_withdrawals,
    )
    record_store.mark_amendment_intent(intent_id, "done")


def _amendment_plan(
    judgment: ScopeManagerJudgment | ScopeManagerBatchJudgment,
    *,
    scope: Scope,
    previous_summary: ScopeSummary | None,
    retirements: Sequence[tuple[str, str, str | None]],
    removals: Sequence[tuple[str, str]],
    judged_contribution_ids: Sequence[str],
    change_ids: Sequence[str],
    withdraw_reasoning: str,
    withdraw_notice_kind: str,
    withdraw_correcting_after: str | None,
    withdraw_correcting_claim_id: str | None,
    record_store: RecordStore,
) -> dict:
    """Everything the after-write steps need, as plain JSON: ids, op targets, reasons and
    circumstances the record already stores, the directive-id sets and the change ids. No judge
    transcript and nothing from the environment."""
    assert judgment.new_summary is not None  # noqa: S101
    resolved: list[dict] = []
    for directive_id, reason, changed_circumstance in retirements:
        # v1.20: a judged retire of a directive with a JUDGED end condition reached here only
        # through the engine's confirmation check (scope_manager), so it is recorded as one:
        # kind, cause and the end condition, and its change event carries the notice.
        judged_condition = next(
            (
                d
                for d in (previous_summary.directives if previous_summary else [])
                if d.id == directive_id
                and d.end_condition is not None
                and d.end_condition.kind == "judged"
            ),
            None,
        )
        extra: dict = {}
        if judged_condition is not None:
            evidence = next(
                (
                    c
                    for cid in judged_contribution_ids
                    if (c := record_store.get_contribution(cid)) is not None
                    and c.fulfils == directive_id
                ),
                None,
            )
            extra = {
                "kind": "currency",
                "notice": changed_circumstance,
                "actor_session_id": evidence.contributor.session_id if evidence else None,
                "cause": "condition_judged",
                "end_condition": judged_condition.end_condition.model_dump_json(),
                "evidence_contribution_id": evidence.id if evidence else None,
            }
        held = next(
            (
                d
                for d in (previous_summary.directives if previous_summary else [])
                if d.id == directive_id
            ),
            None,
        )
        resolved.append(
            {
                "directive_id": directive_id,
                "reason": reason,
                "changed_circumstance": changed_circumstance,
                "extra": extra,
                # slice 4: the directive as it stood, so a restore brings back the same bytes
                "directive_json": held.model_dump_json() if held is not None else None,
            }
        )
    return {
        "judged_ids": list(judged_contribution_ids),
        "change_ids": list(change_ids),
        "hop": judgment.hop,
        "previous_ids": sorted(d.id for d in previous_summary.directives)
        if previous_summary is not None
        else [],
        "new_ids": sorted(d.id for d in judgment.new_summary.directives),
        "retirements": resolved,
        "removals": [[d, trigger] for d, trigger in removals],
        "removed_directive_ids": sorted(judgment.removed_directive_ids),
        "withdraw_published": list(judgment.withdraw_published or []),
        "withdraw_reasoning": withdraw_reasoning,
        "withdraw_notice_kind": withdraw_notice_kind,
        "withdraw_correcting_after": withdraw_correcting_after,
        "withdraw_correcting_claim_id": withdraw_correcting_claim_id,
    }


def _apply_amendment_effects(
    plan: dict,
    *,
    scope: Scope,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    written_version: int,
    intent_id: str,
    after_stamp: Callable[[], None] | None = None,
    after_withdrawals: Callable[[], None] | None = None,
) -> None:
    """The after-write steps of an amendment, each idempotent per intent, so that the writer and
    a recovery replay run exactly the same code. ``after_stamp`` and ``after_withdrawals`` carry
    the diagnostic lineage/drop rows and the claim-correction sweep, which only the live writer
    has the inputs for; a replay does not run them."""
    # step 2: the record says which version this amendment wrote (migration 0013)
    record_store.stamp_summary_version(plan["judged_ids"], version=written_version)
    if after_stamp is not None:
        after_stamp()

    # step 5: ADR 0011 D1: a `retire` op removes a directive with no replacement, so no
    # contribution row carries the explanation: the retirement event does. The unique
    # (scope, directive, intent) index makes a replay write nothing twice.
    for item in plan["retirements"]:
        record_store.append_retirement(
            scope_id=scope.id,
            directive_id=item["directive_id"],
            retired_by="scope-manager",
            reason=item["reason"],
            changed_circumstance=item["changed_circumstance"],
            intent_id=intent_id,
            directive_json=item.get("directive_json"),
            **item["extra"],
        )

    # step 6: ADR 0007 D3, judged propagation: the judge named published items whose belief this
    # rewrite drops or contradicts. A withdrawn item is no longer published, so a replay skips it.
    if plan["withdraw_published"]:
        apply_judged_withdrawals(
            scope.id,
            plan["withdraw_published"],
            judged_by="scope-manager",
            reasoning=plan["withdraw_reasoning"],
            fleet=fleet,
            record_store=record_store,
            summaries_dir=str(summary_store.summaries_dir),
            change_ids=plan["change_ids"],
            hop=plan["hop"],
            notice_kind=plan["withdraw_notice_kind"],
            correcting_after=plan["withdraw_correcting_after"],
            correcting_claim_id=plan["withdraw_correcting_claim_id"],
        )
    if after_withdrawals is not None:
        after_withdrawals()

    # ADR 0007 D3, mechanical propagation: any published item anchored ONLY to directives that
    # just left the summary is withdrawn, no LLM in the loop, grouped by the contribution that
    # motivated each removal so every withdraw act's trigger is the right one.
    surviving = set(plan["new_ids"])
    by_trigger: dict[str, set[str]] = {}
    for directive_id, trigger_contribution_id in plan["removals"]:
        by_trigger.setdefault(trigger_contribution_id, set()).add(directive_id)
    for trigger_contribution_id, directive_ids in by_trigger.items():
        propagate_directive_removals(
            scope.id,
            directive_ids,
            trigger_contribution_id,
            surviving_directive_ids=surviving,
            fleet=fleet,
            record_store=record_store,
            summaries_dir=str(summary_store.summaries_dir),
            change_ids=plan["change_ids"],
            hop=plan["hop"],
        )

    # step 7: ADR 0014 D1/D3 and issue #197: the reader change events. emit() writes one notice
    # per (change id, item) and never a second, so a replay tells nobody twice.
    _emit_directive_set_change_ids(
        set(plan["previous_ids"]),
        set(plan["new_ids"]),
        scope=scope,
        fleet=fleet,
        record_store=record_store,
        change_ids=plan["change_ids"],
        hop=plan["hop"],
    )
    _emit_context_supersession_self_notices(
        plan["judged_ids"],
        scope=scope,
        record_store=record_store,
        removed_directive_ids=set(plan["removed_directive_ids"]),
        change_ids=plan["change_ids"],
        hop=plan["hop"],
    )


def _record_suspect_intent_note(
    record_store: RecordStore, *, scope_id: str, intent_id: str, expected: int, found: int
) -> None:
    """Leave an engine note in the scope's record, ``change-emission-failed`` style: it renders as
    ``note`` and stays out of pending counts. Best-effort, and it names only ids and versions
    (never the payload): the log line above is the whole record if even this fails."""
    try:
        record_store.append_contribution(
            scope_id=scope_id,
            content=(
                f"[Amendment intent {intent_id} was not replayed: it expected summary version "
                f"{expected} but the scope's summary is at version {found}, which cannot happen "
                "under the scope lock. Whatever it would have written (a retirement row, a "
                "withdrawal, a notice to readers) was NOT written by recovery. See "
                "`strata doctor`.]"
            ),
            proposed_classification="context",
            subject=ENGINE_NOTE_SUBJECT,
            supersedes=None,
            contributor=ContributorRef(
                scope_id=scope_id,
                skill="scope-manager",
                session_id="amendment-recovery",
                ts=datetime.now(tz=UTC).isoformat(),
            ),
        )
    except Exception:  # noqa: BLE001 — the record itself is unreachable
        _logger.exception("could not record the suspect intent note for %s", intent_id)


def recover_all_amendment_intents(
    *, fleet: FleetConfig, record_store: RecordStore, summary_store: SummaryStore
) -> dict[str, list[str]]:
    """Recover every scope's pending intents, each under its own scope lock (server start).
    Returns ``{scope_id: [replayed intent ids]}`` for the scopes that replayed anything."""
    done: dict[str, list[str]] = {}
    for scope in fleet.scopes:
        if not record_store.list_amendment_intents(scope_id=scope.id, state="pending"):
            continue
        with _scope_lock(scope.id):
            replayed = recover_amendment_intents(
                scope.id, fleet=fleet, record_store=record_store, summary_store=summary_store
            )
        if replayed:
            done[scope.id] = replayed
    return done


def recover_amendment_intents(
    scope_id: str,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> list[str]:
    """Finish or abandon every pending amendment intent of *scope_id* (v1.22 P2).

    The caller holds ``scope_lock(scope_id)`` (the drain, or server start), so no amendment is in
    flight. The summary file is fsynced before it is renamed, so "the expected version is on disk"
    is a yes/no fact:

    - version == expected: the file was written, so replay the after-write steps from the payload
      (idempotent) and mark the intent done;
    - version < expected: the file was never written, so nothing was applied and nothing is owed;
      the intent is abandoned and the contribution stays judged-but-unapplied, as before;
    - version > expected: cannot happen under the lock. Do not replay; mark the intent suspect,
      log it, and leave it for the operator (``strata doctor`` reports it).

    Returns the ids of the intents it replayed."""
    scope = fleet.get_scope(scope_id)
    replayed: list[str] = []
    for intent in record_store.list_amendment_intents(scope_id=scope_id, state="pending"):
        summary = summary_store.read(scope_id)
        version = summary.version if summary is not None else 0
        if scope is None or version < intent.expected_version:
            record_store.mark_amendment_intent(intent.id, "abandoned")
        elif version == intent.expected_version:
            plan = json.loads(intent.payload_json)
            if plan.get("type") == "retire_act":
                from strata.forgetting import apply_retire_effects  # noqa: PLC0415

                apply_retire_effects(
                    plan,
                    scope_id=scope_id,
                    fleet=fleet,
                    record_store=record_store,
                    summary_store=summary_store,
                    intent_id=intent.id,
                )
            else:
                _apply_amendment_effects(
                    plan,
                    scope=scope,
                    fleet=fleet,
                    record_store=record_store,
                    summary_store=summary_store,
                    written_version=version,
                    intent_id=intent.id,
                )
            record_store.mark_amendment_intent(intent.id, "done")
            replayed.append(intent.id)
        else:
            _logger.error(
                "amendment intent %s for scope %r expected summary version %s but found %s; "
                "not replayed",
                intent.id,
                scope_id,
                intent.expected_version,
                version,
            )
            record_store.mark_amendment_intent(intent.id, "suspect")
            _record_suspect_intent_note(
                record_store,
                scope_id=scope_id,
                intent_id=intent.id,
                expected=intent.expected_version,
                found=version,
            )
    return replayed


def _emit_context_supersession_self_notices(
    judged_contribution_ids: Sequence[str],
    *,
    scope: Scope,
    record_store: RecordStore,
    removed_directive_ids: set[str],
    change_ids: Sequence[str],
    hop: int,
) -> None:
    """Self-notice the scope's readers of every context claim this amendment
    superseded (issue #197). Born-processed, like every self-notice: the
    scope's judge authored the retraction, so no refresh is owed."""
    from strata.change_events import (
        _emit_self_notice,  # noqa: PLC0415 — one caller outside the module
    )

    for contribution_id in judged_contribution_ids:
        contribution = record_store.get_contribution(contribution_id)
        named = supersedes_ids(contribution.supersedes if contribution is not None else None)
        for target_id in named:
            if not target_id or target_id in removed_directive_ids:
                continue
            target = record_store.get_contribution(target_id)
            if target is None or target.scope_id != scope.id:
                continue
            # A superseded DIRECTIVE is announced by the directive-set diff; only
            # a claim that lived in context has nothing else speaking for it.
            target_judgment = record_store.get_judgment(target_id)
            if (
                target_judgment is not None
                and read_as(target_judgment.decision, target_judgment.disposition)
                == "accept_as_directive"
            ):
                continue
            _emit_self_notice(
                record_store,
                change_ids=change_ids,
                item=target_id,
                kind="withdrawn",
                source_scope_id=scope.id,
                before=target.content,
                after=None,
                hop=hop,
            )


def _emit_directive_set_change(
    judgment: ScopeManagerJudgment | ScopeManagerBatchJudgment,
    *,
    scope: Scope,
    fleet: FleetConfig,
    record_store: RecordStore,
    previous_summary: ScopeSummary | None,
    change_ids: Sequence[str],
    hop: int = 0,
) -> None:
    """Tell this scope's descendants that its directive set changed (ADR 0014 D1).

    Damping is structural (implementation pin 7): the comparison is between
    the directive ID SETS before and after the amendment, so a context-only
    rewrite — however extensive — emits nothing and a rewording can never
    restart a wave.

    When the set did change, each changed directive is its own event (issue
    #196). Every event of this amendment shares one change id, so a descendant
    still refreshes once for the wave (ADR 0014 D4). ``before`` and ``after``
    on every row are the full id sets.

    A one-for-one replacement stays a single ``directive_superseded`` event
    whose ``item_id`` is the id that left. That is the shape a replaced
    directive already reads as. Any other diff emits one event per id that
    left and one per id that arrived, ids sorted so the order is fixed.
    """
    assert judgment.new_summary is not None  # noqa: S101 — caller-checked invariant
    _emit_directive_set_change_ids(
        {d.id for d in previous_summary.directives} if previous_summary else set(),
        {d.id for d in judgment.new_summary.directives},
        scope=scope,
        fleet=fleet,
        record_store=record_store,
        change_ids=change_ids,
        hop=hop,
    )


def _emit_directive_set_change_ids(
    previous_ids: set[str],
    current_ids: set[str],
    *,
    scope: Scope,
    fleet: FleetConfig,
    record_store: RecordStore,
    change_ids: Sequence[str],
    hop: int = 0,
) -> None:
    """:func:`_emit_directive_set_change` over the two id sets, so an intent replay (which has
    ids, not summaries) emits exactly what the writer would have."""
    removed = sorted(previous_ids - current_ids)
    added = sorted(current_ids - previous_ids)
    if not removed and not added:
        return

    before = ", ".join(sorted(previous_ids)) or None
    after = ", ".join(sorted(current_ids)) or None
    # Mint once. An empty wave_ids would otherwise mint a fresh id on every
    # emit() call, and the descendant would refresh once per id.
    shared_ids = list(dict.fromkeys(change_ids)) or [new_change_id()]

    def emit_one(kind: str, item: str) -> None:
        emit_change_event(
            fleet=fleet,
            record_store=record_store,
            item=item,
            kind=kind,
            source_scope_id=scope.id,
            before=before,
            after=after,
            wave_ids=shared_ids,
            hop=hop,
        )

    if len(removed) == 1 and len(added) == 1:
        emit_one("directive_superseded", removed[0])
        return

    for item in removed:
        # Something also arrived: each id that left is a supersession. A
        # pure retirement (nothing arrived) names each id directive_retired.
        emit_one("directive_superseded" if added else "directive_retired", item)
    for item in added:
        emit_one("directive_appended", item)


def _judge_batch_and_record(
    *,
    contributions: Sequence[Contribution],
    scope: Scope,
    stratum: Stratum,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_manager: ScopeManager,
    summary_max_words: int,
    window_verbatim_tail: int = WINDOW_VERBATIM_TAIL,
    recency_window_size: int = RECENCY_WINDOW_SIZE,
    mode: JudgeMode = "ordinary",
    input_changes: Sequence[ChangeEvent] | None = None,
    change_ids: Sequence[str] | None = None,
    hop: int = 0,
) -> list[ContributionOutcome | JudgeUnavailable]:
    """Judge a batch of contributions in ONE call and persist the results (ADR 0011 D3).

    *contributions* are in arrival order — the order the record appended them.
    Returns one result per contribution, in that same order: its
    :class:`ContributionOutcome`, or its own :class:`JudgeUnavailable` when the
    call failed, so the drain can hand each waiting caller its own result. This
    function never raises for a judge failure; it returns it, per member.

    A batch of ONE takes the single-contribution path verbatim
    (:func:`_judge_and_record`): same tool schema, same prompt, same record
    rows. Batching is additive, never a replacement.

    Each verdict lands as its own judgment row against its own contribution id
    (the UNIQUE constraint is untouched), and a failed call writes one
    judgment-attempt row per member (issues #57/#118). The whole batch produces
    exactly ONE summary write — except when it contains an ``acted_on`` member
    (see below), which splits it into more than one.

    ADR 0017 P3/P5, #229 review fix: the batch tool offers no outcome-
    disposition field at all, so a member carrying ``acted_on`` or
    ``acted_on_operator_item`` (with ``raised_from`` unset — a RAISED
    contribution is judged as an ORDINARY consequence report at the issuer,
    never through the acted_on path, so it batches normally, by design) is
    NEVER passed to :meth:`ScopeManager.judge_batch` — it would silently skip
    the P3 disposition, the P4 claim event, and the P5 raise. Such a member is
    pulled out and judged through :func:`_judge_and_record` instead, in
    ARRIVAL ORDER, interleaved with the surrounding ordinary members (batched
    among themselves in their own sub-groups) so every judgment still sees the
    correctly-amended summary everything before it left behind — under the
    SAME lock this whole function already requires. A batch with no acted_on
    member takes the path below exactly as before.

    The caller MUST hold ``_scope_lock(scope.id)``.
    """
    summary_max_words = summary_budget(scope, summary_max_words)
    # v1.20: see _judge_and_record. Idempotent, so a batch of one that takes that path sweeps twice.
    sweep_date_lapses_locked(
        scope.id, fleet=fleet, record_store=record_store, summary_store=summary_store
    )
    wave_ids = list(dict.fromkeys(change_ids or ()))
    # A batch of ONE takes the single-contribution path verbatim (ADR 0011
    # D3) — unless it belongs to several waves. The single judgment shape
    # carries a SCALAR change id, so routing a multi-wave refresh through it
    # would drop every id but one, and whatever the amendment derives would
    # mint a fresh one: precisely the hole ADR 0014 D4 closes. One notice can
    # be left holding several waves' events when a crash lands between a
    # refresh's judgment and its marking, so this is reachable.
    if len(contributions) == 1 and len(wave_ids) <= 1:
        try:
            return [
                _judge_and_record(
                    contribution=contributions[0],
                    scope=scope,
                    stratum=stratum,
                    fleet=fleet,
                    record_store=record_store,
                    summary_store=summary_store,
                    scope_manager=scope_manager,
                    summary_max_words=summary_max_words,
                    window_verbatim_tail=window_verbatim_tail,
                    recency_window_size=recency_window_size,
                    mode=mode,
                    input_changes=input_changes,
                    change_id=wave_ids[0] if wave_ids else None,
                    hop=hop,
                )
            ]
        except JudgeUnavailable as exc:
            return [exc]

    def _carries_acted_on(c: Contribution) -> bool:
        return (
            c.acted_on is not None or c.acted_on_operator_item is not None
        ) and c.raised_from is None

    if any(_carries_acted_on(c) for c in contributions):
        results_by_id: dict[str, ContributionOutcome | JudgeUnavailable] = {}
        pending_group: list[Contribution] = []

        def _flush_ordinary_group() -> None:
            if not pending_group:
                return
            # Recurses ONCE: `pending_group` has no acted_on member (they were
            # all pulled out below), so this call takes the len==1 shortcut
            # above or the ordinary batch path further down — never this
            # branch again. Note: if this scope's queued batch mixes an
            # acted_on member with a MULTI-WAVE refresh (change_ids has more
            # than one id), the same `change_ids` are handed to every flushed
            # sub-group rather than split among them — rare (a refresh notice
            # never carries acted_on itself), and each sub-group's own
            # amendment still records a real, correct wave attribution; it is
            # just not exclusive across sub-groups.
            for c, r in zip(
                pending_group,
                _judge_batch_and_record(
                    contributions=list(pending_group),
                    scope=scope,
                    stratum=stratum,
                    fleet=fleet,
                    record_store=record_store,
                    summary_store=summary_store,
                    scope_manager=scope_manager,
                    summary_max_words=summary_max_words,
                    window_verbatim_tail=window_verbatim_tail,
                    recency_window_size=recency_window_size,
                    mode=mode,
                    input_changes=input_changes,
                    change_ids=change_ids,
                    hop=hop,
                ),
                strict=True,
            ):
                results_by_id[c.id] = r
            pending_group.clear()

        for contribution in contributions:
            if _carries_acted_on(contribution):
                _flush_ordinary_group()
                try:
                    results_by_id[contribution.id] = _judge_and_record(
                        contribution=contribution,
                        scope=scope,
                        stratum=stratum,
                        fleet=fleet,
                        record_store=record_store,
                        summary_store=summary_store,
                        scope_manager=scope_manager,
                        summary_max_words=summary_max_words,
                        window_verbatim_tail=window_verbatim_tail,
                        recency_window_size=recency_window_size,
                        mode=mode,
                        input_changes=input_changes,
                        change_id=wave_ids[0] if len(wave_ids) == 1 else None,
                        hop=hop,
                    )
                except JudgeUnavailable as exc:
                    results_by_id[contribution.id] = exc
            else:
                pending_group.append(contribution)
        _flush_ordinary_group()
        return [results_by_id[c.id] for c in contributions]

    # 1.24 slice 2c: condense first (see _judge_and_record). A failure fails every member below.
    condense_failure: CondenseFailed | None = None
    condense_ran = False
    content_before = _summary_content(summary_store.read(scope.id))
    try:
        condense_ran = (
            _condense_first(
                scope=scope,
                contributions=list(contributions),
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
                scope_manager=scope_manager,
                summary_max_words=summary_max_words,
            )
            is not None
        )
    except CondenseFailed as exc:
        condense_failure = exc
    # #234 §8: the PRE-write watermark, taken before any of this batch's
    # reads or writes — same lock, same scope every member in this real
    # batch shares (the queue batches within one scope only).
    watermark_before = _scope_watermark(
        scope.id, fleet=fleet, record_store=record_store, summary_store=summary_store
    )
    inputs = _read_judge_inputs(
        scope=scope,
        fleet=fleet,
        record_store=record_store,
        summary_store=summary_store,
        recency_window_size=recency_window_size,
    )

    # ADR 0017 P6 part 2: same discipline as the single path — the kwarg
    # appears only when there is at least one examined item.
    batch_judge_kwargs: dict = {}
    examined_context = _resolve_examined_context(
        scope_id=scope.id,
        current_summary=inputs.current_summary,
        fleet=fleet,
        record_store=record_store,
        summary_store=summary_store,
    )
    if examined_context:
        batch_judge_kwargs["examined_context"] = examined_context
    rows = _context_line_rows(scope.id, inputs.current_summary, record_store)
    if rows:
        batch_judge_kwargs["context_lines"] = rows
    if inputs.current_summary is not None and lineage_offered(
        inputs.current_summary.context, summary_max_words, mode=mode
    ):
        lineage_view = _resolve_lineage_view(
            scope.id,
            inputs.current_summary,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
        )
        if lineage_view and _takes_kwarg(scope_manager.judge_batch, "lineage_view"):
            batch_judge_kwargs["lineage_view"] = lineage_view
    # Adoption link: each member's adopted proposal, keyed by the member's id —
    # the kwarg appears only when at least one member adopts.
    adopted_proposals = {
        c.id: proposal
        for c in contributions
        if (proposal := _resolve_adopted_proposal(c, record_store=record_store)) is not None
    }
    if adopted_proposals:
        batch_judge_kwargs["adopted_proposals"] = adopted_proposals
    if fleet.effective_automation(scope.id) != "auto":
        batch_judge_kwargs["automation"] = fleet.effective_automation(scope.id)  # #322

    if condense_failure is None and not condense_ran:
        _reset_call_log(scope_manager)
    try:
        if condense_failure is not None:
            raise condense_failure
        batch: ScopeManagerBatchJudgment = _AnyJudge(scope_manager).judge_batch(
            scope=scope,
            stratum=stratum,
            ancestor_directives=inputs.ancestor_directives,
            current_summary=inputs.current_summary,
            recent_contributions=inputs.recent_contributions,
            new_contributions=list(contributions),
            summary_max_words=summary_max_words,
            entitlement=inputs.entitlement,
            operator_memory=inputs.operator_memory,
            current_publication=inputs.current_publication,
            peer_publications=inputs.peer_publications,
            parent_publication=inputs.parent_publication,
            window_verbatim_tail=window_verbatim_tail,
            mode=mode,
            input_changes=input_changes,
            change_ids=wave_ids,
            hop=hop,
            **batch_judge_kwargs,
        )
        demoted: set[str] = set()
        if not batch.judge_singly:
            demoted = {
                cid
                for cid, w in getattr(batch, "weaker_than", {}).items()
                if w["quote_verified"] and fleet.effective_automation(scope.id) != "manual"
            }
            if demoted:
                batch = demoted_batch_to_context(
                    batch,
                    demoted,
                    scope=scope,
                    contributions={c.id: c for c in contributions},
                    current_summary=inputs.current_summary,
                )
            _check_context_write(
                batch,
                scope=scope,
                contributions=list(contributions),
                previous_summary=inputs.current_summary,
                record_store=record_store,
                scope_manager=scope_manager,
                summary_max_words=summary_max_words,
            )
    except Exception as exc:  # noqa: BLE001 — every member needs its own error
        _flush_truncation_events(scope_manager, scope_id=scope.id, record_store=record_store)
        # One failed call strands the whole batch, so each member gets the
        # same treatment a single failed judgment gets: its own
        # judgment-attempt row marked JUDGE_FAILED (issues #57/#118), and its
        # own error carrying its own contribution id, so its caller re-judges
        # its own contribution rather than someone else's.
        return _fail_batch(
            contributions,
            exc,
            record_store=record_store,
            outcome=JUDGE_FAILED,
            scope_manager=scope_manager,
        )
    _flush_truncation_events(scope_manager, scope_id=scope.id, record_store=record_store)

    def _judge_singly(c: Contribution, kind: str) -> ContributionOutcome | JudgeUnavailable:
        """One member on the ordinary single path, counted under *kind*."""
        record_store.record_metric_events(
            [_metrics.MetricEvent(kind, scope_id=scope.id)], retention_days=_retention_days()
        )
        try:
            return _judge_and_record(
                contribution=c,
                scope=scope,
                stratum=stratum,
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
                scope_manager=scope_manager,
                summary_max_words=summary_max_words,
                window_verbatim_tail=window_verbatim_tail,
                recency_window_size=recency_window_size,
                mode=mode,
                input_changes=input_changes,
                change_id=wave_ids[0] if wave_ids else None,
                hop=hop,
            )
        except JudgeUnavailable as exc:
            return exc

    if batch.judge_singly:
        # nothing of the batch answer is written; arrival order, each against what the last left
        record_store.record_metric_events(
            [_metrics.MetricEvent("batch_fallback_unowned_line", scope_id=scope.id)],
            retention_days=_retention_days(),
        )
        return [_judge_singly(c, "batch_fallback_single_judgment") for c in contributions]
    alone = set(batch.rejudge_alone) if len(wave_ids) <= 1 else set()
    if alone:
        batch = batch.model_copy(
            update={"verdicts": [v for v in batch.verdicts if v.contribution_id not in alone]}
        )
    _record_outcomes(
        scope_manager,
        scope_id=scope.id,
        record_store=record_store,
        results=[(v.contribution_id, v.decision, None) for v in batch.verdicts],
    )

    # ADR 0018 (#126): at level 1 a member whose verdict reads as binding, or who owns an op
    # that changes the directives, is HELD for the operator: its verdict is recorded verbatim
    # with its own ops beside it, and the batch's one amendment is rebuilt without those ops.
    if fleet.effective_automation(scope.id) != "manual":
        for cid, w in batch.weaker_than.items():
            if not w["quote_verified"]:
                _alert_unverified(record_store, scope.id, cid, w, scope_manager)
    held_ids = _batch_held_member_ids(batch, fleet.effective_automation(scope.id))
    listed = (
        _batch_list_held_ids(batch) | _batch_set_aside_held_ids(batch)
        if fleet.effective_automation(scope.id) != "auto"
        else set()
    )
    held_ids |= listed
    _file_removal_proposals(batch, scope_id=scope.id, record_store=record_store)
    for verdict in batch.verdicts:
        own = tuple(
            o
            for o in (*batch.inherited_relations, *batch.directive_relations)
            if o.get("contribution_id") == verdict.contribution_id
        )
        if verdict.decision != "decline":
            list_hit.flag(
                record_store,
                scope.id,
                verdict.contribution_id,
                own,
                held=fleet.effective_automation(scope.id) != "auto",
                config_path=getattr(scope_manager, "config_path", None),
            )
        set_aside.alert(
            record_store,
            scope.id,
            verdict.contribution_id,
            own,
            config_path=getattr(scope_manager, "config_path", None),
        )

    # One judgment row per verdict, against its own contribution id, in
    # arrival order — the record's shape does not know this was a batch.
    for verdict in batch.verdicts:
        record_store.record_judgment(
            held_payload=(
                _held_member_payload(
                    batch,
                    verdict,
                    inputs.current_summary.version if inputs.current_summary is not None else 0,
                )
                if verdict.contribution_id in held_ids
                else None
            ),
            contribution_id=verdict.contribution_id,
            decision=verdict.decision,
            weaker_than=batch.weaker_than[verdict.contribution_id]["rule_id"]
            if verdict.contribution_id in demoted
            else None,
            judged_by="scope-manager",
            notes=batch.record_notes_for(verdict.contribution_id),
            relations=_relation_rows(
                scope_manager,
                next(
                    (
                        o
                        for o in batch.inherited_relations
                        if o.get("contribution_id") == verdict.contribution_id
                    ),
                    None,
                ),
                next(
                    (
                        o
                        for o in batch.directive_relations
                        if o.get("contribution_id") == verdict.contribution_id
                    ),
                    None,
                ),
            ),
            directive_proposals=_proposal_inputs(batch, verdict.contribution_id),
            # the batch's metrics rows ride with its first judgment row, once
            metric_events=(
                _metrics.without_unapplied_rule_changes(
                    batch.metric_events, held_contribution_ids=held_ids
                )
                if verdict is batch.verdicts[0]
                else ()
            ),
            metrics_retention_days=_retention_days(),
            pending_notices=(
                []
                if verdict.contribution_id in held_ids
                else _pending.notices_for_verdict(batch, verdict)
            ),
        )

    amend = _batch_without_held(
        batch,
        held_ids,
        scope=scope,
        contributions=contributions,
        current_summary=inputs.current_summary,
    )
    summary_updated = False
    if amend.accepted_verdicts and amend.new_summary is not None:
        # Every op names the batch member that motivated it (ADR 0011 D3), so
        # each retirement's reason and each withdrawal's trigger come off the
        # op itself — the record never guesses which contribution meant it.
        circumstances = amend.retirement_circumstances()
        retirements = [
            (
                directive_id,
                amend.verdict_reasoning(contribution_id or ""),
                circumstances.get(directive_id),
            )
            for directive_id, contribution_id in amend.directive_retirements()
        ]
        removals = [
            (directive_id, contribution_id or "")
            for directive_id, contribution_id in amend.directive_removals()
        ]
        # ADR 0017 P4: a coalesced drain is always the batch shape (D4's own note),
        # so the JUDGE's own withdraw_published, if it makes one, must still be
        # tagged claim_corrected rather than a bare "withdrawn" when this batch is
        # reacting to a pending claim_corrected event. The ENGINE's own sweep for
        # that event no longer runs here (v1.16 #221) — it runs exactly once per
        # drain, in `drain_scope`, after the judge, whatever the judge did.
        batch_refresh_correction = (
            next((event for event in input_changes if event.kind == "claim_corrected"), None)
            if mode == "input_change_refresh" and input_changes
            else None
        )
        _write_amendment(
            amend,
            removed_by="refresh" if mode == "input_change_refresh" else "judge",
            scope=scope,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            summary_max_words=summary_max_words,
            previous_summary=inputs.current_summary,
            retirements=retirements,
            removals=removals,
            # A withdraw_published verdict is submitted against the amendment
            # as a whole, so it carries every accepted member's reasoning
            # rather than a guess at which one meant it.
            withdraw_reasoning=amend.batch_reasoning,
            judged_contribution_ids=[v.contribution_id for v in amend.accepted_verdicts],
            withdraw_notice_kind=(
                "claim_corrected" if batch_refresh_correction is not None else "withdrawn"
            ),
            withdraw_correcting_after=(
                batch_refresh_correction.after if batch_refresh_correction is not None else None
            ),
        )
        summary_updated = _summary_content(summary_store.read(scope.id)) != content_before

    # #234 §8: the POST-write watermark, same lock — one value for the
    # whole batch, same as watermark_before, since every member here shares
    # one scope and one summary write. Consequence, stated rather than left
    # implicit: in a batch, watermark_after reflects every ACCEPTED member's
    # contribution, not just whichever session's own member this result is
    # handed back to — the design's own "the session caused this rewrite"
    # reasoning (§8) extends to "a rewrite this session's own member was
    # ONE PART of," which is still true, just not exclusively this session's
    # doing when the batch coalesced with other sessions' contributions.
    watermark_after = _scope_watermark(
        scope.id, fleet=fleet, record_store=record_store, summary_store=summary_store
    )
    results: dict[str, ContributionOutcome | JudgeUnavailable] = {
        c.id: _judge_singly(c, "batch_fallback_replace_name")
        for c in contributions
        if c.id in alone
    }
    for outcome in [
        ContributionOutcome(
            contribution_id=verdict.contribution_id,
            decision=verdict.decision,
            reasoning=verdict.reasoning,
            # A declined member did not update the summary, whatever its
            # batch-mates did — the same thing a single decline reports.
            summary_updated=(
                summary_updated
                and verdict.decision != "decline"
                and verdict.contribution_id not in held_ids
            ),
            watermark_before=watermark_before,
            watermark_after=watermark_after,
        )
        for verdict in batch.verdicts
    ]:
        results[outcome.contribution_id] = outcome
    return [results[c.id] for c in contributions]


def _batch_held_member_ids(batch: ScopeManagerBatchJudgment, level: str) -> set[str]:
    """The batch members a review scope HOLDS (ADR 0018, ADR 0020 D8): none at ``auto``; at
    ``supervised`` the members that own a supersede or retire op; at ``manual`` every binding
    member and every member that owns an op that changes the directives."""
    if level == "auto":
        return set()
    accepted = [v for v in batch.verdicts if v.decision != "decline"]
    if not accepted:
        return set()
    held: set[str] = set()
    for verdict in accepted:
        if verdict.decision == "accept_as_directive" and level == "manual":
            held.add(verdict.contribution_id)
    for op in batch.directive_ops:
        if op.op in (_REVIEW_HELD_OPS if level == "manual" else _SUPERVISED_HELD_OPS):
            # an op that names no member belongs to the first accepted one
            held.add(op.contribution_id or accepted[0].contribution_id)
    return held & {v.contribution_id for v in accepted}


def _batch_list_held_ids(batch: ScopeManagerBatchJudgment) -> set[str]:
    """The accepted members a word-list hit holds for the operator (B5 Q1 switch)."""
    accepted = {v.contribution_id for v in batch.verdicts if v.decision != "decline"}
    return {
        o["contribution_id"]
        for o in (*batch.inherited_relations, *batch.directive_relations)
        if relations.flagged(o) and o["contribution_id"] in accepted
    }


def _demoted_rule(judgment: ScopeManagerJudgment) -> str | None:
    """The inherited rule a note was stored as context under (#321), else ``None``."""
    weaker = getattr(judgment, "weaker_than", None)
    if weaker and weaker["quote_verified"] and judgment.decision == "accept_as_context":
        return weaker["rule_id"]
    return None


def _held_json(judgment: ScopeManagerJudgment) -> str:
    """A held judge answer as stored; ``weaker_than`` appears only when the note has one."""
    empty = None if getattr(judgment, "weaker_than", None) else {"weaker_than"}
    return judgment.model_dump_json(exclude=empty)


def _alert_unverified(
    record_store: RecordStore,
    scope_id: str,
    item_id: str,
    weaker: Mapping[str, Any],
    scope_manager: object,
) -> None:
    """#321: the judge said weaker and could not show the words: the note is stored as a rule, as
    in 1.26, and the operator is told. Nothing is held."""
    _alerts.on_weaker_unverified(
        record_store,
        scope_id,
        item_id,
        weaker["rule_id"],
        config_path=getattr(scope_manager, "config_path", None),
    )


def _append_line_for(context: str, member: Contribution, outcome: dict | None) -> str:
    """*context* plus *member*'s line: under its set-aside mark when the check marked it (#322),
    else the attributed "observed" line."""
    marked = set_aside_label(outcome) if outcome is not None else None
    if marked is None:
        return append_member_line(context, member)
    line = marked_line(member.content, marked)
    return f"{context.rstrip()}\n{line}" if context.strip() else line


def _batch_set_aside_held_ids(batch: ScopeManagerBatchJudgment) -> set[str]:
    """The accepted members the set-aside check holds for the operator (#322). The batch's one
    context was rebuilt without them."""
    accepted = {v.contribution_id for v in batch.verdicts if v.decision != "decline"}
    return {
        o["contribution_id"]
        for o in batch.inherited_relations
        if set_aside.is_held(o) and o["contribution_id"] in accepted
    }


def _held_member_payload(
    batch: ScopeManagerBatchJudgment, verdict: BatchVerdict, summary_version: int
) -> str:
    """The judge's answer for one held batch member, shaped like a single judgment so that an
    approval applies it through the same path: its own verdict and its own ops."""
    accepted = [v for v in batch.verdicts if v.decision != "decline"]
    first = accepted[0].contribution_id if accepted else None
    ops = [
        op for op in batch.directive_ops if (op.contribution_id or first) == verdict.contribution_id
    ]
    held = ScopeManagerJudgment(
        decision=verdict.decision,
        reasoning=verdict.reasoning,
        weaker_than=batch.weaker_than.get(verdict.contribution_id),
        directive_ops=ops,
        new_context=None,
        new_summary=batch.new_summary if ops else None,
        inherited_relation=next(
            (
                o
                for o in batch.inherited_relations
                if o.get("contribution_id") == verdict.contribution_id
            ),
            None,
        ),
        directive_relation=next(
            (
                o
                for o in batch.directive_relations
                if o.get("contribution_id") == verdict.contribution_id
            ),
            None,
        ),
    )
    return encode_held(_held_json(held), summary_version)


def _batch_without_held(
    batch: ScopeManagerBatchJudgment,
    held_ids: set[str],
    *,
    scope: Scope,
    contributions: Sequence[Contribution],
    current_summary: ScopeSummary | None,
) -> ScopeManagerBatchJudgment:
    """The batch as the AMENDMENT sees it: held members' verdicts and ops removed, the one new
    summary rebuilt from what is left. Unchanged when nothing is held."""
    if not held_ids:
        return batch
    first = next((v.contribution_id for v in batch.verdicts if v.decision != "decline"), None)
    kept_ops = [op for op in batch.directive_ops if (op.contribution_id or first) not in held_ids]
    kept_verdicts = [v for v in batch.verdicts if v.contribution_id not in held_ids]
    update: dict = {"directive_ops": kept_ops, "verdicts": kept_verdicts}
    if held_ids & _batch_list_held_ids(batch):
        # the batch's one context was written with the held note in it: rebuild it from the
        # previous context plus each kept context member's own line
        by_id = {c.id: c for c in contributions}
        outcomes = {o.get("contribution_id"): o for o in batch.inherited_relations}
        context = current_summary.context if current_summary is not None else ""
        for v in kept_verdicts:
            if v.decision == "accept_as_context":
                # a kept member's engine label (a departure, a set-aside mark) stays on its line
                context = _append_line_for(
                    context, by_id[v.contribution_id], outcomes.get(v.contribution_id)
                )
        update["new_context"] = context
        batch = batch.model_copy(update={"new_context": context, "context_plan": None})
        update["context_plan"] = None
    if batch.new_summary is not None and any(v.decision != "decline" for v in kept_verdicts):
        update["new_summary"] = _apply_batch_amendment(
            scope=scope,
            current_summary=current_summary,
            contributions={c.id: c for c in contributions},
            ops=kept_ops,
            new_context=batch.new_context,
        )
    return batch.model_copy(update=update)


def _fail_batch(
    contributions: Sequence[Contribution],
    exc: Exception,
    *,
    record_store: RecordStore,
    outcome: str | None,
    scope_manager: object | None = None,
) -> list[ContributionOutcome | JudgeUnavailable]:
    """Record an attempt row per member and return each member's own error.

    *outcome* is :data:`JUDGE_FAILED` when the judge itself ran and failed
    (the judge run is over — issue #118), and ``None`` when the judgment was
    never attempted for these contributions, which leaves them reading as
    ``pending`` with a failed attempt rather than terminally failed.
    """
    error_class = type(exc).__name__
    message = str(exc)
    results: list[ContributionOutcome | JudgeUnavailable] = []
    for contribution in contributions:
        record_store.record_judgment_attempt(
            contribution_id=contribution.id,
            error_class=error_class,
            message=message,
            outcome=outcome,
        )
        results.append(JudgeUnavailable(contribution.id, error_class, message))
    if contributions:
        _record_outcomes(
            scope_manager,
            scope_id=contributions[0].scope_id,
            record_store=record_store,
            results=[(c.id, "failed", error_class) for c in contributions],
        )
    return results


def validate_acted_on(
    fleet: FleetConfig,
    record_store: RecordStore,
    *,
    acted_on: str | None,
    supersedes: str | None,
    agent_scope: str,
) -> None:
    """Enforce every ADR 0017 P1 rule on ``acted_on`` before a contribution is appended.

    The single canonical check — both write surfaces (``strata_contribute`` in
    :mod:`strata.mcp.server` and ``POST /contribute`` below) call this one function, so
    a rule can never drift between them. *agent_scope* is the scope on whose behalf the
    reference is made: the MCP tool's bound scope, or the HTTP body's own
    ``contributor.scope_id`` — either way, "the scope this contribution is stamped as."

    Rejected at the write boundary, each with a message naming which rule failed, in
    this order:

    1. ``acted_on`` together with ``supersedes`` — a correction is the judge's call
       (P3), never the contributor's.
    2. The referenced contribution must exist.
    3. Its scope must be within *agent_scope*'s entitled READ surface — the same
       chain-only check a by-id record lookup runs (``strata_read_contribution``):
       you can act on what you may read by id.
    4. It must have been ADMITTED (an accepting judgment) — a declined, pending, or
       judge-failed contribution never entered memory, so nothing was there to act on
       (CEO add).

    ADR 0017 P5: ``acted_on`` may instead name an OPERATOR act (``op_``-prefixed —
    see :func:`run_contribution`'s own dispatch comment). Rules 2-4 above become:
    the act must exist; its attachment scope (``target_scope_id``) must be within
    *agent_scope*'s entitled surface (the operator layer is attached at or above a
    scope, the same chain rule as an ordinary target's scope); and it must be
    LIVE — not itself a ``retire`` act, and not since superseded — mirroring rule 4's
    "the item that currently stands" exactly, since an operator act carries no
    judgment to check instead.

    A no-op when ``acted_on`` is ``None`` — every pre-P1 call site is unaffected.

    Raises:
        RuntimeError: any of the four rules above failed.
    """
    if acted_on is None:
        return
    if supersedes is not None:
        raise RuntimeError(
            "acted_on and supersedes cannot both be set: an outcome that shows the item "
            "acted on was WRONG is a correction, which the judge decides from the outcome "
            "you report — not something you assert yourself via supersedes. Submit the "
            "outcome with acted_on alone and let the judge classify it."
        )
    if acted_on.startswith("op_"):
        act = record_store.get_operator_act(acted_on)
        if act is None:
            raise RuntimeError(
                f"acted_on={acted_on!r} does not reference an existing operator item."
            )
        if fleet.get_scope(agent_scope) is None:
            raise RuntimeError(
                f"your bound scope {agent_scope!r} no longer exists in the fleet "
                "config — fleet.yaml changed since this session started. Restore "
                "the scope in fleet.yaml or relaunch with a valid binding."
            )
        ancestors = fleet.inter_stratum_ancestors(agent_scope)
        entitled = {agent_scope, *(s.id for s in ancestors)}
        if act.target_scope_id not in entitled:
            raise RuntimeError(
                f"operator item {acted_on!r} is attached at {act.target_scope_id!r}, outside "
                f"your entitled surface (your scope {agent_scope!r} plus its inter-stratum "
                "ancestors). The operator layer is attached at or above a scope, the same "
                "chain-only rule as any other acted_on target."
            )
        if not record_store.is_operator_act_live(acted_on):
            raise RuntimeError(
                f"acted_on={acted_on!r} references an operator item that is no longer "
                "current (superseded or retired) — you can only report an outcome for "
                "the item that currently stands."
            )
        return
    entry = record_store.get_record_entry(acted_on)
    if entry is None:
        raise RuntimeError(f"acted_on={acted_on!r} does not reference an existing contribution.")
    if fleet.get_scope(agent_scope) is None:
        raise RuntimeError(
            f"your bound scope {agent_scope!r} no longer exists in the fleet "
            "config — fleet.yaml changed since this session started. Restore "
            "the scope in fleet.yaml or relaunch with a valid binding."
        )
    ancestors = fleet.inter_stratum_ancestors(agent_scope)
    entitled = {agent_scope, *(s.id for s in ancestors)}
    if entry.contribution.scope_id not in entitled:
        raise RuntimeError(
            f"scope {entry.contribution.scope_id!r} is outside your entitled surface "
            f"(your scope {agent_scope!r} plus its inter-stratum ancestors). "
            "Records and perspective targets stay chain-only: a record "
            "audits the authority that binds you, and a perspective is "
            "composed for your own chain, not a peer's. A scope reachable "
            "only through a reference edge informs you via "
            "strata_read_scope_summary and as a non-binding peer_reference "
            "layer inside your own perspective — never as its own record or "
            "perspective target."
        )
    if entry.judgment is None or not verdict_admits(entry.judgment.decision):
        raise RuntimeError(
            f"acted_on={acted_on!r} references a contribution that was never admitted "
            "into memory (it was declined, or has no verdict yet) — you can only report "
            "an outcome for an item that actually entered the scope's memory."
        )


def validate_adopted_from(
    record_store: RecordStore,
    *,
    adopted_from: str | None,
    acted_on: str | None,
    scope_id: str,
    agent_scope: str,
) -> None:
    """Enforce every rule on ``adopted_from`` before a contribution is appended.

    A session bound to a scope adopts a held proposal — a contribution another
    position made to that scope, admitted only as an attributed proposal by the
    position gate — through an ordinary own-scope contribution naming it. The
    single canonical check: both write surfaces (``strata_contribute`` and
    ``POST /contribute``) call this one function. *scope_id* is the target scope;
    *agent_scope* is the scope the new contribution is stamped as.

    Rejected, each with a message naming which rule failed, in this order:

    1. ``adopted_from`` together with ``acted_on`` — adopting a proposal is a
       decision about this scope's directives, not an outcome report.
    2. The referenced contribution must exist.
    3. It must live in the target scope's own record (``scope_id`` matches).
    4. It must have come from another position (its contributor is not bound to
       the target scope) — an own-scope contribution needs no adoption.
    5. The new contribution's contributor must be bound to the target scope:
       only that scope's own position adopts into it.
    6. The proposal must be one the position gate actually HELD: judged
       ``accept_as_context`` with the gate's held note ending its judgment notes
       (:func:`strata.scope_manager.is_held_note`). Unjudged, declined, or
       admitted without a hold is rejected.

    ``supersedes`` is allowed alongside: adopting a proposal may replace a
    directive. A no-op when ``adopted_from`` is ``None``.

    Raises:
        RuntimeError: any of the rules above failed.
    """
    if adopted_from is None:
        return
    if acted_on is not None:
        raise RuntimeError(
            "adopted_from and acted_on cannot both be set: adopting a held proposal is "
            "a decision about this scope's directives, not a report of acting on an item. "
            "Submit the adoption and the outcome as separate contributions."
        )
    proposal = record_store.get_contribution(adopted_from)
    if proposal is None:
        raise RuntimeError(
            f"adopted_from={adopted_from!r} does not reference an existing contribution."
        )
    if proposal.scope_id != scope_id:
        raise RuntimeError(
            f"adopted_from={adopted_from!r} is a contribution to {proposal.scope_id!r}, "
            f"not to {scope_id!r} — you can only adopt a proposal made to the scope you "
            "are contributing to."
        )
    if proposal.contributor.scope_id == scope_id:
        raise RuntimeError(
            f"adopted_from={adopted_from!r} came from a session bound to {scope_id!r} "
            "itself — it is not a proposal from another position, so there is nothing to "
            "adopt. Contribute the decision directly."
        )
    if agent_scope != scope_id:
        raise RuntimeError(
            f"only a session bound to {scope_id!r} can adopt a proposal into it; this "
            f"contribution is made as {agent_scope!r}. Contributing upward is allowed, "
            "but adoption is own-scope only."
        )
    judgment = record_store.get_judgment(adopted_from)
    if judgment is None:
        raise RuntimeError(
            f"adopted_from={adopted_from!r} is not yet judged — only a proposal the "
            "position gate held can be adopted. Wait for its verdict, then adopt it."
        )
    if judgment.decision == "decline":
        raise RuntimeError(
            f"adopted_from={adopted_from!r} was declined, so there is nothing held to adopt."
        )
    if judgment.decision != "accept_as_context" or not is_held_note(judgment.notes):
        raise RuntimeError(
            f"adopted_from={adopted_from!r} was not held as a proposal by the position "
            "gate — only a held proposal can be adopted."
        )


def run_contribution(
    *,
    scope: Scope,
    stratum: Stratum,
    content: str,
    proposed_classification: Literal["directive", "context"],
    subject: str | None,
    supersedes: str | None,
    contributor: ContributorRef,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_manager: ScopeManager,
    summary_max_words: int,
    window_verbatim_tail: int = WINDOW_VERBATIM_TAIL,
    recency_window_size: int = RECENCY_WINDOW_SIZE,
    batch_cap: int = BATCH_CAP,
    queue_timeout_s: float = QUEUE_WAIT_TIMEOUT_S,
    acted_on: str | None = None,
    adopted_from: str | None = None,
    ends: Mapping[str, object] | None = None,
    fulfils: str | None = None,
    received_via: str | None = None,
) -> ContributionOutcome:
    """Append a contribution to the record and get it judged (ADR 0011 D3).

    The append and the enqueue run under ``_scope_append_lock`` — a short hold
    that makes record order arrival order — and the judgment runs under
    ``_scope_lock``, the same lock the operator correction primitives take, so
    a scope's summary is still always explainable by its record (issue #38,
    ADR 0008 D4). Splitting the two is what lets a contribution arriving while
    a judgment is in flight QUEUE instead of blocking: this caller then either
    becomes the drain worker — judging everything queued, up to *batch_cap*, in
    one call (ADR 0011 D3) — or waits for its own verdict from the batch that
    includes it.

    What a caller sees is unchanged: its own :class:`ContributionOutcome`, or
    its own :class:`JudgeUnavailable` carrying its own contribution id.

    Callers validate the scope (exists / active / entitled) before calling.

    Raises:
        JudgeUnavailable: the scope-manager's judgment failed, or the wait for
            it expired. The contribution and a judgment-attempt event are
            already in the record; retry via :func:`rejudge_contribution`,
            never a fresh contribute (which would duplicate the contribution).
        sqlite3.IntegrityError: *supersedes* or *acted_on* references a missing
            contribution (a client-input error the caller maps to its surface's
            error shape).
        ValueError: *acted_on* and *supersedes* were both given (ADR 0017 P1) —
            a correction is the judge's call, from an outcome report, never
            something the contributor asserts directly. Callers that accept
            richer client input (e.g. :mod:`strata.mcp.server`) validate this
            and every other ``acted_on`` rule earlier, with a friendlier
            message; this is the backstop for every caller of this shared
            choke point, not the primary check.
    """
    from strata.safe_paths import ensure_scope_files_free  # noqa: PLC0415

    ensure_scope_files_free(
        fleet, scope.id, summary_store.summaries_dir, ("summary",)
    )  # one file, one scope (ADR 0002 D5)

    if acted_on is not None and supersedes is not None:
        raise ValueError("acted_on and supersedes cannot both be set on one contribution.")
    if adopted_from is not None and acted_on is not None:
        raise ValueError("adopted_from and acted_on cannot both be set on one contribution.")
    # v1.20: an end condition for the directive this contribution creates, and the id of a
    # judged-condition directive it is evidence for. Both are checked here, before anything is
    # appended; neither decides anything by itself.
    end_condition = validate_ends(ends)
    if end_condition is not None and proposed_classification != "directive":
        raise ValueError("ends is only meaningful on a contribution that proposes a directive.")
    if fulfils is not None:
        validate_fulfils(fulfils, contributor, fleet=fleet, summary_store=summary_store)
    # ADR 0017 P5: the API keeps ONE `acted_on` field; the app resolves which
    # storage column the id belongs in. Ids are minted so this dispatch is
    # unambiguous and never needs a lookup: contribution ids are `c_`-prefixed,
    # operator act ids `op_`-prefixed (record_store's `_new_contribution_id`/
    # `_new_operator_act_id`, by design — "never mistaken for" the other).
    is_operator_target = acted_on is not None and acted_on.startswith("op_")
    queue = _scope_queue(scope.id)
    with _scope_append_lock(scope.id):
        contribution = record_store.append_contribution(
            scope_id=scope.id,
            content=content,
            proposed_classification=proposed_classification,
            subject=subject,
            supersedes=supersedes,
            contributor=contributor,
            acted_on=None if is_operator_target else acted_on,
            acted_on_operator_item=acted_on if is_operator_target else None,
            adopted_from=adopted_from,
            ends=end_condition.model_dump_json() if end_condition is not None else None,
            fulfils=fulfils,
            received_via=received_via,
        )
        _alerts.on_engine_event(record_store)  # a contribution is an engine event
        ticket = queue.enqueue(contribution.id, contribution)

    while True:
        try:
            turn = queue.await_turn(ticket, timeout=queue_timeout_s)
        except TimeoutError as exc:
            # A wedged drain fails loudly rather than hanging this caller
            # forever. The contribution stays in the record, unjudged and
            # re-judgeable: the attempt row is written WITHOUT the
            # JUDGE_FAILED marker, since no judge run ended here (issue #118).
            queue.abandon(ticket)
            (error,) = _fail_batch([contribution], exc, record_store=record_store, outcome=None)
            raise error from exc

        if turn == "settled":
            return _return_settled(ticket, record_store)

        # This caller is now the drain worker. It judges whatever is queued —
        # its own contribution among them, unless another drain already took
        # it, in which case the batch it takes may be empty and it goes back
        # to waiting.
        try:
            batch = queue.take_batch(batch_cap if BATCHES_ENABLED else 1)
            if batch:
                _drain_batch(
                    batch,
                    queue=queue,
                    scope=scope,
                    stratum=stratum,
                    fleet=fleet,
                    record_store=record_store,
                    summary_store=summary_store,
                    scope_manager=scope_manager,
                    summary_max_words=summary_max_words,
                    window_verbatim_tail=window_verbatim_tail,
                    recency_window_size=recency_window_size,
                )
        finally:
            # Always hand the role back, even if the drain broke: the next
            # caller takes it and judges what is still queued.
            queue.release_drain()

        if ticket.settled:
            return _return_settled(ticket, record_store)


def _drain_batch(
    batch: Sequence[QueueTicket],
    *,
    queue,  # noqa: ANN001 — strata.locks.ScopeWorkQueue, typed loosely to avoid a cycle
    scope: Scope,
    stratum: Stratum,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_manager: ScopeManager,
    summary_max_words: int,
    window_verbatim_tail: int,
    recency_window_size: int = RECENCY_WINDOW_SIZE,
) -> None:
    """Judge one taken batch and publish each member's result (ADR 0011 D3).

    The judgment runs under ``_scope_lock``; the results are published AFTER
    that lock is released, so the summary lock and the queue's own condition
    are never held at the same time and cannot deadlock.

    Every taken ticket is settled before this returns — with its outcome, or,
    if the drain itself broke, with its own error. A taken ticket must never be
    left waiting on a batch nobody will judge again.
    """
    contributions = [ticket.payload for ticket in batch]
    try:
        with _scope_lock(scope.id):
            results = _judge_batch_and_record(
                contributions=contributions,
                scope=scope,
                stratum=stratum,
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
                scope_manager=scope_manager,
                summary_max_words=summary_max_words,
                window_verbatim_tail=window_verbatim_tail,
                recency_window_size=recency_window_size,
            )
            _confirm_wording_pairs(
                scope.id,
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
                scope_manager=scope_manager,
            )
    except Exception as exc:  # noqa: BLE001 — the drain broke, not the judge
        # Not a judge failure (those come back as results): the drain itself
        # failed — a store error, a bug. The waiters still get their own
        # errors and their own attempt rows, best-effort, and the drain's own
        # caller sees the original exception.
        try:
            results = _fail_batch(contributions, exc, record_store=record_store, outcome=None)
        except Exception:  # noqa: BLE001 — the record is unreachable too
            results = [
                JudgeUnavailable(ticket.key, type(exc).__name__, str(exc)) for ticket in batch
            ]
        queue.settle_batch(
            batch, {ticket.key: result for ticket, result in zip(batch, results, strict=True)}
        )
        raise

    queue.settle_batch(
        batch, {ticket.key: result for ticket, result in zip(batch, results, strict=True)}
    )


def _return_settled(ticket: QueueTicket, record_store: RecordStore) -> ContributionOutcome:
    """The ticket's outcome, then (never inside the judgment) the review-pass counter: after the
    Nth completed judgment the pass starts as a detached process (ADR 0020 D3). A failed judgment
    raises first and counts nothing."""
    outcome = _unwrap_ticket(ticket)
    _review_pass.maybe_trigger(record_store)
    return outcome


def _unwrap_ticket(ticket: QueueTicket) -> ContributionOutcome:
    """Return the ticket's outcome, or raise the error published for it.

    Each waiting caller gets its OWN result: its outcome, or its own
    :class:`JudgeUnavailable` carrying its own contribution id (ADR 0011 D3).
    """
    result = ticket.result
    if isinstance(result, JudgeUnavailable):
        raise result
    if not isinstance(result, ContributionOutcome):  # pragma: no cover — defensive
        raise JudgeUnavailable(
            ticket.key,
            "DrainPublishedNothing",
            f"The judgment queue settled contribution {ticket.key} with no result.",
        )
    return result


def rejudge_contribution(
    contribution_id: str,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_manager: ScopeManager,
    summary_max_words: int,
    window_verbatim_tail: int = WINDOW_VERBATIM_TAIL,
    recency_window_size: int = RECENCY_WINDOW_SIZE,
) -> ContributionOutcome:
    """Idempotently (re-)judge a contribution that has no verdict yet (issue #57).

    No-op returning the existing judgment if one exists. Otherwise re-reads the
    *current* summary, judges, records the judgment, and updates the summary —
    all under the same per-scope lock as :func:`run_contribution`, so a re-judge
    never races a concurrent contribution or another re-judge (issue #38). A
    verdict is an exercise of scope authority: re-judge invokes the
    scope-manager, it never fabricates one.

    Raises:
        KeyError: *contribution_id* is not in the record.
        RuntimeError: the contribution's scope or stratum no longer resolves in
            the fleet config.
        JudgeUnavailable: the scope-manager's judge() call failed again. A fresh
            judgment-attempt-failed event is recorded; the contribution stays
            pending and can be re-judged again later.
    """
    contribution = record_store.get_contribution(contribution_id)
    if contribution is None:
        raise KeyError(f"Contribution not found: {contribution_id!r}")
    if is_engine_note(contribution.subject):
        raise RuntimeError(engine_note_rejudge_message(contribution_id))

    scope = fleet.get_scope(contribution.scope_id)
    if scope is None:
        raise RuntimeError(
            f"Scope {contribution.scope_id!r} for contribution {contribution_id!r} "
            "no longer exists in the fleet config."
        )
    stratum = next((s for s in fleet.strata if s.id == scope.stratum_id), None)
    if stratum is None:
        raise RuntimeError(
            f"Stratum {scope.stratum_id!r} for scope {scope.id!r} not found in fleet config."
        )

    from strata.safe_paths import ensure_scope_files_free  # noqa: PLC0415

    ensure_scope_files_free(fleet, scope.id, summary_store.summaries_dir, ("summary",))  # D5
    with _scope_lock(scope.id):
        existing = record_store.get_judgment(contribution_id)
        if existing is None and record_store.dismissed_notes([contribution_id]):
            raise RuntimeError(
                f"Contribution {contribution_id} was dismissed unjudged; it is not judged. "
                "Contribute it again if it still holds."
            )
        if existing is not None:
            # Idempotent: a verdict already exists — return it, touch nothing.
            return ContributionOutcome(
                contribution_id=contribution_id,
                decision=existing.decision,
                # The record-only parts (the decision prefix and the same-scope
                # provenance line) are the record's own account, not the judge's
                # reasoning: an idempotent rejudge returns the same reasoning the
                # first call did.
                reasoning=strip_record_only_notes(existing.notes or ""),
                summary_updated=False,
            )
        outcome = _judge_and_record(
            contribution=contribution,
            scope=scope,
            stratum=stratum,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            scope_manager=scope_manager,
            summary_max_words=summary_max_words,
            window_verbatim_tail=window_verbatim_tail,
            recency_window_size=recency_window_size,
        )
        _confirm_wording_pairs(
            scope.id,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            scope_manager=scope_manager,
        )
        return outcome


# ---------------------------------------------------------------------------
# Drain (ADR 0014 D6) — bring a scope up to date with the inputs its memory
# rests on, before anyone reads it.
# ---------------------------------------------------------------------------


class DrainFailed(Exception):
    """Raised when a drain's judge call failed (ADR 0014 D6, pin 5).

    Distinct from :class:`JudgeUnavailable`, which names ONE contribution a
    caller should re-judge: a drain's caller owes nothing to any particular
    notice — the change events simply stay unprocessed, so the next read
    drains them again. Typed so a read surface can swallow exactly this and
    still fail loudly on anything else: a read must never fail because a
    refresh could not run (pin 5), but it must not swallow a bug either.
    """

    def __init__(self, scope_id: str, error_class: str, message: str, pending: int) -> None:
        self.scope_id = scope_id
        self.error_class = error_class
        self.pending = pending
        super().__init__(message)


@dataclass
class DrainOutcome:
    """What one :func:`drain_scope` call did.

    ``judged`` is False when no judge call was made at all — an empty queue,
    or a queue whose notices already carry verdicts. A caller reporting
    "refresh pending: N" reads ``events_processed``; it is never a count of
    judge outages (pin 4), which are a different thing entirely.

    ``processed_events`` are those same events, in full. A read surface hands
    them to :func:`~strata.perspective.compose_perspective` as
    ``just_processed`` so the reader that paid for the refresh is TOLD what
    changed on that read (ADR 0014 D5, issue #203) — composition filters to
    unprocessed events, and the drain has just made these processed.
    """

    scope_id: str
    events_processed: int
    judged: bool
    outcomes: list[ContributionOutcome]
    processed_events: list[ChangeEvent] = field(default_factory=list)


def _confirm_wording_pairs(
    scope_id: str,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_manager: ScopeManager,
) -> None:
    """1.27 (#331): a judge run of *scope_id* also judges a bounded number of its unjudged
    wording pairs. The caller holds the scope lock. Never fails the run."""
    try:
        limit = meaning_check.confirm_max()
        if limit > 0:
            meaning_check.confirm_structure_conflicts(
                scope_id,
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
                judge=scope_manager,
                limit=limit,
            )
    except Exception:  # noqa: BLE001 — the pairs stay unjudged and are tried again
        _logger.warning("wording pairs of %s were not confirmed", scope_id, exc_info=True)


def drain_is_noop(
    scope_id: str,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> bool:
    """Would :func:`drain_scope` do nothing at all for *scope_id*?

    Lock-free and read-only, and that is the whole point: the drain sits on
    the read path of every bind and perspective read (ADR 0014 D6), so a
    scope with nothing pending must be answerable without taking
    ``scope_lock`` — a quiet read would otherwise wait behind any in-flight
    judgment for that scope, which is an LLM call — and without constructing
    a judge client it will not use.

    Racy by design, in the harmless direction. A change event landing
    immediately after this returns True is drained by the next read, exactly
    as one landing immediately after a drain's own queue read is. The
    guarantee ADR 0014 D6 makes is that nobody reads a scope without first
    bringing it up to date as of the read; it was never that the queue is
    empty at the instant composition begins.

    Returns:
        ``True`` when there is nothing pending AND no legacy spliced row left
        to remove. A scope the fleet no longer holds returns ``False``, so the
        caller still reaches :func:`drain_scope` and gets its error rather
        than silence.
    """
    if fleet.get_scope(scope_id) is None:
        return False
    if record_store.list_change_events(scope_id=scope_id, unprocessed_only=True):
        return False
    # 1.27 (#331): a wording pair still to be confirmed (a failed one is tried again)
    if (
        meaning_check.only_confirmed()
        and meaning_check.confirm_max() > 0
        and meaning_check.has_open_pairs(
            scope_id, fleet=fleet, record_store=record_store, summary_store=summary_store
        )
    ):
        return False
    # ADR 0015 D5's migration has to be reachable from a READ, or it never
    # runs where it is needed most: a scope carrying spliced copies with an
    # empty queue is the settled state of every scope nobody has written to
    # since the upgrade, and D6's "nothing pending" alone would skip it
    # lock-free forever. So a pending unsplice is work, and this says so.
    #
    # Read-only, no lock, and self-terminating: after the first unsplice the
    # check finds nothing and the scope goes back to answering reads without
    # the lock. What it costs until then — one summary read and one record
    # lookup per directive row — is the price of a migration that runs once
    # rather than a filter the read path pays for forever (D5, Rejected).
    summary = summary_store.read(scope_id)
    if summary is None:
        return True
    return not _legacy_copied_directive_ids(summary, scope_id=scope_id, record_store=record_store)


def _legacy_copied_directive_ids(
    summary: ScopeSummary,
    *,
    scope_id: str,
    record_store: RecordStore,
) -> list[str]:
    """Return the ids in *summary* that a pre-0015 splice copied in (ADR 0015 D5).

    The exact test, in one place, because two callers ask the same question and
    must not be able to disagree about it: :func:`_unsplice_legacy_copies`,
    which removes these rows under the scope lock, and :func:`drain_is_noop`,
    which reports the pending removal as work so a read actually reaches it.

    A directive id IS a contribution id, and a contribution is appended to
    exactly one scope's record. So a row whose contribution lives in ANOTHER
    scope's record was copied here mechanically and was never judged into this
    scope, while a row from this scope's own record — or one the record has
    never heard of at all — is left alone. Absence of evidence is not evidence
    of a copy.

    Read-only and lock-free, which is what lets ``drain_is_noop`` ask.
    """
    return [
        directive.id
        for directive in summary.directives
        if (contribution := record_store.get_contribution(directive.id)) is not None
        and contribution.scope_id != scope_id
    ]


def _unsplice_legacy_copies(
    scope: Scope,
    *,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> None:
    """Drop directive rows a pre-0015 splice copied into *scope*'s summary (ADR 0015 D5).

    The exact inverse of the splice, and exact for the same reason it was:
    a directive id IS a contribution id, and a contribution is appended to
    exactly one scope's record. A row whose contribution lives in ANOTHER
    scope's record was copied here mechanically and was never judged into this
    scope, so ADR 0014 D7's "no stored state is rewritten" does not cover it —
    D7 protected JUDGED state, and the splice was never judgment.

    Two rows are NEVER removed, and both matter more than the cleanup:

    - one whose contribution is in this scope's own record — the scope
      admitted it, and it is the scope's own memory;
    - one the record has never heard of — an operator-attached row, a
      hand-migrated one, anything at all. Absence of evidence is not evidence
      of a copy, and removing on a guess destroys memory.

    ``source_scope_id`` is deliberately not the test (ADR 0015 D5): the HTTP
    route lets a contributor's scope differ from the target scope, so it says
    who typed, not where the row was admitted.

    Idempotent by construction: a second call finds nothing to remove and
    writes nothing — no summary version bump, no second record note. This is a
    migration that happens once, not a filter the read path pays for forever.

    The caller MUST hold ``_scope_lock(scope.id)``.
    """
    current = summary_store.read(scope.id)
    if current is None:
        return
    removed = _legacy_copied_directive_ids(current, scope_id=scope.id, record_store=record_store)
    if not removed:
        return

    kept = [d for d in current.directives if d.id not in set(removed)]
    _metrics.check_directive_size(
        record_store,
        scope.id,
        summary_store.write(scope.id, current.model_copy(update={"directives": kept})),
        config_path=_memory_settings.project_config_path(),
        scope=scope,
    )

    # The record says what moved and why. Stamped processed at birth (ADR 0014
    # D4's "recorded, never drained" shape): this reports mechanical work
    # already done, not a refresh anyone still owes — the directives it names
    # are unchanged in their owners' summaries and still bind this scope
    # through the ancestor walk (ADR 0015 D2).
    rendered = ", ".join(removed)
    record_store.append_change_notice(
        scope_id=scope.id,
        content=(
            "[Manager refresh — directive rows copied here by the pre-1.11 parent splice "
            "were removed; they live in their owning scope's summary and reach this scope "
            f"by composition (ADR 0015 D5). Removed: {rendered}.]"
        ),
        contributor=ContributorRef(
            scope_id=scope.id,
            skill="scope-manager",
            session_id="refresh",
            ts=datetime.now(tz=UTC).isoformat(),
        ),
        change_id=new_change_id(),
        source_scope_id=None,
        item_id=removed[0],
        kind=DIRECTIVE_UNSPLICED,
        before=rendered,
        after=None,
        processed=True,
    )


def _sweep_ancestor_removals(
    scope: Scope,
    events: Sequence[ChangeEvent],
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> None:
    """Withdraw items an ancestor's retirement left with no anchor (ADR 0015 D3).

    An inherited directive binds the scope, so a published item may anchor to
    it (D3). When the ancestor retires or supersedes it, the descendant's
    items anchored ONLY to that id lose their last anchor, and ADR 0007 D3's
    rule applies unchanged: an item lives while any anchor lives, and is
    withdrawn mechanically when none does. Mechanical, because the LOCAL case
    is — a rule that is mechanical for one's own retirements and judged for an
    ancestor's would be a second rule, and the descendant's judge would be
    deciding whether the ancestor's retirement counted.

    Runs at the top of the drain, BEFORE the judge, so the judge is shown the
    swept publication rather than asked to do the sweeping. It needs no judge,
    which is why a keyless drain runs it too.

    The removed ids come off the change events themselves: ``before`` minus
    ``after`` when the event carries both directive-id sets, plus ``item_id``.
    An amendment that changes several directives emits one event per id (issue
    #196); a one-for-one replacement is still one ``directive_superseded`` row
    whose sets carry both ids. Either shape withdraws every id that left.

    The surviving set is every id that still binds this scope — its own
    summary plus the CURRENT ancestor walk — so an item anchored to a second,
    still-standing inherited directive is left alone.

    The caller MUST hold ``_scope_lock(scope.id)``.
    """
    removals = [e for e in events if e.kind in ("directive_retired", "directive_superseded")]
    if not removals:
        return

    own = summary_store.read(scope.id)
    surviving = {d.id for d in own.directives} if own is not None else set()
    for _ancestor_scope_id, directives in ancestor_directives(
        scope.id, fleet=fleet, summary_store=summary_store
    ):
        surviving.update(d.id for d in directives)

    for event in removals:
        if event.before is not None and event.after is not None:
            before = {i.strip() for i in event.before.split(",") if i.strip()}
            after = {i.strip() for i in event.after.split(",") if i.strip()}
            removed = before - after
        else:
            removed = set()
        # `item_id` always names one removed directive; the set arithmetic
        # above only ever ADDS the siblings it travelled with.
        removed.add(event.item_id)
        propagate_directive_removals(
            scope.id,
            removed,
            event.contribution_id,
            surviving_directive_ids=surviving,
            fleet=fleet,
            record_store=record_store,
            summaries_dir=str(summary_store.summaries_dir),
            # ADR 0014 D4: this withdrawal is a consequence of that change,
            # one hop further out — never an independent change of its own.
            change_ids=[event.change_id],
            hop=event.hop + 1,
        )


def drain_scope(
    scope_id: str,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_manager: ScopeManager | None,
    summary_max_words: int,
    window_verbatim_tail: int = WINDOW_VERBATIM_TAIL,
    recency_window_size: int = RECENCY_WINDOW_SIZE,
    lock_timeout: float | None = None,
) -> DrainOutcome:
    """Judge what changed for *scope_id* (ADR 0014 D6, ADR 0015 D6).

    One job, in one place, because there is one refresh mechanism
    (implementation pin 6) and both entry points — the MCP server's
    drain-on-read and ``strata launch``/``strata refresh`` — go through it:
    every unprocessed change event, judged as one batch.

    ADR 0015 D1 deleted the step that used to come first. The parent-directive
    splice copied an ancestor's rows into this scope's stored summary; a
    directive now lives in exactly one summary — its owner's — and reaches a
    descendant by composition on every read (D2), so there is nothing left to
    copy and no unconditional mechanical work a settled scope has to pay for.
    An MCP-only user still inherits everything that binds them, because the
    inheriting happens where they read.

    ``scope_manager=None`` judges nothing: a keyless server has no mechanical
    work left to do at read time beyond what the sweep below does. Nothing is
    attempted, so nothing records an attempt row — a judge that was never
    configured is not a judge outage (implementation pin 4).

    Coalescing IS batch judgment (implementation pin 1): N pending change
    events for one scope become ONE
    :class:`~strata.scope_manager.ScopeManagerBatchJudgment` — one amendment,
    one summary write, one verdict row per event — carrying every one of their
    change ids (ADR 0014 D4) and rendering the events themselves as the judge's
    INPUT CHANGES block (D5). There is no separate coalescing mechanism to get
    out of step with the batch path.

    Judged in ``input_change_refresh`` mode, so the amendment may ADMIT as well
    as retire (ADR 0014 D2): the notice being judged is a real contribution, so
    a directive minted from it carries honest provenance. The engine still
    never edits the scope's memory — only its judge does.

    The resulting judgment carries ``hop`` = the drained events' highest hop
    plus one, and every drained change id, so whatever writes the derived
    change events (ADR 0014 D4's inheritance) reads both off the judgment
    rather than re-deriving them.

    Every event drained is marked processed WHATEVER the verdict (ADR 0014 D5):
    a decline is a refresh that ran and decided nothing needed changing, not a
    refresh still owed. The row itself is kept forever.

    Idempotent by the no-op-if-judged rule (pin 1): an event whose notice
    already carries a verdict — a crash between the judgment write and the
    marking — is marked processed without a second judge call, and a scope with
    nothing pending makes no judge call at all.

    Runs under ``scope_lock`` (ADR 0012), like every other summary write. The
    caller must NOT already hold it; the MCP read path does not.

    *lock_timeout* bounds that wait, in seconds. ``None`` (the CLI and every
    other caller) waits until the lock is free. A number gives up instead:
    the drain touches nothing and returns an outcome with
    ``events_processed == 0``, so the caller can still report the events as
    owed. The MCP read path passes one so a perspective read does not block
    for the length of an in-flight judgment (issue #196).

    Raises:
        RuntimeError: *scope_id* or its stratum no longer resolves in the fleet.
        DrainFailed: the judge call failed. A judgment-attempt-failed event is
            recorded against each notice exactly as on the contribute path, the
            events stay unprocessed, and the next drain retries them.
    """
    scope = fleet.get_scope(scope_id)
    if scope is None:
        raise RuntimeError(f"Scope {scope_id!r} does not exist in the fleet config.")
    stratum = next((s for s in fleet.strata if s.id == scope.stratum_id), None)
    if stratum is None:
        raise RuntimeError(
            f"Stratum {scope.stratum_id!r} for scope {scope.id!r} not found in fleet config."
        )

    lock = _scope_lock(scope.id)
    if lock_timeout is None:
        lock.__enter__()
    elif not lock.try_enter(lock_timeout):
        return DrainOutcome(
            scope_id=scope.id,
            events_processed=0,
            judged=False,
            outcomes=[],
        )
    try:
        # v1.22 P2: finish what a death between a summary write and its after-write steps left
        # pending. We hold the scope lock here (a drain that could not get it returned above,
        # so a replay is deferred, never waited on).
        recover_amendment_intents(
            scope.id, fleet=fleet, record_store=record_store, summary_store=summary_store
        )
        # ADR 0015 D5, first and once: a legacy spliced row still sitting in
        # this scope's summary would otherwise land in the sweep's surviving
        # set below and keep an un-anchored item alive after its directive was
        # retired upstream.
        _unsplice_legacy_copies(scope, record_store=record_store, summary_store=summary_store)

        events = record_store.list_change_events(scope_id=scope.id, unprocessed_only=True)

        # Mechanical, and BEFORE the judge (ADR 0015 D3): an ancestor's
        # retirement withdraws this scope's items that rested on it, by the
        # same rule a local retirement does. Runs with or without a judge, and
        # leaves the events unprocessed — the judge still has to reconcile the
        # context behind them.
        _sweep_ancestor_removals(
            scope,
            events,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
        )

        if scope_manager is not None:
            _confirm_wording_pairs(
                scope.id,
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
                scope_manager=scope_manager,
            )

        if scope_manager is None or not events:
            # Nothing to judge: a keyless server, or a scope over settled
            # state. Either way the drain is done (ADR 0015 D6) — there is no
            # second, mechanical half left to run unconditionally.
            return DrainOutcome(
                scope_id=scope.id,
                events_processed=0,
                judged=False,
                outcomes=[],
            )

        # One notice may carry several events (a coalesced emission), and an
        # event's notice may already have been judged. Both collapse here, in
        # event order, so the batch judges each notice exactly once.
        to_judge: list[Contribution] = []
        seen: set[str] = set()
        for event in events:
            if event.contribution_id in seen:
                continue
            seen.add(event.contribution_id)
            notice = record_store.get_contribution(event.contribution_id)
            if notice is None or record_store.get_judgment(event.contribution_id) is not None:
                continue
            to_judge.append(notice)

        if not to_judge:
            # Every notice already has a verdict: the refresh ran, only the
            # marking did not land. Consume the events rather than judging a
            # second time — a verdict is never re-taken (issue #57).
            for event in events:
                record_store.mark_change_event_processed(event.id)
            return DrainOutcome(
                scope_id=scope.id,
                events_processed=len(events),
                judged=False,
                outcomes=[],
                processed_events=list(events),
            )

        change_ids = list(dict.fromkeys(event.change_id for event in events))
        # ADR 0014 D4's backstop budget: this refresh sits one hop beyond the
        # furthest-travelled event it drained, and the judgment carries that so an
        # emitter writing derived events inherits the distance instead of
        # restarting the wave at zero.
        refresh_hop = max(event.hop for event in events) + 1

        results = _judge_batch_and_record(
            contributions=to_judge,
            scope=scope,
            stratum=stratum,
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            scope_manager=scope_manager,
            summary_max_words=summary_max_words,
            window_verbatim_tail=window_verbatim_tail,
            recency_window_size=recency_window_size,
            mode="input_change_refresh",
            input_changes=events,
            change_ids=change_ids,
            hop=refresh_hop,
        )

        # ADR 0017 v1.16 #221: the engine's claim-correction sweep runs exactly
        # once per drain, for every drained claim_corrected event, AFTER the judge —
        # whatever it did: amended, accepted with no change, declined, or failed
        # outright (none of those last two ever reach `_write_amendment`, which is
        # why this cannot live there — see its own docstring). The invariant is
        # mechanical (P4 decision A): a scope told a claim is wrong must not keep
        # publishing it verbatim, regardless of what its own judge chose to do about
        # it. Reads the CURRENT publication, so an item the judge's own
        # withdraw_published already removed (inside `_write_amendment`, above, on
        # the accept path) is already gone and skipped for free — no separate
        # already-withdrawn bookkeeping needed, and a retried drain (this whole
        # block re-run after a judge failure) cannot double-notify for the same
        # reason: by the second attempt the item is no longer there to withdraw.
        for event in events:
            if event.kind != "claim_corrected":
                continue
            # Restore act design, point 2 — same write as the same-scope
            # site above, once per (drained) change id.
            record_store.record_claim_correction(
                change_id=event.change_id,
                claim_id=event.item_id,
                scope_id=scope.id,
                corrected_claim_content=event.before or "",
                correcting_content=event.after or "",
            )
            verbatim_withdrawn = propagate_claim_correction(
                scope.id,
                claim_id=event.item_id,
                corrected_claim_content=event.before or "",
                correcting_content=event.after or "",
                trigger_id=event.contribution_id,
                already_withdrawn=[],
                fleet=fleet,
                record_store=record_store,
                summaries_dir=str(summary_store.summaries_dir),
                change_ids=[event.change_id],
                hop=refresh_hop,
            )
            # Issue #219 C: the owner-judge's own paraphrase check, same
            # unconditional shape as the sweep above — runs whatever the
            # drained refresh judgment did, including a decline or a failure
            # (neither of which ever reaches `_write_amendment`).
            check_claim_carriers(
                scope.id,
                claim_id=event.item_id,
                corrected_claim_content=event.before or "",
                correcting_content=event.after or "",
                trigger_id=event.contribution_id,
                already_withdrawn=[item.id for item in verbatim_withdrawn],
                scope_manager=scope_manager,
                fleet=fleet,
                record_store=record_store,
                summaries_dir=str(summary_store.summaries_dir),
                change_ids=[event.change_id],
                hop=refresh_hop,
            )

        failures = [r for r in results if isinstance(r, JudgeUnavailable)]
        if failures:
            # The attempt rows are already written (issues #57/#118). Leaving
            # the events unprocessed is what makes the refresh still owed: the
            # next read drains them again, and until then the perspective's
            # `input_changes` still lists them (pin 5).
            first = failures[0]
            raise DrainFailed(scope.id, first.error_class, str(first), len(events))

        for event in events:
            record_store.mark_change_event_processed(event.id)

        return DrainOutcome(
            scope_id=scope.id,
            events_processed=len(events),
            judged=True,
            outcomes=[r for r in results if isinstance(r, ContributionOutcome)],
            # The events as they were BEFORE the marking above: what a read
            # surface shows its reader on this very read (ADR 0014 D5, #203).
            processed_events=list(events),
        )
    finally:
        lock.__exit__(None, None, None)


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------


def create_app(*, settings: Settings | None = None) -> FastAPI:
    """Construct and return the FastAPI application.

    Args:
        settings: Optional :class:`Settings` instance.  When provided, the
            app's dependency overrides are pre-wired so that
            ``get_settings`` resolves to this instance.  Useful in tests.

    Returns:
        A fully configured :class:`FastAPI` application.
    """
    resolved_settings = settings  # capture for the lifespan closure

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        effective = resolved_settings if resolved_settings is not None else get_settings()
        paths = resolve_storage_paths(effective)
        run_migrations(paths.db_path)
        # Cross-process scope lock directory (issue #19, ADR 0012): the
        # Console backend is its own OS process, separate from every
        # ``strata-mcp`` session process, so it must agree on the same
        # ``<db_dir>/.locks`` the MCP server derives in ``_init_stores``.
        configure_lock_dir(pathlib.Path(paths.db_path).parent / ".locks")
        # SummaryStore.__init__ creates summaries_dir on construct; ensure it
        # exists by instantiating one here.
        SummaryStore(paths.summaries_dir)
        # Hold a FleetReloader on app.state rather than a frozen FleetConfig
        # snapshot (lazy reload-on-read, ADR 0002 addendum): every
        # fleet-reading request stats fleet.yaml before serving, so a scope
        # added to fleet.yaml after this process started becomes visible on
        # the next request without a restart. An invalid file at reload time
        # keeps serving the last good fleet — see get_fleet()/list_scopes_endpoint.
        fleet_path = pathlib.Path(paths.fleet_yaml_path)
        app.state.fleet_reloader = FleetReloader(fleet_path)
        from strata.judge_usage import bind_usage_db, unbind_usage_db  # noqa: PLC0415

        previous_usage_db = bind_usage_db(paths.db_path)
        try:
            yield
        finally:
            unbind_usage_db(previous_usage_db)

    application = FastAPI(
        title="Strata",
        description="Shared memory for agent fleets.",
        version=__version__,
        lifespan=lifespan,
    )

    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: settings

    # -----------------------------------------------------------------------
    # GET / — redirect to the Console UI
    # -----------------------------------------------------------------------

    @application.get("/", include_in_schema=False)
    def root_redirect() -> RedirectResponse:
        """Redirect the root URL to the Strata Console UI."""
        return RedirectResponse(url="/ui/index.html", status_code=307)

    # -----------------------------------------------------------------------
    # Static file mount — Strata Console UI
    # Served at /ui; resolved relative to the package root so that
    # `make run` works from any working directory.
    # -----------------------------------------------------------------------
    if _UI_DIR.is_dir():
        application.mount("/ui", StaticFiles(directory=str(_UI_DIR)), name="ui")

    # -----------------------------------------------------------------------
    # POST /contribute
    # -----------------------------------------------------------------------

    @application.post("/contribute", response_model=ContributeResponse)
    def contribute(
        body: ContributeRequest,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
        scope_manager: ScopeManager = Depends(get_scope_manager),
        request_settings: Settings = Depends(get_settings),
    ) -> ContributeResponse:
        """Accept a contribution and invoke the scope-manager for judgment.

        Flow:
        1. Validate the target scope exists in FleetConfig (invariant 9).
        2. Validate the target scope is active (invariant 10).
        3. Append the contribution to the immutable record.
        4. Load the current summary + recent contributions for the scope-manager.
        5. Call the scope-manager.
        6. Persist the judgment.
        7. Persist the updated summary (if accepted).
        """
        fleet: FleetConfig = request.app.state.fleet_reloader.get()

        # Step 1: scope must exist in FleetConfig (invariant 9).
        scope = fleet.get_scope(body.scope_id)
        if scope is None:
            raise HTTPException(
                status_code=404,
                detail={"error": "scope_not_found", "scope_id": body.scope_id},
            )

        # Step 2: scope must be active (invariant 10).
        if scope.status == "archived":
            raise HTTPException(
                status_code=409,
                detail={"error": "scope_not_active", "scope_id": body.scope_id},
            )

        # Adoption link: the same canonical check strata_contribute runs, before
        # acted_on's so the two-together rejection names the right rule.
        try:
            validate_adopted_from(
                record_store,
                adopted_from=body.adopted_from,
                acted_on=body.acted_on,
                scope_id=body.scope_id,
                agent_scope=body.contributor.scope_id,
            )
        except RuntimeError as exc:
            raise HTTPException(
                status_code=422,
                detail={"error": "adopted_from_invalid", "detail": str(exc)},
            ) from exc
        # ADR 0017 P1: the same canonical check strata_contribute runs, stamped
        # against this contribution's OWN scope (an HTTP caller has no bound agent
        # scope the way an MCP session does — the scope it contributes as is the
        # closest analogue to "the scope this reference is made on behalf of").
        try:
            validate_acted_on(
                fleet,
                record_store,
                acted_on=body.acted_on,
                supersedes=body.supersedes,
                agent_scope=body.contributor.scope_id,
            )
        except RuntimeError as exc:
            raise HTTPException(
                status_code=422,
                detail={"error": "acted_on_invalid", "detail": str(exc)},
            ) from exc

        # Resolve stratum from FleetConfig for scope-manager context.
        stratum = next(
            (s for s in fleet.strata if s.id == scope.stratum_id),
            None,
        )
        if stratum is None:
            # Invariant 4 (every scope's stratum_id resolves to a defined
            # stratum) is enforced at load and re-checked on every mutation,
            # so reaching here means the in-memory FleetConfig is internally
            # inconsistent rather than the request being at fault.
            raise HTTPException(
                status_code=500,
                detail={"error": "internal_inconsistency", "scope_id": body.scope_id},
            )

        # Steps 3–7 run through the shared contribute choke point under the
        # per-scope serialization lock (issue #38), so a concurrent operator
        # write to the same scope cannot leave the summary unexplainable by the
        # record.
        label_notes: list[str] = []
        subject = collapse_noting(body.subject, "subject", label_notes)
        contributor_ref = ContributorRef(
            scope_id=body.contributor.scope_id,
            skill=collapse_noting(body.contributor.skill, "skill", label_notes),
            session_id=collapse_noting(body.contributor.session_id, "session id", label_notes)
            or "",
            ts=body.contributor.ts,
        )
        try:
            outcome = run_contribution(
                scope=scope,
                stratum=stratum,
                content=body.content,
                proposed_classification=body.proposed_classification,
                subject=subject,
                supersedes=body.supersedes,
                acted_on=body.acted_on,
                adopted_from=body.adopted_from,
                contributor=contributor_ref,
                # ADR 0019 D5: the record says how this one came. The mark is for the people who
                # read the record and reaches no prompt.
                received_via=(
                    "http+token" if request.scope.get(TOKEN_VERIFIED_KEY) is True else "http"
                ),
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
                scope_manager=scope_manager,
                summary_max_words=request_settings.summary_max_words,
                window_verbatim_tail=request_settings.window_verbatim_tail,
                recency_window_size=request_settings.recency_window_size,
                batch_cap=request_settings.judgment_batch_cap,
            )
        except sqlite3.IntegrityError as exc:
            # The only FK on contributions is supersedes → contributions(id):
            # a bad supersedes reference is client input error, not a 500.
            raise HTTPException(
                status_code=422,
                detail={
                    "error": "supersedes_not_found",
                    # with several ids, the store's message names exactly the missing ones
                    "supersedes": str(exc).partition("supersedes not found: ")[2]
                    or body.supersedes,
                },
            ) from exc
        except JudgeUnavailable as exc:
            # The contribution and a judgment-attempt-failed event are already
            # in the record (issue #57); carry the contribution id so a retry
            # routes to re-judge (strata_rejudge) instead of duplicating it.
            # #235: 503, not 500 — this means the judge failed (a genuine API
            # outage, auth failure, or a second protocol slip #235's own fix
            # could not fail closed on, e.g. the batch path, which has no
            # forced-decline fallback), never a bug in this request. A plain
            # merits decline, by contrast, is a 200 with decision="decline".
            raise HTTPException(
                status_code=503,
                detail={
                    "error": "scope_manager_failure",
                    "detail": str(exc),
                    "error_class": exc.error_class,
                    "contribution_id": exc.contribution_id,
                    "retry": "strata_rejudge",
                },
            ) from exc

        return ContributeResponse(
            contribution_id=outcome.contribution_id,
            judgment=JudgmentResult(
                decision=outcome.decision,
                reasoning=outcome.reasoning,
                summary_updated=outcome.summary_updated,
            ),
            label_note=" ".join(label_notes) or None,
        )

    # -----------------------------------------------------------------------
    # GET /scopes
    # -----------------------------------------------------------------------

    @application.get("/scopes")
    def list_scopes_endpoint(
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
        session_store: SessionStateStore = Depends(get_session_store),
        request_settings: Settings = Depends(get_settings),
    ) -> dict:
        """Return active scopes and strata from the in-memory FleetConfig, each scope with its
        counts (:func:`strata.scope_reads.scopes_report`), as ``strata scopes --json`` prints them.

        ``fleet_file_warning`` (Feature A, lazy reload — ADR 0002 addendum)
        is present and non-null only when the most recent fleet.yaml reload
        attempt failed: the response still carries the last KNOWN-GOOD fleet,
        but the field names the reload failure in plain language, so an
        operator watching the Console after an edit sees "your edit didn't
        take" instead of silently stale data.
        """
        reloader: FleetReloader = request.app.state.fleet_reloader
        # get_with_warning() rather than get()-then-.warning: the two-step
        # form is not atomic under concurrent requests (another request could
        # trigger a reload in between and change .warning out from under this
        # one) — get_with_warning() returns the (fleet, warning) pair from a
        # single lock acquisition.
        fleet, warning = reloader.get_with_warning()

        return scope_reads.scopes_report(
            fleet=fleet,
            record_store=record_store,
            summary_store=summary_store,
            session_store=session_store,
            settings=request_settings,
            config_path=_memory_settings.project_config_path(),
            fleet_file_warning=warning,
        )

    # -----------------------------------------------------------------------
    # The reads behind the scope panel and the search (1.26 S6b). Each gives what its command
    # prints with --json.
    # -----------------------------------------------------------------------

    @application.get("/scopes/{scope_id}/knowledge")
    def get_scope_knowledge(
        scope_id: str,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """What the scope holds, grouped by subject, as ``strata knowledge --json`` prints it."""
        try:
            return scope_reads.knowledge(
                scope_id,
                fleet=request.app.state.fleet_reloader.get(),
                record_store=record_store,
                summary_store=summary_store,
            )
        except scope_reads.UnknownScope as exc:
            raise HTTPException(status_code=404, detail="Scope not found") from exc

    @application.get("/search")
    def get_search(
        request: Request,
        q: str = "",
        scope: str | None = None,
        limit: int = memory_search.DEFAULT_LIMIT,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """What matches ``q``, as ``strata search --json`` prints it: the newest ``limit`` results
        of each group, and each group's full count. A query that is too short or too long, or a
        limit over 500, is refused with 422."""
        try:
            return memory_search.search(
                q,
                scope_id=scope,
                limit=limit,
                fleet=request.app.state.fleet_reloader.get(),
                record_store=record_store,
                summary_store=summary_store,
            )
        except memory_search.SearchRefused as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except scope_reads.UnknownScope as exc:
            raise HTTPException(status_code=404, detail="Scope not found") from exc

    @application.get("/directives/{directive_id}/binds")
    def get_directive_binds(
        directive_id: str,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """The scopes that receive a directive, as ``strata binds --json`` prints them."""
        try:
            return scope_reads.binds(
                directive_id,
                fleet=request.app.state.fleet_reloader.get(),
                record_store=record_store,
                summary_store=summary_store,
            )
        except scope_reads.UnknownDirective as exc:
            raise HTTPException(status_code=404, detail="Directive not found") from exc

    # -----------------------------------------------------------------------
    # GET /fleet, POST /fleet/validate, PUT /fleet — Console fleet editing.
    #
    # UI-only surface (constraint G1): no engine flow calls these. The
    # on-disk file stays the source of truth (ADR 0002) — a save edits it the
    # exact way a hand edit would, byte-for-byte, and validation always runs
    # through the engine's own `FleetConfig` load path, never a parallel
    # reimplementation. See docs/plans/2026-08-26-console-fleet-edit.md.
    # -----------------------------------------------------------------------

    @application.get("/fleet")
    def get_fleet(request: Request) -> dict:
        """Return the raw fleet.yaml text plus a content etag for the save guard.

        Counts come from the currently loaded ``FleetConfig`` (reloaded here
        if the file changed — same lazy reload-on-read path as every other
        fleet-reading route), so a fleet.yaml edited out of band with content
        that fails to load shows its actual (possibly broken) text alongside
        the last KNOWN-GOOD counts, rather than either silently disagreeing.
        """
        reloader: FleetReloader = request.app.state.fleet_reloader
        fleet_path = reloader.path
        try:
            raw = fleet_path.read_bytes()
        except OSError:
            raw = b""
        fleet = reloader.get()
        return {
            "yaml": raw.decode("utf-8"),
            "etag": _fleet_etag(raw),
            "path": str(fleet_path),
            "scopes": len(fleet.scopes),
            "edges": len(fleet.edges),
        }

    @application.get("/settings")
    def get_settings_view() -> dict:
        """Every setting with its source and default, read fresh (#298)."""
        path = _memory_settings.project_config_path()
        return {"config_path": None if path is None else str(path), "settings": view_settings()}

    @application.post("/settings", dependencies=[Depends(_refuse_actor_fields)])
    def post_setting(body: SettingChange, paths: StoragePaths = Depends(get_storage_paths)) -> dict:
        """Set, unset or copy from the environment one setting in the project's config file, by
        the engine functions ``strata config`` uses. Read-only settings are refused."""
        key = normalise_key(body.key)
        # looked up before writing, so a refusal leaves the file as it was
        if all(r["key"] != key for r in view_settings()):
            raise HTTPException(status_code=400, detail=f"There is no setting {key!r}.")
        guard = (
            switch_write(lambda: closing(RecordStore(paths.db_path)))
            if key == _review_pass.SWITCH_KEY
            else nullcontext()
        )
        try:
            with guard as switch:
                if body.action == "set":
                    if body.value is None:
                        raise ConfigWriteError("set needs a value.")
                    set_setting(key, body.value)
                elif body.action == "unset":
                    unset_setting(key)
                else:
                    copy_from_environment(key)
        except ConfigWriteError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        get_settings.cache_clear()
        row = next(r for r in view_settings() if r["key"] == key)
        answer = {"setting": row, "restart": row["restart"]}
        if switch is not None and switch.unrecorded:
            _logger.warning("%s was saved with no act on record: %s", key, switch.unrecorded)
            answer["recorded"] = False
        return answer

    @application.post("/fleet/validate")
    def validate_fleet(body: FleetYamlBody, request: Request) -> dict:
        """Dry-run validate submitted fleet.yaml text. Never writes anything.

        200 on a loadable fleet; 422 ``invalid_fleet`` with a plain-language
        detail (YAML syntax errors included) when it is not — the exact same
        load path ``PUT /fleet`` re-runs before it ever touches the file.
        """
        try:
            fleet = _load_fleet_from_text(body.yaml)
        except InvalidFleetYaml as exc:
            raise HTTPException(
                status_code=422,
                detail={"error": "invalid_fleet", "detail": exc.detail},
            ) from exc
        try:
            current = request.app.state.fleet_reloader.path.read_bytes()
        except OSError:
            current = b""
        report = _added_id_report(current, body.yaml, request.app.state.fleet_reloader.get())
        if report.refusals:
            raise HTTPException(
                status_code=422,
                detail={"error": "invalid_id", "detail": " ".join(report.refusals)},
            )
        answer = {"ok": True, "scopes": len(fleet.scopes), "edges": len(fleet.edges)}
        if report.warnings:
            answer["warnings"] = list(report.warnings)
        return answer

    @application.put("/fleet")
    def save_fleet(body: FleetSaveBody, request: Request) -> dict:
        """Save fleet.yaml: validate, then under the file lock etag, backup, publish.

        Nothing is written unless the submitted text loads cleanly. The etag
        is checked again while ``fleet.yaml.lock`` is held, so a fleet change
        that landed after the caller read the file returns 409 and leaves
        that change in place. The bytes written are the submitted text, via
        :func:`replace_fleet_bytes`. Every fleet-reading route reads through
        ``app.state.fleet_reloader``, which stats fleet.yaml before serving
        (ADR 0002 addendum) — the publish is itself the hot swap.
        """
        reloader: FleetReloader = request.app.state.fleet_reloader
        fleet_path = reloader.path

        try:
            _load_fleet_from_text(body.yaml)
        except InvalidFleetYaml as exc:
            raise HTTPException(
                status_code=422,
                detail={"error": "invalid_fleet", "detail": exc.detail},
            ) from exc

        try:
            with fleet_file_lock(fleet_path):
                try:
                    current_bytes = fleet_path.read_bytes()
                except OSError:
                    current_bytes = b""
                if body.etag != _fleet_etag(current_bytes):
                    raise HTTPException(
                        status_code=409,
                        detail={
                            "error": "fleet_changed",
                            "detail": (
                                "the fleet file changed since you loaded it — "
                                "reload and reapply your edit"
                            ),
                        },
                    )
                id_report = _added_id_report(current_bytes, body.yaml, reloader.get())
                if id_report.refusals:
                    raise HTTPException(
                        status_code=422,
                        detail={"error": "invalid_id", "detail": " ".join(id_report.refusals)},
                    )
                backup_path = fleet_path.with_name(fleet_path.name + ".bak")
                backup_path.write_bytes(current_bytes)
                replace_fleet_bytes(fleet_path, body.yaml.encode("utf-8"))
        except FleetFileLockUnavailable as exc:
            raise HTTPException(
                status_code=503,
                detail={"error": exc.kind, "detail": exc.message},
            ) from exc

        fresh_fleet = reloader.get()

        saved = {
            "saved": True,
            "backup": str(backup_path),
            "scopes": len(fresh_fleet.scopes),
            "edges": len(fresh_fleet.edges),
            "note": (
                "running agent sessions keep the fleet they started with — "
                "restart them to pick this up"
            ),
        }
        if id_report.warnings:
            saved["warnings"] = list(id_report.warnings)
        return saved

    # -----------------------------------------------------------------------
    # Fleet structure changes (#247). Operator-only over HTTP: a request
    # cannot propose or approve as a scope. There is no propose route.
    # -----------------------------------------------------------------------

    def _fleet_change_body(result) -> dict:
        return {
            "status": result.status,
            "proposal_id": result.proposal_id,
            "act_id": result.act_id,
            "change_type": result.change_type,
            "proposer_position": result.proposer_position,
            "approver_position": result.approver_position,
            "owner_scope_id": result.owner_scope_id,
            "widens_proposer_reach": result.widens_proposer_reach,
            "changes_proposer_binding": result.changes_proposer_binding,
            "flags": fleet_flag_phrases(
                widens=result.widens_proposer_reach,
                binds=result.changes_proposer_binding,
            ),
            "notices": list(result.notices),
            "backup": result.backup,
        }

    async def _refuse_scoped_fleet_actor(
        request: Request,
        why: str = "Fleet apply is operator-only. A request cannot propose or approve as a scope.",
    ) -> None:
        """400 when the request tries to act as a scope. The operator is the only actor."""
        if names_an_actor(request.query_params.keys()):
            raise HTTPException(status_code=400, detail=why)
        raw = await request.body()
        if not raw.strip():
            return
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="Request body is not valid JSON.") from exc
        if isinstance(data, dict) and names_an_actor(data.keys()):
            raise HTTPException(status_code=400, detail=why)

    def _raise_fleet_change(exc: FleetChangeError) -> None:
        status = 422
        if exc.kind == "not_found":
            status = 404
        elif exc.kind == "not_pending":
            status = 409
        elif exc.kind == "not_authorized":
            status = 403
        raise HTTPException(status_code=status, detail=exc.message) from exc

    @application.get("/fleet/changes")
    def get_fleet_changes(
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Pending fleet changes. The Console is the operator, so this is the full list."""
        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        proposals = list_approvable(fleet, record_store, Actor(None))
        return {
            "changes": [
                {
                    "id": proposal.id,
                    "change_type": proposal.change_type,
                    "payload": proposal.payload,
                    "proposer_position": proposal.proposer_position,
                    "owner_scope_id": proposal.owner_scope_id,
                    "widens_proposer_reach": proposal.widens_proposer_reach,
                    "changes_proposer_binding": proposal.changes_proposer_binding,
                    "flags": fleet_flag_phrases(
                        widens=proposal.widens_proposer_reach,
                        binds=proposal.changes_proposer_binding,
                    ),
                }
                for proposal in proposals
            ]
        }

    @application.post("/fleet/changes/{change_id}/apply")
    async def apply_pending_fleet_change(
        change_id: str,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Apply a pending change as the operator. A scope identity in the request is refused."""
        await _refuse_scoped_fleet_actor(request)
        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        try:
            result = approve_fleet_change(fleet, record_store, change_id, approver=Actor(None))
        except FleetChangeError as exc:
            _raise_fleet_change(exc)
        except FleetConfigError as exc:
            raise HTTPException(status_code=422, detail=exc.message) from exc
        return _fleet_change_body(result)

    @application.post("/fleet/changes/{change_id}/reject")
    async def reject_pending_fleet_change(
        change_id: str,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Reject a pending change as the operator. A scope identity in the request is refused."""
        await _refuse_scoped_fleet_actor(request)
        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        try:
            result = reject_fleet_change(fleet, record_store, change_id, approver=Actor(None))
        except FleetChangeError as exc:
            _raise_fleet_change(exc)
        return _fleet_change_body(result)

    def _parse_fleet_body(body: FleetChangeBody) -> Any:  # noqa: ANN401
        try:
            return parse_fleet_change(body.change_type, body.payload)
        except FleetChangeError as exc:
            _raise_fleet_change(exc)

    @application.post("/fleet/apply")
    async def post_fleet_change(
        body: FleetChangeBody,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Apply a change as the operator, as the ``strata fleet`` commands do (#299)."""
        await _refuse_scoped_fleet_actor(request)
        change = _parse_fleet_body(body)
        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        try:
            # off the event loop, as is every route that waits for the fleet file lock
            result = await run_in_threadpool(apply_as_operator, fleet, record_store, change)
        except FleetChangeError as exc:
            _raise_fleet_change(exc)
        except FleetConfigError as exc:
            raise HTTPException(status_code=422, detail=exc.message) from exc
        return _fleet_change_body(result)

    @application.post("/fleet/dry-run")
    async def preview_fleet_change(body: FleetChangeBody, request: Request) -> dict:
        """What applying the change would answer, without writing anything."""
        await _refuse_scoped_fleet_actor(request)
        change = _parse_fleet_body(body)
        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        return await run_in_threadpool(preview_as_operator, fleet, change)

    @application.post("/fleet/reload")
    async def reload_fleet(request: Request) -> dict:
        """Read the fleet file again, as every read does, and say what it gave."""
        await _refuse_scoped_fleet_actor(request)
        reloader: FleetReloader = request.app.state.fleet_reloader
        fleet, warning = await run_in_threadpool(reloader.get_with_warning)
        return {
            "scopes": len(fleet.scopes),
            "edges": len(fleet.edges),
            "scope_ids": sorted(scope.id for scope in fleet.scopes),
            "warning": warning,
        }

    @application.get("/skills")
    def get_skills(request: Request) -> dict:
        """The one skill list, as ``strata fleet skills --json`` prints it (#299)."""
        return skill_list(request.app.state.fleet_reloader.get())

    @application.get("/fleet/acts")
    def get_fleet_acts(
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Applied structure acts, with the events and conflict lines already recorded.

        Read-only. Nothing here emits. The operator re-runs emission with
        ``strata fleet reemit``.
        """
        acts = structure_act_views(record_store, request.app.state.fleet_reloader.get())
        acts += skill_edit.edit_views(record_store)
        return {"acts": sorted(acts, key=lambda act: act["created_at"])}

    # -----------------------------------------------------------------------
    # GET /judge-usage — read-only (#246). Same numbers as `strata stats judge`.
    # -----------------------------------------------------------------------

    @application.get("/judge-usage")
    def get_judge_usage(
        since: str | None = None,
        scope_id: str | None = None,
        paths: StoragePaths = Depends(get_storage_paths),
    ) -> dict:
        """Judge calls, tokens, today's total, and the daily cap. Nothing here is written."""
        from strata.judge_usage import judge_usage_report  # noqa: PLC0415

        return judge_usage_report(paths.db_path, since=since, scope_id=scope_id)

    # -----------------------------------------------------------------------
    # GET /review/held: read-only (ADR 0018 D4). The held count, the age of the oldest, and each
    # held item across scopes. There is no write route for review; approve and reject are CLI only.
    # -----------------------------------------------------------------------

    # -----------------------------------------------------------------------
    # The review pass (#319). The writes are the operator's: no actor field.
    # -----------------------------------------------------------------------

    _REVIEW_OPERATOR_ONLY = "The review pass is operator-only. A request cannot act as a scope."

    @application.get("/review-pass")
    def get_review_pass(record_store: RecordStore = Depends(get_record_store)) -> dict:
        """On or off, the settings, the pass running now, the last one and the next one."""
        return review_pass_view.status(
            record_store, config_path=_memory_settings.project_config_path()
        )

    @application.get("/review-pass/passes")
    def get_review_passes(
        limit: int = Query(5, ge=1, le=100),
        before: str | None = None,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """The passes, newest first."""
        try:
            return review_pass_view.passes(
                record_store,
                limit=limit,
                before=before,
                config_path=_memory_settings.project_config_path(),
            )
        except review_pass_view.UnknownCursor as exc:
            raise HTTPException(status_code=422, detail=f"No pass {before!r}.") from exc

    @application.get("/review-pass/findings")
    def get_review_findings(
        state: Literal["all", "open", "acted", "dismissed", "suppressed"] = "all",
        kind: str = "all",
        pass_id: str | None = Query(None, alias="pass"),
        limit: int = Query(10, ge=1, le=100),
        before: str | None = None,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
        fleet: FleetConfig = Depends(get_fleet_config),
    ) -> dict:
        """The findings, newest first, with the count of each state and of each kind."""
        if kind != "all" and kind not in review_pass_view.REPORT_KINDS:
            raise HTTPException(status_code=422, detail=f"There is no kind {kind!r}.")
        texts = ItemTexts(record_store=record_store, summary_store=summary_store, fleet=fleet)
        try:
            return review_pass_view.findings_page(
                record_store,
                texts,
                state=state,
                kind=kind,
                pass_id=pass_id,
                limit=limit,
                before=before,
            )
        except review_pass_view.UnknownCursor as exc:
            raise HTTPException(status_code=422, detail=f"No finding {before!r}.") from exc

    @application.post("/review-pass/run")
    async def post_review_pass_run(
        body: ReviewPassRun,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        fleet: FleetConfig = Depends(get_fleet_config),
        settings: Settings = Depends(get_settings),
    ) -> dict:
        """With ``confirm``, start a pass as ``strata review-pass`` does, in its own process.
        Without it, only the judge calls to expect: nothing is written."""
        await _refuse_scoped_fleet_actor(request, _REVIEW_OPERATOR_ONLY)
        config_path = _memory_settings.project_config_path()
        cap = _memory_settings.read(config_path, _memory_settings.REVIEW_PASS_MAX_JUDGE_CALLS)
        total = len(fleet.scopes)
        judged = 0 if body.no_judge else min(total, cap or total)
        expected = {
            "expected_calls": judged,
            "scopes": total,
            "scopes_skipped": 0 if body.no_judge else total - judged,
            "max_judge_calls": cap,
            "no_judge": body.no_judge,
        }
        if not body.confirm:
            return {"started": False, **expected}
        if not body.no_judge:
            try:  # found out here, not by a process nobody reads, which would hold the lock
                settings.build_judge_client()
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(status_code=400, detail=f"No judge: {exc}") from exc
        pass_id = _review_pass.claim_pass(record_store, trigger="manual", config_path=config_path)
        if pass_id is None:
            raise HTTPException(status_code=409, detail="A review pass is already running.")
        try:
            _review_pass.spawn_detached(pass_id, trigger="manual", no_judge=body.no_judge)
        except Exception as exc:  # noqa: BLE001
            why = f"could not start: {type(exc).__name__}: {exc}"
            _review_pass.finish_pass(record_store, pass_id, error=why, stopped_early=True)
            raise HTTPException(status_code=500, detail=why) from exc
        return {"started": True, "pass_id": pass_id, **expected}

    @application.post("/review-pass/settings")
    async def post_review_pass_settings(
        body: ReviewPassSettings,
        request: Request,
        paths: StoragePaths = Depends(get_storage_paths),
    ) -> dict:
        """Save the review pass's settings in one write. Turning it on or off records the act;
        where the store can't record it, the settings are saved and ``recorded`` is false."""
        await _refuse_scoped_fleet_actor(request, _REVIEW_OPERATOR_ONLY)
        keys = {
            "enabled": _review_pass.SWITCH_KEY,
            "every": "[review_pass] every",
            "max_judge_calls": "[review_pass] max_judge_calls",
            "alert_review_findings": "[alerts] alert_review_findings",
        }
        values = {
            keys[name]: str(value).lower()
            for name, value in body.model_dump(exclude_none=True).items()
        }
        if not values:
            raise HTTPException(status_code=400, detail="There is nothing to save.")
        try:
            with switch_write(lambda: closing(RecordStore(paths.db_path))) as switch:
                set_settings(values)
        except ConfigWriteError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        get_settings.cache_clear()
        unrecorded = {}
        if switch.unrecorded:
            _logger.warning("review pass switch saved with no act on record: %s", switch.unrecorded)
            unrecorded = {"recorded": False}
        try:
            with closing(RecordStore(paths.db_path)) as record_store:
                status = review_pass_view.status(
                    record_store, config_path=_memory_settings.project_config_path()
                )
        except (sqlite3.Error, OSError):  # saved; there is no status to give
            return unrecorded or {"saved": True}
        return {**status, **unrecorded}

    @application.post("/review-pass/findings/{finding_id}/dismiss")
    async def post_review_finding_dismiss(
        finding_id: str,
        body: ReviewFindingDismiss,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
        fleet: FleetConfig = Depends(get_fleet_config),
    ) -> dict:
        """Dismiss an open finding with a reason: the same report Needs you shows."""
        await _refuse_scoped_fleet_actor(request, _REVIEW_OPERATOR_ONLY)
        texts = ItemTexts(record_store=record_store, summary_store=summary_store, fleet=fleet)
        found = {f["id"]: f for f in review_pass_view.findings(record_store, texts)}
        if finding_id not in found:
            raise HTTPException(status_code=404, detail=f"No finding {finding_id!r}.")
        if not body.reason.strip():
            raise HTTPException(status_code=400, detail="This needs a reason.")
        if found[finding_id]["state"] != "open" or not _review_pass.dismiss_report(
            record_store, finding_id, reason=body.reason, texts=texts
        ):
            raise HTTPException(status_code=409, detail="This finding is no longer open.")
        return {"done": True}

    @application.get("/attention")
    def get_attention(
        request: Request,
        scope: str | None = None,
        settled: bool = False,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """What needs the operator (#289), as ``strata attention --json`` prints it; with
        ``settled``, what was marked as handled, as ``--settled --json`` prints it."""
        try:
            if settled:
                return attention.settled_report(
                    record_store, request.app.state.fleet_reloader.get(), scope_id=scope
                )
            fleet, fault = request.app.state.fleet_reloader.get_with_fault()
            return attention.attention_report(
                record_store,
                summary_store,
                fleet,
                config_path=_memory_settings.project_config_path(),
                scope_id=scope,
                fleet_fault=fault,
            )
        except attention.UnknownScope as exc:
            raise HTTPException(status_code=404, detail="Scope not found") from exc

    @application.post("/attention/{item_id}/settle", dependencies=[Depends(_refuse_actor_fields)])
    def settle_attention(
        item_id: str,
        body: SettleAttentionRequest,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """Mark an entry as handled, as ``strata operator attention settle`` does."""
        fleet, fault = request.app.state.fleet_reloader.get_with_fault()
        try:
            return attention.settle(
                item_id,
                reason=body.reason,
                record_store=record_store,
                summary_store=summary_store,
                fleet=fleet,
                config_path=_memory_settings.project_config_path(),
                fleet_fault=fault,
            )
        except attention.NothingToSettle as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except attention.HasItsOwnCommand as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @application.get("/removals")
    def get_removals(
        scope: str | None = None,
        since: str | None = None,
        until: str | None = None,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """What left memory (#281), as ``strata removals --json`` prints it."""
        try:
            rows = history.removals(
                record_store,
                scope,
                since,
                until,
                config_path=_memory_settings.project_config_path(),
            )
            return {"removals": rows}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"Not a date: {exc}") from exc

    @application.get("/left-memory")
    def get_left_memory(
        request: Request,
        scope: str | None = None,
        since: str | None = None,
        until: str | None = None,
        states: str | None = None,
        limit: int = left_memory.DEFAULT_LIMIT,
        before: str | None = None,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """What left memory or never got in (#291), as ``strata left-memory --json`` prints it: a
        page of ``limit`` rows, and the full count of each state. A date, a state or a limit that
        can't be is refused with 422."""
        try:
            return left_memory.left_memory(
                fleet=request.app.state.fleet_reloader.get(),
                record_store=record_store,
                summary_store=summary_store,
                scope_id=scope,
                since=since,
                until=until,
                states=states,
                limit=limit,
                before=before,
                config_path=_memory_settings.project_config_path(),
            )
        except memory_search.SearchRefused as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except scope_reads.UnknownScope as exc:
            raise HTTPException(status_code=404, detail="Scope not found") from exc

    @application.get("/history/{item_id}")
    def get_history(
        item_id: str,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """One item's history (#291), as ``strata history <id> --json`` prints it."""
        try:
            return history.history_of(
                item_id, record_store=record_store, summary_store=summary_store
            )
        except history.UnknownItem as exc:
            raise HTTPException(status_code=404, detail=f"No item {item_id!r}") from exc

    @application.get("/scope-starts")
    def get_scope_starts(
        request: Request, record_store: RecordStore = Depends(get_record_store)
    ) -> dict:
        """When each scope started, as ``strata scope-starts --json`` prints it."""
        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        return {"scopes": history.scope_starts(record_store, fleet)}

    @application.post("/attention/act")
    async def post_attention_action(
        body: AttentionAction,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
        settings: Settings = Depends(get_settings),
    ) -> dict:
        """Run one action of the Needs-you list, as the operator (#290). 409 when the list no
        longer offers it, and then nothing is written."""
        await _refuse_scoped_fleet_actor(request)
        fleet, fault = request.app.state.fleet_reloader.get_with_fault()

        def run() -> bool:
            config_path = _memory_settings.project_config_path()

            def judge() -> ScopeManager:
                return ScopeManager(
                    client=settings.build_judge_client(),
                    model=settings.manager_model,
                    judge_provider=settings.judge_provider,
                    config_path=config_path,
                )

            context = attention_actions.Context(
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
                config_path=config_path,
                summary_max_words=settings.summary_max_words,
                judge=judge,
                window_verbatim_tail=settings.window_verbatim_tail,
                recency_window_size=settings.recency_window_size,
                fleet_fault=fault,
            )
            items = attention.attention_items(
                record_store, summary_store, fleet, config_path=config_path, fleet_fault=fault
            )
            try:
                return attention_actions.perform(
                    items,
                    body.fingerprint,
                    body.action,
                    reason=body.reason,
                    days=body.days,
                    context=context,
                )
            except attention_actions.ActionNotOffered as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except attention_actions.ActionRefused as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        # off the event loop: an action may call the judge, which takes seconds
        recorded = await run_in_threadpool(run)
        return {"done": True} if recorded else {"done": True, "recorded": False}

    def _skill_refused(exc: skill_edit.SkillRefused) -> HTTPException:
        status = {"not_found": 404, "stale": 409}.get(exc.kind, 422)
        return HTTPException(status_code=status, detail=str(exc))

    @application.get("/skills/{name}")
    def get_skill(name: str, request: Request) -> dict:
        """One skill's text, as ``strata skills show`` reads it (#300)."""
        try:
            return skill_edit.read_skill(request.app.state.fleet_reloader.get(), name)
        except skill_edit.SkillRefused as exc:
            raise _skill_refused(exc) from exc

    @application.post("/skills/diff")
    async def post_skill_preview(
        body: SkillText,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """What saving would write and who gets it. Writes nothing."""
        await _refuse_scoped_fleet_actor(request)
        fleet = request.app.state.fleet_reloader.get()
        try:
            return await run_in_threadpool(
                skill_edit.preview,
                fleet,
                record_store,
                body.name,
                is_new=body.is_new,
                text=body.text,
                description=body.description,
                body=body.body,
            )
        except skill_edit.SkillRefused as exc:
            raise _skill_refused(exc) from exc

    @application.post("/skills/save")
    async def post_skill_save(
        body: SkillSave,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Save a skill's text as the operator: backed up first, then recorded."""
        await _refuse_scoped_fleet_actor(request)
        fleet = request.app.state.fleet_reloader.get()
        try:
            return await run_in_threadpool(
                skill_edit.save,
                fleet,
                record_store,
                body.name,
                reason=body.reason,
                base_hash=body.base_hash,
                is_new=body.is_new,
                text=body.text,
                description=body.description,
                body=body.body,
            )
        except skill_edit.SkillRefused as exc:
            raise _skill_refused(exc) from exc

    @application.get("/health")
    def get_health(
        request: Request,
        since: str | None = None,
        until: str | None = None,
        scope: str | None = None,
        record_store: RecordStore = Depends(get_record_store),
        session_store: SessionStateStore = Depends(get_session_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """What the engine recorded per day, as ``strata health --json`` prints it (#292), and
        each scope's freshness ``state`` by the rule ``/staleness`` uses."""
        first, last = health_series.default_range(since, until)
        try:
            series = health_series.health_series(
                since=first,
                until=last,
                scope_id=scope,
                fleet=request.app.state.fleet_reloader.get(),
                record_store=record_store,
                session_store=session_store,
            )
        except health_series.HealthRefused as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return health_series.with_states(series, summary_store)

    @application.get("/held/{item_id}")
    def get_review_held_item(
        item_id: str,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """A held condensation as ``strata operator review show`` gives it, with the context
        it would replace."""
        from strata.review import show_held  # noqa: PLC0415

        try:
            shown = show_held(item_id, record_store=record_store)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=exc.args[0]) from exc
        current = summary_store.read(shown["scope_id"])
        notes = [(i, record_store.get_contribution(i)) for i in shown["dropped_note_ids"]]
        return {
            **shown,
            "current_context": "" if current is None else current.context,
            "dropped_notes": [{"id": i, "text": "" if n is None else n.content} for i, n in notes],
        }

    @application.get("/review/held")
    def get_review_held(
        scope_id: str | None = None,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Every item a review scope is holding for the operator. Nothing here is written."""
        from strata.review import list_held  # noqa: PLC0415

        listing = list_held(record_store=record_store, scope_id=scope_id)
        return {
            "count": listing.count,
            "oldest_age_seconds": listing.oldest_age_seconds,
            "items": [
                {
                    "id": item.id,
                    "kind": item.kind,
                    "scope_id": item.scope_id,
                    "held_at": item.held_at,
                    "content": item.summary,
                    "label": "held for the operator",
                    "requester": item.requester,
                    **({"weaker_than": item.weaker_than} if item.weaker_than else {}),
                    **({"meaning_check": item.meaning} if item.meaning else {}),
                }
                for item in listing.items
            ],
        }

    # -----------------------------------------------------------------------
    # Forgetting peripherals (v1.20). Read-only except the operator dismiss.
    # POST /contribute is unchanged: no ends or fulfils on that body.
    # -----------------------------------------------------------------------

    @application.get("/scopes/{scope_id}/retirement-candidates")
    def get_scope_retirement_candidates(
        scope_id: str,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """Open scope candidates. Operator items are left out. No dismiss here."""
        from strata.forgetting import in_force  # noqa: PLC0415
        from strata.forgetting_surface import present_candidate  # noqa: PLC0415

        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        if fleet.get_scope(scope_id) is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")
        rows = record_store.list_retirement_candidates(scope_id=scope_id, states=("open",))
        rows = [row for row in rows if not row.directive_id.startswith("op_")]
        visible = [present_candidate(row) for row in in_force(rows, summary_store)]
        return {"candidates": visible}

    @application.get("/scopes/{scope_id}/review-reports")
    def get_scope_review_reports(
        scope_id: str,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """The open review-pass reports about a scope's own items. Its agents handle them."""
        from strata.review_pass import open_review_reports  # noqa: PLC0415

        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        if fleet.get_scope(scope_id) is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")
        texts = ItemTexts(record_store=record_store, summary_store=summary_store, fleet=fleet)
        return {"reports": open_review_reports(record_store, scope_id, texts)}

    @application.get("/operator/retirement-candidates")
    def get_operator_retirement_candidates(
        request: Request,
        scope_id: str | None = None,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Open candidates on operator items. The operator dismisses these."""
        from strata.forgetting import operator_candidates  # noqa: PLC0415
        from strata.forgetting_surface import present_candidate  # noqa: PLC0415

        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        if scope_id is not None and fleet.get_scope(scope_id) is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")
        rows = operator_candidates(record_store, scope_id=scope_id)
        return {"candidates": [present_candidate(row) for row in rows]}

    @application.get("/operator/restorable")
    def get_restorable(
        request: Request,
        scope_id: str | None = None,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """Which retired or removed directives the engine would bring back now, and why not."""
        from strata.forgetting import restorables  # noqa: PLC0415

        return {
            "directives": restorables(
                scope_id,
                fleet=request.app.state.fleet_reloader.get(),
                record_store=record_store,
                summary_store=summary_store,
                # with the meaning check the operator can always go on after a warning
                wording=not meaning_check.enabled(),
            )
        }

    @application.post("/operator/scopes/{scope_id}/directives/{directive_id}/restore")
    def restore_retired_directive(
        scope_id: str,
        directive_id: str,
        body: RestoreDirectiveRequest,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
        judge: Any = Depends(get_restore_judge),
    ) -> Any:
        """Operator restore, in person: the Console's door of ``strata operator restore``.
        :func:`strata.forgetting.restore_locked` takes the scope lock and checks everything."""
        from strata.forgetting import (  # noqa: PLC0415
            RestoreNeedsConfirmation,
            RestoreRefused,
        )
        from strata.operator import operator_restore_directive  # noqa: PLC0415

        _reject_operator_stratum_id(directive_id)
        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        if fleet.get_scope(scope_id) is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")
        try:
            restored = operator_restore_directive(
                scope_id,
                directive_id,
                body.reason or "",
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
                judge=judge,
                despite_conflict=body.despite_conflict,
            )
        except RestoreNeedsConfirmation as exc:
            return JSONResponse(
                status_code=409,
                content={
                    "detail": str(exc),
                    "needs_confirmation": True,
                    "meaning_check": exc.check,
                },
            )
        except RestoreRefused as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "scope_id": scope_id,
            "directive_id": directive_id,
            **({"meaning_check": restored.label} if restored.label else {}),
        }

    @application.post("/operator/retirement-candidates/{candidate_id}/dismiss")
    def post_dismiss_operator_candidate(
        candidate_id: str,
        body: DismissCandidateRequest,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Snooze one operator-item candidate. Days outside 1..365 never reach the engine."""
        from strata.forgetting import dismiss_operator_candidate  # noqa: PLC0415
        from strata.forgetting_surface import reject_dismiss_days  # noqa: PLC0415

        try:
            days = reject_dismiss_days(body.days)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            dismiss_operator_candidate(
                candidate_id,
                reason=body.reason,
                days=days,
                record_store=record_store,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"candidate_id": candidate_id, "dismissed": True}

    @application.get("/forgetting-metrics")
    def get_forgetting_metrics(
        request: Request,
        scope_id: str | None = None,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Scope forgetting counts. The body says operator items are not counted."""
        from strata.forgetting_surface import forgetting_metrics  # noqa: PLC0415

        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        if scope_id is not None and fleet.get_scope(scope_id) is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")
        scope_ids = [scope.id for scope in fleet.active_scopes()]
        return forgetting_metrics(record_store, scope_ids=scope_ids, scope_id=scope_id)

    # -----------------------------------------------------------------------
    # GET /staleness
    # -----------------------------------------------------------------------

    @application.get("/staleness")
    def get_staleness(
        request: Request,
        window_days: int = Query(default=30, ge=1),
        scope_id: str | None = None,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
        session_store: SessionStateStore = Depends(get_session_store),
    ) -> dict:
        """Return the fleet-wide staleness view (P2 proof surface).

        UI-only. No engine flow reads this; the metric itself lives in
        ``session_state.compute_fleet_staleness`` and is unchanged by this
        route.

        Returns 404 if ``scope_id`` is given but is not an active scope.
        """
        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        active = fleet.active_scopes()

        if scope_id is not None:
            active = [s for s in active if s.id == scope_id]
            if not active:
                raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")

        scope_ids = [s.id for s in active]
        staleness = compute_fleet_staleness(
            scope_ids,
            record_store=record_store,
            session_store=session_store,
            window_days=window_days,
        )
        by_id = {s.id: s for s in active}

        rows = []
        for metric in staleness:
            scope = by_id[metric.scope_id]
            summary = summary_store.read(metric.scope_id)
            summary_version = summary.version if summary is not None else 0
            summary_updated_at = summary.updated_at if summary is not None else None

            state = freshness_state(summary_version, metric.reads_since_last_contribution)

            rows.append(
                {
                    "scope_id": metric.scope_id,
                    "name": scope.name,
                    "stratum_id": scope.stratum_id,
                    "reads_since_last_contribution": metric.reads_since_last_contribution,
                    "last_accepted_contribution_at": metric.last_accepted_contribution_at,
                    "summary_version": summary_version,
                    "summary_updated_at": summary_updated_at,
                    "state": state,
                }
            )

        rows.sort(key=lambda r: (-r["reads_since_last_contribution"], r["scope_id"]))

        window_start = datetime.now(tz=UTC) - timedelta(days=window_days)
        contributions = 0
        closeouts = 0
        silent_readers = 0
        for state_row in session_store.all_states():
            updated_at = _parse_iso(state_row.updated_at)
            if updated_at is None or updated_at < window_start:
                continue
            if state_row.contributions > 0:
                contributions += 1
            elif state_row.declines > 0:
                closeouts += 1
            elif state_row.reads > 0:
                silent_readers += 1

        return {
            "window_days": window_days,
            "generated_at": datetime.now(tz=UTC).isoformat(),
            "scopes": rows,
            "session_outcomes": {
                "contributions": contributions,
                "closeouts": closeouts,
                "silent_readers": silent_readers,
            },
        }

    # -----------------------------------------------------------------------
    # GET /scopes/{scope_id}/summary
    # -----------------------------------------------------------------------

    @application.get("/scopes/{scope_id}/summary")
    def get_scope_summary(
        scope_id: str,
        request: Request,
        summary_store: SummaryStore = Depends(get_summary_store),
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Return the scope summary.

        Returns 200 with an empty summary if the scope exists but has no summary
        yet.  Returns 404 if the scope is not in the FleetConfig.

        Carries a ``retirements`` key — the scope's own retirement events
        (ADR 0008 D4), newest first and capped at
        ``_SUMMARY_RETIREMENTS_LIMIT``, so the Console can show "retired
        here" without a second round trip. Retirements are events, not
        contributions, so they never appear in ``GET .../record``.
        """
        from dataclasses import asdict

        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        scope = fleet.get_scope(scope_id)
        if scope is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")

        all_retirements = list(reversed(record_store.list_retirements(scope_id=scope_id)))
        retirements = [asdict(r) for r in all_retirements[:_SUMMARY_RETIREMENTS_LIMIT]]

        existing = summary_store.read(scope_id)
        if existing is not None:
            return {**existing.model_dump(), "retirements": retirements}

        # Scope exists but has no summary yet — return a synthesized empty
        # summary. version=0 + exists=False mark it as synthesized so it's
        # never mistaken for a real first write (version=1, exists=True) —
        # see ScopeSummary's docstring (issue #59).
        empty = ScopeSummary(
            scope_id=scope_id,
            directives=[],
            context="",
            updated_at=datetime.now(tz=UTC).isoformat(),
            version=0,
            exists=False,
        )
        return {**empty.model_dump(), "retirements": retirements}

    # -----------------------------------------------------------------------
    # GET /scopes/{scope_id}/perspective
    # -----------------------------------------------------------------------

    @application.get("/scopes/{scope_id}/perspective")
    def get_scope_perspective(
        scope_id: str,
        request: Request,
        summary_store: SummaryStore = Depends(get_summary_store),
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Return the composed perspective *scope_id* would receive, with token weights.

        :func:`~strata.perspective_view.composed_for_viewer` wires the operator and publication
        readers exactly as the MCP server does (``strata/mcp/server.py``) — an operator
        inspecting "what does this agent actually see" must see operator
        layers and peer publications, never the legacy whole-face shape. The
        session nudge (``_attach_nudge``) is deliberately not applied: the
        nudge is a session-facing artefact and the Console is not a session.

        Each layer gets a ``token_estimate`` (see
        :func:`~strata.perspective_view.estimate_tokens`) computed over its serialised payload —
        the structured text that actually reaches the agent, not just its free-text fields — and
        the response carries a ``token_estimate_total`` plus a ``token_estimate_method`` note that
        this is an estimate, not a tokenizer count.

        ``sizes`` (#136) has the words, bytes and tokens of each part an agent reads, with their
        total: the same numbers the MCP read carries and ``strata perspective --sizes`` prints.
        It measures the memory alone, so its total is not ``token_estimate_total``, which also
        counts the rest of the scope's own summary (dates, version) and leaves the notices out.

        Returns 404 if the scope is not in the FleetConfig.
        """
        try:
            composed = perspective_view.composed_for_viewer(
                scope_id,
                fleet=request.app.state.fleet_reloader.get(),
                record_store=record_store,
                summary_store=summary_store,
                compose=compose_perspective,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        composed["sizes"] = perspective_view.sizes(composed)
        total = 0
        for layer in composed["layers"]:
            # An ancestor layer's "directives" (ADR 0013 D1) can legitimately
            # be an empty list — checked by key, not truthiness, so an empty
            # ancestor layer still estimates against "[]" rather than "null".
            for key in ("summary", "publication", "operator_memory", "directives"):
                if key in layer:
                    payload = layer[key]
                    break
            else:
                payload = None
            estimate = perspective_view.estimate_tokens(json.dumps(payload, sort_keys=True))
            layer["token_estimate"] = estimate
            total += estimate

        composed["token_estimate_total"] = total
        composed["token_estimate_method"] = perspective_view.METHOD
        # after the sizes and estimates, which measure what an agent reads
        label_for_operator(composed, scope_id, record_store.list_change_events(scope_id=scope_id))
        # A conflicting own directive's ``annotation`` is written by the core
        # onto the self layer (perspective.py). This route does not compute one.
        # Slice 3: the same pending block the MCP read returns, first, and the flagged marks. The
        # Console is a viewer, not a session: it records nothing as shown and escalates nothing.
        _pending.apply_flagged(composed, _pending.flagged_marks(record_store, scope_id))
        block = _pending.build_pending(
            record_store,
            scope_id,
            session_id=None,
            config_path=_memory_settings.project_config_path(),
            directive_content=_pending.self_directive_content(composed),
            record_shown=False,
        )
        return _pending.with_pending_first(composed, block)

    # -----------------------------------------------------------------------
    # GET /scopes/{scope_id}/operator-evidence
    # POST /operator-evidence/{evidence_id}/seen
    # -----------------------------------------------------------------------

    @application.get("/scopes/{scope_id}/operator-evidence")
    def get_scope_operator_evidence(
        scope_id: str,
        request: Request,
        all: bool = False,  # noqa: A002 — mirrors the CLI's own --all flag
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """Return operator_evidence rows for the operator directives attached AT
        *scope_id* (ADR 0017 P5) — the Console surface for the same read
        ``strata operator evidence`` gives the CLI. Unseen only by default;
        ``?all=true`` includes already-seen rows too.

        Grouped by ``operator_item_id`` client-side (the same "shown WITH the
        directive it concerns" discipline as the CLI): this route returns a
        flat ``evidence`` list, each row carrying its own ``operator_item_id``,
        rather than pre-grouping server-side — the Console already has each
        directive's own id from the perspective it just composed.

        Same entitlement as the operator/perspective view: 404 only if the
        scope itself is unknown, exactly like ``GET .../perspective``.
        """
        from dataclasses import asdict

        from strata.operator import read_operator_layer

        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        scope = fleet.get_scope(scope_id)
        if scope is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")

        item_ids = {
            item.id
            for item in read_operator_layer(
                scope_id, summaries_dir=str(summary_store.summaries_dir)
            )
        }
        rows = record_store.list_operator_evidence(unseen_only=not all)
        return {"evidence": [asdict(e) for e in rows if e.operator_item_id in item_ids]}

    @application.post("/operator-evidence/{evidence_id}/seen")
    def mark_operator_evidence_seen_route(
        evidence_id: str,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Mark one operator_evidence row seen — the Console surface for
        ``strata operator evidence seen`` (ADR 0017 P5): an explicit act, called
        ONLY from a "mark seen" button, never from opening or reading a row.
        """
        if not any(e.id == evidence_id for e in record_store.list_operator_evidence()):
            raise HTTPException(status_code=404, detail=f"Evidence not found: {evidence_id!r}")
        record_store.mark_operator_evidence_seen(
            evidence_id, seen_at=datetime.now(tz=UTC).isoformat()
        )
        return {"evidence_id": evidence_id, "seen": True}

    # -----------------------------------------------------------------------
    # GET /scopes/{scope_id}/record
    # -----------------------------------------------------------------------

    @application.get("/scopes/{scope_id}/record")
    def get_scope_record(
        scope_id: str,
        request: Request,
        limit: int | None = None,
        before_id: str | None = None,
        admitted_not_in_summary: bool = False,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
        settings: Settings = Depends(get_settings),
    ) -> dict:
        """Return one page of a scope's contribution record (forensic view).

        Bounded by default (issue #130): an unadorned call returns the newest
        page, not the whole record, which only ever grows. Walk back with
        ``before_id`` — the previous response's ``page.next_before_id`` —
        until that is null. ``limit`` defaults to
        ``settings.record_page_size``. Judgments, attempts, and states are
        restricted to the page's own contributions.

        ``admitted_not_in_summary`` (1.25 A1, the MCP ``strata_read_scope_record``
        filter): when true, page only the admitted contributions that are no
        longer in the scope's current summary, with the same keys and cursor;
        ``page.total`` then counts them. Default false: the whole record.

        Returns 404 if the scope is not in the FleetConfig, and 422 if the
        paging arguments are out of range (including a ``before_id`` that is
        not a contribution in this scope).
        """
        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        scope = fleet.get_scope(scope_id)
        if scope is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")

        only_ids = (
            admitted_not_in_summary_ids(
                scope_id, record_store=record_store, summary_store=summary_store
            )
            if admitted_not_in_summary
            else None
        )
        try:
            page = record_store.page_record(
                scope_id=scope_id,
                limit=limit if limit is not None else settings.record_page_size,
                before_id=before_id,
                only_ids=only_ids,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"error": "invalid_page", "detail": str(exc)},
            ) from exc

        from dataclasses import asdict

        return {
            "contributions": [asdict(c) for c in page.contributions],
            "judgments": [asdict(j) for j in page.judgments],
            # Failed-judgment events (issue #57): let the forensic view mark a
            # pending contribution as "(pending — N failed attempts)".
            "judgment_attempts": [asdict(a) for a in page.judgment_attempts],
            # The derived per-contribution state (issue #118) so a client renders
            # "attempted, judge errored" without re-deriving the three-way join.
            "contribution_states": [asdict(s) for s in page.contribution_states],
            # ADR 0017 P6 part 1, issue #202: every condensation-drop row for this
            # scope (small, rare — "constitutional, not operational" like operator
            # memory — never paginated the way contributions are), so a client can
            # mark any contribution on this page found no longer verbatim in the
            # summary at a later version — a live judge commonly REWORDS a
            # still-standing claim rather than deleting it, and a verbatim-substring
            # test cannot tell the two apart, so the client-facing wording must
            # always be "condensed away or reworded", never "condensed away" alone.
            "condensation_drops": [
                asdict(d) for d in record_store.list_condensation_drops(scope_id=scope_id)
            ],
            # next_before_id is None once the record is exhausted — the signal a
            # client pages until, rather than guessing from a short page.
            "page": {
                "limit": page.limit,
                "total": page.total,
                "next_before_id": page.next_before_id,
            },
        }

    # -----------------------------------------------------------------------
    # GET /scopes/{scope_id}/declines
    # -----------------------------------------------------------------------

    @application.get("/scopes/{scope_id}/declines")
    def get_scope_declines(
        scope_id: str,
        request: Request,
        limit: int | None = None,
        before_id: str | None = None,
        record_store: RecordStore = Depends(get_record_store),
        session_store: SessionStateStore = Depends(get_session_store),
        settings: Settings = Depends(get_settings),
    ) -> dict:
        """Return one page of a scope's declined contributions, with the judge's reasons.

        UI-only proof surface (constraint G1): nothing in the contribute/judge
        engine flow reads this. Bounded and cursor-paged exactly like
        ``GET /scopes/{scope_id}/record`` — see :meth:`RecordStore.page_declines`.

        Also reports ``mechanical_declines``: the count of sessions that read
        this scope inside the staleness window and ended having recorded
        nothing — an honest closeout signal, not a count of declines *of this
        scope*, and never rendered as record entries (see D2).

        Returns 404 if the scope is not in the FleetConfig, and 422 if the
        paging arguments are out of range (including a ``before_id`` that is
        not a declined contribution in this scope).
        """
        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        scope = fleet.get_scope(scope_id)
        if scope is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")

        try:
            page = record_store.page_declines(
                scope_id=scope_id,
                limit=limit if limit is not None else settings.record_page_size,
                before_id=before_id,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"error": "invalid_page", "detail": str(exc)},
            ) from exc

        window_start = datetime.now(tz=UTC) - timedelta(days=DEFAULT_STALENESS_WINDOW_DAYS)
        mechanical = 0
        for state in session_store.all_states():
            if state.declines <= 0:
                continue
            if state.contributions > 0:
                continue
            receipt = state.reads_by_scope.get(scope_id)
            if receipt is None:
                continue
            read_at = _parse_iso(receipt.last_read_at)
            if read_at is not None and read_at >= window_start:
                mechanical += 1

        return {
            "scope_id": scope_id,
            "declines": [
                {
                    "contribution_id": entry.contribution.id,
                    "content": entry.contribution.content,
                    "subject": entry.contribution.subject,
                    "proposed_classification": entry.contribution.proposed_classification,
                    "contributor": {
                        "scope_id": entry.contribution.contributor.scope_id,
                        "skill": entry.contribution.contributor.skill,
                        "session_id": entry.contribution.contributor.session_id,
                        "ts": entry.contribution.contributor.ts,
                    },
                    "created_at": entry.contribution.created_at,
                    "received_via": entry.contribution.received_via,
                    "reason": entry.judgment.notes,
                    "judged_by": entry.judgment.judged_by,
                    "judged_at": entry.judgment.created_at,
                }
                for entry in page.declines
            ],
            "mechanical_declines": {
                "sessions_that_read_and_recorded_nothing": mechanical,
                "window_days": DEFAULT_STALENESS_WINDOW_DAYS,
            },
            "page": {
                "limit": page.limit,
                "total": page.total,
                "next_before_id": page.next_before_id,
            },
        }

    # -----------------------------------------------------------------------
    # GET /scopes/{scope_id}/record/{contribution_id}
    # -----------------------------------------------------------------------

    @application.get("/scopes/{scope_id}/record/{contribution_id}")
    def get_record_entry(
        scope_id: str,
        contribution_id: str,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """Return one contribution with its state, verdict, and judgment attempts.

        The by-id read of the record (issue #130) — "did this contribution get
        judged, and what did the scope-manager say?" answered without pulling
        the scope's record. ``judgment`` is null unless the state is
        ``judged``: only a verdict carries the judge's notes.

        For an ADMITTED contribution only (``state.accepted``), the four 1.25 A1
        keys the MCP ``strata_read_contribution`` adds, from
        :func:`strata.note_status.note_status`: ``admitted_at``, ``in_summary``,
        ``dropped_at``, ``dropped_by``. Any other contribution gets none of them.

        Returns 404 if the scope is not in the FleetConfig, or if the
        contribution is unknown or belongs to another scope.
        """
        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        scope = fleet.get_scope(scope_id)
        if scope is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")

        entry = record_store.get_record_entry(contribution_id)
        # A contribution in another scope's record is "not found" here, never
        # served: the record is owned per-scope, so reading it through the
        # wrong scope's path must not reach across.
        if entry is None or entry.contribution.scope_id != scope_id:
            raise HTTPException(
                status_code=404,
                detail=f"Contribution not found: {contribution_id!r}",
            )

        from dataclasses import asdict

        payload = {
            "contribution": asdict(entry.contribution),
            "state": asdict(entry.state),
            "judgment": asdict(entry.judgment) if entry.judgment is not None else None,
            "judgment_attempts": [asdict(a) for a in entry.judgment_attempts],
        }
        # 1.25 A1: an admitted note says whether the current summary still rests on it.
        status = note_status(
            contribution_id,
            scope_id,
            entry.state,
            entry.judgment,
            record_store=record_store,
            summary_store=summary_store,
            seed=False,  # the Console only reads
        )
        if status is not None:
            payload.update(status)
        return payload

    # -----------------------------------------------------------------------
    # GET /scopes/{scope_id}/publication
    #
    # UI-only proof surface (constraint G1): what a scope publishes right
    # now. Delegates straight to `read_publication` — no reimplementation of
    # publication reading; the Console never writes here (read-only).
    # -----------------------------------------------------------------------

    @application.get("/scopes/{scope_id}/publication")
    def get_scope_publication(
        scope_id: str,
        request: Request,
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """Return a scope's current publication — its curated outward face.

        Items are returned verbatim, exactly as the publication artifact
        holds them (ADR 0007 D1: machine-written, never LLM-rewritten). A
        relayed item (ADR 0013 D4 — republication) carries its origin scope
        and the immediate relay it travelled, so a reader can render
        "according to X, via Y"; a non-relayed item carries `null` for all
        three provenance fields, never an invented value.

        Returns 404 if the scope is not in the FleetConfig. A scope that has
        published nothing yet gets 200 with an empty ``items`` list — the
        honestly empty face, not an error.
        """
        from dataclasses import asdict

        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        scope = fleet.get_scope(scope_id)
        if scope is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")

        items = read_publication(scope_id, summaries_dir=str(summary_store.summaries_dir))
        return {"scope_id": scope_id, "items": [asdict(i) for i in items]}

    # -----------------------------------------------------------------------
    # GET /scopes/{scope_id}/publication/record
    #
    # UI-only proof surface (constraint G1): the scope's publish/withdraw
    # act history. Delegates straight to RecordStore's publication-act
    # readers — the same derivation `list_publication_act_states` already
    # gives every other host, never re-derived here. Unbounded (unlike
    # GET .../record): RecordStore has no paged reader for publication acts
    # yet, and this surface must not invent a page size at the call site
    # (no numeric literal owns that decision) — a publication act history is
    # expected to stay small relative to a scope's full contribution record,
    # since publishing is a deliberate curation act, not every accepted
    # write.
    # -----------------------------------------------------------------------

    @application.get("/scopes/{scope_id}/publication/record")
    def get_scope_publication_record(
        scope_id: str,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Return a scope's publish/withdraw act history, oldest first.

        Four parallel lists — ``acts``, ``judgments``, ``judgment_attempts``,
        ``act_states`` — mirroring ``GET .../record``'s shape, so a client
        joins them the same way. ``act_states`` is the honest discriminator
        (``judged`` / ``mechanical`` / ``judge_failed`` / ``pending``,
        ADR 0013 D4b): a mechanically-cascaded withdrawal carries a
        ``trigger`` and no judgment row by design, and must never be
        confused with an act that is merely still awaiting one.

        Returns 404 if the scope is not in the FleetConfig.
        """
        from dataclasses import asdict

        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        scope = fleet.get_scope(scope_id)
        if scope is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")

        return {
            "scope_id": scope_id,
            "acts": [asdict(a) for a in record_store.list_publication_acts(scope_id=scope_id)],
            "judgments": [
                asdict(j) for j in record_store.list_publication_judgments(scope_id=scope_id)
            ],
            "judgment_attempts": [
                asdict(a)
                for a in record_store.list_publication_judgment_attempts(scope_id=scope_id)
            ],
            "act_states": [
                asdict(s) for s in record_store.list_publication_act_states(scope_id=scope_id)
            ],
        }

    # -----------------------------------------------------------------------
    # POST /scopes/{scope_id}/directives/{directive_id}/supersede
    # POST /scopes/{scope_id}/directives/{directive_id}/retire
    #
    # One-click operator correction, in person (ADR 0008 D4) — the Console
    # surface for `strata operator supersede` / `strata operator retire`.
    # Both routes handle c_ native-directive ids only; op_ operator-stratum
    # ids stay a command-line-only capacity (ADR 0008 D1, this task's D5).
    # -----------------------------------------------------------------------

    def _reject_operator_stratum_id(directive_id: str) -> None:
        if not directive_id.startswith("c_"):
            raise HTTPException(
                status_code=422,
                detail=(
                    "This action corrects a scope's own directive, whose ids start "
                    "with 'c_' — this one does not. Operator-stratum items (ids "
                    "starting with 'op_') are one example: those are managed from "
                    "the command line."
                ),
            )

    @application.post("/scopes/{scope_id}/directives/{directive_id}/supersede")
    def supersede_directive(
        scope_id: str,
        directive_id: str,
        body: SupersedeDirectiveRequest,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """Operator correction, in person (ADR 0008 D4) — Console surface for
        ``strata operator supersede``.

        Delegates straight to :func:`strata.operator.operator_supersede`, which takes
        :func:`strata.locks.scope_lock` itself — the SAME cross-process per-scope lock
        (ADR 0012) the CLI and the contribute path take. This route deliberately takes
        NO lock of its own. UI-only surface (constraint G1): no engine flow calls it.
        """
        from strata.operator import keep_replace_reason, operator_supersede

        _reject_operator_stratum_id(directive_id)
        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        try:
            new_directive = operator_supersede(
                scope_id,
                directive_id,
                body.content,
                body.subject,
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc.args[0])) from exc
        result = {
            "scope_id": scope_id,
            "superseded_directive_id": directive_id,
            "directive": new_directive.model_dump(),
        }
        if not keep_replace_reason(
            record_store, scope_id, directive_id, new_directive.id, body.reason
        ):
            result["reason_kept"] = False
        if body.subject is not None and collapse(body.subject) != body.subject:
            result["label_note"] = note_for("subject")
        return result

    @application.post("/scopes/{scope_id}/directives/{directive_id}/retire")
    def retire_directive(
        scope_id: str,
        directive_id: str,
        body: RetireDirectiveRequest,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """Operator retirement, in person (ADR 0008 D4) — Console surface for
        ``strata operator retire``.

        Delegates straight to :func:`strata.operator.operator_retire`, which takes
        :func:`strata.locks.scope_lock` itself — the SAME cross-process per-scope lock
        (ADR 0012) the CLI and the contribute path take. This route deliberately takes
        NO lock of its own. UI-only surface (constraint G1): no engine flow calls it.
        """
        from dataclasses import asdict

        from strata.operator import operator_retire

        _reject_operator_stratum_id(directive_id)
        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        try:
            retirement = operator_retire(
                scope_id,
                directive_id,
                body.reason,
                fleet=fleet,
                record_store=record_store,
                summary_store=summary_store,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc.args[0])) from exc
        return {"scope_id": scope_id, "retirement": asdict(retirement)}

    # -----------------------------------------------------------------------
    # GET  /scopes/{scope_id}/correction-withdrawals
    # POST /scopes/{scope_id}/correction-withdrawals/{item_id}/restore
    # POST /scopes/{scope_id}/correction-withdrawals/{item_id}/acknowledge
    #
    # The detection surface the restore act design requires: every
    # withdrawal a correction sweep made in a scope, side by side with its
    # claim/correcting text, a Restore button (the operator path), and a
    # "keep withdrawn" acknowledge — the same read function `strata record
    # <scope> --swept` prints. UI-only surface (constraint G1): no engine
    # flow calls any of these.
    # -----------------------------------------------------------------------

    @application.get("/scopes/{scope_id}/correction-withdrawals")
    def get_correction_withdrawals(
        scope_id: str,
        request: Request,
        all: bool = False,  # noqa: A002 — `all` is the query param name, mirrors operator-evidence
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """Every withdrawal a correction sweep made in *scope_id* — newest
        first, each with its claim/correcting text and #219 C's own audit
        row when judged — plus #219 C's own unresolved/overflow rows,
        flagged separately.

        ``all=true`` also returns a withdrawal already acknowledged
        ("keep withdrawn"), hidden from the default "to review" view.

        Returns 404 if the scope is not in the FleetConfig.
        """
        from dataclasses import asdict

        from strata.publication import list_correction_withdrawals, list_unresolved_carrier_checks

        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        scope = fleet.get_scope(scope_id)
        if scope is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")

        rows = list_correction_withdrawals(
            scope_id, record_store=record_store, include_acknowledged=all
        )
        unresolved = list_unresolved_carrier_checks(scope_id, record_store=record_store)
        return {
            "scope_id": scope_id,
            "withdrawals": [
                {
                    "act": asdict(r.act),
                    "correction": asdict(r.correction) if r.correction else None,
                    "carrier_check": asdict(r.carrier_check) if r.carrier_check else None,
                    "reader_count": r.reader_count,
                    "method": r.method,
                }
                for r in rows
            ],
            "unresolved": [asdict(c) for c in unresolved],
        }

    @application.post("/scopes/{scope_id}/correction-withdrawals/{item_id}/restore")
    def restore_correction_withdrawal(
        scope_id: str,
        item_id: str,
        body: RestoreCorrectionWithdrawalRequest,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
        summary_store: SummaryStore = Depends(get_summary_store),
    ) -> dict:
        """Operator restore, in person (the restore act design) — Console
        surface for ``strata operator restore``.

        Delegates straight to :func:`strata.publication.operator_restore`,
        which takes :func:`strata.locks.scope_lock` itself — the SAME
        cross-process per-scope lock the CLI takes. This route deliberately
        takes NO lock of its own. UI-only surface (constraint G1): no engine
        flow calls it.
        """
        from strata.publication import operator_restore

        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        scope = fleet.get_scope(scope_id)
        if scope is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")
        try:
            outcome = operator_restore(
                scope_id,
                item_id,
                body.reason,
                fleet=fleet,
                record_store=record_store,
                summaries_dir=str(summary_store.summaries_dir),
            )
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "scope_id": scope_id,
            "item_id": item_id,
            "act_id": outcome.act_id,
            "decision": outcome.decision,
        }

    @application.post("/scopes/{scope_id}/correction-withdrawals/{item_id}/acknowledge")
    def acknowledge_correction_withdrawal_route(
        scope_id: str,
        item_id: str,
        request: Request,
        record_store: RecordStore = Depends(get_record_store),
    ) -> dict:
        """The "keep withdrawn" action: mark the withdrawal acknowledged without
        restoring it, hiding it from the default "to review" view.
        """
        from dataclasses import asdict

        from strata.publication import acknowledge_correction_withdrawal

        fleet: FleetConfig = request.app.state.fleet_reloader.get()
        scope = fleet.get_scope(scope_id)
        if scope is None:
            raise HTTPException(status_code=404, detail=f"Scope not found: {scope_id!r}")
        try:
            act = acknowledge_correction_withdrawal(scope_id, item_id, record_store=record_store)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"scope_id": scope_id, "item_id": item_id, "act": asdict(act)}

    return application


# ---------------------------------------------------------------------------
# Module-level app — used by uvicorn strata.app:app
# ---------------------------------------------------------------------------

app = create_app()
