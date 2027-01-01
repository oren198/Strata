"""1.27 (#331): the meaning check for directive restores and structure-change wording pairs.

Both use the directive-relation call the judge already makes for a new directive. Two
``[judge]`` settings: ``restore_meaning_check`` (0 = the 1.26 behaviour of both) and
``structure_confirm_max``. With no judge configured both keep the 1.26 behaviour and say
"not checked for meaning"; with a judge configured that cannot answer, a restore is held.
"""

from __future__ import annotations

import json
import logging
import secrets
from collections.abc import Callable
from dataclasses import asdict, dataclass
from types import SimpleNamespace
from typing import Any

from strata import memory_settings

_logger = logging.getLogger(__name__)

NOT_CHECKED = "not checked for meaning"
UNAVAILABLE_LABEL = "not checked: judge unavailable"
NOT_JUDGED = "possible conflict (by wording), not judged"

CONFLICT = "conflict"
FINE = "fine"
UNAVAILABLE = "unavailable"

#: Pair states kept on a ``chain_changed`` payload (``None`` = not judged yet).
CONTRADICTS = "contradicts"
FAILED = "failed"


class _UnavailableJudge:
    """A judge is configured but no client can be built for it."""


UNAVAILABLE_JUDGE = _UnavailableJudge()


def enabled() -> bool:
    return (
        memory_settings.read(
            memory_settings.project_config_path(), memory_settings.RESTORE_MEANING_CHECK
        )
        == 1
    )


def confirm_max() -> int:
    return memory_settings.read(
        memory_settings.project_config_path(), memory_settings.STRUCTURE_CONFIRM_MAX
    )


def judge_configured(settings: Any = None) -> bool:
    """Whether this fleet names a judge key at all (a refused pairing still counts)."""
    if settings is None:
        from strata.settings import get_settings  # noqa: PLC0415

        try:
            settings = get_settings()
        except Exception:  # noqa: BLE001 — settings that cannot be read configure no judge
            return False
    return bool(
        getattr(settings, "judge_api_key", None) or getattr(settings, "anthropic_api_key", None)
    )


def only_confirmed() -> bool:
    """Whether agents see only the structure pairs a judge confirmed."""
    return enabled() and judge_configured()


def restore_judge(settings: Any, build: Callable[[], Any] | None = None) -> Any:
    """What a restore is checked with: ``None`` when the check is off or no judge is
    configured, :data:`UNAVAILABLE_JUDGE` when one is configured and cannot be built, else a
    :class:`~strata.scope_manager.ScopeManager`."""
    if not enabled() or not judge_configured(settings):
        return None
    if getattr(settings, "effective_judge_key", "") is None:
        return UNAVAILABLE_JUDGE
    try:
        if build is not None:
            return build()
        from strata.scope_manager import ScopeManager  # noqa: PLC0415

        return ScopeManager(
            client=settings.build_judge_client(),
            model=settings.manager_model,
            judge_provider=settings.judge_provider,
            config_path=memory_settings.project_config_path(),
        )
    except Exception:  # noqa: BLE001 — held as "judge unavailable", never restored unchecked
        _logger.warning("the judge for a restore could not be built", exc_info=True)
        return UNAVAILABLE_JUDGE


@dataclass(frozen=True)
class MeaningCheck:
    status: str  # CONFLICT, FINE or UNAVAILABLE
    conflict: dict | None = None  # inherited_id, inherited_scope, inherited_text, reason
    hint: str | None = None  # what the wording check said; never decides

    def as_dict(self) -> dict:
        return asdict(self)


def inherited_texts(scope_id: str, fleet: Any, summary_store: Any) -> list[tuple[str, str, str]]:
    """``(id, origin, text)`` of every directive and operator directive *scope_id* inherits."""
    from strata.operator import operator_memory_binding  # noqa: PLC0415
    from strata.perspective import ancestor_directives  # noqa: PLC0415
    from strata.scope_manager import _inherited_directive_texts  # noqa: PLC0415

    return _inherited_directive_texts(
        ancestor_directives(scope_id, fleet=fleet, summary_store=summary_store),
        operator_memory_binding(scope_id, fleet=fleet, summaries_dir=summary_store.summaries_dir),
    )


def classify(judge: Any, text: str, inherited: list[tuple[str, str, str]]) -> dict:
    """One directive-relation call. Raises when the judge cannot answer."""
    from strata.scope_manager import (  # noqa: PLC0415
        inherited_context_words,
        inherited_for_context,
    )

    return judge._classify_directive_relation(  # noqa: SLF001
        contribution=SimpleNamespace(id=f"meaning-check-{secrets.token_hex(4)}"),
        text=text,
        covered=inherited_for_context(text, inherited),
        context_words=inherited_context_words([d[2] for d in inherited]),
    )


