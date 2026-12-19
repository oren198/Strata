"""Condense first (1.24 slice 2c): when a scope's context is over its word budget, a call of its own
shortens it BEFORE a contribution is judged, so the verdict is never asked to do both jobs.

This module holds the pure parts: the tool, the prompt, the message the judge is shown, the named
failures and the checks on the answer. The orchestration (reads, writes, rows) is in
:mod:`strata.app`, which owns the scope lock.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field

from strata.lineage import LineageEntry, context_lines, validate_lineage

CONDENSE_TOOL_NAME = "submit_condensed_context"

#: Pinned wording (the philosopher reads it): what a condense keeps, what may go, what it must say.
CONDENSE_SYSTEM_PROMPT = """\
You condense one scope's context. You are given its context lines, the admitted notes those lines \
rest on (each by id), and a word budget. Rewrite the context so that it fits within the budget.

Rules:
- Keep the current state of each topic. A status line that a later status on the same topic \
supersedes is removed.
- Every line that records a correction, retirement or withdrawal is copied VERBATIM, word for word.
- A kept claim keeps its source ("per X") verbatim.
- Fit the target: the result must be at most the target in words (the target is below the budget, \
so a miscount of a few words still fits).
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
    warnings: list[str] = field(default_factory=list)
    partial: bool = False


def target_words(budget: int, ratio: float) -> int:
    """The size the condense is asked for: *ratio* of the budget, at least one word, never above
    the budget."""
    return max(1, min(budget, int(budget * ratio)))


def words_of(text: str | None) -> int:
    return len((text or "").split())


_LABEL = re.compile(r"^\s*L?\d+[.:)]?\s+")


def _bare(line: str) -> str:
    """A context line without a leading ``L41 `` / ``41. `` label, whitespace collapsed."""
    return " ".join(_LABEL.sub("", line, count=1).split())


def notice_lines(old_context: str | None, markers: Sequence[str]) -> list[str]:
    """The old context lines that contain a notice marker (case-insensitive, whole words or
    phrases), as written. A HEURISTIC lexicon, not a classifier: a false match only keeps a line."""
    words = [m.strip() for m in markers if m and m.strip()]
    if not words:
        return []
    pattern = re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(w) for w in words) + r")(?!\w)", re.IGNORECASE
    )
    return [ln for ln in context_lines(old_context) if pattern.search(_bare(ln))]


def missing_notices(required: Sequence[str], new_context: str | None) -> list[str]:
    """The *required* lines that do not appear verbatim (label and whitespace aside) in the new
    context."""
    haystack = " ".join((new_context or "").split())
    return [ln for ln in required if _bare(ln) not in haystack]


def missing_message(missing: Sequence[str]) -> str:
    listing = "\n".join(f"- {_bare(ln)}" for ln in missing)
    return (
        "These lines record a correction, retirement or withdrawal and are missing from your "
        "result. Copy each one VERBATIM into the new context:\n" + listing
    )


def build_user_message(
    *,
    context: str,
    budget: int,
    notes: Sequence[tuple[str, str]],
    line_sources: Mapping[int, Sequence[str]] | None = None,
    target: int | None = None,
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
        f"WORD BUDGET: {budget} words. TARGET: at most {target or budget} words. "
        f"The context is now {words_of(context)} words.\n\n"
        f"CONTEXT LINES:\n" + "\n".join(lines) + f"\n\nNOTES THE CONTEXT RESTS ON:\n{listing}\n\n"
        "Call `submit_condensed_context` exactly once."
    )


def overage_message(
    answer: Mapping[str, object],
    budget: int,
    required: Sequence[str] = (),
    target: int | None = None,
) -> str | None:
    """The one retry's text: the overage and/or the notice lines the answer left out, else
    ``None``."""
    new_context = answer.get("new_context")
    if not isinstance(new_context, str):
        return None
    n = words_of(new_context)
    parts = []
    if n > budget:
        parts.append(
            f"Your result is {n} words by our count; the budget is {budget}; rewrite to at most "
            f"{target or budget}. Keep the corrections and notices, keep each kept claim's "
            "source, and list what you dropped."
        )
    missing = missing_notices(required, new_context)
    if missing:
        parts.append(missing_message(missing))
    return "\n\n".join(parts) or None


def is_partial_progress(old_words: int | None, new_words: int, min_shrink: float | None) -> bool:
    """A result still over budget counts as progress when it is smaller than the old context by at
    least *min_shrink* (a fraction)."""
    if not old_words or min_shrink is None or new_words >= old_words:
        return False
    return new_words <= old_words * (1.0 - min_shrink)


def _drop_unknown_sources(
    raw: object,
    allowed_ids: Collection[str],
    foreign,  # noqa: ANN001
) -> tuple[object, list[str]]:
    """Remove ids that are no note of any scope from the lineage (the model cited ids the items do
    not have), with one warning each. Any other defect is left for ``validate_lineage`` to name."""
    if not isinstance(raw, list):
        return raw, []
    allowed = set(allowed_ids)
    warnings: list[str] = []
    cleaned: list[object] = []
    for item in raw:
        sources = item.get("sources") if isinstance(item, Mapping) else None
        if isinstance(sources, list) and all(isinstance(s, str) for s in sources):
            keep = [s for s in sources if s in allowed or foreign(s)]
            for s in sources:
                if s not in keep:
                    warnings.append(f"line {item.get('line')}: unknown source id {s} dropped")
            cleaned.append({**item, "sources": keep})
        else:
            cleaned.append(item)
    return cleaned, warnings


def parse_answer(
    answer: Mapping[str, object],
    *,
    budget: int,
    allowed_ids: Collection[str],
    foreign=lambda _id: False,  # noqa: ANN001
    old_words: int | None = None,
    min_shrink: float | None = None,
) -> CondenseAnswer:
    """Check the answer; raise :class:`CondenseFailed` with the named cause, else return it."""
    new_context = answer.get("new_context")
    if not isinstance(new_context, str) or not new_context.strip():
        raise CondenseFailed("CondenseUnreadable", "the answer carried no context text")
    n = words_of(new_context)
    partial = False
    if n > budget:
        if not is_partial_progress(old_words, n, min_shrink):
            raise CondenseFailed(
                "CondenseOverBudget",
                f"the result is {n} words after one retry; the budget is {budget}",
                extra={"new_words": n},
            )
        partial = True
    raw, warnings = _drop_unknown_sources(answer.get("context_lineage"), allowed_ids, foreign)
    entries, reason = validate_lineage(raw, new_context, allowed_ids=allowed_ids, foreign=foreign)
    if entries is None:
        raise CondenseFailed("CondenseBadLineage", f"the lineage is not valid ({reason})")
    dropped_raw = answer.get("dropped_note_ids")
    if dropped_raw is None:
        dropped_raw = []
    if not isinstance(dropped_raw, list) or not all(isinstance(d, str) for d in dropped_raw):
        raise CondenseFailed("CondenseBadLineage", "dropped_note_ids is not a list of ids")
    known = set(allowed_ids)
    for d in dropped_raw:
        if d not in known:  # the model listed a line label or an invented id: ignored, recorded
            warnings.append(f"dropped_note_ids: unknown id {d} ignored")
    dropped_raw = [d for d in dropped_raw if d in known]
    return CondenseAnswer(
        new_context=new_context,
        lineage=entries,
        raw_lineage=list(raw) if isinstance(raw, list) else [],
        dropped=list(dict.fromkeys(dropped_raw)),
        reasoning=str(answer.get("reasoning") or ""),
        words=n,
        warnings=warnings,
        partial=partial,
    )
