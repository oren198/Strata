"""B5 (the operator's answer on Q1): the word lists decline nothing. A list hit while the judge
says "unrelated" or "follows" is flagged for the operator: held at a supervised or manual level,
admitted with an alert and a review item at ``auto``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from strata.report_kinds import LIST_HIT

#: the review item's kind, and the pass id of an item no review pass filed
KIND = LIST_HIT


def flag(
    record_store: Any,  # noqa: ANN401 — a RecordStore
    scope_id: str,
    item_id: str,
    outcomes: tuple[dict | None, ...],
    *,
    held: bool,
    config_path: Path | None = None,
) -> None:
    """Raise the alert for a hit among *outcomes*; an admitted item also gets a review item
    (a held one is already in the operator's held list)."""
    # imported here: publication imports this module, and review_pass reaches back to it
    from strata import alerts, review_pass  # noqa: PLC0415

    hit = next((o for o in outcomes if o and o.get("list_hit")), None)
    if hit is None:
        return
    reason = (
        f"a word list matched ({hit['list_hit']}); the judge answered "
        f"{hit.get('relation') or hit.get('kind') or 'no rule'}"
    )
    alerts.on_list_hit(record_store, scope_id, item_id, reason, held=held, config_path=config_path)
    if not held:
        review_pass.add_operator_report(record_store, KIND, KIND, [item_id], scope_id, reason)
