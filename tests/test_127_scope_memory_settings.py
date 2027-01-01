"""#318 / C3: four more settings a scope may set for itself in fleet.yaml,
`[memory] directive_warn_words` / `directive_alert_words` and `[forgetting]
candidate_age_days` / `candidate_disuse_days`. No live judge call.
"""

from __future__ import annotations

import ast
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

# imported here, before any test: a first import inside a test would keep that test's guarded
# project loader (conftest) for the rest of the run
import strata.config_report  # noqa: F401
from strata import memory_settings, metrics
from strata.__main__ import _build_parser
from strata.app import create_app
from strata.fleet_changes import Actor, cli_fleet, parse_change, propose
from strata.fleet_config import FleetConfig
from strata.forgetting import sweep_for_read
from strata.migrator import run_migrations
from strata.operator import operator_retire
from strata.record_store import ContributorRef, RecordStore
from strata.scope_settings import problems
from strata.settings import Settings, get_settings
from strata.summary_store import Directive, ScopeSummary, SummaryStore

WARN = "directive_warn_words"
ALERT = "directive_alert_words"
AGE = "candidate_age_days"
DISUSE = "candidate_disuse_days"
KEYS = (WARN, ALERT, AGE, DISUSE)
BUILT_IN = {WARN: 300, ALERT: 400, AGE: 90, DISUSE: 60}
_SRC = Path(__file__).resolve().parents[1] / "src" / "strata"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("strata.scope_settings._warned", set())


def _doc(x: dict | None = None) -> dict:
    extra = {"settings": x} if x is not None else {}
    return {
        "strata": [
            {"id": "s0", "name": "Root", "ordinal": 0},
            {"id": "s1", "name": "Leaf", "ordinal": 1},
        ],
        "scopes": [
            {"id": "g_root", "name": "Root", "stratum_id": "s0"},
            {"id": "g_x", "name": "X", "stratum_id": "s1", **extra},
            {"id": "g_y", "name": "Y", "stratum_id": "s1"},
        ],
        "edges": [
            {"from": "g_x", "to": "g_root", "kind": "chain"},
            {"from": "g_y", "to": "g_root", "kind": "chain"},
        ],
    }


def _fleet(tmp_path: Path, x: dict | None = None) -> FleetConfig:
    path = tmp_path / "fleet.yaml"
    path.write_text(yaml.safe_dump(_doc(x), sort_keys=False), encoding="utf-8")
    return FleetConfig.load(path)


def _config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str = "") -> Path:
    path = tmp_path / "config.toml"
    path.write_text(body, encoding="utf-8")
    monkeypatch.setattr(memory_settings, "project_config_path", lambda start=None: path)
    return path


def _stores(tmp_path: Path) -> tuple[RecordStore, SummaryStore]:
    db = str(tmp_path / "strata.db")
    run_migrations(db)
    return RecordStore(db), SummaryStore(str(tmp_path / "summaries"))


def _summary(scope_id: str, words: int, *, days_old: int = 0) -> ScopeSummary:
    created = (datetime.now(tz=UTC) - timedelta(days=days_old)).isoformat()
    return ScopeSummary(
        scope_id=scope_id,
        directives=[
            Directive(
                id=f"c_{scope_id}",
                content=" ".join(["word"] * words),
                subject=None,
                source_scope_id=scope_id,
                created_at=created,
            )
        ],
        context="",
        updated_at=created,
    )


def _check(
    fleet: FleetConfig, store: RecordStore, scope_id: str, words: int, cfg: Path
) -> list[str]:
    return metrics.check_directive_size(
        store,
        scope_id,
        _summary(scope_id, words),
        config_path=cfg,
        scope=fleet.get_scope(scope_id),
    )


def _grounds(
    fleet: FleetConfig, store: RecordStore, summaries: SummaryStore, scope_id: str, days_old: int
) -> set[str]:
    summaries.write(scope_id, _summary(scope_id, 5, days_old=days_old))
    sweep_for_read(scope_id, fleet=fleet, record_store=store, summary_store=summaries)
    return {c.ground for c in store.list_retirement_candidates(scope_id=scope_id)}


# -- row 1: a scope's value wins for that scope only -------------------------------


