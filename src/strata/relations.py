"""The relation classifier (ADR 0021 D5): the judge says how a note relates to each rule it
touches; these pure rules say what follows. No word lists."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass

#: what the judge is offered, weakest first: with several rules, the later one wins
RELATIONS: tuple[str, ...] = ("follows", "unrelated", "tightens", "loosens", "carves_exception")
#: the relations that stop a note from being admitted without the authority to change the rule
STOPS: frozenset[str] = frozenset({"loosens", "carves_exception"})
#: PENDING the operator's answer (B5 Q1): a note the word lists flag while the judge says
#: "unrelated" or "follows" is held for the operator. Off: the judge's answer stands.
HOLD_ON_LIST_HIT = False
#: the relations the switch above applies to
HELD_RELATIONS: frozenset[str] = frozenset({"follows", "unrelated"})
#: a one-off departure an older judge reports: admitted with a label, never a licence
DEPARTED = "departed"

#: the answers an older judge gives, by the field that carried them
_OLD_CONTEXT = {
    "exception": "carves_exception",
    "consequence_report": "follows",
    "departure_report": DEPARTED,
    "unrelated": "unrelated",
}
_OLD_DIRECTIVE = {
    "exempts": "carves_exception",
    "contradicts": "carves_exception",
    "refines": "tightens",
    "tightens": "tightens",
    "unrelated": "unrelated",
}


@dataclass(frozen=True)
class Touched:
    """One rule the note touches. ``claimed`` is True when the answer says the note reports a
    specific occurrence; ``occurrence`` is that occurrence only when it is in the note."""

    rule_id: str | None
    relation: str
    claimed: bool
    occurrence: str | None


def rules_schema() -> dict:
    """The answer every relation tool asks for."""
    return {
        "type": "object",
        "properties": {
            "rules": {
                "type": "array",
                "description": "One entry for each rule the text touches. Empty if none.",
                "items": {
                    "type": "object",
                    "properties": {
                        "rule_id": {"type": "string", "description": "The rule's id."},
                        "relation": {"type": "string", "enum": list(RELATIONS)},
                        "names_specific_occurrence": {
                            "type": "boolean",
                            "description": (
                                "True if the text reports one specific, dated or countable thing "
                                "that happened."
                            ),
                        },
                        "occurrence": {
                            "type": "string",
                            "description": "That occurrence, copied VERBATIM from the text.",
                        },
                    },
                    "required": ["rule_id", "relation", "names_specific_occurrence"],
                },
            }
        },
        "required": ["rules"],
    }


def _verbatim(span: object, content: str) -> str | None:
    if not isinstance(span, str) or not span.strip():
        return None
    return span.strip() if " ".join(span.split()) in " ".join(content.split()) else None


def read(
    answer: object,
    content: str,
    rule_ids: Collection[str],
    in_past_tense: Callable[[str], bool],
) -> list[Touched] | None:
    """The rules the answer says the note touches, or ``None`` when it cannot be read."""
    if not isinstance(answer, dict):
        return None
    rows = answer.get("rules")
    if isinstance(rows, list):
        touched = []
        for row in rows:
            if not isinstance(row, dict):
                return None
            rule_id, relation = row.get("rule_id"), row.get("relation")
            if rule_id not in rule_ids or relation not in RELATIONS:
                return None
            claimed = row.get("names_specific_occurrence") is True
            occurrence = _verbatim(row.get("occurrence"), content) if claimed else None
            touched.append(Touched(rule_id, relation, claimed, occurrence))
        return touched
    if "rules" in answer:
        return None
    # an older judge: one rule, its own vocabulary
    kind = answer.get("kind")
    if kind is not None:
        relation = _OLD_CONTEXT.get(kind) if isinstance(kind, str) else None
        span = answer.get("occurrence_span")
        claimed = kind in ("consequence_report", "departure_report")
        rule_id = answer.get("inherited_id")
    else:
        old = answer.get("relation")
        relation = _OLD_DIRECTIVE.get(old) if isinstance(old, str) else None
        span, claimed = None, False
        rule_id = answer.get("parent_id")
    if relation is None:
        return None
    occurrence = _verbatim(span, content) if claimed else None
    if occurrence is not None and not in_past_tense(occurrence):
        occurrence = None
    return [Touched(rule_id if rule_id in rule_ids else None, relation, claimed, occurrence)]


def deciding(touched: list[Touched]) -> Touched | None:
    """The strictest of the rules touched."""
    order = (*RELATIONS[:3], DEPARTED, *RELATIONS[3:])
    return max(touched, key=lambda t: order.index(t.relation), default=None)


def context_verdict(rule: Touched | None) -> tuple[str, str]:
    """``(verdict, reason)`` for a context note."""
    if rule is None:
        return "admit", "touches no rule"
    if rule.relation in STOPS:
        return "decline", f"the judge says it {rule.relation.replace('_', ' ')}"
    if (rule.claimed or rule.relation == DEPARTED) and rule.occurrence is None:
        return "decline_unspecific", "a report without its occurrence in the note"
    if rule.relation == DEPARTED:
        return "departure_report", "a specific past occurrence"
    if rule.relation == "follows" and rule.occurrence is not None:
        return "consequence_report", "a specific past occurrence"
    if rule.relation == "unrelated":
        return "admit", "answered unrelated; no covered exception"
    return "admit", rule.relation


def held_on_list_hit(verdict: str, rule: Touched | None, marker: str | None) -> str | None:
    """The word-list marker that holds this note for the operator, or ``None``."""
    if not (HOLD_ON_LIST_HIT and marker) or verdict.startswith("decline"):
        return None
    return marker if rule is None or rule.relation in HELD_RELATIONS else None


def operator_hold(*outcomes: dict | None) -> str | None:
    """The marker of the first outcome that asks for an operator hold."""
    return next((o["operator_hold"] for o in outcomes if o and o.get("operator_hold")), None)
