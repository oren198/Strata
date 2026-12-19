"""Condense first (1.24 slice 2c): when a scope's context is over its word budget, a call of its own
shortens it BEFORE a contribution is judged, so the verdict is never asked to do both jobs.

This module holds the pure parts: the tool, the prompt, the message the judge is shown, the named
failures and the checks on the answer. The orchestration (reads, writes, rows) is in
:mod:`strata.app`, which owns the scope lock.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field

from strata.lineage import LineageEntry, context_lines, validate_lineage

CONDENSE_TOOL_NAME = "submit_condensed_context"

#: Pinned wording (the philosopher reads it): what a condense keeps, what may go, what it must say.
CONDENSE_SYSTEM_PROMPT = """\
You condense one scope's context. You are given its context lines, the admitted notes those lines \
rest on (each by id), and a word budget. Rewrite the context so that it fits within the budget.

Rules:
- Keep the current state of each topic. A status that a later line supersedes may go.
- Corrections, retirement notices and withdrawal notices must stay.
- A kept claim keeps its source ("per X") verbatim.
- Fit within the budget: the result must be at most the budget in words.
- List what you dropped: every note id whose content no longer appears goes in `dropped_note_ids`.
- For every line of your result, give the ids of the notes it rests on in `context_lineage`.
- Add nothing that is not already in the context or the notes. You are shown no directives and no \
new contribution; do not invent either.

Call `submit_condensed_context` exactly once."""

CONDENSE_TOOL: dict = {
    "name": CONDENSE_TOOL_NAME,
    "description": (
        "Submit the condensed context: the shortened text, which notes each line rests on, which "
        "notes you dropped, and why."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "new_context": {
                "type": "string",
                "description": "The condensed context, one claim per line, within the budget.",
            },
            "context_lineage": {
                "type": "array",
                "description": "For each line of new_context, the ids of the notes it rests on.",
                "items": {
                    "type": "object",
                    "properties": {
                        "line": {"type": "integer", "description": "1-based line number."},
                        "sources": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["line", "sources"],
                },
            },
            "dropped_note_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Ids of the notes whose content no longer appears.",
            },
            "reasoning": {"type": "string", "description": "What you kept, what went and why."},
        },
        "required": ["new_context", "context_lineage", "dropped_note_ids", "reasoning"],
    },
}


class CondenseFailed(Exception):
    """A condense did not pass its checks: nothing was written, and the verdict is skipped. *cause*
    names the failure (``CondenseOverBudget``, ``CondenseBadLineage``, ``ContextLossHold``,
    ``CondenseUnreadable``, or the class of the error the call raised)."""

    def __init__(self, cause: str, detail: str, *, extra: Mapping[str, object] | None = None):
        self.cause = cause
        self.detail = detail
        self.extra = dict(extra or {})
        super().__init__(f"{cause}: {detail}")


@dataclass(frozen=True)
class CondenseAnswer:
    new_context: str
    lineage: list[LineageEntry]
    raw_lineage: list
    dropped: list[str]
    reasoning: str
    words: int = field(default=0)


def words_of(text: str | None) -> int:
    return len((text or "").split())


def build_user_message(
    *,
    context: str,
    budget: int,
    notes: Sequence[tuple[str, str]],
    line_sources: Mapping[int, Sequence[str]] | None = None,
) -> str:
    """The input: the context lines (with their stored sources, when there are any), the notes
    they rest on by id, and the budget. No directives, no contribution."""
    lines = []
    for n, line in enumerate(context_lines(context), start=1):
        sources = list((line_sources or {}).get(n, ()))
        suffix = f"  [from: {', '.join(sources)}]" if sources else ""
        lines.append(f"{n}. {line}{suffix}")
    listing = "\n".join(f"- {note_id}: {content}" for note_id, content in notes) or "(none)"
    return (
        f"WORD BUDGET: {budget} words. The context is now {words_of(context)} words.\n\n"
        f"CONTEXT LINES:\n" + "\n".join(lines) + f"\n\nNOTES THE CONTEXT RESTS ON:\n{listing}\n\n"
        "Call `submit_condensed_context` exactly once."
    )


def overage_message(answer: Mapping[str, object], budget: int) -> str | None:
    """The one retry's text when the answer is over the budget, else ``None``."""
    new_context = answer.get("new_context")
    if not isinstance(new_context, str):
        return None
    n = words_of(new_context)
    if n <= budget:
        return None
    return (
        f"Your result is {n} words; the budget is {budget}; shorten to {budget}. Keep the "
        "corrections and notices, keep each kept claim's source, and list what you dropped."
    )


def parse_answer(
    answer: Mapping[str, object],
    *,
    budget: int,
    allowed_ids: Collection[str],
    foreign=lambda _id: False,  # noqa: ANN001
) -> CondenseAnswer:
    """Check the answer; raise :class:`CondenseFailed` with the named cause, else return it."""
    new_context = answer.get("new_context")
    if not isinstance(new_context, str) or not new_context.strip():
        raise CondenseFailed("CondenseUnreadable", "the answer carried no context text")
    n = words_of(new_context)
    if n > budget:
        raise CondenseFailed(
            "CondenseOverBudget",
            f"the result is {n} words after one retry; the budget is {budget}",
            extra={"new_words": n},
        )
    raw = answer.get("context_lineage")
    entries, reason = validate_lineage(raw, new_context, allowed_ids=allowed_ids, foreign=foreign)
    if entries is None:
        raise CondenseFailed("CondenseBadLineage", f"the lineage is not valid ({reason})")
    dropped_raw = answer.get("dropped_note_ids")
    if dropped_raw is None:
        dropped_raw = []
    if not isinstance(dropped_raw, list) or not all(isinstance(d, str) for d in dropped_raw):
        raise CondenseFailed("CondenseBadLineage", "dropped_note_ids is not a list of ids")
    unknown = [d for d in dropped_raw if d not in set(allowed_ids)]
    if unknown:
        raise CondenseFailed(
            "CondenseBadLineage",
            f"dropped_note_ids names notes that are not admitted notes of this scope: {unknown}",
        )
    return CondenseAnswer(
        new_context=new_context,
        lineage=entries,
        raw_lineage=list(raw) if isinstance(raw, list) else [],
        dropped=list(dict.fromkeys(dropped_raw)),
        reasoning=str(answer.get("reasoning") or ""),
        words=n,
    )
