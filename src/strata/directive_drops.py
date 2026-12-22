"""1.25 B3, directive half (ADR 0021 D3): which act removed a directive from a summary.

Every summary write goes through :meth:`strata.summary_store.SummaryStore.write`. That write point
compares the directive ids before and after, and hands each id that left to the record store's
directive-drop sink, which calls :func:`record_drops` here: one ``directive_drops`` row per id.

The path is read from the act's OWN record, written before the summary file:

- an amendment intent (v1.22 P2) that is still pending for exactly this summary version. Every
  verdict (single, batch, a refresh, an approved held amendment) and every retire act (a bound
  session's, an approved request's, the date-lapse sweep's) writes one before its file write and
  marks it done after. Its payload names the act's removals:
  - a retire act: ``lapse`` when its cause is ``date_lapse``, else ``retire``; the cause is the
    intent id, which its ``retirements`` row carries as ``intent_id``;
  - a verdict: a retire op is ``fulfils`` when it confirms a judged end condition (the cause is
    the evidence contribution), else ``retire``; any other op that removes it is ``supersede``.
    The cause is the contribution that owns the op.
- the operator's own act, which goes through no intent: an unrestored operator ``retirements`` row
  or an operator-judged contribution that supersedes the directive. The path is ``operator``.

An id that no act names is ``unexplained`` (cause ``None``). A write that keeps a directive writes
nothing for it. Nothing here changes a summary, a verdict or a tool signature: rows only.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from strata.record_store import DirectiveDropPath, RecordStore

#: Every ``directive_drops.path`` value, in the order REFERENCE.md lists them.
PATHS: tuple[str, ...] = ("retire", "supersede", "fulfils", "lapse", "operator", "unexplained")


def drop_path(
    record_store: RecordStore, scope_id: str, summary_version: int, directive_id: str
) -> tuple[DirectiveDropPath, str | None]:
    """``(path, cause_id)`` for *directive_id* leaving *scope_id*'s summary at *summary_version*."""
    intent = record_store.pending_intent_at(scope_id, summary_version)
    if intent is not None:
        named = _from_plan(json.loads(intent.payload_json), intent.id, directive_id)
        if named is not None:
            return named
    act_id = record_store.operator_removal_of(scope_id, directive_id)
    if act_id is not None:
        return "operator", act_id
    return "unexplained", None


def _from_plan(
    plan: dict, intent_id: str, directive_id: str
) -> tuple[DirectiveDropPath, str | None] | None:
    """The path a pending intent's plan gives *directive_id*, or ``None`` when it names it not."""
    if plan.get("type") == "retire_act":
        if plan.get("directive_id") != directive_id:
            return None
        return ("lapse" if plan.get("cause") == "date_lapse" else "retire"), intent_id
    owners = {target: (owner or None) for target, owner in plan.get("removals") or []}
    for item in plan.get("retirements") or []:
        if item.get("directive_id") != directive_id:
            continue
        extra = item.get("extra") or {}
        if extra.get("cause") == "condition_judged":
            return "fulfils", extra.get("evidence_contribution_id") or owners.get(directive_id)
        return "retire", owners.get(directive_id)
    if directive_id in owners:
        return "supersede", owners[directive_id]
    return None


def record_drops(
    record_store: RecordStore, scope_id: str, summary_version: int, dropped_ids: Sequence[str]
) -> None:
    """Write one ``directive_drops`` row per id in *dropped_ids* (the ids present before the
    summary write that produced *summary_version* and absent after it)."""
    rows = [
        (directive_id, *drop_path(record_store, scope_id, summary_version, directive_id))
        for directive_id in dict.fromkeys(dropped_ids)
    ]
    record_store.append_directive_drops(
        scope_id=scope_id, summary_version=summary_version, drops=rows
    )
