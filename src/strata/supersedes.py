"""``supersedes`` names one contribution id, or several separated by commas (1.25 B4).

The one parser: no other site splits the field itself."""

from __future__ import annotations


def supersedes_ids(value: str | None) -> list[str]:
    """The ids *value* names, in order, without blanks or repeats."""
    return list(dict.fromkeys(part.strip() for part in (value or "").split(",") if part.strip()))
