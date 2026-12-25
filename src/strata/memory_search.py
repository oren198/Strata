"""Search the memory: what scopes hold, what they read from others, and what is only on record.

Text matching only: no ranking, no model and no judge call. Results come in reading order, scope
by scope, and none is left out."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from strata.note_status import SummaryMembership, summary_membership
from strata.operator import read_operator_layer
from strata.perspective import compose_perspective
from strata.publication import read_publication
from strata.record_store import is_engine_note
from strata.scope_reads import CachedSummaries, UnknownScope, knowledge

if TYPE_CHECKING:
    from collections.abc import Iterator

    from strata.fleet_config import FleetConfig, Scope
    from strata.record_store import ContributionState, RecordStore
    from strata.summary_store import SummaryStore

#: A shorter query would match nearly everything.
MIN_QUERY_LENGTH = 2

#: How much text a snippet shows on each side of the first match.
_AROUND = 80


class QueryTooShort(ValueError):  # noqa: N818
    """The query has fewer than :data:`MIN_QUERY_LENGTH` characters."""

    def __init__(self) -> None:
        super().__init__(f"Type at least {MIN_QUERY_LENGTH} characters to search for.")


class Query:
    """What to look for, ignoring case: the whole query as written, or each of its words.

    A text matches when it holds the query as one piece (any run of spaces counts as one), or when
    every word of the query is somewhere in it. A word also matches inside a longer word."""

    def __init__(self, text: str) -> None:
        words = text.split()
        if len(" ".join(words)) < MIN_QUERY_LENGTH:
            raise QueryTooShort()
        self.text = " ".join(words)
        self._whole = re.compile(r"\s+".join(re.escape(w) for w in words), re.IGNORECASE)
        self._words = [re.compile(re.escape(w), re.IGNORECASE) for w in dict.fromkeys(words)]

    def matches(self, *texts: str | None) -> bool:
        """Is the query in one of *texts*, or are all its words in *texts* together?"""
        given = [t for t in texts if t]
        return any(self._whole.search(t) for t in given) or all(
            any(word.search(t) for t in given) for word in self._words
        )

    def marks(self, text: str | None) -> list[list[int]]:
        """The matches in *text* as ``[start, end]`` pairs, in order and not overlapping."""
        if not text:
            return []
        found = [m.span() for m in self._whole.finditer(text)] or [
            m.span() for word in self._words for m in word.finditer(text)
        ]
        merged: list[list[int]] = []
        for start, end in sorted(found):
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        return merged

    def snippet(self, text: str) -> dict[str, Any]:
        """The part of *text* around the first match, on one line, and where the matches are in
        it. An ellipsis stands for what was cut."""
        line = " ".join(text.split())
        marks = self.marks(line)
        first, end = marks[0] if marks else (0, 0)
        start = max(0, first - _AROUND)
        stop = min(len(line), end + _AROUND)
        if start:  # begin and end at a word, never inside one
            space = line.find(" ", start, first)
            start = first if space < 0 else space + 1
        if stop < len(line):
            space = line.rfind(" ", end, stop)
            stop = stop if space < 0 else space
        shown = f"{'…' if start else ''}{line[start:stop]}{'…' if stop < len(line) else ''}"
        return {"snippet": shown, "marks": self.marks(shown)}


def _result(query: Query, scope: Scope, item: dict[str, Any], **more: Any) -> dict[str, Any]:
    """One result: *item* has ``id``, ``kind``, ``subject`` and ``text``."""
    return {
        "scope_id": scope.id,
        "scope": scope.name,
        "id": item["id"],
        "kind": item["kind"],
        "subject": item["subject"],
        "subject_marks": query.marks(item["subject"]),
        **query.snippet(item["text"]),
        **more,
    }


def _held(scope: Scope, **stores: Any) -> Iterator[dict[str, Any]]:
    """The scope's own directives and context lines, with the subject each is filed under."""
    found = knowledge(scope.id, **stores)
    for kind, id_key, groups in (
        ("directive", "id", found["directives"]),
        ("context", "line_id", found["context"]),
    ):
        for group in groups:
            for item in group["items"]:
                yield {
                    "id": item[id_key],
                    "kind": kind,
                    "subject": group["subject"],
                    "text": item["text"],
                }


def _received(
    scope: Scope, fleet: FleetConfig, summaries: CachedSummaries
) -> Iterator[tuple[str, dict[str, Any]]]:
    """``(source scope, item)`` for everything the scope's perspective brings from elsewhere."""
    folder = str(summaries.summaries_dir)
    composed = compose_perspective(
        scope.id,
        fleet=fleet,
        summary_store=summaries,  # type: ignore[arg-type]  # it only reads
        operator_reader=lambda target: read_operator_layer(target, summaries_dir=folder),
        publication_reader=lambda target: read_publication(target, summaries_dir=folder),
    )
    for layer in composed["layers"]:
        relation = layer["relation"]
        if relation == "self":
            continue
        if relation == "operator":
            kind, items = "operator_directive", layer["operator_memory"]["directives"]
        elif relation == "ancestor":
            kind, items = "directive", layer["directives"]
        else:
            kind, items = "publication", layer["publication"]["items"]
        for item in items:
            yield (
                layer["scope_id"],
                {
                    "id": item["id"],
                    "kind": kind,
                    "subject": item["subject"],
                    "text": item["content"],
                },
            )