def test_warn_words_of_a_scope_apply_to_that_scope_only(tmp_path, monkeypatch) -> None:
    cfg = _config(tmp_path, monkeypatch)
    fleet = _fleet(tmp_path, {WARN: 10})
    store, _ = _stores(tmp_path)

    assert _check(fleet, store, "g_x", 20, cfg) == ["directive_size_warn"]
    assert _check(fleet, store, "g_y", 20, cfg) == []


def test_alert_words_of_a_scope_apply_to_that_scope_only(tmp_path, monkeypatch) -> None:
    cfg = _config(tmp_path, monkeypatch)
    fleet = _fleet(tmp_path, {ALERT: 310})
    store, _ = _stores(tmp_path)

    assert _check(fleet, store, "g_x", 320, cfg) == ["directive_size_warn", "directive_size_alert"]
    assert _check(fleet, store, "g_y", 320, cfg) == ["directive_size_warn"]


@pytest.mark.parametrize(("key", "ground"), [(AGE, "age"), (DISUSE, "disuse")])
def test_candidate_days_of_a_scope_apply_to_that_scope_only(
    tmp_path, monkeypatch, key: str, ground: str
) -> None:
    _config(tmp_path, monkeypatch)
    fleet = _fleet(tmp_path, {key: 10})
    store, summaries = _stores(tmp_path)

    assert _grounds(fleet, store, summaries, "g_x", days_old=30) == {ground}
    assert _grounds(fleet, store, summaries, "g_y", days_old=30) == set()


def test_a_scope_value_may_be_looser_than_the_fleet(tmp_path, monkeypatch) -> None:
    _config(tmp_path, monkeypatch)
    fleet = _fleet(tmp_path, {AGE: 500, DISUSE: 500})
    store, summaries = _stores(tmp_path)

    assert _grounds(fleet, store, summaries, "g_x", days_old=100) == set()
    assert _grounds(fleet, store, summaries, "g_y", days_old=100) == {"age", "disuse"}


def test_a_write_path_uses_the_scope_value(tmp_path, monkeypatch) -> None:
    _config(tmp_path, monkeypatch)
    fleet = _fleet(tmp_path, {WARN: 5})
    store, summaries = _stores(tmp_path)
    for scope_id in ("g_x", "g_y"):
        seeded = _summary(scope_id, 8)
        ids = []
        for content in ("one two three four five six seven eight", "two words"):
            ids.append(
                store.append_contribution(
                    scope_id=scope_id,
                    content=content,
                    proposed_classification="directive",
                    subject=None,
                    supersedes=None,
                    contributor=ContributorRef(
                        scope_id=scope_id,
                        skill="s",
                        session_id="s1",
                        ts="2026-07-01T00:00:00+00:00",
                    ),
                ).id
            )
        seeded.directives = [
            seeded.directives[0].model_copy(update={"id": i, "content": c})
            for i, c in zip(ids, (seeded.directives[0].content, "two words"), strict=True)
        ]
        summaries.write(scope_id, seeded)
        operator_retire(scope_id, ids[1], fleet=fleet, record_store=store, summary_store=summaries)

    assert {a["scope_id"] for a in store.list_open_size_alerts()} == {"g_x"}


def test_every_size_check_call_passes_the_scope() -> None:
    """A call that forgot it would silently use the fleet's values for that write."""
    calls, without = 0, []
    for path in _SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "attr", getattr(node.func, "id", None))
            if name == "check_directive_size":
                calls += 1
                if "scope" not in {k.arg for k in node.keywords}:
                    without.append(f"{path.name}:{node.lineno}")
    assert calls >= 5 and without == []


# -- row 2: nothing set, nothing changes ------------------------------------------


def test_a_fleet_without_scope_values_alerts_and_proposes_as_before(tmp_path, monkeypatch) -> None:
    cfg = _config(tmp_path, monkeypatch)
    fleet = _fleet(tmp_path)
    store, summaries = _stores(tmp_path)

    assert _check(fleet, store, "g_x", 300, cfg) == []
    assert _check(fleet, store, "g_y", 301, cfg) == ["directive_size_warn"]
    assert _grounds(fleet, store, summaries, "g_x", days_old=59) == set()
    assert _grounds(fleet, store, summaries, "g_y", days_old=91) == {"age", "disuse"}


# -- row 3: the pair, and bad values ----------------------------------------------


