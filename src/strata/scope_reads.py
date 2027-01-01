"""What a scope holds, whom a directive binds, and the numbers beside each scope.

Reads only, from rows and files the engine already writes, and no judge call. Where the record
can't say something, the answer says so. The Console's routes and the commands call the same
functions, so both give the same answer."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from strata import memory_settings
from strata.condense import words_of
from strata.fingerprints import by_operator
from strata.operator import OPERATOR_PROVENANCE_SCOPE, read_operator_layer
from strata.perspective import compose_perspective
from strata.record_store import UNKNOWN_SOURCE, ContextLine, read_as
from strata.scope_manager import IMPLIED_PURPOSE_MIN_WORDS, suggest_description
from strata.scope_settings import memory_value, scope_setting
from strata.session_state import last_learned_at, sessions_reading
from strata.single_line import collapse

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from strata.fleet_config import FleetConfig, Scope
    from strata.record_store import RecordStore
    from strata.session_state import SessionState, SessionStateStore
    from strata.settings import Settings
    from strata.summary_store import Directive, ScopeSummary, SummaryStore

#: Why something has no subject, and the words the Console and the command show for it.
NO_SUBJECT_REASONS = {
    "not_given": "The note had no subject",
    "source_not_recorded": "Source not recorded",
    "operator": "Set by the operator",
}


class UnknownScope(LookupError):
    """The scope asked for is not in the fleet."""


class UnknownDirective(LookupError):
    """No directive has this id, standing or on record."""


class CachedSummaries:
    """A summary store that reads each scope's file once, for an answer that composes the
    perspective of many scopes."""

    def __init__(self, store: SummaryStore) -> None:
        self._store = store
        self._read: dict[str, ScopeSummary | None] = {}
        self.summaries_dir = store.summaries_dir

    def read(self, scope_id: str) -> ScopeSummary | None:
        if scope_id not in self._read:
            self._read[scope_id] = self._store.read(scope_id)
        return self._read[scope_id]


# -- what a scope holds, by subject -----------------------------------------------------------


def _subject(value: str | None) -> str | None:
    return (collapse(value) or "").strip() or None


class _Notes:
    """The subject, date and sender of the notes that context lines rest on, each read once."""

    def __init__(self, record_store: RecordStore) -> None:
        self._store = record_store
        self._read: dict[str, tuple[str | None, str, bool] | None] = {}

    def get(self, note_id: str) -> tuple[str | None, str, bool] | None:
        """``(subject, created_at, by the operator)``, or ``None`` when nothing on record has
        this id."""
        if note_id not in self._read:
            self._read[note_id] = self._look_up(note_id)
        return self._read[note_id]

    def _look_up(self, note_id: str) -> tuple[str | None, str, bool] | None:
        note = self._store.get_contribution(note_id)
        if note is not None:
            operator = note.contributor.scope_id == OPERATOR_PROVENANCE_SCOPE
            return _subject(note.subject), note.created_at, operator
        act = self._store.get_publication_act(note_id)  # a line can rest on a published item
        return None if act is None else (_subject(act.subject), act.created_at, False)


def _line_subject(line: ContextLine, notes: _Notes) -> tuple[str | None, list[str], str | None]:
    """``(subject, also_about, reason)`` of a context line: the subject of the newest note it
    rests on that has one, the other notes' subjects, and why there is none."""
    found = [note for i in line.rests_on if i != UNKNOWN_SOURCE and (note := notes.get(i))]
    # oldest first; of two notes from the same second the one named later counts as newer
    named = [subject for subject, _, _ in sorted(found, key=lambda n: n[1]) if subject]
    if named:
        newest = named[-1]
        return newest, [s for s in dict.fromkeys(reversed(named)) if s != newest], None
    if not found:
        return None, [], "source_not_recorded"
    return None, [], "operator" if any(operator for _, _, operator in found) else "not_given"


def newest_note_at(note_ids: Iterable[str], record_store: RecordStore) -> str | None:
    """When the newest of *note_ids* was written, or ``None`` when none of them is on record."""
    notes = _Notes(record_store)
    return max((note[1] for i in note_ids if (note := notes.get(i))), default=None)


