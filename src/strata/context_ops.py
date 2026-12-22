"""1.25 B2 (ADR 0021 D1): the judge changes the context line by line, never by rewriting it.

A verdict's ``context_ops`` (add / replace / remove, lines named by id) is applied here to the
lines the call was shown. A line no op names is kept byte for byte. The result is put back on the
raw answer as ``new_context``, so every check downstream reads the context as it always did; the
per-line ids and sources travel beside it as the *plan* (:data:`PLAN_KEY`)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any

UNKNOWN = "unknown"
#: keys :func:`resolve` adds to the raw answer
PLAN_KEY = "_context_plan"
UNKNOWN_IDS_KEY = "_unknown_line_ids"
BOTH_KEY = "_new_context_beside_ops"
FALLBACK_KEY = "_new_context_fallback"
REMOVED_KEY = "_removed_reasons"
FROZEN_IDS_KEY = "_frozen_line_ids"

OPS_PROPERTY: dict = {
    "type": ["array", "null"],
    "description": (
        "Changes to the context, line by line. A line no op names is kept byte for byte. add "
        "puts a new line at the end; replace rewrites one line; remove drops one. Empty or null "
        "leaves the context as it stands; must be empty or null when declining."
    ),
    "items": {
        "type": "object",
        "properties": {
            "op": {"type": "string", "enum": ["add", "replace", "remove"]},
            "line_id": {
                "type": ["string", "null"],
                "description": "replace, remove: the line's id exactly as in CONTEXT LINES.",
            },
            "text": {"type": ["string", "null"], "description": "add, replace: ONE line."},
            "rests_on": {
                "type": ["array", "null"],
                "items": {"type": "string"},
                "description": (
                    "add, replace: the ids of the notes or published items the line rests on, "
                    "exactly as rendered to you."
                ),
            },
            "reason": {"type": ["string", "null"], "description": "remove: why it goes."},
        },
        "required": ["op"],
    },
}


@dataclass(frozen=True)
class Line:
    """One line of the context as a judge call is shown it."""

    line_id: str
    text: str
    rests_on: tuple[str, ...] = (UNKNOWN,)
    frozen: bool = False
    """ADR 0021 D6: the line changed under the contribution being re-judged after a batch
    conflict. Shown as any other line; an op naming it is not applied (:data:`FROZEN_IDS_KEY`)."""


@dataclass(frozen=True)
class PlanLine:
    """One line of the context after the ops. ``changed`` marks an added or replaced line."""

    line_id: str
    text: str
    rests_on: list[str]
    changed: bool = False


def lines_for(context: str | None, rows: Sequence[Any] | None = None) -> list[Line]:
    """The lines of *context*: the stored *rows* when they join to exactly this text, else lines
    with ids derived from the position and text (a call made without a store)."""
    if not context:
        return []
    if rows and "\n".join(r.text for r in rows) == context:
        return [
            Line(r.line_id, r.text, tuple(r.rests_on), bool(getattr(r, "frozen", False)))
            for r in rows
        ]
    return [
        Line(f"l_{hashlib.sha256(f'{n}:{text}'.encode()).hexdigest()[:16]}", text)
        for n, text in enumerate(context.split("\n"))
    ]


def render_block(lines: Sequence[Line], *, near_budget_view: Sequence[Any] | None = None,
                 near_budget: bool = False) -> str:  # fmt: skip
    """The CONTEXT LINES block. Near the budget it also carries the drop-order rule and, where
    the engine has them, each source's admission date and state."""
    out = ["CONTEXT LINES — change the context only through context_ops, by these ids."]
    if near_budget:
        out.append("This context is near its budget, so a condensation is likely.")
        out.append(
            "Under budget pressure drop, in order: context superseded by newer context; then "
            "unexamined context, oldest first; then examined context, oldest first."
        )
    # the view numbers the non-blank lines; where it names a line's notes, it is what is shown
    viewed = {v.line_no: v.items for v in near_budget_view or ()}
    facts = {i: f" ({d}, {s})" for items in viewed.values() for i, d, s in items}
    for number, line in enumerate((x for x in lines if x.text.strip()), start=1):
        row = f"[{line.line_id}] {line.text}"
        sources = [i for i, _, _ in viewed.get(number, ())] or [
            i for i in line.rests_on if i != UNKNOWN
        ]
        if sources:
            shown = ", ".join(f"{i}{facts.get(i, '')}" for i in sources[:3])
            more = f" +{len(sources) - 3}" if len(sources) > 3 else ""
            row += f"  (rests on {shown}{more})"
        out.append(row)
    return "\n".join(out) + "\n\n"


