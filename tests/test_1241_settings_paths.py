"""1.24.1 S2b (spec-1241 section 11), T12: every registered setting is read from the PROJECT's
config on every engine entry path. The registry is the source: each spec is written to a temp
project config with a valid non-default value; ``memory_settings.read`` is wrapped and every call
recorded while the entry paths run against a scripted judge (no network).

Asserts: (1) no read of a registered spec gets ``config_path=None`` or any other path; (2) every
value read is the one written; (3) every spec is read on at least one path, or is allow-listed
below with a reason. ``test_every_scope_manager_is_built_with_the_project_config`` adds the exact
shape of the 1.24.0 bug (a builder without ``config_path=``) as a static check over src/."""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from strata import alerts
from strata import memory_settings as ms
from strata import review_pass as rp
from tests.lost_directive_world import tool_use
from tests.test_mcp_server import _load_mcp_module, _patch_agent_binding
from tests.test_v124_2a_guard import _answer

pytestmark = pytest.mark.usefixtures("relation_stub")

#: spec name -> why no path of this test reads it (the spec must still be read from the project
#: config where it is used: that is the static check below, and the other tests of the setting).
NOT_EXERCISED: dict[str, str] = {
    "condense_loss_floor": (
        "read only by the guard on a condense RESULT (app.py, after a condense call whose answer "
        "shrinks the context); it takes config_path from the same expression as "
        "context_loss_floor, which this test exercises"
    ),
}

#: values that must not be the generated "default + 7" (a command, a list of names, a choice)
OVERRIDES: dict[str, object] = {
    "alert_command": ["/bin/true"],
    "alert_command_env_pass": ["HOME"],
    "alert_banner_scopes": ["g_arch"],
}


def _non_default(spec: ms.SettingSpec) -> object:
    if spec.name in OVERRIDES:
        return OVERRIDES[spec.name]
    if spec.kind == "bool":
        return not spec.default
    if spec.kind == "int":
        value = int(spec.default) + 7
        return value
    if spec.kind == "float":
        value = float(spec.default) + 0.25
        return min(value, spec.maximum) if spec.maximum is not None else value
    if spec.kind == "strlist":
        return ["zz-probe"]
    if spec.choices is not None:
        return next(c for c in spec.choices if c != spec.default)
    return f"{spec.default}-x"


def _toml(values: dict[str, object], head: str) -> str:
    by_section: dict[str, dict[str, object]] = {}
    for name, value in values.items():
        by_section.setdefault(ms.REGISTRY[name].section, {})[name] = value
    out = [head]
    for section, table in by_section.items():
        out.append(f"[{section}]")
        out += [f"{k} = {json.dumps(v)}" for k, v in table.items()]
    return "\n".join(out) + "\n"


class _Client:
    """A scripted judge client: answers by the tool the call names. No network."""

    api_key = "k"

    def __init__(self) -> None:
        self.script: list[object] = []
        self.messages = MagicMock()
        self.messages.create.side_effect = self._create

    def _create(self, **kwargs: object) -> MagicMock:
        if self.script:
            item = self.script.pop(0)
            if isinstance(item, Exception):
                raise item
            return tool_use(item)
        tools = kwargs.get("tools") or [{}]
        name = tools[0].get("name", "")
        if name == rp.REVIEW_TOOL_NAME:
            return tool_use({"findings": []})
        if name == "record_freshness_verdict":
            return tool_use({"verdict": "nothing_to_contribute", "reasoning": "none"})
        return tool_use(_answer(None))


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    root = tmp_path / "proj"
    (root / ".strata").mkdir(parents=True)
    fleet = {
        "strata": [
            {"id": "L0", "name": "executive", "ordinal": 0},
            {"id": "L1", "name": "team", "ordinal": 1},
        ],
        "scopes": [
            {"id": "g_arch", "name": "Architecture", "stratum_id": "L0"},
            {"id": "g_backend", "name": "Backend", "stratum_id": "L1"},
        ],
        "edges": [{"from": "g_backend", "to": "g_arch"}],
    }
    (root / "fleet.yaml").write_text(yaml.dump(fleet), encoding="utf-8")
    values = {name: _non_default(spec) for name, spec in ms.REGISTRY.items()}
    head = (
        f'db = "{root / "strata.db"}"\nfleet_yaml = "{root / "fleet.yaml"}"\n'
        f'summaries_dir = "{root / "summaries"}"\n'
    )
    cfg = root / ".strata" / "config.toml"
    cfg.write_text(_toml(values, head), encoding="utf-8")
    monkeypatch.chdir(root)
    from strata.migrator import run_migrations  # noqa: PLC0415

    run_migrations(str(root / "strata.db"))
    return root, cfg, values


