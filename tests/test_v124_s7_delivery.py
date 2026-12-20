"""Slice 6 (ADR 0020 D5): a report is DELIVERED. The recipient scope's perspective carries a
``review_reports`` block of its open reports with exactly the allowed fields; it is absent when
there is nothing (the perspective stays byte-identical); the first delivery is recorded; the
operator dismisses a report with a reason. The siblings and the child never see the parent's."""

from __future__ import annotations

import json
from unittest.mock import patch

from strata.__main__ import main
from tests.test_v124_s3_pending_handling import mod as mod  # noqa: F401, PLC0414 — the MCP fixture

SECRET = "SECRET-CONTEXT-LINE-do-not-leak"
PAYLOAD = {
    "kind": "sibling_clash",
    "rules": [
        {"id": "r_web", "scope_id": "g_backend", "text": "Tokens expire in 15 minutes."},
        {"id": "r_api", "scope_id": "g_frontend", "text": "Tokens expire in 60 minutes."},
    ],
    "ancestor": [{"id": "c_tokens", "scope_id": "g_arch", "text": "Use short-lived tokens."}],
    "publications": [{"id": "pub_1", "scope_id": "g_arch", "text": "Token policy v2."}],
}


def _file(mod, recipient: str, rid: str = "rr_t1", payload=PAYLOAD) -> None:  # noqa: ANN001
    conn = mod._record_store._conn  # noqa: SLF001
    with conn:
        conn.execute(
            "INSERT INTO review_passes (id, started_at, trigger, finished_at) "
            "VALUES ('rp_t', '2026-12-20 00:00:00', 'manual', '2026-12-20 00:01:00') "
            "ON CONFLICT DO NOTHING"
        )
        conn.execute(
            "INSERT INTO review_reports (id, pass_id, recipient_scope, kind, item_ids_json, "
            "finding_scope, reason, payload_json) VALUES (?, 'rp_t', ?, 'sibling_clash', "
            '\'["r_web", "r_api", "c_tokens"]\', ?, NULL, ?)',
            (rid, recipient, recipient, json.dumps(payload)),
        )


async def _read_as(mod, scope: str) -> dict:  # noqa: ANN001
    with patch.object(mod, "_AGENT_SCOPE", scope):
        return await mod.strata_read_perspective(scope)


async def test_the_recipient_sees_its_open_report_with_exactly_the_allowed_fields(mod) -> None:  # noqa: ANN001
    _file(mod, "g_arch")
    seen = await _read_as(mod, "g_arch")
    (item,) = seen["review_reports"]["items"]
    assert set(item) == {"id", "kind", "created_at", "rules", "ancestor", "publications"}
    assert item["id"] == "rr_t1" and item["kind"] == "sibling_clash"
    assert [r["id"] for r in item["rules"]] == ["r_web", "r_api"]
    assert set(item["rules"][0]) == {"id", "scope_id", "text"}
    assert item["publications"][0]["id"] == "pub_1"


async def test_only_the_recipient_sees_it(mod) -> None:  # noqa: ANN001
    _file(mod, "g_arch")
    assert "review_reports" not in await _read_as(mod, "g_backend")  # the child
    _file(mod, "g_backend", rid="rr_t2")
    assert [i["id"] for i in (await _read_as(mod, "g_arch"))["review_reports"]["items"]] == [
        "rr_t1"
    ]


async def test_the_rendered_block_holds_no_other_text(mod) -> None:  # noqa: ANN001
    payload = {**PAYLOAD, "reason": SECRET, "context": SECRET}
    _file(mod, "g_arch", payload=payload)
    seen = await _read_as(mod, "g_arch")
    assert SECRET not in json.dumps(seen["review_reports"])


async def test_with_no_open_report_the_key_is_absent_and_nothing_else_changes(mod) -> None:  # noqa: ANN001
    before = await _read_as(mod, "g_arch")
    assert "review_reports" not in before
    _file(mod, "g_arch")
    seen = await _read_as(mod, "g_arch")
    assert {k: v for k, v in seen.items() if k != "review_reports"}.keys() == before.keys()


async def test_the_first_delivery_is_recorded_once(mod) -> None:  # noqa: ANN001
    _file(mod, "g_arch")
    conn = mod._record_store._conn  # noqa: SLF001
    assert conn.execute("SELECT delivered_at FROM review_reports").fetchone()[0] is None
    await _read_as(mod, "g_arch")
    first = conn.execute("SELECT delivered_at FROM review_reports").fetchone()[0]
    assert first is not None
    await _read_as(mod, "g_arch")
    assert conn.execute("SELECT delivered_at FROM review_reports").fetchone()[0] == first


async def test_a_read_of_another_scope_does_not_mark_it_delivered(mod) -> None:  # noqa: ANN001
    _file(mod, "g_arch")
    await _read_as(mod, "g_backend")
    conn = mod._record_store._conn  # noqa: SLF001
    assert conn.execute("SELECT delivered_at FROM review_reports").fetchone()[0] is None


async def test_a_dismissed_report_leaves_the_perspective(mod, capsys) -> None:  # noqa: ANN001
    _file(mod, "g_arch")
    conn = mod._record_store._conn  # noqa: SLF001
    from strata import review_pass  # noqa: PLC0415

    assert review_pass.dismiss_report(mod._record_store, "rr_t1", reason="seen, no clash")
    row = conn.execute("SELECT state, dismissed_reason FROM review_reports").fetchone()
    assert tuple(row) == ("dismissed", "seen, no clash")
    assert "review_reports" not in await _read_as(mod, "g_arch")


def test_dismissing_needs_a_reason_and_a_known_open_report(mod) -> None:  # noqa: ANN001
    from strata import review_pass  # noqa: PLC0415

    _file(mod, "g_arch")
    assert not review_pass.dismiss_report(mod._record_store, "rr_t1", reason="  ")
    assert not review_pass.dismiss_report(mod._record_store, "rr_nope", reason="x")
    assert review_pass.dismiss_report(mod._record_store, "rr_t1", reason="ok")
    assert not review_pass.dismiss_report(mod._record_store, "rr_t1", reason="again")


def test_the_cli_has_reports_dismiss_with_a_required_reason(capsys) -> None:  # noqa: ANN001
    try:
        main(["review-pass", "reports", "dismiss", "rr_x"])
    except SystemExit as exc:
        assert exc.code == 2
    assert "--reason" in capsys.readouterr().err
