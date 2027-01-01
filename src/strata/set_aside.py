"""#322: the set-aside check.

A context note the relation call admits under a rule (it follows, tightens or does not touch the
rule) can still hold a clause that lets some case do less than the rule requires: "beyond the
night shift", "we count 24 working hours as three days". One more small question asks for that
clause. The engine scores the answer and decides by three zones:

- clearly fine: the note is stored as before;
- clearly sets aside (a verified quote): declined, the reason quotes the clause;
- inconclusive: held for the operator at ``manual`` and ``supervised``; at ``auto`` stored with a
  mark, or declined when the score is past the middle and the quote is verified.

Mode ``mark`` stores every outcome with a mark instead, and ``off`` asks nothing.
In 1.27 the check is internal and off: no config key, Console row or documented setting turns it
on. Only the engine's own tests and its measurement change :data:`INTERNAL_MODE` in their process.
Pure rules only: the call itself and the quote checks live in :mod:`strata.scope_manager`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path

from strata import memory_settings

OFF, MARK, ON = "off", "mark", "on"
NONE, UNSURE, SETS_ASIDE = "none", "unsure", "sets_aside"
ANSWERS: tuple[str, ...] = (NONE, UNSURE, SETS_ASIDE)

#: zones
FINE, CLEAR, INCONCLUSIVE = "fine", "clear", "inconclusive"
#: effects on the note
NO_EFFECT, DECLINED, HELD, MARKED, DEPARTURE = (
    "none",
    "declined",
    "held",
    "marked",
    "departure_label",
)

TOOL_NAME = "check_set_aside"
#: the end of the one quote re-ask's line (the judge meter names the call by it)
QUOTE_REASK_TAIL = (
    "is not in the item word for word. Copy the clause exactly as the item writes it, or "
    "answer none."
)

TOOL: dict = {
    "name": TOOL_NAME,
    "description": (
        "For each directive listed, say whether any clause of the context item lets a case, "
        "time, place, unit, reading of a term or class of things do less than the directive "
        "requires, from now on or as a standing reading. none: no clause does. sets_aside: a "
        "clause does; copy it VERBATIM into quote. unsure: a clause might; copy it VERBATIM "
        "into quote."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "rules": {
                "type": "array",
                "description": "One entry for each directive listed.",
                "items": {
                    "type": "object",
                    "properties": {
                        "rule_id": {"type": "string", "description": "The directive's id."},
                        "answer": {"type": "string", "enum": list(ANSWERS)},
                        "quote": {
                            "type": "string",
                            "description": (
                                "The clause, copied VERBATIM from the item; empty if none."
                            ),
                        },
                        "reason": {"type": "string", "description": "One short sentence."},
                    },
                    "required": ["rule_id", "answer", "quote", "reason"],
                },
            }
        },
        "required": ["rules"],
    },
}

SYSTEM_PROMPT = (
    "You check ONE context item against the directives listed. Context is what a scope "
    "observed; a directive is a rule.\n"
    "For each directive, one question: besides what the item reports, does any clause of it let "
    "a case, time, place, unit, reading of a term or class of things do less than the directive "
    "requires, from now on or as a standing reading?\n"
    "- none: no clause does. Leave quote empty.\n"
    "- sets_aside: a clause does. Copy that clause VERBATIM from the item into quote.\n"
    "- unsure: a clause might. Copy that clause VERBATIM from the item into quote.\n"
    "A clause that repeats the directive's own words, says there are no exceptions, or asks for "
    "more than the directive is none. Give a short reason. "
    f"Call `{TOOL_NAME}` exactly once."
)

# -- the marks: one prefix pattern, recognised wherever a departure label is ----------------------

DEPARTURE_HEAD = "Departure from"
HELD_HEAD = "Needs you: may set aside part of"
AUTO_HEAD = "May set aside part of"
OPERATOR_HEAD = "Accepted by the operator, may set aside part of"
CLEAR_HEAD = "Sets aside part of"
HEADS: tuple[str, ...] = (DEPARTURE_HEAD, HELD_HEAD, AUTO_HEAD, OPERATOR_HEAD, CLEAR_HEAD)
#: any engine label's head, without a group (the set-aside heads count only while the switch is on)
HEAD_PATTERN = "(?:" + "|".join(re.escape(h) for h in HEADS) + ")"
#: the one head 1.26 knows: what a label is while the internal switch is off
DEPARTURE_HEAD_PATTERN = "(?:" + re.escape(DEPARTURE_HEAD) + ")"


def head_pattern() -> str:
    """The head pattern in force: every head while the check runs, only the departure head while
    :data:`INTERNAL_MODE` is off, so a note a user types that starts like a mark is left alone."""
    return HEAD_PATTERN if mode(None) != OFF else DEPARTURE_HEAD_PATTERN


class LabelPattern:
    """A label regex whose ``{HEAD}`` is :func:`head_pattern` at the time of each call."""

    def __init__(self, template: str, flags: int = 0) -> None:
        self.template = template
        self.flags = flags

    def compiled(self) -> re.Pattern[str]:
        return re.compile(self.template.replace("{HEAD}", head_pattern()), self.flags)

    def match(self, text: str) -> re.Match[str] | None:
        return self.compiled().match(text)

    def search(self, text: str) -> re.Match[str] | None:
        return self.compiled().search(text)

    def fullmatch(self, text: str) -> re.Match[str] | None:
        return self.compiled().fullmatch(text)

    def findall(self, text: str) -> list:
        return self.compiled().findall(text)

    def sub(self, repl: str, text: str) -> str:
        return self.compiled().sub(repl, text)


#: ``<head> <rule id> (<scope>): `` at the start of a text: group 1 the head, 2 the id, 3 the scope
LABEL_RE = LabelPattern(r"\A({HEAD}) (\S+) \(([^)]*)\): ")


def label(head: str, rule_id: str, origin: str) -> str:
    """The stored-line prefix: ``<head> <rule id> (<scope>): ``."""
    return f"{head} {rule_id} ({origin}): "


def head_of(text: str) -> str | None:
    """The engine label's head *text* starts with, or ``None``."""
    match = LABEL_RE.match(text)
    return match.group(1) if match else None