def check_directive(
    judge: Any, text: str, inherited: list[tuple[str, str, str]], *, hint: str | None = None
) -> MeaningCheck:
    """Whether *text* sets an inherited directive aside."""
    if not inherited:
        return MeaningCheck(FINE, hint=hint)
    if judge is UNAVAILABLE_JUDGE:
        return MeaningCheck(UNAVAILABLE, hint=hint)
    try:
        outcome = classify(judge, text, inherited)
    except Exception:  # noqa: BLE001 — unreachable or unreadable: not checked
        _logger.warning("the meaning check could not be answered", exc_info=True)
        return MeaningCheck(UNAVAILABLE, hint=hint)
    if outcome["verdict"] == "admit":
        return MeaningCheck(FINE, hint=hint)
    named = next((d for d in inherited if d[0] == outcome.get("inherited_id")), None)
    if named is None:  # an answer naming no rule it was shown is unreadable: not checked
        _logger.warning("the meaning check named no rule it was shown")
        return MeaningCheck(UNAVAILABLE, hint=hint)
    return MeaningCheck(
        CONFLICT,
        conflict={
            "inherited_id": named[0],
            "inherited_scope": named[1],
            "inherited_text": named[2],
            "reason": outcome.get("reason", ""),
        },
        hint=hint,
    )


def describe(check: dict | None) -> str | None:
    """What an operator is told about a stored check; ``None`` when there is nothing to say."""
    if check is None:
        return NOT_CHECKED if enabled() else None
    if check.get("status") == UNAVAILABLE:
        return UNAVAILABLE_LABEL
    pair = check.get("conflict")
    if check.get("status") != CONFLICT or not pair:
        return None
    return (
        f"conflicts with inherited {pair['inherited_id']} ({pair['inherited_scope']}): "
        f'"{pair["inherited_text"]}" ({pair["reason"]})'
    )


# -- structure-change pairs -------------------------------------------------------------


def _payload(event: Any) -> dict:
    try:
        parsed = json.loads(event.after or "")
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _open_pairs(record_store: Any, scope_id: str) -> list[tuple[Any, dict, dict]]:
    """``(event, payload, conflict)`` for every pair of *scope_id* not yet judged."""
    from strata.change_events import CHAIN_CHANGED  # noqa: PLC0415

    found = []
    for event in record_store.list_change_events(scope_id=scope_id):
        if event.kind != CHAIN_CHANGED:
            continue
        payload = _payload(event)
        for conflict in payload.get("conflicts") or []:
            if conflict.get("judged") not in (CONTRADICTS, FINE):
                found.append((event, payload, conflict))
    return found


def _judgeable(
    scope_id: str, *, fleet: Any, record_store: Any, summary_store: Any
) -> tuple[dict, list[tuple[str, str, str]]]:
    """The open pairs whose two directives still bind, never-tried first, and what is
    inherited now."""
    pairs = _open_pairs(record_store, scope_id)
    if not pairs:
        return {}, []
    summary = summary_store.read(scope_id)
    own = {d.id: d.content for d in (summary.directives if summary else [])}
    inherited = inherited_texts(scope_id, fleet, summary_store)
    held = {d[0] for d in inherited}
    grouped: dict[tuple[str, str], list] = {}
    for event, payload, conflict in sorted(pairs, key=lambda p: p[2].get("judged") == FAILED):
        own_id, inherited_id = conflict.get("own_id"), conflict.get("inherited_id")
        if own_id in own and inherited_id in held:
            key = (own_id, inherited_id)
            grouped.setdefault(key, [own[own_id], []])[1].append((event, payload, conflict))
    return grouped, inherited


def has_open_pairs(scope_id: str, *, fleet: Any, record_store: Any, summary_store: Any) -> bool:
    return bool(
        _judgeable(scope_id, fleet=fleet, record_store=record_store, summary_store=summary_store)[0]
    )


def confirm_structure_conflicts(
    scope_id: str,
    *,
    fleet: Any,
    record_store: Any,
    summary_store: Any,
    judge: Any,
    limit: int | None,
) -> dict[str, int]:
    """Judge up to *limit* of *scope_id*'s unjudged wording pairs (``None``: all of them) and
    store each as contradicts, fine or failed. A failed pair is tried again next time."""
    counts = {CONTRADICTS: 0, FINE: 0, FAILED: 0, "remaining": 0}
    if judge is None or judge is UNAVAILABLE_JUDGE or not enabled():
        return counts
    grouped, inherited = _judgeable(
        scope_id, fleet=fleet, record_store=record_store, summary_store=summary_store
    )
    chosen = list(grouped.items())
    if limit is not None:
        counts["remaining"] = max(0, len(chosen) - limit)
        chosen = chosen[:limit]
    changed: dict[str, dict] = {}
    for (_own_id, inherited_id), (text, places) in chosen:
        pair = [d for d in inherited if d[0] == inherited_id]
        status = check_directive(judge, text, pair).status
        state = {CONFLICT: CONTRADICTS, FINE: FINE}.get(status, FAILED)
        counts[state] += 1
        for event, payload, conflict in places:
            # one payload object per event, so two pairs of one event do not undo each other
            kept = changed.setdefault(event.id, payload)
            for row in kept["conflicts"]:
                if (row.get("own_id"), row.get("inherited_id")) == (
                    conflict["own_id"],
                    inherited_id,
                ):
                    row["judged"] = state
    for event_id, payload in changed.items():
        record_store.set_change_event_after(event_id, json.dumps(payload, sort_keys=True))
    return counts