def _outside_memory(state: ContributionState | None, membership: SummaryMembership) -> str | None:
    """The state of a contribution that agents don't read, or ``None`` when it is in memory."""
    if state is None or state.state == "pending":
        return "waiting"
    if state.state == "judge_failed":
        return "judge_failed"
    if state.disposition in ("held", "rejected", "lapsed"):
        return state.disposition
    if not state.accepted or state.decision is None:
        return "declined"
    in_summary = membership.in_summary(state.contribution_id, state.decision)
    if in_summary is None:
        return "not_known"  # accepted, and the record can't say whether a line rests on it
    return None if in_summary else "no_longer_held"


#: What each state of a result in ``record`` means, as the command prints it.
STATES = {
    "waiting": "waiting for the judge",
    "judge_failed": "the judge failed on it",
    "held": "held for the operator",
    "rejected": "rejected by the operator",
    "lapsed": "lapsed before it was decided",
    "declined": "declined",
    "no_longer_held": "accepted, no longer in memory",
    "not_known": "accepted, the record can't say whether it is still in memory",
}


def search(
    q: str,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_id: str | None = None,
) -> dict[str, Any]:
    """Everything that matches *q*, in every active scope or only in *scope_id*, as three groups:

    - ``held``: a scope's own directives and context lines;
    - ``received``: what a scope reads from others, each with its ``source_scope_id``: inherited
      directives, the operator's directives and publications. Something that several scopes read
      is a result for each of them;
    - ``record``: contributions that are not in memory, each with its ``state``
      (:data:`STATES`).

    A subject is searched like the text. ``marks`` says where the match is in ``snippet``.

    Raises:
        QueryTooShort: *q* is empty or one character.
        UnknownScope: *scope_id* is not in the fleet."""
    query = Query(q)
    if scope_id is None:
        scopes = fleet.active_scopes()
    else:
        only = fleet.get_scope(scope_id)
        if only is None:
            raise UnknownScope(scope_id)
        scopes = [only]
    summaries = CachedSummaries(summary_store)
    names = {s.id: s.name for s in fleet.scopes}
    held: list[dict[str, Any]] = []
    received: list[dict[str, Any]] = []
    record: list[dict[str, Any]] = []
    stores: dict[str, Any] = {"record_store": record_store, "summary_store": summaries}
    for scope in scopes:
        for item in _held(scope, fleet=fleet, **stores):
            if query.matches(item["text"], item["subject"]):
                held.append(_result(query, scope, item))
        for source, item in _received(scope, fleet, summaries):
            if query.matches(item["text"], item["subject"]):
                received.append(
                    _result(
                        query,
                        scope,
                        item,
                        source_scope_id=source,
                        source_scope=names.get(source, source),
                    )
                )
        matching = [
            c
            for c in record_store.list_contributions(scope_id=scope.id)
            if not is_engine_note(c.subject) and query.matches(c.content, c.subject)
        ]
        if not matching:
            continue
        states = {
            s.contribution_id: s for s in record_store.list_contribution_states(scope_id=scope.id)
        }
        membership = summary_membership(scope.id, seed=False, **stores)
        for note in reversed(matching):  # newest first, as the record is shown
            state = _outside_memory(states.get(note.id), membership)
            if state is None:
                continue
            item = {
                "id": note.id,
                "kind": note.proposed_classification,
                "subject": note.subject,
                "text": note.content,
            }
            record.append(_result(query, scope, item, state=state, created_at=note.created_at))
    return {
        "query": query.text,
        "scope_id": scope_id,
        "held": held,
        "received": received,
        "record": record,
    }


def _marked(result: dict[str, Any]) -> str:
    text, at, out = result["snippet"], 0, []
    for start, end in result["marks"]:
        out += [text[at:start], "[", text[start:end], "]"]
        at = end
    return "".join([*out, text[at:]])


def format_search(report: dict[str, Any]) -> str:
    """*report* (what :func:`search` gives) as the text ``strata search`` prints: each match in
    square brackets."""
    groups = (
        ("Held", report["held"]),
        ("Received from other scopes", report["received"]),
        ("Only in the record: agents do not see these", report["record"]),
    )
    if not any(results for _, results in groups):
        return f"Nothing matches {report['query']!r}."
    lines: list[str] = []
    for title, results in groups:
        if not results:
            continue
        lines += [""] * bool(lines) + [f"{title} ({len(results)})"]
        for r in results:
            kind = r["kind"].replace("_", " ")
            where = f"  {r['scope_id']}  {kind}{'  ' + r['id'] if r['id'] else ''}"
            if "source_scope_id" in r:
                where += f"  from {r['source_scope_id']}"
            if "state" in r:
                where += f"  ({STATES[r['state']]})"
            lines += [where, f"    {r['subject'] + ': ' if r['subject'] else ''}{_marked(r)}"]
    return "\n".join(lines)