def _op_list(raw: object) -> list[dict]:
    if raw is None:
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise ValueError("context_ops must be an array of op objects") from None
    if not isinstance(raw, list) or not all(isinstance(o, Mapping) for o in raw):
        raise ValueError("context_ops must be an array of op objects")
    for op in raw:
        if op.get("op") not in ("add", "replace", "remove"):
            raise ValueError("each context op needs op = add, replace or remove")
        if op["op"] != "remove" and not (isinstance(op.get("text"), str) and op["text"].strip()):
            raise ValueError(f"a context {op['op']} op needs non-empty text")
    return [dict(o) for o in raw]


def _trim(plan: list[PlanLine]) -> None:
    """Trim the planned context as the summary file will (leading and trailing blank lines, the
    first line's indent, the last line's trailing space), so plan and stored text match."""
    while plan and not plan[0].text.strip():
        del plan[0]
    while plan and not plan[-1].text.strip():
        del plan[-1]
    if plan:
        plan[0] = replace(plan[0], text=plan[0].text.lstrip())
        plan[-1] = replace(plan[-1], text=plan[-1].text.rstrip())


def resolve(raw: Mapping[str, Any], lines: Sequence[Line], rendered: Sequence[str] = ()) -> dict:
    """The raw answer with its ``context_ops`` applied to *lines*: ``new_context`` holds the
    result (``None`` when no op applies) and ``context_sources`` the published items among
    *rendered* that the ops rest on. An answer
    with no ``context_ops`` keeps its ``new_context`` (the one-release fallback)."""
    out = dict(raw)
    for key in (
        PLAN_KEY,
        UNKNOWN_IDS_KEY,
        BOTH_KEY,
        FALLBACK_KEY,
        REMOVED_KEY,
        FROZEN_IDS_KEY,
    ):
        out.pop(key, None)
    if "context_ops" not in out or (out.get("context_ops") is None and out.get("new_context")):
        out[FALLBACK_KEY] = out.get("new_context") is not None
        return out
    ops = _op_list(out.get("context_ops"))
    out[BOTH_KEY] = out.get("new_context") is not None
    known = {line.line_id for line in lines if line.text.strip()}
    frozen = {line.line_id for line in lines if line.frozen}
    edits: dict[str, dict] = {}
    adds: list[dict] = []
    unknown: list[str] = []
    held: list[str] = []
    for op in ops:
        if op["op"] == "add":
            adds.append(op)
            continue
        line_id = str(op.get("line_id") or "")
        if line_id in frozen:
            held.append(line_id)  # ADR 0021 D6: dropped and noted, never asked again
        elif line_id in known:
            edits[line_id] = op  # a second op on one line replaces the first
        else:
            unknown.append(line_id or "(none)")
    plan: list[PlanLine] = []
    sources: list[str] = []

    def written(op: dict, line_id: str | None) -> None:
        rests_on = [str(i) for i in op.get("rests_on") or [] if i]
        sources.extend(rests_on)
        for text in (t for t in op["text"].split("\n") if t.strip()):
            fresh = f"l_new{len(plan)}"  # the store gives a new line its id
            plan.append(PlanLine(line_id or fresh, text, rests_on or [UNKNOWN], True))
            line_id = None

    for line in lines:
        op = edits.get(line.line_id)
        if op is None:
            plan.append(PlanLine(line.line_id, line.text, list(line.rests_on)))
        elif op["op"] == "replace":
            written(op, line.line_id)
    for op in adds:
        written(op, None)
    applied = bool(edits or adds)
    if applied:
        _trim(plan)
    out["new_context"] = "\n".join(p.text for p in plan) if applied else None
    out[PLAN_KEY] = [asdict(p) for p in plan] if applied else None
    out[UNKNOWN_IDS_KEY] = list(dict.fromkeys(unknown))
    out[REMOVED_KEY] = {
        i: str(op["reason"]) for i, op in edits.items() if op["op"] == "remove" and op.get("reason")
    }
    if held:
        out[FROZEN_IDS_KEY] = list(dict.fromkeys(held))
    published = [i for i in sources if i in set(rendered)]
    if published:
        declared = [*(out.get("context_sources") or []), *published]
        out["context_sources"] = list(dict.fromkeys(declared))
    return out