def _record(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Path | None, str, object]]:
    seen: list[tuple[Path | None, str, object]] = []
    real = ms.read

    def spy(config_path, spec):  # noqa: ANN001, ANN202
        value = real(config_path, spec)
        seen.append((None if config_path is None else Path(config_path), spec.name, value))
        return value

    monkeypatch.setattr(ms, "read", spy)
    return seen


def _drive_every_path(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: PLR0915
    from strata.__main__ import main  # noqa: PLC0415
    from strata.record_store import ContributorRef, RecordStore  # noqa: PLC0415
    from strata.settings import Settings, get_settings  # noqa: PLC0415

    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(root / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", str(root / "strata.db"))
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", str(root / "summaries"))
    monkeypatch.setenv("JUDGE_API_KEY", "k")
    get_settings.cache_clear()
    client = _Client()
    monkeypatch.setattr(Settings, "build_judge_client", lambda self: client)
    monkeypatch.setattr(rp, "spawn_detached", lambda *_a, **_k: None)
    with RecordStore(str(root / "strata.db")) as store:
        pending = store.append_contribution(
            scope_id="g_backend", content="The dock pumps were switched off at 20:00.",
            proposed_classification="context", subject="pumps", supersedes=None,
            contributor=ContributorRef(scope_id="g_backend", skill="s", session_id="sess_p",
                                       ts="2026-12-20T00:00:00+00:00"),
        )  # fmt: skip

    # MCP: contribute, rejudge, read the perspective (the REAL builder)
    from tests.test_mcp_server import _make_db  # noqa: PLC0415

    mod = _load_mcp_module(
        str(root / "strata.db"), str(root / "summaries"), str(root / "fleet.yaml")
    )
    from strata.fleet_config import FleetConfig  # noqa: PLC0415

    fleet = FleetConfig.load(root / "fleet.yaml")
    scope_p, skill_p, session_p = _patch_agent_binding(
        mod, scope="g_backend", session_id="sess_t12"
    )
    mod._init_stores()  # noqa: SLF001 — the real wiring, incl. the snapshot sink (1.25 A2)
    with scope_p, skill_p, session_p, patch.object(mod, "_load_fleet", return_value=fleet):
        client.script = [_answer("Pumps are checked daily.")]  # a REAL summary write on this path
        asyncio.run(mod.strata_contribute("g_backend", "Pumps are checked daily.", "context"))
        asyncio.run(mod.strata_rejudge(pending.id))
        asyncio.run(mod.strata_read_perspective())
        mod._build_scope_manager()._d14_normalise("x", [], "c_t12")  # noqa: SLF001
    del _make_db

    # CLI: the read-only and the judging subcommands
    for argv in (
        ["digest"], ["stats", "memory"], ["review-pass", "--no-judge"], ["review-pass", "status"],
        ["review-pass"], ["operator", "alerts"], ["operator", "pending"], ["refresh", "--all"],
        ["scopes", "--json"],
    ):  # fmt: skip
        main(argv)

    # HTTP: the real get_scope_manager over the scripted client
    from fastapi.testclient import TestClient  # noqa: PLC0415

    from strata.app import create_app  # noqa: PLC0415

    app = create_app(settings=get_settings())
    body = {
        "scope_id": "g_backend", "content": "Valves are inspected weekly.",
        "proposed_classification": "context",
        "contributor": {"scope_id": "g_backend", "skill": "s", "session_id": "sess_h",
                        "ts": "2026-12-20T00:00:00Z"},
    }  # fmt: skip
    with TestClient(app) as http:
        http.post("/contribute", json=body)

    # more judge outcomes over the real HTTP path: a failed call, an admitted directive, and a
    # context rewrite that leaves the scope over its word budget
    from strata.summary_store import ScopeSummary, SummaryStore  # noqa: PLC0415
    from tests.lost_directive_world import _single  # noqa: PLC0415

    big = " ".join(f"w{n}" for n in range(400))
    SummaryStore(str(root / "summaries")).write(
        "g_backend",
        ScopeSummary(
            scope_id="g_backend", directives=[], context=big, updated_at="2026-12-20T00:00:00Z"
        ),
    )
    extra = " ".join(f"x{n}" for n in range(200))
    over = {**_answer(f"{big} {extra}")}
    tiny = {**_answer("tiny context")}
    for script, content, kind in (
        ([RuntimeError("the judge is down")] * 4, "A note that fails.", "context"),
        ([_single("accept_as_directive", [{"op": "append"}])], "Pumps are checked.", "directive"),
        ([over, over, over], "A note that grows the context.", "context"),
        ([tiny], "A note that replaces the context.", "context"),
    ):  # fmt: skip
        client.script = list(script)
        with TestClient(app) as http:
            reply = http.post(
                "/contribute", json={**body, "content": content, "proposed_classification": kind}
            )
            assert reply.status_code in (200, 503), reply.text

    # alerts: the operator's read evaluates the time triggers; the engine's hooks and the push
    from strata import judge_usage  # noqa: PLC0415

    with RecordStore(str(root / "strata.db")) as store:
        alerts.evaluate_for_operator(store)
        alerts.on_engine_event(store)
        alerts.raise_alert(store, "g_backend", alerts.FAILURES_IN_ROW, {"failures": 99})
        alerts.on_hold(store, "g_backend", {"rule": "A"})
        alerts.on_context(store, "g_backend", over=True)
        alerts.on_review_findings(store, 3, "rp_t12")
        alerts.on_partial(store, "g_backend")
        alerts.on_list_hit(store, "g_backend", "c_t12", "matched", held=False)
        alerts.on_weaker_unverified(store, "g_backend", "c_t12", "c_r")
        judge_usage._record_cap_reached(
            store._conn.execute("PRAGMA database_list").fetchall()[0][2], None, 1200, 1000
        )  # noqa: SLF001,E501
        alerts.wait_for_commands()


def test_every_registered_setting_is_read_from_the_project_config_on_every_path(
    project,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
) -> None:
    root, cfg, values = project
    seen = _record(monkeypatch)
    _drive_every_path(root, monkeypatch)
    registered = [(path, name, value) for path, name, value in seen if name in ms.REGISTRY]
    foreign = sorted(
        {(str(p), n) for p, n, _v in registered if p is None or p.resolve() != cfg.resolve()}
    )
    wrong = sorted({(n, repr(v), repr(values[n])) for _p, n, v in registered if v != values[n]})
    read = {n for _p, n, _v in registered}
    unexercised = sorted(set(ms.REGISTRY) - read - set(NOT_EXERCISED))
    assert (foreign, wrong, unexercised) == ([], [], []), (
        f"read with no project config (None) or another path: {foreign}\n"
        f"read a value other than the one written (name, read, written): {wrong}\n"
        f"no path reads these registered settings: {unexercised}"
    )


def test_every_scope_manager_is_built_with_the_project_config() -> None:
    """The 1.24.0 bug as a static check: a ScopeManager(...) built without config_path=."""
    bad = []
    src = Path(__file__).resolve().parents[1].joinpath("src", "strata")
    for path in sorted(src.rglob("*.py")):
        if "judgecheck" in path.parts:
            continue  # judge-check measures a judge; it is not an engine path
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and getattr(node.func, "id", getattr(node.func, "attr", "")) == "ScopeManager"
                and not any(k.arg == "config_path" for k in node.keywords)
            ):
                bad.append(f"{path.name}:{node.lineno}")
    assert bad == []
