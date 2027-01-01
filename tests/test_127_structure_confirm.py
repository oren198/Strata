"""1.27 (#331): the wording pairs a structure change produces are confirmed by the judge on the
scope's next judge run. Agents see only confirmed pairs; the operator sees the others labelled."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from strata import app, memory_settings
from strata.change_events import label_unchecked, structure_conflict_lines
from strata.fleet_changes import apply_as_operator, parse_change
from strata.perspective import change_event_dict, compose_perspective, label_for_operator
from strata.settings import get_settings
from strata.summary_store import Directive, ScopeSummary, SummaryStore
from tests.test_fleet_changes import _world

PARENT = "Sessions must expire after at most 15 minutes."
LOOSE = [
    "Sessions must expire after at most 60 minutes.",
    "Sessions must expire after at most 90 minutes.",
]
NOT_JUDGED = "possible conflict (by wording), not judged"
NOT_CHECKED = "not checked for meaning"


class Judge:
    def __init__(self, *verdicts: str | Exception) -> None:
        self.verdicts = list(verdicts)
        self.asked: list[str] = []

    def _classify_directive_relation(self, *, contribution, text, covered, context_words=None):  # noqa: ANN001, ANN202
        self.asked.append(text)
        verdict = self.verdicts.pop(0) if len(self.verdicts) > 1 else self.verdicts[0]
        if isinstance(verdict, Exception):
            raise verdict
        return {"verdict": verdict, "inherited_id": covered[0][0], "reason": "looser"}


@pytest.fixture(autouse=True)
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    path = tmp_path / "config.toml"
    path.write_text("", encoding="utf-8")
    monkeypatch.setattr(memory_settings, "project_config_path", lambda *a: path)
    monkeypatch.chdir(tmp_path)
    for name in ("ANTHROPIC_API_KEY", "STRATA_JUDGE_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield path
    get_settings.cache_clear()


def _configure_judge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-real")
    get_settings.cache_clear()


class World:
    """g_a1 holds looser rules and moves under g_b, which holds the tight one."""

    def __init__(self, tmp_path: Path, own: int = 1) -> None:
        fleet, self.store = _world(tmp_path)
        self.summaries = SummaryStore(str(tmp_path / "summaries"))
        self._write("g_b", [("c_new", PARENT)])
        self._write("g_a1", [(f"c_loose{i}", LOOSE[i]) for i in range(own)])
        apply_as_operator(
            fleet,
            self.store,
            parse_change("reparent", {"scope_id": "g_a1", "new_parent_id": "g_b"}),
        )
        self.fleet = type(fleet).load(fleet._path)

    def _write(self, scope_id: str, rows: list[tuple[str, str]]) -> None:
        stamp = "2026-10-01T00:00:00+00:00"
        self.summaries.write(
            scope_id,
            ScopeSummary(
                scope_id=scope_id,
                directives=[
                    Directive(id=i, content=c, source_scope_id=scope_id, created_at=stamp)
                    for i, c in rows
                ],
                context="",
                updated_at=stamp,
            ),
        )

    @property
    def event(self):  # noqa: ANN201
        (event,) = [e for e in self.store.list_change_events(scope_id="g_a1")]
        return event

    def payload(self) -> dict:
        return json.loads(self.event.after)

    def operator_lines(self) -> list[str]:
        return structure_conflict_lines({"kind": self.event.kind, "payload": self.payload()})

    def annotations(self) -> list[str]:
        composed = compose_perspective(
            "g_a1",
            fleet=self.fleet,
            summary_store=self.summaries,
            change_event_reader=lambda s: self.store.list_change_events(scope_id=s),
        )
        layer = next(x for x in composed["layers"] if x["relation"] == "self")
        return [d["annotation"] for d in layer["summary"]["directives"] if d.get("annotation")]

    def agent_lines(self) -> list[str]:
        return json.loads(change_event_dict(self.event)["after"])["conflict_lines"]

    def kw(self) -> dict:
        return {"fleet": self.fleet, "record_store": self.store, "summary_store": self.summaries}

    def judge_run(self, judge: Judge) -> None:
        """The catch-up refresh: drain-on-read, with nothing else left to judge."""
        for event in self.store.list_change_events(scope_id="g_a1", unprocessed_only=True):
            self.store.mark_change_event_processed(event.id)
        app.drain_scope("g_a1", scope_manager=judge, summary_max_words=500, **self.kw())


@pytest.fixture
def judged_fleet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    _configure_judge(monkeypatch)
    return World(tmp_path)


def test_an_unjudged_pair_is_hidden_from_agents_and_labelled_for_the_operator(
    judged_fleet: World,
) -> None:
    (pair,) = judged_fleet.payload()["conflicts"]
    assert pair["judged"] is None
    assert judged_fleet.annotations() == [] and judged_fleet.agent_lines() == []
    (line,) = judged_fleet.operator_lines()
    assert line.startswith(NOT_JUDGED)
    notice = judged_fleet.store.get_contribution(judged_fleet.event.contribution_id)
    assert "c_loose0 conflicts" not in notice.content


def test_the_next_refresh_confirms_the_pair_and_agents_then_see_it(judged_fleet: World) -> None:
    judged_fleet.judge_run(Judge("reject"))
    assert judged_fleet.payload()["conflicts"][0]["judged"] == "contradicts"
    (annotation,) = judged_fleet.annotations()
    assert annotation.startswith("Own directive c_loose0 conflicts")
    assert judged_fleet.agent_lines() == judged_fleet.operator_lines() == [annotation]


def test_a_pair_judged_fine_leaves_the_notice(judged_fleet: World) -> None:
    judged_fleet.judge_run(Judge("admit"))
    assert judged_fleet.payload()["conflicts"][0]["judged"] == "fine"
    assert judged_fleet.annotations() == [] and judged_fleet.agent_lines() == []
    (line,) = judged_fleet.operator_lines()
    assert line.startswith("judged: no conflict")


def test_a_failed_pair_is_tried_again_on_the_next_run(judged_fleet: World) -> None:
    judge = Judge(RuntimeError("down"), "reject")
    judged_fleet.judge_run(judge)
    assert judged_fleet.payload()["conflicts"][0]["judged"] == "failed"
    assert judged_fleet.annotations() == []
    judged_fleet.judge_run(judge)
    assert judged_fleet.payload()["conflicts"][0]["judged"] == "contradicts"
    assert len(judge.asked) == 2


def test_a_run_judges_at_most_structure_confirm_max_pairs(
    tmp_path: Path, config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_judge(monkeypatch)
    config.write_text("[judge]\nstructure_confirm_max = 1\n", encoding="utf-8")
    fleet = World(tmp_path, own=2)
    judge = Judge("reject")
    fleet.judge_run(judge)
    assert len(judge.asked) == 1 and len(fleet.annotations()) == 1
    fleet.judge_run(judge)
    assert len(judge.asked) == 2 and len(fleet.annotations()) == 2
    fleet.judge_run(judge)
    assert len(judge.asked) == 2


def test_open_pairs_make_the_refresh_worth_running(judged_fleet: World) -> None:
    for event in judged_fleet.store.list_change_events(scope_id="g_a1", unprocessed_only=True):
        judged_fleet.store.mark_change_event_processed(event.id)
    assert app.drain_is_noop("g_a1", **judged_fleet.kw()) is False
    judged_fleet.judge_run(Judge("reject"))
    assert app.drain_is_noop("g_a1", **judged_fleet.kw()) is True


def test_the_operator_command_confirms_on_demand(
    tmp_path: Path,
    config: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import strata.stores as stores_module  # noqa: PLC0415
    from strata import __main__ as cli  # noqa: PLC0415

    _configure_judge(monkeypatch)
    config.write_text("[judge]\nstructure_confirm_max = 0\n", encoding="utf-8")
    world = World(tmp_path, own=2)
    judge = Judge("reject", "admit")
    world.judge_run(judge)
    assert judge.asked == []  # 0: on demand only

    class _Stores:
        fleet_config = world.fleet
        record_store = world.store
        summary_store = world.summaries

        def __enter__(self):  # noqa: ANN204
            return self

        def __exit__(self, *exc):  # noqa: ANN002, ANN204
            return False

    monkeypatch.setattr(stores_module, "open_embedded_stores", lambda: _Stores())
    monkeypatch.setattr(cli, "_review_scope_manager", lambda: judge)
    assert cli.cmd_operator_confirm_conflicts(argparse.Namespace(scope_id="g_a1")) == 0
    assert "1 contradict, 1 do not, 0 could not be judged" in capsys.readouterr().out
    assert len(world.annotations()) == 1


# -- no judge configured ------------------------------------------------------------------------


def test_a_1_26_fleet_with_no_judge_shows_the_pair_as_before_labelled(tmp_path: Path) -> None:
    world = World(tmp_path)
    # what 1.26 stored: no "judged" on the pair
    payload = world.payload()
    for pair in payload["conflicts"]:
        pair.pop("judged", None)
    world.store._conn.execute(
        "UPDATE change_events SET after = ? WHERE id = ?", (json.dumps(payload), world.event.id)
    )
    world.store._conn.commit()

    (annotation,) = world.annotations()
    assert [annotation] == world.payload()["conflict_lines"]  # as 1.26 wrote it
    assert annotation.startswith("Own directive c_loose0 conflicts")
    assert NOT_CHECKED not in annotation
    notice = world.store.get_contribution(world.event.contribution_id)
    assert "c_loose0 conflicts" in notice.content and NOT_CHECKED not in notice.content
    composed = compose_perspective(
        "g_a1",
        fleet=world.fleet,
        summary_store=world.summaries,
        change_event_reader=lambda s: world.store.list_change_events(scope_id=s),
    )
    label_for_operator(composed, "g_a1", world.store.list_change_events(scope_id="g_a1"))
    own = next(x for x in composed["layers"] if x["relation"] == "self")
    (shown,) = [d["annotation"] for d in own["summary"]["directives"] if d.get("annotation")]
    assert shown == f"{annotation} ({NOT_CHECKED})"
    row = {"kind": world.event.kind, "payload": world.payload()}
    (line,) = label_unchecked(row, world.operator_lines())  # the fleet changes view
    assert line == f"{annotation} ({NOT_CHECKED})"
    assert app.drain_is_noop("g_a1", **world.kw()) is False  # the 1.26 notice is still owed
    app.drain_scope("g_a1", scope_manager=None, summary_max_words=500, **world.kw())
    assert "judged" not in world.payload()["conflicts"][0]


# -- restore_meaning_check = 0 ------------------------------------------------------------------


def test_the_setting_at_0_stores_and_shows_exactly_what_1_26_did(
    tmp_path: Path, config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_judge(monkeypatch)
    config.write_text("[judge]\nrestore_meaning_check = 0\n", encoding="utf-8")
    world = World(tmp_path)
    (pair,) = world.payload()["conflicts"]
    assert "judged" not in pair
    assert world.operator_lines() == world.payload()["conflict_lines"] == [pair["line"]]
    assert world.annotations() == [pair["line"]] and world.agent_lines() == [pair["line"]]
    assert change_event_dict(world.event)["after"] == world.event.after
    judge = Judge("admit")
    world.judge_run(judge)
    assert judge.asked == []