def frozen_note(line_id: str) -> str:
    """The record note for an op dropped on a :attr:`Line.frozen` line (ADR 0021 D6)."""
    return (
        f"Dropped context-op on {line_id}: the line changed under this contribution in its "
        "batch, and its one re-judge named it again (ADR 0021 D6)"
    )


@dataclass(frozen=True)
class Conflict:
    """ADR 0021 D6: two batch ops name one line. *earlier* keeps its op; *later*'s op on that
    line is withheld and *later* is re-judged alone. With no *earlier* (an op on the line names no
    member), every op on it is withheld and the line stays as it was; with no *later* either,
    nobody is re-judged. An *earlier* with no *later* is one member naming the line twice: its
    first op stands and the second is dropped."""

    line_id: str
    earlier: str | None
    later: str | None


def _owner(op: Mapping[str, Any], order: Mapping[str, int]) -> str | None:
    """The batch member an op belongs to: the member its ``rests_on`` names, the latest of them
    when it names several (in sequential judging that member's turn wrote the line)."""
    rests_on = op.get("rests_on")
    if not isinstance(rests_on, list):
        return None
    named = [str(i) for i in rests_on if str(i) in order]
    return max(named, key=order.__getitem__) if named else None


def split_conflicts(
    raw: Mapping[str, Any], lines: Sequence[Line], members: Sequence[str]
) -> tuple[dict, list[Conflict]]:
    """ADR 0021 D6, detection by line id: two ``replace``/``remove`` ops of one batch answer
    naming the same line. Returns the raw answer with the withheld ops taken out, and the
    conflicts found. No judge call decides this.

    Between *members* (contribution order) the EARLIER member's op stays and every later
    member's is withheld. When any of the ops names no member in its ``rests_on`` (a ``remove``
    usually does not), who came first is unknown: every op on the line is withheld and the line
    is kept as it was. Every other op stays, and an answer with no conflict is returned
    unchanged."""
    if not isinstance(raw.get("context_ops"), (list, str)):
        return dict(raw), []
    try:
        ops = _op_list(raw.get("context_ops"))
    except ValueError:
        return dict(raw), []  # resolve() raises it, as before
    order = {m: n for n, m in enumerate(members)}
    known = {line.line_id for line in lines if line.text.strip()}
    owned: list[tuple[dict, str | None, str]] = []
    on_line: dict[str, list[str | None]] = {}
    for op in ops:
        line_id = str(op.get("line_id") or "")
        edits = op["op"] != "add" and line_id in known
        owner = _owner(op, order) if edits else None
        owned.append((op, owner, line_id if edits else ""))
        if edits:
            on_line.setdefault(line_id, []).append(owner)
    kept: list[dict] = []
    conflicts: list[Conflict] = []
    taken: set[str] = set()  # lines whose standing op is already kept
    for op, owner, line_id in owned:
        owners = on_line.get(line_id, [])
        if len(owners) > 1 and None in owners:  # withhold every op on the line
            named = sorted({o for o in owners if o is not None}, key=order.__getitem__)
            for later in named or [None]:
                conflict = Conflict(line_id, None, later)
                if conflict not in conflicts:
                    conflicts.append(conflict)
            continue
        first = min((o for o in owners if o is not None), key=order.__getitem__, default=None)
        if owner is not None and owner != first:
            conflict = Conflict(line_id, first, owner)
            if conflict not in conflicts:
                conflicts.append(conflict)
            continue
        if owner is not None and line_id in taken:
            conflict = Conflict(line_id, owner, None)
            if conflict not in conflicts:
                conflicts.append(conflict)
            continue
        if line_id:
            taken.add(line_id)
        kept.append(op)
    if not conflicts:
        return dict(raw), []
    return {**raw, "context_ops": kept}, conflicts
