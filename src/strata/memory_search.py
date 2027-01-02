"""Search the memory: what scopes hold, what they read from others, and what is only on record.

Text matching only: no ranking, no model and no judge call. Each group gives its newest results
and says how many there are in all."""

from __future__ import annotations

import re
from functools import cached_property, partial
from typing import TYPE_CHECKING, Any

from strata.health import parse_at
from strata.note_status import SummaryMembership, summary_membership
from strata.operator import read_operator_layer
from strata.perspective import compose_perspective
from strata.publication import read_publication
from strata.record_store import is_engine_note, is_refresh_notice, read_as
from strata.scope_manager import ADMIT_ALREADY_HELD_NOTE
from strata.scope_reads import CachedSummaries, UnknownScope, knowledge, newest_note_at

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from strata.fleet_config import FleetConfig, Scope
    from strata.record_store import Contribution, ContributionState, Judgment, RecordStore
    from strata.summary_store import SummaryStore

#: A shorter query would match nearly everything, and a longer one is a pasted text.
MIN_QUERY_LENGTH = 2
MAX_QUERY_LENGTH = 200

#: How many results each group gives, unless asked for another number up to the most.
DEFAULT_LIMIT = 100
MAX_LIMIT = 500

#: How much text a snippet shows on each side of the first match.
_AROUND = 80


class SearchRefused(ValueError):  # noqa: N818
    """What was asked for can't be searched for; the message says what can."""


class QueryTooShort(SearchRefused):
    """The query has fewer than :data:`MIN_QUERY_LENGTH` characters."""

    def __init__(self) -> None:
        super().__init__(f"Type at least {MIN_QUERY_LENGTH} characters to search for.")


class QueryTooLong(SearchRefused):
    """The query has more than :data:`MAX_QUERY_LENGTH` characters."""

    def __init__(self) -> None:
        super().__init__(f"Search for {MAX_QUERY_LENGTH} characters or fewer.")


class LimitOutOfRange(SearchRefused):
    """The limit is not from 1 to :data:`MAX_LIMIT`."""

    def __init__(self) -> None:
        super().__init__(f"The limit is a number from 1 to {MAX_LIMIT}.")


class Query:
    """What to look for, ignoring case: the whole query as written, or each of its words.

    A text matches when it holds the query as one piece (any run of spaces counts as one), or when
    every word of the query is somewhere in it. A word also matches inside a longer word."""

    def __init__(self, text: str) -> None:
        words = text.split()
        self.text = " ".join(words)
        if len(self.text) < MIN_QUERY_LENGTH:
            raise QueryTooShort()
        if len(self.text) > MAX_QUERY_LENGTH:
            raise QueryTooLong()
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
    """One result: *item* has ``id``, ``kind``, ``subject``, ``text`` and ``created_at``."""
    return {
        "scope_id": scope.id,
        "scope": scope.name,
        "id": item["id"],
        "kind": item["kind"],
        "subject": item["subject"],
        "subject_marks": query.marks(item["subject"]),
        **query.snippet(item["text"]),
        "created_at": item["created_at"],
        **more,
    }


def _newest(
    matches: list[tuple[str | None, Callable[[], dict[str, Any]]]], limit: int
) -> list[dict[str, Any]]:
    """The *limit* newest of *matches*, each its date and how to make its result. Matches of the
    same second keep their order, and what has no date comes last."""

    def at(match: tuple[str | None, Any]) -> tuple[bool, str]:
        try:  # the record and the memory files write the same moment in different forms
            return True, parse_at(match[0] or "").isoformat()
        except ValueError:
            return False, ""

    return [result() for _, result in sorted(matches, key=at, reverse=True)[:limit]]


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
                    "created_at": item.get("created_at"),
                    "rests_on": item.get("rests_on", []),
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
                    "created_at": item.get("published_at") or item["created_at"],
                },
            )


def outside_memory(state: ContributionState | None, membership: SummaryMembership) -> str | None:
    """The state of a contribution that agents don't read, or ``None`` when it is in memory."""
    if state is None or state.state == "pending":
        return "waiting"
    if state.state == "judge_failed":
        return "judge_failed"
    if state.state == "dismissed":
        return "dismissed"
    if state.disposition in ("held", "rejected", "lapsed"):
        return state.disposition
    if not state.accepted or state.decision is None:
        return "declined"
    in_summary = membership.in_summary(
        state.contribution_id, read_as(state.decision, state.disposition)
    )
    if in_summary is None:
        return "not_known"  # accepted, and the record can't say whether a line rests on it
    return None if in_summary else "no_longer_held"


