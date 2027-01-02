"""Issue #334 (b): an accepted ``acted_on`` report keeps how following the item went.

It is kept in the record's decision prefix, which is stripped from every judge input, so the
judge is sent what it was sent before. Every test runs the real ScopeManager against a fake client.
"""

# ruff: noqa: F811 — the imported fixtures are named again as arguments
from __future__ import annotations

import re
from pathlib import Path

import pytest

from strata import scope_manager as scope_manager_module
from strata.record_store import RecordStore
from tests.test_v127_334_summary_updated import (
    CONTEXT,
    REASON,
    _Http,
    _http,
    _mcp_contribute,
    _verdict,
    http,  # noqa: F401 (fixture)
    mcp,  # noqa: F401 (fixture)
)

pytestmark = pytest.mark.usefixtures("relation_stub")

# --- box 2: the outcome in the record ----------------------------------------------------

_TARGET = {
    "context": _verdict("accept_as_context", new_context=CONTEXT),
    "directive": _verdict(
        "accept_as_directive", directive_ops=[{"op": "append"}], new_context=None
    ),
}
_KEPT = [
    ("context", "held"),
    ("context", "failed_corrected"),
    ("context", "failed_superseded"),
    ("directive", "held"),
    ("directive", "failed"),
]


@pytest.mark.parametrize(("target_kind", "outcome"), _KEPT)
def test_each_accepted_outcome_is_kept_in_the_record(
    http: _Http, target_kind: str, outcome: str
) -> None:
    target = http.contribute(_TARGET[target_kind])["contribution_id"]
    report = http.contribute(_verdict(outcome), content="Followed it.", acted_on=target)

    assert report["judgment"]["decision"] == "accept_as_context"
    assert report["judgment"]["reasoning"] == REASON
    notes = http.notes(report["contribution_id"])
    assert notes.startswith(f"[accept_as_context; no ops; outcome: {outcome}] {REASON}")


@pytest.mark.parametrize("target_kind", ["context", "directive"])
def test_a_declined_report_is_kept_as_the_decline(http: _Http, target_kind: str) -> None:
    target = http.contribute(_TARGET[target_kind])["contribution_id"]
    report = http.contribute(_verdict("decline"), content="Unclear.", acted_on=target)

    assert http.notes(report["contribution_id"]) == f"[decline] {REASON}"
    entry = RecordStore(http.db_path).get_record_entry(report["contribution_id"])
    assert (entry.contribution.acted_on, entry.judgment.decision) == (target, "decline")


@pytest.mark.parametrize("outcome", ["held", "failed_corrected", "failed_superseded", "decline"])
async def test_strata_read_contribution_shows_the_outcome(mcp, outcome: str) -> None:  # noqa: ANN001
    target = await _mcp_contribute(mcp, _TARGET["context"])
    report = await _mcp_contribute(
        mcp, _verdict(outcome), content="Followed it.", acted_on=target["contribution_id"]
    )
    read = await mcp.strata_read_contribution(report["contribution_id"])
    prefix = (
        "[decline] "
        if outcome == "decline"
        else f"[accept_as_context; no ops; outcome: {outcome}] "
    )
    assert read["judgment"]["notes"].startswith(prefix + REASON)


def test_a_contribution_without_acted_on_records_what_it_did_before(http: _Http) -> None:
    plain = http.contribute(_verdict("accept_as_context", new_context=CONTEXT))
    assert http.notes(plain["contribution_id"]) == f"[accept_as_context; no ops] {REASON}"


# --- the judge's requests ----------------------------------------------------------------


#: What differs between two runs of the same notes: random ids, clocks, the fake's object ids.
_RUN_NOISE = (
    (r"\b([cl])_[0-9a-f]{16}", r"\1_<id>"),
    (r"\d{4}-\d\d-\d\d[T ][\d:.+Z-]+", "<ts>"),
    (r" id='\d+'", ""),
)


def _normalised(request: str) -> str:
    for pattern, repl in _RUN_NOISE:
        request = re.sub(pattern, repl, request)
    return request


def _requests_of_a_run(tmp_path: Path, *, acted_on: bool) -> list[str]:
    """Every judge request of three notes: a target, a report (or a plain note), a later note
    whose request carries the earlier verdicts in its recent-contributions digest."""
    runner = _http(tmp_path)
    http = next(runner)
    try:
        target = http.contribute(_TARGET["context"])["contribution_id"]
        if acted_on:
            http.contribute(_verdict("held"), content="Followed it.", acted_on=target)
        else:
            http.contribute(_verdict("accept_as_context"), content="Followed it.")
        http.contribute(_verdict("accept_as_context"), content="A later note.")
        return [_normalised(repr(request)) for request in http.requests]
    finally:
        runner.close()


@pytest.mark.parametrize("acted_on", [True, False])
def test_the_judge_is_sent_the_same_bytes_as_without_the_kept_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, acted_on: bool
) -> None:
    now = _requests_of_a_run(tmp_path / "now", acted_on=acted_on)

    original = scope_manager_module._decision_prefix
    monkeypatch.setattr(
        scope_manager_module,
        "_decision_prefix",
        lambda decision, op_list, outcome=None: original(decision, op_list),
    )
    before = _requests_of_a_run(tmp_path / "before", acted_on=acted_on)

    assert now == before
    assert REASON in now[-1]  # the later request does render the earlier verdicts
    assert not any("outcome: held" in request for request in now)
