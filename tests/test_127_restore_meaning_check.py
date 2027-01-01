"""1.27 (#331): a directive restore is checked for meaning. A restore that would set an inherited
directive aside is held at every level, one that follows goes ahead, a judge that cannot answer
holds it, and with no judge (or ``restore_meaning_check = 0``) restores behave as in 1.26."""

from __future__ import annotations

import argparse
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from strata import attention, memory_settings, review
from strata.forgetting import (
    RestoreRefused,
    restore_directive,
    retire_directive,
)
from strata.record_store import ContributorRef
from strata.settings import get_settings
from strata.summary_store import Directive, ScopeSummary
from tests import test_v18_243_publication_exception as t243
from tests.test_v120_forgetting_core import NOTICE, _org_ids

world = t243.world

REASON = "The retirement was a mistake; the rule still binds."
LOOSE = "Access tokens expire after at most 60 minutes."
WHY = "it allows four times the inherited lifetime"
WEB = ContributorRef(scope_id="g_web", skill=None, session_id="s_web", ts="t")
UNAVAILABLE_LABEL = "not checked: judge unavailable"
NOT_CHECKED = "not checked for meaning"


class Judge:
    """A scripted directive-relation answer."""

    def __init__(self, verdict: str | Exception) -> None:
        self.verdict = verdict
        self.asked: list[str] = []

    def _classify_directive_relation(self, *, contribution, text, covered, context_words=None):  # noqa: ANN001, ANN202
        self.asked.append(text)
        if isinstance(self.verdict, Exception):
            raise self.verdict
        return {"verdict": self.verdict, "inherited_id": "c_tokens", "reason": WHY}


