"""#306: a scope may override a setting in fleet.yaml; `summary_max_words` is the first.

No live call: the judge is the real ScopeManager with a scripted client.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml
from fastapi.testclient import TestClient

# imported here, before any test: a first import inside a test would keep that test's guarded
# project loader (conftest) for the rest of the run
import strata.config_report  # noqa: F401
import strata.mcp.server as mcp_server
from strata.__main__ import _build_parser, cmd_doctor, cmd_register, main
from strata.app import create_app, run_contribution
from strata.fleet_changes import (
    Actor,
    FleetChangeError,
    apply_as_operator,
    cli_fleet,
    parse_change,
    propose,
)
from strata.fleet_config import FleetConfig
from strata.migrator import run_migrations
from strata.record_store import ContributorRef, RecordStore
from strata.scope_manager import ScopeManager
from strata.settings import Settings, get_settings
from strata.summary_store import SummaryStore

KEY = "summary_max_words"
ENV = "STRATA_SUMMARY_MAX_WORDS"
_ABSENT = object()


def _fleet_doc(x_extra: dict | None = None) -> dict:
    return {
        "strata": [
            {"id": "s0", "name": "Root", "ordinal": 0},
            {"id": "s1", "name": "Leaf", "ordinal": 1},
        ],
        "scopes": [
            {"id": "g_root", "name": "Root", "stratum_id": "s0"},
            {"id": "g_x", "name": "X", "stratum_id": "s1", **(x_extra or {})},
            {"id": "g_y", "name": "Y", "stratum_id": "s1"},
        ],
        "edges": [
            {"from": "g_x", "to": "g_root", "kind": "chain"},
            {"from": "g_y", "to": "g_root", "kind": "chain"},
        ],
    }


def _write(tmp_path: Path, x_extra: dict | None = None) -> Path:
    path = tmp_path / "fleet.yaml"
    path.write_text(yaml.safe_dump(_fleet_doc(x_extra), sort_keys=False), encoding="utf-8")
    return path


def _load(tmp_path: Path, override: object = _ABSENT) -> FleetConfig:
    extra = None if override is _ABSENT else {"settings": {KEY: override}}
    return FleetConfig.load(_write(tmp_path, extra))


def _client() -> MagicMock:
    def create(**kw):  # noqa: ANN003, ANN202
        note = "Deploys run from the main branch."
        answer = {
            "decision": "accept_as_context",
            "reasoning": "ok",
            "directive_ops": [],
            "new_context": note,
        }
        block = MagicMock(type="tool_use", input=answer)
        return MagicMock(content=[block], stop_reason="tool_use", usage=None)

    client = MagicMock()
    client.messages.create.side_effect = create
    return client


def _contribute(tmp_path: Path, fleet: FleetConfig, scope_id: str, words: int = 500) -> list[str]:
    """Contribute one context note; return every request the judge got, ids and times blanked."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    db = str(tmp_path / "strata.db")
    run_migrations(db)
    client = _client()
    scope = fleet.get_scope(scope_id)
    stratum = next(s for s in fleet.strata if s.id == scope.stratum_id)
    with RecordStore(db) as records:
        run_contribution(
            scope=scope,
            stratum=stratum,
            content="Deploys run from the main branch.",
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=ContributorRef(
                scope_id=scope_id, skill="dev", session_id="s", ts="2026-11-01T09:00:00+00:00"
            ),
            fleet=fleet,
            record_store=records,
            summary_store=SummaryStore(str(tmp_path / "summaries")),
            scope_manager=ScopeManager(client=client),
            summary_max_words=words,
        )
    requests = []
    for call in client.messages.create.call_args_list:
        text = json.dumps(call.kwargs, sort_keys=True, default=str)
        text = re.sub(r"c_[0-9a-f]{16}", "c_ID", text)
        requests.append(re.sub(r"\d{4}-\d{2}-\d{2}[ T][0-9:.+Z]+", "TIME", text))
    return requests


def _budget_lines(requests: list[str]) -> list[str]:
    return re.findall(r"at most (\d+) words", " ".join(requests))


# -- the resolver -------------------------------------------------------------


