"""#279: a note is a duplicate only of a note that reached memory."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata import judge_usage
from strata.app import _judge_and_record
from strata.derived_metrics import decline_class, m5_declines
from strata.judge_usage import call_kind_from_request
from strata.record_store import ContributorRef, RecentContribution
from strata.scope_manager import ScopeManager
from strata.summary_store import Directive
from tests.test_scope_manager import (
    CURRENT_SUMMARY,
    NEW_CONTRIBUTION,
    SCOPE,
    SECOND_CONTRIBUTION,
    STRATUM,
    _fake_response,
)
from tests.v121_126_support import World

FINDING = "The dock pump seals crack below -10 degrees."
EMPTY = CURRENT_SUMMARY.model_copy(update={"directives": [], "context": ""})


def _note(base, ident: str):  # noqa: ANN001, ANN202
    return replace(base, id=ident, content=FINDING, proposed_classification="context")


A = _note(NEW_CONTRIBUTION, "c_a")
B = _note(SECOND_CONTRIBUTION, "c_b")
B = replace(B, contributor=A.contributor)


def _row(note, state: str, decision: str | None = None, disposition: str | None = None):  # noqa: ANN001, ANN202
    return RecentContribution(note, state, decision, None, disposition)


ADMITTED = _row(A, "judged", "accept_as_context")
NOT_ADMITTED = {
    "judge_failed": _row(A, "judge_failed"),
    "pending": _row(A, "pending"),
    "declined": _row(A, "judged", "decline"),
    "held": _row(A, "judged", "accept_as_context", "held"),
}
ADMIT = {
    "decision": "accept_as_context",
    "reasoning": "New.",
    "directive_ops": [],
    "new_context": FINDING,
}


def _dup(of: str | None) -> dict:
    return {
        "decision": "decline",
        "reasoning": "It repeats that note.",
        "directive_ops": [],
        "duplicate_of": of,
    }


def _verdict(ident: str, of: str | None = None, admit: bool = True) -> dict:
    decision = "accept_as_context" if admit else "decline"
    return {"contribution_id": ident, "decision": decision, "reasoning": "R.", "duplicate_of": of}


def _batch(*verdicts: dict) -> dict:
    answer = {"verdicts": list(verdicts), "directive_ops": []}
    if any(v["decision"] != "decline" for v in verdicts):
        answer["new_context"] = FINDING
    return answer


class Judge:
    def __init__(self, *answers: dict, config: Path | None = None) -> None:
        queue = list(answers)
        self.requests: list[dict] = []

        def create(**kwargs):  # noqa: ANN003, ANN202
            self.requests.append(kwargs)
            return _fake_response(queue.pop(0))

        client = MagicMock()
        client.messages.create.side_effect = create
        self.manager = ScopeManager(client=client, config_path=config)
        self.common = {
            "scope": SCOPE,
            "stratum": STRATUM,
            "current_summary": EMPTY,
        }

    def one(self, note, rows):  # noqa: ANN001, ANN201
        return self.manager.judge(
            new_contribution=note,
            recent_contributions=[*rows, _row(note, "pending")],
            **self.common,
        )

    def batch(self, notes, rows):  # noqa: ANN001, ANN201
        return self.manager.judge_batch(
            new_contributions=notes,
            recent_contributions=[*rows, *(_row(n, "pending") for n in notes)],
            **self.common,
        )

    def offered(self, call: int = 0) -> list | None:
        schema = self.requests[call]["tools"][0]["input_schema"]["properties"]
        if "verdicts" in schema:
            schema = schema["verdicts"]["items"]["properties"]
        return schema["duplicate_of"]["enum"] if "duplicate_of" in schema else None


@pytest.mark.parametrize("first", ["a-failed", "b-failed"])
def test_two_notes_with_one_finding_end_with_exactly_one_admitted(first: str) -> None:
    failed, other = (A, B) if first == "a-failed" else (B, A)
    judge = Judge(_dup(failed.id), ADMIT)
    second = judge.one(other, [_row(failed, "judge_failed")])
    again = Judge(_dup(other.id)).one(failed, [_row(other, "judged", second.decision)])
    assert [second.decision, again.decision] == ["accept_as_context", "decline"]


def _sent(request: dict) -> str:
    return json.dumps(request, sort_keys=True, default=str)


C = replace(A, id="c_c", content="The dock pump is serviced in March.")


@pytest.mark.parametrize("admitted_too", [False, True], ids=["alone", "beside an admitted note"])
@pytest.mark.parametrize("state", list(NOT_ADMITTED))
def test_it_is_judged_again_as_if_the_note_had_never_been_sent(
    state: str, admitted_too: bool
) -> None:
    others = [_row(C, "judged", "accept_as_context")] if admitted_too else []
    judge = Judge(_dup("c_a"), ADMIT)
    assert judge.one(B, [NOT_ADMITTED[state], *others]).decision == "accept_as_context"
    never_sent = Judge(ADMIT)
    never_sent.one(B, others)
    assert len(judge.requests) == 2
    assert _sent(judge.requests[1]) == _sent(never_sent.requests[0])


def test_the_later_checks_run_on_the_second_answer() -> None:
    rule = Directive(
        id="c_rule",
        content="Seals are checked monthly.",
        source_scope_id=SCOPE.id,
        created_at="2026-12-01T00:00:00+00:00",
    )
    judge = Judge(_dup("c_a"), {**ADMIT, "replaces": ["c_rule"]})
    judge.common["current_summary"] = EMPTY.model_copy(update={"directives": [rule]})
    judgment = judge.one(B, [NOT_ADMITTED["declined"]])
    assert judgment.decision == "decline" and "c_rule" in judgment.reasoning


@pytest.mark.parametrize("claim", ["c_a", "c_nowhere"])
def test_a_second_claim_on_an_id_not_listed_is_dropped_like_any_unknown_id(claim: str) -> None:
    judge = Judge(_dup("c_a"), _dup(claim))
    judgment = judge.one(B, [NOT_ADMITTED["declined"]])
    assert judgment.decision == "decline"
    assert len(judge.requests) == 2
    assert judgment.duplicate_of is None
    assert decline_class(judgment.record_notes) == "other"


def test_the_second_call_is_counted_as_a_duplicate_reask(monkeypatch: pytest.MonkeyPatch) -> None:
    kinds: list[str] = []
    monkeypatch.setattr(judge_usage, "_safe_record", lambda request, kind, **_: kinds.append(kind))
    Judge(_dup("c_a"), ADMIT).one(B, [NOT_ADMITTED["declined"]])
    Judge(ADMIT).one(B, [])
    assert kinds == ["judgment", "duplicate_reask", "judgment"]


def test_a_duplicate_of_an_admitted_note_stays_declined_and_counts_as_one() -> None:
    judge = Judge(_dup("c_a"))
    judgment = judge.one(B, [ADMITTED])
    assert judgment.decision == "decline"
    assert len(judge.requests) == 1
    assert judge.offered() == ["c_a", None]
    assert "A duplicate must repeat a row whose decision admitted it" in str(
        judge.requests[0]["system"]
    )
    assert decline_class(judgment.record_notes) == "duplicate"


def test_with_no_prior_row_nothing_is_offered() -> None:
    judge = Judge(ADMIT)
    judge.one(B, [])
    assert judge.offered() is None
    assert "A duplicate must repeat" not in str(judge.requests[0]["system"])


def test_zero_offers_nothing_and_asks_nothing_more(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text("[judge]\nduplicate_reask = 0\n", encoding="utf-8")
    judge = Judge(_dup("c_a"), config=config)
    judgment = judge.one(B, [NOT_ADMITTED["declined"]])
    assert judgment.decision == "decline"
    assert len(judge.requests) == 1
    assert judge.offered() is None
    assert "A duplicate must repeat" not in str(judge.requests[0]["system"])
    assert decline_class(judgment.record_notes) == "other"


def test_in_a_batch_a_duplicate_of_an_admitted_member_stands() -> None:
    judge = Judge(_batch(_verdict("c_a"), _verdict("c_b", "c_a", admit=False)))
    batch = judge.batch([A, B], [])
    assert [v.decision for v in batch.verdicts] == ["accept_as_context", "decline"]
    assert len(judge.requests) == 1
    assert decline_class(batch.record_notes_for("c_b")) == "duplicate"


def test_in_a_batch_two_members_declined_as_each_other_are_asked_once_more() -> None:
    judge = Judge(
        _batch(_verdict("c_a", "c_b", admit=False), _verdict("c_b", "c_a", admit=False)),
        _batch(_verdict("c_a"), _verdict("c_b", "c_a", admit=False)),
    )
    batch = judge.batch([A, B], [])
    assert [v.decision for v in batch.verdicts] == ["accept_as_context", "decline"]
    assert len(judge.requests) == 2
    assert call_kind_from_request(judge.requests[1]) == "duplicate_reask"


def test_two_members_each_declined_as_the_other_are_both_asked_again() -> None:
    judge = Judge(
        _batch(_verdict("c_a", "c_b", admit=False), _verdict("c_b", "c_a", admit=False)),
        _batch(_verdict("c_a"), _verdict("c_b")),
    )
    batch = judge.batch([A, B], [])
    line = judge.requests[1]["messages"][-1]["content"]
    assert "c_a was not admitted" in line and "c_b was not admitted" in line
    assert [v.decision for v in batch.verdicts] == ["accept_as_context", "accept_as_context"]


def test_the_field_says_a_duplicate_repeats_an_admitted_row() -> None:
    judge = Judge(_dup("c_a"))
    judge.one(B, [ADMITTED])
    schema = judge.requests[0]["tools"][0]["input_schema"]["properties"]["duplicate_of"]
    assert "Name only a row that was admitted" in schema["description"]


def test_the_ids_offered_are_this_scopes_recent_notes_and_never_the_judged_one(
    tmp_path: Path,
) -> None:
    w = World(tmp_path)

    def append(scope: str, text: str) -> str:
        return w.store.append_contribution(
            scope_id=scope,
            content=text,
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=ContributorRef(
                scope_id=scope, skill=None, session_id="s", ts="2026-12-22T00:00:00Z"
            ),
        ).id

    append("g_web", "The oldest note.")
    second = append("g_web", "The second note.")
    append("g_org", "Another scope's note.")
    third = append("g_web", "The third note.")
    judged = append("g_web", "The note being judged.")
    judge = Judge(_dup(None))
    scope = w.fleet.get_scope("g_web")
    _judge_and_record(
        contribution=w.store.get_contribution(judged),
        scope=scope,
        stratum=next(s for s in w.fleet.strata if s.id == scope.stratum_id),
        fleet=w.fleet,
        record_store=w.store,
        summary_store=w.summaries,
        scope_manager=judge.manager,
        summary_max_words=500,
        recency_window_size=3,
    )
    assert judge.offered() == [second, third, None]


def test_a_full_window_is_not_back_filled_when_judged_again(tmp_path: Path) -> None:
    w = World(tmp_path)
    scope = w.fleet.get_scope("g_web")

    def append(text: str) -> str:
        return w.store.append_contribution(
            scope_id="g_web",
            content=text,
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=ContributorRef(
                scope_id="g_web", skill=None, session_id="s", ts="2026-12-22T00:00:00Z"
            ),
        ).id

    def judge_it(ident: str, judge: Judge) -> None:
        answer = judge.manager._client.messages.create.side_effect  # noqa: SLF001

        def create(**kwargs):  # noqa: ANN003, ANN202
            if kwargs["tools"][0]["name"] != "submit_judgment":
                return _fake_response({"rules": []})  # the inherited-rule question
            return answer(**kwargs)

        judge.manager._client.messages.create.side_effect = create  # noqa: SLF001
        _judge_and_record(
            contribution=w.store.get_contribution(ident),
            scope=scope,
            stratum=next(s for s in w.fleet.strata if s.id == scope.stratum_id),
            fleet=w.fleet,
            record_store=w.store,
            summary_store=w.summaries,
            scope_manager=judge.manager,
            summary_max_words=500,
            recency_window_size=3,
        )

    ids = [append("The oldest note."), append("The second note."), append("The third note.")]
    judge_it(ids[2], Judge(ADMIT))
    judged = append("The note being judged.")
    ids.append(judged)
    judge = Judge(_dup(ids[1]), _dup(None))
    judge_it(judged, judge)

    def listed(call: int) -> list[str]:
        text = str(judge.requests[call]["messages"])
        return [i for i in ids if f"[{i}] at=" in text]

    # the first list is the window of three; the second is that list without the row that is
    # not in memory, and the oldest note does not take its place
    assert listed(0) == [ids[1], ids[2], judged]
    assert listed(1) == [ids[2], judged]


def test_stats_show_repeated_claims_on_their_own_line_only_when_there_are_any() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE contributions (id TEXT, scope_id TEXT)")
    conn.execute(
        "CREATE TABLE judgments (contribution_id TEXT, decision TEXT, notes TEXT, created_at TEXT)"
    )

    def declined(ident: str, scope: str, notes: str) -> None:
        conn.execute("INSERT INTO contributions VALUES (?, ?)", (ident, scope))
        conn.execute(
            "INSERT INTO judgments VALUES (?, 'decline', ?, '2026-12-25 00:00:00')", (ident, notes)
        )

    declined("c_1", "g_web", "Repeats it. [Duplicate claim on c_a, not in memory]")
    declined("c_2", "g_api", "No.")
    got = m5_declines(conn, "2026-01-01 00:00:00", None, None)
    assert got["g_web"]["duplicate_claim_not_in_memory"] == 1
    assert got["g_web"]["other"] == 0
    assert "duplicate_claim_not_in_memory" not in got["g_api"]
