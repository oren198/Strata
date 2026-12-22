"""1.25 B7 (ADR 0021 D7): a directive op may carry ``expires``; a judge's date is flagged, never
retired by mechanism, and the operator can clear it."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from strata import review_pass
from strata.forgetting import sweep_date_lapses_locked
from strata.operator import operator_clear_end
from strata.summary_store import EndCondition
from tests.v121_126_support import World, directive_answer


@pytest.fixture
def world(tmp_path: Path):  # noqa: ANN201
    w = World(tmp_path)
    yield w
    w.close()


def _append(expires: str | None) -> dict:
    return directive_answer([{"op": "append", "expires": expires}])


def _new(w: World, outcome):  # noqa: ANN001, ANN202
    return next(d for d in w.summaries.read("g_org").directives if d.id == outcome.contribution_id)


def _past(w: World, directive_id: str, set_by: str) -> None:
    summary = w.summaries.read("g_org")
    w.summaries.write(
        "g_org",
        summary.model_copy(
            update={
                "directives": [
                    d.model_copy(
                        update={
                            "end_condition": EndCondition(kind="date", until="2026-01-01"),
                            "set_by": set_by,
                        }
                    )
                    if d.id == directive_id
                    else d
                    for d in summary.directives
                ]
            }
        ),
    )


@pytest.mark.parametrize(
    ("expires", "kind", "value"),
    [
        ("until=2099-01-01", "date", "2099-01-01"),
        ("when=the audit closes", "judged", "the audit closes"),
    ],
)
def test_a_judge_expiry_is_stored_and_rendered(world: World, expires, kind, value) -> None:  # noqa: ANN001
    outcome = world.propose(_append(expires))
    directive = _new(world, outcome)
    assert directive.end_condition.kind == kind
    assert value in (directive.end_condition.until, directive.end_condition.condition)
    assert directive.set_by == f"judge:{outcome.contribution_id}"
    rendered = (Path(world.summaries.summaries_dir) / "g_org.md").read_text(encoding="utf-8")
    assert "- ends: " in rendered and f"set_by=judge:{outcome.contribution_id}" in rendered


def test_an_unusable_expiry_is_dropped_and_noted(world: World) -> None:
    outcome = world.propose(_append("until=next week"))
    assert _new(world, outcome).end_condition is None
    assert "next week" in world.store.get_judgment(outcome.contribution_id).notes


def test_a_passed_judge_date_is_flagged_and_never_retired(world: World) -> None:
    _past(world, "c_suite", "judge:c_x")
    assert sweep_date_lapses_locked("g_org", **world.kw()) == []
    assert "c_suite" in world.org_ids()
    (finding,) = review_pass.passed_expiries(world.fleet, world.summaries, datetime.now(tz=UTC))
    assert finding["item_ids"] == ["c_suite"]


def test_a_passed_author_date_still_lapses(world: World) -> None:
    _past(world, "c_suite", "c_suite")
    assert [r.directive_id for r in sweep_date_lapses_locked("g_org", **world.kw())] == ["c_suite"]


def test_clear_end_removes_only_the_end_condition_and_records_it(world: World) -> None:
    _past(world, "c_suite", "judge:c_x")
    before = next(d for d in world.summaries.read("g_org").directives if d.id == "c_suite")
    operator_clear_end("g_org", "c_suite", **world.kw())
    after = next(d for d in world.summaries.read("g_org").directives if d.id == "c_suite")
    assert after.end_condition is None and after.set_by is None
    assert after.content == before.content
    notes = [c.content for c in world.store.page_record(scope_id="g_org").contributions]
    assert any("c_suite" in n and "2026-01-01" in n for n in notes)


def test_clear_end_refuses_a_directive_with_no_end(world: World) -> None:
    with pytest.raises(ValueError):
        operator_clear_end("g_org", "c_suite", **world.kw())
    with pytest.raises(KeyError):
        operator_clear_end("g_org", "c_nope", **world.kw())