def _grouped(rows: Iterable[tuple[str | None, str | None, dict[str, Any]]]) -> list[dict[str, Any]]:
    """*rows* (subject, reason, item) as groups in order of first appearance, with what has no
    subject in one last group."""
    by_subject: dict[str, list[dict[str, Any]]] = {}
    without: list[dict[str, Any]] = []
    for subject, reason, item in rows:
        if subject is None:
            why = str(reason)
            without.append({**item, "reason": why, "reason_text": NO_SUBJECT_REASONS[why]})
        else:
            by_subject.setdefault(subject, []).append(item)
    groups = [{"group": "subject", "subject": s, "items": i} for s, i in by_subject.items()]
    if without:
        groups.append({"group": "no_subject", "subject": None, "items": without})
    return groups


def _directive_row(directive: Directive) -> tuple[str | None, str | None, dict[str, Any]]:
    operator = by_operator(directive)
    end = directive.end_condition
    subject = _subject(directive.subject)
    return (
        subject,
        None if subject else ("operator" if operator else "not_given"),
        {
            "id": directive.id,
            "text": directive.content,
            "created_at": directive.created_at,
            "by_operator": operator,
            "ends": None if end is None else end.model_dump(exclude_none=True),
        },
    )


def knowledge(
    scope_id: str, *, fleet: FleetConfig, record_store: RecordStore, summary_store: SummaryStore
) -> dict[str, Any]:
    """What *scope_id* holds, grouped by subject: its own directives by the subject each was given,
    and its context lines by the subject of the notes they rest on.

    When a line rests on notes with different subjects the newest note's subject wins and the
    others are in its ``also_about``. What has no subject is in a last group, ``no_subject``, and
    each entry says why (:data:`NO_SUBJECT_REASONS`). A line whose source is not recorded never
    gets a guessed subject. A line the engine has given no id yet has ``line_id`` null.

    Raises:
        UnknownScope: *scope_id* is not in the fleet."""
    if fleet.get_scope(scope_id) is None:
        raise UnknownScope(scope_id)
    summary = summary_store.read(scope_id)
    version = 0 if summary is None else summary.version
    directives = [] if summary is None else summary.directives
    context = "" if summary is None else summary.context
    notes = _Notes(record_store)

    def rows() -> Iterable[tuple[str | None, str | None, dict[str, Any]]]:
        for line in record_store.read_context_lines(scope_id, version, context):
            if not line.text.strip():
                continue
            subject, also_about, reason = _line_subject(line, notes)
            yield (
                subject,
                reason,
                {
                    "line_id": line.line_id or None,
                    "text": line.text,
                    "rests_on": [i for i in line.rests_on if i != UNKNOWN_SOURCE],
                    "also_about": also_about,
                    "since_version": line.since_version,
                },
            )

    return {
        "scope_id": scope_id,
        "version": version,
        "directives": _grouped(_directive_row(d) for d in directives),
        "context": _grouped(rows()),
    }


def format_knowledge(report: dict[str, Any]) -> str:
    """*report* (what :func:`knowledge` gives) as the text ``strata knowledge`` prints."""
    lines = [f"Scope: {report['scope_id']} (summary version {report['version']})"]
    for title, groups in (("Directives", report["directives"]), ("Context", report["context"])):
        lines += ["", f"{title} ({sum(len(g['items']) for g in groups)})"]
        if not groups:
            lines.append("  (none)")
        for group in groups:
            lines.append(f"  {group['subject'] or 'No subject given'}")
            for item in group["items"]:
                own = item.get("line_id") or item.get("id")
                note = ""
                if item.get("also_about"):
                    note += f"  (also about {', '.join(item['also_about'])})"
                if "reason_text" in item:
                    note += f"  ({item['reason_text']})"
                lines.append(f"    - {item['text'].strip()}{f'  [{own}]' if own else ''}{note}")
    return "\n".join(lines)