#: The label of an accepted note that was allowed to store nothing, and so never got in (1.26).
NOT_ADDED = "Accepted; nothing was added to memory."
#: The first version that records what leaves a summary.
_WRITES_DROPS = (1, 25, 0)
#: The engine's note on an admit whose text memory already had, and where it had it.
_ALREADY_HELD = re.compile(
    r"\[" + re.escape(ADMIT_ALREADY_HELD_NOTE.split("{")[0]) + r"(directive [^\]\s]+|\".*?\")\.\]",
    re.DOTALL,
)
_NOTICE_STATES = ("open", "dismissed", "resubmitted", "acted")


class NotAdded:
    """Which accepted notes of one scope never got into memory, as against left it. Only three
    kinds of admit may store nothing: a report on an item (``acted_on``), a text memory already
    had, and one filed as ``not_stored``. Any other missing note keeps the words of a removal, as
    does one the record can't vouch for. Reads only."""

    def __init__(
        self, scope_id: str, *, record_store: RecordStore, summary_store: SummaryStore
    ) -> None:
        self._scope_id = scope_id
        self._store = record_store
        self._summaries = summary_store

    def of(
        self, note: Contribution, judgment: Judgment | None, membership: SummaryMembership
    ) -> str | None:
        """What to say beside :data:`NOT_ADDED` (empty when the label says it all), or ``None``
        when *note* is not such a note."""
        if judgment is None or judgment.decision != "accept_as_context":
            return None
        if judgment.disposition not in (None, "approved"):
            return None
        if membership.in_summary(note.id, judgment.decision) is not False:
            return None
        said = self._kind(note, judgment)
        if said is None or note.id in self._dropped or not self._recorded(judgment):
            return None
        return said if self._in_step else None

    def _kind(self, note: Contribution, judgment: Judgment) -> str | None:
        target = note.acted_on or note.acted_on_operator_item
        if target:
            return f"It reports on {target}."
        held = _ALREADY_HELD.search(judgment.notes or "")
        if held:
            return f"Already held: {held.group(1)}."
        filed = self._store.list_pending_notices(
            scope_id=note.contributor.scope_id, states=_NOTICE_STATES
        )
        return (
            ""
            if any(n.kind == "not_stored" and n.contribution_id == note.id for n in filed)
            else None
        )

    @cached_property
    def _dropped(self) -> set[str]:
        lines = self._store.list_context_line_drops(scope_id=self._scope_id)
        out = {i for line in lines for i in (*line["dropped_ids"], *line["rests_on"])}
        return out | {
            d.contribution_id for d in self._store.list_condensation_drops(scope_id=self._scope_id)
        }

    def _recorded(self, judgment: Judgment) -> bool:
        """Judged by an engine that writes drop rows: after the first such version opened this
        store."""
        since = [
            seen
            for version, seen in self._store.engine_versions_seen()
            if tuple(int(n) for n in re.findall(r"\d+", version)[:3]) >= _WRITES_DROPS
        ]
        return bool(since) and parse_at(judgment.created_at) >= min(parse_at(s) for s in since)

    @cached_property
    def _in_step(self) -> bool:
        """The stored lines of the current summary are the file's lines. They are not after a
        hand edit or a write whose lines were lost, and then nothing vouches for a removal row."""
        summary = self._summaries.read(self._scope_id)
        if summary is None:
            return not self._store.current_context_lines(self._scope_id)
        rows = [r.text for r in self._store.context_lines_at(self._scope_id, summary.version)]
        if summary.context:
            return rows == summary.context.split("\n")
        return rows == [""] or not self._store.current_context_lines(self._scope_id)


#: What each state of a result in ``record`` means, as the command prints it.
STATES = {
    "waiting": "waiting for the judge",
    "judge_failed": "the judge failed on it",
    "held": "held for the operator",
    "rejected": "rejected by the operator",
    "lapsed": "lapsed before it was decided",
    "declined": "declined",
    "dismissed": "closed unjudged",
    "no_longer_held": "accepted, no longer in memory",
    "not_added": NOT_ADDED,
    "not_known": "accepted, the record can't say whether it is still in memory",
}