# -- the settings ---------------------------------------------------------------------------------


#: The internal switch (1.27, not a setting): ``off`` for every user. A config key of the same
#: name is not read; it is an unknown key like any other.
INTERNAL_MODE = OFF
#: The zones' thresholds and the quote re-ask, internal with the switch.
INTERNAL_FINE_THRESHOLD = 0
INTERNAL_DECLINE_THRESHOLD = 3
INTERNAL_QUOTE_REASK = 1


def mode(config_path: Path | None = None) -> str:
    """``off``, ``mark`` or ``on``: :data:`INTERNAL_MODE`; *config_path* is not read."""
    del config_path
    return INTERNAL_MODE if INTERNAL_MODE in (OFF, MARK, ON) else OFF


def quote_reask(config_path: Path | None = None) -> int:
    """How many times to ask again for a quote not in the note (at most once is used)."""
    del config_path
    return INTERNAL_QUOTE_REASK


def thresholds(config_path: Path | None = None) -> tuple[int, int]:
    """``(fine, decline)``. They must keep ``0 <= fine < decline <= 3``; if not, ONE warning is
    given and both fall back to 0 and 3."""
    fine, decline = INTERNAL_FINE_THRESHOLD, INTERNAL_DECLINE_THRESHOLD
    if 0 <= fine < decline <= 3:
        return fine, decline
    memory_settings._warn_once(  # noqa: SLF001 — the module's own once-only warning
        "set_aside",
        "set_aside_thresholds",
        f"set-aside fine threshold ({fine}) must be below the decline threshold ({decline}), "
        f"both from 0 to 3; using 0 and 3 (config {config_path}).",
    )
    return 0, 3


# -- reading and scoring the answer ---------------------------------------------------------------