def test_one_of_the_pair_is_read_with_the_fleet_value_of_the_other(tmp_path, monkeypatch) -> None:
    cfg = _config(tmp_path, monkeypatch, f"[memory]\n{WARN} = 50\n{ALERT} = 80\n")
    fleet = _fleet(tmp_path, {ALERT: 60})
    store, _ = _stores(tmp_path)

    assert _check(fleet, store, "g_x", 70, cfg) == ["directive_size_warn", "directive_size_alert"]
    assert _check(fleet, store, "g_y", 70, cfg) == ["directive_size_warn"]
    assert problems(fleet.get_scope("g_x")) == []


@pytest.mark.parametrize("own", [{WARN: 400}, {ALERT: 300}, {WARN: 50, ALERT: 50}])
def test_a_broken_pair_on_load_warns_once_and_uses_the_fleet_pair(
    tmp_path, monkeypatch, caplog: pytest.LogCaptureFixture, own: dict
) -> None:
    cfg = _config(tmp_path, monkeypatch)
    with caplog.at_level(logging.WARNING):
        fleet = _fleet(tmp_path, own)
        store, _ = _stores(tmp_path)
        assert _check(fleet, store, "g_x", 350, cfg) == ["directive_size_warn"]
        assert _check(fleet, store, "g_x", 350, cfg) == []

    said = [r.getMessage() for r in caplog.records if "must be greater than" in r.getMessage()]
    assert len(said) == 1 and "g_x" in said[0]
    found = problems(fleet.get_scope("g_x"))
    assert len(found) == 1 and "must be greater than" in found[0]


def _cli(tmp_path: Path, *argv: str) -> int:
    args = _build_parser().parse_args(["fleet", *argv])
    args.db = str(tmp_path / "strata.db")
    args.fleet_path = str(tmp_path / "fleet.yaml")
    return cli_fleet(args)


def _raw_x(tmp_path: Path) -> dict:
    raw = yaml.safe_load((tmp_path / "fleet.yaml").read_text(encoding="utf-8"))
    return next(s for s in raw["scopes"] if s["id"] == "g_x")


@pytest.mark.parametrize(
    ("own", "argv"),
    [
        (None, [WARN, "400"]),
        (None, [ALERT, "300"]),
        ({WARN: 100, ALERT: 200}, [ALERT, "100"]),
        ({WARN: 100, ALERT: 200}, [WARN, "--unset"]),
    ],
    ids=str,
)
def test_a_write_that_breaks_the_pair_is_refused(
    tmp_path, monkeypatch, capsys: pytest.CaptureFixture, own, argv: list[str]
) -> None:
    _config(tmp_path, monkeypatch)
    _fleet(tmp_path, own)
    before = (tmp_path / "fleet.yaml").read_bytes()

    assert _cli(tmp_path, "set", "g_x", *argv) != 0
    assert "must be greater than" in "".join(capsys.readouterr())
    assert (tmp_path / "fleet.yaml").read_bytes() == before


def test_a_proposal_that_breaks_the_pair_is_refused(tmp_path, monkeypatch) -> None:
    _config(tmp_path, monkeypatch)
    fleet = _fleet(tmp_path)
    store, _ = _stores(tmp_path)
    change = parse_change("set_setting", {"scope_id": "g_x", "key": WARN, "value": 400})

    with pytest.raises(Exception, match="must be greater than"):
        propose(fleet, store, change, proposer=Actor("g_x"))


def test_a_broken_pair_does_not_block_other_keys_or_its_repair(tmp_path, monkeypatch) -> None:
    _config(tmp_path, monkeypatch)
    _fleet(tmp_path, {WARN: 900})

    assert _cli(tmp_path, "set", "g_x", AGE, "5") == 0
    assert _cli(tmp_path, "set", "g_x", WARN, "--unset") == 0
    assert _raw_x(tmp_path)["settings"] == {AGE: 5}


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("value", [0, -1, "12", True])
def test_a_bad_value_is_refused_on_write_and_ignored_on_load(
    tmp_path, monkeypatch, key: str, value: object
) -> None:
    _config(tmp_path, monkeypatch)

    with pytest.raises(Exception, match="whole number of at least 1"):
        parse_change("set_setting", {"scope_id": "g_x", "key": key, "value": value})

    fleet = _fleet(tmp_path, {key: value})
    found = problems(fleet.get_scope("g_x"))
    assert len(found) == 1 and key in found[0] and "fleet-wide value is used" in found[0]


# -- row 4: GET /scopes -----------------------------------------------------------


