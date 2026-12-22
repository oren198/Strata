"""1.25 B4 (ADR 0021 D4): two questions the judge answers, as enums of the ids it was shown.

``restates_operator``: the operator directives the note restates. ``replaces``: the directives the
note contradicts or replaces. The engine applies the rules; an answer without a field (an older or
stand-in judge) behaves as before."""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence

UNNAMED_REPLACEMENT_ASK = (
    "Fill `replaces` with the ids of the directives this note contradicts or replaces (an empty "
    "list if none), and resubmit your verdict."
)


def replaced_without_naming_reason(ids: Sequence[str]) -> str:
    listed = ", ".join(ids)
    return (
        f"This note replaces {listed} without naming them. Resubmit with "
        f"supersedes=[{listed}] naming each rule it replaces."
    )


def _field(ids: Sequence[str], description: str) -> dict:
    return {
        "type": ["array", "null"],
        "items": {"type": "string", "enum": list(ids)},
        "description": description,
    }


def with_questions(tool: dict, operator_ids: Sequence[str], directive_ids: Sequence[str]) -> dict:
    """*tool* plus the questions this call can answer (single: top level; batch: per verdict)."""
    fields = {}
    if operator_ids:
        fields["restates_operator"] = _field(
            operator_ids,
            "The operator directives this contribution restates as binding, or claims the "
            "backing of. Empty if none.",
        )
    if directive_ids:
        fields["replaces"] = _field(
            directive_ids,
            "The directives this contribution contradicts or replaces. Empty if none.",
        )
    if not fields:
        return tool
    tool = copy.deepcopy(tool)
    schema = tool["input_schema"]
    if "verdicts" in schema["properties"]:
        schema = schema["properties"]["verdicts"]["items"]
    schema["properties"].update(fields)
    schema["required"] = [*schema["required"], *fields]
    return tool


def answers(raw: Mapping) -> dict:
    """The judgment fields for *raw*'s answers; ``replaces`` is ``None`` when it was not sent."""

    def ids(value: object) -> list[str]:
        if not isinstance(value, list):
            return []
        return list(dict.fromkeys(v for v in value if isinstance(v, str) and v.strip()))

    return {
        "restates_operator": ids(raw.get("restates_operator")),
        # a null is an answer ("none"); only a missing key is an older judge
        "replaces": ids(raw["replaces"]) if "replaces" in raw else None,
    }