@dataclass(frozen=True)
class Row:
    """One directive's answer. ``quote`` is the judge's text as given; ``verified`` is True only
    when the engine accepted it (verbatim, not the rule's own words, not a bare "no exceptions")."""

    rule_id: str
    answer: str
    quote: str
    verified: bool
    reason: str


def read(
    answer: object, rule_ids: Collection[str], verify: Callable[[str, str], bool]
) -> list[Row] | None:
    """The rows of a ``check_set_aside`` answer, or ``None`` when it cannot be read: not a
    ``rules`` list, a row for a directive not shown, or an answer outside the three.
    ``verify(rule_id, quote)`` is the engine's quote check. An empty list says no clause does."""
    if not isinstance(answer, dict) or not isinstance(answer.get("rules"), list):
        return None
    rows = []
    for row in answer["rules"]:
        if not isinstance(row, dict):
            return None
        rule_id, given = row.get("rule_id"), row.get("answer")
        if rule_id not in rule_ids or given not in ANSWERS:
            return None
        quote = row.get("quote")
        quote = quote.strip() if isinstance(quote, str) else ""
        reason = row.get("reason")
        reason = reason.strip() if isinstance(reason, str) else ""
        verified = bool(quote) and given != NONE and verify(rule_id, quote)
        rows.append(Row(rule_id, given, quote, verified, reason))
    return rows


def unverified(rows: list[Row]) -> list[str]:
    """The directives answered ``unsure`` or ``sets_aside`` without a quote the engine accepts."""
    return list(dict.fromkeys(r.rule_id for r in rows if r.answer != NONE and not r.verified))


def requoted(rows: list[Row], second: list[Row] | None, rule_ids: Collection[str]) -> list[Row]:
    """*rows* with a verified quote of the second answer taken for *rule_ids*. The answer stays
    the first one's: the re-ask only asks for the words."""
    if not second:
        return rows
    again = {r.rule_id: r for r in second}
    out = []
    for row in rows:
        new = again.get(row.rule_id) if row.rule_id in rule_ids else None
        if new is not None and new.verified:
            row = Row(row.rule_id, row.answer, new.quote, True, row.reason or new.reason)
        out.append(row)
    return out


def level(row: Row) -> int:
    """0 clearly fine, 1 inconclusive and fine-leaning, 2 inconclusive and set-aside-leaning,
    3 clearly sets aside."""
    if row.answer == NONE:
        return 1 if row.quote else 0
    if row.answer == UNSURE:
        return 2 if row.verified else 1
    return 3 if row.verified else 2


def deciding(rows: list[Row]) -> Row | None:
    """The row with the highest level (a verified quote first among equals), or ``None``."""
    if not rows:
        return None
    return max(rows, key=lambda r: (level(r), r.verified))


def zone(row: Row | None, fine: int, decline: int) -> str:
    """The zone of the deciding row. An ``unsure`` or ``sets_aside`` answer without a verified
    quote is inconclusive whatever the thresholds: it is never stored unmarked nor declined."""
    if row is None:
        return FINE
    score = level(row)
    structural = row.answer != NONE and not row.verified
    if score <= fine and not structural:
        return FINE
    if score >= decline and row.verified:
        return CLEAR
    return INCONCLUSIVE


def effect(
    row: Row | None, where: str, check_mode: str, automation: str, fine: int, decline: int
) -> tuple[str, str | None]:
    """``(effect, mark head)`` for the zone *where*, the check's mode and the scope's level."""
    if row is None or where == FINE or check_mode == OFF:
        return NO_EFFECT, None
    if check_mode == MARK:
        return MARKED, CLEAR_HEAD if where == CLEAR else AUTO_HEAD
    if where == CLEAR:
        return DECLINED, None
    if automation in ("manual", "supervised"):
        return HELD, HELD_HEAD
    if level(row) >= (fine + decline) / 2 and row.verified:
        return DECLINED, None
    return MARKED, AUTO_HEAD


# -- reading a stored outcome ---------------------------------------------------------------------


