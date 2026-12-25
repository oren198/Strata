"""Settings a scope may override in fleet.yaml (#306), under ``scopes[].settings``.

A value that is not accepted never stops the fleet from loading: the fleet-wide value is used,
with a warning and a soft ``strata doctor`` check. Writes through :mod:`strata.fleet_changes`
refuse it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from strata.fleet_config import Scope

logger = logging.getLogger("strata.scope_settings")


@dataclass(frozen=True)
class Override:
    """One overridable setting and the whole numbers it accepts."""

    minimum: int
    maximum: int


#: Every setting a scope may override. A later setting is one more entry here.
#: The budget's ceiling keeps a condense answer inside the judge's retry output limit
#: (``[judge] judge_retry_max_tokens``, 8192). The fleet-wide value has no ceiling.
OVERRIDABLE: dict[str, Override] = {"summary_max_words": Override(1, 5000)}

Source = Literal["scope", "fleet", "default"]

_warned: set[str] = set()


def refusal(key: object, value: object) -> str | None:
    """Why ``key: value`` cannot be an override, or ``None`` when it can."""
    spec = OVERRIDABLE.get(key) if isinstance(key, str) else None
    if spec is None:
        return (
            f"{key!r} is not a setting a scope can override; "
            f"it can override: {', '.join(OVERRIDABLE)}"
        )
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not spec.minimum <= value <= spec.maximum
    ):
        why = f"{key} must be a whole number from {spec.minimum} to {spec.maximum}, not {value!r}"
        if type(value) is int and value > spec.maximum:
            why += (
                f"; that is above the per-scope maximum of {spec.maximum}, and "
                f"the fleet-wide value{_fleet_wide(key)} is not limited"
            )
        return why
    return None


def _fleet_wide(key: str) -> str:
    """`` (N)``, the fleet-wide value of *key*, or nothing when the settings cannot be read."""
    from strata.settings import get_settings  # noqa: PLC0415

    try:
        return f" ({getattr(get_settings(), key)})"
    except Exception:  # noqa: BLE001 — a message must never fail on a bad setting elsewhere
        return ""


def problems(scope: Scope) -> list[str]:
    """One sentence for each entry on *scope* that is ignored."""
    lead = f"scope {scope.id}:"
    found = [
        f"{lead} `{key}:` on the scope itself is ignored; put it under `settings:`"
        for key in scope.flat_settings
    ]
    settings = scope.settings
    if settings is None:
        return found
    if not isinstance(settings, dict):
        return [*found, f"{lead} `settings` must be a map of name: value; it is ignored"]
    for key, value in settings.items():
        why = refusal(key, value)
        if why is not None:
            found.append(f"{lead} {why}; the fleet-wide value is used")
    return found


def scope_setting(
    scope: Scope, key: str, fleet_value: int, *, fleet_set: bool = True
) -> tuple[int, Source]:
    """``(value, source)`` of *key* for *scope*. *fleet_set* is False when the fleet-wide value
    is only the built-in default."""
    for sentence in problems(scope):
        if sentence not in _warned:
            _warned.add(sentence)
            logger.warning("fleet.yaml: %s", sentence)
    settings = scope.settings
    if isinstance(settings, dict) and key in settings and refusal(key, settings[key]) is None:
        return settings[key], "scope"
    return fleet_value, "fleet" if fleet_set else "default"


def summary_budget(scope: Scope, fleet_value: int) -> int:
    """The word budget *scope* is judged with. Applying it twice changes nothing."""
    if scope is None:  # the caller's own checks refuse it
        return fleet_value
    return scope_setting(scope, "summary_max_words", fleet_value)[0]
