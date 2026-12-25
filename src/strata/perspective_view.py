"""What an agent of a scope reads, composed for someone looking in, and how big it is (#136).

The Console and ``strata perspective`` compose the same perspective the MCP server gives an agent,
with the same readers. :func:`sizes` measures it. The MCP server calls it too, so the three
surfaces give the same numbers. Nothing here judges, warns or writes."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from strata.condense import words_of
from strata.forgetting import sweep_for_read
from strata.operator import read_operator_layer
from strata.perspective import compose_perspective
from strata.publication import read_publication
from strata.review import perspective_notes

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from strata.fleet_config import FleetConfig
    from strata.record_store import RecordStore
    from strata.summary_store import SummaryStore

#: Characters per token in the rough weight estimate. Deliberately a constant, not a tokenizer: it
#: must work offline with no model call and no extra dependency, and the number's job is comparing
#: parts to each other, not predicting a bill. Every surface that shows it says "est.".
CHARS_PER_TOKEN = 4

METHOD = "characters divided by 4 — an estimate, not a tokenizer"

#: The parts of a perspective, in the order they are shown.
PARTS = ("own_directives", "inherited", "operator", "context", "publications", "notices")

#: The part each kind of layer belongs to. The scope's own layer is two parts.
_LAYER_PARTS = {
    "operator": "operator",
    "ancestor": "inherited",
    "parent_publication": "publications",
    "peer_reference": "publications",
}


def estimate_tokens(text: str) -> int:
    """A rough token estimate for *text*, never used to judge."""
    return (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN


def composed_for_viewer(
    scope_id: str,
    *,
    fleet: FleetConfig,
    record_store: RecordStore,
    summary_store: SummaryStore,
    compose: Callable[..., dict[str, Any]] = compose_perspective,
) -> dict[str, Any]:
    """The perspective an agent of *scope_id* would receive, for the operator to look at.

    What a read does first is done here too: a date end condition that is over has lapsed. Unlike
    an agent's read it refreshes nothing and marks no notice as delivered: the viewer is not the
    reader the notice is for. *compose* is the composition, for a caller that wraps it.

    Raises:
        ValueError: *scope_id* is not in the fleet."""
    if fleet.get_scope(scope_id) is None:
        raise ValueError(f"Scope not found: {scope_id!r}")
    # v1.20: what an agent would read has already lapsed any date end condition that is over.
    sweep_for_read(scope_id, fleet=fleet, record_store=record_store, summary_store=summary_store)
    folder = str(summary_store.summaries_dir)
    return compose(
        scope_id,
        fleet=fleet,
        summary_store=summary_store,
        operator_reader=lambda target: read_operator_layer(target, summaries_dir=folder),
        publication_reader=lambda target: read_publication(target, summaries_dir=folder),
        # ADR 0014 D5: the notices an agent would see. compose_perspective keeps the owed ones.
        change_event_reader=lambda target: record_store.list_change_events(scope_id=target),
        # ADR 0018 D6: the operator sees exactly what the agent sees, held items included.
        review_reader=lambda target: perspective_notes(target, record_store=record_store),
    )


def _size(payload: Any, words: int) -> dict[str, int]:
    # An agent reads "é", not "\u00e9": escaping would count one character as six.
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return {
        "words": words,
        "bytes": len(text.encode("utf-8")),
        "tokens": estimate_tokens(text),
    }


def _items_size(items: list[dict[str, Any]], payload: Any) -> dict[str, int]:
    return _size(payload, sum(words_of(item["content"]) for item in items))


def _notice_words(event: Mapping[str, Any]) -> int:
    retired = event.get("retirement") or {}
    return sum(words_of(t) for t in (event["before"], event["after"], retired.get("notice")))


def _add(*sizes: Mapping[str, int]) -> dict[str, int]:
    return {key: sum(size[key] for size in sizes) for key in ("words", "bytes", "tokens")}


def sizes(perspective: Mapping[str, Any]) -> dict[str, Any]:
    """How big *perspective* (as :func:`~strata.perspective.compose_perspective` gives it) is.

    ``parts`` has one entry for each of :data:`PARTS`, and ``total`` is their sum. ``layers`` has
    the same measures for each layer in reading order. Words are the words of the memory itself,
    counted as the word budgets count them; bytes and tokens also cover the fields around it (ids,
    subjects, dates). ``operator_share`` is the operator's part of the total tokens. What a read
    adds for one session, like its list of pending notes, is not in it."""
    parts: dict[str, dict[str, int]] = {name: _add() for name in PARTS}
    layers: list[dict[str, Any]] = []
    for layer in perspective["layers"]:
        relation = layer["relation"]
        if relation == "self":
            summary = layer["summary"]
            own = _items_size(summary["directives"], summary["directives"])
            context = _size(summary["context"], words_of(summary["context"]))
            measured = {"own_directives": own, "context": context}
        else:
            if relation == "operator":
                payload = layer["operator_memory"]
                items = payload["directives"]
            elif relation == "ancestor":
                payload = items = layer["directives"]
            else:
                payload = layer["publication"]
                items = payload["items"]
            measured = {_LAYER_PARTS[relation]: _items_size(items, payload)}
        for name, size in measured.items():
            parts[name] = _add(parts[name], size)
        layers.append(
            {
                "scope_id": layer["scope_id"],
                "stratum_id": layer["stratum_id"],
                "relation": relation,
                **_add(*measured.values()),
            }
        )
    notices = perspective["input_changes"]
    if notices:
        parts["notices"] = _size(notices, sum(_notice_words(event) for event in notices))
    total = _add(*parts.values())
    share = parts["operator"]["tokens"] / total["tokens"] if total["tokens"] else 0.0
    return {
        "parts": parts,
        "layers": layers,
        "total": total,
        "operator_share": round(share, 4),
        "method": METHOD,
    }


_PART_TITLES = {
    "own_directives": "Own directives",
    "inherited": "Inherited directives",
    "operator": "Set by the operator",
    "context": "Context",
    "publications": "Published by other scopes",
    "notices": "Notices of changes",
}


def format_sizes(scope_id: str, report: Mapping[str, Any]) -> str:
    """*report* (what :func:`sizes` gives) as the lines ``strata perspective --sizes`` prints."""
    rows = [(_PART_TITLES[name], report["parts"][name]) for name in PARTS]
    rows.append(("Total", report["total"]))
    width = max(len(title) for title, _ in rows)
    lines = [
        f"What an agent of {scope_id} reads",
        f"  {'':{width}}  {'words':>8}  {'bytes':>8}  {'tokens (est.)':>13}",
    ]
    lines += [
        f"  {title:{width}}  {size['words']:>8}  {size['bytes']:>8}  {size['tokens']:>13}"
        for title, size in rows
    ]
    lines += [
        f"Set by the operator: {report['operator_share']:.0%} of the tokens",
        f"Tokens are an estimate: {report['method'].split(' — ')[0]}.",
    ]
    return "\n".join(lines)
