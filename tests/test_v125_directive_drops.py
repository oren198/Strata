"""1.25 B3, directive half (ADR 0021 D3): a directive that leaves a scope's summary leaves a row.

Every summary write goes through ``SummaryStore.write``. That one write point compares the
directive ids before and after, and for each id that left it writes ONE ``directive_drops`` row:
the summary version where the directive is first absent, the path (``retire``, ``supersede``,
``fulfils``, ``lapse``, ``operator``, or ``unexplained`` when no act explains it) and the id of
the act's cause when known. A directive that stays writes nothing.

Each removal runs through the real engine path that makes it (a scripted judge through
``run_contribution`` or the batch judge, the session's retire act, the date-lapse sweep, the
operator's doors), so the row is the one the engine itself writes. The unexplained case is a
summary write that loses a directive with no act at all: the review pass's ``lost_rule`` finding
names that row, and the note's status reads its leaving from it.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from strata import forgetting, operator, review_pass
from strata.app import _judge_batch_and_record, _scope_lock
from strata.migrator import run_migrations
from strata.note_status import note_status
from strata.record_store import ContributorRef
from strata.scope_manager import ScopeManager
from strata.summary_store import EndCondition
from tests.test_scope_manager import _fake_response
from tests.v121_126_support import World

pytestmark = pytest.mark.usefixtures("relation_stub")

NOTICE = "The tide table changed, so this no longer binds."
SESSION = ContributorRef(
    scope_id="g_org", skill=None, session_id="s_org", ts="2026-11-23T09:00:00Z"
)
EVIDENCE = "The note says the audit closed on 9 November."
SRC = Path(__file__).resolve().parents[1] / "src" / "strata"


@pytest.fixture
def w(tmp_path: Path):  # noqa: ANN201
    world = World(tmp_path)
    # the fixture's two directives get the contribution rows a supersedes or a review pass needs
    for directive_id in ("c_suite", "c_tokens"):
        world.store._conn.execute(  # noqa: SLF001
            "INSERT OR IGNORE INTO contributions (id, scope_id, content, "
            "proposed_classification, subject, contributor_scope_id, contributor_session_id, "
            "contributor_ts) VALUES (?, 'g_org', 'seeded', 'directive', 'seed', 'g_org', "
            "'s_seed', 't')",
            (directive_id,),
        )
    world.store._conn.commit()  # noqa: SLF001
    # what every production store does where it is built (stores.py, the MCP server, the CLI,
    # the refresh worker, the HTTP dependency): summary writes report the directives that left
    world.summaries.attach_directive_drops(world.store.directive_drop_sink())
    yield world
    world.close()


def _drops(w: World) -> list:  # noqa: ANN401
    return w.store.list_directive_drops(scope_id="g_org")


def _version(w: World) -> int:
    return w.summaries.read("g_org").version


def _only_row(w: World, directive_id: str, path: str):  # noqa: ANN202
    (row,) = _drops(w)
    assert row.directive_id == directive_id
    assert row.path == path
    assert row.scope_id == "g_org"
    assert row.summary_version == _version(w)  # the version where it is first absent
    assert directive_id not in w.org_ids()
    return row


def _intent_of_retirement(w: World, directive_id: str) -> str:
    (intent_id,) = w.store._conn.execute(  # noqa: SLF001
        "SELECT intent_id FROM retirements WHERE directive_id = ?", (directive_id,)
    ).fetchone()
    return intent_id


# -- the migration ------------------------------------------------------------------------------


def test_migration_0042_creates_directive_drops_with_the_six_paths(tmp_path: Path) -> None:
    db = str(tmp_path / "fresh.db")
    assert "0042_directive_drops.sql" in run_migrations(db)
    with sqlite3.connect(db) as conn:
        columns = [r[1] for r in conn.execute("PRAGMA table_info(directive_drops)")]
        assert columns == [
            "id",
            "scope_id",
            "directive_id",
            "summary_version",
            "path",
            "cause_id",
            "created_at",
        ]
        for path in ("retire", "supersede", "fulfils", "lapse", "operator", "unexplained"):
            conn.execute(
                "INSERT INTO directive_drops (id, scope_id, directive_id, summary_version, path) "
                "VALUES (?, 'g', 'c', 1, ?)",
                (f"dd_{path}", path),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO directive_drops (id, scope_id, directive_id, summary_version, path) "
                "VALUES ('dd_x', 'g', 'c', 1, 'condensed')"
            )


# -- each removal path writes exactly one row with the right path --------------------------------


def _retire_answer(target: str, evidence: str | None = "no longer true") -> dict:
    op: dict = {"op": "retire", "id": target}
    if evidence is not None:
        op["changed_circumstance"] = evidence
    return {
        "decision": "accept_as_directive",
        "reasoning": "The rule no longer holds.",
        "directive_ops": [op],
        "new_context": None,
    }


def test_a_judged_retire_writes_one_retire_row_caused_by_the_contribution(w: World) -> None:
    outcome = w.propose(_retire_answer("c_suite"), supersedes="c_suite")
    row = _only_row(w, "c_suite", "retire")
    assert row.cause_id == outcome.contribution_id


def test_a_judged_supersede_writes_one_supersede_row_caused_by_the_superseder(w: World) -> None:
    answer = {
        "decision": "accept_as_directive",
        "reasoning": "Replaces the suite rule.",
        "directive_ops": [{"op": "supersede", "id": "c_suite"}, {"op": "append"}],
        "new_context": None,
    }
    outcome = w.propose(answer, supersedes="c_suite")
    row = _only_row(w, "c_suite", "supersede")
    assert row.cause_id == outcome.contribution_id


def test_a_batch_verdict_supersede_writes_one_supersede_row_caused_by_its_member(
    w: World,
) -> None:
    contributor = ContributorRef(
        scope_id="g_org", skill=None, session_id="s_org", ts="2026-11-21T09:00:00Z"
    )
    first = w.store.append_contribution(
        scope_id="g_org",
        content="Run the fast suite before publishing a release.",
        proposed_classification="directive",
        subject=None,
        supersedes="c_suite",
        contributor=contributor,
    )
    second = w.store.append_contribution(
        scope_id="g_org",
        content="The release train leaves on Tuesdays.",
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=contributor,
    )
    client = MagicMock()
    client.messages.create.return_value = _fake_response(
        {
            "verdicts": [
                {"contribution_id": first.id, "decision": "accept_as_directive", "reasoning": "r"},
                {"contribution_id": second.id, "decision": "accept_as_context", "reasoning": "r"},
            ],
            "directive_ops": [
                {"op": "supersede", "id": "c_suite", "contribution_id": first.id},
                {"op": "append", "contribution_id": first.id},
            ],
            "new_context": None,
        }
    )
    scope = w.fleet.get_scope("g_org")
    with _scope_lock("g_org"):
        _judge_batch_and_record(
            contributions=[first, second],
            scope=scope,
            stratum=next(s for s in w.fleet.strata if s.id == scope.stratum_id),
            fleet=w.fleet,
            record_store=w.store,
            summary_store=w.summaries,
            scope_manager=ScopeManager(client=client),
            summary_max_words=500,
        )
    row = _only_row(w, "c_suite", "supersede")
    assert row.cause_id == first.id


def test_a_confirmed_judged_end_condition_writes_one_fulfils_row(w: World) -> None:
    w.set_judged_end("c_suite")
    outcome = w.propose(_retire_answer("c_suite", EVIDENCE), fulfils="c_suite")
    row = _only_row(w, "c_suite", "fulfils")
    assert row.cause_id == outcome.contribution_id


def test_a_date_lapse_writes_one_lapse_row_caused_by_the_act(w: World) -> None:
    summary = w.summaries.read("g_org")
    w.summaries.write(
        "g_org",
        summary.model_copy(
            update={
                "directives": [
                    d.model_copy(
                        update={"end_condition": EndCondition(kind="date", until="2026-11-09")}
                    )
                    if d.id == "c_tokens"
                    else d
                    for d in summary.directives
                ]
            }
        ),
    )
    forgetting.sweep_date_lapses_locked(
        "g_org", now=datetime(2026, 11, 10, 12, tzinfo=UTC), **w.kw()
    )
    row = _only_row(w, "c_tokens", "lapse")
    assert row.cause_id == _intent_of_retirement(w, "c_tokens")


def test_a_sessions_own_retire_act_writes_one_retire_row_caused_by_the_act(w: World) -> None:
    forgetting.retire_directive("g_org", "c_tokens", "currency", NOTICE, SESSION, **w.kw())
    row = _only_row(w, "c_tokens", "retire")
    assert row.cause_id == _intent_of_retirement(w, "c_tokens")


def test_an_operator_retire_writes_one_operator_row_caused_by_the_retirement(w: World) -> None:
    retirement = operator.operator_retire("g_org", "c_tokens", "obsolete", **w.kw())
    row = _only_row(w, "c_tokens", "operator")
    assert row.cause_id == retirement.id


def test_an_operator_supersede_writes_one_operator_row_caused_by_the_correction(
    w: World,
) -> None:
    new_directive = operator.operator_supersede(
        "g_org", "c_tokens", "Access tokens expire after at most 5 minutes.", **w.kw()
    )
    row = _only_row(w, "c_tokens", "operator")
    assert row.cause_id == new_directive.id


# -- a directive that stays writes nothing --------------------------------------------------------


def test_an_admitted_directive_that_keeps_every_other_writes_no_row(w: World) -> None:
    answer = {
        "decision": "accept_as_directive",
        "reasoning": "A new rule.",
        "directive_ops": [{"op": "append"}],
        "new_context": None,
    }
    w.propose(answer)
    assert {"c_suite", "c_tokens"} <= set(w.org_ids())
    assert _drops(w) == []


def test_a_restore_writes_no_row_and_keeps_the_retire_row(w: World) -> None:
    forgetting.retire_directive("g_org", "c_tokens", "currency", NOTICE, SESSION, **w.kw())
    forgetting.restore_directive("c_tokens", "It binds again.", SESSION, **w.kw())
    assert "c_tokens" in w.org_ids()
    (row,) = _drops(w)
    assert (row.directive_id, row.path) == ("c_tokens", "retire")


# -- an unexplained drop --------------------------------------------------------------------------


def _lose_c_tokens_with_no_act(w: World) -> None:
    summary = w.summaries.read("g_org")
    w.summaries.write(
        "g_org",
        summary.model_copy(
            update={"directives": [d for d in summary.directives if d.id != "c_tokens"]}
        ),
    )


def test_a_write_that_loses_a_directive_with_no_act_writes_one_unexplained_row(w: World) -> None:
    _lose_c_tokens_with_no_act(w)
    row = _only_row(w, "c_tokens", "unexplained")
    assert row.cause_id is None
    assert re.fullmatch(r"dd_[0-9a-f]{16}", row.id)


def test_the_review_pass_lost_rule_names_the_unexplained_row(w: World) -> None:
    w.store.record_judgment(
        contribution_id="c_tokens", decision="accept_as_directive", judged_by="scope-manager"
    )
    _lose_c_tokens_with_no_act(w)
    (row,) = _drops(w)

    (finding,) = review_pass.lost_rules(w.store, w.fleet, w.summaries)
    assert finding["kind"] == "lost_rule" and finding["item_ids"] == ["c_tokens"]
    assert finding["unexplained_drop_ids"] == [row.id]


def test_note_status_reads_the_leaving_from_the_drop_row(w: World) -> None:
    judgment = w.store.record_judgment(
        contribution_id="c_tokens", decision="accept_as_directive", judged_by="scope-manager"
    )
    _lose_c_tokens_with_no_act(w)
    (row,) = _drops(w)
    states = w.store.list_contribution_states(scope_id="g_org")
    state = next(s for s in states if s.contribution_id == "c_tokens")

    status = note_status(
        "c_tokens", "g_org", state, judgment, record_store=w.store, summary_store=w.summaries
    )
    assert status["in_summary"] is False
    assert (status["dropped_at"], status["dropped_by"]) == (row.created_at, row.id)


# -- the one write point is wired wherever a store is built --------------------------------------


def test_every_store_that_keeps_snapshots_also_reports_directive_drops() -> None:
    """The write point reports drops through a sink, like the A2 snapshots: every place that
    builds a production SummaryStore attaches both, so no write path goes unrecorded."""
    sites = 0
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        snapshots = len(re.findall(r"\.attach_snapshots\(", text))
        drops = len(re.findall(r"\.attach_directive_drops\(", text))
        assert snapshots == drops, path.relative_to(SRC)
        sites += drops
    assert sites >= 5  # stores.py, the MCP server, the CLI, the refresh worker, the HTTP dependency
