"""#302: a clear correction of one of the scope's own rules replaces it.

The act is the bound session's note; the judge only says which rule it is about. The engine checks
that the rule is the scope's own current one and keeps the sender's words."""

from __future__ import annotations

import re
from collections.abc import Sequence

#: ``retirements.retired_by`` of a rule replaced by a correction; a supersession, not forgetting
CORRECTION_RETIRED_BY = "judge-named-correction"
#: opens the engine's note on the judgment that replaced a rule
NOTE_OPENER = "[Correction of "

UNSPECIFIED_REASON = (
    "This changes a rule without saying which or what. Resubmit with supersedes=[id] naming the "
    "rule."
)

PROMPT_LINE = (
    "\n\nA note that presents itself as a change to one of this scope's own rules is a "
    "correction: fill `correction`. When exactly one rule fits and the new value is clear, admit "
    "the note as a directive and answer status 'one' with that rule's id; the engine replaces the "
    "rule. Use 'unspecified' only when the note presents itself as a change without saying which "
    "rule or what; an ordinary new fact is null."
)

_DESCRIPTION = (
    "Set only when this contribution presents itself as a change to one of the scope's own "
    "rules. status 'one': it states a new value for exactly one of them and makes unmistakable "
    "which. 'several': two or more fit. 'unspecified': it presents itself as a change to a rule "
    "without saying which or what. Null otherwise: an ordinary new fact or rule, a change that "
    "matches no rule shown here, or a change to an inherited or operator rule."
)


def field(own_ids: Sequence[str]) -> dict:
    """The verdict tool's ``correction`` field."""
    return {
        "type": ["object", "null"],
        "properties": {
            "status": {"type": "string", "enum": ["one", "several", "unspecified"]},
            "ids": {"type": "array", "items": {"type": "string", "enum": list(own_ids)}},
        },
        "required": ["status", "ids"],
        "description": _DESCRIPTION,
    }


def answer(raw: object) -> dict | None:
    """The judge's answer, or ``None`` when it sent none or a shape the engine can't read."""
    if not isinstance(raw, dict) or raw.get("status") not in ("one", "several", "unspecified"):
        return None
    ids = raw.get("ids")
    ids = [i for i in ids if isinstance(i, str)] if isinstance(ids, list) else []
    return {"status": raw["status"], "ids": list(dict.fromkeys(ids))}


_LABEL_RE = re.compile(r"\A\s*correction\s*:\s*", re.IGNORECASE)


def stored_text(content: str) -> str:
    """The sender's text, without a leading "Correction:" label."""
    return _LABEL_RE.sub("", content)


# -- the two guards, in shadow: recorded, never acted on ------------------------------------------

_OLD_VALUE_RE = re.compile(
    r"\b(?:not|instead of|was)\s+(?:the\s+|a\s+|an\s+)?([\w:.%€$£-]*\d[\w:.%€$£-]*|\w+)",
    re.IGNORECASE,
)
_STOP = frozenset(
    (
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "at",
        "for",
        "by",
        "with",
        "is",
        "are",
        "be",
        "before",
        "after",
        "not",
        "no",
        "now",
        "every",
        "all",
        "any",
        "must",
        "should",
        "may",
        "will",
        "can",
        "it",
        "its",
        "this",
        "that",
        "these",
        "those",
        "correction",
    )
)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.casefold()) if w not in _STOP and len(w) > 1}


def shadow_guards(note: str, rule: str) -> dict[str, str]:
    """What the old-value and subject guards would have done: ``pass``, ``stop``, or ``n/a`` when
    the note names no old value."""
    old = [v.rstrip(".").casefold() for v in _OLD_VALUE_RE.findall(stored_text(note))]
    held = " ".join(rule.split()).casefold()
    return {
        "old_value": "n/a" if not old else ("pass" if any(v in held for v in old) else "stop"),
        "subject": "pass" if _words(stored_text(note)) & _words(rule) else "stop",
    }
