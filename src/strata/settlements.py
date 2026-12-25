"""What the operator marked as handled in ``strata attention`` (1.26, #289): the rows and nothing
else. :mod:`strata.attention` decides what may be settled and what a row hides."""

from __future__ import annotations

import json
import secrets
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from strata.record_store import RecordStore


def add(store: RecordStore, item: dict[str, Any], *, reason: str, settled_by: str) -> str:
    """Record that *item* was handled, and return the row's id."""
    settlement_id = f"as_{secrets.token_hex(8)}"
    with store._conn as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO attention_settled (id, kind, scope_id, item_ids_json, fingerprint, "
            "arose_at, what, reason, settled_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                settlement_id,
                item["kind"],
                item["scope_id"],
                json.dumps(item["ids"]),
                item["fingerprint"],
                item["created_at"],
                item["what"],
                reason,
                settled_by,
            ),
        )
    return settlement_id


def latest(store: RecordStore) -> dict[str, str]:
    """Each settled fingerprint, with the newest ``arose_at`` it was settled for."""
    return dict(
        store._conn.execute(  # noqa: SLF001
            "SELECT fingerprint, MAX(arose_at) FROM attention_settled GROUP BY fingerprint"
        ).fetchall()
    )


def rows(store: RecordStore, *, scope_id: str | None = None) -> list[dict[str, Any]]:
    """Every settlement, newest first: ``{id, kind, scope_id, ids, what, reason, settled_by,
    settled_at}``."""
    where, args = ("WHERE scope_id = ? ", (scope_id,)) if scope_id is not None else ("", ())
    found = store._conn.execute(  # noqa: SLF001
        "SELECT id, kind, scope_id, item_ids_json, what, reason, settled_by, "
        f"strftime('%Y-%m-%dT%H:%M:%SZ', settled_at) AS settled_at FROM attention_settled {where}"  # noqa: S608
        "ORDER BY rowid DESC",
        args,
    ).fetchall()
    return [
        {
            "id": row["id"],
            "kind": row["kind"],
            "scope_id": row["scope_id"],
            "ids": json.loads(row["item_ids_json"]),
            "what": row["what"],
            "reason": row["reason"],
            "settled_by": row["settled_by"],
            "settled_at": row["settled_at"],
        }
        for row in found
    ]