@pytest.fixture(autouse=True)
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    """A project config of the test's own, and no judge key from the machine."""
    path = tmp_path / "config.toml"
    path.write_text("", encoding="utf-8")
    monkeypatch.setattr(memory_settings, "project_config_path", lambda *a: path)
    monkeypatch.chdir(tmp_path)
    for name in ("ANTHROPIC_API_KEY", "STRATA_JUDGE_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield path
    get_settings.cache_clear()


def _off(config: Path) -> None:
    config.write_text("[judge]\nrestore_meaning_check = 0\n", encoding="utf-8")


def _configure_judge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-real")
    get_settings.cache_clear()


def _kw(world, level: str = "auto") -> dict:  # noqa: ANN001
    world[0].automation = level
    return {"fleet": world[0], "record_store": world[1], "summary_store": world[2]}


def _retired(world, directive_id: str = "c_web_tokens", content: str = LOOSE) -> None:  # noqa: ANN001
    """A g_web directive, written and then retired by its own scope."""
    summary = world[2].read("g_web")
    world[2].write(
        "g_web",
        ScopeSummary(
            scope_id="g_web",
            directives=[
                *summary.directives,
                Directive(
                    id=directive_id,
                    content=content,
                    source_scope_id="g_web",
                    created_at="2026-10-01T00:00:00+00:00",
                ),
            ],
            context="",
            updated_at=summary.updated_at,
        ),
    )
    retire_directive("g_web", directive_id, "currency", NOTICE, WEB, **_kw(world))


def _web_ids(world) -> list[str]:  # noqa: ANN001
    return [d.id for d in world[2].read("g_web").directives]


def _restore(world, judge, level: str = "auto", directive_id: str = "c_web_tokens"):  # noqa: ANN001, ANN202
    return restore_directive(directive_id, REASON, WEB, judge=judge, **_kw(world, level))


def _requests(world):  # noqa: ANN001, ANN202
    return world[1].list_restore_requests(scope_id="g_web", disposition="held")


# -- 1: a contradicting restore is held, never refused ---------------------------------------


@pytest.mark.parametrize("level", ["auto", "manual", "supervised"])
def test_a_contradicting_restore_is_held_with_the_pair_at_every_level(world, level) -> None:  # noqa: ANN001
    _retired(world)
    held = _restore(world, Judge("reject"), level)
    assert held.held is True
    assert held.conflict["inherited_id"] == "c_tokens"
    assert "c_web_tokens" not in _web_ids(world)
    (request,) = _requests(world)
    assert request.meaning_check["conflict"] == {
        "inherited_id": "c_tokens",
        "inherited_scope": "g_org",
        "inherited_text": "Access tokens expire after at most 15 minutes.",
        "reason": WHY,
    }


def test_the_review_list_and_the_attention_list_show_the_pair(world) -> None:  # noqa: ANN001
    _retired(world)
    _restore(world, Judge("reject"))
    (item,) = review.list_held(record_store=world[1], scope_id="g_web").items
    assert "c_tokens" in item.meaning and "at most 15 minutes" in item.meaning
    assert WHY in item.meaning
    (entry,) = [
        i
        for i in attention.attention_items(world[1], world[2], world[0], config_path=None)
        if i["kind"] == "held"
    ]
    assert "conflicts with inherited c_tokens" in entry["why"]


def test_the_operator_approves_a_held_conflict_and_the_pair_is_recorded(world) -> None:  # noqa: ANN001
    _retired(world)
    held = _restore(world, Judge("reject"))
    review.approve(held.request_id, operator="oren", **_kw(world))
    assert "c_web_tokens" in _web_ids(world)
    (row,) = world[1].list_metric_events(kind="directive_restored", scope_id="g_web")
    assert row["detail"]["accepted_conflict"]["inherited_id"] == "c_tokens"


def test_the_operator_rejects_a_held_conflict_and_it_stays_retired(world) -> None:  # noqa: ANN001
    _retired(world)
    held = _restore(world, Judge("reject"))
    review.reject(held.request_id, operator="oren", reason="No.", **_kw(world))
    assert "c_web_tokens" not in _web_ids(world) and _requests(world) == []


# -- 2: a restore that follows restores ------------------------------------------------------


def test_a_restore_the_judge_clears_restores_even_where_the_wording_check_would_refuse(
    world,
) -> None:  # noqa: ANN001
    _retired(world)
    judge = Judge("admit")
    done = _restore(world, judge)
    assert getattr(done, "held", False) is False and done.label is None
    assert "c_web_tokens" in _web_ids(world) and judge.asked == [LOOSE]


def test_a_cleared_restore_under_supervised_waits_and_can_then_be_approved(world) -> None:  # noqa: ANN001
    _retired(world)
    held = _restore(world, Judge("admit"), "supervised")
    assert held.held is True and held.conflict is None and held.label is None
    review.approve(held.request_id, operator="oren", **_kw(world))
    assert "c_web_tokens" in _web_ids(world)


# -- 3: a configured judge that cannot answer ------------------------------------------------


@pytest.mark.parametrize("level", ["auto", "supervised"])
def test_a_judge_that_fails_holds_the_restore(world, level) -> None:  # noqa: ANN001
    _retired(world)
    held = _restore(world, Judge(RuntimeError("connection refused")), level)
    assert held.held is True and held.label == UNAVAILABLE_LABEL
    assert "c_web_tokens" not in _web_ids(world)
    (item,) = review.list_held(record_store=world[1], scope_id="g_web").items
    assert item.meaning == UNAVAILABLE_LABEL


def test_an_answer_that_cannot_be_read_holds_the_restore(world) -> None:  # noqa: ANN001
    from strata.scope_manager import ScopeManager  # noqa: PLC0415

    _retired(world)
    client = MagicMock()
    client.messages.create.return_value = MagicMock(content=[], stop_reason="end_turn")
    held = _restore(world, ScopeManager(client=client))
    assert held.held is True and held.label == UNAVAILABLE_LABEL


def test_a_judge_that_cannot_be_built_is_unavailable_not_absent(
    world, monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: ANN001
    from strata import meaning_check  # noqa: PLC0415

    _configure_judge(monkeypatch)

    def _broken():  # noqa: ANN202
        raise RuntimeError("no client")

    _retired(world)
    held = _restore(world, meaning_check.restore_judge(get_settings(), _broken))
    assert held.held is True and held.label == UNAVAILABLE_LABEL


# -- 4: no judge configured keeps 1.26 ---------------------------------------------------------


def test_with_no_judge_configured_there_is_no_restore_judge(world) -> None:  # noqa: ANN001
    from strata import meaning_check  # noqa: PLC0415

    assert meaning_check.restore_judge(get_settings()) is None


def test_a_1_26_fleet_with_no_judge_works_exactly_as_before(world) -> None:  # noqa: ANN001
    """The upgrade: a held request filed by 1.26 (no check stored), the wording refusal, and a
    plain restore at auto."""
    _retired(world, "c_web_old", "Deploys run from the main branch.")
    held = restore_directive("c_web_old", REASON, WEB, **_kw(world, "supervised"))
    assert held.held is True and held.conflict is None
    review.approve(held.request_id, operator="oren", **_kw(world, "supervised"))
    assert "c_web_old" in _web_ids(world)

    _retired(world)
    with pytest.raises(RestoreRefused, match="[Rr]estore refused"):
        restore_directive("c_web_tokens", REASON, WEB, **_kw(world))
    assert "c_web_tokens" not in _web_ids(world) and _requests(world) == []
    # under supervision 1.26 held without looking, and refused when the operator approved
    held = restore_directive("c_web_tokens", REASON, WEB, **_kw(world, "supervised"))
    assert held.held is True and held.label == NOT_CHECKED
    with pytest.raises(review.ReviewRefusal, match="[Rr]estore refused"):
        review.approve(held.request_id, operator="oren", **_kw(world, "supervised"))
    assert "c_web_tokens" not in _web_ids(world)


def test_with_no_judge_a_restore_is_labelled_not_checked(world) -> None:  # noqa: ANN001
    _retired(world, "c_web_old", "Deploys run from the main branch.")
    done = restore_directive("c_web_old", REASON, WEB, **_kw(world))
    assert done.label == NOT_CHECKED and "c_web_old" in _web_ids(world)


# -- 5: restore_meaning_check = 0 is 1.26 ------------------------------------------------------


def test_the_setting_at_0_keeps_the_wording_refusal_and_never_asks_the_judge(
    world, config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: ANN001
    from strata import meaning_check  # noqa: PLC0415

    _configure_judge(monkeypatch)
    _off(config)
    _retired(world)
    judge = Judge("admit")
    assert meaning_check.restore_judge(get_settings(), lambda: judge) is None
    with pytest.raises(RestoreRefused, match="[Rr]estore refused"):
        _restore(world, judge)
    assert judge.asked == []


def test_the_setting_at_0_restores_without_any_label_or_stored_check(world, config: Path) -> None:  # noqa: ANN001
    _off(config)
    _retired(world, "c_web_old", "Deploys run from the main branch.")
    done = _restore(world, Judge("reject"), directive_id="c_web_old")
    assert done.label is None and "c_web_old" in _web_ids(world)
    (row,) = world[1].list_metric_events(kind="directive_restored", scope_id="g_web")
    assert "accepted_conflict" not in row["detail"]


def test_the_setting_at_0_leaves_the_operator_door_as_1_26(world, config: Path) -> None:  # noqa: ANN001
    from strata.operator import operator_restore_directive  # noqa: PLC0415

    _off(config)
    _retired(world)
    with pytest.raises(RestoreRefused, match="[Rr]estore refused"):
        operator_restore_directive(
            "g_web", "c_web_tokens", REASON, judge=None, despite_conflict=True, **_kw(world)
        )


# -- 6: the operator's door ---------------------------------------------------------------------


def test_with_no_judge_the_operator_command_warns_by_wording_and_can_go_on(
    world, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:  # noqa: ANN001
    import strata.stores as stores_module  # noqa: PLC0415
    from strata import __main__ as cli  # noqa: PLC0415

    fleet, store, summaries = world

    class _Stores:
        fleet_config = fleet
        record_store = store
        summary_store = summaries

        def __enter__(self):  # noqa: ANN204
            return self

        def __exit__(self, *exc):  # noqa: ANN002, ANN204
            return False

    _retired(world)
    monkeypatch.setattr(stores_module, "open_embedded_stores", lambda: _Stores())
    args = argparse.Namespace(scope_id="g_web", directive_id="c_web_tokens", reason=REASON)
    assert cli.cmd_operator_restore_directive(args) == 1
    said = capsys.readouterr().err
    assert "Restore refused: Contradicts inherited c_tokens" in said
    assert "Access tokens expire after at most 15 minutes." in said
    assert "--despite-conflict" in said
    assert "c_web_tokens" not in _web_ids(world)

    args.despite_conflict = True
    assert cli.cmd_operator_restore_directive(args) == 0
    out = capsys.readouterr().out
    assert "Warning: By wording, it conflicts with inherited c_tokens" in out
    assert NOT_CHECKED in out and "c_web_tokens" in _web_ids(world)
    (row,) = store.list_metric_events(kind="directive_restored", scope_id="g_web")
    assert row["detail"]["accepted_conflict"]["conflict"]["inherited_id"] == "c_tokens"


def test_with_no_judge_the_console_warns_by_wording_and_restores_anyway(world, console) -> None:  # noqa: ANN001
    from strata import app  # noqa: PLC0415

    _retired(world)
    console.app.dependency_overrides[app.get_restore_judge] = lambda: None
    rows = console.get("/operator/restorable?scope_id=g_web").json()["directives"]
    assert [r["restorable"] for r in rows if r["directive_id"] == "c_web_tokens"] == [True]
    url = "/operator/scopes/g_web/directives/c_web_tokens/restore"
    first = console.post(url, json={"reason": REASON})
    assert first.status_code == 409 and first.json()["needs_confirmation"] is True
    assert "c_tokens" in first.json()["detail"]
    assert "c_web_tokens" not in _web_ids(world)
    again = console.post(url, json={"reason": REASON, "despite_conflict": True})
    assert again.status_code == 200 and again.json()["meaning_check"] == NOT_CHECKED
    assert "c_web_tokens" in _web_ids(world)


@pytest.mark.parametrize(
    ("verdict", "said"), [("reject", "c_tokens"), (RuntimeError("down"), UNAVAILABLE_LABEL)]
)
def test_the_operator_is_warned_first_and_can_always_go_on(world, verdict, said) -> None:  # noqa: ANN001
    from strata.operator import operator_restore_directive  # noqa: PLC0415

    _retired(world)
    with pytest.raises(RestoreRefused, match=said):
        operator_restore_directive(
            "g_web", "c_web_tokens", REASON, judge=Judge(verdict), **_kw(world)
        )
    assert "c_web_tokens" not in _web_ids(world)
    operator_restore_directive(
        "g_web",
        "c_web_tokens",
        REASON,
        judge=Judge(verdict),
        despite_conflict=True,
        **_kw(world),
    )
    assert "c_web_tokens" in _web_ids(world)


def test_the_operator_command_shows_the_pair_and_takes_despite_conflict(
    world, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:  # noqa: ANN001
    import strata.stores as stores_module  # noqa: PLC0415
    from strata import __main__ as cli  # noqa: PLC0415

    fleet, store, summaries = world

    class _Stores:
        fleet_config = fleet
        record_store = store
        summary_store = summaries

        def __enter__(self):  # noqa: ANN204
            return self

        def __exit__(self, *exc):  # noqa: ANN002, ANN204
            return False

    monkeypatch.setattr(stores_module, "open_embedded_stores", lambda: _Stores())
    _configure_judge(monkeypatch)
    monkeypatch.setattr(cli, "_review_scope_manager", lambda: Judge("reject"))
    _retired(world)
    args = argparse.Namespace(
        scope_id="g_web", directive_id="c_web_tokens", reason=REASON, despite_conflict=False
    )
    assert cli.cmd_operator_restore_directive(args) == 1
    said = capsys.readouterr().err
    assert "c_tokens" in said and "--despite-conflict" in said
    args.despite_conflict = True
    assert cli.cmd_operator_restore_directive(args) == 0
    assert "c_web_tokens" in _web_ids(world)


def test_the_review_list_command_prints_the_pair(
    world, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:  # noqa: ANN001
    import strata.stores as stores_module  # noqa: PLC0415
    from strata import __main__ as cli  # noqa: PLC0415

    class _Stores:
        record_store = world[1]

        def __enter__(self):  # noqa: ANN204
            return self

        def __exit__(self, *exc):  # noqa: ANN002, ANN204
            return False

    _retired(world)
    _restore(world, Judge("reject"))
    monkeypatch.setattr(stores_module, "open_embedded_stores", lambda: _Stores())
    assert cli.cmd_operator_review_list(argparse.Namespace(scope=None)) == 0
    assert "conflicts with inherited c_tokens" in capsys.readouterr().out


@pytest.fixture
def console(world, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN001, ANN201
    from strata import app  # noqa: PLC0415

    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(tmp_path / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", str(tmp_path / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(tmp_path / "summaries"))
    _configure_judge(monkeypatch)
    application = app.create_app(settings=get_settings())
    judge = Judge("reject")
    application.dependency_overrides[app.get_restore_judge] = lambda: judge
    with TestClient(application) as http:
        yield http


URL = "/operator/scopes/g_web/directives/c_web_tokens/restore"


def test_the_console_restore_asks_to_confirm_and_then_goes_on(world, console) -> None:  # noqa: ANN001
    _retired(world)
    rows = console.get("/operator/restorable?scope_id=g_web").json()["directives"]
    assert [r["restorable"] for r in rows if r["directive_id"] == "c_web_tokens"] == [True]
    warned = console.post(URL, json={"reason": REASON})
    assert warned.status_code == 409, warned.text
    assert warned.json()["needs_confirmation"] is True
    assert "c_tokens" in warned.json()["detail"]
    assert "c_web_tokens" not in _web_ids(world)
    done = console.post(URL, json={"reason": REASON, "despite_conflict": True})
    assert done.status_code == 200, done.text
    assert "c_web_tokens" in _web_ids(world)


def test_the_consoles_held_list_carries_the_pair(world, console) -> None:  # noqa: ANN001
    _retired(world)
    _restore(world, Judge("reject"))
    assert "c_tokens" in console.get("/review/held").text
    assert "conflicts with inherited c_tokens" in console.get("/review/held").text


# -- the agent's tool ---------------------------------------------------------------------------


async def test_the_tool_answers_held_with_the_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from strata import meaning_check  # noqa: PLC0415
    from tests.test_mcp_server import _load_mcp_module, _make_db, _make_fleet_yaml  # noqa: PLC0415
    from tests.test_v120_forgetting_peripherals import _bound, _write_summary  # noqa: PLC0415

    summaries = str(tmp_path / "summaries")
    mod = _load_mcp_module(_make_db(tmp_path), summaries, str(_make_fleet_yaml(tmp_path)))
    _write_summary(summaries, "g_arch")
    with _bound(mod, "g_arch"):
        await mod.strata_retire("c_keep", "currency", NOTICE)
    monkeypatch.setattr(meaning_check, "restore_judge", lambda *a: Judge(RuntimeError("down")))
    monkeypatch.setattr(
        meaning_check, "inherited_texts", lambda *a: [("c_tokens", "g_root", "A rule.")]
    )
    with _bound(mod, "g_arch"):
        result = await mod.strata_restore_directive("c_keep", REASON)
    assert result["restored"] is False and result["held"] is True
    assert result["meaning_check"] == UNAVAILABLE_LABEL
    assert UNAVAILABLE_LABEL in result["message"]


# -- 8: the settings ------------------------------------------------------------------------------


def test_both_settings_have_defaults_console_rows_and_docs() -> None:
    from strata import settings_view  # noqa: PLC0415

    root = Path(__file__).parent.parent
    source = Path(settings_view.__file__).read_text(encoding="utf-8")
    reference = (root / "REFERENCE.md").read_text(encoding="utf-8")
    unreleased = (root / "CHANGELOG.md").read_text(encoding="utf-8").split("\n## ")[1]
    for name, default in (("restore_meaning_check", 1), ("structure_confirm_max", 10)):
        spec = next(s for s in memory_settings.REGISTRY.values() if s.name == name)
        assert (spec.section, spec.default, spec.minimum) == ("judge", default, 0)
        assert f'"[judge] {name}"' in source
        assert f"| `{name}` | `[judge]` | {default} | 0 |" in reference
        assert name in unreleased


def test_org_is_untouched_by_the_web_restores(world) -> None:  # noqa: ANN001
    assert "c_tokens" in _org_ids(world)
