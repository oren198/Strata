"""Fleet structure changes (#247).

A change to ``fleet.yaml`` is an authority act. It is validated the same way
a load validates the file, applied when the actor is the owner scope or an
ancestor of it (or the operator), and otherwise stored pending. It is
recorded and never judged.

Emission is the engine's operation (ADR 0014 D8). Apply calls
``strata.change_events.emit_structure_change`` once after the act row is
committed, still holding the fleet file lock. On ``StructureEmissionError``
the file and the act stay as committed and the result carries the notice to
run ``strata fleet reemit``. This module never calls ``emit`` itself.
"""

from __future__ import annotations

import copy
import json
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import ValidationError

import strata.change_events as change_events
from strata import memory_settings
from strata.fleet_config import (
    AUTOMATION_LEVELS,
    FleetConfig,
    FleetConfigError,
    _resolve_edges,
    _schema_error_to_fleet_config_error,
    _validate,
    fleet_file_lock,
    replace_fleet_bytes,
)
from strata.ids import check_added_ids as _id_report
from strata.ids import check_new_id
from strata.operator import record_fleet_structure_act
from strata.record_store import FleetChangeProposal, RecordStore
from strata.scope_settings import (
    OVERRIDABLE,
    PAIR,
    caution,
    refusal,
    resulting_pair_refusal,
    scope_setting,
)
from strata.settings import get_settings
from strata.single_line import collapse, collapse_noting
from strata.skill_folders import format_skills, skill_list, skills_on_disk

_logger = logging.getLogger("strata.fleet_changes")

ChangeType = Literal[
    "add_scope",
    "remove_scope",
    "reparent",
    "add_edge",
    "remove_edge",
    "describe",
    "set_automation",
    "set_setting",
    "rename",
    "set_skills",
    "set_layer",
]

CHANGE_TYPES: tuple[str, ...] = (
    "add_scope",
    "remove_scope",
    "reparent",
    "add_edge",
    "remove_edge",
    "describe",
    "set_automation",
    "set_setting",
    "rename",
    "set_skills",
    "set_layer",
)

#: Types a session may not propose in 1.26: the operator applies them directly.
OPERATOR_ONLY: frozenset[str] = frozenset({"rename", "set_skills", "set_layer"})

FLAG_WIDENS = "widens the proposer's own reach"
FLAG_BINDS = "changes what binds the proposer"

_ACTOR_KEYS = frozenset(
    {
        "proposer",
        "proposer_position",
        "approver",
        "approver_position",
        "bound_scope",
        "as_scope",
        "actor",
        "approver_scope_id",
        "proposer_scope_id",
        "scope_id_as",
    }
)

_PAYLOAD_FIELDS: dict[str, frozenset[str]] = {
    "add_scope": frozenset(
        {
            "id",
            "name",
            "stratum_id",
            "parent_id",
            "description",
            "default_skill",
            "permitted_skills",
            "references",
        }
    ),
    "remove_scope": frozenset({"scope_id"}),
    "reparent": frozenset({"scope_id", "new_parent_id"}),
    "add_edge": frozenset({"from", "to"}),
    "remove_edge": frozenset({"from", "to"}),
    "describe": frozenset({"scope_id", "description"}),
    "set_automation": frozenset({"level"}),
    "set_setting": frozenset({"scope_id", "key", "value"}),
    "rename": frozenset({"scope_id", "name"}),
    "set_skills": frozenset({"scope_id", "permitted_skills", "default_skill"}),
    "set_layer": frozenset({"scope_id", "stratum_id", "stratum_name", "stratum_ordinal"}),
}


