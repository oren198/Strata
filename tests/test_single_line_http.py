"""POST /contribute puts subject, skill and session id on one line (spec 03a)."""

# ruff: noqa: F811  (the `client` fixture is imported from test_app and used as a parameter)
from __future__ import annotations

import pytest

from .test_app import _make_judgment, _make_summary, client  # noqa: F401

BREAKS = ["\n", "\r", "\r\n", "\x85", "\u2028", "\x00"]
IDS = ["lf", "cr", "crlf", "nel", "ls", "nul"]

# -- POST /contribute -----------------------------------------------------------------------------

_BODY = {
    "scope_id": "g_active",
    "content": "An observation.",
    "proposed_classification": "context",
}
_WHO = {
    "scope_id": "g_active",
    "skill": "architect",
    "session_id": "sess_001",
    "ts": "2026-05-23T20:00:00Z",
}


def _post(client, *, subject=None, **who):
    client.mock_manager.judge.return_value = _make_judgment(
        decision="accept_as_context", summary=_make_summary("g_active", "accept_as_context")
    )
    body = {**_BODY, "contributor": {**_WHO, **who}}
    if subject is not None:
        body["subject"] = subject
    resp = client.post("/contribute", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json(), client.mock_manager.judge.call_args.kwargs["new_contribution"]


@pytest.mark.parametrize("br", BREAKS, ids=IDS)
def test_http_a_subject_with_a_line_break_is_judged_on_one_line_and_the_result_says_so(client, br):
    data, judged = _post(client, subject=f"api{br}style")
    assert judged.subject == "api style"
    assert data["label_note"] == "The subject was put on one line."


@pytest.mark.parametrize("field", ["skill", "session_id"])
@pytest.mark.parametrize("br", BREAKS, ids=IDS)
def test_http_a_contributor_label_with_a_line_break_is_stored_on_one_line(client, field, br):
    data, judged = _post(client, **{field: f"one{br}two"})
    assert getattr(judged.contributor, field) == "one two"
    assert "label_note" in data


def test_http_an_ordinary_call_has_no_label_note(client):
    data, judged = _post(client, subject="api-style")
    assert "label_note" not in data
    assert set(data) == {"contribution_id", "judgment"}
    assert judged.subject == "api-style"
