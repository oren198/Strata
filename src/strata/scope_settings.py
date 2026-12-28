"""Settings a scope may override in fleet.yaml (#306), under ``scopes[].settings``:
``summary_max_words`` (#306) and ``automation`` (#318).

A value that is not accepted never stops the fleet from loading: the fleet-wide value is used,
with a warning and a soft ``strata doctor`` check. Writes through :mod:`strata.fleet_changes`
refuse it. A large value is accepted and warned about the same way.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from strata import memory_settings

if TYPE_CHECKING:
    from strata.fleet_config import Scope

logger = logging.getLogger("strata.scope_settings")


#: The automation modes, loosest to strictest (ADR 0020 D8). The fleet's ``automation`` and a
#: scope's ``settings.automation`` take the same values.
AUTOMATION_LEVELS = ("auto", "supervised", "manual")


@dataclass(frozen=True)
class Override:
    """One overridable setting. A number: the smallest whole number it accepts, and the value
    above which it is accepted with a warning. A mode: the names it accepts (*choices*)."""

    minimum: int = 1
    warn_above: int | None = None
    choices: tuple[str, ...] | None = None


#: Every setting a scope may override. A later setting is one more entry here.
OVERRIDABLE: dict[str, Override] = {
    "summary_max_words": Override(minimum=1, warn_above=5000),
    "automation": Override(choices=AUTOMATION_LEVELS),
}

Source = Literal["scope", "fleet", "default"]

#: Where a scope's automation mode comes from: its own ``settings.automation``, its
#: ``human_review: 1`` (``manual``, as in 1.26), the fleet's ``automation``, or the built-in
#: ``auto`` when the fleet sets none.
AutomationSource = Literal["scope", "human_review", "fleet", "default"]

_warned: set[str] = set()


def refusal(key: object, value: object) -> str | None:
    """Why ``key: value`` cannot be an override, or ``None`` when it can."""
    spec = OVERRIDABLE.get(key) if isinstance(key, str) else None
    if spec is None:
        return (
            f"{key!r} is not a setting a scope can override; "
            f"it can override: {', '.join(OVERRIDABLE)}"
        )
    if spec.choices is not None:
        if not isinstance(value, str) or value not in spec.choices:
            return f"{key} must be one of {', '.join(spec.choices)}, not {value!r}"
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < spec.minimum:
        return f"{key} must be a whole number of at least {spec.minimum}, not {value!r}"
    return None


def caution(key: str, value: object) -> str | None:
    """What to say about an accepted ``key: value`` that is large enough to cost something."""
    spec = OVERRIDABLE.get(key)
    warn_above = None if spec is None else spec.warn_above
    if warn_above is None or value is None or refusal(key, value) is not None:
        return None
    if value <= warn_above:
        return None
    limit = memory_settings.read(
        memory_settings.project_config_path(), memory_settings.CONDENSE_MAX_TOKENS
    )
    return (
        f"every session in this scope reads up to {value} words each time it starts, and a "
        f"condensed memory above about {warn_above} words may not fit the "
        f"judge's answer limit ({limit} tokens), so condensing can fail."
    )


def cautions(scope: Scope) -> list[str]:
    """One sentence for each entry on *scope* that is in force but large."""
    settings = scope.settings
    if not isinstance(settings, dict):
        return []
    found = (caution(key, value) for key, value in settings.items() if key in OVERRIDABLE)
    return [f"scope {scope.id}: {sentence}" for sentence in found if sentence is not None]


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
            used = (
                "its human_review or the fleet's mode is used"
                if key == "automation"
                else "the fleet-wide value is used"
            )
            found.append(f"{lead} {why}; {used}")
    return found


def _warn_once(sentences: list[str]) -> None:
    for sentence in sentences:
        if sentence not in _warned:
            _warned.add(sentence)
            logger.warning("fleet.yaml: %s", sentence)


def warn_ignored(scope: Scope) -> None:
    """Log, once each, the entries on *scope* that are ignored. ``FleetConfig.load`` calls it,
    so a bad value is warned about when the file loads, not only when the setting is read."""
    _warn_once(problems(scope))


def scope_setting(
    scope: Scope, key: str, fleet_value: object, *, fleet_set: bool = True
) -> tuple[object, Source]:
    """``(value, source)`` of *key* for *scope*. *fleet_set* is False when the fleet-wide value
    is only the built-in default."""
    _warn_once(problems(scope) + cautions(scope))
    settings = scope.settings
    if isinstance(settings, dict) and key in settings and refusal(key, settings[key]) is None:
        return settings[key], "scope"
    return fleet_value, "fleet" if fleet_set else "default"


def summary_budget(scope: Scope, fleet_value: int) -> int:
    """The word budget *scope* is judged with. Applying it twice changes nothing."""
    if scope is None:  # the caller's own checks refuse it
        return fleet_value
    return scope_setting(scope, "summary_max_words", fleet_value)[0]


def own_automation(scope: Scope) -> str | None:
    """The mode *scope* sets for itself under ``settings.automation``, or ``None`` when it sets
    none (or one that is not a mode, which is warned about once and ignored)."""
    value, source = scope_setting(scope, "automation", None)
    return value if source == "scope" else None