class FleetChangeError(Exception):
    """A fleet structure change was refused before it touched the file."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


def owner_label(owner_scope_id: str | None) -> str:
    """How an owner is shown: no owner is the operator; a scope CALLED operator is a scope."""
    if owner_scope_id is None:
        return "the operator"
    return f"scope:{owner_scope_id}" if owner_scope_id == "operator" else owner_scope_id


@dataclass(frozen=True)
class Actor:
    """Who is acting. ``scope_id is None`` is the operator, never a scope."""

    scope_id: str | None

    @property
    def position(self) -> str:
        if self.scope_id is None:
            return "operator"
        if self.scope_id == "operator" or self.scope_id.startswith("scope:"):
            return f"scope:{self.scope_id}"  # never the operator's own position
        return self.scope_id


@dataclass(frozen=True)
class FleetChange:
    change_type: ChangeType
    payload: dict


@dataclass(frozen=True)
class FleetChangeResult:
    status: Literal["applied", "pending", "rejected"]
    proposal_id: str | None
    act_id: str | None
    change_type: str
    proposer_position: str
    approver_position: str | None
    owner_scope_id: str | None
    widens_proposer_reach: bool
    changes_proposer_binding: bool
    notices: tuple[str, ...]
    backup: str | None


def names_an_actor(keys) -> bool:
    """True when a request mapping tries to name who is proposing or approving.

    The acting position is the MCP session binding, or the operator on the
    local HTTP API. It is never a field of the request.
    """
    return bool(_ACTOR_KEYS & set(keys))


def flag_phrases(*, widens: bool, binds: bool) -> list[str]:
    """The mechanical flag sentences, in a stable order."""
    phrases: list[str] = []
    if widens:
        phrases.append(FLAG_WIDENS)
    if binds:
        phrases.append(FLAG_BINDS)
    return phrases


def parse_change(change_type: str, payload: object) -> FleetChange:
    """Validate the shape of a change. Does not look at the fleet."""
    if change_type not in CHANGE_TYPES:
        raise FleetChangeError(
            "invalid_change",
            f"Unknown change type {change_type!r}. Expected one of {', '.join(CHANGE_TYPES)}.",
        )
    if not isinstance(payload, dict):
        raise FleetChangeError("invalid_change", "A fleet change payload must be an object.")
    actor_keys = _ACTOR_KEYS & payload.keys()
    if actor_keys:
        listed = ", ".join(sorted(actor_keys))
        raise FleetChangeError(
            "actor_not_in_payload",
            f"A fleet change cannot name who is acting ({listed}). "
            "That position comes from the session binding, or from the operator.",
        )
    unknown = set(payload) - _PAYLOAD_FIELDS[change_type]
    if unknown:
        listed = ", ".join(sorted(unknown))
        raise FleetChangeError(
            "invalid_change",
            f"{change_type} does not take {listed}.",
        )
    normalized = _normalize_payload(change_type, payload)
    return FleetChange(change_type=change_type, payload=normalized)  # type: ignore[arg-type]


def owner_scope(fleet: FleetConfig, change: FleetChange) -> str | None:
    """The scope that owns *change*, or ``None`` when only the operator does.

    ``None`` is a missing common ancestor (separate roots), a new root, or a
    change to a root that has no parent to own it.
    """
    payload = change.payload
    if change.change_type == "add_scope":
        return payload.get("parent_id")
    if change.change_type in ("remove_scope", "describe"):
        parent = fleet.inter_stratum_parent(payload["scope_id"])
        return None if parent is None else parent.id
    if change.change_type == "reparent":
        old = fleet.inter_stratum_parent(payload["scope_id"])
        nodes: list[str] = []
        if old is not None:
            nodes.append(old.id)
        nodes.append(payload["new_parent_id"])
        nodes.append(payload["scope_id"])
        return _lca(fleet, nodes)
    if change.change_type in ("add_edge", "remove_edge"):
        return _lca(fleet, [payload["from"], payload["to"]])
    if change.change_type == "set_automation":
        return None  # a fleet-wide level belongs to the operator alone
    if change.change_type == "set_setting":
        return None  # it changes what the judge costs, so the operator alone decides
    if change.change_type in OPERATOR_ONLY:
        return None
    raise FleetChangeError("invalid_change", f"Unknown change type {change.change_type!r}.")


def change_flags(
    fleet: FleetConfig, change: FleetChange, proposer_scope: str | None
) -> tuple[bool, bool]:
    """``(widens the proposer's own reach, changes what binds the proposer)``.

    Both are false for the operator, who is not bound to a scope. The second
    flag is true only for a re-parent of the proposer or one of its
    ancestors, or for removing an ancestor. By the LCA rule that owner sits
    above the proposer.
    """
    if proposer_scope is None:
        return False, False
    widens = change.change_type == "add_edge" and change.payload["from"] == proposer_scope
    binds = False
    if change.change_type == "reparent":
        target = change.payload["scope_id"]
        binds = target == proposer_scope or _is_ancestor(fleet, target, proposer_scope)
    elif change.change_type == "remove_scope":
        target = change.payload["scope_id"]
        binds = _is_ancestor(fleet, target, proposer_scope)
    return widens, binds


def actor_qualifies(fleet: FleetConfig, actor: Actor, owner: str | None) -> bool:
    """True when *actor* may apply a change owned by *owner*.

    The operator may apply anything. A scope may apply when it is the owner
    or an ancestor of the owner. A change with no owner (separate roots, or
    a root with no parent) is the operator's alone.
    """
    if actor.scope_id is None:
        return True
    if owner is None:
        return False
    if actor.scope_id == owner:
        return True
    return _is_ancestor(fleet, actor.scope_id, owner)


def propose(
    fleet: FleetConfig,
    record_store: RecordStore,
    change: FleetChange,
    *,
    proposer: Actor,
) -> FleetChangeResult:
    """Validate *change* and apply it, or store it pending.

    *proposer* is the session's bound scope, or the operator. It is never
    read from *change*. A proposer who is the owner, or an ancestor of the
    owner, applies immediately. Anyone else leaves a pending row.

    The fleet file is re-read under the cross-process lock before the owner,
    the flags, and the delegation refusal are computed.
    """

    def _body() -> FleetChangeResult:
        if proposer.scope_id is None:
            raise FleetChangeError(
                "operator_uses_apply",
                "The operator applies a fleet change directly; propose is for a bound scope.",
            )
        if change.change_type in OPERATOR_ONLY:
            raise FleetChangeError(
                "operator_only",
                f"Only the operator makes a {change.change_type.replace('_', ' ')} change "
                "(`strata fleet`, or the Console). Nothing was written; ask the operator.",
            )
        if _is_scope_automation(change):
            raise FleetChangeError(
                "operator_only",
                "Only the operator sets a scope's automation mode "
                "(`strata fleet set <scope> automation <mode>`). Nothing was written; "
                "ask the operator.",
            )
        preview = _preview(fleet, change, proposer)
        if actor_qualifies(fleet, proposer, preview.owner):
            return _apply(
                fleet,
                record_store,
                change,
                preview,
                proposer_position=proposer.position,
                approver_position=proposer.position,
                proposal_id=None,
            )
        proposal = record_store.insert_fleet_change_proposal(
            change_type=change.change_type,
            payload=change.payload,
            proposer_position=proposer.position,
            owner_scope_id=preview.owner,
            widens_proposer_reach=preview.widens,
            changes_proposer_binding=preview.binds,
        )
        return _pending_result(proposal)

    return _under_fleet_lock(fleet, _body)


def apply_as_operator(
    fleet: FleetConfig,
    record_store: RecordStore,
    change: FleetChange,
) -> FleetChangeResult:
    """Apply *change* as the operator. The operator can apply anything valid."""

    def _body() -> FleetChangeResult:
        operator = Actor(None)
        preview = _preview(fleet, change, operator)
        return _apply(
            fleet,
            record_store,
            change,
            preview,
            proposer_position="operator",
            approver_position="operator",
            proposal_id=None,
        )

    return _under_fleet_lock(fleet, _body)


def preview_as_operator(fleet: FleetConfig, change: FleetChange) -> dict:
    """What :func:`apply_as_operator` would answer, without writing: the same checks run on the
    same transform. ``{"refused": why or None, "notices": [...]}``."""

    def _body() -> dict:
        try:
            preview = _preview(fleet, change, Actor(None))
        except (FleetChangeError, FleetConfigError) as exc:
            return {"refused": exc.message, "notices": []}
        return {"refused": None, "notices": [*preview.warnings, *_label_notices(change)]}

    return _under_fleet_lock(fleet, _body)


def list_approvable(
    fleet: FleetConfig,
    record_store: RecordStore,
    actor: Actor,
) -> list[FleetChangeProposal]:
    """Pending proposals *actor* may approve. The operator sees all of them."""
    pending = record_store.list_fleet_change_proposals(status="pending")
    if actor.scope_id is None:
        return pending
    return [
        proposal for proposal in pending if actor_qualifies(fleet, actor, proposal.owner_scope_id)
    ]


def approve(
    fleet: FleetConfig,
    record_store: RecordStore,
    proposal_id: str,
    *,
    approver: Actor,
) -> FleetChangeResult:
    """Apply a pending proposal. Refused unless *approver* owns it or is above it.

    The claim, the fresh owner check, the write, and the act are one critical
    section under the fleet file lock. The proposer cannot approve their own
    proposal.
    """

    def _body() -> FleetChangeResult:
        proposal = _require_pending(record_store, proposal_id)
        _refuse_self_resolution(approver, proposal, verb="approve")
        change = FleetChange(change_type=proposal.change_type, payload=proposal.payload)  # type: ignore[arg-type]
        proposer_scope = _scope_of_position(proposal.proposer_position)
        preview = _preview(fleet, change, Actor(proposer_scope))
        if not actor_qualifies(fleet, approver, preview.owner):
            raise FleetChangeError(
                "not_authorized",
                f"{approver.position} cannot approve {proposal_id}, owned by "
                f"{owner_label(preview.owner)}.",
            )
        if not record_store.claim_fleet_change_proposal(proposal_id, resolved_by=approver.position):
            raise FleetChangeError("not_pending", f"{proposal_id} is not pending.")
        try:
            return _apply(
                fleet,
                record_store,
                change,
                preview,
                proposer_position=proposal.proposer_position,
                approver_position=approver.position,
                proposal_id=proposal_id,
            )
        except Exception:
            record_store.reopen_fleet_change_proposal(proposal_id)
            raise

    return _under_fleet_lock(fleet, _body)


def cli_fleet(args: object) -> int:
    """Run one ``strata fleet`` subcommand. Prints notices and returns 0 or 1.

    Direct subcommands (add-scope, remove-scope, reparent, add-edge,
    remove-edge, describe) apply as the operator. ``apply`` and ``reject``
    act on a pending id, also as the operator. ``reemit`` re-runs emission
    for one applied act, also as the operator.
    """
    db = getattr(args, "db", None)
    fleet_path = getattr(args, "fleet_path", None)
    try:
        fleet, store = _open_cli(db, fleet_path)
    except (FleetChangeError, FleetConfigError, OSError) as exc:
        message = exc.message if isinstance(exc, (FleetChangeError, FleetConfigError)) else str(exc)
        print(message, file=sys.stderr)
        return 1
    try:
        return _cli_dispatch(args, fleet, store)
    except (FleetChangeError, FleetConfigError) as exc:
        print(exc.message, file=sys.stderr)
        return 1
    finally:
        store.close()


def reject(
    fleet: FleetConfig,
    record_store: RecordStore,
    proposal_id: str,
    *,
    approver: Actor,
) -> FleetChangeResult:
    """Reject a pending proposal. Same authority rule as :func:`approve`.

    The owner is recomputed from the fleet file under the lock, not taken
    from the stored ``owner_scope_id``. The proposer cannot reject their own
    proposal.
    """

    def _body() -> FleetChangeResult:
        proposal = _require_pending(record_store, proposal_id)
        _refuse_self_resolution(approver, proposal, verb="reject")
        change = FleetChange(change_type=proposal.change_type, payload=proposal.payload)  # type: ignore[arg-type]
        owner = owner_scope(fleet, change)
        if not actor_qualifies(fleet, approver, owner):
            raise FleetChangeError(
                "not_authorized",
                f"{approver.position} cannot reject {proposal_id}, owned by {owner_label(owner)}.",
            )
        if not record_store.reject_fleet_change_proposal(
            proposal_id, resolved_by=approver.position
        ):
            raise FleetChangeError("not_pending", f"{proposal_id} is not pending.")
        return FleetChangeResult(
            status="rejected",
            proposal_id=proposal_id,
            act_id=None,
            change_type=proposal.change_type,
            proposer_position=proposal.proposer_position,
            approver_position=approver.position,
            owner_scope_id=owner,
            widens_proposer_reach=proposal.widens_proposer_reach,
            changes_proposer_binding=proposal.changes_proposer_binding,
            notices=(),
            backup=None,
        )

    return _under_fleet_lock(fleet, _body)


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Preview:
    owner: str | None
    widens: bool
    binds: bool
    warnings: tuple[str, ...] = ()


def _normalize_payload(change_type: str, payload: dict) -> dict:
    if change_type == "add_scope":
        return {
            "id": _require_str(payload, "id"),
            "name": _require_str(payload, "name"),
            "stratum_id": _require_str(payload, "stratum_id"),
            "parent_id": _optional_str(payload.get("parent_id")),
            "description": _optional_str(payload.get("description")),
            "default_skill": _optional_str(payload.get("default_skill")),
            "permitted_skills": _optional_str_list(payload.get("permitted_skills")),
            "references": _str_list(payload.get("references") or []),
        }
    if change_type == "remove_scope":
        return {"scope_id": _require_str(payload, "scope_id")}
    if change_type == "reparent":
        return {
            "scope_id": _require_str(payload, "scope_id"),
            "new_parent_id": _require_str(payload, "new_parent_id"),
        }
    if change_type in ("add_edge", "remove_edge"):
        return {"from": _require_str(payload, "from"), "to": _require_str(payload, "to")}
    if change_type == "set_automation":
        level = _require_str(payload, "level")
        if level not in AUTOMATION_LEVELS:
            raise FleetChangeError(
                "invalid_change",
                f"automation level {level!r} is not one of {', '.join(AUTOMATION_LEVELS)}.",
            )
        return {"level": level}
    if change_type == "set_setting":
        key = _require_str(payload, "key")
        if "value" not in payload:
            raise FleetChangeError("invalid_change", "set_setting requires value (null unsets).")
        value = payload["value"]
        # an unset names a real setting too; it has no value to check
        why = None if value is None and key in OVERRIDABLE else refusal(key, value)
        if why is not None:
            raise FleetChangeError("invalid_change", f"{why}.")
        return {"scope_id": _require_str(payload, "scope_id"), "key": key, "value": value}
    if change_type == "rename":
        name = collapse(_require_str(payload, "name"))
        if not name:
            raise FleetChangeError("invalid_change", "rename requires a name.")
        return {"scope_id": _require_str(payload, "scope_id"), "name": payload["name"]}
    if change_type == "set_skills":
        if not {"permitted_skills", "default_skill"} <= payload.keys():
            raise FleetChangeError(
                "invalid_change",
                "set_skills requires permitted_skills and default_skill (null unsets).",
            )
        return {
            "scope_id": _require_str(payload, "scope_id"),
            "permitted_skills": _optional_str_list(payload["permitted_skills"]),
            "default_skill": _optional_str(payload["default_skill"]),
        }
    if change_type == "set_layer":
        ordinal = payload.get("stratum_ordinal")
        if ordinal is not None and (not isinstance(ordinal, int) or isinstance(ordinal, bool)):
            raise FleetChangeError("invalid_change", "stratum_ordinal must be a whole number.")
        return {
            "scope_id": _require_str(payload, "scope_id"),
            "stratum_id": _require_str(payload, "stratum_id"),
            "stratum_name": _optional_str(payload.get("stratum_name")),
            "stratum_ordinal": ordinal,
        }
    if "description" not in payload:
        raise FleetChangeError("invalid_change", "describe requires description.")
    return {
        "scope_id": _require_str(payload, "scope_id"),
        "description": _optional_str(payload.get("description")),
    }


def _require_str(payload: dict, key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise FleetChangeError("invalid_change", f"{key} must be a non-empty string.")
    return value.strip()


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise FleetChangeError("invalid_change", "Expected a string or null.")
    stripped = value.strip()
    return stripped or None


def _every_nonempty_str(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value)


def _str_list(value: object) -> list[str]:
    if not _every_nonempty_str(value):
        raise FleetChangeError("invalid_change", "references must be a list of scope ids.")
    return [item.strip() for item in value]


def _optional_str_list(value: object) -> list[str] | None:
    if value is None:
        return None
    if not _every_nonempty_str(value):
        raise FleetChangeError("invalid_change", "permitted_skills must be a list of strings.")
    return [item.strip() for item in value]


def _preview(fleet: FleetConfig, change: FleetChange, proposer: Actor) -> _Preview:
    _refuse_wider_reach(fleet, change, proposer)
    raw = _read_raw(fleet)
    updated = _transform(copy.deepcopy(raw), change)
    _validate_document(updated)
    report = _id_report(raw, updated)  # only the ids this change ADDS are checked (ADR 0002 D2)
    if report.refusals:
        raise FleetChangeError("invalid_id", " ".join(report.refusals))
    owner = owner_scope(fleet, change)
    widens, binds = change_flags(fleet, change, proposer.scope_id)
    warnings = (
        *report.warnings,
        *_same_name(updated, change),
        *_skills_without_folders(fleet, change),
    )
    return _Preview(owner=owner, widens=widens, binds=binds, warnings=warnings)


def _skills_without_folders(fleet: FleetConfig, change: FleetChange) -> tuple[str, ...]:
    """A warning, not a refusal: a skill is a name a session binds, with or without a folder."""
    if change.change_type != "set_skills":
        return ()
    default = change.payload["default_skill"]
    named = {*(change.payload["permitted_skills"] or []), *([default] if default else [])}
    unknown = sorted(named - set(skills_on_disk(fleet)))
    if not unknown:
        return ()
    listed = ", ".join(unknown)
    return (
        f"No skill folder for {listed} under .claude/skills; agents can still bind it by name.",
    )


def _same_name(updated: dict, change: FleetChange) -> tuple[str, ...]:
    """A warning when a rename gives a scope a name another one has: the Console shows names."""
    if change.change_type != "rename":
        return ()
    name = collapse(change.payload["name"]).casefold()
    others = [
        str(entry.get("id"))
        for entry in updated["scopes"]
        if entry.get("id") != change.payload["scope_id"]
        and str(entry.get("name", "")).casefold() == name
    ]
    if not others:
        return ()
    return (f"{', '.join(others)} already has that name; the two will look alike.",)


# Tests set this to pause inside an apply while the fleet file lock is held,
# after the file has been replaced and before the act is recorded. Production
# leaves it unset.
_apply_lock_hook: Callable[[], None] | None = None


def _apply(
    fleet: FleetConfig,
    record_store: RecordStore,
    change: FleetChange,
    preview: _Preview,
    *,
    proposer_position: str,
    approver_position: str,
    proposal_id: str | None,
) -> FleetChangeResult:
    touched = _touched_scope_ids(fleet, change)
    before = _topology(fleet, touched, change)
    replaced = _replaces_human_review(fleet, change)
    details = None
    if change.change_type == "set_automation":  # no scope holds it, so no snapshot can
        details = {"automation": {"from": fleet.automation, "to": change.payload["level"]}}
    backup = fleet.mutate(lambda raw: _transform(raw, change))
    after = _topology(fleet, touched, change)
    hook = _apply_lock_hook
    if hook is not None:
        hook()
    try:
        act = record_fleet_structure_act(
            record_store=record_store,
            change_type=change.change_type,
            proposer_position=proposer_position,
            approver_position=approver_position,
            widens_proposer_reach=preview.widens,
            changes_proposer_binding=preview.binds,
            owner_scope_id=preview.owner,
            before_topology=before,
            after_topology=after,
            proposal_id=proposal_id,
            details=details,
        )
    except Exception:
        _rollback(fleet, backup)
        raise
    # The act row is committed. Emission runs under the same fleet lock the
    # caller of _apply already holds. StructureEmissionError does not roll
    # the file or the act back: those are the truth, and the core records
    # the failure.
    labels = (*_label_notices(change), *([replaced] if replaced else []))
    notices: tuple[str, ...] = (*preview.warnings, *labels)
    try:
        change_events.emit_structure_change(act.id, record_store=record_store)
    except change_events.StructureEmissionError:
        _logger.warning(
            "structure emission failed for %s; the applied change stands",
            act.id,
            exc_info=True,
        )
        notices = (*preview.warnings, *labels, _emission_failed_notice(act.id))
    return FleetChangeResult(
        status="applied",
        proposal_id=proposal_id,
        act_id=act.id,
        change_type=change.change_type,
        proposer_position=proposer_position,
        approver_position=approver_position,
        owner_scope_id=preview.owner,
        widens_proposer_reach=preview.widens,
        changes_proposer_binding=preview.binds,
        notices=notices,
        backup=str(backup),
    )


def _is_scope_automation(change: FleetChange) -> bool:
    """A scope's own automation mode (#318): what is held there, so the operator's alone."""
    return change.change_type == "set_setting" and change.payload.get("key") == "automation"


def _replaces_human_review(fleet: FleetConfig, change: FleetChange) -> str | None:
    """The sentence for setting a mode on a scope whose ``human_review: 1`` decided until now."""
    if not _is_scope_automation(change) or change.payload["value"] is None:
        return None
    scope = fleet.get_scope(change.payload["scope_id"])
    if scope is None or scope.human_review < 1:
        return None
    mode = change.payload["value"]
    lead = f"scope {scope.id}: automation {mode} replaces its human_review: 1"
    if mode == "auto":  # looser than the manual human_review gave: say what a person loses
        return (
            f"{lead}; directive changes in this scope no longer wait for a person "
            "(unset automation to go back)."
        )
    if mode == "supervised":
        return (
            f"{lead}; new directives in this scope no longer wait for a person, only retires "
            "and supersedes do (unset automation to go back)."
        )
    return (
        f"{lead}, which no longer decides what is held there (unset automation to go back to it)."
    )


def _label_notices(change: FleetChange) -> tuple[str, ...]:
    """The one-line sentences for a new name or description that has a line break (spec 03a)."""
    notes: list[str] = []
    if change.change_type in ("add_scope", "rename"):
        collapse_noting(change.payload.get("name"), "name", notes)
    if change.change_type in ("add_scope", "describe"):
        collapse_noting(change.payload.get("description"), "description", notes)
    if change.change_type == "set_setting":
        sentence = caution(change.payload["key"], change.payload["value"])
        if sentence is not None:
            notes.append(sentence)
    return tuple(notes)


def _pending_result(proposal: FleetChangeProposal) -> FleetChangeResult:
    return FleetChangeResult(
        status="pending",
        proposal_id=proposal.id,
        act_id=None,
        change_type=proposal.change_type,
        proposer_position=proposal.proposer_position,
        approver_position=None,
        owner_scope_id=proposal.owner_scope_id,
        widens_proposer_reach=proposal.widens_proposer_reach,
        changes_proposer_binding=proposal.changes_proposer_binding,
        notices=_label_notices(FleetChange(proposal.change_type, proposal.payload)),
        backup=None,
    )


def _require_pending(record_store: RecordStore, proposal_id: str) -> FleetChangeProposal:
    try:
        proposal = record_store.get_fleet_change_proposal(proposal_id)
    except KeyError as exc:
        raise FleetChangeError("not_found", f"No fleet change {proposal_id}.") from exc
    if proposal.status != "pending":
        raise FleetChangeError("not_pending", f"{proposal_id} is {proposal.status}, not pending.")
    return proposal


def _rollback(fleet: FleetConfig, backup: Path) -> None:
    """Put the backup bytes back. Caller holds the fleet file lock."""
    assert fleet._path is not None
    replace_fleet_bytes(fleet._path, backup.read_bytes())
    fleet.reload_from_disk()


def _scope_of_position(position: str) -> str:
    """The scope a PENDING proposal came from. The operator's own changes never wait, so a pending
    proposal always came from a scope: ``scope:<id>`` is that scope, and a bare ``operator`` written
    before positions were tagged was a scope called ``operator``."""
    return position.removeprefix("scope:") if position.startswith("scope:") else position


def _refuse_self_resolution(approver: Actor, proposal: FleetChangeProposal, *, verb: str) -> None:
    """The scope that proposed a change cannot be the one that decides it."""
    if approver.scope_id is not None and approver.scope_id == _scope_of_position(
        proposal.proposer_position
    ):
        raise FleetChangeError(
            "approver_is_proposer",
            f"{approver.position} proposed {proposal.id} and cannot {verb} it.",
        )


def _under_fleet_lock(fleet: FleetConfig, body):  # noqa: ANN001, ANN202
    """Re-read *fleet* and run *body* while holding the file lock.

    *body* sees the file as it is now. Owner, flags, the delegation refusal,
    the transform, the write, and the recorded act all happen before the lock
    is released. Approve and reject claim the proposal inside the same hold.
    The lock is the same one :func:`strata.fleet_config.replace_fleet_bytes`
    takes, so a Console save cannot land in the middle of this section.
    """
    path = fleet._path
    if path is None:
        raise FleetChangeError("no_fleet_file", "This fleet is not backed by a file.")
    with fleet_file_lock(path):
        fleet.reload_from_disk()
        return body()


def _read_raw(fleet: FleetConfig) -> dict:
    assert fleet._path is not None
    raw = yaml.safe_load(fleet._path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise FleetChangeError("invalid_change", "fleet.yaml must be a mapping.")
    raw.setdefault("strata", [])
    raw.setdefault("scopes", [])
    raw.setdefault("edges", [])
    return raw


def _validate_document(raw: dict) -> None:
    try:
        candidate = FleetConfig.model_validate(raw)
    except ValidationError as exc:
        raise _schema_error_to_fleet_config_error(exc, raw) from exc
    _validate(candidate)


def _document(raw: dict) -> tuple[FleetConfig, list]:
    try:
        config = FleetConfig.model_validate(raw)
    except ValidationError as exc:
        raise _schema_error_to_fleet_config_error(exc, raw) from exc
    return config, list(_resolve_edges(config))


def _transform(raw: dict, change: FleetChange) -> dict:
    raw.setdefault("strata", [])
    raw.setdefault("scopes", [])
    raw.setdefault("edges", [])
    kind = change.change_type
    if kind == "add_scope":
        return _transform_add(raw, change.payload)
    if kind == "remove_scope":
        return _transform_remove(raw, change.payload["scope_id"])
    if kind == "reparent":
        return _transform_reparent(raw, change.payload["scope_id"], change.payload["new_parent_id"])
    if kind == "add_edge":
        return _transform_add_edge(raw, change.payload["from"], change.payload["to"])
    if kind == "remove_edge":
        return _transform_remove_edge(raw, change.payload["from"], change.payload["to"])
    if kind == "set_automation":
        raw["automation"] = change.payload["level"]
        return raw
    if kind == "set_setting":
        return _transform_set_setting(raw, **change.payload)
    if kind == "rename":
        _scope_entry(raw, change.payload["scope_id"])["name"] = collapse(change.payload["name"])
        return raw
    if kind == "set_skills":
        return _transform_set_skills(raw, **change.payload)
    if kind == "set_layer":
        return _transform_set_layer(raw, **change.payload)
    return _transform_describe(raw, change.payload["scope_id"], change.payload["description"])


def _transform_add(raw: dict, payload: dict) -> dict:
    config, _resolutions = _document(raw)
    scope_id = payload["id"]
    early = check_new_id(scope_id)  # first, so the answer is about the id, not a lookalike
    if early.refusals:
        raise FleetChangeError("invalid_id", " ".join(early.refusals))
    if config.get_scope(scope_id) is not None:
        raise FleetChangeError("duplicate_scope_id", f"Scope {scope_id!r} already exists.")
    # One line (spec 03a): a NEW name or description. What fleet.yaml already holds is not touched.
    name = collapse(payload["name"]) or scope_id
    entry: dict = {"id": scope_id, "name": name, "stratum_id": payload["stratum_id"]}
    description = collapse(payload.get("description"))
    if description:
        entry["description"] = description
    if payload.get("default_skill"):
        entry["default_skill"] = payload["default_skill"]
    if payload.get("permitted_skills") is not None:
        entry["permitted_skills"] = list(payload["permitted_skills"])
    raw["scopes"].append(entry)
    parent_id = payload.get("parent_id")
    if parent_id:
        raw["edges"].append({"from": scope_id, "to": parent_id, "kind": "chain"})
    for target in payload.get("references") or []:
        raw["edges"].append({"from": scope_id, "to": target, "kind": "reference"})
    return raw


def _transform_remove(raw: dict, scope_id: str) -> dict:
    _config, resolutions = _document(raw)
    if not any(entry.get("id") == scope_id for entry in raw["scopes"]):
        raise FleetChangeError("scope_not_found", f"Scope {scope_id!r} is not in the fleet.")
    children = [item.from_ for item in resolutions if item.kind == "chain" and item.to == scope_id]
    if children:
        listed = ", ".join(sorted(children))
        raise FleetChangeError(
            "scope_has_children",
            f"Scope {scope_id!r} still has chain children ({listed}); "
            "re-parent or remove them first.",
        )
    blocking = [
        f"{item.from_} -> {item.to}"
        for item in resolutions
        if item.kind == "reference" and (item.from_ == scope_id or item.to == scope_id)
    ]
    if blocking:
        listed = ", ".join(blocking)
        raise FleetChangeError(
            "scope_has_edges",
            f"Scope {scope_id!r} still has edges ({listed}); remove those edges first.",
        )
    raw["scopes"] = [entry for entry in raw["scopes"] if entry.get("id") != scope_id]
    raw["edges"] = [
        entry
        for entry, item in zip(raw["edges"], resolutions, strict=True)
        if item.from_ != scope_id and item.to != scope_id
    ]
    return raw


def _transform_reparent(raw: dict, scope_id: str, new_parent_id: str) -> dict:
    _config, resolutions = _document(raw)
    if not any(entry.get("id") == scope_id for entry in raw["scopes"]):
        raise FleetChangeError("scope_not_found", f"Scope {scope_id!r} is not in the fleet.")
    if not any(entry.get("id") == new_parent_id for entry in raw["scopes"]):
        raise FleetChangeError("scope_not_found", f"Scope {new_parent_id!r} is not in the fleet.")
    if scope_id == new_parent_id:
        raise FleetChangeError("self_parent", f"Scope {scope_id!r} cannot be its own parent.")
    index = next(
        (
            i
            for i, item in enumerate(resolutions)
            if item.kind == "chain" and item.from_ == scope_id
        ),
        None,
    )
    current = None if index is None else resolutions[index].to
    if current == new_parent_id:
        raise FleetChangeError(
            "no_change", f"Scope {scope_id!r} is already parented at {new_parent_id!r}."
        )
    edge = {"from": scope_id, "to": new_parent_id, "kind": "chain"}
    held = {entry.get("id"): entry for entry in raw["scopes"]}
    ordinals = {layer.get("id"): layer.get("ordinal") for layer in raw["strata"]}
    below, above = (ordinals.get(held[s].get("stratum_id")) for s in (scope_id, new_parent_id))
    if below is not None and above is not None and below - above != 1:
        child, parent = (held[s].get("name", s) for s in (scope_id, new_parent_id))
        raise FleetChangeError(
            "wrong_layer",
            f"{child} can only sit below a scope in the layer directly above its own; "
            f"{parent} is not there.",
        )
    if index is None:
        raw["edges"].append(edge)
    else:
        raw["edges"][index] = edge
    return raw


def _transform_add_edge(raw: dict, reader: str, source: str) -> dict:
    _config, resolutions = _document(raw)
    for item in resolutions:
        if item.kind == "reference" and item.from_ == reader and item.to == source:
            raise FleetChangeError("edge_exists", f"{reader!r} already reads {source!r}.")
    raw["edges"].append({"from": reader, "to": source, "kind": "reference"})
    return raw


def _transform_remove_edge(raw: dict, reader: str, source: str) -> dict:
    _config, resolutions = _document(raw)
    found = next(
        (i for i, item in enumerate(resolutions) if item.from_ == reader and item.to == source),
        None,
    )
    if found is None:
        raise FleetChangeError("edge_not_found", f"No edge from {reader!r} to {source!r}.")
    if resolutions[found].kind != "reference":
        raise FleetChangeError(
            "not_a_reference_edge",
            f"The edge from {reader!r} to {source!r} is a chain edge. Re-parent to move it.",
        )
    del raw["edges"][found]
    return raw


def _transform_set_setting(raw: dict, scope_id: str, key: str, value: int | None) -> dict:
    for entry in raw["scopes"]:
        if isinstance(entry, dict) and entry.get("id") == scope_id:
            current = entry.get("settings")
            settings = dict(current) if isinstance(current, dict) else {}
            if value is None:
                settings.pop(key, None)
            else:
                settings[key] = value
            if key in PAIR:
                why = resulting_pair_refusal(settings, memory_settings.project_config_path())
                if why is not None:
                    raise FleetChangeError("invalid_change", f"{why}.")
            entry.pop(key, None)  # a flat one did nothing; do not leave two
            if settings:
                entry["settings"] = settings
            else:
                entry.pop("settings", None)
            return raw
    raise FleetChangeError("unknown_scope", f"No scope {scope_id}.")


def _scope_entry(raw: dict, scope_id: str) -> dict:
    for entry in raw["scopes"]:
        if isinstance(entry, dict) and entry.get("id") == scope_id:
            return entry
    raise FleetChangeError("scope_not_found", f"Scope {scope_id!r} is not in the fleet.")


def _transform_set_skills(
    raw: dict, scope_id: str, permitted_skills: list[str] | None, default_skill: str | None
) -> dict:
    entry = _scope_entry(raw, scope_id)
    if permitted_skills == []:
        raise FleetChangeError(
            "invalid_change",
            "An empty list of skills permits none. To allow any skill, leave the list out.",
        )
    for key, value in (("permitted_skills", permitted_skills), ("default_skill", default_skill)):
        if value is None:
            entry.pop(key, None)
        else:
            entry[key] = value
    return raw


def _edge_kinds(raw: dict) -> set[tuple[str, str, str]]:
    """Each edge as it reads now: ``(from, to, kind)``."""
    return {(e.from_, e.to, e.kind) for e in _document(raw)[1]}


def _transform_set_layer(
    raw: dict,
    scope_id: str,
    stratum_id: str,
    stratum_name: str | None,
    stratum_ordinal: int | None,
) -> dict:
    entry = _scope_entry(raw, scope_id)
    declared = {s.get("id") for s in raw["strata"]}
    new = stratum_name is not None or stratum_ordinal is not None
    if stratum_id in declared:
        if new:
            raise FleetChangeError(
                "duplicate_stratum_id",
                f"Layer {stratum_id!r} already exists; it takes no new name or ordinal.",
            )
        if entry.get("stratum_id") == stratum_id:
            raise FleetChangeError(
                "no_change", f"Scope {scope_id!r} is already in layer {stratum_id!r}."
            )
    elif not collapse(stratum_name) or stratum_ordinal is None:
        raise FleetChangeError(
            "invalid_change",
            f"Layer {stratum_id!r} is new: give it a name and an ordinal.",
        )
    elif any(s.get("ordinal") == stratum_ordinal for s in raw["strata"]):
        raise FleetChangeError(
            "duplicate_ordinal", f"Another layer already has ordinal {stratum_ordinal}."
        )
    before = _edge_kinds(raw)
    if new:
        raw["strata"].append(
            {"id": stratum_id, "name": collapse(stratum_name), "ordinal": stratum_ordinal}
        )
    entry["stratum_id"] = stratum_id
    broken = (
        f"Scope {scope_id!r} cannot move to layer {stratum_id!r}: it would change what an "
        "edge means."
    )
    try:
        after = _edge_kinds(raw)
    except FleetConfigError as exc:
        raise FleetChangeError("invalid_edge", f"{broken} {exc.message}") from exc
    if after != before:
        raise FleetChangeError("invalid_edge", broken)
    return raw


def _transform_describe(raw: dict, scope_id: str, description: str | None) -> dict:
    description = collapse(description)  # one line (spec 03a)
    for entry in raw["scopes"]:
        if entry.get("id") != scope_id:
            continue
        if description:
            entry["description"] = description
        else:
            entry.pop("description", None)
        return raw
    raise FleetChangeError("scope_not_found", f"Scope {scope_id!r} is not in the fleet.")


def _refuse_wider_reach(fleet: FleetConfig, change: FleetChange, proposer: Actor) -> None:
    """A scope may not create a child whose reference edges it cannot already reach."""
    if proposer.scope_id is None or change.change_type != "add_scope":
        return
    parent_id = change.payload.get("parent_id")
    if parent_id is None or not _is_at_or_under(fleet, parent_id, proposer.scope_id):
        return
    reachable = _reachable(fleet, proposer.scope_id)
    extra = [target for target in change.payload.get("references") or [] if target not in reachable]
    if extra:
        raise FleetChangeError(
            "wider_reach",
            f"Scope {change.payload['id']!r} would read {extra}, which "
            f"{proposer.scope_id!r} cannot reach.",
        )


def _reachable(fleet: FleetConfig, scope_id: str) -> set[str]:
    reached = {scope_id}
    reached.update(scope.id for scope in fleet.inter_stratum_ancestors(scope_id))
    reached.update(scope.id for scope in fleet.chain_descendants(scope_id))
    reached.update(scope.id for scope in fleet.references_from(scope_id))
    return reached


def _is_ancestor(fleet: FleetConfig, ancestor_id: str, scope_id: str) -> bool:
    return any(scope.id == ancestor_id for scope in fleet.inter_stratum_ancestors(scope_id))


def _is_at_or_under(fleet: FleetConfig, scope_id: str, ancestor_id: str) -> bool:
    return scope_id == ancestor_id or _is_ancestor(fleet, ancestor_id, scope_id)


def _lca(fleet: FleetConfig, scope_ids: list[str]) -> str | None:
    chains: list[list[str]] = []
    for scope_id in scope_ids:
        if fleet.get_scope(scope_id) is None:
            return None
        chains.append([scope.id for scope in fleet.inter_stratum_ancestors(scope_id)] + [scope_id])
    if not chains:
        return None
    common = set(chains[0])
    for chain in chains[1:]:
        common &= set(chain)
    if not common:
        return None
    best = None
    best_index = -1
    for index, scope_id in enumerate(chains[0]):
        if scope_id in common and index > best_index:
            best = scope_id
            best_index = index
    return best


def _touched_scope_ids(fleet: FleetConfig, change: FleetChange) -> list[str]:
    payload = change.payload
    if change.change_type == "add_scope":
        return [payload["id"]]
    if change.change_type in ("remove_scope", "reparent", "describe", *sorted(OPERATOR_ONLY)):
        return [payload["scope_id"]]
    if change.change_type in ("set_automation", "set_setting"):
        return []
    return [payload["from"], payload["to"]]


def _topology(fleet: FleetConfig, scope_ids: list[str], change: FleetChange) -> dict:
    """Parent and reference edges for each touched scope, as they stand now.

    A ``reparent`` act also records, on the moved scope, ``chain`` (ancestors,
    root-first, not including itself) and ``descendants`` (its chain subtree
    ids, not including itself). Emission reads this snapshot later and never
    today's fleet. Other change types keep parent and references only.
    """
    moved = change.payload["scope_id"] if change.change_type == "reparent" else None
    snapshot: dict = {}
    # the one scope the change is on; its entry also says what it was called and held
    on = change.payload.get("scope_id") or change.payload.get("from") or change.payload.get("id")
    if change.change_type == "set_setting":
        scope_ids = [on]
    for scope_id in scope_ids:
        scope = fleet.get_scope(scope_id)
        if scope is None:
            snapshot[scope_id] = None
            continue
        parent = fleet.inter_stratum_parent(scope_id)
        entry: dict = {
            "parent": None if parent is None else parent.id,
            "references": [item.id for item in fleet.references_from(scope_id)],
        }
        if scope_id == moved:
            entry["chain"] = [item.id for item in fleet.inter_stratum_ancestors(scope_id)]
            entry["descendants"] = [item.id for item in fleet.chain_descendants(scope_id)]
        if scope_id == on:
            entry.update(_details(scope, change))
        snapshot[scope_id] = entry
    return snapshot


def _details(scope: Any, change: FleetChange) -> dict:  # noqa: ANN401
    details = {
        "name": scope.name,
        "stratum_id": scope.stratum_id,
        "permitted_skills": scope.permitted_skills,
        "default_skill": scope.default_skill,
        "description": scope.description,
    }
    if change.change_type == "set_setting":
        key = change.payload["key"]
        held = scope.settings if isinstance(scope.settings, dict) else {}
        details["setting"] = {"key": key, "value": held.get(key)}
    return details


def _open_cli(db: str | None, fleet_path: str | None) -> tuple[FleetConfig, RecordStore]:
    from strata.migrator import run_migrations
    from strata.project_config import resolve_storage_paths

    paths = resolve_storage_paths()
    db_path = db or paths.db_path
    path = Path(fleet_path or paths.fleet_yaml_path)
    if not path.is_file():
        raise FleetChangeError("no_fleet", f"No fleet.yaml at {path}.")
    run_migrations(db_path)
    return FleetConfig.load(path), RecordStore(db_path)


def _cli_dispatch(args: object, fleet: FleetConfig, store: RecordStore) -> int:
    command = getattr(args, "fleet_command", None)
    if command == "skills":
        report = skill_list(fleet)
        print(json.dumps(report) if args.json else format_skills(report))
        return 0
    operator = Actor(None)
    if command == "pending":
        _print_pending(list_approvable(fleet, store, operator))
        return 0
    if command == "apply":
        result = approve(fleet, store, args.change_id, approver=operator)
        _print_result(result)
        return 0
    if command == "reject":
        result = reject(fleet, store, args.change_id, approver=operator)
        _print_result(result)
        return 0
    if command == "reemit":
        return _reemit(store, args.act_id)
    if command == "show":
        return _show(fleet)
    change = _change_from_cli(args, command)
    result = apply_as_operator(fleet, store, change)
    _print_result(result)
    return 0


def _raw_automation(fleet: FleetConfig) -> object | None:
    """The ``automation`` value as written in fleet.yaml, or None when absent or unreadable (the
    loader fails open to auto on an unknown value, so the model no longer holds the typo)."""
    path = fleet._path  # noqa: SLF001
    if path is None:
        return None
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None
    return data.get("automation") if isinstance(data, dict) else None


def _show(fleet: FleetConfig) -> int:
    """``strata fleet show``: the fleet's automation level and each scope's effective level."""
    raw = _raw_automation(fleet)
    if raw is not None and raw not in AUTOMATION_LEVELS:
        print(
            f"WARNING: fleet.yaml automation {raw!r} is not one of "
            f"{', '.join(AUTOMATION_LEVELS)}; the fleet runs as 'auto' (nothing is held). "
            "Fix the value."
        )
    print(f"automation: {fleet.automation_line()}")
    for scope in fleet.scopes:
        mode, source = fleet.scope_automation(scope.id)
        print(f"  {scope.id}: {mode} ({source})")
    settings = get_settings()
    fleet_set = "summary_max_words" in settings.model_fields_set
    print("summary_max_words:")
    for scope in fleet.scopes:
        value, source = scope_setting(
            scope, "summary_max_words", settings.summary_max_words, fleet_set=fleet_set
        )
        print(f"  {scope.id}: {value} ({source})")
    return 0


def _change_from_cli(args: object, command: str | None) -> FleetChange:
    if command == "add-scope":
        return parse_change(
            "add_scope",
            {
                "id": args.scope_id,
                "name": args.name,
                "stratum_id": args.stratum_id,
                "parent_id": getattr(args, "parent_id", None),
                "description": getattr(args, "description", None),
                "references": list(getattr(args, "reference", None) or []),
            },
        )
    if command == "remove-scope":
        return parse_change("remove_scope", {"scope_id": args.scope_id})
    if command == "reparent":
        return parse_change(
            "reparent",
            {"scope_id": args.scope_id, "new_parent_id": args.new_parent_id},
        )
    if command == "add-edge":
        return parse_change("add_edge", {"from": args.edge_from, "to": args.edge_to})
    if command == "remove-edge":
        return parse_change("remove_edge", {"from": args.edge_from, "to": args.edge_to})
    if command == "set-automation":
        return parse_change("set_automation", {"level": args.level})
    if command == "set":
        if (args.value is None) != args.unset:
            raise FleetChangeError("invalid_change", "Give a value or --unset, not both.")
        value: object = args.value
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value)
        return parse_change(
            "set_setting", {"scope_id": args.scope_id, "key": args.key, "value": value}
        )
    if command == "rename":
        return parse_change("rename", {"scope_id": args.scope_id, "name": args.name})
    if command == "set-skills":
        listed = None
        if args.permitted is not None:
            listed = [s.strip() for s in args.permitted.split(",") if s.strip()]
        return parse_change(
            "set_skills",
            {
                "scope_id": args.scope_id,
                "permitted_skills": listed,
                "default_skill": args.default,
            },
        )
    if command == "set-layer":
        return parse_change(
            "set_layer",
            {
                "scope_id": args.scope_id,
                "stratum_id": args.stratum_id,
                "stratum_name": args.name,
                "stratum_ordinal": args.ordinal,
            },
        )
    if command == "describe":
        return parse_change(
            "describe",
            {"scope_id": args.scope_id, "description": args.description},
        )
    raise FleetChangeError("invalid_change", f"Unknown fleet command {command!r}.")


def _print_pending(proposals: list[FleetChangeProposal]) -> None:
    if not proposals:
        print("No pending fleet changes.")
        return
    for proposal in proposals:
        owner = owner_label(proposal.owner_scope_id)
        phrases = flag_phrases(
            widens=proposal.widens_proposer_reach,
            binds=proposal.changes_proposer_binding,
        )
        flag_text = "; ".join(phrases) if phrases else "none"
        print(
            f"{proposal.id}  {proposal.change_type}  "
            f"proposer {proposal.proposer_position}  owner {owner}"
        )
        print(f"  flags: {flag_text}")
        print(f"  payload: {json.dumps(proposal.payload, sort_keys=True)}")


def _print_result(result: FleetChangeResult) -> None:
    label = result.proposal_id or result.change_type
    act = result.act_id or "-"
    print(f"{result.status} {label} act {act} approver {result.approver_position or '-'}")
    for line in result.notices:
        print(line)
    if result.backup:
        print(f"backup: {result.backup}")


def _reemit(store: RecordStore, act_id: str) -> int:
    """Operator re-run of emission for one act. Idempotent per receiver.

    ``already emitted`` means ``unemitted_receivers(record_store, act_id) == []``:
    every recorded receiver already has an event, or the change type owes none.
    That path does not call the engine again. Otherwise ``emit_structure_change``
    tells the receivers still owed. ``StructureEmissionError`` prints the
    failure notice and returns 1.
    """
    try:
        store.get_fleet_structure_act(act_id)
    except KeyError:
        print(f"No fleet structure act {act_id}.", file=sys.stderr)
        return 1
    if change_events.unemitted_receivers(store, act_id) == []:
        print("already emitted")
        return 0
    try:
        emitted = change_events.emit_structure_change(act_id, record_store=store)
    except change_events.StructureEmissionError:
        print(_emission_failed_notice(act_id), file=sys.stderr)
        return 1
    _print_emitted(emitted)
    return 0


def _print_emitted(emitted: object) -> None:
    if isinstance(emitted, str):
        print(emitted)
        return
    print(json.dumps(emitted, sort_keys=True, default=str))


def _emission_failed_notice(act_id: str) -> str:
    return f"Structure emission failed for {act_id}; run `strata fleet reemit {act_id}`."


def _conflict_lines_from_core(events: list[dict]) -> list[str]:
    """Lines from ``structure_conflict_lines`` only. Nothing is re-derived from text."""
    found: list[str] = []
    seen: set[str] = set()
    for event in events:
        lines = change_events.structure_conflict_lines(event)
        for line in change_events.label_unchecked(event, lines):
            if isinstance(line, str) and line not in seen:
                seen.add(line)
                found.append(line)
    return found


def unemitted_structure_acts(record_store: RecordStore) -> list[tuple[str, str]]:
    """``remove_edge`` and ``reparent`` acts that still owe a receiver.

    Emitted means ``unemitted_receivers(record_store, act_id) == []``.
    """
    missing: list[tuple[str, str]] = []
    for act in record_store.list_fleet_structure_acts():
        if act.change_type not in ("remove_edge", "reparent"):
            continue
        if change_events.unemitted_receivers(record_store, act.id) == []:
            continue
        missing.append((act.id, act.change_type))
    return missing


# each level's sentence, as REFERENCE.md says it and the Fleet page shows it
_HELD_AT = {
    "auto": "nothing is held",
    "supervised": "a retire or a supersede is held for you; an addition still applies",
    "manual": "every directive change is held for you",
}


def _capitalised(words: str) -> str:
    return words[:1].upper() + words[1:]


def _event_sentence(event: dict, fleet: FleetConfig | None) -> str:
    scope_id = event.get("scope_id")
    scope = None if fleet is None else fleet.get_scope(scope_id)
    name = scope_id if scope is None else scope.name
    kind = str(event.get("kind"))
    said = {
        change_events.CHAIN_CHANGED: "the scopes above it changed",
        change_events.CHANNEL_REMOVED: "it no longer reads a source",
    }.get(kind, kind.replace("_", " "))
    return f"{name} was told {said}"


def act_sentence(act: Any, fleet: FleetConfig | None) -> str:  # noqa: ANN401
    """What an applied act changed, with scopes by name."""
    unknown = _capitalised(f"{act.change_type} by {act.proposer_position}, details not recorded")
    before, after = act.before_topology, act.after_topology
    if act.change_type == "set_automation":
        said = _capitalised(f"{act.proposer_position} changed who decides directive changes")
        level = (act.details or {}).get("automation")
        if not level:
            return f"{said}, details not recorded"
        old, new = level["from"], level["to"]
        return f"{said}: from {old.capitalize()} to {new.capitalize()} ({_HELD_AT[new]})."
    found = next(
        (
            scope_id
            for snapshot in (after, before)
            for scope_id, entry in snapshot.items()
            if isinstance(entry, dict) and "name" in entry
        ),
        None,
    )
    if found is None:
        return unknown
    was, now = before.get(found) or {}, after.get(found) or {}
    name = (now or was)["name"]

    def named(scope_id: str) -> str:
        scope = None if fleet is None else fleet.get_scope(scope_id)
        return scope_id if scope is None else scope.name

    def below(verb: str) -> str:
        parent = now.get("parent")
        return f"{name} {verb} below {named(parent)}" if parent else f"{name} {verb}"

    kind = act.change_type
    if kind == "add_scope":
        return below("added")
    if kind == "remove_scope":
        return f"{name} removed"
    if kind == "reparent":
        return below("moved")
    if kind in ("add_edge", "remove_edge"):
        more, fewer = (now, was) if kind == "add_edge" else (was, now)
        read = [s for s in more.get("references", []) if s not in fewer.get("references", [])]
        verb = "now reads" if kind == "add_edge" else "no longer reads"
        return f"{name} {verb} {', '.join(map(named, read))}"
    if kind == "describe":
        purpose = now.get("description")
        return f"{name}: purpose set to “{purpose}”" if purpose else f"{name}: purpose removed"
    if kind == "rename":
        return f"{was['name']} renamed to {now['name']}"
    if kind == "set_skills":
        listed = now.get("permitted_skills")
        allowed = "any skill" if listed is None else " and ".join(listed)
        default = now.get("default_skill")
        return f"{name} may use {allowed}, " + (f"default {default}" if default else "no default")
    if kind == "set_layer":
        layers = {} if fleet is None else {s.id: s.name for s in fleet.strata}
        layer = now.get("stratum_id")
        return f"{name} moved to layer {layers.get(layer, layer)}"
    if kind == "set_setting" and (now.get("setting") or {}).get("key") == "automation":
        value = now["setting"].get("value")
        if value is None:
            return f"{name}: its own automation mode removed"
        return f"{name}: automation set to {value}"
    if kind == "set_setting":
        value = (now.get("setting") or {}).get("value")
        if value is None:
            return f"{name}: word budget back to the fleet's"
        return f"{name}: word budget set to {value}"
    return unknown


def structure_act_views(record_store: RecordStore, fleet: FleetConfig | None = None) -> list[dict]:
    """Applied acts with the events and conflict lines the core reports. Read-only.

    Events come from ``events_for_act`` and lines from ``structure_conflict_lines``.
    This does not read event or contribution text.
    """
    views: list[dict] = []
    for act in record_store.list_fleet_structure_acts():
        events = change_events.events_for_act(record_store, act.id)
        views.append(
            {
                "id": act.id,
                "change_type": act.change_type,
                "summary": act_sentence(act, fleet),
                "proposer_position": act.proposer_position,
                "approver_position": act.approver_position,
                "owner_scope_id": act.owner_scope_id,
                "created_at": act.created_at,
                "events": [
                    {
                        "id": event.get("id"),
                        "kind": event.get("kind"),
                        "summary": _event_sentence(event, fleet),
                        "scope_id": event.get("scope_id"),
                        "created_at": event.get("created_at"),
                    }
                    for event in events
                ],
                "conflict_lines": _conflict_lines_from_core(events),
            }
        )
    return views