def test_a_scope_without_settings_uses_the_fleet_value(tmp_path: Path) -> None:
    from strata.scope_settings import scope_setting

    fleet = _load(tmp_path)

    assert scope_setting(fleet.get_scope("g_x"), KEY, 700) == (700, "fleet")
    assert scope_setting(fleet.get_scope("g_x"), KEY, 500, fleet_set=False) == (500, "default")


def test_a_scope_value_wins_and_says_so(tmp_path: Path) -> None:
    from strata.scope_settings import scope_setting

    fleet = _load(tmp_path, 1200)

    assert scope_setting(fleet.get_scope("g_x"), KEY, 500) == (1200, "scope")
    assert scope_setting(fleet.get_scope("g_y"), KEY, 500) == (500, "fleet")


@pytest.mark.parametrize("value", [1, 5000, 6000, 100000])
def test_the_limits_themselves_are_accepted(tmp_path: Path, value: int) -> None:
    from strata.scope_settings import scope_setting

    fleet = _load(tmp_path, value)

    assert scope_setting(fleet.get_scope("g_x"), KEY, 500) == (value, "scope")


@pytest.mark.parametrize(
    "extra",
    [
        {"settings": {KEY: 0}},
        {"settings": {KEY: -5}},
        {"settings": {KEY: "900"}},
        {"settings": {KEY: 9.5}},
        {"settings": {KEY: True}},
        {"settings": {KEY: None}},
        {"settings": {"summary_max_word": 900}},
        {"settings": [KEY, 900]},
        {"settings": "900"},
        {KEY: 900},
    ],
    ids=str,
)
def test_a_bad_value_loads_warns_and_uses_the_fleet_value(
    tmp_path: Path, extra: dict, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from strata.scope_settings import problems, scope_setting

    monkeypatch.setattr("strata.scope_settings._warned", set())  # each warning is logged once
    with caplog.at_level(logging.WARNING):
        fleet = FleetConfig.load(_write(tmp_path, extra))
        value = scope_setting(fleet.get_scope("g_x"), KEY, 500)

    assert value == (500, "fleet")
    found = problems(fleet.get_scope("g_x"))
    assert len(found) == 1 and "g_x" in found[0]
    assert any("g_x" in r.getMessage() for r in caplog.records)
    assert problems(fleet.get_scope("g_y")) == []


# -- what the judge is sent ---------------------------------------------------


def test_each_scope_is_judged_with_its_own_budget(tmp_path: Path) -> None:
    fleet = _load(tmp_path, 1200)

    assert set(_budget_lines(_contribute(tmp_path / "x", fleet, "g_x"))) == {"1200"}
    assert set(_budget_lines(_contribute(tmp_path / "y", fleet, "g_y"))) == {"500"}


def test_an_override_changes_only_that_scopes_budget_in_requests(tmp_path: Path) -> None:
    for name in ("plain", "set"):
        (tmp_path / name).mkdir()  # the two fleets
    plain = _load(tmp_path / "plain")
    overridden = _load(tmp_path / "set", 1200)

    y_plain = _contribute(tmp_path / "plain" / "y", plain, "g_y")
    y_set = _contribute(tmp_path / "set" / "y", overridden, "g_y")
    x_plain = _contribute(tmp_path / "plain" / "x", plain, "g_x")
    x_set = _contribute(tmp_path / "set" / "x", overridden, "g_x")

    assert y_set == y_plain
    assert x_set != x_plain
    assert [r.replace("at most 1200 words", "at most 500 words") for r in x_set] == x_plain


def test_judge_batch_uses_the_scope_budget(tmp_path: Path) -> None:
    fleet = _load(tmp_path, 1200)
    scope = fleet.get_scope("g_x")
    client = MagicMock()
    client.messages.create.side_effect = RuntimeError("stop")
    contributor = ContributorRef(
        scope_id="g_x", skill="dev", session_id="s", ts="2026-11-01T09:00:00+00:00"
    )
    db = str(tmp_path / "strata.db")
    run_migrations(db)
    with RecordStore(db) as records:
        notes = [
            records.append_contribution(
                scope_id="g_x",
                contributor=contributor,
                content=f"Note {n}.",
                subject=None,
                supersedes=None,
                proposed_classification="context",
            )
            for n in (1, 2)
        ]
    with pytest.raises(Exception, match="stop"):
        ScopeManager(client=client).judge_batch(
            scope=scope,
            stratum=fleet.strata[1],
            current_summary=None,
            recent_contributions=[],
            new_contributions=notes,
            summary_max_words=500,
        )

    sent = json.dumps(client.messages.create.call_args.kwargs, default=str)
    assert "at most 1200 words" in sent and "at most 500 words" not in sent


def test_the_write_side_uses_the_scope_budget(tmp_path: Path) -> None:
    """A fleet budget of 3 words would be over budget on a 6-word note; 1200 is not."""
    fleet = _load(tmp_path, 1200)

    over = _contribute(tmp_path / "y", fleet, "g_y", words=3)
    under = _contribute(tmp_path / "x", fleet, "g_x", words=3)

    assert len(under) == 1
    assert set(_budget_lines(under)) == {"1200"}
    assert set(_budget_lines(over)) == {"3"}


# -- the fleet change ---------------------------------------------------------


def _world(tmp_path: Path) -> tuple[FleetConfig, RecordStore]:
    fleet = _load(tmp_path)
    db = str(tmp_path / "strata.db")
    run_migrations(db)
    return fleet, RecordStore(db)


def _set(value: object, scope_id: str = "g_x", key: str = KEY):  # noqa: ANN202
    return parse_change("set_setting", {"scope_id": scope_id, "key": key, "value": value})


def _raw_x(fleet: FleetConfig) -> dict:
    raw = yaml.safe_load(fleet._path.read_text(encoding="utf-8"))  # noqa: SLF001
    return next(s for s in raw["scopes"] if s["id"] == "g_x")


def test_the_operator_sets_and_unsets(tmp_path: Path) -> None:
    fleet, records = _world(tmp_path)

    apply_as_operator(fleet, records, _set(1200))
    assert _raw_x(fleet)["settings"] == {KEY: 1200}

    apply_as_operator(fleet, records, _set(None))
    assert "settings" not in _raw_x(fleet)


def test_setting_one_key_keeps_the_other_entries(tmp_path: Path) -> None:
    fleet = FleetConfig.load(
        _write(tmp_path, {"description": "Billing.", "settings": {"later_key": 1}})
    )
    db = str(tmp_path / "strata.db")
    run_migrations(db)

    apply_as_operator(fleet, RecordStore(db), _set(1200))

    assert _raw_x(fleet)["settings"] == {"later_key": 1, KEY: 1200}
    assert _raw_x(fleet)["description"] == "Billing."


def test_only_the_operator_applies_it(tmp_path: Path) -> None:
    fleet, records = _world(tmp_path)

    for scope_id in ("g_root", "g_x"):
        result = propose(fleet, records, _set(1200), proposer=Actor(scope_id))
        assert result.status == "pending" and result.owner_scope_id is None

    assert "settings" not in _raw_x(fleet)


@pytest.mark.parametrize(
    ("value", "key"),
    [(0, KEY), (-1, KEY), ("900", KEY), (True, KEY), (900, "nope"), (None, "nope")],
)
def test_a_bad_value_is_refused_at_write(value: object, key: str) -> None:
    with pytest.raises(FleetChangeError) as err:
        _set(value, key=key)

    assert KEY in err.value.message


def test_an_unknown_scope_is_refused(tmp_path: Path) -> None:
    fleet, records = _world(tmp_path)

    with pytest.raises(FleetChangeError):
        apply_as_operator(fleet, records, _set(1200, scope_id="g_nope"))


# -- the command line ---------------------------------------------------------


def _cli(tmp_path: Path, *argv: str) -> int:
    args = _build_parser().parse_args(["fleet", *argv])
    args.db = str(tmp_path / "strata.db")
    args.fleet_path = str(tmp_path / "fleet.yaml")
    return cli_fleet(args)


def test_cli_set_show_and_unset(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    fleet, _ = _world(tmp_path)

    assert _cli(tmp_path, "set", "g_x", KEY, "1200") == 0
    assert _raw_x(fleet)["settings"] == {KEY: 1200}
    capsys.readouterr()

    assert _cli(tmp_path, "show") == 0
    lines = capsys.readouterr().out.splitlines()
    assert any("g_x" in line and "1200" in line and "scope" in line for line in lines)
    assert any("g_y" in line and "500" in line and "default" in line for line in lines)

    assert _cli(tmp_path, "set", "g_x", KEY, "--unset") == 0
    assert "settings" not in _raw_x(fleet)


@pytest.mark.parametrize("argv", [["abc"], ["0"], [], ["900", "--unset"]])
def test_cli_refuses(tmp_path: Path, argv: list[str]) -> None:
    fleet, _ = _world(tmp_path)

    try:
        code = _cli(tmp_path, "set", "g_x", KEY, *argv)
    except SystemExit as exc:
        code = exc.code

    assert code != 0
    assert "settings" not in _raw_x(fleet)


# -- doctor and the Console API ----------------------------------------------


def test_doctor_fails_the_check_without_failing_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    (tmp_path / ".git").mkdir()
    args = _build_parser().parse_args(["register", str(tmp_path), "--harness", "claude-code"])
    assert cmd_register(args) == 0
    fleet_path = tmp_path / ".strata" / "fleet.yaml"
    monkeypatch.chdir(tmp_path)
    fleet_path.write_text(yaml.safe_dump(_fleet_doc()), encoding="utf-8")
    capsys.readouterr()
    clean = cmd_doctor(argparse.Namespace())
    assert "Scope settings" not in "".join(capsys.readouterr())

    fleet_path.write_text(yaml.safe_dump(_fleet_doc({"settings": {KEY: 0}})), encoding="utf-8")
    bad = cmd_doctor(argparse.Namespace())
    out = "".join(capsys.readouterr())  # a warning goes to stderr

    assert any("Scope settings (g_x)" in line for line in out.splitlines())
    assert bad == clean

    fleet_path.write_text(yaml.safe_dump(_fleet_doc({"settings": {KEY: 6000}})), encoding="utf-8")
    assert cmd_doctor(argparse.Namespace()) == clean
    out = "".join(capsys.readouterr())
    assert any(
        "Scope settings (g_x)" in line and "(8192 tokens)" in line for line in out.splitlines()
    )


def test_the_api_gives_each_scope_its_value_and_source(tmp_path: Path) -> None:
    fleet = _write(tmp_path, {"settings": {KEY: 1200}})
    settings = Settings(
        db_path=str(tmp_path / "t.db"),
        summaries_dir=str(tmp_path / "summaries"),
        fleet_yaml_path=str(fleet),
        anthropic_api_key="test-key",
    )
    with TestClient(create_app(settings=settings)) as client:
        scopes = {s["id"]: s for s in client.get("/scopes").json()["scopes"]}

    assert scopes["g_x"]["effective_settings"][KEY] == {"value": 1200, "source": "scope"}
    assert scopes["g_y"]["effective_settings"][KEY]["value"] == 500
    assert scopes["g_y"]["effective_settings"][KEY]["source"] == "default"


# -- a large budget is saved, with one warning ----------------------------------


def _warning(n: int) -> str:
    return (
        f"every session in this scope reads up to {n} words each time it starts, and a "
        "condensed memory above about 5000 words may not fit the judge's answer limit "
        "(8192 tokens), so condensing can fail."
    )


def test_6000_is_saved_and_warned_once(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    fleet, _ = _world(tmp_path)

    assert _cli(tmp_path, "set", "g_x", KEY, "6000") == 0

    assert capsys.readouterr().out.count(_warning(6000)) == 1
    assert _raw_x(fleet)["settings"] == {KEY: 6000}


def test_5000_is_saved_silently(
    tmp_path: Path, capsys: pytest.CaptureFixture, caplog: pytest.LogCaptureFixture
) -> None:
    from strata.scope_settings import cautions

    fleet, _ = _world(tmp_path)

    assert _cli(tmp_path, "set", "g_x", KEY, "5000") == 0

    assert "words each time" not in capsys.readouterr().out
    assert cautions(FleetConfig.load(fleet._path).get_scope("g_x")) == []  # noqa: SLF001
    assert _raw_x(fleet)["settings"] == {KEY: 5000}


def test_0_is_refused(tmp_path: Path) -> None:
    fleet, _ = _world(tmp_path)

    assert _cli(tmp_path, "set", "g_x", KEY, "0") != 0
    assert "settings" not in _raw_x(fleet)


def test_loading_a_large_budget_warns_the_same_and_uses_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from strata.scope_settings import cautions, problems, scope_setting

    monkeypatch.setattr("strata.scope_settings._warned", set())
    scope = _load(tmp_path, 6000).get_scope("g_x")

    with caplog.at_level(logging.WARNING):
        assert scope_setting(scope, KEY, 500) == (6000, "scope")

    assert problems(scope) == []
    assert cautions(scope) == [f"scope g_x: {_warning(6000)}"]
    assert [r.getMessage() for r in caplog.records] == [f"fleet.yaml: scope g_x: {_warning(6000)}"]


# -- value and source, in three places ----------------------------------------


@pytest.fixture()
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    (tmp_path / ".git").mkdir()
    args = _build_parser().parse_args(["register", str(tmp_path), "--harness", "claude-code"])
    assert cmd_register(args) == 0
    fleet_path = tmp_path / ".strata" / "fleet.yaml"
    fleet_path.write_text(yaml.safe_dump(_fleet_doc()), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(ENV, raising=False)
    get_settings.cache_clear()
    yield fleet_path
    get_settings.cache_clear()


def _config_show(capsys: pytest.CaptureFixture) -> dict[str, tuple[str, str]]:
    capsys.readouterr()
    assert main(["config", "show", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)["settings"]
    return {r["key"]: (r["value"], r["source"]) for r in rows}


def test_config_show_gives_value_and_source_and_an_unset_goes_back(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    x = f"[memory] {KEY} [scope g_x]"
    assert _config_show(capsys)[x] == ("500", "default")

    project.write_text(yaml.safe_dump(_fleet_doc({"settings": {KEY: 1200}})), encoding="utf-8")
    assert _config_show(capsys)[x] == ("1200", "scope")

    monkeypatch.setenv(ENV, "700")
    project.write_text(yaml.safe_dump(_fleet_doc()), encoding="utf-8")
    assert _config_show(capsys)[x] == ("700", "fleet")


def test_fleet_show_goes_back_to_the_fleet_value_after_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setenv(ENV, "700")
    get_settings.cache_clear()
    _world(tmp_path)
    assert _cli(tmp_path, "set", "g_x", KEY, "1200") == 0
    assert _cli(tmp_path, "set", "g_x", KEY, "--unset") == 0
    capsys.readouterr()

    assert _cli(tmp_path, "show") == 0

    assert "  g_x: 700 (fleet)" in capsys.readouterr().out
    get_settings.cache_clear()


# -- only the operator, through propose and approve ---------------------------


def _bind(monkeypatch: pytest.MonkeyPatch, fleet: FleetConfig, store: RecordStore, scope: str):
    monkeypatch.setattr(mcp_server, "_AGENT_SCOPE", scope)
    monkeypatch.setattr(mcp_server, "_UNRESOLVED", False)
    monkeypatch.setattr(mcp_server, "_record_store", store)
    monkeypatch.setattr(mcp_server, "_load_fleet", lambda: fleet)
    monkeypatch.setattr(mcp_server, "_session_store", None)


@pytest.mark.parametrize("proposer", ["g_x", "g_root"])
async def test_no_agent_session_can_apply_a_proposed_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, proposer: str
) -> None:
    fleet, store = _world(tmp_path)
    _bind(monkeypatch, fleet, store, proposer)

    proposed = await mcp_server.strata_fleet_propose(
        "set_setting", json.dumps({"scope_id": "g_x", "key": KEY, "value": 1200})
    )

    assert proposed["status"] == "pending" and proposed["owner_scope_id"] is None
    for approver in ("g_x", "g_root", "g_y"):
        _bind(monkeypatch, fleet, store, approver)
        assert (await mcp_server.strata_fleet_pending())["changes"] == []
        with pytest.raises(RuntimeError, match="cannot approve"):
            await mcp_server.strata_fleet_approve(proposed["proposal_id"])
    assert "settings" not in _raw_x(fleet)

    assert _cli(tmp_path, "apply", proposed["proposal_id"]) == 0
    assert _raw_x(fleet)["settings"] == {KEY: 1200}