def search(
    q: str,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    scope_id: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """What matches *q*, in every active scope or only in *scope_id*, as three groups:

    - ``held``: a scope's own directives and context lines;
    - ``received``: what a scope reads from others, each with its ``source_scope_id``: inherited
      directives, the operator's directives and publications. Something that several scopes read
      is a result for each of them;
    - ``record``: contributions that are not in memory, each with its ``state``
      (:data:`STATES`).

    A subject is searched like the text. ``marks`` says where the match is in ``snippet``.

    Each group gives its newest *limit* results, by ``created_at``, and ``counts`` says how many
    each has in all. A context line is as new as the newest note it rests on, and has no date when
    no note is known.

    Raises:
        SearchRefused: *q* is too short or too long, or *limit* is out of range.
        UnknownScope: *scope_id* is not in the fleet."""
    query = Query(q)
    if not 1 <= limit <= MAX_LIMIT:
        raise LimitOutOfRange()
    if scope_id is None:
        scopes = fleet.active_scopes()
    else:
        only = fleet.get_scope(scope_id)
        if only is None:
            raise UnknownScope(scope_id)
        scopes = [only]
    summaries = CachedSummaries(summary_store)
    names = {s.id: s.name for s in fleet.scopes}
    found: dict[str, list[tuple[str | None, Callable[[], dict[str, Any]]]]] = {
        "held": [],
        "received": [],
        "record": [],
    }

    def add(group: str, scope: Scope, item: dict[str, Any], **more: Any) -> None:
        found[group].append((item["created_at"], partial(_result, query, scope, item, **more)))

    stores: dict[str, Any] = {"record_store": record_store, "summary_store": summaries}
    for scope in scopes:
        for item in _held(scope, fleet=fleet, **stores):
            if query.matches(item["text"], item["subject"]):
                if item["kind"] == "context":
                    item["created_at"] = newest_note_at(item["rests_on"], record_store)
                add("held", scope, item)
        for source, item in _received(scope, fleet, summaries):
            if query.matches(item["text"], item["subject"]):
                origin = {"source_scope_id": source, "source_scope": names.get(source, source)}
                add("received", scope, item, **origin)
        matching = [
            c
            for c in record_store.list_contributions(scope_id=scope.id)
            if not (is_engine_note(c.subject) or is_refresh_notice(c.subject))
            and query.matches(c.content, c.subject)
        ]
        if not matching:
            continue
        states = {
            s.contribution_id: s for s in record_store.list_contribution_states(scope_id=scope.id)
        }
        membership = summary_membership(scope.id, seed=False, **stores)
        judged = {j.contribution_id: j for j in record_store.list_judgments(scope_id=scope.id)}
        never = NotAdded(scope.id, **stores)
        for note in reversed(matching):  # of one second, the note that came last is first
            state = outside_memory(states.get(note.id), membership)
            if state is None:
                continue
            said = None
            if state == "no_longer_held":
                said = never.of(note, judged.get(note.id), membership)
            item = {
                "id": note.id,
                "kind": note.proposed_classification,
                "subject": note.subject,
                "text": note.content,
                "created_at": note.created_at,
            }
            if said is None:
                add("record", scope, item, state=state)
            else:
                add("record", scope, item, state="not_added", state_note=said)
    return {
        "query": query.text,
        "scope_id": scope_id,
        "limit": limit,
        "counts": {group: len(matches) for group, matches in found.items()},
        **{group: _newest(matches, limit) for group, matches in found.items()},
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
        ("Held", "held"),
        ("Received from other scopes", "received"),
        ("Only in the record: agents do not see these", "record"),
    )
    if not any(report["counts"].values()):
        return f"Nothing matches {report['query']!r}."
    lines: list[str] = []
    for title, group in groups:
        results, count = report[group], report["counts"][group]
        if not results:
            continue
        cut = f"the newest {len(results)} of " if len(results) < count else ""
        lines += [""] * bool(lines) + [f"{title} ({cut}{count})"]
        for r in results:
            kind = r["kind"].replace("_", " ")
            where = f"  {r['scope_id']}  {kind}{'  ' + r['id'] if r['id'] else ''}"
            if "source_scope_id" in r:
                where += f"  from {r['source_scope_id']}"
            if "state" in r:
                said = " ".join(filter(None, (STATES[r["state"]], r.get("state_note"))))
                where += f"  ({said})"
            lines += [where, f"    {r['subject'] + ': ' if r['subject'] else ''}{_marked(r)}"]
    return "\n".join(lines)