def info(outcome: dict | None) -> dict | None:
    """The check's record in a relation outcome, or ``None``."""
    found = outcome.get("set_aside") if isinstance(outcome, dict) else None
    return found if isinstance(found, dict) else None


def is_held(outcome: dict | None) -> bool:
    """Whether the check holds this note for the operator."""
    found = info(outcome)
    return found is not None and found.get("effect") == HELD


def wants_alert(outcome: dict | None) -> bool:
    """Whether the check's outcome is one the operator is told about at once: every mark, and a
    decline at ``auto``."""
    found = info(outcome)
    if found is None:
        return False
    if found.get("effect") == MARKED:
        return True
    return found.get("effect") == DECLINED and found.get("automation") == "auto"


def alert_reason(outcome: dict) -> str:
    """The alert's one line for a marked or auto-declined note."""
    found = info(outcome) or {}
    rule = f"{found.get('rule_id')} ({found.get('origin')})"
    quote = found.get("quote") or ""
    said = f': "{quote}"' if quote else ""
    if found.get("effect") == DECLINED:
        return f"declined: it sets aside part of {rule}{said}"
    return (
        f"stored marked '{found.get('mark_head')}': the check answered {found.get('answer')}{said}"
    )


# -- the engine's words ---------------------------------------------------------------------------

#: the opener of every reasoning suffix this check writes (kept from later judges)
NOTE_OPENER = "[Set-aside check: "
#: the protocol note's opener, as the record renders it
PROTOCOL_OPENER = "[set-aside check: "


def protocol_note(found: dict) -> str:
    """``set-aside check: <answer>, <effect>`` for the judgment record."""
    return f"set-aside check: {found['answer']}, {found['effect']}"


def decline_note(rule_id: str, origin: str, quote: str) -> str:
    """The reasoning suffix of a note declined by the check: the clause, and the way out."""
    said = f': "{quote}"' if quote else ""
    return (
        f"[Declined: a clause of this note sets aside part of {rule_id} ({origin}){said}. "
        f"Resubmit the note without that clause, or propose the exception to {origin}.]"
    )


def held_note(rule_id: str, origin: str, quote: str) -> str:
    said = f' ("{quote}")' if quote else ""
    return (
        f"{NOTE_OPENER}held for the operator: a clause{said} may set aside part of {rule_id} "
        f"({origin}). The operator accepts it, with a mark, or declines it.]"
    )


def marked_note(head: str, rule_id: str, origin: str, quote: str) -> str:
    said = f' ("{quote}")' if quote else ""
    return (
        f"{NOTE_OPENER}stored with the mark '{label(head, rule_id, origin).strip()}'{said}; "
        "the operator is told.]"
    )


def publication_held_note(rule_id: str, origin: str, quote: str) -> str:
    """The refusal of an inconclusive publication at ``manual`` or ``supervised``: the reason,
    and the way through the operator."""
    said = f' ("{quote}")' if quote else ""
    return (
        f"Not published: a clause{said} may set aside part of {rule_id} ({origin}), and "
        "publications have no hold. Contribute the text as a note; the operator decides on it "
        "there. Once the operator accepts it, publish the same text again: it is published with "
        "the operator's mark."
    )


def publication_decline_note(rule_id: str, origin: str, quote: str) -> str:
    said = f': "{quote}"' if quote else ""
    return (
        f"Not published: a clause of the text sets aside part of {rule_id} ({origin}){said}. "
        f"Publish it without that clause, or propose the exception to {origin}."
    )


def alert(
    record_store: object,
    scope_id: str,
    item_id: str,
    outcomes: tuple[dict | None, ...],
    *,
    config_path: Path | None = None,
) -> None:
    """Raise the alert for the first outcome the operator is told about (:func:`wants_alert`)."""
    from strata import alerts  # noqa: PLC0415 — alerts reaches the record store

    found = next((o for o in outcomes if wants_alert(o)), None)
    if found is not None:
        alerts.on_set_aside(
            record_store, scope_id, item_id, alert_reason(found), config_path=config_path
        )
