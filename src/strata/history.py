"""#291, #281: what left memory, what happened to one item, and when a scope started.

Reads only. Every answer comes from rows the engine already wrote; where no row records a cause or
a date, the answer says so and never guesses."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from strata import memory_settings
from strata.memory_search import NOT_ADDED, NotAdded
from strata.note_status import summary_membership
from strata.record_store import UNKNOWN_SOURCE, read_as, standing, verdict_admits
from strata.summary_store import Directive, parse_rendered
from strata.supersedes import supersedes_ids

if TYPE_CHECKING:
    from strata.record_store import RecordStore
    from strata.summary_store import SummaryStore

_STAMP = "%Y-%m-%d %H:%M:%S"
#: the writes that name themselves; "rewrite" is a write that did not say what it did
_UNEXPLAINED = frozenset({"rewrite", "unexplained"})


class UnknownItem(LookupError):
    """No contribution or directive has this id."""


def parse_when(value: str | None, *, end_of_day: bool = False) -> str | None:
    """*value* (an ISO date or date-time) as the record's UTC stamp; ``None`` for no bound.
    A date alone covers the whole day. Raises :class:`ValueError` for anything else."""
    if value is None or not value.strip():
        return None
    text = value.strip()
    when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if when.tzinfo is not None:
        when = when.astimezone(UTC)
    if end_of_day and len(text) == 10:
        when = when.replace(hour=23, minute=59, second=59)
    return when.strftime(_STAMP)


def _stored_directive(
    record_store: RecordStore, scope_id: str, directive_id: str, version: int | None = None
) -> str | None:
    """The stored text of a directive that left: its retirement row, else the snapshot before the
    write that dropped it, else what was sent."""
    retirement = record_store.retirement_for_directive(directive_id, scope_id=scope_id)
    if retirement is not None:
        kept = record_store.retired_directive_json(retirement.id)
        if kept is not None:
            return Directive.model_validate_json(kept).content
    if version is not None:
        rendered = record_store.get_summary_snapshot(scope_id, version - 1)
        if rendered is not None:
            for directive in parse_rendered(rendered).directives:
                if directive.id == directive_id:
                    return directive.content
    sent = record_store.get_contribution(directive_id)
    return None if sent is None else sent.content


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n", text)
    return [p.strip() for p in parts if p.strip()]


def _words(sentence: str) -> set[str]:
    return set(re.findall(r"\w+", sentence.casefold()))


def closest_sentences(dropped: str, new: list[str], minimum: float) -> list[dict[str, str | None]]:
    """For each sentence of *dropped*, the most alike sentence of *new* (shared words, Dice), or
    ``None`` below *minimum*. It only picks a neighbour for the reader to compare: it never says
    the content survived (#227: a mechanical reworded/absent label was measured wrong about 4
    times in 10, on same-value subject swaps)."""
    out: list[dict[str, str | None]] = []
    for sentence in _sentences(dropped):
        words = _words(sentence)
        best, score = None, 0.0
        for candidate in new:
            other = _words(candidate)
            alike = 2 * len(words & other) / ((len(words) + len(other)) or 1)
            if alike > score:
                best, score = candidate, alike
        out.append({"text": sentence, "closest_new": best if score >= minimum else None})
    return out


def _new_sentences(record_store: RecordStore, scope_id: str, version: int) -> list[str]:
    """The sentences the write of *version* brought in; empty unless both its snapshot and the
    one before are kept."""
    after = record_store.get_summary_snapshot(scope_id, version)
    before = record_store.get_summary_snapshot(scope_id, version - 1)
    if after is None or before is None:
        return []
    old = set(_sentences(parse_rendered(before).context))
    return [s for s in _sentences(parse_rendered(after).context) if s not in old]


def removal_rows(
    record_store: RecordStore,
    scope_id: str | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list[dict[str, Any]]:
    """Which rows :func:`removals` has, in its order, without what is costly to read:
    :func:`with_text` completes one."""
    low, high = parse_when(since), parse_when(until, end_of_day=True)
    rows: list[dict[str, Any]] = [
        {
            "kind": "directive",
            "scope_id": drop.scope_id,
            "id": drop.directive_id,
            "rests_on": [drop.directive_id],
            "version": drop.summary_version,
            "removed_by": drop.path,
            "ref": drop.cause_id,
            "created_at": drop.created_at,
        }
        for drop in record_store.list_directive_drops(scope_id=scope_id)
    ]
    lines = record_store.list_removed_lines(scope_id=scope_id)
    rows += [
        {
            "kind": "context_line",
            "scope_id": line["scope_id"],
            "id": line["line_id"],
            "text": line["text"],
            "rests_on": line["rests_on"],
            "version": line["version"],
            "removed_by": line["removed_by"],
            "ref": line["ref"],
            "reason": line["reason"],
            "created_at": line["created_at"],
            "before_125": False,
        }
        for line in lines
    ]
    # A condense drop from before 1.25 has its cd_ row only. A write that has line rows is
    # listed by them, so its cd_ rows are the same drops again.
    by_lines = {(line["scope_id"], line["version"]) for line in lines}
    rows += [
        {
            "kind": "context_line",
            "scope_id": old.scope_id,
            "id": old.id,
            "text": None,  # the old row never recorded what left; the note may
            "rests_on": [old.contribution_id],  # have been only partly dropped
            "version": old.summary_version,
            "removed_by": "condense",
            "ref": None,
            "reason": None,
            "created_at": old.created_at,
            "before_125": True,
        }
        for old in record_store.list_condensation_drops(scope_id=scope_id)
        if (old.scope_id, old.summary_version) not in by_lines
    ]
    rows = [
        r
        for r in rows
        if (low is None or r["created_at"] >= low) and (high is None or r["created_at"] <= high)
    ]
    return sorted(rows, key=lambda r: (r["created_at"], r["scope_id"], r["version"]))


#: How far apart the rows of one act can be stamped.
_SAME_ACT_SECONDS = 60


def _retirements_by_drop(record_store: RecordStore, scope_id: str, directive_id: str) -> dict:
    """``{(drop's created_at, version): retirement}`` for a directive. With one retirement and one
    removal they belong together whatever their times."""
    retired = [
        r
        for r in record_store.list_retirements(scope_id=scope_id)
        if r.directive_id == directive_id
    ]
    drops = record_store.list_directive_drops(scope_id=scope_id, directive_id=directive_id)
    if len(retired) == 1 and len(drops) == 1:
        return {(drops[0].created_at, drops[0].summary_version): retired[0]}
    out = {}
    # newest first, one retirement to one removal: two in the same second keep their order
    for drop in reversed(drops):
        if drop.path not in ("retire", "lapse", "operator", "fulfils"):
            continue
        at = datetime.fromisoformat(drop.created_at)
        for n in range(len(retired) - 1, -1, -1):
            away = abs((datetime.fromisoformat(retired[n].created_at) - at).total_seconds())
            if away <= _SAME_ACT_SECONDS:
                out[(drop.created_at, drop.summary_version)] = retired.pop(n)
                break
    return out


class Replacements:
    """What replaced which directive, and the operator's reasons, for one answer: each scope's
    notes and the acts are read once, however many rows ask."""

    def __init__(self, record_store: RecordStore) -> None:
        self._store = record_store
        self._by_scope: dict[str, dict[str, list[tuple[Any, Any]]]] = {}
        self._acts: dict[str, list[dict[str, Any]]] | None = None
        self._retired: dict[tuple[str, str], dict[tuple[str, int], Any]] = {}

    def retirement_of(self, row: dict[str, Any]) -> Any:  # noqa: ANN401
        """The retirement that removed directive row *row*, or ``None``. A directive brought back
        and retired again has several: each removal takes the one of its own time."""
        key = (row["scope_id"], row["id"])
        if row["version"] is None:  # left before removals were recorded (1.25)
            return self._store.retirement_for_directive(row["id"], scope_id=row["scope_id"])
        matched = self._retired.get(key)
        if matched is None:
            matched = self._retired[key] = _retirements_by_drop(self._store, *key)
        return matched.get((row.get("created_at", row.get("at")), row["version"]))

    def superseding(self, scope_id: str, item_id: str) -> list[tuple[Any, Any]]:
        """``(contribution, judgment)`` of every admitted note that replaced *item_id*, oldest
        first: the ``superseded`` steps of its history."""
        replaced = self._by_scope.get(scope_id)
        if replaced is None:
            verdicts = {j.contribution_id: j for j in self._store.list_judgments(scope_id=scope_id)}
            replaced = self._by_scope[scope_id] = {}
            replaced_nothing = self._store.weaker_note_ids(scope_id)
            for note in self._store.list_contributions(scope_id=scope_id):
                verdict = verdicts.get(note.id)
                if note.id in replaced_nothing:
                    continue
                if verdict is not None and verdict_admits(verdict.decision):
                    for old in dict.fromkeys(supersedes_ids(note.supersedes)):
                        replaced.setdefault(old, []).append((note, verdict))
        return replaced.get(item_id, [])

    def reason(self, old_id: str, new_id: str) -> str | None:
        """The operator's reason for replacing *old_id* with *new_id*, kept with the act."""
        if self._acts is None:
            self._acts = {}
            for act in self._store.list_attention_acts():
                if act["action"] in ("replace_directive", "use_sent_text"):
                    for one in act["ids"]:
                        self._acts.setdefault(one, []).append(act)
        return next(
            (a["reason"] for a in reversed(self._acts.get(old_id, [])) if new_id in a["ids"]),
            None,
        )

    def of(self, row: dict[str, Any]) -> dict[str, Any] | None:
        """``{replaced_by, replaced_by_scope, reason}`` of a directive row that left by being
        replaced, else ``None``. The scope is the sender's (``operator`` for the operator). A
        note that replaced it gives no reason."""
        if row["removed_by"] in ("retire", "lapse"):
            return None
        notes = [note for note, _ in self.superseding(row["scope_id"], row["id"])]
        new_ids = [note.id for note in notes]
        if not new_ids:
            return None
        new_id = row["ref"] if row["ref"] in new_ids else new_ids[-1]
        return {
            "replaced_by": new_id,
            "replaced_by_scope": notes[new_ids.index(new_id)].contributor.scope_id,
            "reason": self.reason(row["id"], new_id),
        }


def with_text(
    row: dict[str, Any],
    record_store: RecordStore,
    minimum: float,
    replacements: Replacements | None = None,
) -> dict[str, Any]:
    """One of :func:`removal_rows` with the stored text and the reason of a directive, and with
    the closest new sentences of a context line: *minimum* is ``closest_sentence_min``. A caller
    with several rows passes one *replacements*."""
    if row["kind"] == "directive":
        replacements = replacements or Replacements(record_store)
        retirement = replacements.retirement_of(row)
        return {
            **row,
            "text": _stored_directive(record_store, row["scope_id"], row["id"], row["version"]),
            "reason": None if retirement is None else retirement.reason,
            "retirement_id": None if retirement is None else retirement.id,
            **(replacements.of(row) or {}),
        }
    text, more = row["text"], {}
    if row["before_125"]:
        note = record_store.get_contribution(row["rests_on"][0])
        text = "" if note is None else note.content
        more = {"note_text": text}
    new = _new_sentences(record_store, row["scope_id"], row["version"])
    return {**row, **more, "sentences": closest_sentences(text, new, minimum)}


def removals(
    record_store: RecordStore,
    scope_id: str | None = None,
    since: str | None = None,
    until: str | None = None,
    *,
    config_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Every directive and context line that left a summary and has a row, oldest first;
    fleet-wide when *scope_id* is ``None``."""
    minimum = memory_settings.read(config_path, memory_settings.CLOSEST_SENTENCE_MIN)
    replacements = Replacements(record_store)
    return [
        with_text(row, record_store, minimum, replacements)
        for row in removal_rows(record_store, scope_id, since, until)
    ]


def format_removal(row: dict[str, Any]) -> str:
    text = (
        f"text not recorded (before 1.25); the note as sent: {row['note_text']}"
        if row.get("before_125")
        else f"text: {row['text']}"
    )
    sources = ", ".join(i for i in row["rests_on"] if i != UNKNOWN_SOURCE) or "source not recorded"
    if row.get("replaced_by"):
        by = row["replaced_by_scope"]
        who = "you, the operator" if by == "operator" else f"an agent of {by}"
        how = f"replaced by {who}, with {row['replaced_by']}"
    else:
        how = f"removed by {row['removed_by']}" + (f" ({row['ref']})" if row["ref"] else "")
    return (
        f"{row['created_at']} {row['scope_id']} v{row['version']} {row['kind']} {row['id']} "
        + how
        + (f": {row['reason']}" if row["reason"] else "")
        + f"\n    rests on: {sources}\n    {text}"
        + "".join(
            f"\n    beside {s['text']!r}: {s['closest_new']!r}"
            for s in row.get("sentences", [])
            if s["closest_new"]
        )
    )


def history_of(
    item_id: str, *, record_store: RecordStore, summary_store: SummaryStore
) -> dict[str, Any]:
    """The ordered steps of one contribution or directive. ``complete`` is False when the item
    left memory and no act records why; that is a ``gap`` step. ``in_summary`` is ``None`` when
    the record cannot say."""
    sent = record_store.get_contribution(item_id)
    if sent is None:
        raise UnknownItem(item_id)
    scope_id = sent.scope_id
    steps: list[dict[str, Any]] = [
        {
            "step": "sent",
            "at": sent.created_at,
            "by": sent.contributor.scope_id,
            "text": sent.content,
            "classification": sent.proposed_classification,
        }
    ]

    def add(step: str, at: str | None, **facts: Any) -> None:  # noqa: ANN401
        steps.append({"step": step, "at": at, **facts})

    judgment = record_store.get_judgment(item_id)
    admitted = False
    if judgment is not None:
        admitted = standing(judgment.decision, judgment.disposition) is not None
        add(
            "judged",
            judgment.created_at,
            decision=judgment.decision,
            reason=judgment.notes,
            by=judgment.judged_by,
            disposition=judgment.disposition,
        )

    summary = summary_store.read(scope_id)
    current = {d.id: d for d in (summary.directives if summary is not None else [])}
    in_summary: bool | None = None
    if admitted:
        membership = summary_membership(  # opening a history writes nothing
            scope_id, record_store=record_store, summary_store=summary_store, seed=False
        )
        in_summary = membership.in_summary(
            item_id,
            read_as(judgment.decision, judgment.disposition),  # type: ignore[union-attr,arg-type]
        )

    directive_drops = record_store.list_directive_drops(scope_id=scope_id, directive_id=item_id)
    lines = record_store.list_removed_lines(scope_id=scope_id)
    line_drops = [line for line in lines if item_id in line["dropped_ids"]]

    # what was stored, when it is not what was sent
    stored: list[str] = []
    if admitted and standing(judgment.decision, judgment.disposition) == "directive":
        if item_id in current:
            stored = [current[item_id].content]
        else:
            version = directive_drops[0].summary_version if directive_drops else None
            text = _stored_directive(record_store, scope_id, item_id, version)
            stored = [text] if text is not None else []
    elif admitted:
        held = [
            r.text for r in record_store.current_context_lines(scope_id) if item_id in r.rests_on
        ]
        stored = held + [line["text"] for line in line_drops]
    for text in dict.fromkeys(stored):
        if text.strip() != sent.content.strip():
            add("stored", judgment.created_at, text=text)  # type: ignore[union-attr]

    for other, verdict in Replacements(record_store).superseding(scope_id, item_id):
        add("superseded", verdict.created_at, by=other.contributor.scope_id, ref=other.id)

    for retirement in record_store.list_retirements(scope_id=scope_id):
        if retirement.directive_id != item_id:
            continue
        add(
            "lapsed" if retirement.cause == "date_lapse" else "retired",
            retirement.created_at,
            by=retirement.retired_by,
            reason=retirement.reason,
            ref=retirement.id,
        )
        restored = record_store.restoration_of(retirement.id)
        if restored is not None:
            add("restored", restored[0], by=restored[1], ref=retirement.id)

    for drop in directive_drops:
        if drop.path in _UNEXPLAINED:
            add("gap", drop.created_at, reason="removed; nothing records why", ref=drop.id)
        else:
            add("dropped", drop.created_at, by=drop.path, ref=drop.cause_id)
    for line in line_drops:
        if line["removed_by"] in _UNEXPLAINED:
            add("gap", line["created_at"], reason="removed; nothing records why", ref=line["id"])
        else:
            add(
                "dropped",
                line["created_at"],
                by=line["removed_by"],
                ref=line["ref"],
                reason=line["reason"],
            )

    for act in record_store.list_attention_acts(item_id):
        add("operator_action", act["at"], by=act["actor"], action=act["action"],
            reason=act["reason"])  # fmt: skip

    left = {"superseded", "retired", "lapsed", "dropped", "gap"}
    if in_summary is False and not left & {s["step"] for s in steps}:
        never = NotAdded(scope_id, record_store=record_store, summary_store=summary_store)
        said = never.of(sent, judgment, membership)
        if said is None:
            add("gap", None, reason="not in the summary; nothing records when it left or why")
        else:  # it never got in: the closing line, and nothing is missing from the record
            add("not_added", judgment.created_at, reason=f"{NOT_ADDED} {said}".strip(), note=said)

    for outcome in record_store.list_acting_on(item_id):
        add("outcome", outcome.created_at, by=outcome.contributor.scope_id, ref=outcome.id,
            text=outcome.content)  # fmt: skip

    # oldest first; a step with no date goes last, and ties keep the order above
    steps.sort(key=lambda s: (s["at"] is None, s["at"] or ""))
    return {
        "id": item_id,
        "scope_id": scope_id,
        "in_summary": in_summary,
        "complete": not any(s["step"] == "gap" for s in steps),
        "steps": steps,
    }


def format_history(history: dict[str, Any]) -> str:
    lines = [f"{history['id']} ({history['scope_id']})"]
    for step in history["steps"]:
        keys = ("action", "decision", "by", "ref")
        facts = [f"{k} {step[k]}" for k in keys if step.get(k)]
        lines.append(f"  {step['at'] or 'no date'}  {step['step']}  {', '.join(facts)}".rstrip())
        for key in ("text", "reason"):
            if step.get(key):
                lines.append(f"      {key}: {step[key]}")
    if not history["complete"]:
        lines.append("  Incomplete: part of this history was not recorded.")
    return "\n".join(lines)


def scope_starts(record_store: RecordStore, fleet: Any) -> list[dict[str, Any]]:  # noqa: ANN401
    """When each scope of the fleet started: the fleet change that added it, else its first
    note's date (``source`` says which); both ``None`` for a scope with neither."""
    added: dict[str, str] = {}
    for act in record_store.list_fleet_structure_acts():
        if act.change_type != "add_scope":
            continue
        for scope_id, after in act.after_topology.items():
            if after is not None and act.before_topology.get(scope_id) is None:
                added[scope_id] = act.created_at  # acts are oldest first: the latest add wins
    out = []
    for scope in fleet.scopes:
        if scope.id in added:
            started, source = added[scope.id], "fleet change"
        else:
            started = record_store.first_contribution_at(scope.id)
            source = "first note" if started else None
        out.append({"scope_id": scope.id, "started_at": started, "source": source})
    return out