# -- whom a directive binds -------------------------------------------------------------------


def _binding_layers(
    scope_id: str, fleet: FleetConfig, summaries: CachedSummaries
) -> list[dict[str, Any]]:
    """The layers of *scope_id*'s perspective that hold directives, from the one composition."""
    folder = str(summaries.summaries_dir)
    composed = compose_perspective(
        scope_id,
        fleet=fleet,
        summary_store=summaries,  # type: ignore[arg-type]  # it only reads
        operator_reader=lambda target: read_operator_layer(target, summaries_dir=folder),
    )
    return composed["layers"]


def _directives_in(layer: dict[str, Any]) -> Sequence[dict[str, Any]]:
    """The directives a layer of a composed perspective carries."""
    if layer["relation"] == "operator":
        return layer["operator_memory"]["directives"]
    return layer["summary"]["directives"] if layer["relation"] == "self" else layer["directives"]


def binds(
    directive_id: str,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
) -> dict[str, Any]:
    """The active scopes whose agents receive *directive_id*: the scope that holds it and the
    descendants it reaches. Each scope's perspective is composed and searched for the id, so the
    answer is what those agents read.

    ``set_in`` is the scope that holds it, or that the operator attached it to. A directive that
    is on record and does not stand now binds no scope: ``standing`` is false and ``scopes`` empty.

    Raises:
        UnknownDirective: no directive has this id."""
    summaries = CachedSummaries(summary_store)
    scopes: list[dict[str, Any]] = []
    set_in: str | None = None
    operator = False
    for scope in fleet.active_scopes():
        for layer in _binding_layers(scope.id, fleet, summaries):
            if any(d["id"] == directive_id for d in _directives_in(layer)):
                set_in, operator = layer["scope_id"], layer["relation"] == "operator"
                own = set_in == scope.id
                scopes.append({"id": scope.id, "name": scope.name, "own": own})
                break
    if set_in is None:
        set_in, operator = _on_record(directive_id, record_store)
    return {
        "directive_id": directive_id,
        "set_in": set_in,
        "by_operator": operator,
        "standing": bool(scopes),
        "scopes": scopes,
    }


def _on_record(directive_id: str, record_store: RecordStore) -> tuple[str, bool]:
    """``(scope, by the operator)`` of a directive that no perspective carries now."""
    judgment = record_store.get_judgment(directive_id)
    note = record_store.get_contribution(directive_id)
    stands = None if judgment is None else read_as(judgment.decision, judgment.disposition)
    if note is not None and stands == "accept_as_directive":
        return note.scope_id, note.contributor.scope_id == OPERATOR_PROVENANCE_SCOPE
    act = record_store.get_operator_act(directive_id)
    if act is not None and act.kind == "directive" and act.content is not None:
        return act.target_scope_id, True
    raise UnknownDirective(directive_id)


def format_binds(report: dict[str, Any]) -> str:
    """*report* (what :func:`binds` gives) as the text ``strata binds`` prints."""
    title = f"{report['directive_id']}, set {'by the operator ' * report['by_operator']}in "
    title += report["set_in"]
    if not report["standing"]:
        return f"{title}\nIt doesn't stand now, so it binds no scope."
    lines = [title, f"Binds {len(report['scopes'])} scope(s):"]
    lines += [
        f"  {s['id']}  {s['name']}{'  (its own scope)' if s['own'] else ''}"
        for s in report["scopes"]
    ]
    return "\n".join(lines)


# -- the numbers beside each scope --------------------------------------------------------------


def _operator_directives_here(
    scope_id: str, fleet: FleetConfig, summaries: CachedSummaries
) -> int:
    """The directives the operator set at *scope_id* itself. ``counts`` has them among the
    inherited ones, with those from above."""
    return sum(
        len(_directives_in(layer))
        for layer in _binding_layers(scope_id, fleet, summaries)
        if layer["relation"] == "operator" and layer["scope_id"] == scope_id
    )


