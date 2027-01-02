"""#291: what left memory, or never got in, and why: one list over every scope.

Reads only. What left comes from :func:`strata.history.removals`, and what became of a note from
the rules that search uses (:func:`strata.memory_search.outside_memory`), so this list can't
disagree with either. Where no row says when or why something left, the list says so."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from strata import history, memory_settings
from strata.memory_search import (
    MAX_LIMIT,
    NOT_ADDED,
    LimitOutOfRange,
    NotAdded,
    SearchRefused,
    outside_memory,
)
from strata.note_status import summary_membership
from strata.record_store import is_engine_note, is_refresh_notice, read_as, verdict_admits
from strata.scope_reads import CachedSummaries, UnknownScope
from strata.supersedes import supersedes_ids

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from strata.fleet_config import FleetConfig
    from strata.record_store import RecordStore, ReviewAct
    from strata.summary_store import SummaryStore

#: What can have become of a row, and its words as the command prints them.
STATES = {
    "removed": "left memory",
    "declined": "declined",
    "rejected": "rejected by the operator",
    "lapsed": "lapsed before it was decided",
    "judge_failed": "the judge failed on it",
    "dismissed": "closed unjudged",
    "not_added": NOT_ADDED,
}

#: How many rows one page has, unless asked for another number up to the most.
DEFAULT_LIMIT = 50


class NoSuchState(SearchRefused):
    """A state that is none of :data:`STATES`."""

    def __init__(self, state: str) -> None:
        super().__init__(f"There is no state {state!r}. The states are: {', '.join(STATES)}.")


class NotADate(SearchRefused):
    """``since`` or ``until`` is no ISO date."""

    def __init__(self, problem: ValueError) -> None:
        super().__init__(f"Not a date: {problem}")


def parse_states(states: str | None) -> list[str]:
    """The states named in *states*, with commas between; every state when it names none."""
    named = [s.strip() for s in (states or "").split(",") if s.strip()]
    for state in named:
        if state not in STATES:
            raise NoSuchState(state)
    return [s for s in STATES if s in named] or list(STATES)


def _stamp(at: str) -> str:
    """*at* in the one form that every row has, so that rows compare by it."""
    when = datetime.fromisoformat(at.replace("Z", "+00:00"))
    when = when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)
    return when.strftime("%Y-%m-%d %H:%M:%S")


def _notes(
    scope_id: str,
    record_store: RecordStore,
    summary_store: SummaryStore,
    *,
    removed: set[str],
    acts: dict[str, ReviewAct],
    closed: dict[str, dict[str, Any]],
) -> Iterator[dict[str, Any]]:
    """The notes of one scope that never got in, and those that got in, are not in memory now and
    are not in *removed*, the ids that a removal names. A note that the record can't place has the
    state ``not_known``. *acts* and *closed* are the whole fleet's review acts and closed notes,
    each by its note."""
    judged = {j.contribution_id: j for j in record_store.list_judgments(scope_id=scope_id)}
    notes = {c.id: c for c in record_store.list_contributions(scope_id=scope_id)}
    membership = summary_membership(
        scope_id, record_store=record_store, summary_store=summary_store, seed=False
    )
    states = record_store.list_contribution_states(scope_id=scope_id)
    replaced_nothing = record_store.weaker_note_ids(scope_id)
    replaced = {  # what an accepted note replaced, as history_of reads it
        old: state.contribution_id
        for state in states
        if state.contribution_id not in replaced_nothing
        and state.decision is not None
        and verdict_admits(state.decision)
        for old in supersedes_ids(notes[state.contribution_id].supersedes)
    }

    never = NotAdded(scope_id, record_store=record_store, summary_store=summary_store)
    for state in states:
        note = notes[state.contribution_id]
        if is_engine_note(note.subject) or is_refresh_notice(note.subject):
            continue
        became = outside_memory(state, membership)
        if became in (None, "waiting", "held") or note.id in removed:
            continue
        judgment, act = judged.get(note.id), acts.get(note.id)
        row: dict[str, Any] = {
            "state": became,
            "kind": note.proposed_classification,
            "scope_id": scope_id,
            "id": note.id,
            "subject": note.subject,
            "text": note.content,
            "rests_on": [note.id],
            "version": None,
            "removed_by": None,
            "ref": None,
            "by": None,
            "reason": None,
            "at": None,
        }
        said = never.of(note, judgment, membership) if became == "no_longer_held" else None
        if said is not None:  # it never got in, so it has not left
            row |= {"state": "not_added", "state_note": said, "at": judgment.created_at}
        elif became == "declined":
            row |= {"at": judgment.created_at, "by": judgment.judged_by, "reason": judgment.notes}
        elif became in ("rejected", "lapsed"):
            row["at"] = judgment.created_at
            if act is not None:
                row |= {"at": act.created_at, "by": act.actor, "reason": act.reason}
        elif became == "judge_failed":
            row |= {"at": state.failed_at, "reason": state.error_class}
        elif became == "dismissed":
            act = closed[note.id]
            row |= {
                "at": act["dismissed_at"],
                "by": act["dismissed_by_scope"] or "operator",
                "reason": act["reason"],
            }
        elif became == "no_longer_held":  # from before removals were recorded (1.25)
            row["state"] = "removed"
            stands = read_as(state.decision, state.disposition)
            row["kind"] = "directive" if stands == "accept_as_directive" else "context"
            retirement = record_store.retirement_for_directive(note.id, scope_id=scope_id)
            if note.id in replaced:
                new = replaced[note.id]
                row |= {"at": judged[new].created_at, "removed_by": "supersede", "ref": new}
            elif retirement is not None and record_store.restoration_of(retirement.id) is None:
                row |= {
                    "at": retirement.created_at,
                    "removed_by": "lapse" if retirement.cause == "date_lapse" else "retire",
                    "ref": retirement.id,
                    "by": retirement.retired_by,
                }
        if row["at"] is not None:
            row["at"] = _stamp(row["at"])
        yield row


def _key(row: dict[str, Any]) -> str:
    """Where a row stands in the list: the text sorts by date, one with no date sorts under every
    other, and no two rows share it."""
    return f"{row['at'] or '0'}|{row['scope_id']}|{row['version'] or 0:09}|{row['id']}"


def left_memory(
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    since: str | None = None,
    until: str | None = None,
    scope_id: str | None = None,
    states: str | None = None,
    limit: int = DEFAULT_LIMIT,
    before: str | None = None,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """Everything that left memory or never got in, newest first, a page at a time.

    Each row has its ``state`` (:data:`STATES`), its ``scope_id`` and that scope's name, its text,
    and ``at``, ``by`` and ``reason``: when it left or was turned away, who did it and why. A row
    of what was removed is the row :func:`strata.history.removals` gives, with ``removed_by``,
    ``ref`` and ``sentences``. ``sent_at`` is when the one note a row is about was sent, ``None``
    when it is about several. ``stands`` is true for a directive that left and is back since, so
    that it binds again. A note that left before removals were recorded (1.25) has what a
    replacement or a retirement on record says; with neither, its ``at`` and ``removed_by`` are
    ``None``: such rows come last, and a date range leaves them out.

    ``counts`` says how many rows each state has in all, in the scope and the dates asked for,
    also for the states not asked for. ``undated`` is how many removed rows have no date, and
    ``not_known`` how many accepted notes the record can't place: it can't say whether they are
    still in memory, so they are no rows.

    ``next_before`` is the *before* of the next page, ``None`` on the last one.

    Raises:
        SearchRefused: *since* or *until* is no date, a state is unknown, or *limit* is out of
            range.
        UnknownScope: *scope_id* is neither in the fleet nor on record."""
    wanted = parse_states(states)
    if not 1 <= limit <= MAX_LIMIT:
        raise LimitOutOfRange()
    names = {s.id: s.name for s in fleet.scopes}
    on_record = record_store.recorded_scope_ids()
    if scope_id is not None and scope_id not in names and scope_id not in on_record:
        raise UnknownScope(scope_id)
    try:
        low, high = history.parse_when(since), history.parse_when(until, end_of_day=True)
    except ValueError as exc:
        raise NotADate(exc) from exc

    def asked_for(at: str) -> bool:
        return (low is None or at >= low) and (high is None or at <= high)

    gone: list[dict[str, Any]] = [
        {
            **{k: v for k, v in row.items() if k != "created_at"},
            "state": "removed",
            "subject": None,
            "by": None,
            "at": _stamp(row["created_at"]),
        }
        for row in history.removal_rows(record_store, scope_id)
    ]
    rows = [row for row in gone if asked_for(row["at"])]
    removed = {i for row in gone for i in row["rests_on"]}
    acts = {a.item_id: a for a in record_store.list_review_acts()}
    closed = {d["contribution_id"]: d for d in record_store.list_note_dismissals()}
    summaries: Any = CachedSummaries(summary_store)
    undated = not_known = 0
    for one in on_record if scope_id is None else [scope_id]:
        for row in _notes(one, record_store, summaries, removed=removed, acts=acts, closed=closed):
            if row["state"] == "not_known":
                not_known += 1
            elif row["at"] is None:
                undated += 1
                if low is None and high is None:
                    rows.append(row)
            elif asked_for(row["at"]):
                rows.append(row)

    counts = dict.fromkeys(STATES, 0)
    for row in rows:
        counts[row["state"]] += 1
    found = sorted(
        (r for r in rows if r["state"] in wanted and (before is None or _key(r) < before)),
        key=_key,
        reverse=True,
    )
    page = found[:limit]
    minimum = memory_settings.read(config_path, memory_settings.CLOSEST_SENTENCE_MIN)

    replacements = history.Replacements(record_store)

    def whole(row: dict[str, Any]) -> dict[str, Any]:
        """*row* with what is read for the rows of one page only."""
        if row["removed_by"] and row["kind"] != "context":
            row = history.with_text(row, record_store, minimum, replacements)
        note = (
            record_store.get_contribution(row["rests_on"][0]) if len(row["rests_on"]) == 1 else None
        )
        summary = summaries.read(row["scope_id"]) if row["kind"] == "directive" else None
        return {
            **row,
            "scope": names.get(row["scope_id"], row["scope_id"]),
            "subject": note.subject if note else row["subject"],
            "sent_at": note.created_at if note else None,
            "stands": any(d.id == row["id"] for d in summary.directives) if summary else False,
        }

    # listed when there is one or it is asked for, so that other stores read as before
    if not counts["not_added"] and "not_added" not in (states or ""):
        del counts["not_added"]
    return {
        "scope_id": scope_id,
        "since": since,
        "until": until,
        "states": wanted,
        "counts": counts,
        "undated": undated,
        "not_known": not_known,
        "rows": [whole(row) for row in page],
        "next_before": _key(page[-1]) if len(found) > limit else None,
    }


def format_left_memory(report: dict[str, Any]) -> str:
    """*report* (what :func:`left_memory` gives) as the text ``strata left-memory`` prints."""
    counts = report["counts"]
    named = (f"{STATES[s].rstrip('.')}: {counts[s]}" for s in report["states"] if s in counts)
    lines = [", ".join(named)]
    for row in report["rows"]:
        why = STATES[row["state"]]
        # a note from before 1.25 that replaced context gives its id as ``ref`` only
        new = row.get("replaced_by") or (row.get("removed_by") == "supersede" and row["ref"])
        if row["state"] == "removed" and new and new != row["id"]:
            why = f"Replaced by {new}"
        elif row["state"] == "removed":
            why += f", by {row['removed_by']}" if row["removed_by"] else "; no removal is on record"
        if row.get("state_note"):
            why += f" {row['state_note']}"
        if row["reason"]:
            why += f": {row['reason']}"
        text = row["text"] or f"text not recorded; the note as sent: {row.get('note_text')}"
        lines += [
            f"{row['at'] or 'no date'}  {row['scope']}  {row['kind']} {row['id']}  {why}",
            f"    {' '.join(text.split())}",
        ]
    if report["undated"] and (report["since"] or report["until"]):
        lines.append(
            f"Not shown, because the record has no date for them: {report['undated']} that left."
        )
    if report["not_known"]:
        lines.append(
            "Accepted notes that the record can't place, so they may still be in memory: "
            f"{report['not_known']}."
        )
    if report["next_before"]:
        lines.append(f"There is more. Next page: --before '{report['next_before']}'")
    return "\n".join(lines)