def _effective(tmp_path: Path, scope_id: str) -> dict:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        fleet_yaml_path=str(tmp_path / "fleet.yaml"),
        db_path=str(tmp_path / "strata.db"),
        summaries_dir=str(tmp_path / "summaries"),
    )
    with TestClient(app) as client:
        body = client.get("/scopes").json()
    return next(s for s in body["scopes"] if s["id"] == scope_id)["effective_settings"]


def _app_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    (tmp_path / ".strata").mkdir()
    paths = {"db": "strata.db", "fleet_yaml": "fleet.yaml", "summaries_dir": "summaries"}
    head = "".join(f'{k} = "{tmp_path / v}"\n' for k, v in paths.items())
    (tmp_path / ".strata" / "config.toml").write_text(head + body, encoding="utf-8")
    monkeypatch.chdir(tmp_path)


def test_get_scopes_gives_the_four_with_their_sources(tmp_path, monkeypatch) -> None:
    _app_config(tmp_path, monkeypatch, f"[memory]\n{ALERT} = 500\n[forgetting]\n{AGE} = 45\n")
    _fleet(tmp_path, {WARN: 100, DISUSE: 7})
    _stores(tmp_path)

    x, y = _effective(tmp_path, "g_x"), _effective(tmp_path, "g_y")

    assert x[WARN] == {"value": 100, "source": "scope"}
    assert x[ALERT] == {"value": 500, "source": "fleet"}
    assert x[AGE] == {"value": 45, "source": "fleet"}
    assert x[DISUSE] == {"value": 7, "source": "scope"}
    assert y[WARN] == {"value": 300, "source": "default"}
    assert y[ALERT] == {"value": 500, "source": "fleet"}
    assert y[DISUSE] == {"value": 60, "source": "default"}


def test_get_scopes_shows_the_pair_in_force_when_the_scope_pair_is_broken(
    tmp_path, monkeypatch
) -> None:
    _app_config(tmp_path, monkeypatch, "")
    _fleet(tmp_path, {WARN: 900})
    _stores(tmp_path)

    x = _effective(tmp_path, "g_x")

    assert x[WARN] == {"value": 300, "source": "default"}
    assert x[ALERT] == {"value": 400, "source": "default"}


def test_get_scopes_with_nothing_set_shows_the_defaults(tmp_path, monkeypatch) -> None:
    _app_config(tmp_path, monkeypatch, "")
    _fleet(tmp_path)
    _stores(tmp_path)

    x = _effective(tmp_path, "g_x")

    assert {k: x[k] for k in KEYS} == {k: {"value": BUILT_IN[k], "source": "default"} for k in KEYS}


# -- row 5: fleet set and --unset ---------------------------------------------------


@pytest.mark.parametrize(("key", "value"), [(WARN, 200), (ALERT, 600), (AGE, 30), (DISUSE, 20)])
def test_fleet_set_and_unset_write_record_and_read_back(
    tmp_path, monkeypatch, key: str, value: int
) -> None:
    _config(tmp_path, monkeypatch)
    _fleet(tmp_path)
    store, _ = _stores(tmp_path)

    assert _cli(tmp_path, "set", "g_x", key, str(value)) == 0
    assert _raw_x(tmp_path)["settings"] == {key: value}
    assert FleetConfig.load(tmp_path / "fleet.yaml").get_scope("g_x").settings == {key: value}
    assert _cli(tmp_path, "set", "g_x", key, "--unset") == 0
    assert "settings" not in _raw_x(tmp_path)

    acts = [a for a in store.list_fleet_structure_acts() if a.change_type == "set_setting"]
    assert len(acts) == 2


@pytest.mark.parametrize(
    ("body", "own"),
    [
        (f"{WARN} = 500\n{ALERT} = 400\n", {}),
        (f"{WARN} = 300\n{ALERT} = 200\n", {}),
        (f"{WARN} = 500\n{ALERT} = 400\n", {WARN: 900}),
    ],
    ids=["alert-equals-default", "warn-equals-default", "with-a-broken-scope-pair"],
)
def test_a_refused_fleet_pair_is_default_for_both_even_when_one_equals_the_default(
    tmp_path, monkeypatch, body, own
) -> None:
    _app_config(tmp_path, monkeypatch, f"[memory]\n{body}")
    _fleet(tmp_path, own)
    _stores(tmp_path)

    x = _effective(tmp_path, "g_x")

    assert x[WARN] == {"value": 300, "source": "default"}
    assert x[ALERT] == {"value": 400, "source": "default"}