def _counts(
    scope: Scope,
    fleet: FleetConfig,
    summaries: CachedSummaries,
    record_store: RecordStore,
    states: Sequence[SessionState],
    window_days: int,
    now: datetime,
) -> dict[str, Any]:
    summary = summaries.read(scope.id)
    found = {"self": 0, "ancestor": 0, "operator": 0}
    for layer in _binding_layers(scope.id, fleet, summaries):
        found[layer["relation"]] += len(_directives_in(layer))
    return {
        "own_directives": found["self"],
        "inherited_directives": {
            "total": found["ancestor"] + found["operator"],
            "operator": found["operator"],
            "parent": found["ancestor"],
        },
        "context_words": words_of(None if summary is None else summary.context),
        "last_learned": last_learned_at(scope.id, record_store=record_store),
        "read": {
            "sessions": sessions_reading(scope.id, states, since=now - timedelta(days=window_days)),
            "window_days": window_days,
        },
    }


#: Settings a scope may override whose fleet-wide value is in ``.strata/config.toml`` (#318).
_SCOPE_MEMORY_KEYS = (
    "directive_warn_words",
    "directive_alert_words",
    "candidate_age_days",
    "candidate_disuse_days",
)


def _description_fields(
    scope: Scope,
    summaries: CachedSummaries,
    settings: Settings,
    fleet: FleetConfig,
    config_path: Path | None,
) -> dict[str, Any]:
    """A scope's Console row plus, only when the scope has no description of its own, a
    report-only suggestion from its own memory."""
    row = scope.model_dump()
    suggestion = None
    if not scope.description:
        try:
            suggestion = suggest_description(summaries.read(scope.id), IMPLIED_PURPOSE_MIN_WORDS)
        except Exception:  # noqa: BLE001 — a hint must never fail the scope list
            suggestion = None
    row["description_suggestion"] = suggestion
    value, source = scope_setting(
        scope,
        "summary_max_words",
        settings.summary_max_words,
        fleet_set="summary_max_words" in settings.model_fields_set,
    )
    mode, mode_source = fleet.scope_automation(scope.id)
    row["effective_settings"] = {
        "summary_max_words": {"value": value, "source": source},
        "automation": {"value": mode, "source": mode_source},
    }
    for key in _SCOPE_MEMORY_KEYS:
        own, where = memory_value(scope, key, config_path)
        row["effective_settings"][key] = {"value": own, "source": where}
    return row


def scopes_report(
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    session_store: SessionStateStore,
    settings: Settings,
    config_path: Path | None,
    fleet_file_warning: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The active scopes, strata and edges, as ``GET /scopes`` returns them and
    ``strata scopes --json`` prints them. Each scope has its ``counts``: its own directives, the
    ones it inherits (from the operator, and from its ancestors), the words of its context, when
    it last learned something, and how many sessions read it in the last
    ``[console] read_window_days`` days. ``operator_directives_here`` is how many of the
    operator's directives were set at that scope itself."""
    active = fleet.active_scopes()
    active_ids = {s.id for s in active}
    summaries = CachedSummaries(summary_store)
    states = session_store.all_states()
    window_days = memory_settings.read(config_path, memory_settings.READ_WINDOW_DAYS)
    now = now or datetime.now(UTC)
    return {
        "strata": [s.model_dump() for s in fleet.strata],
        "scopes": [
            {
                **_description_fields(scope, summaries, settings, fleet, config_path),
                "counts": _counts(scope, fleet, summaries, record_store, states, window_days, now),
                "operator_directives_here": _operator_directives_here(scope.id, fleet, summaries),
            }
            for scope in active
        ],
        # ``kind`` (ADR 0010) tells a client which edges bind: a chain
        # edge always runs child→parent after load canonicalization, a
        # reference edge always runs referencer→referenced.
        "edges": [
            {"from_scope_id": e.from_, "to_scope_id": e.to, "kind": e.kind}
            for e in fleet.edges
            if e.from_ in active_ids and e.to in active_ids
        ],
        "fleet_file_warning": fleet_file_warning,
        "automation": fleet.automation,
        "automation_line": fleet.automation_line(),
    }
